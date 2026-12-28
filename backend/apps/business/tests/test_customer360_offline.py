# ruff: noqa: E501
"""Customer 360 side drawer (owner prompt "Implement Customer 360° Side Drawer", 2026-12-17):
the customer's figures for the selected channel with the dashboard rules, and one customer's
payments, quotation requests, opportunities and activity, without widening any permission.

Offline: SQL is checked as text and the API with mocked selectors; no query reaches a database.
The same queries were reconciled read-only against the central CRM data (implementation record,
Engineering/integration/customer-360.md).
"""

from unittest import mock

from django.test import SimpleTestCase

from apps.business import selectors
from apps.business.tests.test_api_offline import (
    ADMIN,
    AGENT,
    CHANNELS,
    CUSTOMER_ID,
    FIGURES,
    call,
    page,
)


def squash(sql: str) -> str:
    return " ".join(sql.split())


class CaptureMixin:
    def capture(self, fn, *args, **kwargs):
        """Run a selector with paged/one/rows replaced; returns every (sql, params) it issued."""
        seen: list[tuple[str, dict]] = []

        def record(answer):
            def inner(sql, params=None, *_a, **_k):
                seen.append((squash(sql), dict(params or {})))
                return answer() if callable(answer) else answer

            return inner

        with (
            mock.patch.object(selectors, "paged", side_effect=record({"results": []})),
            mock.patch.object(selectors, "one", side_effect=record(lambda: {"id": CUSTOMER_ID})),
            mock.patch.object(selectors, "rows", side_effect=record(list)),
            mock.patch("apps.business.lifecycle.lifecycle_check", return_value={}),
            mock.patch("apps.business.merge.merge_history", return_value=[]),
            mock.patch("apps.business.interactions.of_customer", return_value=[]),
        ):
            result = fn(*args, **kwargs)
        return seen, result


class CustomerScopedSqlTests(CaptureMixin, SimpleTestCase):
    def test_payments_of_one_customer_go_through_their_orders(self):
        seen, _ = self.capture(
            selectors.payments,
            channel=None,
            source="all",
            date_from=None,
            date_to=None,
            customer_id=CUSTOMER_ID,
        )
        listing, params = seen[0]
        self.assertIn(
            "p.sale_key IN (SELECT cs.sale_key FROM unified.sale cs WHERE cs.customer_id = %(customer_id)s)",
            listing,
        )
        self.assertEqual(params["customer_id"], CUSTOMER_ID)
        # The list totals and the summary figures are narrowed to the same customer.
        self.assertTrue(all(p.get("customer_id") == CUSTOMER_ID for _, p in seen))
        self.assertTrue(any("s.customer_id = %(customer_id)s" in sql for sql, _ in seen))

    def test_payments_without_a_customer_are_unchanged(self):
        seen, _ = self.capture(
            selectors.payments, channel=None, source="all", date_from=None, date_to=None
        )
        self.assertFalse(any("%(customer_id)s" in sql for sql, _ in seen))

    def test_quotes_and_opportunities_of_one_customer(self):
        seen, _ = self.capture(selectors.quote_requests, channel=None, customer_id=CUSTOMER_ID)
        # B042 §5: the customer's own records and those of customers merged into it.
        self.assertIn("AND (q.customer_id = %(customer_id)s OR q.customer_id IN", seen[0][0])
        seen, _ = self.capture(selectors.opportunities, channel=None, customer_id=CUSTOMER_ID)
        self.assertIn("AND (o.customer_id = %(customer_id)s OR o.customer_id IN", seen[0][0])
        self.assertIn("mc.merged_into_id = %(customer_id)s AND mc.status = 'merged'", seen[0][0])
        self.assertIn("o.follow_up_done_at", seen[0][0])
        seen, _ = self.capture(selectors.quote_requests, channel=None)
        self.assertNotIn("customer_id = %(customer_id)s", seen[0][0])

    def test_timeline_entry_type_filter(self):
        seen, _ = self.capture(
            selectors.customer_timeline, CUSTOMER_ID, channel=None, entry_type="call_outcome"
        )
        sql, params = seen[0]
        self.assertIn(
            "AND (%(entry_type)s::text IS NULL OR t.entry_type = %(entry_type)s::text)", sql
        )
        self.assertEqual(params["entry_type"], "call_outcome")

    def test_profile_summary_follows_the_channel_and_excludes_test_records(self):
        seen, result = self.capture(
            selectors.customer_profile, CUSTOMER_ID, with_sales=True, channel="kent_fine_touch"
        )
        summary_sql, params = next((s, p) for s, p in seen if "first_sale_date" in s)
        self.assertIn("s.customer_id = %(id)s AND true AND NOT s.is_test", summary_sql)
        self.assertIn("s.channel_code = %(f_channel)s", summary_sql)
        self.assertEqual(params["f_channel"], "kent_fine_touch")
        # Collections and refunds use the payment figures of the same customer and channel.
        self.assertTrue(
            any(
                "gross_collections_value" in s and p.get("customer_id") == CUSTOMER_ID
                for s, p in seen
            )
        )
        self.assertEqual(result["summary"]["channel"], "kent_fine_touch")

    def test_profile_without_a_channel_covers_every_channel_and_history(self):
        seen, _ = self.capture(selectors.customer_profile, CUSTOMER_ID, with_sales=True)
        summary_sql, params = next((s, p) for s, p in seen if "first_sale_date" in s)
        self.assertNotIn("channel_code", summary_sql)
        self.assertNotIn("f_channel", params)

    def test_profile_without_sales_access_reads_no_payment_figures(self):
        seen, result = self.capture(selectors.customer_profile, CUSTOMER_ID, with_sales=False)
        self.assertFalse(any("gross_collections_value" in s for s, _ in seen))
        self.assertNotIn("collection_rate", result["summary"])


class MoneyMaskingTests(SimpleTestCase):
    def test_hide_amounts_removes_values_and_money_ratios(self):
        summary = {
            **FIGURES,
            "collection_rate": "13.5",
            "average_completed_value": "9250.00",
            "incomplete": {"confirmed_sales_value": ["amount_missing"]},
        }
        selectors.hide_amounts(summary)
        self.assertNotIn("collection_rate", summary)
        self.assertFalse(any(k.endswith("_value") for k in summary))
        self.assertEqual(summary["orders"], 2)


@mock.patch.object(selectors, "channels", return_value=CHANNELS)
class Customer360ApiTests(SimpleTestCase):
    def test_profile_receives_the_selected_channel(self, _channels):
        with mock.patch.object(selectors, "customer_profile", return_value={}) as profile:
            call(ADMIN, "get", f"/api/v1/crm/customers/{CUSTOMER_ID}/?channel=kent_wnl")
            self.assertEqual(profile.call_args.kwargs["channel"], "kent_wnl")
            call(ADMIN, "get", f"/api/v1/crm/customers/{CUSTOMER_ID}/")
            self.assertIsNone(profile.call_args.kwargs["channel"])

    def test_profile_rejects_an_unknown_channel(self, _channels):
        with mock.patch.object(selectors, "customer_profile") as profile:
            response = call(ADMIN, "get", f"/api/v1/crm/customers/{CUSTOMER_ID}/?channel=other")
        self.assertEqual(response.status_code, 400)
        profile.assert_not_called()

    def test_customer_filter_reaches_payments_quotes_and_opportunities(self, _channels):
        for path, name in (
            ("/api/v1/crm/payments/", "payments"),
            ("/api/v1/crm/quotes/", "quote_requests"),
            ("/api/v1/crm/opportunities/", "opportunities"),
        ):
            with (
                self.subTest(path=path),
                mock.patch.object(selectors, name, return_value={}) as sel,
            ):
                self.assertEqual(
                    call(ADMIN, "get", f"{path}?customer={CUSTOMER_ID}").status_code, 200
                )
                self.assertEqual(sel.call_args.kwargs["customer_id"], CUSTOMER_ID)
                call(ADMIN, "get", path)
                self.assertIsNone(sel.call_args.kwargs["customer_id"])

    def test_invalid_customer_filter_is_rejected(self, _channels):
        with mock.patch.object(selectors, "payments") as payments:
            response = call(ADMIN, "get", "/api/v1/crm/payments/?customer=not-a-uuid")
        self.assertEqual(response.status_code, 400)
        payments.assert_not_called()

    def test_customer_filter_never_widens_access(self, _channels):
        for path, name in (
            ("/api/v1/crm/payments/", "payments"),
            ("/api/v1/crm/quotes/", "quote_requests"),
            ("/api/v1/crm/opportunities/", "opportunities"),
        ):
            with self.subTest(path=path), mock.patch.object(selectors, name) as sel:
                self.assertEqual(
                    call(AGENT, "get", f"{path}?customer={CUSTOMER_ID}").status_code, 403
                )
                sel.assert_not_called()

    def test_timeline_entry_type_is_validated_and_passed(self, _channels):
        path = f"/api/v1/crm/customers/{CUSTOMER_ID}/timeline/"
        with mock.patch.object(selectors, "customer_timeline", return_value=page([])) as timeline:
            self.assertEqual(call(AGENT, "get", f"{path}?entry_type=call_outcome").status_code, 200)
            self.assertEqual(timeline.call_args.kwargs["entry_type"], "call_outcome")
            self.assertEqual(call(AGENT, "get", f"{path}?entry_type=recording").status_code, 400)

    def test_customer_orders_hide_the_collection_rate_from_agents(self, _channels):
        rows = page([], summary={**FIGURES, "collection_rate": "50.0"})
        path = f"/api/v1/crm/customers/{CUSTOMER_ID}/sales/"
        with mock.patch.object(selectors, "sales", return_value=rows):
            data = call(AGENT, "get", path).data
        self.assertIsNone(data["summary"]["collection_rate"])
        self.assertEqual(data["summary"]["orders"], 2)
