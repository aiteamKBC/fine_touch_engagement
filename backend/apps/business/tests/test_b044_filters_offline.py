# ruff: noqa: E501
"""B044 approved filter decisions (owner prompt "B044 — Final Completion Before Release",
2026-12-28): exact master-product filtering of the channel listings, and text and date filters
for website quotation requests (used by the open-only list and the UAT cleanup search).

Offline: SQL is checked as text and the API with mocked selectors; no query reaches a database.
"""

from unittest import mock

from django.test import SimpleTestCase

from apps.business import selectors
from apps.business.tests.test_api_offline import ADMIN, AGENT, CHANNELS, MASTER_ID, call, page
from apps.business.tests.test_customer360_offline import CaptureMixin


class MasterFilterTests(CaptureMixin, SimpleTestCase):
    def test_master_filter_is_exact(self):
        seen, _ = self.capture(selectors.products, channel=None, master=MASTER_ID)
        listing, params = seen[0]
        self.assertIn("AND p.master_product_id = %(master)s::uuid", listing)
        self.assertEqual(params["master"], str(MASTER_ID))
        # The facets keep describing the whole catalogue (unchanged).
        self.assertNotIn("%(master)s", seen[1][0])

    def test_without_master_nothing_changes(self):
        seen, _ = self.capture(selectors.products, channel=None)
        self.assertNotIn("master_product_id = %(master)s", seen[0][0])

    @mock.patch.object(selectors, "channels", return_value=CHANNELS)
    def test_api_passes_the_master_and_rejects_a_malformed_one(self, _channels):
        with mock.patch.object(selectors, "products", return_value=page([])) as products:
            response = call(AGENT, "get", f"/api/v1/crm/products/?master={MASTER_ID}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(products.call_args.kwargs["master"], MASTER_ID)
        with mock.patch.object(selectors, "products", return_value=page([])) as products:
            response = call(AGENT, "get", "/api/v1/crm/products/?master=not-a-uuid")
        self.assertEqual(response.status_code, 400)
        products.assert_not_called()


class QuoteRequestFilterTests(CaptureMixin, SimpleTestCase):
    def test_text_search_covers_reference_customer_and_product(self):
        seen, _ = self.capture(selectors.quote_requests, channel=None, q="Sara")
        listing, params = seen[0]
        for column in (
            "q.source_reference",
            "c.full_name",
            "c.organization_name",
            "p.name_ar",
            "p.name_en",
        ):
            self.assertIn(f"{column} ILIKE %(like)s", listing)
        self.assertEqual(params["like"], "%Sara%")

    def test_dates_are_inclusive_calendar_days_in_cairo(self):
        seen, _ = self.capture(
            selectors.quote_requests, channel=None, date_from="2026-12-01", date_to="2026-12-31"
        )
        listing, params = seen[0]
        self.assertIn(
            "(q.requested_at AT TIME ZONE 'Africa/Cairo')::date >= %(date_from)s", listing
        )
        self.assertIn("(q.requested_at AT TIME ZONE 'Africa/Cairo')::date <= %(date_to)s", listing)
        self.assertEqual((params["date_from"], params["date_to"]), ("2026-12-01", "2026-12-31"))

    def test_open_only_matches_the_dashboard_count(self):
        """The list's open filter uses the same QUOTE_OPEN condition as the dashboard figure."""
        seen, _ = self.capture(selectors.quote_requests, channel=None, open_only=True)
        self.assertIn(f"AND {' '.join(selectors.QUOTE_OPEN.split())}", seen[0][0])

    @mock.patch.object(selectors, "channels", return_value=CHANNELS)
    def test_api_passes_text_and_dates(self, _channels):
        with mock.patch.object(selectors, "quote_requests", return_value=page([])) as quotes:
            response = call(
                ADMIN,
                "get",
                "/api/v1/crm/quotes/?q=KFT-12&date_from=2026-12-01&date_to=2026-12-15&open_only=true",
            )
        self.assertEqual(response.status_code, 200)
        kwargs = quotes.call_args.kwargs
        self.assertEqual(kwargs["q"], "KFT-12")
        self.assertEqual(str(kwargs["date_from"]), "2026-12-01")
        self.assertEqual(str(kwargs["date_to"]), "2026-12-15")
        self.assertTrue(kwargs["open_only"])

    @mock.patch.object(selectors, "channels", return_value=CHANNELS)
    def test_agents_still_cannot_list_quotation_requests(self, _channels):
        with mock.patch.object(selectors, "quote_requests", return_value=page([])) as quotes:
            response = call(AGENT, "get", "/api/v1/crm/quotes/?q=x")
        self.assertEqual(response.status_code, 403)
        quotes.assert_not_called()
