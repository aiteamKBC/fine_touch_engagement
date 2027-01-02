# ruff: noqa: E501
"""Approved business actions (owner prompt "Approved Business Actions — Final Implementation
Scope", 2026-12-27): D-A staff verification of cash-on-delivery collections, D-C quotation
assignment, D-D refund protection.

Offline: SQL is checked as text, the rules with plain values, services with mocked data access
and the API with mocked services. Nothing reaches a database (no isolated test database exists;
the database-backed checks are reported as blocked).
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.db import IntegrityError
from django.test import SimpleTestCase
from django.utils import timezone

from apps.business import collection_verification as cvs
from apps.business import finance, financial_actions, quote_assignment, selectors
from apps.business import permissions as p
from apps.business.tests.test_api_offline import ADMIN_PERMS, CHANNELS, call, person
from apps.calls.api.serializers import follow_up_payload
from apps.core.errors import Conflict, DomainError
from apps.leads import services as lead_services

SALE_KEY = "kent_fine_touch:3b0c"
VERIFICATION_ID = uuid.UUID("0190c0de-0000-7000-8000-00000000aa01")
REQUEST_KEY = uuid.UUID("0190c0de-0000-7000-8000-00000000bb01")
EMPLOYEE_ID = uuid.UUID("0190c0de-0000-7000-8000-00000000cc01")
CONFIRMER = person({*ADMIN_PERMS, p.CONFIRM_PAYMENTS})
ADMIN_WITHOUT_CONFIRM = person(set(ADMIN_PERMS))
SUPERVISOR = person({*ADMIN_PERMS, "calls.view_operations"})
ASSIGNED_AGENT = person({"calls.handle_calls", p.VIEW_CUSTOMERS})
ACTOR = SimpleNamespace(pk=7)


def squash(sql: str) -> str:
    return " ".join(sql.split())


def cod_sale(**extra):
    """A Kent Fine Touch cash-on-delivery order whose payment the website marked succeeded."""
    values = {
        "sale_key": SALE_KEY,
        "channel_code": "kent_fine_touch",
        "source_system": "kent_fine_touch",
        "net_amount": Decimal("16500.00"),
        "currency": "EGP",
        "financial_class": "returned",
        "payment_method": "cod",
        "payment_status": "paid",
        "collected_amount": Decimal("16500.00"),
        "gateway_verified_amount": Decimal("0"),
        "staff_verified_amount": Decimal("0"),
        "verified_collected_amount": Decimal("0"),
        "verification_status": "unverified",
        "unverified_amount": Decimal("16500.00"),
        "verified_not_recorded_amount": Decimal("0"),
        "collection_basis": "recorded_unverified",
        "receivable_amount": None,
        "has_refund_record": False,
        "is_suspected_test": False,
        "sale_at": datetime(2026, 12, 10, 9, 0, tzinfo=UTC),
        "sale_date": date(2026, 12, 10),
    }
    values.update(extra)
    return values


# --- D-A: figures -------------------------------------------------------------------------------
class StaffVerificationSqlTests(SimpleTestCase):
    def test_without_the_table_every_figure_is_computed_as_before(self):
        facts = squash(finance.facts_sql(False))
        # Without the D-A table only verified native payments (B041) form the staff part; they are
        # read from unified.payment, so the query works before and after unified.0005.
        self.assertIn(
            "staff AS (SELECT p.sale_key, sum(p.amount) AS amount FROM unified.payment p WHERE p.source_system = 'engagement_center' AND p.kind = 'payment' AND p.source_status = 'verified' GROUP BY p.sale_key",
            facts,
        )
        self.assertNotIn("business_collection_verification", facts)
        self.assertNotIn("business_collection_verification", finance.payment_facts_sql(False))

    def test_only_active_verifications_count_and_never_twice(self):
        facts = squash(finance.facts_sql(True))
        self.assertIn(
            "SELECT v.sale_key, sum(v.amount) AS amount FROM public.business_collection_verification v WHERE v.voided_at IS NULL GROUP BY v.sale_key",
            facts,
        )
        # the staff part is capped at the order amount less the gateway-verified part, so a later
        # gateway confirmation can never be counted twice
        self.assertIn(
            "least(coalesce(sv.amount, 0), greatest(coalesce(s.net_amount, 0) - coalesce(c.verified_amount, 0), 0)) END AS staff_verified_amount",
            facts,
        )
        # recorded amounts are untouched: collected_amount still comes from website records only
        self.assertIn(
            "WHEN c.amount IS NOT NULL THEN c.amount WHEN s.payment_status IN ('unpaid', 'failed') THEN 0 END AS collected_amount",
            facts,
        )
        self.assertIn(
            "WHEN b.verified_collected_amount >= b.collected_amount THEN 'staff_verified'", facts
        )
        self.assertIn("THEN 'partially_verified' ELSE 'verified' END AS verification_status", facts)
        # Cash verified beyond the website record but short of the order amount stays partial.
        self.assertIn(
            "WHEN b.verified_collected_amount > b.verification_target AND b.verified_collected_amount < coalesce(b.net_amount, 0) THEN 'partially_verified'",
            facts,
        )
        self.assertIn("END AS verified_not_recorded_amount", facts)

    def test_completed_collections_split_exactly_by_evidence(self):
        figures = squash(finance.figures_sql())
        for name in (
            "AS completed_collected_verified_value",
            "AS completed_collected_staff_verified",
            "AS completed_collected_staff_verified_value",
            "AS completed_collected_partially_verified",
            "AS completed_collected_unverified_value",
            "AS staff_verified_orders_value",
            "AS verified_not_recorded_value",
        ):
            self.assertIn(name, figures)
        # gateway share + staff share + unverified share = the recorded completed collections
        # least() ignores NULL: historical rows (no gateway or staff columns) must add nothing to
        # the verified shares, so both are coalesced to 0 (regression found 2026-12-27).
        self.assertIn(
            "coalesce(sum(least(coalesce(s.verified_collected_amount, 0), s.collected_amount) - least(coalesce(s.gateway_verified_amount, 0), s.collected_amount))",
            figures,
        )
        self.assertIn(
            "coalesce(sum(least(coalesce(s.gateway_verified_amount, 0), s.collected_amount)) FILTER",
            figures,
        )
        self.assertNotIn("least(s.gateway_verified_amount", figures)
        self.assertNotIn("least(s.verified_collected_amount", figures)
        self.assertIn(
            "coalesce(sum(s.collected_amount) FILTER (WHERE s.financial_class = 'confirmed' AND s.collected_amount > 0), 0) AS completed_collected_value",
            figures,
        )

    def test_payment_rows_follow_the_order_verification(self):
        sql = squash(finance.payment_facts_sql(True))
        native = "(x.source_system = 'engagement_center' AND x.source_status = 'verified')"
        self.assertIn(
            f"WHEN (({native} OR o.collection_basis = 'staff_verified')) IS TRUE THEN 'staff_verified'",
            sql,
        )
        self.assertIn(
            f"AND (({native} OR o.collection_basis = 'staff_verified')) IS NOT TRUE"
            " AND NOT x.accepted)",
            sql,
        )
        # SH-17: an accepted payment has its own basis, after staff verification.
        self.assertIn(
            "IS TRUE THEN 'staff_verified' WHEN x.accepted THEN 'historical_acceptance'", sql
        )
        self.assertIn("AND (o.verification_status = 'verified') IS NOT TRUE AND NOT EXISTS", sql)
        # a staff verification never adds a payment row
        self.assertIn("FROM unified.payment UNION ALL SELECT 'kent_wnl:attempt:'", sql)
        figures = squash(finance.payment_figures_sql("true"))
        self.assertIn("AS gross_staff_verified_value", figures)

    def test_drill_downs_match_their_figures(self):
        source = squash(Path(selectors.__file__).read_text(encoding="utf-8"))
        self.assertIn(
            "s.financial_class = 'confirmed' AND s.collection_basis = 'staff_verified'", source
        )
        self.assertIn(
            "s.financial_class = 'confirmed' AND s.verification_status = 'partially_verified'",
            source,
        )
        self.assertIn('" AND s.verified_not_recorded_amount > 0"', source)

    def test_facts_follow_the_migration_at_query_time(self):
        with mock.patch.object(finance, "verifications_ready", return_value=True):
            self.assertIn("business_collection_verification", format(selectors.FACTS))
        with mock.patch.object(finance, "verifications_ready", return_value=False):
            self.assertNotIn("business_collection_verification", format(selectors.FACTS))


# --- D-A: eligibility and validation --------------------------------------------------------------
class VerificationEligibilityTests(SimpleTestCase):
    def test_cash_on_delivery_order_can_be_verified_up_to_its_amount(self):
        self.assertEqual(cvs.eligibility(cod_sale(), ready=True), (True, None, Decimal("16500.00")))
        partly = cod_sale(staff_verified_amount=Decimal("6500.00"))
        self.assertEqual(cvs.eligibility(partly, ready=True)[2], Decimal("10000.00"))

    def test_online_payments_are_never_verified_by_staff(self):
        online = cod_sale(payment_method="PAYMOB", source_system="kent_wnl")
        self.assertEqual(cvs.eligibility(online, ready=True), (False, cvs.ONLINE_PAYMENT, None))

    def test_refusals(self):
        cases = {
            cvs.NOT_WEBSITE_ORDER: cod_sale(source_system="historical_import"),
            cvs.ORDER_NOT_ELIGIBLE: cod_sale(financial_class="cancelled"),
            cvs.AMOUNT_MISSING: cod_sale(net_amount=None),
            cvs.FULLY_VERIFIED: cod_sale(staff_verified_amount=Decimal("16500.00")),
        }
        for reason, row in cases.items():
            with self.subTest(reason=reason):
                self.assertEqual(cvs.eligibility(row, ready=True)[:2], (False, reason))
        self.assertEqual(cvs.eligibility(cod_sale(), ready=False)[:2], (False, cvs.UNAVAILABLE))

    def test_gateway_evidence_reduces_what_staff_can_verify(self):
        row = cod_sale(gateway_verified_amount=Decimal("16000.00"))
        self.assertEqual(cvs.eligibility(row, ready=True)[2], Decimal("500.00"))

    def valid(self, **extra):
        data = {
            "amount": Decimal("16500"),
            "collected_at": datetime(2026, 12, 12, 14, 0, tzinfo=UTC),
            "collected_by_id": None,
            "collector_name": "Courier — Aramex",
            "reference": "Receipt 4471",
            "note": "",
        }
        data.update(extra)
        return data

    def test_field_rules(self):
        now = datetime(2026, 12, 27, 10, 0, tzinfo=UTC)
        cases = {
            "amount": (dict(amount=Decimal("0")), "must_be_positive"),
            "collected_at": (dict(collected_at=now + timedelta(hours=1)), "in_future"),
            "reference": (dict(reference="  "), "required"),
            "note": (dict(note="x" * 501), "too_long"),
            "collector_name": (dict(collector_name="x" * 201), "too_long"),
        }
        for field, (extra, code) in cases.items():
            with self.subTest(field=field), self.assertRaises(DomainError) as ctx:
                cvs._validated(self.valid(**extra), cod_sale(), now=now)
            self.assertEqual(ctx.exception.fields[field], [code])
        with self.assertRaises(DomainError) as ctx:
            cvs._validated(
                self.valid(collected_at=datetime(2026, 12, 9, tzinfo=UTC)), cod_sale(), now=now
            )
        self.assertEqual(ctx.exception.fields["collected_at"], ["before_order"])
        with self.assertRaises(DomainError) as ctx:
            cvs._validated(self.valid(collector_name=""), cod_sale(), now=now)
        self.assertEqual(ctx.exception.fields["collected_by_id"], ["collector_required"])
        with (
            mock.patch.object(cvs, "collection_staff", return_value=[]),
            self.assertRaises(DomainError) as ctx,
        ):
            cvs._validated(self.valid(collected_by_id=EMPLOYEE_ID), cod_sale(), now=now)
        self.assertEqual(ctx.exception.fields["collected_by_id"], ["employee_not_eligible"])
        values = cvs._validated(self.valid(), cod_sale(), now=now)
        self.assertEqual(values["amount"], Decimal("16500.00"))


# --- D-A: recording and correction ---------------------------------------------------------------
class VerificationServiceTests(SimpleTestCase):
    def setUp(self):
        patches = {
            "available": mock.patch.object(cvs, "available", return_value=True),
            "model": mock.patch.object(cvs, "CollectionVerification"),
            "lock": mock.patch.object(cvs, "_lock"),
            "facts": mock.patch.object(cvs, "_sale_facts", return_value=cod_sale()),
            "audit": mock.patch.object(cvs, "audit"),
            "atomic": mock.patch.object(cvs.transaction, "atomic"),
            # The request fingerprint of the first record (audit metadata); none by default.
            "digest": mock.patch.object(cvs.idempotency, "stored_digest", return_value=None),
        }
        self.m = SimpleNamespace(**{name: patch.start() for name, patch in patches.items()})
        for patch in patches.values():
            self.addCleanup(patch.stop)
        self.m.model.objects.filter.return_value.first.return_value = None
        self.m.model.objects.filter.return_value.exists.return_value = False
        self.record = SimpleNamespace(
            pk=VERIFICATION_ID,
            amount=Decimal("16500.00"),
            currency="EGP",
            collected_at=datetime(2026, 12, 12, 14, 0, tzinfo=UTC),
            collected_by_id=None,
            collector_name="Courier",
            reference="Receipt 4471",
            sale_key=SALE_KEY,
            voided_at=None,
            save=mock.Mock(),
        )
        self.m.model.objects.create.return_value = self.record

    def data(self, **extra):
        values = {
            "request_key": REQUEST_KEY,
            "amount": Decimal("16500.00"),
            "collected_at": timezone.now() - timedelta(days=1),
            "collected_by_id": None,
            "collector_name": "Courier",
            "reference": "Receipt 4471",
            "note": "",
            "expected_verified_amount": Decimal("0"),
        }
        values.update(extra)
        return values

    def test_full_collection_is_recorded_and_audited(self):
        record, created = cvs.verify(SALE_KEY, self.data(), actor=ACTOR)
        self.assertTrue(created)
        self.assertIs(record, self.record)
        self.m.lock.assert_called_once_with(SALE_KEY)
        kwargs = self.m.model.objects.create.call_args.kwargs
        self.assertEqual(kwargs["amount"], Decimal("16500.00"))
        self.assertEqual(kwargs["recorded_by_id"], ACTOR.pk)
        self.assertEqual(self.m.audit.record.call_args.args[0], "business.collection_verified")

    def test_partial_collection_and_over_collection(self):
        cvs.verify(SALE_KEY, self.data(amount=Decimal("6000")), actor=ACTOR)
        self.assertEqual(self.m.model.objects.create.call_args.kwargs["amount"], Decimal("6000.00"))
        self.m.facts.return_value = cod_sale(staff_verified_amount=Decimal("6000.00"))
        with self.assertRaises(DomainError) as ctx:
            cvs.verify(
                SALE_KEY,
                self.data(amount=Decimal("10500.01"), expected_verified_amount=Decimal("6000")),
                actor=ACTOR,
            )
        self.assertEqual(ctx.exception.fields["amount"], ["exceeds_unverified_amount"])

    def test_a_concurrent_confirmation_is_refused(self):
        self.m.facts.return_value = cod_sale(staff_verified_amount=Decimal("6000.00"))
        with self.assertRaises(Conflict) as ctx:
            cvs.verify(SALE_KEY, self.data(amount=Decimal("100")), actor=ACTOR)
        self.assertEqual(ctx.exception.code, "verification_changed")
        self.m.model.objects.create.assert_not_called()

    def test_ineligible_orders_are_refused(self):
        self.m.facts.return_value = cod_sale(payment_method="card")
        with self.assertRaises(Conflict) as ctx:
            cvs.verify(SALE_KEY, self.data(), actor=ACTOR)
        self.assertEqual(ctx.exception.fields["sale"], [cvs.ONLINE_PAYMENT])

    def test_repeated_submission_returns_the_first_record(self):
        self.m.model.objects.filter.return_value.first.return_value = self.record
        record, created = cvs.verify(SALE_KEY, self.data(), actor=ACTOR)
        self.assertFalse(created)
        self.m.model.objects.create.assert_not_called()
        self.record.sale_key = "kent_fine_touch:other"
        with self.assertRaises(Conflict) as ctx:
            cvs.verify(SALE_KEY, self.data(), actor=ACTOR)
        self.assertEqual(ctx.exception.code, "idempotency_conflict")

    def test_a_race_on_the_same_request_returns_the_winner(self):
        self.m.model.objects.create.side_effect = IntegrityError
        self.m.model.objects.filter.return_value.first.side_effect = [None, None, self.record]
        record, created = cvs.verify(SALE_KEY, self.data(), actor=ACTOR)
        self.assertEqual((record, created), (self.record, False))

    def test_a_duplicate_that_committed_while_waiting_for_the_lock_is_returned(self):
        # CORE-08: the key is checked again after the sale lock; the winner's record is returned
        # instead of an amount error computed from figures that already include it.
        self.m.model.objects.filter.return_value.first.side_effect = [None, self.record]
        record, created = cvs.verify(SALE_KEY, self.data(), actor=ACTOR)
        self.assertEqual((record, created), (self.record, False))
        self.m.model.objects.create.assert_not_called()
        self.m.facts.assert_not_called()

    def test_the_same_key_with_other_content_is_refused(self):
        # CORE-09: the first request's fingerprint differs from this one.
        self.m.model.objects.filter.return_value.first.return_value = self.record
        self.m.digest.return_value = "another request"
        with self.assertRaises(Conflict) as ctx:
            cvs.verify(SALE_KEY, self.data(), actor=ACTOR)
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        args, kwargs = self.m.digest.call_args
        self.assertEqual(kwargs["target"], ("business.sale", SALE_KEY))
        self.assertEqual(kwargs["metadata_filter"], {"verification_id": str(VERIFICATION_ID)})

    def test_nothing_is_recorded_before_the_migration(self):
        self.m.available.return_value = False
        with self.assertRaises(cvs.VerificationUnavailable):
            cvs.verify(SALE_KEY, self.data(), actor=ACTOR)

    def lookup(self):
        return self.m.model.objects.select_for_update.return_value.filter.return_value.first

    def test_correction_needs_a_reason_and_voids_once(self):
        with self.assertRaises(DomainError) as ctx:
            cvs.correct(SALE_KEY, VERIFICATION_ID, {"reason": " "}, actor=ACTOR)
        self.assertEqual(ctx.exception.fields["reason"], ["reason_required"])
        self.lookup().return_value = SimpleNamespace(
            **{**vars(self.record), "voided_at": timezone.now()}
        )
        with self.assertRaises(Conflict) as ctx:
            cvs.correct(SALE_KEY, VERIFICATION_ID, {"reason": "wrong amount"}, actor=ACTOR)
        self.assertEqual(ctx.exception.code, "verification_already_corrected")

    def test_replacement_errors_name_the_replacement_fields(self):
        self.lookup().return_value = self.record
        replacement = self.data(reference=" ", request_key=uuid.uuid4())
        with self.assertRaises(DomainError) as ctx:
            cvs.correct(
                SALE_KEY,
                VERIFICATION_ID,
                {"reason": "wrong reference", "replacement": replacement},
                actor=ACTOR,
            )
        self.assertEqual(ctx.exception.fields, {"replacement.reference": ["required"]})
        self.m.model.objects.create.assert_not_called()

    def test_correction_voids_and_replaces_in_one_audited_step(self):
        self.lookup().return_value = self.record
        replacement = self.data(amount=Decimal("15000"), request_key=uuid.uuid4())
        voided, new = cvs.correct(
            SALE_KEY,
            VERIFICATION_ID,
            {"reason": "Courier returned 1,500", "replacement": replacement},
            actor=ACTOR,
        )
        self.assertIsNotNone(voided.voided_at)
        self.assertEqual(voided.void_reason, "Courier returned 1,500")
        self.record.save.assert_called_once_with(
            update_fields=["voided_at", "voided_by", "void_reason"]
        )
        self.assertIs(self.m.model.objects.create.call_args.kwargs["replaces"], self.record)
        self.assertEqual(
            self.m.audit.record.call_args.args[0], "business.collection_verification_corrected"
        )


# --- D-D: refunds ---------------------------------------------------------------------------------
class RefundProtectionTests(SimpleTestCase):
    def summary(self, row, payments=()):
        return financial_actions.financial_summary(row, list(payments))

    def test_a_cash_refund_needs_a_verified_collection(self):
        refund = self.summary(cod_sale())["actions"][financial_actions.CONFIRM_MANUAL_REFUND]
        self.assertEqual((refund["eligible"], refund["reason"]), (False, "collection_not_verified"))

    def test_nothing_collected_means_nothing_to_refund_not_waiting(self):
        row = cod_sale(financial_class="cancelled", collected_amount=Decimal("0"))
        refund = self.summary(row)["actions"][financial_actions.CONFIRM_MANUAL_REFUND]
        self.assertEqual((refund["eligible"], refund["reason"]), (False, "nothing_to_refund"))

    def test_a_cash_refund_never_exceeds_verified_cash_less_refunds(self):
        row = cod_sale(staff_verified_amount=Decimal("10000.00"), has_refund_record=True)
        refunds = [
            {"kind": "refund", "amount": Decimal("-4000.00"), "refund_confirmed": True},
        ]
        refund = self.summary(row, refunds)["actions"][financial_actions.CONFIRM_MANUAL_REFUND]
        self.assertEqual(refund["max_amount"], "6000.00")
        # still sent to the website, never recorded in the CRM: unavailable without its API
        self.assertFalse(refund["available"])

    def test_returned_orders_are_never_taken_as_refunded(self):
        s = self.summary(cod_sale())
        self.assertEqual(s["refunded_amount"], "0.00")
        self.assertEqual(s["refund_status"], "review_needed")

    def test_the_summary_distinguishes_recorded_verified_and_unverified(self):
        s = self.summary(
            cod_sale(
                staff_verified_amount=Decimal("6000.00"),
                verified_collected_amount=Decimal("6000.00"),
                verification_status="partially_verified",
                unverified_amount=Decimal("10500.00"),
            )
        )
        self.assertEqual(s["recorded_paid_amount"], "16500.00")
        self.assertEqual(s["verified_collected_amount"], "6000.00")
        self.assertEqual(s["staff_verified_amount"], "6000.00")
        self.assertEqual(s["unverified_amount"], "10500.00")
        self.assertEqual(s["verification_status"], "partially_verified")


# --- D-A / D-C: API --------------------------------------------------------------------------------
@mock.patch.object(selectors, "channels", return_value=CHANNELS)
class BusinessActionsApiTests(SimpleTestCase):
    def path(self, suffix=""):
        return f"/api/v1/crm/sales/{SALE_KEY}/collection-verifications/{suffix}"

    def body(self):
        return {
            "request_key": str(REQUEST_KEY),
            "amount": "16500.00",
            "collected_at": "2026-12-12T14:00:00Z",
            "collector_name": "Courier",
            "reference": "Receipt 4471",
            "expected_verified_amount": "0.00",
        }

    def test_verification_needs_the_confirmation_permission(self, _channels):
        self.assertEqual(
            call(ADMIN_WITHOUT_CONFIRM, "post", self.path(), self.body()).status_code, 403
        )

    def test_verification_is_recorded_and_the_summary_returned(self, _channels):
        record = SimpleNamespace(pk=VERIFICATION_ID)
        with (
            mock.patch.object(cvs, "verify", return_value=(record, True)) as verify,
            mock.patch.object(cvs, "record_payload", return_value={"id": str(VERIFICATION_ID)}),
            mock.patch.object(
                selectors, "sale_detail", return_value={"financial": {"actions": {}, "x": 1}}
            ),
        ):
            response = call(CONFIRMER, "post", self.path(), self.body())
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data["financial"], {"actions": None, "x": 1})
        data = verify.call_args.args[1]
        self.assertEqual(data["amount"], Decimal("16500.00"))
        self.assertEqual(data["request_key"], REQUEST_KEY)

    def test_correction_route(self, _channels):
        record = SimpleNamespace(pk=VERIFICATION_ID)
        with (
            mock.patch.object(cvs, "correct", return_value=(record, None)) as correct,
            mock.patch.object(cvs, "record_payload", return_value={"id": "x"}),
        ):
            response = call(
                CONFIRMER, "post", self.path(f"{VERIFICATION_ID}/correct/"), {"reason": "typo"}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(correct.call_args.args[1], VERIFICATION_ID)

    def test_correction_route_names_invalid_replacement_fields(self, _channels):
        with mock.patch.object(cvs, "correct") as correct:
            response = call(
                CONFIRMER,
                "post",
                self.path(f"{VERIFICATION_ID}/correct/"),
                {"reason": "typo", "replacement": {"amount": "abc"}},
            )
        self.assertEqual(response.status_code, 400)
        fields = response.data["error"]["fields"]
        self.assertIn("replacement.amount", fields)
        self.assertNotIn("replacement", fields)
        correct.assert_not_called()

    def test_sale_detail_offers_verification_only_to_confirmers(self, _channels):
        def detail(*_args, **_kwargs):
            return {"financial": {"actions": {}, "collection_verification": {"can_verify": False}}}

        with mock.patch.object(selectors, "sale_detail", side_effect=detail):
            allowed = call(CONFIRMER, "get", f"/api/v1/crm/sales/{SALE_KEY}/").data
            refused = call(ADMIN_WITHOUT_CONFIRM, "get", f"/api/v1/crm/sales/{SALE_KEY}/").data
        self.assertTrue(allowed["financial"]["collection_verification"]["can_verify"])
        self.assertFalse(refused["financial"]["collection_verification"]["can_verify"])

    def test_quote_assignment_is_supervision(self, _channels):
        path = "/api/v1/crm/quotes/kent_wnl:quote:41/assign/"
        body = {"owner_id": str(EMPLOYEE_ID), "due_at": "2026-12-28T09:00:00Z"}
        self.assertEqual(call(ADMIN_WITHOUT_CONFIRM, "post", path, body).status_code, 403)
        with (
            mock.patch.object(quote_assignment, "assign") as assign,
            mock.patch.object(selectors, "quote_detail", return_value={"opportunity_id": None}),
            mock.patch.object(quote_assignment, "with_assignments"),
        ):
            response = call(SUPERVISOR, "post", path, body)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(assign.call_args.kwargs["owner_id"], EMPLOYEE_ID)
        self.assertIsNone(assign.call_args.kwargs["expected_owner_id"])

    def test_assigned_employee_opens_only_their_own_request(self, _channels):
        path = "/api/v1/crm/quotes/kent_wnl:quote:41/"
        with (
            mock.patch.object(
                selectors, "quote_detail", return_value={"identity_review": {"id": 1}}
            ),
            mock.patch.object(quote_assignment, "with_assignments"),
            mock.patch.object(quote_assignment, "is_assigned_to", return_value=True),
        ):
            response = call(ASSIGNED_AGENT, "get", path)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.data["identity_review"])
        self.assertFalse(response.data["can_assign"])
        with mock.patch.object(quote_assignment, "is_assigned_to", return_value=False):
            self.assertEqual(call(ASSIGNED_AGENT, "get", path).status_code, 403)


# --- D-C: assignment rules --------------------------------------------------------------------------
class QuoteAssignmentTests(SimpleTestCase):
    def setUp(self):
        self.quotes = mock.patch("apps.channel_sync.quotes.open_quote_opportunity").start()
        self.assign = mock.patch.object(lead_services, "assign_channel_follow_up").start()
        users = mock.patch.object(quote_assignment, "get_user_model").start()
        self.owner = SimpleNamespace(pk=EMPLOYEE_ID)
        users.return_value.objects.filter.return_value.first.return_value = self.owner
        mock.patch.object(quote_assignment.transaction, "atomic").start()
        self.addCleanup(mock.patch.stopall)
        self.opportunity = SimpleNamespace(pk=uuid.uuid4())
        self.due = timezone.now() + timedelta(hours=2)

    def test_first_assignment_opens_the_opportunity_for_the_chosen_employee(self):
        self.quotes.return_value = (self.opportunity, True)
        quote_assignment.assign(
            "kent_wnl:quote:41",
            owner_id=EMPLOYEE_ID,
            due_at=self.due,
            expected_owner_id=None,
            actor=ACTOR,
        )
        self.quotes.assert_called_once_with("41", owner=self.owner, actor=ACTOR)
        kwargs = self.assign.call_args.kwargs
        self.assertTrue(kwargs["first"])
        self.assertEqual(kwargs["expected_owner_id"], EMPLOYEE_ID)

    def test_a_concurrent_first_assignment_is_refused(self):
        self.quotes.return_value = (self.opportunity, False)
        with self.assertRaises(quote_assignment.QuoteAlreadyAssigned):
            quote_assignment.assign(
                "kent_wnl:quote:41",
                owner_id=EMPLOYEE_ID,
                due_at=self.due,
                expected_owner_id=None,
                actor=ACTOR,
            )

    def test_reassignment_carries_the_owner_the_screen_showed(self):
        self.quotes.return_value = (self.opportunity, False)
        previous = uuid.uuid4()
        quote_assignment.assign(
            "kent_wnl:quote:41",
            owner_id=EMPLOYEE_ID,
            due_at=self.due,
            expected_owner_id=previous,
            reason="Holiday cover",
            actor=ACTOR,
        )
        kwargs = self.assign.call_args.kwargs
        self.assertFalse(kwargs["first"])
        self.assertEqual(kwargs["expected_owner_id"], previous)
        self.assertEqual(kwargs["reason"], "Holiday cover")

    def test_only_website_quotation_requests_are_assignable(self):
        with self.assertRaises(DomainError):
            quote_assignment.assign(
                "kent_wnl:order:41",
                owner_id=EMPLOYEE_ID,
                due_at=self.due,
                expected_owner_id=None,
                actor=ACTOR,
            )


class AssignedFollowUpTests(SimpleTestCase):
    def test_assigned_request_is_identifiable_in_the_follow_up_list(self):
        opportunity = SimpleNamespace(
            pk=uuid.uuid4(),
            customer_id=None,
            kind="quote_request",
            status="open",
            contact_name="",
            contact_e164="",
            interest_summary="Executive desk",
            registration="pending",
            is_test=False,
            origin_call_id=None,
            follow_up_due_at=None,
            follow_up_done_at=None,
            created_at=timezone.now(),
            channel_id="kent_wnl",
            channel_reference="41",
        )
        self.assertEqual(
            follow_up_payload(opportunity, timezone.now())["quote_key"], "kent_wnl:quote:41"
        )
        opportunity.kind = "enquiry"
        self.assertIsNone(follow_up_payload(opportunity, timezone.now())["quote_key"])

    def test_owner_must_handle_calls(self):
        with mock.patch("apps.accounts.selectors.active_users_with_permission") as users:
            users.return_value.filter.return_value.exists.return_value = False
            with self.assertRaises(lead_services.OwnerNotEligible):
                lead_services.assign_channel_follow_up(
                    ACTOR,
                    uuid.uuid4(),
                    owner_id=EMPLOYEE_ID,
                    due_at=timezone.now() + timedelta(hours=1),
                    expected_owner_id=EMPLOYEE_ID,
                )
