# ruff: noqa: E501
"""Offline tests for the CRM retention policy on the business side (owner prompt "CRM Customer
Retention and Source Deletion Protection", 2026-12-18): records removed at a website stay in every
financial figure and in the lifecycle count, and the customer list filters by website account
status without collapsing several accounts into one. SQL is checked as text; every database call
is mocked (synthetic data only)."""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from apps.business import channel_accounts as ca
from apps.business import finance, lifecycle, selectors
from apps.business.tests.test_api_offline import ADMIN, AGENT, CHANNELS, NOBODY, call, person

CUSTOMER = uuid.UUID("0190c0de-0000-7000-8000-0000000000c2")
VIEWER = person({"business.view_customers"})


def squash(sql: str) -> str:
    return " ".join(sql.split())


class FinancialHistoryRetentionTests(SimpleTestCase):
    """Source deletion never changes sales, collections, refunds, receivables or the lifecycle."""

    def test_no_financial_definition_drops_records_removed_at_the_source(self):
        where, _ = selectors.sale_filter(channel=None)
        for name, sql in (
            ("facts", finance.facts_sql()),
            ("figures", finance.figures_sql("s")),
            ("payments", finance.payment_facts_sql()),
            ("verified attempts", finance.verified_attempts_sql()),
            ("sale filter", where),
            ("lifecycle", lifecycle._QUALIFYING),
        ):
            with self.subTest(name=name):
                self.assertNotIn("removed_at_source IS NULL", sql)
                self.assertNotIn("sync_deleted_at IS NULL", sql)

    def test_removal_is_not_a_financial_class(self):
        facts = squash(finance.facts_sql())
        case = facts.split("END AS financial_class")[0].rsplit("CASE WHEN h.source_layout", 1)[1]
        self.assertNotIn("removed", case)  # not cancelled, returned or refunded by removal
        self.assertNotIn("removed", squash(finance.figures_sql("s")))

    def test_lifecycle_check_counts_removed_purchases(self):
        cursor = mock.MagicMock()
        cursor.fetchone.return_value = ("repeat_customer", 2, 2)
        conn = mock.MagicMock()
        conn.cursor.return_value.__enter__.return_value = cursor
        with (
            mock.patch.object(lifecycle, "connection", conn),
            mock.patch.object(lifecycle, "is_active", return_value=False),
        ):
            check = lifecycle.lifecycle_check(CUSTOMER)
        self.assertNotIn("removed_at_source", cursor.execute.call_args.args[0])
        self.assertTrue(check["consistent"])

    def test_purchase_stages_are_never_downgraded(self):
        self.assertFalse(lifecycle.needs_advance("repeat_customer", "customer"))
        self.assertFalse(lifecycle.needs_advance("customer", None))

    def test_sales_rows_flag_removed_records(self):
        with (
            mock.patch.object(selectors, "paged", return_value={"results": []}) as paged,
            mock.patch.object(selectors, "one", return_value={}),
            mock.patch.object(selectors, "rows", return_value=[]),
        ):
            selectors.sales(channel=None, source="all", date_from=None, date_to=None)
        self.assertIn("s.removed_at_source", paged.call_args.args[0])


class AccountStatusSqlTests(SimpleTestCase):
    def test_statuses_come_only_from_source_evidence(self):
        sql = squash(ca.ACCOUNT_ROWS_SQL)
        self.assertIn(
            "CASE WHEN m.id IS NULL THEN 'unknown' WHEN m.sync_deleted_at IS NOT NULL THEN 'deleted' "
            "WHEN m.is_active IS TRUE THEN 'active' WHEN m.is_active IS FALSE THEN 'disabled' "
            "ELSE 'unknown' END AS account_status",
            sql,
        )
        self.assertIn("e.reference_type = 'customer_account' AND e.status = 'active'", sql)
        self.assertEqual(ca.ACCOUNT_STATUSES, ("active", "disabled", "deleted", "none", "unknown"))

    def _customers(self, **kwargs):
        with mock.patch.object(selectors, "paged", return_value={}) as paged:
            selectors.customers(**kwargs)
        return squash(paged.call_args.args[0]), paged.call_args.args[1]

    def test_status_filter_combines_with_stage_and_channel(self):
        sql, params = self._customers(
            channel="kent_fine_touch", stage="customer", account_status="deleted"
        )
        self.assertIn("d.lifecycle_stage = %(stage)s", sql)
        self.assertIn(
            "a.channel_code = %(channel)s::text AND a.account_status = %(account_status)s", sql
        )
        self.assertIn("%(channel)s::text = ANY (d.channel_codes)", sql)
        self.assertEqual((params["stage"], params["account_status"]), ("customer", "deleted"))

    def test_no_account_means_no_linked_account_in_scope(self):
        sql, params = self._customers(channel=None, account_status="none")
        self.assertIn("AND NOT EXISTS (SELECT 1 FROM (", sql)
        self.assertIn("WHERE a.customer_id = d.customer_id AND true)", sql)
        self.assertNotIn("account_status", params)

    def test_every_account_is_listed_separately(self):
        sql, _ = self._customers(channel=None)
        self.assertIn(
            "jsonb_agg(jsonb_build_object('channel', a.channel_code, 'status', a.account_status)",
            sql,
        )
        self.assertIn("AS website_accounts", sql)

    def test_without_a_status_filter_no_account_condition_is_added(self):
        sql, _ = self._customers(channel=None)
        self.assertNotIn("a.account_status = %(account_status)s", sql)
        self.assertNotIn("NOT EXISTS (SELECT 1 FROM (", sql)


class AccountSelectionTests(SimpleTestCase):
    def _accounts(self, *statuses):
        return [
            {"link_id": f"L{i}", "account_status": st, "linked_at": None, "removed_at": None}
            for i, st in enumerate(statuses)
        ]

    def test_requests_go_to_an_account_still_on_the_website(self):
        with (
            mock.patch.object(ca, "accounts", return_value=self._accounts("deleted", "active")),
            mock.patch.object(ca.ExternalReference.objects, "filter") as refs,
        ):
            ca._account(CUSTOMER, "kent_fine_touch")
        self.assertEqual(refs.call_args.kwargs, {"pk": "L1"})

    def test_a_customer_with_only_deleted_accounts_can_be_invited_again(self):
        with mock.patch.object(ca, "accounts", return_value=self._accounts("deleted", "deleted")):
            self.assertIsNone(ca._account(CUSTOMER, "kent_fine_touch"))

    def test_status_lists_each_account_without_website_identifiers(self):
        manager = mock.MagicMock()
        manager.filter.return_value.order_by.return_value.__getitem__.return_value = []
        with (
            mock.patch.object(ca.Customer.objects, "filter") as customers,
            mock.patch.object(ca, "accounts", return_value=self._accounts("active", "deleted")),
            mock.patch.object(ca, "_account", return_value=SimpleNamespace(external_id="X")),
            mock.patch.object(ca.OutboundCommand, "objects", manager),
            mock.patch.object(ca, "delivery_available", return_value=False),
        ):
            customers.return_value.exists.return_value = True
            result = ca.account_status(CUSTOMER)
        site = result["channels"][0]
        self.assertEqual([a["status"] for a in site["accounts"]], ["active", "deleted"])
        self.assertNotIn("link_id", site["accounts"][0])
        self.assertNotIn("external_id", site["accounts"][0])
        self.assertFalse(result["channels"][1]["accounts_supported"])  # Kent WNL (E6)


@mock.patch.object(selectors, "channels", return_value=CHANNELS)
class CustomerFilterApiTests(SimpleTestCase):
    PATH = "/api/v1/crm/customers/"

    def test_account_status_is_passed_and_validated(self, _channels):
        with mock.patch.object(
            selectors, "customers", return_value={"count": 0, "results": []}
        ) as listing:
            for value in ("active", "disabled", "deleted", "none", "unknown"):
                with self.subTest(value=value):
                    response = call(
                        AGENT, "get", f"{self.PATH}?account_status={value}&stage=customer"
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(listing.call_args.kwargs["account_status"], value)
                    self.assertEqual(listing.call_args.kwargs["stage"], "customer")
            self.assertEqual(
                call(AGENT, "get", f"{self.PATH}?account_status=closed").status_code, 400
            )

    def test_the_list_needs_the_customer_view_permission(self, _channels):
        with mock.patch.object(selectors, "customers", return_value={"count": 0, "results": []}):
            self.assertEqual(
                call(VIEWER, "get", f"{self.PATH}?account_status=deleted").status_code, 200
            )
            self.assertEqual(
                call(NOBODY, "get", f"{self.PATH}?account_status=deleted").status_code, 403
            )


class OrderLineRetentionTests(SimpleTestCase):
    """Order-line rule (owner prompt "final targeted correction", 2026-12-18): a deleted order keeps
    its last recorded lines in every figure; a line removed while its order still exists stays in
    the order's history but leaves current product-sales figures; inconsistent source evidence is
    flagged for review and never turned into a refund, reversal or adjustment."""

    LINE = "l.removed_at_source"
    ORDER = "s.removed_at_source"

    def test_current_line_rule_covers_both_scenarios(self):
        self.assertEqual(
            squash(selectors.current_line()),
            f"({self.LINE} IS NULL OR ({self.ORDER} IS NOT NULL AND {self.LINE} >= {self.ORDER}))",
        )
        # Live line: counts. Deleted with (or after) its order: counts. Removed while the order
        # still exists (order not removed, or removed later): excluded.
        self.assertIn("pl.removed_at_source IS NULL OR", squash(selectors.PRODUCT_LINE))

    def _product_sql(self, fn, **kwargs) -> list[str]:
        with (
            mock.patch.object(
                selectors, "paged", return_value={"results": [], "count": 0}
            ) as paged,
            mock.patch.object(selectors, "one", return_value={"n": 0}) as one,
            mock.patch.object(selectors, "rows", return_value=[]) as rows,
        ):
            fn(**kwargs)
        calls = paged.call_args_list + one.call_args_list + rows.call_args_list
        return [squash(c.args[0]) for c in calls if "unified.sale_line" in c.args[0]]

    def test_every_product_sales_figure_uses_current_lines(self):
        rule = squash(selectors.current_line())
        product_rule = squash(selectors.current_line("pl", "s"))
        cases = {
            "top products": (lambda: selectors.top_products("true", {}), {}),
            "product sales": (
                selectors.product_sales,
                {
                    "channel": None,
                    "date_from": None,
                    "date_to": None,
                    "product_key": "kent_fine_touch:p1",
                },
            ),
            "top product drill": (
                selectors.product_sales,
                {"channel": None, "date_from": None, "date_to": None, "product_ref": "r"},
            ),
            "product summary": (
                selectors.product_sales_summary,
                {"product_key": "kent_fine_touch:p1"},
            ),
            "orders of a product": (
                selectors.sales,
                {
                    "channel": None,
                    "source": "all",
                    "date_from": None,
                    "date_to": None,
                    "product_key": "kent_fine_touch:p1",
                    "product_ref": "r",
                },
            ),
        }
        for name, (fn, kwargs) in cases.items():
            with self.subTest(name=name):
                sqls = self._product_sql(fn, **kwargs)
                self.assertTrue(sqls)
                for sql in sqls:
                    self.assertTrue(rule in sql or product_rule in sql, sql[:200])

    def test_order_amounts_come_from_the_current_order_record(self):
        # Sales, collections, refunds and receivables never read order lines, so editing lines at
        # the website changes them only through the order's own (authoritative) amounts.
        for name, sql in (
            ("facts", finance.facts_sql()),
            ("figures", finance.figures_sql("s")),
            ("payments", finance.payment_facts_sql()),
        ):
            with self.subTest(name=name):
                self.assertNotIn("sale_line", sql)

    def test_sale_detail_keeps_every_line_and_marks_current_ones(self):
        with (
            mock.patch.object(
                selectors, "one", return_value={"source_system": "kent_fine_touch"}
            ) as one,
            mock.patch.object(selectors, "rows", return_value=[]) as rows,
            mock.patch.object(selectors, "sale_identity_review", return_value=None),
            mock.patch.object(selectors.financial_actions, "financial_summary", return_value={}),
        ):
            selectors.sale_detail("kent_fine_touch:1", with_contact=False)
        lines_sql = squash(rows.call_args_list[0].args[0])
        self.assertIn("AS counts_in_product_sales", lines_sql)
        self.assertIn(squash(selectors.current_line()), lines_sql)
        self.assertNotIn("WHERE l.removed_at_source", lines_sql)  # history is never hidden
        self.assertIn("AS source_review", squash(one.call_args_list[0].args[0]))

    def test_inconsistent_evidence_is_flagged_not_turned_into_money(self):
        review = squash(selectors.source_review_sql())
        self.assertIn("s.removed_at_source IS NULL", review)  # only orders still on the website
        self.assertIn(f"'{selectors.SOURCE_REVIEW_PAYMENT_REMOVED}'", review)
        self.assertIn(f"'{selectors.SOURCE_REVIEW_LINES_MISMATCH}'", review)
        self.assertIn("s.gross_amount IS DISTINCT FROM", review)
        for word in ("refund", "reversal", "UPDATE", "INSERT"):
            self.assertNotIn(word, review)
        self.assertNotIn("source_review", finance.facts_sql())  # flags never change a figure

    def test_sales_list_flags_and_filters_orders_needing_review(self):
        with (
            mock.patch.object(selectors, "paged", return_value={"results": []}) as paged,
            mock.patch.object(selectors, "one", return_value={}),
            mock.patch.object(selectors, "rows", return_value=[]),
        ):
            selectors.sales(channel=None, source="all", date_from=None, date_to=None)
            plain = squash(paged.call_args.args[0])
            selectors.sales(
                channel=None, source="all", date_from=None, date_to=None, source_review=True
            )
            flagged = squash(paged.call_args.args[0])
        review = squash(selectors.source_review_sql())
        self.assertIn(f"{review} AS source_review", plain)
        self.assertNotIn(f"{review} IS NOT NULL", plain)
        self.assertIn(f"{review} IS NOT NULL", flagged)


@mock.patch.object(selectors, "channels", return_value=CHANNELS)
class SourceReviewApiTests(SimpleTestCase):
    PATH = "/api/v1/crm/sales/"

    def test_source_review_filter_is_passed_and_validated(self, _channels):
        with mock.patch.object(
            selectors, "sales", return_value={"count": 0, "results": [], "summary": {}}
        ) as listing:
            self.assertEqual(call(ADMIN, "get", f"{self.PATH}?source_review=true").status_code, 200)
            self.assertIs(listing.call_args.kwargs["source_review"], True)
            self.assertEqual(call(ADMIN, "get", self.PATH).status_code, 200)
            self.assertIs(listing.call_args.kwargs["source_review"], False)
            self.assertEqual(
                call(ADMIN, "get", f"{self.PATH}?source_review=maybe").status_code, 400
            )

    def test_the_sales_list_needs_the_sales_permission(self, _channels):
        with mock.patch.object(selectors, "sales", return_value={"count": 0, "results": []}):
            self.assertEqual(
                call(NOBODY, "get", f"{self.PATH}?source_review=true").status_code, 403
            )
