# ruff: noqa: E501
"""Remediation phase (owner prompt "Master Implementation, Remediation & Operational Readiness",
2026-12-18): source scopes, returns separation (C-02), failed refunds (F-02), channel-aware
customer statistics (C-03), sales sorts without sales access (S-01), top products per master
product (C-04), report test-record count (F-07) and the historical correction capability.

Offline: SQL is checked as text and every database call is mocked. The live figures were
reconciled read-only against the central CRM (implementation report, section D).
"""

import uuid
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from apps.business import finance, selectors
from apps.business import permissions as p
from apps.business.api import serializers as s
from apps.business.tests.test_api_offline import ADMIN_PERMS, AGENT, CHANNELS, call, person
from apps.core.errors import Conflict, DomainError, NotFound
from apps.sales_history import corrections
from apps.sales_history import vocabulary as hv


def squash(sql: str) -> str:
    return " ".join(sql.split())


CORRECTOR = person({*ADMIN_PERMS, p.CORRECT_HISTORY})
ADMIN_WITHOUT_CORRECTION = person(ADMIN_PERMS)
HIST_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000f1")


class ReturnsAndRefundsTests(SimpleTestCase):
    def setUp(self):
        self.figures = squash(finance.figures_sql("s"))
        self.facts = squash(finance.facts_sql())

    def test_website_returns_exclude_signed_historical_entries(self):
        self.assertIn(
            "FILTER (WHERE s.financial_class = 'returned' AND s.source_system <> 'historical_import'), 0) AS returns_value",
            self.figures,
        )
        self.assertIn(
            "FILTER (WHERE s.financial_class = 'returned' AND s.source_system = 'historical_import'), 0) AS historical_return_entries_value",
            self.figures,
        )

    def test_failed_refund_records_do_not_close_refund_review(self):
        self.assertIn("AND m.unified_value IS DISTINCT FROM 'failed'", self.facts)

    def test_missing_historical_return_amount_is_flagged(self):
        result = finance.annotate(
            {
                "historical_return_entries_value": "-10.00",
                "historical_return_entries_without_amount": 1,
            }
        )
        self.assertEqual(
            result["incomplete"]["historical_return_entries_value"], ["amount_missing"]
        )


@mock.patch.object(selectors, "channels", return_value=CHANNELS)
class SourceScopeTests(SimpleTestCase):
    def scope(self, channel):
        q = s.SalesQuery(data={"channel": channel})
        q.is_valid(raise_exception=True)
        return q.validated_data["channel"], q.validated_data["source"]

    def test_selector_values_map_to_channel_and_source(self, _channels):
        self.assertEqual(self.scope(""), (None, selectors.SOURCE_ALL))
        self.assertEqual(self.scope("websites"), (None, selectors.SOURCE_CHANNELS))
        self.assertEqual(self.scope("historical"), ("historical", selectors.SOURCE_HISTORICAL))
        self.assertEqual(self.scope("kent_wnl"), ("kent_wnl", selectors.SOURCE_ALL))

    def test_unknown_channel_is_refused(self, _channels):
        q = s.SalesQuery(data={"channel": "elsewhere"})
        with self.assertRaises(DomainError):
            q.is_valid(raise_exception=True)

    def test_list_queries_accept_scopes_too(self, _channels):
        q = s.CustomerQuery(data={"channel": "websites"})
        q.is_valid(raise_exception=True)
        self.assertEqual(q.validated_data["source"], selectors.SOURCE_CHANNELS)

    def test_sale_filter_scopes(self, _channels):
        where, params = selectors.sale_filter(channel="historical")
        self.assertIn("s.source_system = 'historical_import'", where)
        self.assertEqual(params, {})
        where, _ = selectors.sale_filter(channel=None, source=selectors.SOURCE_CHANNELS)
        self.assertIn("s.channel_code IS NOT NULL", where)

    def test_directory_scope(self, _channels):
        # Read through unified.sale so a merged customer's history belongs to the survivor.
        self.assertIn("unified.sale hs", selectors.directory_scope("historical"))
        self.assertIn("historical_import", selectors.directory_scope("historical"))
        self.assertIn(
            "cardinality(d.channel_codes) > 0",
            selectors.directory_scope(None, selectors.SOURCE_CHANNELS),
        )
        self.assertIn("ANY (d.channel_codes)", selectors.directory_scope("kent_wnl"))

    def test_dashboard_passes_the_source_scope(self, _channels):
        with mock.patch.object(selectors, "dashboard", return_value={}) as dashboard:
            response = call(person(ADMIN_PERMS), "get", "/api/v1/crm/dashboard/?channel=websites")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(dashboard.call_args.kwargs["channel"], None)
        self.assertEqual(dashboard.call_args.kwargs["source"], selectors.SOURCE_CHANNELS)


class CustomerListTests(SimpleTestCase):
    def capture(self, **kwargs):
        with mock.patch.object(selectors, "paged", return_value={}) as paged:
            selectors.customers(channel=kwargs.pop("channel", None), **kwargs)
        return squash(paged.call_args.args[0]), paged.call_args.args[1]

    def test_sales_sorts_are_ignored_without_sales_access(self):
        for sort in ("-sales_value", "sales_value", "last_sale", "-last_sale"):
            with self.subTest(sort=sort):
                sql, _ = self.capture(sort=sort, with_sales=False)
                self.assertIn("ORDER BY d.created_at DESC, d.customer_id", sql)

    def test_sales_sorts_apply_with_sales_access(self):
        sql, _ = self.capture(sort="-sales_value", with_sales=True)
        self.assertIn("ORDER BY fs.confirmed_sales_value DESC NULLS LAST", sql)
        sql, _ = self.capture(sort="last_sale", with_sales=True)
        self.assertIn("ORDER BY fs.last_sale_date ASC NULLS LAST", sql)

    def test_per_customer_sales_follow_the_channel(self):
        sql, params = self.capture(channel="kent_wnl", with_sales=True)
        self.assertIn("f.channel_code = %(f_channel)s", sql)
        self.assertEqual(params["f_channel"], "kent_wnl")

    def test_unknown_value_is_not_reported_as_zero(self):
        sql, _ = self.capture(with_sales=True)
        self.assertIn(
            "CASE WHEN coalesce(fs.confirmed_sales, 0) = 0 THEN 0 ELSE fs.confirmed_sales_value END",
            sql,
        )
        self.assertIn("confirmed_without_amount", sql)


class TopProductsTests(SimpleTestCase):
    def test_one_row_per_master_product(self):
        with (
            mock.patch.object(selectors, "rows", return_value=[]) as rows,
            mock.patch.object(selectors, "one", return_value={}),
        ):
            selectors.top_products("true", {})
        sql = squash(rows.call_args.args[0])
        self.assertIn("GROUP BY 1 ORDER BY value DESC", sql)
        self.assertIn("count(DISTINCT l.product_key)::int AS listings", sql)


class ReportTestCountTests(SimpleTestCase):
    def test_excluded_test_records_follow_the_filters(self):
        with (
            mock.patch.object(selectors, "rows", return_value=[]),
            mock.patch.object(selectors, "totals", return_value={}),
            mock.patch.object(selectors, "one", return_value={"n": 0, "records": 0}) as one,
        ):
            selectors.sales_report(
                channel="kent_wnl",
                source=selectors.SOURCE_ALL,
                date_from=date(2026, 1, 1),
                date_to=None,
                group="month",
            )
        sql, params = one.call_args_list[0].args
        self.assertIn("s.sale_date >= %(f_from)s", sql)
        self.assertIn("AND s.is_test", sql)
        self.assertEqual(params["f_channel"], "kent_wnl")


# --- historical corrections ----------------------------------------------------------------------
class CorrectionValueTests(SimpleTestCase):
    def test_amounts_keep_unknown_and_zero_apart(self):
        self.assertIsNone(corrections.clean_value("net_amount", None))
        self.assertIsNone(corrections.clean_value("net_amount", ""))
        self.assertEqual(corrections.clean_value("net_amount", "0"), Decimal("0.00"))
        self.assertEqual(corrections.clean_value("total_amount", "1250.5"), Decimal("1250.50"))

    def test_invalid_values_are_refused_with_the_field(self):
        cases = (
            ("total_amount", "12.345"),
            ("total_amount", "abc"),
            ("total_amount", "NaN"),
            ("total_amount", "9999999999999"),
            ("sale_date", "2026-13-01"),
            ("sale_date", (date.today() + timedelta(days=2)).isoformat()),
            ("sale_date", "1999-12-31"),
            ("payment_status", "settled"),
            ("payment_method_code", "card"),
            ("currency", "EG"),
            ("currency", "€UR"),
            ("customer_id", "x"),
            ("invoice_number", "x" * 51),
        )
        for field, value in cases:
            with self.subTest(field=field, value=value), self.assertRaises(DomainError) as ctx:
                corrections.clean_value(field, value)
            self.assertIn(field, ctx.exception.fields)

    def test_currency_is_normalised(self):
        self.assertEqual(corrections.clean_value("currency", " egp "), "EGP")
        self.assertEqual(corrections.clean_value("currency", ""), "")

    def state(self, **values):
        base = dict.fromkeys(hv.CORRECTABLE_FIELDS)
        base["payment_status"] = hv.STATUS_PAID
        base.update(values)
        return base

    def test_financial_state_rules(self):
        corrections.validate_state(
            self.state(
                total_amount=Decimal(100), deduction_amount=Decimal(10), net_amount=Decimal(90)
            )
        )
        corrections.validate_state(
            self.state(payment_status=hv.STATUS_RETURNED, net_amount=Decimal(-90))
        )
        bad = (
            self.state(total_amount=Decimal(10), deduction_amount=Decimal(20)),
            self.state(net_amount=Decimal(-1)),
            self.state(payment_status=hv.STATUS_RETURNED, net_amount=Decimal(5)),
        )
        for values in bad:
            with self.subTest(values=values), self.assertRaises(DomainError):
                corrections.validate_state(values)


def stored_sale(**values):
    base = {
        "pk": HIST_ID,
        "origin": "historical_import",
        "customer_id": uuid.UUID("0190c0de-0000-7000-8000-0000000000c1"),
        "invoice_number": "15",
        "sale_date": date(2025, 3, 2),
        "date_as_recorded": date(2025, 3, 2),
        "date_interpretation": "",
        "currency": "",
        "total_amount": None,
        "deduction_amount": None,
        "net_amount": None,
        "payment_status": hv.STATUS_UNKNOWN,
        "payment_method_code": "",
        "collection_details": "",
        "items_description": "",
    }
    base.update(values)
    sale = SimpleNamespace(**base)
    sale.save = mock.Mock()
    sale._meta = SimpleNamespace(app_label="sales_history", model_name="sale")
    return sale


class CorrectSaleTests(SimpleTestCase):
    def run_correction(self, sale, **kwargs):
        manager = mock.Mock()
        manager.select_for_update.return_value.filter.return_value.first.return_value = sale
        history = mock.Mock(side_effect=lambda **kw: SimpleNamespace(**kw))
        with (
            mock.patch.object(corrections.Sale, "objects", manager),
            mock.patch.object(corrections, "SaleCorrection", history),
            mock.patch("apps.audit.services.record") as audit,
            mock.patch("apps.business.lifecycle.qualify_safely") as qualify,
            mock.patch.object(corrections.transaction, "atomic"),
            mock.patch.object(corrections, "available", return_value=True),
        ):
            result = corrections.correct_sale(HIST_ID, actor=SimpleNamespace(pk=7), **kwargs)
        return result, history, audit, qualify

    def test_refused_while_the_correction_log_is_not_installed(self):
        sale = stored_sale()
        with (
            mock.patch.object(corrections, "available", return_value=False),
            mock.patch.object(corrections.Sale, "objects") as manager,
            self.assertRaises(Conflict) as ctx,
        ):
            corrections.correct_sale(
                HIST_ID,
                changes={"net_amount": "1"},
                expected={"net_amount": None},
                reason="x",
                actor=SimpleNamespace(pk=7),
            )
        self.assertEqual(ctx.exception.code, "corrections_unavailable")
        manager.select_for_update.assert_not_called()
        sale.save.assert_not_called()

    def test_missing_amount_is_completed_with_history_audit_and_lifecycle(self):
        sale = stored_sale()
        result, history, audit, qualify = self.run_correction(
            sale,
            changes={"total_amount": "1500", "net_amount": "1500", "payment_status": "paid"},
            expected={"total_amount": None, "net_amount": None, "payment_status": "unknown"},
            reason="Invoice copy found",
            evidence_reference="INV-15 scan",
        )
        self.assertEqual(result["changed"], ["net_amount", "payment_status", "total_amount"])
        self.assertEqual(sale.total_amount, Decimal("1500.00"))
        sale.save.assert_called_once()
        rows = history.objects.bulk_create.call_args.args[0]
        self.assertEqual(
            {r.field: (r.previous_value, r.new_value) for r in rows},
            {
                "total_amount": (None, "1500.00"),
                "net_amount": (None, "1500.00"),
                "payment_status": ("unknown", "paid"),
            },
        )
        self.assertTrue(
            all(r.reason == "Invoice copy found" and r.actor_reference == "user:7" for r in rows)
        )
        self.assertEqual(audit.call_args.args[0], "business.historical_correction")
        qualify.assert_called_once()

    def test_reason_is_required(self):
        with self.assertRaises(DomainError) as ctx:
            corrections.correct_sale(
                HIST_ID,
                changes={"net_amount": "1"},
                expected={"net_amount": None},
                reason=" ",
                actor=None,
            )
        self.assertEqual(ctx.exception.code, "reason_required")

    def test_expected_value_is_required_for_each_change(self):
        with self.assertRaises(DomainError) as ctx:
            corrections.correct_sale(
                HIST_ID, changes={"net_amount": "1"}, expected={}, reason="x", actor=None
            )
        self.assertEqual(ctx.exception.code, "expected_required")

    def test_changed_record_is_a_conflict_and_writes_nothing(self):
        sale = stored_sale(net_amount=Decimal("900.00"))
        with self.assertRaises(Conflict):
            self.run_correction(
                sale, changes={"net_amount": "1000"}, expected={"net_amount": None}, reason="x"
            )
        sale.save.assert_not_called()

    def test_repeated_submission_changes_nothing(self):
        sale = stored_sale(net_amount=Decimal("1000.00"))
        with self.assertRaises(DomainError) as ctx:
            self.run_correction(
                sale, changes={"net_amount": "1000"}, expected={"net_amount": "1000.00"}, reason="x"
            )
        self.assertEqual(ctx.exception.code, "nothing_to_update")
        sale.save.assert_not_called()

    def test_incoherent_result_is_refused(self):
        sale = stored_sale(total_amount=Decimal("100.00"))
        with self.assertRaises(DomainError) as ctx:
            self.run_correction(
                sale,
                changes={"deduction_amount": "150"},
                expected={"deduction_amount": None},
                reason="x",
            )
        self.assertEqual(ctx.exception.code, "inconsistent_values")

    def test_unknown_sale_is_not_found(self):
        with self.assertRaises(NotFound):
            self.run_correction(
                None, changes={"net_amount": "1"}, expected={"net_amount": None}, reason="x"
            )

    def test_date_change_is_explained(self):
        sale = stored_sale()
        self.run_correction(
            sale,
            changes={"sale_date": "2025-03-12"},
            expected={"sale_date": "2025-03-02"},
            reason="x",
        )
        self.assertEqual(sale.date_interpretation, hv.DATE_MANUAL_CORRECTION)
        self.assertIn("date_interpretation", sale.save.call_args.kwargs["update_fields"])


@mock.patch.object(selectors, "channels", return_value=CHANNELS)
class CorrectionApiTests(SimpleTestCase):
    PATH = f"/api/v1/crm/sales/historical_import:{HIST_ID}/corrections/"
    BODY = {"changes": {"net_amount": "10"}, "expected": {"net_amount": None}, "reason": "Receipt"}

    def test_only_authorised_staff_may_correct(self, _channels):
        with mock.patch.object(corrections, "correct_sale") as correct:
            for user in (AGENT, ADMIN_WITHOUT_CORRECTION):
                with self.subTest(user=user):
                    self.assertEqual(call(user, "post", self.PATH, self.BODY).status_code, 403)
            correct.assert_not_called()

    def test_authorised_correction_is_delegated(self, _channels):
        with mock.patch.object(
            corrections,
            "correct_sale",
            return_value={"correction_group": "g", "changed": ["net_amount"]},
        ) as correct:
            response = call(CORRECTOR, "post", self.PATH, self.BODY)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(correct.call_args.args[0], HIST_ID)
        self.assertEqual(correct.call_args.kwargs["reason"], "Receipt")

    def test_website_orders_cannot_be_corrected_in_the_crm(self, _channels):
        with mock.patch.object(corrections, "correct_sale") as correct:
            response = call(
                CORRECTOR, "post", "/api/v1/crm/sales/kent_wnl:1/corrections/", self.BODY
            )
        self.assertEqual(response.status_code, 400)
        correct.assert_not_called()

    def test_uncorrectable_fields_are_refused(self, _channels):
        body = {**self.BODY, "changes": {"customer_id": "x"}}
        with mock.patch.object(corrections, "correct_sale") as correct:
            self.assertEqual(call(CORRECTOR, "post", self.PATH, body).status_code, 400)
        correct.assert_not_called()
