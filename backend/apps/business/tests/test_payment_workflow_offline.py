# ruff: noqa: E501
"""Payment and collection workflow (owner prompt "Implement Payment & Collection Workflow",
2026-12-17): verified vs recorded collections, completed-sales collections, refunds, the order
financial summary and the staff financial actions (unavailable until a website financial API
exists).

Offline: SQL is checked as text, the Python rules with plain values, and the API with mocked
selectors. The same SQL was run read-only against synthetic rows and the central CRM data
(implementation record, Engineering/integration/payment-collection-workflow.md).
"""

from datetime import date
from decimal import Decimal
from unittest import mock

from django.test import SimpleTestCase

from apps.business import finance, financial_actions, selectors
from apps.business import permissions as p
from apps.business.financial_actions import (
    CONFIRM_COLLECTION,
    CONFIRM_DELIVERY_AND_COLLECTION,
    CONFIRM_MANUAL_REFUND,
)
from apps.business.tests.test_api_offline import ADMIN_PERMS, CHANNELS, call, person
from apps.core.errors import Conflict, DomainError


def squash(sql: str) -> str:
    return " ".join(sql.split())


CONFIRMER = person({*ADMIN_PERMS, p.CONFIRM_PAYMENTS})
ADMIN_WITHOUT_CONFIRM = person(set(ADMIN_PERMS))


def sale(**extra):
    """A website order as the facts row describes it (Kent Fine Touch by default)."""
    values = {
        "sale_key": "kent_fine_touch:o-1",
        "channel_code": "kent_fine_touch",
        "source_system": "kent_fine_touch",
        "source_reference": "1007",
        "net_amount": Decimal("16000.00"),
        "currency": "EGP",
        "financial_class": "confirmed",
        "order_status": "completed",
        "source_order_status": "delivered",
        "payment_method": "cod",
        "payment_status": "unpaid",
        "source_payment_status": "unpaid",
        "collected_amount": Decimal("0"),
        "verified_collected_amount": Decimal("0"),
        "receivable_amount": Decimal("16000.00"),
        "collection_basis": None,
        "has_refund_record": False,
        "is_suspected_test": True,
        "sale_date": date(2026, 12, 10),
    }
    values.update(extra)
    return values


def payment(**extra):
    values = {
        "kind": "payment",
        "amount": Decimal("16500.00"),
        "collected": True,
        "refund_confirmed": False,
        "verification": "recorded_unverified",
        "needs_verification": True,
    }
    values.update(extra)
    return values


class VerifiedCollectionSqlTests(SimpleTestCase):
    def test_gateway_confirmations_are_recognised_once_per_order(self):
        attempts = squash(finance.verified_attempts_sql())
        self.assertIn("SELECT DISTINCT ON (a.order_id)", attempts)
        self.assertIn("ORDER BY a.order_id, a.updated_at DESC NULLS LAST, a.id DESC", attempts)
        facts = squash(finance.facts_sql())
        self.assertIn(
            "a.amount_cents / 100.0, 0, a.amount_cents / 100.0 FROM (SELECT DISTINCT ON", facts
        )

    def test_every_collection_carries_its_evidence_basis(self):
        facts = squash(finance.facts_sql())
        self.assertIn("WHEN b.collected_amount IS NULL OR b.collected_amount <= 0 THEN NULL", facts)
        self.assertIn("WHEN b.source_system = 'historical_import' THEN 'historical_ledger'", facts)
        self.assertIn(
            "WHEN b.gateway_verified_amount >= b.collected_amount THEN 'gateway_verified'", facts
        )
        self.assertIn(
            "WHEN b.verified_collected_amount >= b.collected_amount THEN 'staff_verified'", facts
        )
        self.assertIn("ELSE 'recorded_unverified' END AS collection_basis", facts)
        # historical records keep their B039 rule: no new evidence is required of them
        self.assertIn(
            "CASE WHEN s.source_system <> 'historical_import' THEN coalesce(c.verified_amount, 0) END AS gateway_verified_amount",
            facts,
        )

    def test_completed_sales_collections_count_only_confirmed_sales(self):
        figures = squash(finance.figures_sql())
        self.assertIn(
            "coalesce(sum(s.collected_amount) FILTER (WHERE s.financial_class = 'confirmed' AND s.collected_amount > 0), 0) AS completed_collected_value",
            figures,
        )
        self.assertIn(
            "(count(*) FILTER (WHERE s.financial_class = 'confirmed' AND s.collection_basis = 'recorded_unverified'))::int AS completed_collected_unverified",
            figures,
        )

    def test_payment_records_include_verified_attempts_and_flag_unverified_money(self):
        sql = squash(finance.payment_facts_sql())
        self.assertIn("'kent_wnl:attempt:' || a.id::text", sql)
        self.assertIn("WHEN x.gateway_verified THEN 'gateway_verified'", sql)
        self.assertIn("ELSE 'recorded_unverified' END AS verification", sql)
        # a website flag without verified evidence needs verification; historical rows never do
        self.assertIn(
            "((x.collected AND NOT x.gateway_verified AND x.source_system <> 'historical_import'",
            sql,
        )
        self.assertIn(
            "OR (x.payment_key LIKE 'kent_wnl:order:%%' AND x.payment_status = 'paid' AND (false) IS NOT TRUE AND NOT EXISTS",
            sql,
        )
        figures = squash(finance.payment_figures_sql("true"))
        self.assertIn("AS gross_unverified_value", figures)
        # an order-derived row (amount due) never adds an amount to the records to verify
        self.assertIn(
            "coalesce(sum(p.amount) FILTER (WHERE p.needs_verification AND NOT (p.payment_key LIKE 'kent_wnl:order:%%')), 0) AS payments_to_verify_value",
            figures,
        )


class FigureRuleTests(SimpleTestCase):
    """Python post-processing with the Kent Fine Touch acceptance example as plain values."""

    def kft(self, **extra):
        figures = {
            "confirmed_sales": 2,
            "confirmed_sales_value": Decimal("18500.00"),
            "confirmed_without_amount": 0,
            "completed_collected": 1,
            "completed_collected_value": Decimal("2500.00"),
            "completed_collected_unverified": 1,
            "completed_collected_unknown": 0,
            "receivables_value": Decimal("16000.00"),
            "gross_collections_value": Decimal("19000.00"),
            "gross_unverified": 2,
            "confirmed_refunds_value": Decimal("0"),
            "returned_without_refund_record": 1,
        }
        figures.update(extra)
        return finance.annotate(figures)

    def test_collection_rate_and_average_completed_order(self):
        figures = self.kft()
        self.assertEqual(figures["collection_rate"], "13.5")
        self.assertEqual(figures["average_completed_value"], Decimal("9250.00"))
        self.assertEqual(figures["net_collections_value"], Decimal("19000.00"))

    def test_unverified_records_are_labelled_not_presented_as_verified(self):
        flags = self.kft()["incomplete"]
        for metric in (
            "completed_collected_value",
            "collection_rate",
            "gross_collections_value",
            "net_collections_value",
        ):
            self.assertIn("includes_unverified_records", flags[metric])
        self.assertIn("returned_without_refund_record", flags["net_collections_value"])

    def test_full_refund_scenario(self):
        # Hypothetical: the 16,500 refund of the returned order is genuinely confirmed.
        figures = self.kft(
            confirmed_refunds_value=Decimal("16500.00"), returned_without_refund_record=0
        )
        self.assertEqual(figures["confirmed_sales_value"], Decimal("18500.00"))
        self.assertEqual(figures["gross_collections_value"], Decimal("19000.00"))
        self.assertEqual(figures["net_collections_value"], Decimal("2500.00"))
        self.assertEqual(figures["receivables_value"], Decimal("16000.00"))
        self.assertEqual(figures["completed_collected_value"], Decimal("2500.00"))
        self.assertNotIn(
            "returned_without_refund_record", figures["incomplete"]["net_collections_value"]
        )

    def test_no_rate_or_average_without_completed_sales(self):
        figures = self.kft(confirmed_sales=0, confirmed_sales_value=0, completed_collected_value=0)
        self.assertIsNone(figures["collection_rate"])
        self.assertIsNone(figures["average_completed_value"])

    def test_verified_collections_carry_no_warning(self):
        figures = self.kft(
            completed_collected_unverified=0, gross_unverified=0, returned_without_refund_record=0
        )
        self.assertNotIn("completed_collected_value", figures["incomplete"])
        self.assertNotIn("gross_collections_value", figures["incomplete"])


class FinancialSummaryTests(SimpleTestCase):
    def summary(self, row, payments=()):
        return financial_actions.financial_summary(row, list(payments))

    def test_delivered_unpaid_order_is_an_outstanding_receivable(self):
        s = self.summary(sale())
        self.assertEqual(s["outstanding_amount"], "16000.00")
        self.assertEqual(s["recorded_paid_amount"], "0.00")
        action = s["actions"][CONFIRM_COLLECTION]
        self.assertTrue(action["eligible"])
        self.assertEqual(action["max_amount"], "16000.00")
        # no website financial API: never available, whatever the eligibility
        self.assertFalse(action["available"])
        self.assertEqual(action["unavailable_reason"], "website_integration_unavailable")
        self.assertFalse(s["actions"][CONFIRM_DELIVERY_AND_COLLECTION]["eligible"])
        self.assertEqual(s["actions"][CONFIRM_DELIVERY_AND_COLLECTION]["reason"], "not_in_progress")

    def test_cash_on_delivery_in_progress_can_confirm_delivery_and_collection(self):
        row = sale(financial_class="open", order_status="open", receivable_amount=None)
        s = self.summary(row)
        action = s["actions"][CONFIRM_DELIVERY_AND_COLLECTION]
        self.assertTrue(action["eligible"])
        self.assertEqual(action["max_amount"], "16000.00")
        self.assertFalse(s["actions"][CONFIRM_COLLECTION]["eligible"])
        online = self.summary({**row, "payment_method": "PAYMOB"})
        self.assertEqual(
            online["actions"][CONFIRM_DELIVERY_AND_COLLECTION]["reason"], "not_cash_on_delivery"
        )

    def test_delivery_alone_never_counts_as_collection(self):
        s = self.summary(sale())
        self.assertIsNone(s["collection_basis"])
        self.assertEqual(s["verified_collected_amount"], "0.00")

    def test_returned_order_with_recorded_money_needs_a_refund_decision(self):
        row = sale(
            financial_class="returned",
            collected_amount=Decimal("16500.00"),
            receivable_amount=None,
            collection_basis="recorded_unverified",
            net_amount=Decimal("16500.00"),
        )
        s = self.summary(row, [payment()])
        self.assertEqual(s["refund_status"], "review_needed")
        self.assertEqual(s["outstanding_amount"], None)
        self.assertEqual(s["payments_to_verify"], 1)
        # D-D (2026-12-27): a website "succeeded" flag is not proof that cash was collected, so
        # no cash refund can be confirmed until the collection is verified.
        refund = s["actions"][CONFIRM_MANUAL_REFUND]
        self.assertFalse(refund["eligible"])
        self.assertEqual(refund["reason"], "collection_not_verified")
        self.assertEqual(s["manual_refundable_amount"], "0.00")
        verified = self.summary({**row, "staff_verified_amount": Decimal("16500.00")}, [payment()])[
            "actions"
        ][CONFIRM_MANUAL_REFUND]
        self.assertTrue(verified["eligible"])
        self.assertEqual(verified["max_amount"], "16500.00")

    def test_cash_refund_is_limited_to_the_verified_cash(self):
        row = sale(
            financial_class="returned",
            collected_amount=Decimal("16500.00"),
            net_amount=Decimal("16500.00"),
            staff_verified_amount=Decimal("5000.00"),
        )
        s = self.summary(row, [payment()])
        self.assertEqual(s["actions"][CONFIRM_MANUAL_REFUND]["max_amount"], "5000.00")
        self.assertEqual(s["manual_refundable_amount"], "5000.00")

    def test_full_refund_leaves_nothing_refundable(self):
        row = sale(
            financial_class="returned",
            collected_amount=Decimal("16500.00"),
            has_refund_record=True,
            staff_verified_amount=Decimal("16500.00"),
        )
        refund = payment(
            kind="refund",
            amount=Decimal("-16500.00"),
            collected=False,
            refund_confirmed=True,
            needs_verification=False,
        )
        s = self.summary(row, [payment(), refund])
        self.assertEqual(s["refunded_amount"], "16500.00")
        self.assertEqual(s["refund_status"], "refunded")
        self.assertEqual(s["manual_refundable_amount"], "0.00")
        self.assertFalse(s["actions"][CONFIRM_MANUAL_REFUND]["eligible"])
        self.assertEqual(s["actions"][CONFIRM_MANUAL_REFUND]["reason"], "nothing_to_refund")

    def test_partial_refund_limits_the_next_refund(self):
        row = sale(
            financial_class="returned",
            collected_amount=Decimal("16500.00"),
            has_refund_record=True,
            staff_verified_amount=Decimal("16500.00"),
        )
        refund = payment(
            kind="refund",
            amount=Decimal("-6500.00"),
            collected=False,
            refund_confirmed=True,
            needs_verification=False,
        )
        s = self.summary(row, [payment(), refund])
        self.assertEqual(s["refund_status"], "partly_refunded")
        self.assertEqual(s["actions"][CONFIRM_MANUAL_REFUND]["max_amount"], "10000.00")

    def test_gateway_payments_are_never_refunded_from_the_crm(self):
        row = sale(
            sale_key="kent_wnl:14",
            channel_code="kent_wnl",
            source_system="kent_wnl",
            payment_method="PAYMOB",
            payment_status="paid",
            collected_amount=Decimal("8520.00"),
            verified_collected_amount=Decimal("8520.00"),
            receivable_amount=Decimal("0"),
            collection_basis="gateway_verified",
        )
        s = self.summary(row, [payment(verification="gateway_verified", needs_verification=False)])
        self.assertEqual(s["verified_collected_amount"], "8520.00")
        self.assertEqual(s["payments_to_verify"], 0)
        self.assertFalse(s["actions"][CONFIRM_MANUAL_REFUND]["eligible"])
        self.assertEqual(
            s["actions"][CONFIRM_MANUAL_REFUND]["reason"], "online_refund_through_gateway"
        )
        # online payments are never confirmed by staff: gateway evidence verifies them (D-A)
        self.assertFalse(s["actions"][CONFIRM_COLLECTION]["eligible"])
        self.assertEqual(s["actions"][CONFIRM_COLLECTION]["reason"], "not_cash_on_delivery")
        self.assertFalse(s["collection_verification"]["applies"])
        self.assertEqual(
            s["collection_verification"]["reason"], "online_payment_verified_automatically"
        )

    def test_paid_flag_without_verified_amount_is_not_money_received(self):
        row = sale(
            sale_key="kent_wnl:14",
            channel_code="kent_wnl",
            source_system="kent_wnl",
            payment_status="paid",
            collected_amount=None,
            receivable_amount=None,
        )
        s = self.summary(row)
        self.assertTrue(s["paid_without_verified_amount"])
        self.assertIsNone(s["recorded_paid_amount"])
        self.assertEqual(s["actions"][CONFIRM_COLLECTION]["reason"], "payment_evidence_missing")

    def test_historical_sales_have_no_website_actions(self):
        row = sale(
            sale_key="historical_import:1",
            channel_code=None,
            source_system="historical_import",
            collected_amount=Decimal("100"),
            verified_collected_amount=None,
        )
        s = self.summary(row)
        self.assertIsNone(s["verified_collected_amount"])
        for state in s["actions"].values():
            self.assertFalse(state["eligible"])
            self.assertEqual(state["reason"], "not_website_order")


class ValidationTests(SimpleTestCase):
    def setUp(self):
        self.summary = financial_actions.financial_summary(sale(), [])

    def data(self, **extra):
        values = {
            "idempotency_key": "key-00000001",
            "amount": Decimal("16000.00"),
            "occurred_on": date(2026, 12, 11),
            "method": "cash",
            "reference": "receipt 7",
            "note": "",
        }
        values.update(extra)
        return values

    def check(self, action=CONFIRM_COLLECTION, **extra):
        financial_actions.validate(
            action,
            self.summary,
            self.data(**extra),
            sale_date=date(2026, 12, 10),
            today=date(2026, 12, 17),
        )

    def test_valid_collection_passes(self):
        self.check()

    def test_amount_cannot_exceed_the_outstanding_amount(self):
        with self.assertRaises(DomainError) as ctx:
            self.check(amount=Decimal("16000.01"))
        self.assertEqual(ctx.exception.fields["amount"], ["exceeds_outstanding"])

    def test_amount_must_be_positive(self):
        with self.assertRaises(DomainError) as ctx:
            self.check(amount=Decimal("0"))
        self.assertEqual(ctx.exception.fields["amount"], ["must_be_positive"])

    def test_dates_must_be_real(self):
        with self.assertRaises(DomainError) as ctx:
            self.check(occurred_on=date(2026, 12, 18))
        self.assertEqual(ctx.exception.fields["occurred_on"], ["in_future"])
        with self.assertRaises(DomainError) as ctx:
            self.check(occurred_on=date(2026, 12, 9))
        self.assertEqual(ctx.exception.fields["occurred_on"], ["before_order"])

    def test_reference_or_note_and_a_known_method_are_required(self):
        with self.assertRaises(DomainError) as ctx:
            self.check(reference=" ", note="", method="cheque")
        self.assertEqual(ctx.exception.fields["reference"], ["reference_or_note_required"])
        self.assertEqual(ctx.exception.fields["method"], ["invalid_choice"])

    def test_ineligible_actions_are_refused(self):
        with self.assertRaises(Conflict) as ctx:
            self.check(action=CONFIRM_MANUAL_REFUND)
        self.assertEqual(ctx.exception.code, "action_not_eligible")
        self.assertEqual(ctx.exception.fields["action"], ["nothing_to_refund"])


class FakePort:
    def __init__(self):
        self.commands = []

    def submit(self, command):
        self.commands.append(command)
        return "WEB-1"


class SubmitTests(SimpleTestCase):
    def detail(self):
        row = sale()
        return {"sale": row, "financial": financial_actions.financial_summary(row, [])}

    def data(self):
        return {
            "idempotency_key": "key-00000001",
            "amount": Decimal("16000"),
            "occurred_on": date(2026, 12, 11),
            "method": "cash",
            "reference": "receipt 7",
            "note": "",
        }

    def test_unavailable_integration_records_and_queues_nothing(self):
        with (
            mock.patch.object(selectors, "sale_detail", return_value=self.detail()),
            mock.patch.object(financial_actions, "audit_record") as audit,
            self.assertRaises(financial_actions.IntegrationUnavailable) as ctx,
        ):
            financial_actions.submit(
                "kent_fine_touch:o-1", CONFIRM_COLLECTION, self.data(), actor=CONFIRMER
            )
        self.assertEqual(ctx.exception.status_code, 503)
        self.assertEqual(ctx.exception.code, "website_integration_unavailable")
        audit.assert_not_called()

    def test_connected_website_receives_one_idempotent_command_and_it_is_audited(self):
        port = FakePort()
        actor = person(
            set(), pk=7, get_full_name=lambda: "Staff Member", get_username=lambda: "staff"
        )
        with (
            mock.patch.object(selectors, "sale_detail", return_value=self.detail()),
            mock.patch.object(financial_actions, "channel_port", return_value=port),
            mock.patch.object(financial_actions, "audit_record") as audit,
        ):
            result = financial_actions.submit(
                "kent_fine_touch:o-1", CONFIRM_COLLECTION, self.data(), actor=actor
            )
        self.assertEqual(result["status"], "accepted_by_website")
        self.assertEqual(len(port.commands), 1)
        command = port.commands[0]
        self.assertEqual(command.idempotency_key, "key-00000001")
        self.assertEqual(command.amount, "16000.00")
        self.assertEqual(command.order_id, "o-1")
        self.assertEqual(command.employee_id, "7")
        self.assertEqual(command.expected_collected_amount, "0.00")
        audit.assert_called_once()
        self.assertEqual(audit.call_args.args[0], "business.financial_action")


@mock.patch.object(selectors, "channels", return_value=CHANNELS)
class FinancialActionApiTests(SimpleTestCase):
    URL = "/api/v1/crm/sales/kent_fine_touch:o-1/financial-actions/confirm_collection/"
    BODY = {
        "idempotency_key": "key-00000001",
        "amount": "16000.00",
        "occurred_on": "2026-12-11",
        "method": "cash",
        "reference": "receipt 7",
    }

    def test_permission_is_required(self, _channels):
        self.assertEqual(call(ADMIN_WITHOUT_CONFIRM, "post", self.URL, self.BODY).status_code, 403)

    def test_unavailable_integration_is_reported_never_success(self, _channels):
        row = sale()
        detail = {"sale": row, "financial": financial_actions.financial_summary(row, [])}
        with mock.patch.object(selectors, "sale_detail", return_value=detail):
            response = call(CONFIRMER, "post", self.URL, self.BODY)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["error"]["code"], "website_integration_unavailable")

    def test_input_is_validated(self, _channels):
        response = call(CONFIRMER, "post", self.URL, {**self.BODY, "amount": "abc"})
        self.assertEqual(response.status_code, 400)

    def test_unknown_actions_do_not_resolve(self, _channels):
        from django.urls import Resolver404, resolve

        with self.assertRaises(Resolver404):
            resolve(
                "/api/v1/crm/sales/kent_fine_touch:o-1/financial-actions/initiate_gateway_refund/"
            )

    def test_sale_detail_shows_actions_only_to_authorised_staff(self, _channels):
        row = sale()

        def detail(*_a, **_k):
            return {
                "sale": row,
                "identity_review": None,
                "financial": financial_actions.financial_summary(row, []),
            }

        with mock.patch.object(selectors, "sale_detail", side_effect=detail):
            hidden = call(ADMIN_WITHOUT_CONFIRM, "get", "/api/v1/crm/sales/kent_fine_touch:o-1/")
            shown = call(CONFIRMER, "get", "/api/v1/crm/sales/kent_fine_touch:o-1/")
        self.assertIsNone(hidden.data["financial"]["actions"])
        self.assertEqual(hidden.data["financial"]["outstanding_amount"], "16000.00")
        self.assertFalse(shown.data["financial"]["actions"][CONFIRM_COLLECTION]["available"])


class DrillFilterTests(SimpleTestCase):
    def capture(self, fn, **kwargs):
        seen = []
        with (
            mock.patch.object(
                selectors,
                "paged",
                side_effect=lambda sql, *a, **k: seen.append(sql) or {"results": []},
            ),
            mock.patch.object(
                selectors, "one", side_effect=lambda sql, *a, **k: seen.append(sql) or {}
            ),
            mock.patch.object(
                selectors, "rows", side_effect=lambda sql, *a, **k: seen.append(sql) or []
            ),
        ):
            fn(**kwargs)
        return squash(seen[0])

    def test_completed_collected_and_refund_review_filters(self):
        base = {"channel": None, "source": "all", "date_from": None, "date_to": None}
        sql = self.capture(selectors.sales, collection="completed_collected", **base)
        self.assertIn("s.financial_class = 'confirmed' AND s.collected_amount > 0", sql)
        sql = self.capture(selectors.sales, collection="refund_review", **base)
        self.assertIn(
            "s.financial_class = 'returned' AND s.collected_amount > 0 AND NOT s.has_refund_record",
            sql,
        )

    def test_payments_to_verify_filter(self):
        sql = self.capture(
            selectors.payments,
            channel=None,
            source="all",
            date_from=None,
            date_to=None,
            basis="to_verify",
        )
        self.assertIn("AND p.needs_verification", sql)

    def test_open_quotation_requests(self):
        sql = self.capture(selectors.quote_requests, channel=None, open_only=True)
        self.assertIn("upper(coalesce(q.source_status, '')) NOT IN ('WON', 'LOST')", sql)
        work = self.capture(selectors.work_counts, channel=None)
        self.assertIn(
            "AND upper(coalesce(q.source_status, '')) NOT IN ('WON', 'LOST'))::int AS quote_requests_open",
            work,
        )
