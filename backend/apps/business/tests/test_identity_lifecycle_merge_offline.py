# ruff: noqa: E501, S608
"""Customer identity, lifecycle, historical reconciliation and customer merge (B042 / T030, owner
prompt "Implement Customer Identity, Lifecycle, Historical Reconciliation and Customer Merge",
2026-12-28).

Offline: rules, SQL text and API wiring with mocks; no query reaches a database. The
database-backed scenarios (merge execution, read-through views, reconciliation on real rows)
are in test_identity_lifecycle_merge_db.py, tagged `cloud`, and are BLOCKED until an isolated
database is approved.
"""

import uuid
from collections import Counter
from contextlib import nullcontext
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.business import finance, interactions, lifecycle, merge, selectors
from apps.business import permissions as p
from apps.business.tests.test_api_offline import ADMIN_PERMS, call, person
from apps.channel_sync import identity
from apps.core.errors import Conflict, DomainError
from apps.crm import review_services
from apps.crm import vocabulary as cv

SOURCE = uuid.UUID("0190c0de-0000-7000-8000-0000000000a1")
TARGET = uuid.UUID("0190c0de-0000-7000-8000-0000000000a2")
MERGER = person({*ADMIN_PERMS, p.MERGE_CUSTOMERS})
ADMIN_WITHOUT_MERGE = person(ADMIN_PERMS)


def squash(sql: str) -> str:
    return " ".join(sql.split())


def _identity(**extra):
    values = {
        "channel": "kent_wnl",
        "reference_type": "order_contact",
        "external_id": "14",
        "entity": "order",
        "name": "Sample Person",
        "phone_raw": "01012345678",
        "email_raw": "",
    }
    values.update(extra)
    return identity.Identity(**values)


def _decide(ident, phone_owners=(), email_owners=(), customer=None):
    contact_qs = mock.Mock()
    contact_qs.filter.return_value.values_list.return_value = list(phone_owners)
    customer_qs = mock.Mock()
    customer_qs.filter.return_value.only.return_value.first.return_value = customer
    with (
        mock.patch.object(identity, "ContactPoint", SimpleNamespace(objects=contact_qs)),
        mock.patch.object(identity, "Customer", SimpleNamespace(objects=customer_qs)),
        mock.patch.object(identity, "_email_owners", return_value=set(email_owners)),
    ):
        return identity.decide(ident)


def _owner(name="Sample Person", status="active"):
    return SimpleNamespace(status=status, full_name=name, organization_name="")


# --- §1 identity: no automatic test classification ----------------------------------------------
class NoTestClassificationTests(SimpleTestCase):
    """Final B042 owner decision (2026-12-28): every record is an ordinary business record."""

    def test_test_words_emails_and_domains_never_change_the_decision(self):
        for name, email in (
            ("test user", "demo@example.com"),
            ("Demo Customer", "test@example.org"),
            ("تجربة", "sample.demo@example.net"),
        ):
            with self.subTest(name=name):
                self.assertEqual(_decide(_identity(name=name, email_raw=email)).action, "create")
                decision = _decide(
                    _identity(name=name, email_raw=email), [SOURCE], customer=_owner(name)
                )
                self.assertEqual((decision.action, decision.customer_id), ("link", SOURCE))

    def test_no_classifier_remains(self):
        for name in ("has_test_signs", "test_suspicion", "_test_flag"):
            self.assertFalse(hasattr(identity, name), name)
        self.assertFalse(hasattr(review_services, "flag_suspected_test"))
        self.assertNotIn("local_origin", identity.Identity.__dataclass_fields__)

    def test_staff_test_marks_no_longer_skip_records(self):
        """pending_identities ignores crm.confirmed_test_record (no ConfirmedTestRecord use)."""
        self.assertFalse(hasattr(identity, "ConfirmedTestRecord"))

    def test_new_test_marks_are_refused(self):
        with self.assertRaises(DomainError) as raised:
            review_services.mark_test_record(
                channel="kent_wnl", entity="order", source_pk="14", reason="x", actor=None
            )
        self.assertEqual(raised.exception.code, "test_classification_retired")

    def test_quote_opportunities_are_never_test_records(self):
        from apps.channel_sync import quotes

        self.assertFalse(hasattr(quotes, "ConfirmedTestRecord"))


# --- §3 identity: phone matching without duplicates -----------------------------------------------
class PhoneMatchingTests(SimpleTestCase):
    def test_differently_spelled_name_links_to_the_phone_owner(self):
        decision = _decide(_identity(name="Sample Person"), [SOURCE], customer=_owner("Mona Samir"))
        self.assertEqual((decision.action, decision.customer_id), ("link", SOURCE))
        self.assertEqual(decision.evidence, ("phone_match", "name_differs"))

    def test_same_name_links_with_phone_evidence_only(self):
        decision = _decide(_identity(), [SOURCE], customer=_owner("sample"))
        self.assertEqual(decision.evidence, ("phone_match",))

    def test_genuine_conflicts_are_reviewed_never_linked_or_created(self):
        cases = (
            ("multiple_candidates", dict(phone_owners=[SOURCE, TARGET])),
            (
                "conflicting_evidence",
                dict(phone_owners=[SOURCE], customer=_owner(status="archived")),
            ),
            (
                "email_on_other_customer",
                dict(phone_owners=[SOURCE], email_owners=[TARGET], customer=_owner()),
            ),
            ("email_on_other_customer", dict(email_owners=[TARGET])),
        )
        for reason, kwargs in cases:
            with self.subTest(reason=reason):
                decision = _decide(_identity(email_raw="a@example.com"), **kwargs)
                self.assertEqual((decision.action, decision.reason), ("review", reason))
                self.assertIsNone(decision.customer_id)
        self.assertEqual(_decide(_identity(phone_raw="")).reason, "phone_missing")

    def test_existing_unlinked_orders_are_included(self):
        queries = {(c, r): sql for c, r, _e, sql in identity._QUERIES}
        kft = queries[("kent_fine_touch", "order_contact")]
        self.assertIn("o.customer_id IS NULL OR NOT EXISTS", kft)
        self.assertIn("a.sync_deleted_at IS NULL", kft)
        self.assertNotIn("o.sync_deleted_at IS NULL", kft)
        self.assertNotIn("sync_deleted_at", queries[("kent_wnl", "order_contact")])
        # Accounts and quotation requests: live rows only.
        self.assertIn("sync_deleted_at IS NULL", queries[("kent_fine_touch", "customer_account")])
        self.assertIn("sync_deleted_at IS NULL", queries[("kent_wnl", "quote_contact")])


class ResolveTests(SimpleTestCase):
    """resolve(): link or create under the normal rules; retired reviews are closed or turned
    into the genuine conflict."""

    def _resolve(self, ident, decision, *, closed=False):
        with (
            mock.patch.object(identity, "pending_identities", return_value=[ident]),
            mock.patch.object(identity, "decide", return_value=decision),
            mock.patch.object(identity, "save_baseline"),
            mock.patch.object(identity, "create_customer_for", return_value=TARGET) as create,
            mock.patch.object(identity.crm_services, "link_external_reference") as link,
            mock.patch.object(
                identity.review_services, "close_superseded_review", return_value=closed
            ) as close,
            mock.patch.object(identity.review_services, "open_or_update_review") as review,
            mock.patch.object(identity.transaction, "atomic", return_value=nullcontext()),
        ):
            outcome = identity.resolve()
        return outcome, SimpleNamespace(create=create, link=link, close=close, review=review)

    def test_create_and_link_close_a_retired_review(self):
        outcome, calls = self._resolve(_identity(), identity.Decision("create"), closed=True)
        self.assertEqual(outcome, Counter({"create:review_closed": 1}))
        self.assertEqual(calls.close.call_args.kwargs["status"], "created")
        self.assertEqual(calls.close.call_args.kwargs["customer_id"], TARGET)
        outcome, calls = self._resolve(
            _identity(),
            identity.Decision("link", customer_id=SOURCE, evidence=("phone_match", "name_differs")),
        )
        self.assertEqual(outcome, Counter({"link:name_differs": 1}))
        self.assertEqual(calls.link.call_args.args[0], SOURCE)
        self.assertEqual(calls.close.call_args.kwargs["status"], "linked")
        calls.review.assert_not_called()

    def test_genuine_conflicts_stay_in_review(self):
        outcome, calls = self._resolve(
            _identity(),
            identity.Decision(
                "review", reason="email_on_other_customer", candidates=(SOURCE,), evidence=("x",)
            ),
        )
        self.assertEqual(outcome, Counter({"review:email_on_other_customer": 1}))
        calls.create.assert_not_called()
        calls.link.assert_not_called()
        kwargs = calls.review.call_args.kwargs
        self.assertEqual(kwargs["candidates"], [str(SOURCE)])
        self.assertEqual(kwargs["evidence"], {"signals": ["x"]})

    def test_preview_writes_nothing_and_names_no_one(self):
        review_qs = mock.Mock()
        review_qs.filter.return_value.values_list.return_value = [
            ("kent_wnl", "order_contact", "15")
        ]
        with (
            mock.patch.object(
                identity,
                "pending_identities",
                return_value=[_identity(), _identity(external_id="15")],
            ),
            mock.patch.object(identity, "IdentityReview", SimpleNamespace(objects=review_qs)),
            mock.patch.object(identity, "decide", return_value=identity.Decision("create")),
            mock.patch.object(identity, "create_customer_for") as create,
        ):
            outcome = identity.preview()
        create.assert_not_called()
        self.assertEqual(
            outcome,
            Counter(
                {
                    "kent_wnl:order_contact:create": 1,
                    "kent_wnl:order_contact:create:reprocessed_review": 1,
                }
            ),
        )


class LinkedReviewTests(SimpleTestCase):
    def test_a_captured_record_cannot_be_linked_or_created_again(self):
        review = SimpleNamespace(
            source_system_id="kent_wnl", reference_type="order_contact", external_id="14"
        )
        with (
            mock.patch.object(review_services, "is_linked", return_value=True),
            self.assertRaises(Conflict) as raised,
        ):
            review_services.refuse_if_linked(review)
        self.assertEqual(raised.exception.code, "record_already_linked")
        with mock.patch.object(review_services, "is_linked", return_value=False):
            review_services.refuse_if_linked(review)  # no error

    def test_pending_identities_reprocess_retired_reviews_only(self):
        review_qs = mock.Mock()
        review_qs.exclude.return_value.values_list.return_value = []
        empty = mock.Mock()
        empty.filter.return_value.values_list.return_value = []
        with (
            mock.patch.object(identity, "ExternalReference", SimpleNamespace(objects=empty)),
            mock.patch.object(identity, "IdentityReview", SimpleNamespace(objects=review_qs)),
            mock.patch.object(identity, "_QUERIES", ()),
            mock.patch.object(identity, "connection"),
        ):
            identity.pending_identities()
        self.assertEqual(
            review_qs.exclude.call_args.kwargs,
            {"status": cv.REVIEW_OPEN, "reason__in": cv.SUPERSEDED_REVIEW_REASONS},
        )
        self.assertEqual(
            cv.SUPERSEDED_REVIEW_REASONS, ("suspected_test_record", "name_conflict_for_phone")
        )

    def test_a_retired_review_becomes_the_genuine_conflict(self):
        existing = SimpleNamespace(reason="name_conflict_for_phone", save=mock.Mock())
        qs = mock.Mock()
        qs.select_for_update.return_value.filter.return_value.first.return_value = existing
        with (
            mock.patch.object(review_services, "IdentityReview", SimpleNamespace(objects=qs)),
            mock.patch.object(review_services.transaction, "atomic", return_value=nullcontext()),
        ):
            review_services.open_or_update_review(
                source_system="kent_wnl",
                reference_type="order_contact",
                external_id="14",
                reason="email_on_other_customer",
                candidates=[str(SOURCE)],
            )
            self.assertEqual(existing.reason, "email_on_other_customer")
            with self.assertRaises(DomainError):
                review_services.open_or_update_review(
                    source_system="kent_wnl",
                    reference_type="order_contact",
                    external_id="14",
                    reason="suspected_test_record",
                )
        with self.assertRaises(DomainError):
            review_services.close_superseded_review(
                source_system="kent_wnl",
                reference_type="order_contact",
                external_id="14",
                customer_id=SOURCE,
                status="dismissed",
            )


# --- §2 lifecycle and §4 payments ----------------------------------------------------------------
class PurchaseClassificationTests(SimpleTestCase):
    """A purchase is a completed and confirmed sale; payment evidence is a separate dimension."""

    def setUp(self):
        self.sql = squash(finance.facts_sql(verifications=True))

    def _column(self, name):
        start = self.sql.index("AS is_qualifying_purchase,")
        return self.sql[start : self.sql.index(f"AS {name},")]

    def test_purchase_excludes_registers_tests_returns_and_zero_amounts(self):
        purchase = self._column("is_purchase")
        for part in (
            "b.customer_id IS NOT NULL",
            "NOT b.is_register_record",
            "b.is_confirmed_sale",
            "b.source_payment_status IS DISTINCT FROM 'returned'",
            "coalesce(b.gross_amount, 0) > 0",
            "ELSE b.financial_class = 'confirmed'",
        ):
            with self.subTest(part=part):
                self.assertIn(part, purchase)
        self.assertNotIn("source_payment_status = 'paid'", purchase)
        self.assertNotIn("is_suspected_test", purchase)

    def test_payment_classification_is_unchanged_without_a_settlement(self):
        # Unknown or unpaid historical payment is never confirmed or collected unless an active,
        # owner-approved settlement row exists for that sale (none before the run).
        sql = squash(finance.facts_sql(verifications=True, settlements="none"))
        self.assertIn(
            "WHEN 'paid' THEN CASE WHEN s.gross_amount > 0 THEN 'confirmed' ELSE 'unclassified' END "
            "WHEN 'not_paid' THEN 'not_paid' ELSE 'payment_unknown' END END",
            sql,
        )
        self.assertIn("settled AS (SELECT NULL::text AS sale_key WHERE false", sql)
        self.assertIn(
            "(b.financial_class = 'confirmed' AND b.customer_id IS NOT NULL) AS is_qualifying_purchase",
            sql,
        )

    def test_online_payment_is_verified_only_from_gateway_evidence(self):
        self.assertIn("WHERE a.state IN ('PAID')", self.sql)
        self.assertIn(
            "WHEN b.gateway_verified_amount >= b.collected_amount THEN 'gateway_verified'", self.sql
        )
        # COD (unpaid at the website) stays receivable until a verified collection exists.
        self.assertIn(
            "WHEN b.payment_status IN ('unpaid', 'failed') THEN greatest(b.net_amount - b.collected_amount, 0)",
            self.sql,
        )
        self.assertIn(
            "p.source_system = 'engagement_center' AND p.kind = 'payment' AND p.source_status = 'verified'",
            self.sql,
        )


class LifecycleRuleTests(SimpleTestCase):
    def test_one_purchase_is_a_customer_two_are_a_repeat_customer(self):
        self.assertIsNone(lifecycle.target_stage(0))
        self.assertEqual(lifecycle.target_stage(1), cv.STAGE_CUSTOMER)
        self.assertEqual(lifecycle.target_stage(2), cv.STAGE_REPEAT_CUSTOMER)
        self.assertEqual(lifecycle.target_stage(5), cv.STAGE_REPEAT_CUSTOMER)

    def test_every_source_counts_with_the_same_rule(self):
        sql = squash(lifecycle._QUALIFYING)
        self.assertIn("WHERE s.is_purchase AND NOT s.is_test", sql)
        self.assertNotIn("source_system <> 'historical_import' ) > 0", sql)

    @override_settings(CRM_CHANNEL_LIFECYCLE_ENABLED=True)
    def test_activation_needs_the_historical_evidence_operation(self):
        with (
            mock.patch.object(lifecycle, "operation_installed", return_value=True),
            mock.patch.object(lifecycle, "evidence_installed", return_value=False),
        ):
            self.assertFalse(lifecycle.is_active())
        with (
            mock.patch.object(lifecycle, "operation_installed", return_value=True),
            mock.patch.object(lifecycle, "evidence_installed", return_value=True),
        ):
            self.assertTrue(lifecycle.is_active())

    def test_historical_purchases_are_accepted_as_evidence(self):
        import importlib

        m = importlib.import_module("apps.crm.migrations.0010_customer_merge_and_purchase_evidence")
        self.assertIn("historical_import", m.NEW_CHECK)
        self.assertIn(m.NEW_CHECK, m.RECORD_CHANNEL_PURCHASE)
        self.assertNotIn(m.OLD_CHECK, m.RECORD_CHANNEL_PURCHASE)


class ReconciliationTests(SimpleTestCase):
    """§3 on synthetic data: unknown-payment historical sales advance the stage; customers with
    only register rows or a return stay leads; the financial totals are reported unchanged."""

    LEAD_UNKNOWN = "00000000-0000-0000-0000-000000000001"  # one unknown-payment sale
    LEAD_TWO = "00000000-0000-0000-0000-000000000002"  # two unknown-payment sales
    CUSTOMER_TWO = "00000000-0000-0000-0000-000000000003"  # customer with a second sale
    REPEAT = "00000000-0000-0000-0000-000000000004"  # already repeat

    def _evaluation(self, cid, stage, purchases):
        return lifecycle.Evaluation(
            customer_id=uuid.UUID(cid),
            current_stage=stage,
            status=cv.ACTIVE,
            purchases=purchases,
            website_purchases=0,
            evidence_reference="historical_import:1",
        )

    def test_before_and_after(self):
        cursor = mock.MagicMock()
        cursor.__enter__.return_value = cursor
        answers = iter(
            [
                [  # stages before
                    ("historical_import", "customer", 2),
                    ("historical_import", "lead", 5),
                    ("historical_import", "repeat_customer", 1),
                ],
                [("historical_import", "unknown", "payment_unknown", 3, 300, None)],
                [("payment_unknown", 3, 300, None, None)],
                [
                    (self.LEAD_UNKNOWN, "historical_import"),
                    (self.LEAD_TWO, "historical_import"),
                    (self.CUSTOMER_TWO, "historical_import"),
                    (self.REPEAT, "historical_import"),
                ],
            ]
        )
        cursor.fetchall.side_effect = lambda: next(answers)
        evaluations = [
            self._evaluation(self.LEAD_UNKNOWN, "lead", 1),
            self._evaluation(self.LEAD_TWO, "lead", 2),
            self._evaluation(self.CUSTOMER_TWO, "customer", 2),
            self._evaluation(self.REPEAT, "repeat_customer", 3),
        ]
        with (
            mock.patch.object(lifecycle, "connection", SimpleNamespace(cursor=lambda: cursor)),
            mock.patch.object(lifecycle, "evaluate", return_value=evaluations),
            mock.patch.object(lifecycle, "is_active", return_value=False),
        ):
            report = lifecycle.reconciliation_report()
        self.assertEqual(
            report["moves"],
            {"lead->customer": 1, "lead->repeat_customer": 1, "customer->repeat_customer": 1},
        )
        self.assertEqual(report["customers_to_advance"], 3)
        self.assertEqual(report["stages_not_backed_by_purchases"], 0)
        after = {r["stage"]: r["customers"] for r in report["customers_after"]}
        # Leads without a purchase (register rows only, returns) stay leads: 5 - 2 = 3.
        self.assertEqual(after, {"customer": 2, "lead": 3, "repeat_customer": 3})
        self.assertEqual(report["financial_totals_by_class"][0]["collected_amount"], None)
        self.assertIs(report["active"], False)


# --- §5 merge ------------------------------------------------------------------------------------
def _customer(cid, *, status="active", stage="lead", kind="individual", version=1):
    return {
        "id": cid,
        "customer_type": kind,
        "full_name": "Sample",
        "organization_name": "",
        "display_name": "Sample",
        "status": status,
        "lifecycle_stage": stage,
        "version": version,
        "merged_into_id": None,
    }


class MergePreviewTests(SimpleTestCase):
    def _preview(self, source, target, *, installed=True, overlap=(), reviews=0):
        customers = {SOURCE: source, TARGET: target}
        with (
            mock.patch.object(merge, "_customer", side_effect=lambda cid: customers[cid]),
            mock.patch.object(merge, "_merge_available", return_value=installed),
            mock.patch.object(merge, "_website_account_overlap", return_value=list(overlap)),
            mock.patch.object(merge, "_shared_contacts", return_value={}),
            mock.patch.object(
                merge,
                "relationship_counts",
                side_effect=lambda cid: {"open_identity_reviews": reviews if cid == SOURCE else 0},
            ),
        ):
            return merge.preview(SOURCE, TARGET)

    def test_clean_preview_has_no_blockers_and_the_later_stage(self):
        data = self._preview(_customer(SOURCE, stage="customer"), _customer(TARGET))
        self.assertEqual(data["blockers"], [])
        self.assertEqual(data["resulting_stage"], "customer")

    def test_blockers(self):
        data = self._preview(
            _customer(SOURCE, status="merged"),
            _customer(TARGET, status="archived"),
            installed=False,
        )
        self.assertEqual(
            data["blockers"],
            ["source_already_merged", "target_not_active", "merge_not_installed"],
        )

    def test_warnings(self):
        data = self._preview(
            _customer(SOURCE, kind="business"),
            _customer(TARGET),
            overlap=["kent_wnl"],
            reviews=1,
        )
        self.assertEqual(
            data["warnings"],
            ["different_customer_type", "both_have_website_accounts", "open_identity_reviews"],
        )

    def test_same_customer_is_blocked(self):
        with (
            mock.patch.object(merge, "_customer", return_value=_customer(SOURCE)),
            mock.patch.object(merge, "_merge_available", return_value=True),
            mock.patch.object(merge, "_website_account_overlap", return_value=[]),
            mock.patch.object(merge, "_shared_contacts", return_value={}),
            mock.patch.object(merge, "relationship_counts", return_value={}),
        ):
            self.assertIn("same_customer", merge.preview(SOURCE, SOURCE)["blockers"])


class MergeServiceTests(SimpleTestCase):
    def test_reason_is_mandatory_and_bounded(self):
        for reason in ("", "   ", "too short"):
            with self.subTest(reason=reason), self.assertRaises(DomainError) as raised:
                merge.validate_reason(reason)
            self.assertEqual(raised.exception.code, "reason_required")
        with self.assertRaises(DomainError):
            merge.validate_reason("x" * (cv.MERGE_REASON_MAX + 1))
        self.assertEqual(
            merge.validate_reason("  Same person, two phones  "), "Same person, two phones"
        )

    def test_a_blocked_merge_changes_nothing(self):
        blocked = {"blockers": ["source_already_merged"]}
        with (
            mock.patch.object(merge, "preview", return_value=blocked),
            mock.patch.object(merge.crm, "merge_customers") as operation,
            self.assertRaises(DomainError) as raised,
        ):
            merge.merge(
                SOURCE,
                TARGET,
                source_version=1,
                target_version=1,
                reason="Duplicate record created at checkout",
                actor=None,
            )
        self.assertEqual(raised.exception.code, "source_already_merged")
        operation.assert_not_called()

    def test_merge_runs_the_operation_and_writes_the_audit_record(self):
        merge_id = uuid.uuid4()
        check = {
            "blockers": [],
            "source": {"relationships": {"historical_sales": 2}},
            "target": {"relationships": {"native_orders": 1}},
        }
        with (
            mock.patch.object(merge, "preview", return_value=check),
            mock.patch.object(merge.crm, "merge_customers", return_value=merge_id) as operation,
            mock.patch.object(merge, "_copy_profile", return_value=False),
            mock.patch.object(merge.audit, "record") as audit,
            mock.patch.object(merge.transaction, "atomic", return_value=nullcontext()),
            mock.patch.object(merge.transaction, "on_commit") as on_commit,
        ):
            result = merge.merge(
                SOURCE,
                TARGET,
                source_version=3,
                target_version=4,
                reason="Duplicate record created at checkout",
                actor=None,
            )
        self.assertEqual(result["merge_id"], merge_id)
        self.assertEqual(operation.call_args.args, (SOURCE, TARGET))
        self.assertEqual(operation.call_args.kwargs["source_version"], 3)
        self.assertEqual(operation.call_args.kwargs["target_version"], 4)
        self.assertEqual(
            operation.call_args.kwargs["related"],
            {"source": {"historical_sales": 2}, "target": {"native_orders": 1}},
        )
        (event,) = audit.call_args.args
        metadata = audit.call_args.kwargs["metadata"]
        self.assertEqual(event, "business.customer_merged")
        self.assertEqual(metadata["merged_customer_id"], str(SOURCE))
        self.assertEqual(metadata["surviving_customer_id"], str(TARGET))
        on_commit.assert_called_once()

    def test_relationship_counts_never_modify(self):
        for key, _table, sql in merge.RELATIONSHIPS:
            with self.subTest(key=key):
                self.assertTrue(sql.lstrip().upper().startswith("SELECT COUNT(*)"))


class MergeDatabaseOperationTests(SimpleTestCase):
    """crm.0010: copy-and-retire, append-only history, version guard; nothing is deleted."""

    def setUp(self):
        import importlib

        self.m = importlib.import_module(
            "apps.crm.migrations.0010_customer_merge_and_purchase_evidence"
        )
        self.sql = squash(self.m.MERGE_CUSTOMERS)

    def test_nothing_is_deleted_or_reassigned(self):
        self.assertNotIn("DELETE", self.sql.upper())
        self.assertNotIn("SET customer_id", self.sql)
        for table in ("sales_history", "orders_", "leads_", "business_customer_note"):
            self.assertNotIn(table, self.sql)

    def test_contacts_addresses_and_references_are_copied_then_retired(self):
        self.assertIn("SET status = 'removed', removed_at = now(), is_primary = false", self.sql)
        self.assertIn("INSERT INTO crm.contact_point", self.sql)
        self.assertIn("v_contacts_already := v_contacts_already + 1", self.sql)  # no duplicate
        self.assertIn("SET status = 'removed', removed_at = now(), is_default = false", self.sql)
        self.assertIn("SET status = 'unlinked', unlinked_at = now()", self.sql)
        self.assertIn("PERFORM crm._lock_phone(c.value)", self.sql)
        self.assertIn("PERFORM crm._lock_external_identity", self.sql)

    def test_guards(self):
        self.assertIn("'same_customer'", self.sql)
        self.assertIn("length(v_reason) < 10", self.sql)
        self.assertIn("'CRM04', 'version_conflict', 'source_version'", self.sql)
        self.assertIn("'CRM04', 'version_conflict', 'target_version'", self.sql)
        self.assertIn("IF p_source_id < p_target_id THEN", self.sql)  # lock order
        self.assertIn("PERFORM crm._require_engagement_center()", self.sql)
        self.assertIn("SECURITY DEFINER", self.sql)

    def test_lifecycle_moves_forward_only_and_the_source_is_kept(self):
        self.assertIn(
            "crm._stage_rank(s.lifecycle_stage) > crm._stage_rank(t.lifecycle_stage)", self.sql
        )
        self.assertIn("'crm.lifecycle_evidence', 'merge:' || s.id::text", self.sql)
        self.assertIn("SET status = 'merged', merged_into_id = t.id WHERE x.id = s.id", self.sql)

    def test_history_is_append_only(self):
        self.assertIn(
            "BEFORE UPDATE OR DELETE ON crm.customer_merge", squash(self.m.MERGE_APPEND_ONLY)
        )
        self.assertIn("INSERT INTO crm.customer_merge", self.sql)


class ReadThroughTests(SimpleTestCase):
    def setUp(self):
        import importlib

        self.m = importlib.import_module(
            "apps.unified.migrations.0006_merged_customer_read_through"
        )

    def test_sale_and_customer_360_map_to_the_surviving_customer(self):
        views = {squash(v).split(" AS ")[0]: squash(v) for v in self.m.FORWARD}
        for name in ("sale", "customer_360"):
            sql = views[f"CREATE OR REPLACE VIEW unified.{name}"]
            with self.subTest(view=name):
                self.assertIn("coalesce(mc.merged_into_id, x.customer_id) AS customer_id", sql)
                self.assertIn(
                    "LEFT JOIN crm.customer mc ON mc.id = x.customer_id AND mc.status = 'merged'",
                    sql,
                )
        # Column order is kept, so CREATE OR REPLACE VIEW is valid.
        self.assertTrue(
            squash(self.m.FORWARD[0]).startswith(
                "CREATE OR REPLACE VIEW unified.sale AS SELECT x.sale_key, x.channel_code"
            )
        )

    def test_is_test_means_an_explicit_uat_cleanup_only(self):
        """Final B042 decision: staff test marks no longer flag records; only an active cleanup
        row does (sale, its payments, quotation request)."""
        views = {squash(v).split(" AS ")[0]: squash(v) for v in self.m.FORWARD}
        expected = {
            "sale": "u.record_kind = 'sale' AND u.record_key = x.sale_key",
            "payment": "u.record_kind = 'sale' AND u.record_key = x.sale_key",
            "quote_request": "u.record_kind = 'quote_request' AND u.record_key = x.quote_key",
        }
        for name, condition in expected.items():
            sql = views[f"CREATE OR REPLACE VIEW unified.{name}"]
            with self.subTest(view=name):
                select = sql[: sql.index(" FROM (")]
                self.assertIn(
                    f"EXISTS (SELECT 1 FROM public.business_uat_cleanup u WHERE {condition}"
                    " AND u.restored_at IS NULL) AS is_test",
                    select,
                )
                self.assertNotIn("x.is_test", select)
                self.assertNotIn("confirmed_test_record", select)
        self.assertEqual(len(self.m.REVERSE), 4)
        deps = dict(self.m.Migration.dependencies)
        self.assertEqual(deps["business"], "0009_uat_cleanup_and_historical_settlement")

    def test_unexpected_definitions_are_refused(self):
        with self.assertRaises(ValueError):
            self.m.read_through("CREATE VIEW unified.other AS SELECT 1", "sale", "customer_id")


class MergeApiTests(SimpleTestCase):
    PATH = f"/api/v1/crm/customers/{TARGET}/merge/"

    def test_only_holders_of_the_merge_permission(self):
        for user, status in ((ADMIN_WITHOUT_MERGE, 403), (None, 401)):
            with self.subTest(status=status), mock.patch.object(merge, "preview") as preview:
                response = call(user, "get", f"{self.PATH}preview/?merge={SOURCE}")
                self.assertIn(response.status_code, (status, 403))
                preview.assert_not_called()
            with mock.patch.object(merge, "merge") as run:
                response = call(user, "post", self.PATH, {"merge": str(SOURCE)})
                self.assertIn(response.status_code, (status, 403))
                run.assert_not_called()

    def test_preview_keeps_the_customer_in_the_address(self):
        with mock.patch.object(merge, "preview", return_value={"blockers": []}) as preview:
            response = call(MERGER, "get", f"{self.PATH}preview/?merge={SOURCE}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(preview.call_args.args, (SOURCE, TARGET))

    def test_merge_passes_both_versions_and_the_reason(self):
        with mock.patch.object(merge, "merge", return_value={"merge_id": "m"}) as run:
            response = call(
                MERGER,
                "post",
                self.PATH,
                {
                    "merge": str(SOURCE),
                    "merge_version": 2,
                    "keep_version": 5,
                    "reason": "Same person",
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(run.call_args.args, (SOURCE, TARGET))
        self.assertEqual(run.call_args.kwargs["source_version"], 2)
        self.assertEqual(run.call_args.kwargs["target_version"], 5)
        self.assertEqual(run.call_args.kwargs["reason"], "Same person")

    def test_versions_are_required(self):
        with mock.patch.object(merge, "merge") as run:
            response = call(
                MERGER, "post", self.PATH, {"merge": str(SOURCE), "reason": "Same person"}
            )
        self.assertEqual(response.status_code, 400)
        run.assert_not_called()


class MergePermissionGrantTests(SimpleTestCase):
    def test_only_super_admin_is_granted_the_merge_permission(self):
        import importlib

        m = importlib.import_module("apps.business.migrations.0008_merge_and_interactions")
        self.assertEqual(m.ROLE_PERMISSIONS, {"super_admin": ["merge_customers"]})


# --- §6 social readiness -------------------------------------------------------------------------
class InteractionTests(SimpleTestCase):
    def _validate(self, **extra):
        values = {
            "customer_id": None,
            "channel": "instagram",
            "direction": "inbound",
            "platform_system": "instagram",
            "platform_identity": "ig-user-1",
            "summary": "",
        }
        values.update(extra)
        interactions.validate(**values)

    def test_a_person_known_only_by_a_platform_identity_is_accepted(self):
        self._validate()  # no customer, no phone, no e-mail

    def test_invalid_interactions(self):
        cases = (
            ({"channel": "fax"}, "channel"),
            ({"direction": "sideways"}, "direction"),
            ({"platform_system": ""}, "platform_identity"),
            ({"platform_system": "kent_wnl"}, "platform_system"),
            ({"platform_system": "", "platform_identity": ""}, "customer_id"),
            ({"summary": "x" * 1001}, "summary"),
        )
        for extra, field in cases:
            with self.subTest(field=field), self.assertRaises(DomainError) as raised:
                self._validate(**extra)
            self.assertIn(field, raised.exception.fields)

    def test_communication_platforms_are_separate_from_sales_channels(self):
        kinds = {kind for _code, kind, *_ in cv.COMMUNICATION_PLATFORMS}
        self.assertEqual(kinds, {cv.KIND_COMMUNICATION})
        codes = {code for code, *_ in cv.COMMUNICATION_PLATFORMS}
        self.assertEqual(codes, {"whatsapp", "facebook", "instagram", "website_chat", "telephony"})
        self.assertNotIn(cv.KIND_COMMUNICATION, {cv.KIND_SALES_CHANNEL})

    def test_platform_customers_need_a_known_platform_and_identity(self):
        from apps.crm import services

        with self.assertRaises(DomainError):
            services.register_platform_customer(
                platform="kent_wnl", platform_user_id="1", display_name="A", idempotency_key="k"
            )
        with self.assertRaises(DomainError):
            services.register_platform_customer(
                platform="instagram", platform_user_id=" ", display_name="A", idempotency_key="k"
            )
        with mock.patch.object(services, "register_customer") as register:
            services.register_platform_customer(
                platform="instagram", platform_user_id="ig-1", display_name="A", idempotency_key="k"
            )
        kwargs = register.call_args.kwargs
        self.assertEqual(kwargs["external_reference_type"], cv.PLATFORM_USER)
        self.assertNotIn("phone", kwargs)
        self.assertNotIn("email", kwargs)


# --- §8 Arabic and English search ----------------------------------------------------------------
class SearchTests(SimpleTestCase):
    def test_arabic_letter_forms_fold_together(self):
        self.assertEqual(selectors.fold_arabic("أحمد"), selectors.fold_arabic("احمد"))
        self.assertEqual(selectors.fold_arabic("إيمان"), selectors.fold_arabic("ايمان"))
        self.assertEqual(selectors.fold_arabic("مكة"), selectors.fold_arabic("مكه"))
        self.assertEqual(selectors.fold_arabic("هدى"), selectors.fold_arabic("هدي"))
        self.assertEqual(selectors.fold_arabic("محـــمد"), "محمد")
        self.assertEqual(selectors.fold_arabic("Sample PERSON"), "sample person")

    def test_sql_folding_matches(self):
        sql = selectors.fold_sql("c.full_name")
        self.assertEqual(sql, "lower(translate(c.full_name, 'أإآٱىةـ', 'اااايه'))")

    def test_arabic_indic_digits_find_phone_numbers(self):
        self.assertEqual(selectors._phone_digits("٠١٠١٢٣٤٥٦٧٨"), "01012345678")
        self.assertEqual(selectors._phone_digits("010 1234 5678"), "01012345678")
        self.assertIsNone(selectors._phone_digits("٠١٢"))
