"""Unified views (B040 / T028): offline invariants of the view SQL. No database."""

import importlib
import re

from django.test import SimpleTestCase

M6 = importlib.import_module("apps.unified.migrations.0001_views")
VIEWS = dict(M6.VIEWS)

ALLOWED_SOURCES = (
    "crm.",
    "sales_history.",
    "src_kent_wnl.",
    "src_kent_fine_touch.",
    "sync.source",
    "unified.",
    "public.leads_opportunity",
    "public.calls_calloutcome",
    "public.calls_call",
    "lateral",
)


class UnifiedViewTests(SimpleTestCase):
    def test_expected_views(self):
        self.assertEqual(
            list(VIEWS),
            [
                "channel",
                "sale",
                "sale_line",
                "payment",
                "quote_request",
                "customer_channel",
                "customer_directory",
                "customer_360",
                "channel_product",
                "channel_variant",
                "master_catalogue",
                "set_component",
                "product_media",
                "unmapped_status",
            ],
        )

    def test_every_view_supports_the_channel_selector(self):
        for name, sql in VIEWS.items():
            with self.subTest(view=name):
                if name in ("master_catalogue", "customer_directory"):
                    self.assertIn("AS channel_codes", sql)
                elif name == "unmapped_status":
                    self.assertIn("source_system", sql)
                else:
                    self.assertIn("channel_code", sql)

    def test_views_read_only_approved_relations(self):
        pattern = re.compile(r"\b(?:FROM|JOIN)\s+([A-Za-z_][\w.\"]*)", re.I)
        for name, sql in VIEWS.items():
            for target in pattern.findall(sql):
                lowered = target.lower()
                if (
                    lowered in {"base", "activity"}
                    or "." not in lowered
                    and lowered.isidentifier()
                    and lowered in {"lateral"}
                ):
                    continue
                with self.subTest(view=name, target=target):
                    self.assertTrue(
                        lowered.startswith(ALLOWED_SOURCES) or lowered in {"base", "activity"},
                        target,
                    )

    def test_views_do_not_expose_channel_contact_details(self):
        """D9: contact data stays in the mirrors (identity resolution) and the CRM customer."""
        for name, sql in VIEWS.items():
            body = sql.lower()
            with self.subTest(view=name):
                for token in (
                    r"\.phone",
                    r"\.email",
                    r"author_",
                    r"\.first_name",
                    r"\.last_name",
                    r"address_line",
                    r"\.contact",
                    r"shipping_address",
                    r"\.notes",
                    r"\.message",
                ):
                    self.assertIsNone(re.search(token, body), token)

    def test_statuses_are_mapped_by_data_and_originals_kept(self):
        for name in ("sale", "payment"):
            sql = VIEWS[name]
            self.assertIn("crm.channel_status_map", sql)
            self.assertIn("'unknown'", sql)
        self.assertIn("source_order_status", VIEWS["sale"])
        self.assertIn("source_payment_status", VIEWS["sale"])
        self.assertIn("is_confirmed_sale", VIEWS["sale"])
        self.assertIn("is_collected", VIEWS["payment"])

    def test_confirmed_test_records_are_flagged(self):
        for name in ("sale", "payment", "quote_request"):
            self.assertIn("crm.confirmed_test_record", VIEWS[name])
            self.assertIn("is_test", VIEWS[name])

    def test_historical_sales_have_no_channel(self):
        sale = VIEWS["sale"]
        self.assertIn("NULL::text AS channel_code", sale)
        self.assertIn("'historical_import'::text AS source_system", sale)

    def test_only_views_and_functions_no_writes_or_grants(self):
        forward = "\n".join(M6.FORWARD).upper()
        for token in (
            "INSERT ",
            "UPDATE ",
            "DELETE ",
            "GRANT ",
            "CREATE ROLE",
            "TRUNCATE",
            "CREATE TABLE",
        ):
            self.assertNotIn(token, forward)
        for sql in M6.FUNCTIONS:
            self.assertIn("SET search_path = pg_catalog, pg_temp", sql)
            self.assertNotIn("SECURITY DEFINER", sql)

    def test_reverse_drops_everything_and_schema_restrict(self):
        self.assertEqual(M6.REVERSE[-1], "DROP SCHEMA unified RESTRICT")
        dropped = [x for x in M6.REVERSE if x.startswith("DROP VIEW")]
        self.assertEqual(len(dropped), len(VIEWS))
