"""Database-backed tests of the owner-approved historical payment acceptance of a closed Shopify
store (SH-17, 2027-01-01). Tagged `cloud`: isolated database only (AGENTS.md §5). Synthetic
exports only.

Fixture: #1003 (3,500, cash on delivery, successful payment) from the shared fixture (#1001 is
linked to an existing register sale, so never eligible), plus #1005 (manual, 2,400),
#1006 (cash on delivery, 900; refunded in one test)
and #1007 (paid but cancelled). #1002 has only a pending transaction; #1004 was voided.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

from django.db import IntegrityError, connection, transaction
from django.test import TestCase, override_settings, tag
from rest_framework.test import APIClient

from apps.accounts.roles import SUPER_ADMIN as SUPER_ADMIN_ROLE
from apps.audit.models import AuditEvent
from apps.business import finance
from apps.core.errors import Conflict, DomainError
from apps.sales_history.tests.test_import_db import run as run_register_import
from apps.sales_history.tests.test_offline import TempLocal, feb_workbook
from apps.shopify import history_acceptance as ha
from apps.shopify import history_import as hi
from apps.shopify import vocabulary as v
from apps.shopify.models import HistoryPaymentAcceptance, Transaction
from apps.shopify.tests.history_fixtures import order_rows, tx, write_exports
from apps.shopify.tests.test_history_dashboard_db import DOMAIN, NAMES, REF, scalar, user
from apps.shopify.tests.test_shopify_db import GATE, make_store


def extra_orders():
    return (
        *order_rows(
            "#1005",
            9005,
            created="2025-07-01 10:00:00 +0300",
            total="2400",
            fulfilled_at="2025-07-03 10:00:00 +0300",
            email="manual.buyer@example.com",
            lines=(("Tissue Box Beta", 2, "1200"),),
            method="manual",
        ),
        *order_rows(
            "#1006",
            9006,
            created="2025-08-01 10:00:00 +0300",
            total="900",
            fulfilled_at="2025-08-02 10:00:00 +0300",
            email="refund.buyer@example.com",
            lines=(("Tissue Box Beta", 1, "900"),),
        ),
        *order_rows(
            "#1007",
            9007,
            created="2025-09-01 10:00:00 +0300",
            total="700",
            fulfilment="unfulfilled",
            cancelled="2025-09-02 10:00:00 +0300",
            email="cancel.buyer@example.com",
            lines=(("Tissue Box Beta", 1, "700"),),
        ),
    )


def extra_transactions():
    return (
        tx(9005, "#1005", "sale", "success", "2400", "2025-07-01 10:00:01 +0300", "manual"),
        tx(9006, "#1006", "sale", "success", "900", "2025-08-01 10:00:01 +0300"),
        tx(9007, "#1007", "sale", "success", "700", "2025-09-01 10:00:01 +0300"),
    )


@tag("cloud")
@override_settings(**GATE)
class HistoryPaymentAcceptanceTests(TestCase):
    def setUp(self):
        self.tmp = TempLocal()
        base = self.tmp.__enter__()
        self.addCleanup(self.tmp.__exit__, None, None, None)
        register = base.parent / "register"
        register.mkdir()
        feb_workbook(register)
        run_register_import(register)
        folder = write_exports(
            base.parent / "shopify",
            extra_orders=extra_orders(),
            extra_transactions=extra_transactions(),
        )
        plan = hi.plan(folder, store_ref=REF, check_database=True)
        hi.execute(
            folder,
            store_ref=REF,
            expected_digest=plan.digest,
            approval_reference="Owner approval (synthetic)",
            actor_reference="operator",
            shop_domain=DOMAIN,
            **NAMES,
        )
        hi.recognise(REF, approval_reference="SH-14 (synthetic)", actor_reference="operator")
        self.admin = user("admin.accept@example.com", SUPER_ADMIN_ROLE)
        self.client = APIClient()

    # --- helpers --------------------------------------------------------------------------
    def key(self, name: str) -> str | None:
        return scalar(
            "SELECT sale_key FROM unified.sale WHERE channel_code = 'shopify'"
            " AND source_reference = %s",
            [name],
        )

    def facts(self, name: str) -> dict:
        from apps.business import selectors as bsel

        return bsel.one(
            f"SELECT s.* FROM {finance.facts_sql()} s WHERE s.sale_key = %(k)s",  # noqa: S608
            {"k": self.key(name)},
        )

    def queue_keys(self) -> list[str]:
        from apps.business import selectors as bsel

        rows = bsel.payments(
            channel="shopify",
            source="all",
            date_from=None,
            date_to=None,
            basis="to_verify",
            page_size=200,
        )["results"]
        return [r["sale_key"] for r in rows]

    def totals(self) -> tuple:
        """Figures that must never change through an acceptance."""
        with connection.cursor() as cur:
            cur.execute(
                f"""SELECT count(*) FILTER (WHERE f.financial_class = 'confirmed'),
                           coalesce(sum(f.net_amount)
                                    FILTER (WHERE f.financial_class = 'confirmed'), 0),
                           coalesce(sum(f.collected_amount), 0),
                           coalesce(sum(f.receivable_amount), 0),
                           count(*) FILTER (WHERE f.is_qualifying_purchase)
                      FROM {finance.facts_sql()} f WHERE f.source_system = 'shopify'"""  # noqa: S608
            )
            return cur.fetchone()

    def imported_state(self) -> list[tuple]:
        return list(
            Transaction.objects.order_by("key").values_list(
                "key", "kind", "status", "amount", "gateway", "gateway_verified"
            )
        )

    def accept(self):
        preview = ha.preview(REF)
        return ha.accept(
            REF,
            plan_digest=preview["plan_digest"],
            approval_reference="SH-17 (synthetic)",
            actor_reference="operator",
        )

    # --- eligibility ----------------------------------------------------------------------
    def test_preview_offers_only_successful_payments_of_paid_orders(self):
        preview = ha.preview(REF)
        names = {
            scalar('SELECT name FROM src_shopify."order" WHERE key = %s', [i["order_key"]])
            for i in ha.eligible(ha._closed_store(REF))
        }
        self.assertEqual(names, {"#1003", "#1005", "#1006"})
        self.assertEqual(preview["to_accept"], 3)
        self.assertEqual(Decimal(preview["to_accept_amount"]), Decimal("6800.00"))
        self.assertEqual(preview["currencies"], ["EGP"])
        self.assertEqual(preview["already_accepted"], 0)
        self.assertIn("cancelled", preview["excluded"])
        # Read-only: nothing is recorded by a preview.
        self.assertEqual(HistoryPaymentAcceptance.objects.count(), 0)
        # The figures after the acceptance keep every amount; only the evidence basis moves.
        now, after = preview["figures_now"], preview["figures_after"]
        for field in (
            "confirmed_sales",
            "confirmed_sales_value",
            "collected_value",
            "receivables_value",
            "gross_collections_value",
        ):
            self.assertEqual(now[field], after[field], field)
        self.assertEqual(after["payments_accepted"], 3)
        self.assertEqual(Decimal(after["payments_accepted_value"]), Decimal("6800.00"))
        self.assertEqual(
            now["payments_to_verify"] - after["payments_to_verify"], after["payments_accepted"]
        )

    def test_held_test_and_gateway_payments_are_never_eligible(self):
        store = ha._closed_store(REF)
        t1005 = Transaction.objects.get(order_key=f"{REF}:9005", kind="sale")
        t1003 = Transaction.objects.get(order_key=f"{REF}:9003", status="success")
        Transaction.objects.filter(pk=t1005.pk).update(test=True)
        Transaction.objects.filter(pk=t1003.pk).update(gateway_verified=True)
        sale_1006 = Transaction.objects.get(order_key=f"{REF}:9006", kind="sale")
        sale_1006.pk = f"{REF}:refund-9006"
        sale_1006.kind = "refund"
        sale_1006.save(force_insert=True)
        self.assertEqual(ha.eligible(store), [])
        excluded = ha.preview(REF)["excluded"]
        for reason in ("test", "gateway_verified", "refunded", "cancelled"):
            self.assertIn(reason, excluded, reason)
        # A held order (unresolved review) is excluded too.
        from apps.shopify.models import HistoryRecord

        Transaction.objects.filter(pk=t1003.pk).update(gateway_verified=False)
        self.assertEqual(len(ha.eligible(store)), 1)

        HistoryRecord.objects.create(
            batch_id=scalar("SELECT id FROM public.shopify_history_batch LIMIT 1"),
            entity="order",
            source_key="held-test",
            target_key=f"{REF}:9003",
            action="held_for_review",
            content_hash="0" * 64,
        )
        self.assertEqual(ha.eligible(store), [])

    def test_trading_store_payments_are_never_accepted(self):
        make_store("alpha")
        with self.assertRaises(Conflict):
            ha.preview("alpha")

    # --- apply, idempotency, digest -------------------------------------------------------
    def test_accept_changes_only_the_basis_and_the_queue(self):
        before_totals, before_imported = self.totals(), self.imported_state()
        queue_before = self.queue_keys()
        for name in ("#1003", "#1005", "#1006"):
            self.assertIn(self.key(name), queue_before, name)
        result = self.accept()
        self.assertEqual((result["accepted"], Decimal(result["total"])), (3, Decimal("6800.00")))
        self.assertEqual(self.totals(), before_totals)
        self.assertEqual(self.imported_state(), before_imported)
        queue_after = self.queue_keys()
        for name in ("#1003", "#1005", "#1006"):
            facts = self.facts(name)
            self.assertNotIn(self.key(name), queue_after, name)
            self.assertEqual(facts["collection_basis"], finance.HISTORICAL_ACCEPTANCE, name)
            self.assertIsNone(facts["verification_status"], name)
            self.assertEqual(Decimal(facts["unverified_amount"] or 0), Decimal(0), name)
            self.assertEqual(facts["staff_verified_amount"], Decimal(0), name)
        # Never gateway- or staff-verified: no verification record exists.
        self.assertEqual(scalar("SELECT count(*) FROM public.business_collection_verification"), 0)
        event = AuditEvent.objects.get(action=v.AUDIT_HISTORY_PAYMENTS_ACCEPTED)
        self.assertEqual(event.metadata["accepted"], 3)
        self.assertEqual(event.metadata["basis"], v.PAYMENT_ACCEPTANCE_BASIS)
        # Payment figures report the accepted payments separately.
        from apps.business import selectors as bsel

        figures = bsel.payment_figures(
            channel="shopify", source="all", date_from=None, date_to=None
        )
        self.assertEqual(figures["gross_acceptance"], 3)
        self.assertEqual(Decimal(figures["gross_acceptance_value"]), Decimal("6800.00"))

    def test_accept_is_idempotent_and_guarded_by_the_digest(self):
        stale = ha.preview(REF)["plan_digest"]
        with self.assertRaises(DomainError):
            ha.accept(REF, plan_digest=stale, approval_reference=" ", actor_reference="op")
        with self.assertRaises(ha.AcceptanceChanged):
            ha.accept(REF, plan_digest="0" * 64, approval_reference="x", actor_reference="op")
        self.accept()
        again = ha.preview(REF)
        self.assertEqual((again["to_accept"], again["already_accepted"]), (0, 3))
        # The old digest no longer matches: a repeated run accepts nothing twice.
        with self.assertRaises(ha.AcceptanceChanged):
            ha.accept(REF, plan_digest=stale, approval_reference="x", actor_reference="op")
        repeat = ha.accept(
            REF, plan_digest=again["plan_digest"], approval_reference="x", actor_reference="op"
        )
        self.assertEqual(repeat["accepted"], 0)
        self.assertEqual(HistoryPaymentAcceptance.objects.filter(voided_at__isnull=True).count(), 3)
        row = HistoryPaymentAcceptance.objects.first()
        with self.assertRaises(IntegrityError), transaction.atomic():
            HistoryPaymentAcceptance.objects.create(
                store=row.store,
                transaction_key=row.transaction_key,
                order_key=row.order_key,
                sale_key=row.sale_key,
                payment_key=row.payment_key,
                amount=row.amount,
                currency=row.currency,
                approval_reference="duplicate",
                accepted_by_reference="op",
            )
        with self.assertRaises(Exception), transaction.atomic():  # noqa: B017 - trigger
            HistoryPaymentAcceptance.objects.filter(pk=row.pk).delete()

    def test_void_restores_the_queue_and_keeps_the_rows(self):
        before = self.totals()
        self.accept()
        result = ha.void(REF, reason="test", approval_reference="x", actor_reference="op")
        self.assertEqual(result["voided"], 3)
        self.assertEqual(HistoryPaymentAcceptance.objects.count(), 3)
        self.assertEqual(self.totals(), before)
        self.assertIn(self.key("#1003"), self.queue_keys())
        self.assertEqual(self.facts("#1003")["collection_basis"], finance.RECORDED_UNVERIFIED)
        self.assertEqual(ha.preview(REF)["to_accept"], 3)

    def test_staff_verification_remains_available_and_takes_precedence(self):
        self.accept()
        key = self.key("#1003")
        self.client.force_authenticate(self.admin)
        detail = self.client.get(f"/api/v1/crm/sales/{key}/").json()
        self.assertEqual(Decimal(detail["financial"]["accepted_amount"]), Decimal("3500.00"))
        state = detail["financial"]["collection_verification"]
        self.assertTrue(state["applies"] and state["eligible"] and state["can_verify"])
        response = self.client.post(
            f"/api/v1/crm/sales/{key}/collection-verifications/",
            {
                "request_key": str(uuid4()),
                "amount": "3500.00",
                "collected_at": "2025-06-04T10:00:00+03:00",
                "collector_name": "Courier (synthetic)",
                "reference": "Receipt R-1003",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        facts = self.facts("#1003")
        self.assertEqual(facts["collection_basis"], finance.STAFF_VERIFIED)
        self.assertNotIn(key, self.queue_keys())

    def test_transaction_lists_flag_accepted_payments(self):
        from apps.shopify import history

        self.accept()
        flagged = [r for r in history.transactions(store_ref=REF)["results"] if r["accepted"]]
        self.assertEqual(len(flagged), 3)
        detail = history.order_detail(f"{REF}:9003")
        self.assertEqual(
            [t["status"] for t in detail["transactions"] if t["accepted"]], ["success"]
        )
