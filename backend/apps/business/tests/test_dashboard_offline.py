# ruff: noqa: E501
"""Business dashboard (owner-approved implementation 2026-12-16): order status breakdown, CRM
contacts / buyers / repeat buyers, drill-down filters that list exactly a figure's records, the
website purchase stages of the customer lifecycle and the permissions of the drill-down APIs.

Offline: SQL is checked as text, Python post-processing with plain values, and every selector or
service touching a database is mocked. The same rules were reconciled read-only against the
central CRM data (see the implementation checkpoint); no test writes to any database.
"""

import uuid
from collections import Counter
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.business import finance, lifecycle, selectors, services
from apps.business import permissions as p
from apps.business.tests.test_api_offline import (
    ADMIN,
    AGENT,
    CHANNELS,
    CUSTOMER_ID,
    REVIEW_ID,
    call,
    page,
    person,
)
from apps.crm import vocabulary as cv


def squash(sql: str) -> str:
    return " ".join(sql.split())


REPORTS_ONLY = person({p.VIEW_REPORTS})
REPORTS_AND_CUSTOMERS = person({p.VIEW_REPORTS, p.VIEW_CUSTOMERS})
SALES_WITHOUT_REVIEW = person({p.VIEW_SALES, p.VIEW_REPORTS, p.VIEW_CUSTOMERS})


# --- financial definitions ----------------------------------------------------------------------
class QualifyingPurchaseTests(SimpleTestCase):
    def test_definition_excludes_unidentified_and_non_confirmed_only(self):
        """B042 final decision: no test exclusion; a suspected-test review changes nothing."""
        sql = squash(finance.facts_sql())
        self.assertIn(
            "(b.financial_class = 'confirmed' AND b.customer_id IS NOT NULL) AS is_qualifying_purchase",
            sql,
        )
        self.assertIn("false AS is_suspected_test", sql)
        self.assertNotIn("suspected_test_record", sql)

    def test_confirmed_sales_are_an_exact_partition(self):
        figures = squash(finance.figures_sql())
        self.assertIn(
            "FILTER (WHERE s.is_qualifying_purchase))::int AS qualifying_purchases", figures
        )
        self.assertIn(
            "FILTER (WHERE s.financial_class = 'confirmed' AND s.customer_id IS NULL))::int AS confirmed_unidentified",
            figures,
        )
        self.assertIn("0 AS suspected_test_confirmed_sales", figures)

    def test_website_orders_and_historical_sales_are_counted_apart(self):
        figures = squash(finance.figures_sql())
        self.assertIn(
            "FILTER (WHERE NOT s.is_register_record AND s.source_system NOT IN ('historical_import', 'engagement_center')))::int AS website_orders",
            figures,
        )
        self.assertIn(
            "FILTER (WHERE s.is_order AND s.source_system = 'historical_import'))::int AS historical_sales",
            figures,
        )
        # Native Engagement Center orders (B041) are counted apart from both.
        self.assertIn(
            "FILTER (WHERE s.source_system = 'engagement_center'))::int AS direct_orders", figures
        )

    def test_payment_lists_and_figures_share_one_collection_rule(self):
        facts = squash(finance.payment_facts_sql())
        figures = squash(finance.payment_figures_sql("true"))
        self.assertIn(facts, figures)
        self.assertIn("sum(p.amount) FILTER (WHERE p.collected)", figures)
        self.assertIn("sum(abs(p.amount)) FILTER (WHERE p.refund_confirmed)", figures)


# --- order status breakdown ---------------------------------------------------------------------
class StatusBreakdownTests(SimpleTestCase):
    """Kent Fine Touch audit baseline: delivered 2 / 18,500; cancelled 5 / 66,044; returned 1 /
    16,500 (fictitious copies of the shape, not hard-coded in the code)."""

    ROWS = [
        {
            "scope": "website",
            "status": "cancelled",
            "financial_class": "cancelled",
            "source_statuses": ["cancelled"],
            "orders": 5,
            "value": Decimal("66044.00"),
            "without_amount": 0,
            "suspected_test_orders": 5,
            "currency": "EGP",
        },
        {
            "scope": "website",
            "status": "completed",
            "financial_class": "confirmed",
            "source_statuses": ["delivered"],
            "orders": 2,
            "value": Decimal("18500.00"),
            "without_amount": 0,
            "suspected_test_orders": 2,
            "currency": "EGP",
        },
        {
            "scope": "website",
            "status": "returned",
            "financial_class": "returned",
            "source_statuses": ["returned"],
            "orders": 1,
            "value": Decimal("16500.00"),
            "without_amount": 0,
            "suspected_test_orders": 1,
            "currency": "EGP",
        },
        {
            "scope": "historical",
            "status": "confirmed",
            "financial_class": "confirmed",
            "source_statuses": ["paid"],
            "orders": 3,
            "value": Decimal("300.00"),
            "without_amount": 0,
            "suspected_test_orders": 0,
            "currency": None,
        },
        {
            "scope": "historical",
            "status": "returned",
            "financial_class": "returned",
            "source_statuses": ["returned"],
            "orders": 1,
            "value": Decimal("-10.00"),
            "without_amount": 0,
            "suspected_test_orders": 0,
            "currency": None,
        },
    ]

    def _run(self):
        with mock.patch.object(
            selectors, "rows", return_value=[dict(r) for r in self.ROWS]
        ) as rows:
            result = selectors.status_breakdown("true", {})
        return result, squash(rows.call_args.args[0])

    def test_counts_values_and_shares_reconcile_per_scope(self):
        result, _ = self._run()
        website = result["website"]
        self.assertEqual(website["orders"], 8)
        self.assertEqual(website["value"], Decimal("101044.00"))
        self.assertEqual(website["currency"], "EGP")
        shares = {r["status"]: r["orders_share"] for r in website["rows"]}
        self.assertEqual(shares, {"cancelled": "62.5", "completed": "25.0", "returned": "12.5"})
        self.assertEqual(sum(Decimal(r["orders_share"]) for r in website["rows"]), Decimal("100.0"))

    def test_historical_ledger_sales_are_never_mixed_with_website_orders(self):
        result, sql = self._run()
        self.assertEqual(result["historical"]["orders"], 4)
        self.assertIsNone(result["historical"]["currency"])  # never assumed
        self.assertEqual(result["historical"]["rows"][0]["orders_share"], "75.0")
        self.assertIn("AND s.is_order", sql)  # register rows and return entries are not orders
        self.assertIn("THEN 'historical' ELSE 'website' END AS scope", sql)

    def test_share_is_exact_and_none_without_a_denominator(self):
        self.assertEqual(selectors.share(1, 3), "33.3")
        self.assertEqual(selectors.share(2, 3), "66.7")
        self.assertIsNone(selectors.share(0, 0))


# --- customer metrics -----------------------------------------------------------------------------
class CustomerMetricTests(SimpleTestCase):
    def test_buyers_count_distinct_sale_records_of_qualifying_purchases(self):
        sql = squash(selectors.buyers_sql("true"))
        self.assertIn("count(DISTINCT s.sale_key)::int AS purchases", sql)
        # B042 §2: a buyer has a purchase, whatever its payment evidence.
        self.assertIn("AND s.is_purchase GROUP BY s.customer_id", sql)

    def test_buyers_follow_channel_and_period_while_contacts_are_all_time(self):
        with mock.patch.object(
            selectors,
            "one",
            side_effect=[
                {"buyers": 1, "repeat_buyers": 0, "qualifying_purchases": 1},
                {"contacts": 5},
            ],
        ) as one:
            from datetime import date

            result = selectors.customer_metrics(
                channel="kent_wnl", date_from=date(2026, 12, 1), date_to=date(2026, 12, 31)
            )
        buyers_sql, buyers_params = one.call_args_list[0].args
        contacts_sql, contacts_params = one.call_args_list[1].args
        self.assertIn("s.sale_date >= %(f_from)s", buyers_sql)
        self.assertIn("s.channel_code = %(f_channel)s", buyers_sql)
        self.assertIn("count(*) FILTER (WHERE b.purchases >= 2)", squash(buyers_sql))
        self.assertNotIn("sale_date", contacts_sql)  # CRM contacts: all-time
        self.assertEqual(contacts_params, {"channel": "kent_wnl"})
        self.assertEqual(
            result, {"contacts": 5, "buyers": 1, "repeat_buyers": 0, "qualifying_purchases": 1}
        )

    def test_buyer_values_are_removed_without_sales_access(self):
        rows = [{"customer_id": CUSTOMER_ID, "purchases": 2, "value": Decimal("10")}]
        with (
            mock.patch.object(selectors, "paged", return_value=page(rows)),
            mock.patch.object(
                selectors, "one", return_value={"customers": 1, "value": Decimal("10")}
            ),
        ):
            data = selectors.buyers(channel=None, date_from=None, date_to=None, with_sales=False)
        self.assertIsNone(data["summary"]["value"])
        self.assertIsNone(data["results"][0]["value"])


# --- drill-down filters ---------------------------------------------------------------------------
class DrillDownFilterTests(SimpleTestCase):
    """Each filter narrows the rows and the summary with one WHERE clause (never only a page)."""

    def _sales(self, **kwargs):
        with (
            mock.patch.object(selectors, "paged", return_value=page([])) as paged,
            mock.patch.object(selectors, "one", return_value={}) as one,
        ):
            selectors.sales(channel=None, source="all", date_from=None, date_to=None, **kwargs)
        listing, summary = squash(paged.call_args.args[0]), squash(one.call_args.args[0])
        return listing, summary, paged.call_args.args[1]

    def test_summary_uses_the_same_filter_as_the_list(self):
        listing, summary, _ = self._sales(financial_classes=["confirmed"], suspected_test=True)
        # The list's own filter (sale_filter starts with "true"); the selected columns may carry
        # subqueries with their own WHERE (source_review).
        where = listing[listing.index("WHERE true") : listing.index("ORDER BY")].strip()
        self.assertIn(where, summary)

    def test_filters(self):
        cases = {
            "financial_classes": (
                ["cancelled", "returned"],
                "s.financial_class = ANY (%(financial_classes)s)",
            ),
            "orders_only": (True, "AND s.is_order"),
            "receivable": ("due", "s.financial_class = 'confirmed' AND s.receivable_amount > 0"),
            "suspected_test": (True, "s.is_suspected_test = %(suspected_test)s"),
            "qualifying_only": (True, "AND s.is_qualifying_purchase"),
            "product_ref": (
                "kent_wnl:product:1",
                "coalesce(l.master_product_id::text, l.product_key, 'unlinked') = %(product_ref)s",
            ),
        }
        for name, (value, clause) in cases.items():
            with self.subTest(filter=name):
                listing, summary, _ = self._sales(**{name: value})
                self.assertIn(clause, listing)
                self.assertIn(clause, summary)

    def test_unverified_receivables_can_be_listed_with_the_due_ones(self):
        listing, _, _ = self._sales(receivable="due_or_unverified")
        self.assertIn("(s.receivable_amount > 0 OR s.receivable_amount IS NULL)", listing)

    def test_payment_bases_match_the_collection_figures(self):
        expected = {
            "collected": "AND p.collected",
            "refund_confirmed": "AND p.refund_confirmed",
            "net": "AND (p.collected OR p.refund_confirmed)",
        }
        for basis, clause in expected.items():
            with (
                self.subTest(basis=basis),
                mock.patch.object(selectors, "paged", return_value=page([])) as paged,
                mock.patch.object(selectors, "rows", return_value=[]) as rows,
                mock.patch.object(selectors, "payment_figures", return_value={}),
            ):
                selectors.payments(
                    channel=None, source="all", date_from=None, date_to=None, basis=basis
                )
                self.assertIn(clause, squash(paged.call_args.args[0]))
                totals = squash(rows.call_args.args[0])
                self.assertIn("GROUP BY p.currency", totals)
                self.assertIn(clause, totals)
                self.assertIn(
                    "CASE WHEN p.kind = 'refund' THEN -abs(p.amount) ELSE p.amount END", totals
                )

    def test_product_drill_down_uses_the_top_products_key_and_line_values(self):
        with (
            mock.patch.object(selectors, "paged", return_value=page([])) as paged,
            mock.patch.object(selectors, "one", return_value={}) as one,
        ):
            selectors.product_sales(channel=None, date_from=None, date_to=None, product_ref="x")
        summary = squash(one.call_args.args[0])
        self.assertIn(selectors.TOP_PRODUCT_REF + " = %(product_ref)s", summary)
        self.assertIn("coalesce(sum(l.line_total), 0) AS value", summary)  # shipping excluded
        self.assertIn("s.financial_class = 'confirmed'", squash(paged.call_args.args[0]))


class DashboardMetadataTests(SimpleTestCase):
    def test_work_counters_are_cumulative_queues(self):
        with mock.patch.object(selectors, "one", return_value={}) as one:
            selectors.work_counts("kent_wnl")
        sql = squash(one.call_args.args[0])
        self.assertNotIn("sale_date", sql)
        self.assertIn("count(DISTINCT l.master_product_id)", sql)  # proposed master products
        self.assertIn("AS product_suggestion_links", sql)
        self.assertIn("AS quote_requests_suspected_test", sql)

    def test_pending_changes_are_unknown_never_zero(self):
        with mock.patch.object(selectors, "rows", return_value=[{"code": "kent_wnl"}]):
            data = selectors.data_sources()
        self.assertIsNone(data[0]["pending_changes"])

    def test_related_customers_are_found_by_shared_contacts_without_writing(self):
        found = object()
        with (
            mock.patch.object(
                selectors,
                "rows",
                return_value=[
                    {
                        "id": REVIEW_ID,
                        "source_system": "kent_fine_touch",
                        "reference_type": "customer_account",
                        "external_id": "7",
                    }
                ],
            ),
            mock.patch("apps.channel_sync.identity.find_identity", return_value=found),
            mock.patch(
                "apps.channel_sync.identity.contact_owners", return_value={CUSTOMER_ID: ["phone"]}
            ),
        ):
            related = selectors.suspected_related_customers(None)
        self.assertEqual(related, {str(CUSTOMER_ID): [str(REVIEW_ID)]})


# --- customer lifecycle -----------------------------------------------------------------------------
def evaluation(current="lead", purchases=1, status=cv.ACTIVE):
    return lifecycle.Evaluation(
        customer_id=CUSTOMER_ID,
        current_stage=current,
        status=status,
        purchases=purchases,
        website_purchases=purchases,
        evidence_reference="kent_fine_touch:42",
    )


class LifecycleRuleTests(SimpleTestCase):
    def test_first_purchase_customer_two_or_more_repeat_customer(self):
        self.assertIsNone(lifecycle.target_stage(0))
        self.assertEqual(lifecycle.target_stage(1), cv.STAGE_CUSTOMER)
        self.assertEqual(lifecycle.target_stage(2), cv.STAGE_REPEAT_CUSTOMER)
        self.assertEqual(lifecycle.target_stage(5), cv.STAGE_REPEAT_CUSTOMER)

    def test_lead_and_prospect_rules_are_preserved_and_never_downgraded(self):
        self.assertEqual(evaluation("lead", 1).action, "advance")
        self.assertEqual(evaluation("prospect", 1).action, "advance")
        self.assertEqual(evaluation("customer", 1).action, "none")
        self.assertEqual(evaluation("repeat_customer", 1).action, "none")  # no downgrade
        self.assertEqual(evaluation("customer", 2).action, "advance")
        self.assertEqual(evaluation("lead", 1, status=cv.MERGED).action, "skip_merged")

    def test_cancelled_or_returned_after_qualifying_is_reported_not_downgraded(self):
        self.assertFalse(lifecycle.supported(cv.STAGE_REPEAT_CUSTOMER, cv.STAGE_CUSTOMER))
        self.assertFalse(lifecycle.supported(cv.STAGE_CUSTOMER, None))
        self.assertTrue(lifecycle.supported(cv.STAGE_LEAD, None))
        self.assertTrue(lifecycle.supported(cv.STAGE_CUSTOMER, cv.STAGE_REPEAT_CUSTOMER))

    def test_qualifying_sql_counts_distinct_records_and_excludes_tests(self):
        sql = squash(lifecycle._QUALIFYING)
        self.assertIn("WHERE s.is_purchase AND NOT s.is_test )", sql)
        self.assertNotIn("removed_at_source", sql)  # retention policy 2026-12-18
        self.assertIn("count(DISTINCT q.sale_key)::int AS purchases", sql)
        # B042 §2: every source counts (historical, websites, direct); a channel run processes
        # only customers with a purchase on that channel.
        self.assertNotIn("q.source_system <> 'historical_import' ) > 0", sql)
        self.assertIn(
            "HAVING %(channel)s::text IS NULL OR count(*) FILTER (WHERE q.channel_code = %(channel)s::text) > 0",
            sql,
        )


class LifecycleActivationTests(SimpleTestCase):
    def test_inactive_by_default_writes_nothing(self):
        with (
            mock.patch.object(lifecycle, "evaluate", return_value=[evaluation()]),
            mock.patch.object(lifecycle, "operation_installed", return_value=True),
            mock.patch("apps.crm.services.record_channel_purchase") as record,
        ):
            outcome = lifecycle.qualify(channel="kent_fine_touch")
        record.assert_not_called()
        self.assertEqual(outcome, Counter({"inactive:advance": 1}))

    @override_settings(CRM_CHANNEL_LIFECYCLE_ENABLED=True)
    def test_inactive_while_the_database_operation_is_missing(self):
        with (
            mock.patch.object(lifecycle, "evaluate", return_value=[evaluation()]),
            mock.patch.object(lifecycle, "operation_installed", return_value=False),
            mock.patch("apps.crm.services.record_channel_purchase") as record,
        ):
            lifecycle.qualify()
        record.assert_not_called()

    @override_settings(CRM_CHANNEL_LIFECYCLE_ENABLED=True)
    def test_active_advances_once_and_a_replay_changes_nothing(self):
        state = {"stage": "lead"}

        def evaluate(**_):
            return [evaluation(state["stage"], 2)]

        def record(customer_id, *, qualifying_purchases, evidence_reference, actor):
            state["stage"] = lifecycle.target_stage(qualifying_purchases)
            return state["stage"]

        with (
            mock.patch.object(lifecycle, "evaluate", side_effect=evaluate),
            mock.patch.object(lifecycle, "operation_installed", return_value=True),
            mock.patch.object(lifecycle, "evidence_installed", return_value=True),
            mock.patch("apps.crm.services.record_channel_purchase", side_effect=record) as op,
        ):
            first = lifecycle.qualify(channel="kent_fine_touch")
            second = lifecycle.qualify(channel="kent_fine_touch")  # replayed cycle
        self.assertEqual(first, Counter({"advanced:repeat_customer": 1}))
        self.assertEqual(second, Counter({"none": 1}))
        op.assert_called_once()
        self.assertEqual(op.call_args.kwargs["evidence_reference"], "kent_fine_touch:42")

    def test_automatic_callers_never_fail_because_of_the_lifecycle(self):
        with mock.patch.object(lifecycle, "qualify", side_effect=RuntimeError("db down")):
            self.assertEqual(lifecycle.qualify_safely(channel="kent_wnl"), Counter({"failed": 1}))

    def test_identity_review_decisions_re_evaluate_the_customer(self):
        review = SimpleNamespace(pk=REVIEW_ID, status="linked", customer_id=CUSTOMER_ID)
        with (
            mock.patch("apps.crm.review_services.resolve_review_link", return_value=review),
            mock.patch.object(lifecycle, "qualify_safely") as qualify,
        ):
            services.review_link(REVIEW_ID, CUSTOMER_ID, actor=ADMIN, context=None)
        qualify.assert_called_once_with(customer_ids=[CUSTOMER_ID])
        with (
            mock.patch("apps.channel_sync.identity.create_from_review", return_value=review),
            mock.patch.object(lifecycle, "qualify_safely") as qualify,
        ):
            services.review_create(REVIEW_ID, actor=ADMIN)
        qualify.assert_called_once_with(customer_ids=[CUSTOMER_ID])

    def test_synchronisation_cycles_re_evaluate_their_channel(self):
        from apps.channel_sync import tasks

        with (
            mock.patch("apps.channel_sync.identity.resolve"),
            mock.patch("apps.channel_sync.identity.detect_changes"),
            mock.patch.object(lifecycle, "qualify_safely") as qualify,
        ):
            tasks._after_changes("kent_wnl")
        qualify.assert_called_once_with(channel="kent_wnl")


class LifecycleMigrationTests(SimpleTestCase):
    """crm.0008 (prepared, not applied): forward only, evidence from a website sale."""

    def setUp(self):
        import importlib

        self.m8 = importlib.import_module("apps.crm.migrations.0008_channel_purchase_lifecycle")
        self.sql = squash(self.m8.RECORD_CHANNEL_PURCHASE)

    def test_forward_only_and_idempotent(self):
        self.assertIn(
            "IF crm._stage_rank(v_target) <= crm._stage_rank(r.lifecycle_stage) THEN RETURN r.lifecycle_stage;",
            self.sql,
        )

    def test_evidence_and_reason_are_recorded(self):
        self.assertIn("v_ref !~ '^(kent_wnl|kent_fine_touch):'", self.sql)
        self.assertIn("set_config('crm.lifecycle_reason', 'channel_purchase', true)", self.sql)
        self.assertIn("set_config('crm.lifecycle_evidence', '', true)", self.sql)
        self.assertEqual(self.m8.CONTRACT_VERSION, "2.4.0")

    def test_operation_is_engagement_center_only_and_revoked_from_public(self):
        self.assertIn("PERFORM crm._require_engagement_center();", self.sql)
        operations = self.m8.Migration.operations[0]
        self.assertIn(self.m8.M2.REVOKE_PUBLIC, operations.sql)


# --- drill-down API permissions -------------------------------------------------------------------
@mock.patch.object(selectors, "channels", return_value=CHANNELS)
class DrillDownApiTests(SimpleTestCase):
    def test_buyers_need_reports_and_customer_access(self, _channels):
        with mock.patch.object(selectors, "buyers", return_value=page([], summary={})) as buyers:
            self.assertEqual(call(AGENT, "get", "/api/v1/crm/dashboard/buyers/").status_code, 403)
            self.assertEqual(
                call(REPORTS_ONLY, "get", "/api/v1/crm/dashboard/buyers/").status_code, 403
            )
            buyers.assert_not_called()
            response = call(
                REPORTS_AND_CUSTOMERS, "get", "/api/v1/crm/dashboard/buyers/?min_purchases=2"
            )
            self.assertEqual(response.status_code, 200)
            self.assertIs(buyers.call_args.kwargs["with_sales"], False)
            self.assertEqual(buyers.call_args.kwargs["min_purchases"], 2)
            call(ADMIN, "get", "/api/v1/crm/dashboard/buyers/")
            self.assertIs(buyers.call_args.kwargs["with_sales"], True)

    def test_product_sales_need_sales_access_and_a_product(self, _channels):
        with mock.patch.object(selectors, "product_sales", return_value=page([], summary={})) as ps:
            self.assertEqual(
                call(
                    REPORTS_AND_CUSTOMERS,
                    "get",
                    "/api/v1/crm/dashboard/product-sales/?product_ref=x",
                ).status_code,
                403,
            )
            self.assertEqual(
                call(ADMIN, "get", "/api/v1/crm/dashboard/product-sales/").status_code, 400
            )
            ps.assert_not_called()
            self.assertEqual(
                call(
                    ADMIN, "get", "/api/v1/crm/dashboard/product-sales/?product_ref=x"
                ).status_code,
                200,
            )

    def test_report_viewers_without_sales_access_cannot_open_sales_records(self, _channels):
        for path, name in (
            ("/api/v1/crm/sales/?financial_classes=confirmed", "sales"),
            ("/api/v1/crm/payments/?basis=collected", "payments"),
        ):
            with self.subTest(path=path), mock.patch.object(selectors, name) as selector:
                self.assertEqual(call(REPORTS_ONLY, "get", path).status_code, 403)
                selector.assert_not_called()

    def test_drill_down_parameters_reach_the_selector(self, _channels):
        with mock.patch.object(selectors, "sales", return_value=page([], summary={})) as sales:
            call(
                ADMIN,
                "get",
                "/api/v1/crm/sales/?financial_classes=payment_unknown,not_paid&orders_only=true"
                "&receivable=due&suspected_test=true&qualifying_only=true&product_ref=kent_wnl:p:1",
            )
        kwargs = sales.call_args.kwargs
        self.assertEqual(kwargs["financial_classes"], ["payment_unknown", "not_paid"])
        self.assertIs(kwargs["orders_only"], True)
        self.assertEqual(kwargs["receivable"], "due")
        self.assertIs(kwargs["suspected_test"], True)
        self.assertIs(kwargs["qualifying_only"], True)
        self.assertEqual(kwargs["product_ref"], "kent_wnl:p:1")
        with mock.patch.object(selectors, "sales", return_value=page([], summary={})) as sales:
            call(ADMIN, "get", "/api/v1/crm/sales/")
        self.assertIsNone(sales.call_args.kwargs["suspected_test"])  # absent means no filter
        self.assertIsNone(sales.call_args.kwargs["financial_classes"])

    def test_invalid_drill_down_values_are_rejected(self, _channels):
        with (
            mock.patch.object(selectors, "sales") as sales,
            mock.patch.object(selectors, "payments") as pays,
        ):
            for path in (
                "/api/v1/crm/sales/?financial_classes=confirmed,made_up",
                "/api/v1/crm/sales/?receivable=sometimes",
                "/api/v1/crm/payments/?basis=everything",
            ):
                with self.subTest(path=path):
                    self.assertEqual(call(ADMIN, "get", path).status_code, 400)
            sales.assert_not_called()
            pays.assert_not_called()

    def test_review_details_on_a_sale_need_review_access(self, _channels):
        detail = {"sale": {}, "identity_review": {"id": str(uuid.uuid4()), "status": "open"}}
        with mock.patch.object(selectors, "sale_detail", side_effect=lambda *a, **k: dict(detail)):
            hidden = call(SALES_WITHOUT_REVIEW, "get", "/api/v1/crm/sales/kent_wnl:1/")
            shown = call(ADMIN, "get", "/api/v1/crm/sales/kent_wnl:1/")
        self.assertIsNone(hidden.data["identity_review"])
        self.assertEqual(shown.data["identity_review"]["status"], "open")

    def test_customer_profile_shows_test_review_evidence_to_reviewers_only(self, _channels):
        for user, expected in ((AGENT, False), (ADMIN, True)):
            with (
                self.subTest(reviewer=expected),
                mock.patch.object(selectors, "customer_profile", return_value={}) as profile,
            ):
                call(user, "get", f"/api/v1/crm/customers/{CUSTOMER_ID}/")
                self.assertIs(profile.call_args.kwargs["with_review"], expected)
