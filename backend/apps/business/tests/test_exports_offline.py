"""Business exports (XLSX/CSV, 2026-12-18): the same selectors and filters as the screens, one
consistent snapshot, reconciliation of the exported rows, size cap, permissions, audit without
personal data, and the value labels kept identical to the screen translations.

Offline: selectors, the snapshot transaction and the audit write are mocked. (The exports were
also run read-only against production data on 2026-12-18; see the release notes.)"""

import json
import tempfile
from contextlib import nullcontext
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase
from django.urls import resolve
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.business import exports
from apps.business import permissions as p
from apps.business.export_labels import VALUE_LABELS
from apps.business.tests.test_api_offline import ADMIN, AGENT, CHANNELS, person
from apps.core.errors import DomainError
from apps.sales_history import xlsx

ACTOR = SimpleNamespace(full_name="Report Reader", pk=None)


def call(user, method, path, data=None):
    """Like the shared helper, for views that answer with a file (nothing to render)."""
    match = resolve(path.split("?")[0])
    request = getattr(APIRequestFactory(), method)(path, data or {}, format="json")
    if user is not None:
        force_authenticate(request, user=user)
    response = match.func(request, *match.args, **match.kwargs)
    if hasattr(response, "render"):
        response.render()
    return response


def sale(n, **extra):
    row = {
        "sale_key": f"historical_import:{n}",
        "channel_code": None,
        "source_system": "historical_import",
        "source_reference": f"H-{n}",
        "customer_name": "Sample Customer",
        "sale_date": "2026-03-01",
        "currency": None,
        "net_amount": Decimal("100.00"),
        "order_status": "completed",
        "payment_status": "paid",
        "financial_class": "confirmed",
        "collected_amount": Decimal("100.00"),
        "receivable_amount": Decimal("0"),
        "is_register_record": False,
        "is_historical_return_entry": False,
        "is_order": True,
        "collection_basis": "historical_ledger",
        "is_suspected_test": False,
        "payment_method": "cash",
        "shipping_amount": None,
        "removed_at_source": None,
        "source_review": None,
    }
    row.update(extra)
    return row


ROWS = [sale(1), sale(2, net_amount=Decimal("250.50"), receivable_amount=Decimal("50"))]
SUMMARY = {
    "orders": 2,
    "order_value": Decimal("350.50"),
    "confirmed_sales": 2,
    "confirmed_sales_value": Decimal("350.50"),
    "receivables_value": Decimal("50"),
    "register_records": 0,
    "collection_rate": "85.7",
}


def paged(rows, summary):
    def fetch(**kwargs):
        page, size = kwargs["page"], kwargs["page_size"]
        return {
            "count": len(rows),
            "results": rows[(page - 1) * size : page * size],
            "summary": summary,
        }

    return fetch


def summary_checks(data: bytes) -> list[tuple]:
    path = Path(tempfile.mkdtemp()) / "x.xlsx"
    path.write_bytes(data)
    summary = xlsx.read_workbook(path)[0]
    return [
        (row[1].value, row[3].value)
        for r, row in sorted(summary.rows.items())
        if r > 1 and row.get(3) is not None and row[3].value
    ]


class _Patched(SimpleTestCase):
    def setUp(self):
        patches = [
            mock.patch.object(exports, "_snapshot", return_value=nullcontext()),
            mock.patch.object(exports, "audit"),
        ]
        self.snapshot, self.audit = (p_.start() for p_ in patches)
        for p_ in patches:
            self.addCleanup(p_.stop)


class SalesExportTests(_Patched):
    def export(self, rows=ROWS, summary=SUMMARY, fmt="xlsx", **filters):
        with mock.patch.object(exports.selectors, "sales", side_effect=paged(rows, summary)) as s:
            result = exports.export_sales(
                {"channel": None, "source": "all", **filters}, fmt=fmt, lang="en", actor=ACTOR
            )
        return result, s

    def test_reads_every_page_inside_one_snapshot(self):
        rows = [sale(n) for n in range(1, 251)]
        summary = {**SUMMARY, "orders": 250, "order_value": Decimal("25000.00")}
        result, selector = self.export(rows, summary)
        self.assertEqual(result.rows, 250)
        self.assertEqual([c.kwargs["page"] for c in selector.call_args_list], [1, 2, 3])
        self.snapshot.assert_called_once()

    def test_filters_are_passed_through_unchanged(self):
        _, selector = self.export(financial_class="confirmed", q="Sample", include_test=True)
        kwargs = selector.call_args.kwargs
        self.assertEqual(kwargs["financial_class"], "confirmed")
        self.assertEqual(kwargs["q"], "Sample")
        self.assertTrue(kwargs["include_test"])

    def test_summary_reconciles_rows_with_the_screen_figures(self):
        result, _ = self.export()
        checks = summary_checks(result.content)
        self.assertTrue(checks)
        self.assertTrue(all(verdict == "Matches" for _, verdict in checks), checks)

    def test_a_difference_is_reported_not_hidden(self):
        result, _ = self.export(summary={**SUMMARY, "order_value": Decimal("999")})
        checks = dict(summary_checks(result.content))
        self.assertEqual(checks["Order value"], "Does not match: 999")

    def test_csv_and_xlsx_files(self):
        result, _ = self.export(fmt="csv")
        self.assertEqual(result.content_type, "text/csv; charset=utf-8")
        self.assertTrue(result.filename.startswith("sales-") and result.filename.endswith(".csv"))
        text = result.content.decode("utf-8")
        self.assertTrue(text.startswith("﻿Reference,Source,Customer,Sale date"))
        self.assertIn(
            "H-2,Historical sales records,Sample Customer,2026-03-01,Confirmed sale", text
        )
        result, _ = self.export()
        self.assertEqual(result.content_type, exports.XLSX_CONTENT_TYPE)
        self.assertEqual(result.content[:2], b"PK")

    def test_too_many_rows_are_refused_before_reading_further(self):
        def fetch(**kwargs):
            return {"count": exports.MAX_ROWS + 1, "results": [sale(1)], "summary": SUMMARY}

        with (
            mock.patch.object(exports.selectors, "sales", side_effect=fetch) as selector,
            self.assertRaises(DomainError) as raised,
        ):
            exports.export_sales({"channel": None}, fmt="xlsx", lang="en", actor=ACTOR)
        self.assertEqual(raised.exception.code, "export_too_large")
        selector.assert_called_once()
        self.audit.record.assert_not_called()

    def test_audit_has_filters_but_never_the_search_text(self):
        self.export(q="01001234567", order_status="completed")
        args, kwargs = self.audit.record.call_args
        self.assertEqual(args[0], "business.export")
        metadata = kwargs["metadata"]
        self.assertEqual(metadata["export"], "sales")
        self.assertEqual(metadata["rows"], 2)
        self.assertEqual(metadata["filters"]["q"], True)
        self.assertEqual(metadata["filters"]["order_status"], "completed")
        self.assertNotIn("01001234567", json.dumps(metadata))

    def test_arabic_workbook_uses_the_screen_wording(self):
        with mock.patch.object(exports.selectors, "sales", side_effect=paged(ROWS, SUMMARY)):
            result = exports.export_sales({"channel": None}, fmt="xlsx", lang="ar", actor=ACTOR)
        path = Path(tempfile.mkdtemp()) / "a.xlsx"
        path.write_bytes(result.content)
        sheets = xlsx.read_workbook(path)
        self.assertEqual([s.name for s in sheets], ["الملخص", "المبيعات"])
        detail = sheets[1].rows
        self.assertEqual(detail[1][1].value, "المرجع")
        self.assertEqual(detail[2][5].value, VALUE_LABELS["ar"]["financialClass"]["confirmed"])


class ReportExportTests(_Patched):
    def report(self, series_orders=(2,), undated=None):
        return {
            "totals": SUMMARY,
            "series": [{"period": "2026-03", "orders": n, "order_value": 0} for n in series_orders],
            "by_status": [],
            "by_source": [{"source": "historical", "orders": 2}],
            "by_payment_method": [{"payment_method": "cash", "orders": 2, "order_value": 1}],
            "excluded_test_records": 0,
            "undated": undated or {"records": 0, "orders": 0, "excluded_by_date_range": False},
        }

    def export(self, report, fmt="xlsx"):
        with (
            mock.patch.object(exports.selectors, "sales_report", return_value=report) as rep,
            mock.patch.object(exports.selectors, "sales", side_effect=paged(ROWS, SUMMARY)) as s,
        ):
            result = exports.export_sales_report(
                {"channel": "kent_wnl", "source": "all", "group": "month"},
                fmt=fmt,
                lang="en",
                actor=ACTOR,
            )
        return result, rep, s

    def test_figures_breakdowns_and_records_reconcile(self):
        result, report, records = self.export(self.report())
        self.assertEqual(report.call_args.kwargs["channel"], "kent_wnl")
        self.assertEqual(records.call_args.kwargs["channel"], "kent_wnl")
        self.assertFalse(records.call_args.kwargs["include_test"])
        path = Path(tempfile.mkdtemp()) / "r.xlsx"
        path.write_bytes(result.content)
        names = [s.name for s in xlsx.read_workbook(path)]
        self.assertEqual(
            names,
            ["Summary", "By period", "By status", "By source", "By payment method", "Records"],
        )
        checks = summary_checks(result.content)
        self.assertTrue(all(v == "Matches" for _, v in checks), checks)
        self.assertIn("By period — Orders", dict(checks))

    def test_period_totals_that_miss_orders_are_reported(self):
        result, _, _ = self.export(self.report(series_orders=(1,)))
        self.assertEqual(
            dict(summary_checks(result.content))["By period — Orders"], "Does not match: 2"
        )

    def test_csv_is_the_period_table(self):
        result, _, _ = self.export(self.report(), fmt="csv")
        lines = result.content.decode("utf-8").lstrip("﻿").split("\r\n")
        self.assertTrue(lines[0].startswith("Period,Orders,Order value"))
        self.assertTrue(lines[1].startswith("2026-03,2,"))


class PaymentsAndCustomersExportTests(_Patched):
    def test_payments_reconcile_records_and_signed_total(self):
        rows = [
            {"payment_key": "p1", "kind": "payment", "amount": Decimal("100"), "collected": True},
            {
                "payment_key": "p2",
                "kind": "refund",
                "amount": Decimal("30"),
                "refund_confirmed": True,
            },
        ]

        def fetch(**kwargs):
            return {
                "count": 2,
                "results": rows,
                "list_totals": {"records": 2, "amount": Decimal("70"), "without_amount": 0},
                "summary": {},
            }

        with mock.patch.object(exports.selectors, "payments", side_effect=fetch) as selector:
            result = exports.export_payments(
                {"channel": None, "basis": "net", "payment_status": "paid"},
                fmt="xlsx",
                lang="en",
                actor=ACTOR,
            )
        self.assertEqual(selector.call_args.kwargs["status"], "paid")
        self.assertEqual(selector.call_args.kwargs["basis"], "net")
        checks = summary_checks(result.content)
        self.assertEqual([v for _, v in checks], ["Matches", "Matches"])

    def test_customer_purchase_columns_follow_sales_access(self):
        rows = [
            {
                "display_name": "Sample",
                "customer_type": "individual",
                "status": "active",
                "lifecycle_stage": "lead",
                "website_accounts": '[{"channel": "kent_fine_touch", "status": "deleted"}]',
                "channel_codes": ["kent_fine_touch"],
                "sales": 3,
                "confirmed_sales_value": Decimal("10"),
            }
        ]

        def fetch(**kwargs):
            return {"count": 1, "results": rows}

        for with_sales in (True, False):
            with mock.patch.object(exports.selectors, "customers", side_effect=fetch) as selector:
                result = exports.export_customers(
                    {"channel": None, "status": "active"},
                    fmt="csv",
                    lang="en",
                    actor=ACTOR,
                    with_sales=with_sales,
                )
            self.assertEqual(selector.call_args.kwargs["with_sales"], with_sales)
            header = result.content.decode("utf-8").lstrip("﻿").split("\r\n")[0]
            self.assertEqual("Confirmed sales value" in header, with_sales)
            self.assertIn("Kent Fine Touch: Deleted from website", result.content.decode("utf-8"))


@mock.patch("apps.business.selectors.channels", return_value=CHANNELS)
class ExportApiTests(SimpleTestCase):
    FILE = exports.ExportFile("sales-20261218-1000.xlsx", exports.XLSX_CONTENT_TYPE, b"PK..", 2)

    def test_permissions(self, _channels):
        reports_only = person({p.VIEW_REPORTS, p.VIEW_CUSTOMERS})
        cases = [
            ("/api/v1/crm/sales/export/", AGENT, 403),
            ("/api/v1/crm/payments/export/", AGENT, 403),
            ("/api/v1/crm/reports/sales/export/", AGENT, 403),
            ("/api/v1/crm/reports/sales/export/", reports_only, 403),  # amounts need sales access
            ("/api/v1/crm/customers/export/", AGENT, 403),  # bulk contact copy: management only
        ]
        with mock.patch.multiple(
            exports,
            export_sales=mock.DEFAULT,
            export_payments=mock.DEFAULT,
            export_sales_report=mock.DEFAULT,
            export_customers=mock.DEFAULT,
        ) as fns:
            for path, user, code in cases:
                with self.subTest(path=path):
                    self.assertEqual(call(user, "get", path).status_code, code)
            self.assertFalse(any(fn.called for fn in fns.values()))
            self.assertIn(call(None, "get", "/api/v1/crm/sales/export/").status_code, (401, 403))

    def test_file_response_and_filters(self, _channels):
        with mock.patch.object(exports, "export_sales", return_value=self.FILE) as fn:
            response = call(
                ADMIN,
                "get",
                "/api/v1/crm/sales/export/?export_format=csv&lang=en&financial_class=confirmed&q=x",
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], exports.XLSX_CONTENT_TYPE)
        self.assertEqual(
            response["Content-Disposition"], 'attachment; filename="sales-20261218-1000.xlsx"'
        )
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        filters, kwargs = fn.call_args.args[0], fn.call_args.kwargs
        self.assertEqual(filters["financial_class"], "confirmed")
        self.assertEqual(filters["q"], "x")
        self.assertEqual((kwargs["fmt"], kwargs["lang"]), ("csv", "en"))

    def test_language_defaults_to_the_users_preference(self, _channels):
        english = person({p.VIEW_SALES, p.VIEW_REPORTS, p.VIEW_CUSTOMERS}, preferred_language="en")
        with mock.patch.object(exports, "export_sales", return_value=self.FILE) as fn:
            call(english, "get", "/api/v1/crm/sales/export/")
        self.assertEqual(fn.call_args.kwargs["lang"], "en")
        self.assertEqual(fn.call_args.kwargs["fmt"], "xlsx")

    def test_invalid_options_are_refused(self, _channels):
        with mock.patch.object(exports, "export_sales") as fn:
            for query in (
                "export_format=pdf",
                "lang=fr",
                "date_from=2026-02-01&date_to=2026-01-01",
            ):
                response = call(ADMIN, "get", f"/api/v1/crm/sales/export/?{query}")
                self.assertEqual(response.status_code, 400, query)
            fn.assert_not_called()

    def test_customer_export_purchase_columns_need_sales_access(self, _channels):
        manager = person({p.VIEW_CUSTOMERS, p.VIEW_REPORTS})
        with mock.patch.object(exports, "export_customers", return_value=self.FILE) as fn:
            self.assertEqual(call(manager, "get", "/api/v1/crm/customers/export/").status_code, 200)
            self.assertFalse(fn.call_args.kwargs["with_sales"])
            call(ADMIN, "get", "/api/v1/crm/customers/export/")
            self.assertTrue(fn.call_args.kwargs["with_sales"])


class LabelParityTests(SimpleTestCase):
    def test_export_labels_match_the_screen_translations(self):
        root = Path(settings.BASE_DIR).parent / "frontend" / "src" / "i18n" / "locales"
        if not root.exists():
            self.skipTest("frontend sources not present")
        for lang, groups in VALUE_LABELS.items():
            screen = json.loads((root / lang / "common.json").read_text(encoding="utf-8"))["crm"]
            for group, labels in groups.items():
                with self.subTest(lang=lang, group=group):
                    self.assertEqual(labels, screen[group])

    def test_every_word_exists_in_both_languages(self):
        self.assertEqual(set(exports.TEXT["en"]), set(exports.TEXT["ar"]))
