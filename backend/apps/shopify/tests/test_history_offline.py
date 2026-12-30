"""Offline tests of the historical import of a former Shopify store: the CSV parser and the
files-only plan (no database). Synthetic exports only."""

from __future__ import annotations

import shutil
import tempfile
from decimal import Decimal

from django.test import SimpleTestCase

from apps.sales_history.tests.test_offline import TempLocal
from apps.shopify import history_csv as h
from apps.shopify import history_import as hi
from apps.shopify import vocabulary as v
from apps.shopify.tests.history_fixtures import order_rows, tx, write_exports


class ParserTests(SimpleTestCase):
    def setUp(self):
        self.tmp = TempLocal()
        self.folder = write_exports(self.tmp.__enter__())
        self.addCleanup(self.tmp.__exit__, None, None, None)
        self.export = h.parse(self.folder)

    def one(self, entity, key):
        return next(r for r in self.export.by_entity(entity) if r.source_key == key)

    def test_all_seven_exports_are_recognised_by_their_header(self):
        self.assertEqual(sorted(self.export.files), sorted(v.HISTORY_FILE_KINDS))
        self.assertEqual(self.export.skipped, [])
        self.assertEqual(dict(self.export.issues), {})

    def test_file_names_do_not_matter_and_copies_are_skipped(self):
        shutil.copy(self.folder / "orders_export_1.csv", self.folder / "renamed (2).csv")
        export = h.parse(self.folder)
        self.assertEqual(len(export.by_entity("order")), 4)
        self.assertIn(
            {"file": "renamed (2).csv", "reason": "duplicate_copy", "kind": "orders"},
            export.skipped,
        )

    def test_missing_export_is_reported(self):
        (self.folder / "discounts_export_1.csv").unlink()
        export = h.parse(self.folder)
        self.assertEqual(export.issues["missing_file:discounts"], 1)

    def test_identifiers_keep_shopify_ids_and_synthetic_ids_are_negative_and_stable(self):
        order = self.one("order", "9003").data
        self.assertEqual((order["id"], order["name"]), (9003, "#1003"))
        product = self.one("product", "desk-set-alpha").data
        self.assertLess(product["id"], 0)
        self.assertEqual(product["id"], h.synthetic_id("product", "desk-set-alpha"))
        self.assertTrue(all(x["id"] < 0 for x in product["variants"]))
        self.assertTrue(all(x["id"] < 0 for x in order["lines"] + order["transactions"]))
        again = h.parse(self.folder)
        self.assertEqual([r.digest for r in again.records], [r.digest for r in self.export.records])

    def test_spreadsheet_guard_apostrophes_are_removed(self):
        customer = self.one("customer", "7001").data
        self.assertEqual(customer["phone"], "+201000000001")
        self.assertEqual(customer["email_marketing"], "subscribed")
        self.assertEqual(self.one("customer", "7002").data["addresses"][0]["phone"], "01000000702")

    def test_order_lines_transactions_and_evidence(self):
        order = self.one("order", "9003").data
        self.assertEqual(len(order["lines"]), 2)
        self.assertEqual(order["total_line_items_price"], Decimal("3500.00"))
        self.assertEqual(order["payment_method"], v.METHOD_COD)
        self.assertEqual([t["status"] for t in order["transactions"]], ["pending", "success"])
        self.assertFalse(any(t["gateway_verified"] for t in order["transactions"]))
        self.assertEqual(order["_discount_codes"], ["عرض خاص"])
        self.assertEqual(order["_tags"], ["Facebook"])
        self.assertEqual(order["source_name"], "shopify_draft_order")
        # Lines matched to the imported products by name ("Title - Variant" or the title).
        self.assertTrue(all(line["product_id"] for line in order["lines"]))

    def test_fulfilment_is_never_a_delivery_confirmation(self):
        fulfillments = self.one("order", "9001").data["fulfillments"]
        self.assertEqual(len(fulfillments), 1)
        self.assertEqual(fulfillments[0]["status"], "success")
        self.assertEqual(fulfillments[0]["shipment_status"], "")
        self.assertEqual(self.one("order", "9002").data["fulfillments"], [])

    def test_orders_and_checkouts_link_to_the_export_customer(self):
        self.assertEqual(self.one("order", "9001").data["customer_id"], 7001)  # by e-mail
        self.assertEqual(self.one("order", "9002").data["customer_id"], 7001)  # by phone
        self.assertIsNone(self.one("order", "9004").data["customer_id"])  # guest
        self.assertEqual(self.one("abandoned_checkout", "55000000000001").data["customer_id"], 7003)
        self.assertIsNone(self.one("abandoned_checkout", "55000000000002").data["customer_id"])

    def test_inventory_levels_attach_to_variants(self):
        levels = self.export.by_entity("inventory_level")
        self.assertEqual(len(levels), 3)
        alpha = self.one("product", "desk-set-alpha").data
        items = {x["inventory_item_id"] for x in alpha["variants"]}
        self.assertTrue({lv.data["inventory_item_id"] for lv in levels[:2]} <= items)

    def test_internal_reconciliation_of_the_files(self):
        checks = self.export.checks
        self.assertEqual(checks["orders"], 4)
        self.assertEqual(checks["order_total"], "8250.00")
        self.assertEqual(
            checks["orders_by_financial_status"], {"paid": 2, "pending": 1, "voided": 1}
        )
        self.assertTrue(checks["paid_reconciles"])
        self.assertEqual(checks["orders_line_sum_mismatch"], 0)
        self.assertEqual(checks["transactions_for_unknown_orders"], 0)
        self.assertEqual((checks["products"], checks["variants"], checks["images"]), (3, 4, 3))
        self.assertEqual(checks["discounts"], 2)

    def test_order_without_id_is_excluded_not_invented(self):
        rows = order_rows("#1099", "", created="2026-01-01 10:00:00 +0200", total="10")
        folder = write_exports(self.folder, extra_orders=rows)
        export = h.parse(folder)
        record = next(r for r in export.by_entity("order") if r.source_key == "#1099")
        self.assertEqual(record.issues, [v.EXCLUDE_NO_IDENTIFIER])

    def test_files_only_plan_imports_everything_and_has_a_stable_digest(self):
        plan = hi.plan(self.folder, store_ref="kent_legacy", check_database=False)
        actions = {d.action for d in plan.decisions}
        self.assertEqual(actions, {v.H_CREATED})
        again = hi.plan(self.folder, store_ref="kent_legacy", check_database=False)
        self.assertEqual(plan.digest, again.digest)
        other = hi.plan(self.folder, store_ref="other_store", check_database=False)
        self.assertNotEqual(plan.digest, other.digest)
        stats = hi.statistics(plan)
        self.assertEqual(stats["orders_to_import"], 4)
        self.assertEqual(stats["orders_to_import_total"], "8250.00")
        self.assertNotIn("sample.repeat@example.com", str(stats))
        self.assertNotIn("201000000001", str(stats))

    def test_changed_file_changes_the_digest(self):
        plan = hi.plan(self.folder, store_ref="kent_legacy", check_database=False)
        write_exports(
            self.folder,
            extra_transactions=[
                tx(9003, "#1003", "sale", "success", "1", "2025-06-04 10:00:00 +0300")
            ],
        )
        self.assertNotEqual(
            plan.digest, hi.plan(self.folder, store_ref="kent_legacy", check_database=False).digest
        )

    def test_held_payload_round_trip(self):
        data = self.one("order", "9003").data
        restored = hi.restore(hi.jsonable(data))
        self.assertEqual(h.content_hash(restored), h.content_hash(data))


class CommandGuardTests(SimpleTestCase):
    def test_source_outside_local_is_refused(self):
        from django.core.management import call_command
        from django.core.management.base import CommandError

        with tempfile.TemporaryDirectory() as outside, self.assertRaises(CommandError):
            call_command("import_shopify_history", source=outside)
