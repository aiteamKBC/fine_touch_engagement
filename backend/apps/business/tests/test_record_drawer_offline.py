# ruff: noqa: E501
"""Application-wide record drawer (owner prompt "Unified Engagement Center — Complete Application
Experience & Business Integration", 2026-12-17): payment and opportunity details, Product 360
figures and the drill-down filters behind product and report figures.

Offline: SQL is checked as text and the API with mocked selectors; no query reaches a database.
The same queries were reconciled read-only against the central CRM data
(Engineering/integration/record-drawer.md).
"""

import uuid
from unittest import mock

from django.test import SimpleTestCase

from apps.business import selectors
from apps.business.tests.test_api_offline import ADMIN, AGENT, CHANNELS, call, page
from apps.business.tests.test_customer360_offline import squash

PRODUCT = "kent_fine_touch:product:42"
PAYMENT = "kent_wnl:attempt:7"
OPPORTUNITY_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000f1")


class Row(dict):
    """A database row stub: every column the selector reads is present (None)."""

    def __missing__(self, key):
        return None


class CaptureMixin:
    def capture(self, fn, *args, **kwargs):
        """Run a selector with paged/one/rows replaced; returns every (sql, params) it issued."""
        seen: list[tuple[str, dict]] = []

        def record(answer):
            def inner(sql, params=None, *_a, **_k):
                seen.append((squash(sql), dict(params or {})))
                return answer()

            return inner

        with (
            mock.patch.object(selectors, "paged", side_effect=record(lambda: {"results": []})),
            mock.patch.object(selectors, "one", side_effect=record(Row)),
            mock.patch.object(selectors, "rows", side_effect=record(list)),
        ):
            result = fn(*args, **kwargs)
        return seen, result


class SalesFilterSqlTests(CaptureMixin, SimpleTestCase):
    def sales(self, **filters):
        seen, _ = self.capture(
            selectors.sales, channel=None, source="all", date_from=None, date_to=None, **filters
        )
        return seen

    def test_product_filter_matches_one_channel_product_line(self):
        seen = self.sales(product_key=PRODUCT)
        listing, params = seen[0]
        self.assertIn("pl.product_key = %(product_key)s", listing)
        # Current lines only: a line removed from an order that still exists no longer matches
        # (order-line rule 2026-12-18); deleted orders keep their lines.
        self.assertIn(squash(selectors.current_line("pl", "s")), listing)
        self.assertEqual(params["product_key"], PRODUCT)
        # The summary is computed over exactly the same filter.
        self.assertIn("pl.product_key = %(product_key)s", seen[1][0])

    def test_identified_filter(self):
        self.assertIn("s.customer_id IS NULL", self.sales(identified=False)[0][0])
        self.assertIn("s.customer_id IS NOT NULL", self.sales(identified=True)[0][0])
        self.assertNotIn("s.customer_id IS", self.sales()[0][0])

    def test_payment_method_uses_the_report_key(self):
        listing, params = self.sales(payment_method="unknown")[0]
        self.assertIn(
            "coalesce(nullif(lower(s.payment_method), ''), 'unknown') = %(payment_method)s",
            listing,
        )
        self.assertEqual(params["payment_method"], "unknown")

    def test_report_groups_methods_with_the_same_key(self):
        with mock.patch.object(selectors, "totals", return_value={}):
            seen, _ = self.capture(
                selectors.sales_report,
                channel=None,
                source="all",
                date_from=None,
                date_to=None,
                group="month",
            )
        self.assertTrue(any(selectors.PAYMENT_METHOD_KEY in sql for sql, _ in seen))

    def test_buyers_of_one_product(self):
        seen, _ = self.capture(
            selectors.buyers, channel=None, date_from=None, date_to=None, product_key=PRODUCT
        )
        self.assertTrue(all("pl.product_key = %(product_key)s" in sql for sql, _ in seen))
        self.assertTrue(all("s.is_qualifying_purchase" in sql for sql, _ in seen))

    def test_product_lines_of_one_channel_product(self):
        seen, _ = self.capture(
            selectors.product_sales, channel=None, date_from=None, date_to=None, product_key=PRODUCT
        )
        self.assertTrue(all("l.product_key = %(product_key)s" in sql for sql, _ in seen))
        self.assertFalse(any("%(product_ref)s" in sql for sql, _ in seen))

    def test_quotes_of_one_product(self):
        seen, _ = self.capture(selectors.quote_requests, channel=None, product_key=PRODUCT)
        self.assertIn("q.product_key = %(product_key)s", seen[0][0])


class Product360SqlTests(CaptureMixin, SimpleTestCase):
    def test_figures_follow_the_dashboard_rules(self):
        seen, _ = self.capture(selectors.product_sales_summary, PRODUCT)
        figures, params = seen[0]
        self.assertEqual(params, {"k": PRODUCT})
        # Confirmed sales only (Option A), test records excluded, own lines only; records removed
        # at the source are kept, lines removed from a current order are not (2026-12-18).
        for clause in (
            "s.financial_class = 'confirmed'",
            "NOT s.is_test",
            "l.product_key = %(k)s",
        ):
            self.assertIn(clause, figures)
        self.assertIn(squash(selectors.current_line()), figures)
        self.assertNotIn("s.removed_at_source IS NULL", figures)
        # Buyers: distinct identified customers with a qualifying purchase (no name matching).
        self.assertIn(
            "count(DISTINCT s.customer_id) FILTER (WHERE s.is_qualifying_purchase)", figures
        )
        self.assertIn("FILTER (WHERE s.customer_id IS NULL))::int AS unidentified_orders", figures)
        # Missing quantities or values are counted, never treated as zero silently.
        self.assertIn("AS lines_without_quantity", figures)
        self.assertIn("AS mixed_currency", figures)
        all_orders, params = seen[1]
        self.assertIn("pl.product_key = %(product_key)s", all_orders)

    def test_detail_counts_quotations_like_the_quotation_list(self):
        def capture_detail(with_sales):
            with mock.patch.object(selectors, "product_sales_summary", return_value={"units": 0}):
                return self.capture(selectors.product_detail, PRODUCT, with_sales=with_sales)

        seen, result = capture_detail(True)
        quotes = [sql for sql, _ in seen if "FROM unified.quote_request" in sql]
        self.assertTrue(quotes)
        self.assertIn("NOT is_test AND removed_at_source IS NULL", quotes[0])
        self.assertEqual(result["sales"], {"units": 0})
        _, result = capture_detail(False)
        self.assertNotIn("sales", result)


class DetailSqlTests(CaptureMixin, SimpleTestCase):
    def test_payment_detail_uses_the_payment_facts(self):
        seen, result = self.capture(selectors.payment_detail, PAYMENT)
        sql, params = seen[0]
        self.assertIn("AS needs_verification", sql)  # same facts as lists and figures
        self.assertEqual(params, {"k": PAYMENT})
        self.assertEqual(set(result), {"payment", "sale", "related_payments"})
        related, _ = seen[2]
        self.assertIn("p.payment_key <> %(k)s", related)

    def test_opportunity_detail_reads_recorded_facts_only(self):
        seen, result = self.capture(selectors.opportunity_detail, OPPORTUNITY_ID)
        sql = seen[0][0]
        self.assertIn("FROM public.leads_opportunity o", sql)
        for invented in ("probability", "forecast", "expected"):
            self.assertNotIn(invented, sql)
        self.assertIn("q.opportunity_id = %(id)s", seen[1][0])
        self.assertIn("quote_requests", result)


@mock.patch.object(selectors, "channels", return_value=CHANNELS)
class RecordDrawerApiTests(SimpleTestCase):
    def test_payment_detail_needs_sales_access(self, _channels):
        path = f"/api/v1/crm/payments/{PAYMENT}/"
        with mock.patch.object(selectors, "payment_detail", return_value={"payment": {}}) as detail:
            self.assertEqual(call(ADMIN, "get", path).status_code, 200)
            detail.assert_called_once_with(PAYMENT)
            self.assertEqual(call(AGENT, "get", path).status_code, 403)
            detail.assert_called_once()

    def test_opportunity_detail_needs_quotation_access(self, _channels):
        path = f"/api/v1/crm/opportunities/{OPPORTUNITY_ID}/"
        with mock.patch.object(selectors, "opportunity_detail", return_value={}) as detail:
            self.assertEqual(call(ADMIN, "get", path).status_code, 200)
            detail.assert_called_once_with(OPPORTUNITY_ID)
            self.assertEqual(call(AGENT, "get", path).status_code, 403)

    def test_sales_filters_are_validated_and_passed(self, _channels):
        with mock.patch.object(selectors, "sales", return_value=page([], summary={})) as sales:
            response = call(
                ADMIN,
                "get",
                f"/api/v1/crm/sales/?product={PRODUCT}&identified=false&payment_method=cod",
            )
            self.assertEqual(response.status_code, 200)
            kwargs = sales.call_args.kwargs
            self.assertEqual(kwargs["product_key"], PRODUCT)
            self.assertIs(kwargs["identified"], False)
            self.assertEqual(kwargs["payment_method"], "cod")
            for bad in ("product=not a key", "payment_method=DROP;TABLE"):
                self.assertEqual(call(ADMIN, "get", f"/api/v1/crm/sales/?{bad}").status_code, 400)

    def test_product_filter_reaches_buyers_lines_and_quotes(self, _channels):
        for path, name, arg in (
            ("/api/v1/crm/dashboard/buyers/", "buyers", "product_key"),
            ("/api/v1/crm/dashboard/product-sales/", "product_sales", "product_key"),
            ("/api/v1/crm/quotes/", "quote_requests", "product_key"),
        ):
            with (
                self.subTest(path=path),
                mock.patch.object(selectors, name, return_value={}) as sel,
            ):
                self.assertEqual(call(ADMIN, "get", f"{path}?product={PRODUCT}").status_code, 200)
                self.assertEqual(sel.call_args.kwargs[arg], PRODUCT)

    def test_product_lines_still_need_a_product(self, _channels):
        with mock.patch.object(selectors, "product_sales") as lines:
            self.assertEqual(
                call(ADMIN, "get", "/api/v1/crm/dashboard/product-sales/").status_code, 400
            )
            lines.assert_not_called()

    def test_agents_get_no_product_sales_figures(self, _channels):
        with mock.patch.object(selectors, "product_detail", return_value={}) as detail:
            call(AGENT, "get", f"/api/v1/crm/products/{PRODUCT}/")
            self.assertIs(detail.call_args.kwargs["with_sales"], False)
            call(ADMIN, "get", f"/api/v1/crm/products/{PRODUCT}/")
            self.assertIs(detail.call_args.kwargs["with_sales"], True)


class CallOutcomeLinkTests(SimpleTestCase):
    def test_outcome_payload_names_the_linked_customer(self):
        from apps.calls.api.serializers import outcome_payload

        outcome = mock.Mock(customer_id=uuid.UUID(int=5), customer_reference="crm:x")
        self.assertEqual(outcome_payload(outcome)["customer_id"], str(uuid.UUID(int=5)))
        outcome.customer_id = None
        self.assertIsNone(outcome_payload(outcome)["customer_id"])
