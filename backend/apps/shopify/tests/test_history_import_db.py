"""Database-backed tests of the historical import of a former Shopify store (owner prompt of
2026-12-30). Tagged `cloud`: isolated database only (AGENTS.md §5). Synthetic exports, synthetic
register sales (the B039 test workbook) and a synthetic Kent Fine Touch catalogue row.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from django.db import DatabaseError, connection, transaction
from django.test import TestCase, override_settings, tag

from apps.audit.models import AuditEvent
from apps.core.errors import Conflict, DomainError
from apps.crm import vocabulary as cv
from apps.crm.models import (
    ChannelProductLink,
    ContactPoint,
    Customer,
    ExternalReference,
    MasterProduct,
    SourceSystem,
)
from apps.sales_history.models import SourceRow
from apps.sales_history.tests.test_import_db import run as run_register_import
from apps.sales_history.tests.test_offline import TempLocal, feb_workbook
from apps.shopify import history_import as hi
from apps.shopify import services, sync
from apps.shopify import vocabulary as v
from apps.shopify.models import (
    Discount,
    HistoryBatch,
    HistoryRecord,
    InventoryLevel,
    Order,
    Product,
    Store,
    Transaction,
    Variant,
)
from apps.shopify.tests.history_fixtures import order_rows, tx, write_exports
from apps.shopify.tests.test_shopify_db import GATE

REF = "kent_legacy"
NAMES = {"name_ar": "متجر Shopify السابق", "name_en": "Former Shopify store"}
DOMAIN = "kent-legacy-former.myshopify.com"


def kft_product(handle: str) -> str:
    row_id = "prd_" + uuid.uuid4().hex[:20]
    with connection.cursor() as cur:
        cur.execute(
            "INSERT INTO src_kent_fine_touch.product"
            " (id, handle, title_ar, status, created_at,"
            " sync_row_hash, sync_first_seen_at, sync_updated_at)"
            " VALUES (%s, %s, %s, 'Active', now(), repeat('a', 64), now(), now())",
            [row_id, handle, "طقم مكتب"],
        )
    return row_id


def rows(sql, params=None):
    with connection.cursor() as cur:
        cur.execute(sql, params or [])
        cols = [c.name for c in cur.description]
        return [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]


@tag("cloud")
@override_settings(**GATE)
class HistoryImportTests(TestCase):
    def setUp(self):
        self.tmp = TempLocal()
        base = self.tmp.__enter__()
        self.addCleanup(self.tmp.__exit__, None, None, None)
        register = base.parent / "register"
        register.mkdir()
        feb_workbook(register)
        run_register_import(
            register
        )  # +201000000001: register sales 2026-02-03 1000, 2026-05-02 2000
        self.kft_alpha = kft_product("desk-set-alpha")
        self.folder = write_exports(base.parent / "shopify")

    def plan(self):
        return hi.plan(self.folder, store_ref=REF, check_database=True)

    def execute(self, plan=None, approval="Owner approval 2026-12-30 (synthetic)"):
        plan = plan or self.plan()
        return hi.execute(
            self.folder,
            store_ref=REF,
            expected_digest=plan.digest,
            approval_reference=approval,
            actor_reference="operator",
            shop_domain=DOMAIN,
            **NAMES,
        )

    def decision(self, plan, entity, key):
        return next(d for d in plan.decisions if d.key == (entity, key))

    def sales(self):
        return rows(
            "SELECT * FROM unified.sale WHERE channel_code = 'shopify'"
            " AND removed_at_source IS NULL"
            " ORDER BY source_reference"
        )

    # --- plan -----------------------------------------------------------------------------------
    def test_plan_holds_probable_and_near_matches_never_links_on_proximity(self):
        plan = self.plan()
        # Same customer, same amount, one day apart: probable, but never proof on its own.
        probable = self.decision(plan, "order", "9001")
        self.assertEqual((probable.action, probable.reason), (v.H_HELD, v.HOLD_SALE_PROBABLE))
        self.assertEqual(len(probable.matched), 1)
        self.assertTrue(probable.matched[0].startswith("historical_import:"))
        held = self.decision(plan, "order", "9002")
        self.assertEqual((held.action, held.reason), (v.H_HELD, v.HOLD_SALE_NEAR_MATCH))
        self.assertEqual(self.decision(plan, "order", "9003").action, v.H_CREATED)
        self.assertEqual(self.decision(plan, "order", "9004").action, v.H_CREATED)
        stats = hi.statistics(plan)
        self.assertEqual(stats["comparison"]["customers_phones_in_crm"], 1)
        self.assertEqual(stats["comparison"]["products_same_handle_kent_fine_touch"], 1)
        self.assertEqual(stats["orders_linked_existing"], 0)
        self.assertEqual(stats["orders_held_total"], "3000.00")
        self.assertFalse(Store.objects.exists())  # a dry run writes nothing

    def test_existing_sale_recording_the_order_number_is_linked(self):
        from apps.sales_history.models import Sale as RegisterSale

        sale = RegisterSale.objects.filter(total_amount=Decimal("1000")).first()
        sale.invoice_number = "#1001"
        sale.save(update_fields=["invoice_number"])
        linked = self.decision(self.plan(), "order", "9001")
        self.assertEqual(linked.action, v.H_LINKED)
        self.assertEqual(linked.matched, [f"historical_import:{sale.pk}"])
        batch = self.execute()
        record = HistoryRecord.objects.get(batch=batch, source_key="9001")
        self.assertEqual(record.matched_sale_keys, [f"historical_import:{sale.pk}"])
        self.assertFalse(Order.objects.filter(shopify_id=9001).exists())

    def test_order_matching_a_register_row_under_review_is_held(self):
        row = SourceRow.objects.filter(resolution="needs_review").first()
        row.parsed_values = {
            **row.parsed_values,
            "phone_e164": "+201000000705",
            "sale_date": "2026-03-10",
            "total_amount": "900",
        }
        row.save(update_fields=["parsed_values"])
        extra = order_rows(
            "#1005",
            9005,
            created="2026-03-11 10:00:00 +0200",
            total="900",
            phone="'01000000705",
            billing="Held Row Person",
        )
        write_exports(self.folder, extra_orders=extra)
        held = self.decision(self.plan(), "order", "9005")
        self.assertEqual((held.action, held.reason), (v.H_HELD, v.HOLD_HELD_REGISTER_ROW))

    # --- execution --------------------------------------------------------------------------------
    def test_execute_imports_missing_records_once_and_reconciles(self):
        customers_before = Customer.objects.count()
        batch = self.execute()
        store = Store.objects.get(ref=REF)
        self.assertEqual(store.status, v.STORE_CLOSED)
        self.assertFalse(store.webhooks_enabled or store.sync_enabled)
        self.assertTrue(batch.reconciliation["ok"])
        self.assertEqual(batch.status, v.HISTORY_BATCH_COMPLETED)
        # Only the two new orders are sales; the linked and the held orders are not imported.
        self.assertEqual([s["source_reference"] for s in self.sales()], ["#1003", "#1004"])
        self.assertFalse(Order.objects.filter(shopify_id__in=(9001, 9002)).exists())
        self.assertFalse(
            Transaction.objects.filter(order_key__in=(f"{REF}:9001", f"{REF}:9002")).exists()
        )
        # No Shopify order is a confirmed sale: the exports carry no delivery confirmation.
        self.assertFalse(any(s["is_confirmed_sale"] for s in self.sales()))
        # Customers: 7001 (existing phone) links to the existing CRM customer, no duplicate.
        existing = ContactPoint.objects.get(kind="phone", value="+201000000001").customer_id
        link = ExternalReference.objects.get(
            system="shopify", external_id=f"{REF}:7001", status="active"
        )
        self.assertEqual(link.customer_id, existing)
        self.assertEqual(
            ContactPoint.objects.filter(kind="phone", value="+201000000001").count(), 1
        )
        self.assertGreater(Customer.objects.count(), customers_before)  # new buyers only
        sale_1003 = next(s for s in self.sales() if s["source_reference"] == "#1003")
        self.assertIsNotNone(sale_1003["customer_id"])
        self.assertNotEqual(sale_1003["customer_id"], existing)
        # Records, evidence and audit.
        counts = dict(
            HistoryRecord.objects.filter(batch=batch, entity="order").values_list(
                "source_key", "action"
            )
        )
        self.assertEqual(
            counts,
            {"9001": v.H_HELD, "9002": v.H_HELD, "9003": v.H_CREATED, "9004": v.H_CREATED},
        )
        held = HistoryRecord.objects.get(batch=batch, source_key="9002")
        self.assertIsNotNone(held.payload)
        self.assertIsNone(HistoryRecord.objects.get(batch=batch, source_key="9003").payload)
        order = Order.objects.get(shopify_id=9003)
        self.assertEqual((order.tags, order.discount_codes), (["Facebook"], ["عرض خاص"]))
        self.assertEqual(Discount.objects.filter(store=store).count(), 2)
        self.assertEqual(InventoryLevel.objects.filter(store=store).count(), 3)
        self.assertTrue(AuditEvent.objects.filter(action=v.AUDIT_HISTORY_IMPORTED).exists())
        channel = SourceSystem.objects.get(code=v.SOURCE)
        self.assertTrue(channel.is_active)
        self.assertEqual(channel.name_en, v.HISTORICAL_CHANNEL_NAME_EN)  # a distinct source
        self.assertNotIn("example.com", str(batch.statistics) + str(batch.reconciliation))

    def test_customer_360_shows_imported_purchase_and_abandoned_checkout(self):
        self.execute()
        buyer = ExternalReference.objects.get(
            system="shopify", external_id=f"{REF}:7002"
        ).customer_id
        entries = rows(
            "SELECT entry_type, channel_code FROM unified.customer_360 WHERE customer_id = %s",
            [buyer],
        )
        self.assertIn("shopify", {e["channel_code"] for e in entries})
        reader = ExternalReference.objects.filter(
            system="shopify", external_id=f"{REF}:7003"
        ).first()
        if reader is not None:  # an e-mail-only account may go to identity review instead
            types = {
                e["entry_type"]
                for e in rows(
                    "SELECT entry_type FROM unified.customer_360 WHERE customer_id = %s",
                    [reader.customer_id],
                )
            }
            self.assertTrue(any("checkout" in t for t in types))

    def test_lifecycle_of_existing_customer_is_not_changed(self):
        existing = Customer.objects.get(contacts__value="+201000000001")
        stage = existing.lifecycle_stage
        self.execute()
        existing.refresh_from_db()
        self.assertEqual(existing.lifecycle_stage, stage)

    def test_closed_store_catalogue_is_history_not_offer(self):
        self.execute()
        products = {
            r["handle"]: r
            for r in rows("SELECT * FROM unified.channel_product WHERE channel_code = 'shopify'")
        }
        alpha = products["desk-set-alpha"]
        self.assertEqual((alpha["source_status"], alpha["status"]), ("active", "hidden"))
        self.assertFalse(alpha["is_purchasable"])
        self.assertIsNone(alpha["price_min"])
        self.assertEqual(alpha["availability_state"], "not_tracked")
        self.assertIsNone(alpha["available_qty"])
        variants = rows(
            "SELECT price, available_qty FROM unified.channel_variant"
            " WHERE channel_code = 'shopify'"
        )
        self.assertTrue(
            variants and all(x["price"] is None and x["available_qty"] is None for x in variants)
        )
        # The historical prices stay in the store's own copy.
        self.assertEqual(
            sorted(
                Variant.objects.filter(store__ref=REF, price__gt=0).values_list("price", flat=True)
            ),
            [Decimal("1000.00"), Decimal("1100.00"), Decimal("1750.00")],
        )
        payments = rows("SELECT reference FROM unified.payment WHERE channel_code = 'shopify'")
        self.assertTrue(payments and all(p["reference"] is None for p in payments))

    def test_products_are_suggested_to_the_kent_fine_touch_master(self):
        self.execute()
        alpha_key = Product.objects.get(store__ref=REF, handle="desk-set-alpha").key
        link = ChannelProductLink.objects.get(channel_id="shopify", source_product_pk=alpha_key)
        self.assertEqual(link.link_status, cv.LINK_SUGGESTED)  # never confirmed automatically
        kft = ChannelProductLink.objects.get(
            channel_id="kent_fine_touch", source_product_pk=self.kft_alpha
        )
        self.assertEqual(kft.master_product_id, link.master_product_id)
        self.assertEqual(link.master_product.status, cv.MASTER_PROPOSED)
        self.assertFalse(
            ChannelProductLink.objects.filter(channel_id="shopify").exclude(pk=link.pk).exists()
        )

    def test_existing_confirmed_master_is_reused(self):
        master = MasterProduct.objects.create(name_ar="طقم", status=cv.MASTER_ACTIVE)
        ChannelProductLink.objects.create(
            master_product=master,
            channel_id="kent_fine_touch",
            source_product_pk=self.kft_alpha,
            link_status=cv.LINK_CONFIRMED,
            decided_at="2026-12-01T10:00:00Z",
        )
        self.execute()
        link = ChannelProductLink.objects.get(channel_id="shopify")
        self.assertEqual(link.master_product_id, master.pk)
        self.assertEqual(MasterProduct.objects.count(), 1)

    # --- idempotency and safeguards ---------------------------------------------------------------
    def test_rerun_changes_nothing(self):
        first = self.execute()
        snapshot = (Customer.objects.count(), Order.objects.count(), Transaction.objects.count())
        plan = self.plan()
        self.assertTrue(
            all(d.action in (v.H_UNCHANGED, v.H_LINKED, v.H_HELD) for d in plan.decisions)
        )
        second = self.execute(plan)
        self.assertTrue(second.reconciliation["ok"])
        self.assertEqual(
            (Customer.objects.count(), Order.objects.count(), Transaction.objects.count()), snapshot
        )
        self.assertEqual(len(self.sales()), 2)
        with self.assertRaises(hi.AlreadyImported):  # the same reviewed plan only once
            self.execute(plan)
        with self.assertRaises(hi.AlreadyImported):  # the first plan's digest is recognised too
            hi.execute(
                self.folder,
                store_ref=REF,
                expected_digest=first.plan_digest,
                approval_reference="approval",
                actor_reference="operator",
                shop_domain=DOMAIN,
                **NAMES,
            )

    def test_changed_plan_writes_nothing(self):
        with self.assertRaises(hi.PlanMismatch):
            hi.execute(
                self.folder,
                store_ref=REF,
                expected_digest="0" * 64,
                approval_reference="approval",
                actor_reference="operator",
                shop_domain=DOMAIN,
                **NAMES,
            )
        self.assertFalse(Store.objects.exists())
        self.assertFalse(HistoryBatch.objects.exists())

    def test_execution_needs_an_approval_and_a_closed_store(self):
        with self.assertRaises(DomainError):
            self.execute(approval=" ")
        Store.objects.create(
            ref=REF,
            shop_domain="live-store.myshopify.com",
            credential_ref="LIVE",
            status=v.STORE_ACTIVE,
            **NAMES,
        )
        with self.assertRaises(hi.StoreNotClosed):
            self.execute()

    def test_reconciliation_difference_rolls_everything_back(self):
        original = hi.expected_counts

        def wrong(plan):
            counts = original(plan)
            counts["orders"] += 1
            return counts

        hi.expected_counts = wrong
        try:
            with self.assertRaises(hi.ReconciliationFailed):
                self.execute()
        finally:
            hi.expected_counts = original
        self.assertFalse(Store.objects.exists())
        self.assertFalse(Order.objects.exists())

    def test_closed_store_can_never_be_switched_on(self):
        self.execute()
        store = Store.objects.get(ref=REF)
        with self.assertRaises(services.StoreClosed):
            services.set_switches(store.pk, status=v.STORE_ACTIVE, actor=None)
        with self.assertRaises(services.StoreClosed):
            services.set_switches(store.pk, sync_enabled=True, actor=None)
        with self.assertRaises(sync.SyncUnavailable):
            sync.request(store.pk, v.RUN_IMPORT, actor=None)

    def test_history_cannot_be_deleted(self):
        self.execute()
        with self.assertRaises(DatabaseError), transaction.atomic():
            HistoryRecord.objects.all().delete()
        with self.assertRaises(DatabaseError), transaction.atomic():
            HistoryBatch.objects.all().delete()

    # --- review of held orders and reversal ------------------------------------------------------
    def test_held_order_marked_duplicate_is_never_imported(self):
        batch = self.execute()
        held = HistoryRecord.objects.get(batch=batch, source_key="9002")
        hi.resolve_held(
            held.pk, resolution=v.RESOLVE_DUPLICATE, approval_reference="SA", actor_reference="sa"
        )
        self.assertFalse(Order.objects.filter(shopify_id=9002).exists())
        held.refresh_from_db()
        self.assertEqual(held.resolution, v.RESOLVE_DUPLICATE)
        with self.assertRaises(Conflict):
            hi.resolve_held(
                held.pk, resolution=v.RESOLVE_IMPORT, approval_reference="SA", actor_reference="sa"
            )
        # A later re-run keeps it linked.
        self.assertEqual(self.decision(self.plan(), "order", "9002").action, v.H_LINKED)

    def test_held_order_imported_after_review(self):
        batch = self.execute()
        held = HistoryRecord.objects.get(batch=batch, source_key="9002")
        hi.resolve_held(
            held.pk, resolution=v.RESOLVE_IMPORT, approval_reference="SA", actor_reference="sa"
        )
        order = Order.objects.get(shopify_id=9002)
        self.assertEqual(order.total_price, Decimal("2000.00"))
        self.assertEqual(len(self.sales()), 3)
        self.assertTrue(AuditEvent.objects.filter(action=v.AUDIT_HISTORY_RECORD_RESOLVED).exists())
        # The batch's expected figures include the order imported after review.
        batch.refresh_from_db()
        self.assertTrue(batch.reconciliation["ok"])
        self.assertEqual(batch.reconciliation["resolved_imports"], 1)
        expected = {k: c["expected"] for k, c in batch.reconciliation["checks"].items()}
        self.assertTrue(hi.reconcile(batch.store, expected)["ok"])

    def test_revert_tombstones_what_the_batch_created(self):
        batch = self.execute()
        outcome = hi.revert(batch.pk, approval_reference="Owner", actor_reference="operator")
        self.assertEqual(self.sales(), [])
        self.assertEqual(Order.objects.filter(store__ref=REF, removed_at__isnull=True).count(), 0)
        self.assertGreater(Order.objects.filter(store__ref=REF).count(), 0)  # nothing deleted
        self.assertEqual(outcome["product_link:withdrawn"], 2)
        self.assertEqual(
            set(ChannelProductLink.objects.values_list("link_status", flat=True)),
            {cv.LINK_REJECTED},
        )
        self.assertEqual(
            set(MasterProduct.objects.values_list("status", flat=True)), {cv.MASTER_RETIRED}
        )
        batch.refresh_from_db()
        self.assertEqual(batch.status, v.HISTORY_BATCH_REVERTED)
        with self.assertRaises(Conflict):
            hi.revert(batch.pk, approval_reference="Owner", actor_reference="operator")
        self.assertTrue(AuditEvent.objects.filter(action=v.AUDIT_HISTORY_REVERTED).exists())

    # --- owner-approved historical recognition (SH-14) ---------------------------------------
    def facts(self, mode=None):
        from apps.business import finance

        return {
            r["source_reference"]: r
            for r in rows(
                f"SELECT * FROM {finance.facts_sql(recognitions=mode)} f"  # noqa: S608
                " WHERE f.source_system = 'shopify'"
            )
        }

    def test_recognition_preview_then_apply_counts_fulfilled_orders_only(self):
        from apps.shopify.models import HistoryRecognition

        self.execute()
        self.assertEqual(self.facts()["#1003"]["financial_class"], "open")
        preview = hi.recognition_preview(REF)
        self.assertEqual((preview["eligible_orders"], preview["to_recognise"]), (1, 1))
        self.assertEqual(preview["confirmed_without"]["sales"], 0)
        self.assertEqual(preview["confirmed_with"]["sales"], 1)
        self.assertFalse(HistoryRecognition.objects.exists())  # preview writes nothing
        with self.assertRaises(DomainError):
            hi.recognise(REF, approval_reference=" ", actor_reference="operator")
        result = hi.recognise(REF, approval_reference="SH-14 owner", actor_reference="operator")
        self.assertEqual((result["recognised"], result["total"]), (1, "3500.00"))
        facts = self.facts()
        f1003 = facts["#1003"]
        self.assertEqual(f1003["financial_class"], "confirmed")
        self.assertTrue(f1003["is_historical_recognition"])
        self.assertTrue(f1003["is_purchase"])
        # Cancelled (#1004) stays cancelled; nothing about payments or delivery changes.
        self.assertEqual(facts["#1004"]["financial_class"], "cancelled")
        self.assertFalse(f1003["is_confirmed_sale"])  # no delivery event invented
        self.assertEqual(Decimal(f1003["collected_amount"]), Decimal("3500.00"))
        self.assertEqual(f1003["collection_basis"], "recorded_unverified")
        self.assertTrue(AuditEvent.objects.filter(action=v.AUDIT_HISTORY_RECOGNISED).exists())
        # Idempotent.
        again = hi.recognise(REF, approval_reference="SH-14 owner", actor_reference="operator")
        self.assertEqual((again["recognised"], again["already_recognised"]), (0, 1))
        self.assertEqual(HistoryRecognition.objects.count(), 1)
        # The purchase counts for the customer's lifecycle evidence.
        from apps.business import lifecycle

        self.assertEqual(lifecycle.lifecycle_check(f1003["customer_id"])["qualifying_purchases"], 1)
        with self.assertRaises(DatabaseError), transaction.atomic():
            HistoryRecognition.objects.all().delete()

    def test_recognition_void_and_revert_withdraw_it(self):
        from apps.shopify.models import HistoryRecognition

        batch = self.execute()
        hi.recognise(REF, approval_reference="SH-14 owner", actor_reference="operator")
        with self.assertRaises(DomainError):
            hi.void_recognition(REF, reason="", approval_reference="x", actor_reference="o")
        self.assertEqual(
            hi.void_recognition(REF, reason="test", approval_reference="x", actor_reference="o"),
            {"voided": 1},
        )
        self.assertEqual(self.facts()["#1003"]["financial_class"], "open")
        hi.recognise(REF, approval_reference="SH-14 again", actor_reference="operator")
        outcome = hi.revert(batch.pk, approval_reference="Owner", actor_reference="operator")
        self.assertEqual(outcome["recognition:voided"], 1)
        self.assertEqual(HistoryRecognition.objects.filter(voided_at__isnull=True).count(), 0)
        self.assertEqual(HistoryRecognition.objects.count(), 2)  # kept, voided

    def test_recognition_never_applies_to_an_open_store(self):
        self.execute()
        Store.objects.filter(ref=REF).update(status=v.STORE_DISABLED)
        with self.assertRaises(Conflict):
            hi.recognise(REF, approval_reference="SH-14", actor_reference="operator")
        self.assertEqual(self.facts("simulate")["#1003"]["financial_class"], "open")

    def test_store_list_shows_the_closed_store(self):
        from apps.shopify import selectors

        self.execute()
        stores = selectors.overview()["stores"]
        self.assertEqual([(s["ref"], s["status"]) for s in stores], [(REF, v.STORE_CLOSED)])


@tag("cloud")
@override_settings(**GATE)
class HistoryImportExtraTransactionTests(TestCase):
    """A file changed after the dry run is refused (plan digest)."""

    def test_changed_file_after_dry_run_is_refused(self):
        with TempLocal() as base:
            folder = write_exports(base / "shopify")
            plan = hi.plan(folder, store_ref=REF, check_database=True)
            write_exports(
                folder,
                extra_transactions=[
                    tx(9003, "#1003", "sale", "success", "1", "2025-06-04 10:00:00 +0300")
                ],
            )
            with self.assertRaises(hi.PlanMismatch):
                hi.execute(
                    folder,
                    store_ref=REF,
                    expected_digest=plan.digest,
                    approval_reference="approval",
                    actor_reference="operator",
                    shop_domain=DOMAIN,
                    **NAMES,
                )
        self.assertFalse(Store.objects.exists())
