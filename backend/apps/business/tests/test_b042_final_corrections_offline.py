# ruff: noqa: E501, S608
"""Final targeted B042 corrections (owner prompt "Complete the final targeted corrections to
B042", 2026-12-28): historical payment settlement, controlled UAT cleanup and the recovery of an
incorrect customer merge.

Offline: rules, SQL text, guards and API wiring with mocks; no query reaches a database. The
database-backed scenarios are in test_identity_lifecycle_merge_db.py (tag `cloud`, BLOCKED until
an isolated database is approved).
"""

import importlib
import uuid
from contextlib import nullcontext
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase

from apps.business import finance, historical_settlement, merge, uat_cleanup
from apps.business import permissions as p
from apps.business.tests.test_api_offline import ADMIN_PERMS, call, person
from apps.core.errors import Conflict, DomainError, NotFound

SOURCE = uuid.UUID("0190c0de-0000-7000-8000-0000000000b1")
TARGET = uuid.UUID("0190c0de-0000-7000-8000-0000000000b2")
MERGE_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000b3")
BATCH = uuid.UUID("0190c0de-0000-7000-8000-0000000000b4")
SUPER = person({*ADMIN_PERMS, p.MERGE_CUSTOMERS, p.UAT_CLEANUP})
ADMIN_ONLY = person(ADMIN_PERMS)
ACTOR = get_user_model()(id=1, is_active=True)


def squash(sql: str) -> str:
    return " ".join(sql.split())


# --- §2 historical payment settlement ------------------------------------------------------------
class SettlementRuleTests(SimpleTestCase):
    def test_eligibility_is_imported_unpaid_or_unknown_historical_sales_only(self):
        rule = squash(finance.SETTLEMENT_ELIGIBLE)
        for part in (
            "s.source_system = 'historical_import'",
            "h.source_layout IS DISTINCT FROM 'customer_register'",
            "s.source_payment_status IS DISTINCT FROM 'paid'",
            "s.source_payment_status IS DISTINCT FROM 'returned'",
            "s.gross_amount > 0 AND s.net_amount > 0",
        ):
            with self.subTest(part=part):
                self.assertIn(part, rule)

    def test_no_settlement_applies_before_the_table_and_its_rows_exist(self):
        with mock.patch.object(finance, "settlements_ready", return_value=False):
            sql = squash(finance.facts_sql())
        self.assertIn("settled AS (SELECT NULL::text AS sale_key WHERE false", sql)
        with mock.patch.object(finance, "settlements_ready", return_value=True):
            sql = squash(finance.facts_sql())
        self.assertIn(
            "SELECT DISTINCT t.sale_key FROM public.business_historical_settlement t WHERE t.voided_at IS NULL",
            sql,
        )

    def test_a_settled_sale_is_confirmed_and_collected_under_its_own_basis(self):
        sql = squash(finance.facts_sql(settlements="simulate"))
        self.assertIn(
            "CASE WHEN se.sale_key IS NOT NULL AND s.source_system = 'historical_import'", sql
        )
        self.assertIn("THEN 'confirmed' ELSE CASE s.source_payment_status", sql)
        self.assertIn("AS is_historical_settlement", sql)
        self.assertIn("WHEN b.is_historical_settlement THEN 'historical_settlement'", sql)
        # never gateway- or staff-verified: those columns stay NULL for historical sales
        self.assertIn(
            "CASE WHEN s.source_system <> 'historical_import' THEN coalesce(c.verified_amount, 0) END",
            sql,
        )
        # the purchase classification does not depend on the settlement
        purchase = sql[sql.index("AS is_qualifying_purchase,") : sql.index("AS is_purchase,")]
        self.assertNotIn("settle", purchase)

    def test_website_and_native_orders_are_never_settled(self):
        sql = squash(finance.facts_sql(settlements="simulate"))
        settled_class = sql[
            sql.index("WHEN s.source_system = 'historical_import' THEN CASE WHEN se.sale_key") :
        ]
        self.assertTrue(settled_class.startswith("WHEN s.source_system = 'historical_import'"))
        self.assertIn("WHEN se.sale_key IS NOT NULL AND s.source_system = 'historical_import'", sql)

    def test_payment_rows_report_the_settlement_separately(self):
        sql = squash(finance.payment_figures_sql("true"))
        self.assertIn("WHEN x.settled THEN 'historical_settlement'", sql)
        self.assertIn("AS gross_settlement_value", sql)
        self.assertIn(
            "NOT p.is_collected AND lower(coalesce(p.source_status, '')) NOT IN ('paid', 'returned')",
            sql,
        )
        figures = squash(finance.figures_sql())
        self.assertIn("AS completed_collected_settlement_value", figures)
        self.assertIn(finance.HISTORICAL_SETTLEMENT, finance.COLLECTION_BASES)


class SettlementServiceTests(SimpleTestCase):
    ROWS = [
        {
            "sale_key": "historical_import:a",
            "sale_id": uuid.uuid4(),
            "original_payment_status": "",
            "net_amount": Decimal("100.00"),
            "currency": "EGP",
        },
        {
            "sale_key": "historical_import:b",
            "sale_id": uuid.uuid4(),
            "original_payment_status": "not_paid",
            "net_amount": Decimal("50.50"),
            "currency": "EGP",
        },
    ]

    def _totals(self, purchases, settled):
        return {"historical": {"purchases": purchases, "settled": settled}}

    def test_impact_reports_before_and_after_and_its_checks(self):
        with (
            mock.patch.object(historical_settlement, "pending", return_value=self.ROWS),
            mock.patch.object(finance, "settlements_ready", return_value=True),
            mock.patch.object(
                historical_settlement,
                "_totals",
                side_effect=lambda mode: self._totals(380, 0 if mode is None else 2),
            ) as totals,
        ):
            report = historical_settlement.impact()
        self.assertEqual([c.args[0] for c in totals.call_args_list], [None, "simulate"])
        self.assertEqual(report["eligible_sales"], 2)
        self.assertEqual(report["eligible_net_amount"], Decimal("150.50"))
        self.assertEqual(report["eligible_by_imported_status"]["unknown"]["sales"], 1)
        self.assertEqual(
            report["checks"],
            {
                "purchases_unchanged": True,
                "settled_equals_eligible": True,
                "no_paid_sale_eligible": True,
            },
        )

    def test_apply_refuses_without_approval_reason_actor_or_table(self):
        good = {
            "actor": ACTOR,
            "approval_reference": "Owner prompt 2026-12-28",
            "reason": "Historical baseline settlement",
            "expected_count": 2,
            "expected_total": Decimal("150.50"),
        }
        cases = (
            ("approval_reference_required", {"approval_reference": "short"}),
            ("reason_required", {"reason": ""}),
            ("actor_required", {"actor": None}),
            ("actor_required", {"actor": SimpleNamespace(is_active=False)}),
        )
        for code, change in cases:
            with self.subTest(code=code), self.assertRaises(DomainError) as raised:
                historical_settlement.apply(**{**good, **change})
            self.assertEqual(raised.exception.code, code)
        with (
            mock.patch.object(finance, "settlements_ready", return_value=False),
            self.assertRaises(DomainError) as raised,
        ):
            historical_settlement.apply(**good)
        self.assertEqual(raised.exception.code, "settlement_not_installed")

    def _apply(self, count, total):
        with (
            mock.patch.object(finance, "settlements_ready", return_value=True),
            mock.patch.object(historical_settlement, "pending", return_value=self.ROWS),
            mock.patch.object(
                historical_settlement.transaction, "atomic", return_value=nullcontext()
            ),
            mock.patch.object(historical_settlement, "connection") as conn,
            mock.patch.object(
                historical_settlement.HistoricalSettlement.objects, "bulk_create"
            ) as create,
            mock.patch.object(historical_settlement, "audit") as audit,
        ):
            result = historical_settlement.apply(
                actor=ACTOR,
                approval_reference="Owner prompt 2026-12-28",
                reason="Historical baseline settlement",
                expected_count=count,
                expected_total=total,
            )
        return result, create, audit, conn

    def test_apply_refuses_when_the_preview_changed(self):
        for count, total in ((3, Decimal("150.50")), (2, Decimal("150.00"))):
            with self.subTest(count=count, total=total), self.assertRaises(Conflict) as raised:
                self._apply(count, total)
            self.assertEqual(raised.exception.code, "settlement_preview_changed")

    def test_apply_writes_one_row_per_sale_and_one_audit_event(self):
        result, create, audit, conn = self._apply(2, Decimal("150.50"))
        rows = create.call_args.args[0]
        self.assertEqual([r.sale_key for r in rows], ["historical_import:a", "historical_import:b"])
        self.assertEqual([r.amount for r in rows], [Decimal("100.00"), Decimal("50.50")])
        self.assertEqual({r.batch_id for r in rows}, {result["batch_id"]})
        self.assertEqual(rows[1].original_payment_status, "not_paid")
        self.assertEqual(audit.record.call_args.args[0], "business.historical_settlement_applied")
        self.assertEqual(audit.record.call_args.kwargs["metadata"]["net_amount"], "150.50")
        locked = conn.cursor.return_value.__enter__.return_value.execute.call_args.args[0]
        self.assertIn("LOCK TABLE public.business_historical_settlement", locked)

    def test_void_batch_needs_a_reason_and_keeps_rows(self):
        with self.assertRaises(DomainError):
            historical_settlement.void_batch(BATCH, actor=ACTOR, reason="")
        qs = mock.Mock()
        qs.filter.return_value.update.return_value = 2
        with (
            mock.patch.object(historical_settlement.HistoricalSettlement, "objects", qs),
            mock.patch.object(
                historical_settlement.transaction, "atomic", return_value=nullcontext()
            ),
            mock.patch.object(historical_settlement, "connection"),
            mock.patch.object(historical_settlement, "audit") as audit,
        ):
            self.assertEqual(
                historical_settlement.void_batch(
                    BATCH, actor=ACTOR, reason="Wrong batch, owner request"
                ),
                2,
            )
        self.assertIn("voided_at", qs.filter.return_value.update.call_args.kwargs)
        self.assertEqual(audit.record.call_args.args[0], "business.historical_settlement_voided")


class SettlementMigrationTests(SimpleTestCase):
    def setUp(self):
        self.m = importlib.import_module(
            "apps.business.migrations.0009_uat_cleanup_and_historical_settlement"
        )

    def test_tables_are_append_only_except_one_void_or_restore(self):
        sql = squash(self.m.GUARD_SQL)
        self.assertIn("RAISE EXCEPTION 'settlements are never deleted'", sql)
        self.assertIn("RAISE EXCEPTION 'UAT cleanup evidence is never deleted'", sql)
        self.assertIn("IF OLD.voided_at IS NOT NULL", sql)
        self.assertIn("IF OLD.restored_at IS NOT NULL", sql)
        self.assertNotIn("DELETE FROM", sql)

    def test_constraints_prevent_double_counting_and_other_sources(self):
        from apps.business.models import HistoricalSettlement, UatCleanup

        names = {c.name for c in HistoricalSettlement._meta.constraints}
        self.assertTrue(
            {
                "business_hset_one_active",
                "business_hset_historical_only",
                "business_hset_unpaid_or_unknown",
            }
            <= names
        )
        names = {c.name for c in UatCleanup._meta.constraints}
        self.assertTrue({"business_uat_one_active", "business_uat_not_historical"} <= names)


# --- §1 controlled UAT cleanup ---------------------------------------------------------------------
def _sale(key, **extra):
    row = {
        "sale_key": key,
        "source_system": "kent_wnl",
        "customer_id": SOURCE,
        "financial_class": "confirmed",
        "net_amount": Decimal("200"),
        "collected_amount": Decimal("0"),
        "receivable_amount": Decimal("200"),
        "is_purchase": True,
        "currency": "EGP",
        "is_test": False,
    }
    row.update(extra)
    return row


class UatCleanupTests(SimpleTestCase):
    def _preview(
        self,
        records,
        *,
        sales=(),
        quotes=(),
        customers=(),
        installed=True,
        already=False,
        work=None,
    ):
        def rows(sql, params):
            if "FROM crm.customer c" in sql:
                return list(customers)
            if "FROM unified.quote_request q WHERE q.quote_key" in sql:
                return list(quotes)
            return list(sales)

        cleanup_qs = mock.Mock()
        cleanup_qs.filter.return_value.exists.return_value = already
        with (
            mock.patch.object(uat_cleanup, "_rows", side_effect=rows),
            mock.patch.object(uat_cleanup, "_table_exists", return_value=installed),
            mock.patch.object(uat_cleanup, "_customer_work", return_value=work or {}),
            mock.patch.object(uat_cleanup.UatCleanup, "objects", cleanup_qs),
        ):
            return uat_cleanup.preview(records)

    def test_selection_is_explicit_bounded_and_deduplicated(self):
        for bad in (
            [],
            None,
            [{"kind": "order", "key": "x"}],
            [{"kind": "customer", "key": "not-a-uuid"}],
        ):
            with self.subTest(bad=bad), self.assertRaises(DomainError):
                uat_cleanup.normalise(bad)
        with self.assertRaises(DomainError) as raised:
            uat_cleanup.normalise([{"kind": "sale", "key": f"k{i}"} for i in range(501)])
        self.assertEqual(raised.exception.code, "too_many_records")
        self.assertEqual(
            uat_cleanup.normalise([{"kind": "sale", "key": " a "}, {"kind": "sale", "key": "a"}]),
            [("sale", "a")],
        )

    def test_impact_preview_and_token(self):
        data = self._preview(
            [{"kind": "sale", "key": "kent_wnl:9"}],
            sales=[_sale("kent_wnl:9", collected_amount=Decimal("50"))],
        )
        self.assertEqual(data["blockers"], [])
        self.assertEqual(data["impact"]["confirmed_sales"], 1)
        self.assertEqual(data["impact"]["confirmed_sales_value"], Decimal("200"))
        self.assertEqual(data["impact"]["collected_value"], Decimal("50"))
        self.assertEqual(data["impact"]["purchases"], 1)
        self.assertEqual(data["warnings"][0]["code"], "has_collected_money")
        self.assertEqual(len(data["confirmation_token"]), 64)
        changed = self._preview(
            [{"kind": "sale", "key": "kent_wnl:9"}],
            sales=[_sale("kent_wnl:9", net_amount=Decimal("201"))],
        )
        self.assertNotEqual(changed["confirmation_token"], data["confirmation_token"])

    def test_dependency_checks_block(self):
        data = self._preview(
            [
                {"kind": "sale", "key": "historical_import:1"},
                {"kind": "sale", "key": "kent_wnl:404"},
                {"kind": "sale", "key": "kent_wnl:7"},
                {"kind": "customer", "key": str(SOURCE)},
            ],
            sales=[_sale("kent_wnl:7", is_test=True)],
            customers=[
                {
                    "id": SOURCE,
                    "status": "merged",
                    "version": 3,
                    "lifecycle_stage": "customer",
                    "historical_sales": 1,
                    "sales": ["kent_wnl:8"],
                    "quote_requests": [],
                }
            ],
            installed=False,
        )
        codes = [b["code"] for b in data["blockers"]]
        self.assertEqual(
            codes,
            [
                "customer_merged",
                "customer_has_historical_sales",
                "customer_has_unselected_records",
                "historical_record",
                "not_found",
                "already_cleaned",
                "cleanup_not_installed",
            ],
        )

    def test_a_customer_with_all_records_selected_is_accepted(self):
        data = self._preview(
            [{"kind": "customer", "key": str(SOURCE)}, {"kind": "sale", "key": "kent_wnl:8"}],
            sales=[_sale("kent_wnl:8")],
            customers=[
                {
                    "id": SOURCE,
                    "status": "active",
                    "version": 3,
                    "lifecycle_stage": "customer",
                    "historical_sales": 0,
                    "sales": ["kent_wnl:8"],
                    "quote_requests": [],
                }
            ],
            work={"notes": 1},
        )
        self.assertEqual(data["blockers"], [])
        self.assertEqual([w["code"] for w in data["warnings"]], ["customer_has_engagement_history"])

    def test_apply_needs_reason_unblocked_preview_and_matching_token(self):
        with self.assertRaises(DomainError) as raised:
            uat_cleanup.apply(
                [{"kind": "sale", "key": "kent_wnl:8"}],
                reason="short",
                confirmation_token="t",
                actor=ACTOR,
            )
        self.assertEqual(raised.exception.code, "reason_required")
        common = (
            mock.patch.object(uat_cleanup.transaction, "atomic", return_value=nullcontext()),
            mock.patch.object(uat_cleanup, "connection"),
        )
        with (
            common[0],
            common[1],
            mock.patch.object(
                uat_cleanup,
                "preview",
                return_value={"blockers": [{"code": "historical_record"}], "records": []},
            ),
        ):
            with self.assertRaises(DomainError) as raised:
                uat_cleanup.apply(
                    [{"kind": "sale", "key": "x"}],
                    reason="UAT finished, remove",
                    confirmation_token="t",
                    actor=ACTOR,
                )
            self.assertEqual(raised.exception.code, "historical_record")
        with (
            common[0],
            common[1],
            mock.patch.object(
                uat_cleanup,
                "preview",
                return_value={"blockers": [], "records": [], "confirmation_token": "new"},
            ),
        ):
            with self.assertRaises(Conflict) as raised:
                uat_cleanup.apply(
                    [{"kind": "sale", "key": "x"}],
                    reason="UAT finished, remove",
                    confirmation_token="old",
                    actor=ACTOR,
                )
            self.assertEqual(raised.exception.code, "preview_changed")

    def test_apply_records_evidence_archives_customers_and_audits(self):
        check = {
            "blockers": [],
            "confirmation_token": "tok",
            "impact": {"sales": 1},
            "records": [
                {"kind": "customer", "key": str(SOURCE), "status": "active"},
                {"kind": "sale", "key": "kent_wnl:8", "net_amount": Decimal("200")},
            ],
        }
        with (
            mock.patch.object(uat_cleanup.transaction, "atomic", return_value=nullcontext()),
            mock.patch.object(uat_cleanup, "connection"),
            mock.patch.object(uat_cleanup, "preview", return_value=check),
            mock.patch.object(uat_cleanup, "_customer_version", return_value=4),
            mock.patch.object(uat_cleanup.crm, "archive_customer") as archive,
            mock.patch.object(uat_cleanup.UatCleanup.objects, "create") as create,
            mock.patch.object(uat_cleanup, "audit") as audit,
        ):
            result = uat_cleanup.apply(
                [], reason="UAT finished, remove", confirmation_token="tok", actor=ACTOR
            )
        archive.assert_called_once_with(SOURCE, expected_version=4, actor=ACTOR, context=None)
        kinds = [c.kwargs["record_kind"] for c in create.call_args_list]
        self.assertEqual(kinds, ["customer", "sale"])
        self.assertTrue(create.call_args_list[0].kwargs["impact"]["archived_by_cleanup"])
        self.assertEqual(result["records"], 2)
        self.assertEqual(audit.record.call_args.args[0], "business.uat_records_cleaned")

    def test_nothing_is_ever_deleted(self):
        import inspect

        source = inspect.getsource(uat_cleanup)
        self.assertNotIn(".delete(", source)
        self.assertNotIn("DELETE FROM", source)


class UatCleanupApiTests(SimpleTestCase):
    def test_super_admin_only(self):
        for path, method in (
            ("/api/v1/crm/uat-cleanup/", "get"),
            ("/api/v1/crm/uat-cleanup/preview/", "post"),
            ("/api/v1/crm/uat-cleanup/", "post"),
        ):
            with (
                self.subTest(path=path, method=method),
                mock.patch.object(uat_cleanup, "preview") as preview,
            ):
                response = call(
                    ADMIN_ONLY, method, path, {"records": [{"kind": "sale", "key": "x"}]}
                )
                self.assertEqual(response.status_code, 403)
                preview.assert_not_called()

    def test_preview_and_apply_pass_the_selection(self):
        records = [{"kind": "sale", "key": "kent_wnl:8"}]
        with mock.patch.object(uat_cleanup, "preview", return_value={"blockers": []}) as preview:
            response = call(SUPER, "post", "/api/v1/crm/uat-cleanup/preview/", {"records": records})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(preview.call_args.args[0], records)
        with mock.patch.object(uat_cleanup, "apply", return_value={"batch_id": BATCH}) as run:
            response = call(
                SUPER,
                "post",
                "/api/v1/crm/uat-cleanup/",
                {"records": records, "reason": "UAT finished", "confirmation_token": "tok"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(run.call_args.kwargs["confirmation_token"], "tok")
        with mock.patch.object(uat_cleanup, "restore", return_value={}) as restore:
            response = call(
                SUPER,
                "post",
                f"/api/v1/crm/uat-cleanup/{BATCH}/restore/",
                {"reason": "Cleaned by mistake"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(restore.call_args.args[0], BATCH)

    def test_permission_granted_to_super_admin_only(self):
        m = importlib.import_module(
            "apps.business.migrations.0009_uat_cleanup_and_historical_settlement"
        )
        import inspect

        source = inspect.getsource(m.grant)
        self.assertIn('codename="uat_cleanup"', source)
        self.assertIn('Group.objects.filter(name="super_admin")', source)


# --- §4 merge recovery -----------------------------------------------------------------------------
def _cust(cid, *, status="active", stage="lead", merged_into=None, version=2):
    return {
        "id": cid,
        "status": status,
        "lifecycle_stage": stage,
        "merged_into_id": merged_into,
        "version": version,
        "customer_type": "individual",
        "full_name": "Sample",
        "organization_name": "",
        "display_name": "Sample",
    }


COPY_C, COPY_A, COPY_R = (str(uuid.uuid4()) for _ in range(3))
MOVED = {
    "lifecycle_from": "lead",
    "lifecycle_to": "customer",
    "contact_pairs": [
        {"from": str(uuid.uuid4()), "to": COPY_C, "primary": True},
        {"from": str(uuid.uuid4()), "to": None, "primary": False},
    ],
    "address_pairs": [{"from": str(uuid.uuid4()), "to": COPY_A, "default": True}],
    "reference_pairs": [{"from": str(uuid.uuid4()), "to": COPY_R}],
    "repointed_ids": [],
}


class MergeReversalPreviewTests(SimpleTestCase):
    def _preview(
        self, *, source=None, target=None, reversed_already=False, installed=True, state=None
    ):
        record = {
            "id": MERGE_ID,
            "source_customer_id": SOURCE,
            "target_customer_id": TARGET,
            "reason": "r",
            "moved": MOVED,
            "merged_at": None,
        }
        customers = {
            SOURCE: source or _cust(SOURCE, status="merged", merged_into=TARGET),
            TARGET: target or _cust(TARGET, stage="customer"),
        }
        base_state = {
            "active_copies": {COPY_C, COPY_A, COPY_R},
            "phones_in_use": 0,
            "links_added_after_merge": 0,
            "stage_reverts": True,
        }
        with (
            mock.patch.object(merge, "_merge_record", return_value=(record, reversed_already)),
            mock.patch.object(merge, "_customer", side_effect=lambda cid: customers[cid]),
            mock.patch.object(merge, "_unmerge_available", return_value=installed),
            mock.patch.object(
                merge, "_reversal_state", return_value={**base_state, **(state or {})}
            ),
        ):
            return merge.reversal_preview(MERGE_ID)

    def test_clean_reversal_restores_everything(self):
        data = self._preview()
        self.assertEqual(data["blockers"], [])
        self.assertEqual(data["warnings"], [])
        self.assertEqual(
            data["restores"], {"contact_points": 2, "addresses": 1, "website_links": 1}
        )
        self.assertTrue(data["stage_reverts"])

    def test_blockers(self):
        data = self._preview(
            source=_cust(SOURCE, status="active"),
            target=_cust(TARGET, status="merged"),
            reversed_already=True,
            installed=False,
            state={"phones_in_use": 1},
        )
        self.assertEqual(
            data["blockers"],
            [
                "merge_already_reversed",
                "merge_not_current",
                "target_not_active",
                "unmerge_not_installed",
                "contact_in_use",
            ],
        )

    def test_warnings_for_what_cannot_be_restored(self):
        data = self._preview(
            state={"active_copies": {COPY_C}, "links_added_after_merge": 2, "stage_reverts": False}
        )
        self.assertEqual(
            data["warnings"],
            ["copies_removed_since_merge", "links_added_after_merge", "stage_kept"],
        )
        self.assertEqual(
            data["not_restored"], {"contact_points": 0, "addresses": 1, "website_links": 1}
        )

    def test_missing_merge_is_not_found(self):
        with (
            mock.patch.object(merge, "_merge_record", side_effect=NotFound(code="merge_not_found")),
            self.assertRaises(NotFound),
        ):
            merge.reversal_preview(MERGE_ID)


class MergeReversalServiceTests(SimpleTestCase):
    CHECK = {
        "blockers": [],
        "source": {"id": SOURCE},
        "target": {"id": TARGET},
        "restores": {"contact_points": 1},
        "not_restored": {},
        "stage_reverts": True,
    }

    def test_blocked_reversal_changes_nothing(self):
        with (
            mock.patch.object(
                merge,
                "reversal_preview",
                return_value={**self.CHECK, "blockers": ["merge_not_current"]},
            ),
            mock.patch.object(merge.crm, "unmerge_customers") as operation,
            self.assertRaises(DomainError) as raised,
        ):
            merge.reverse(
                MERGE_ID,
                source_version=1,
                target_version=1,
                reason="Wrong customer merged",
                actor=None,
            )
        self.assertEqual(raised.exception.code, "merge_not_current")
        operation.assert_not_called()

    def test_reversal_runs_the_operation_audits_and_requalifies_both(self):
        reversal_id = uuid.uuid4()
        with (
            mock.patch.object(merge, "reversal_preview", return_value=self.CHECK),
            mock.patch.object(
                merge.crm, "unmerge_customers", return_value=reversal_id
            ) as operation,
            mock.patch.object(merge, "audit") as audit,
            mock.patch.object(merge.transaction, "atomic", return_value=nullcontext()),
            mock.patch.object(merge.transaction, "on_commit") as on_commit,
        ):
            result = merge.reverse(
                MERGE_ID,
                source_version=3,
                target_version=7,
                reason=" Wrong customer merged ",
                actor=None,
            )
        self.assertEqual(operation.call_args.kwargs["source_version"], 3)
        self.assertEqual(operation.call_args.kwargs["target_version"], 7)
        self.assertEqual(operation.call_args.kwargs["reason"], "Wrong customer merged")
        metadata = audit.record.call_args.kwargs["metadata"]
        self.assertEqual(audit.record.call_args.args[0], "business.customer_merge_reversed")
        self.assertEqual(
            (metadata["restored_customer_id"], metadata["surviving_customer_id"]),
            (str(SOURCE), str(TARGET)),
        )
        self.assertEqual(on_commit.call_count, 2)
        self.assertEqual(result["reversal_id"], reversal_id)


class MergeReversalDatabaseOperationTests(SimpleTestCase):
    def setUp(self):
        self.m = importlib.import_module(
            "apps.crm.migrations.0010_customer_merge_and_purchase_evidence"
        )
        self.merge = squash(self.m.MERGE_CUSTOMERS)
        self.sql = squash(self.m.UNMERGE_CUSTOMERS)

    def test_the_merge_records_every_identifier_pair(self):
        for key in (
            "'contact_pairs', v_contact_pairs",
            "'address_pairs', v_address_pairs",
            "'reference_pairs', v_reference_pairs",
            "'repointed_ids', v_repointed_ids",
        ):
            self.assertIn(key, self.merge)
        self.assertIn("RETURNING id INTO v_copy", self.merge)

    def test_guards(self):
        for part in (
            "PERFORM crm._require_engagement_center()",
            "'reason_required'",
            "'merge_already_reversed'",
            "IF s.status <> 'merged' OR s.merged_into_id IS DISTINCT FROM t.id THEN",
            "'target_not_active'",
            "'version_conflict', 'source_version'",
            "'version_conflict', 'target_version'",
            "'contact_in_use'",
        ):
            with self.subTest(part=part):
                self.assertIn(part, self.sql)

    def test_nothing_is_deleted_and_children_never_move(self):
        self.assertNotIn("DELETE", self.sql)
        self.assertNotIn("SET customer_id", self.sql)
        self.assertIn("UPDATE crm.contact_point x SET status = 'removed'", self.sql)
        self.assertIn("INSERT INTO crm.contact_point", self.sql)
        self.assertIn("UPDATE crm.external_reference x SET status = 'unlinked'", self.sql)
        self.assertIn(
            "UPDATE crm.customer x SET status = 'active', merged_into_id = NULL WHERE x.id = s.id",
            self.sql,
        )
        self.assertIn("INSERT INTO crm.customer_merge_reversal", self.sql)
        self.assertIn(
            "BEFORE UPDATE OR DELETE ON crm.customer_merge_reversal",
            squash(self.m.REVERSAL_APPEND_ONLY),
        )

    def test_stage_steps_back_only_when_the_merge_change_is_the_latest(self):
        self.assertIn(
            "v_last.reason = 'customer_merge' AND v_last.evidence_reference = 'merge:' || s.id::text",
            self.sql,
        )
        guard = squash(self.m.GUARD_0010)
        self.assertIn(
            "coalesce(current_setting('crm.lifecycle_reason', true), '') = 'merge_reversal'", guard
        )
        self.assertIn(
            "AND lt.reason = 'customer_merge' AND lt.evidence_reference = v_evidence", guard
        )
        self.assertIn("'lifecycle_downgrade_not_allowed'", guard)
        self.assertIn(
            "CREATE OR REPLACE FUNCTION crm.tg_lifecycle_guard()", squash(self.m.GUARD_RESTORE)
        )

    def test_a_source_can_be_merged_again_after_a_reversal(self):
        from apps.crm.models import CustomerMerge

        field = CustomerMerge._meta.get_field("source_customer")
        self.assertFalse(field.one_to_one)


class MergeReversalApiTests(SimpleTestCase):
    def test_super_admin_only(self):
        with mock.patch.object(merge, "reversal_preview") as preview:
            response = call(ADMIN_ONLY, "get", f"/api/v1/crm/merges/{MERGE_ID}/reversal/preview/")
        self.assertEqual(response.status_code, 403)
        preview.assert_not_called()

    def test_reversal_passes_versions_and_reason(self):
        with mock.patch.object(merge, "reverse", return_value={"reversal_id": "r"}) as run:
            response = call(
                SUPER,
                "post",
                f"/api/v1/crm/merges/{MERGE_ID}/reversal/",
                {"source_version": 3, "target_version": 7, "reason": "Wrong customer merged"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(run.call_args.args, (MERGE_ID,))
        self.assertEqual(run.call_args.kwargs["source_version"], 3)
        with mock.patch.object(merge, "reverse") as run:
            response = call(
                SUPER, "post", f"/api/v1/crm/merges/{MERGE_ID}/reversal/", {"reason": "x"}
            )
        self.assertEqual(response.status_code, 400)
        run.assert_not_called()
