# ruff: noqa: E501
"""Financial reporting rules (apps.business.finance): Option A for channel orders, B039 for
historical sales, separate collections / refunds / receivables, no invented amounts or currencies.

Offline: the SQL is checked as text and the Python post-processing with plain values. The same
rules are exercised against real PostgreSQL rows by the isolated integration suite
(apps.channel_sync.tests.test_integration_postgres, tag `integration`).
"""

from decimal import Decimal
from unittest import mock

from django.test import SimpleTestCase

from apps.business import finance, selectors
from apps.business.tests.test_api_offline import ADMIN, AGENT, CHANNELS, CUSTOMER_ID, call, page


def squash(sql: str) -> str:
    return " ".join(sql.split())


class FactsSqlTests(SimpleTestCase):
    """The per-sale classification every report shares."""

    def setUp(self):
        self.sql = squash(finance.facts_sql())

    def test_historical_confirmed_purchase_follows_b039(self):
        self.assertIn(
            "WHEN 'paid' THEN CASE WHEN s.gross_amount > 0 THEN 'confirmed' ELSE 'unclassified' END",
            self.sql,
        )
        self.assertIn("WHEN 'returned' THEN 'returned'", self.sql)
        self.assertIn("WHEN 'not_paid' THEN 'not_paid'", self.sql)
        self.assertIn("ELSE 'payment_unknown' END", self.sql)

    def test_register_rows_are_never_orders_or_sales(self):
        self.assertIn("WHEN h.source_layout = 'customer_register' THEN 'register_record'", self.sql)
        # the register test comes before every other historical rule
        self.assertLess(
            self.sql.index("THEN 'register_record'"), self.sql.index("WHEN 'paid' THEN")
        )
        figures = squash(finance.figures_sql())
        # Orders are purchase orders (C-02): no register row and no historical return entry.
        self.assertIn("(count(*) FILTER (WHERE s.is_order))::int AS orders", figures)
        self.assertIn("(NOT b.is_register_record AND NOT (", self.sql)

    def test_channel_orders_follow_option_a(self):
        # cancelled and returned are tested before the confirmed flag from the status map
        cancelled = self.sql.index("WHEN s.order_status = 'cancelled' THEN 'cancelled'")
        returned = self.sql.index("WHEN s.order_status = 'returned' THEN 'returned'")
        confirmed = self.sql.index("WHEN s.is_confirmed_sale THEN 'confirmed'")
        self.assertLess(cancelled, confirmed)
        self.assertLess(returned, confirmed)
        # payment status plays no part in the confirmed-sale decision of a channel order
        channel_case = self.sql[cancelled:confirmed]
        self.assertNotIn("payment_status", channel_case)

    def test_collections_never_come_from_order_totals(self):
        self.assertIn("NOT (p.payment_key LIKE 'kent_wnl:order:%%')", self.sql)
        self.assertNotIn("o.total", self.sql)
        # an unverifiable collected amount stays NULL, it is not replaced by zero
        self.assertIn("WHEN c.without_amount > 0 THEN NULL", self.sql)
        self.assertIn("WHEN s.payment_status IN ('unpaid', 'failed') THEN 0", self.sql)

    def test_receivables_only_from_evidence(self):
        self.assertIn("WHEN b.financial_class <> 'confirmed' THEN NULL", self.sql)
        self.assertIn("WHEN b.net_amount IS NULL OR b.collected_amount IS NULL THEN NULL", self.sql)
        self.assertIn(
            "WHEN b.payment_status IN ('unpaid', 'failed') THEN greatest(b.net_amount - b.collected_amount, 0)",
            self.sql,
        )
        # an unknown payment status gives no receivable (CASE falls through to NULL)
        self.assertNotIn("ELSE greatest", self.sql)

    def test_no_currency_is_ever_assumed(self):
        for sql in (self.sql, finance.figures_sql(), finance.payment_figures_sql("true")):
            self.assertNotIn("'EGP'", sql)
        self.assertIn(
            "CASE WHEN count(*) FILTER (WHERE s.is_order AND s.currency IS NULL) = 0",
            squash(finance.figures_sql()),
        )

    def test_suspected_test_records_are_flagged_not_excluded(self):
        self.assertIn("r.reason = 'suspected_test_record'", self.sql)
        self.assertIn("(st.sale_key IS NOT NULL) AS is_suspected_test", self.sql)
        figures = squash(finance.figures_sql())
        # the headline figures keep suspected records (they are only shown apart) ...
        self.assertIn(
            "(count(*) FILTER (WHERE s.financial_class = 'confirmed'))::int AS confirmed_sales,",
            figures,
        )
        self.assertIn(
            "coalesce(sum(s.net_amount) FILTER (WHERE s.financial_class = 'confirmed'), 0) AS confirmed_sales_value",
            figures,
        )
        self.assertIn("AS suspected_test_confirmed_value", figures)
        # ... and only the qualifying-purchase partition leaves them out
        self.assertIn(
            "(b.financial_class = 'confirmed' AND b.customer_id IS NOT NULL AND NOT b.is_suspected_test) AS is_qualifying_purchase",
            self.sql,
        )

    def test_kent_wnl_attempts_count_only_with_a_verified_state(self):
        # Owner approval 2026-12-17: only the signature-verified gateway capture state counts.
        self.assertEqual(finance.KENT_WNL_COLLECTED_ATTEMPT_STATES, ("PAID",))
        self.assertIn("a.state IN ('PAID')", self.sql)
        for state in ("READY", "CREATING", "UNKNOWN", "FAILED", "REVIEW"):
            self.assertNotIn(f"'{state}'", self.sql)
        with mock.patch.object(finance, "KENT_WNL_COLLECTED_ATTEMPT_STATES", ()):
            self.assertNotIn("payment_attempt", squash(finance.facts_sql()))
        with mock.patch.object(finance, "KENT_WNL_COLLECTED_ATTEMPT_STATES", ("ok'state",)):
            sql = squash(finance.facts_sql())
        self.assertIn("FROM src_kent_wnl.payment_attempt a", sql)
        self.assertIn("a.state IN ('ok''state')", sql)
        self.assertIn("a.amount_cents / 100.0", sql)


class PaymentFiguresSqlTests(SimpleTestCase):
    def setUp(self):
        self.sql = squash(finance.payment_figures_sql("p.removed_at_source IS NULL"))

    def test_gross_collections_exclude_derived_rows_and_zero_value_ledger_rows(self):
        self.assertIn(
            "(p.kind = 'payment' AND p.is_collected AND NOT (p.payment_key LIKE 'kent_wnl:order:%%')"
            " AND (p.source_system <> 'historical_import' OR h.total_amount > 0)) AS collected",
            self.sql,
        )

    def test_confirmed_refunds_need_an_amount_and_a_successful_record(self):
        self.assertIn("p.kind = 'refund' AND p.amount IS NOT NULL AND EXISTS", self.sql)
        self.assertIn("m.unified_value = 'paid'", self.sql)
        self.assertIn("AS refunds_without_amount", self.sql)

    def test_historical_returns_are_reported_apart_from_refunds(self):
        self.assertIn("AS historical_returns_value", self.sql)
        self.assertNotIn("payment_status = 'refunded'", self.sql)

    def test_derived_rows_are_shown_as_amount_due_and_never_collected(self):
        columns = squash(finance.payment_row_columns())
        self.assertIn(
            "(p.is_collected AND NOT (p.payment_key LIKE 'kent_wnl:order:%%')) AS is_collected",
            columns,
        )
        self.assertIn("THEN 'order_total_due' ELSE 'payment_record' END AS amount_basis", columns)


class AnnotateTests(SimpleTestCase):
    def test_net_collections_are_gross_minus_confirmed_refunds(self):
        figures = finance.annotate(
            {"gross_collections_value": "19000.00", "confirmed_refunds_value": "500.00"}
        )
        self.assertEqual(figures["net_collections_value"], Decimal("18500.00"))
        self.assertEqual(figures["incomplete"], {})

    def test_complete_figures_have_no_flags(self):
        figures = finance.annotate({"confirmed_sales_value": "10", "confirmed_without_amount": 0})
        self.assertEqual(figures["incomplete"], {})

    def test_gaps_mark_the_affected_metric_incomplete(self):
        figures = finance.annotate(
            {
                "order_value": "1",
                "orders_without_amount": 1,
                "confirmed_sales_value": "1",
                "payment_unknown": 40,
                "confirmed_without_currency": 3,
                "receivables_value": "1",
                "receivables_unverified": 2,
                "receivables_without_currency": 0,
                "gross_collections_value": "1",
                "paid_without_verified_amount": 1,
                "refunds_without_amount": 1,
                "returned_without_refund_record": 1,
                "historical_returns": 15,
            }
        )
        flags = figures["incomplete"]
        self.assertEqual(flags["order_value"], ["amount_missing"])
        self.assertEqual(
            flags["confirmed_sales_value"], ["payment_status_unknown", "currency_missing"]
        )
        self.assertEqual(flags["receivables_value"], ["payment_evidence_missing"])
        self.assertEqual(flags["gross_collections_value"], ["paid_without_verified_amount"])
        self.assertEqual(
            flags["net_collections_value"],
            [
                "paid_without_verified_amount",
                "refund_amount_missing",
                "returned_without_refund_record",
                "historical_returns_unverified",
            ],
        )

    def test_flags_only_for_metrics_present(self):
        figures = finance.annotate({"orders_without_amount": 3})
        self.assertEqual(figures["incomplete"], {})

    def test_value_flags_are_removed_for_users_without_sales(self):
        self.assertEqual(
            finance.without_values({"order_value": ["amount_missing"], "orders": ["x"]}),
            {"orders": ["x"]},
        )
        self.assertEqual(finance.without_values(None), {})


class SelectorWiringTests(SimpleTestCase):
    """Every financial selector reads the shared facts, never unified.sale's raw flags."""

    def test_reports_use_the_shared_rules(self):
        captured: list[str] = []

        def fake_one(sql, params=None):
            captured.append(sql)
            return {"n": 0}

        def fake_rows(sql, params=None):
            captured.append(sql)
            return []

        with (
            mock.patch.object(selectors, "one", side_effect=fake_one),
            mock.patch.object(selectors, "rows", side_effect=fake_rows),
            mock.patch.object(selectors, "paged", return_value=page([])),
        ):
            selectors.dashboard(channel=None, date_from=None, date_to=None)
            selectors.sales_report(
                channel=None, source="all", date_from=None, date_to=None, group="month"
            )
        joined = "\n".join(captured)
        self.assertNotIn("is_confirmed_sale", joined.replace(finance.facts_sql(), ""))
        self.assertNotIn("confirmation_decided", joined.replace(finance.facts_sql(), ""))
        self.assertIn("financial_class = 'confirmed'", joined)
        self.assertIn("AS gross_collections_value", joined)

    def test_sales_list_filters_by_financial_class(self):
        with (
            mock.patch.object(selectors, "paged", return_value=page([])) as paged,
            mock.patch.object(selectors, "one", return_value={}),
        ):
            selectors.sales(
                channel=None,
                source="all",
                date_from=None,
                date_to=None,
                financial_class="payment_unknown",
            )
        sql, params = paged.call_args.args[0], paged.call_args.args[1]
        self.assertIn("s.financial_class = %(financial_class)s", sql)
        self.assertEqual(params["financial_class"], "payment_unknown")
        self.assertIn("s.collected_amount, s.receivable_amount", sql)


@mock.patch.object(selectors, "channels", return_value=CHANNELS)
class FinancialRedactionTests(SimpleTestCase):
    """Agents never see collected or receivable amounts (D13)."""

    def _page(self):
        row = {
            "sale_key": "kent_wnl:1",
            "net_amount": "8520.00",
            "collected_amount": "0",
            "receivable_amount": "8520.00",
            "financial_class": "confirmed",
        }
        summary = {
            "orders": 1,
            "receivables_value": "8520.00",
            "incomplete": {"receivables_value": ["payment_evidence_missing"]},
        }
        return page([row], summary=summary)

    def test_agent_loses_every_sale_amount(self, _channels):
        path = f"/api/v1/crm/customers/{CUSTOMER_ID}/sales/"
        with mock.patch.object(selectors, "sales", return_value=self._page()):
            data = call(AGENT, "get", path).data
        row = data["results"][0]
        for field in selectors.SALE_AMOUNT_FIELDS:
            self.assertIsNone(row[field])
        self.assertEqual(row["financial_class"], "confirmed")
        self.assertIsNone(data["summary"]["receivables_value"])
        self.assertEqual(data["summary"]["incomplete"], {})

    def test_super_admin_keeps_amounts(self, _channels):
        path = f"/api/v1/crm/customers/{CUSTOMER_ID}/sales/"
        with mock.patch.object(selectors, "sales", return_value=self._page()):
            data = call(ADMIN, "get", path).data
        self.assertEqual(data["results"][0]["receivable_amount"], "8520.00")
        self.assertIn("receivables_value", data["summary"]["incomplete"])

    def test_financial_class_query_is_validated(self, _channels):
        with mock.patch.object(selectors, "sales", return_value=page([], summary={})) as sales:
            self.assertEqual(
                call(ADMIN, "get", "/api/v1/crm/sales/?financial_class=bogus").status_code, 400
            )
            sales.assert_not_called()
            self.assertEqual(
                call(ADMIN, "get", "/api/v1/crm/sales/?financial_class=not_paid").status_code,
                200,
            )
            self.assertEqual(sales.call_args.kwargs["financial_class"], "not_paid")
