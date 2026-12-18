"""Historical sales import (B037 / T024): offline regression tests. No database is touched.

Synthetic workbooks with fictional data only (tests/workbooks.py); the real workbooks are never
read by tests. Database behaviour (staging, customer resolution, sales, lifecycle, idempotency,
guards) is in test_import_db.py (tag `cloud`, BLOCKED without an isolated test database).
"""

import importlib
import io
import re
import tempfile
import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.apps import apps as django_apps
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

from apps.sales_history import services
from apps.sales_history import vocabulary as v
from apps.sales_history.parsing import (
    dedup_key,
    money,
    parse_workbook,
    phone_to_e164,
    workbook_period,
)
from apps.sales_history.planning import (
    build_plan,
    is_business_name,
    money_totals,
    names_compatible,
    statistics,
)
from apps.sales_history.tests.workbooks import STANDARD_HEADER, build_workbook, sale_row
from apps.sales_history.xlsx import Cell, UnsafeWorkbook, read_workbook

H1 = importlib.import_module("apps.sales_history.migrations.0001_initial")
C5 = importlib.import_module("apps.crm.migrations.0005_historical_import_operations")
C4 = importlib.import_module("apps.crm.migrations.0004_guest_checkout_and_lifecycle_operations")
REPO = Path(__file__).resolve().parents[4]
ROLE_SQL = (REPO / "Engineering/integration/shared-crm/proposed-ecommerce-role.sql").read_text(
    encoding="utf-8"
)


def serial(day: date) -> str:
    return str((day - date(1899, 12, 30)).days)


class TempLocal:
    """A temporary folder inside a `.local` directory (the command refuses anything else)."""

    def __enter__(self) -> Path:
        self._tmp = tempfile.TemporaryDirectory()
        path = Path(self._tmp.name) / ".local" / "history"
        path.mkdir(parents=True)
        return path

    def __exit__(self, *exc):
        self._tmp.cleanup()


def feb_workbook(folder: Path, name: str = "FEB - 2026.xlsx", extra_rows=()) -> Path:
    rows = [
        STANDARD_HEADER,
        sale_row(
            invoice="101",
            name="Sample Customer",
            phone="1000000001",
            serial=serial(date(2026, 2, 3)),
            total="1000",
            deduction="150.5",
            row=2,
        ),
        # Typed d/m that Excel stored as m/d: 5 Feb became 2 May (outside the February workbook).
        sale_row(
            invoice="102",
            name="الأستاذ Sample Customer",
            phone="1000000001",
            serial=serial(date(2026, 5, 2)),
            total="2000",
            row=3,
        ),
        sale_row(
            invoice="103", name="Other Person", phone="01200000002", serial=None, total="500", row=4
        ),
        sale_row(
            invoice="104",
            name="Returned Person",
            phone="1100000003",
            serial=serial(date(2026, 2, 9)),
            total="0",
            deduction="169.73",
            status=("s", "مرتجع"),
            row=5,
        ),
        sale_row(
            invoice="105",
            name="No Phone",
            phone=None,
            serial=serial(date(2026, 2, 9)),
            total="700",
            row=6,
        ),
        # Blank invoice slot, amount without customer, empty computed net.
        [
            None,
            ("f", "D7-A7", "0"),
            ("b", "0"),
            None,
            None,
            ("s", "Cash"),
            ("s", "شحن خاص"),
            None,
            ("n", "106"),
        ],
        [None, ("f", "D8-A8", "300"), ("b", "1"), ("n", "300"), None, ("s", "QNB")],
        [None, ("f", "D9-A9", "0")],
        *extra_rows,
        [("f", "SUM(A2:A20)", "320.23"), None, None, ("f", "SUM(D2:D20)", "4500")],
        [None, None, None, None, None, ("n", "4500"), ("s", "Cash")],
    ]
    # The text date row: "14/2/2026" (only the day/month reading is valid).
    rows[3][9] = ("s", "14/2/2026")
    return build_workbook(folder / name, rows)


class XlsxReaderTests(SimpleTestCase):
    def test_values_formulas_dates_and_exact_numbers(self):
        with TempLocal() as folder:
            path = build_workbook(
                folder / "x.xlsx",
                [
                    [
                        ("s", "a"),
                        ("n", "2349.4500000000007"),
                        ("d", "46054"),
                        ("b", "1"),
                        ("f", "B1-1", "2348.45"),
                    ]
                ],
                hidden=True,
            )
            sheet = read_workbook(path)[0]
        cells = sheet.rows[1]
        self.assertEqual(sheet.state, "hidden")
        self.assertEqual(cells[2].value, Decimal("2349.4500000000007"))  # exact stored text
        self.assertEqual(cells[3].kind, "d")
        self.assertEqual(cells[3].value.date(), date(2026, 2, 1))
        self.assertIs(cells[4].value, True)
        self.assertEqual((cells[5].formula, cells[5].value), ("B1-1", Decimal("2348.45")))

    def test_shared_formula_cells_are_formulas(self):
        with TempLocal() as folder:
            path = build_workbook(folder / "s.xlsx", [[("n", "5"), ("fs", "0", "5")]])
            cell = read_workbook(path)[0].rows[1][2]
        self.assertEqual((cell.formula, cell.value), ("shared:0", Decimal("5")))

    def test_dtd_and_entities_are_refused(self):
        with TempLocal() as folder:
            path = folder / "bad.xlsx"
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("xl/workbook.xml", '<!DOCTYPE x [<!ENTITY a "b">]><workbook/>')
                z.writestr("xl/_rels/workbook.xml.rels", "<Relationships/>")
            with self.assertRaises(UnsafeWorkbook):
                read_workbook(path)


class ParsingTests(SimpleTestCase):
    def parse(self, **kwargs):
        with TempLocal() as folder:
            return parse_workbook(
                feb_workbook(folder, **kwargs), country_policy=v.COUNTRY_POLICY_EG
            )

    def test_every_row_is_classified(self):
        records = self.parse()
        kinds = [r.kind for r in records]
        self.assertEqual(kinds[0], v.ROW_HEADER)
        self.assertEqual(kinds[1:6], [v.ROW_TRANSACTION] * 5)
        self.assertEqual(
            kinds[6:9], [v.ROW_BLANK_INVOICE_SLOT, v.ROW_AMOUNT_WITHOUT_CUSTOMER, v.ROW_EMPTY]
        )
        self.assertEqual(kinds[9:], [v.ROW_SUMMARY, v.ROW_SUMMARY])
        self.assertEqual(len(records), 11)  # nothing dropped

    def test_layout_and_net_formula_evidence(self):
        first = self.parse()[1]
        self.assertEqual(first.layout, v.LAYOUT_STANDARD)
        self.assertEqual(first.values["deduction_amount"], Decimal("150.50"))
        self.assertEqual(first.values["net_amount"], Decimal("849.50"))
        self.assertEqual(first.values["net_formula"], "D2-A2")
        self.assertNotIn("net_differs_from_total_minus_deduction", first.issues)

    def test_raw_cells_keep_exact_provenance(self):
        first = self.parse()[1]
        self.assertEqual(first.raw["K"], {"kind": "n", "raw": "1000000001", "formula": None})
        self.assertEqual(first.raw["B"]["formula"], "D2-A2")

    def test_swapped_and_text_dates(self):
        records = self.parse()
        swapped = records[2]
        self.assertEqual(swapped.values["sale_date"], date(2026, 2, 5))
        self.assertEqual(swapped.values["date_as_recorded"], date(2026, 5, 2))
        self.assertIn("date_day_month_swap_corrected", swapped.issues)
        text = records[3]
        self.assertEqual(text.values["sale_date"], date(2026, 2, 14))
        self.assertIn("date_from_text_day_month", text.issues)

    def test_ambiguous_text_date_is_not_guessed(self):
        from apps.sales_history.parsing import _date

        cell = Cell(ref="J2", column=10, kind="s", value="3/4/2026", raw="3/4/2026")
        self.assertEqual(_date(cell, (2026, 2)), (None, ["date_ambiguous"]))
        self.assertEqual(_date(cell, (2026, 4))[0], date(2026, 4, 3))

    def test_phone_country_policy(self):
        def cell(kind, value):
            return Cell(ref="K2", column=11, kind=kind, value=value, raw=str(value))

        self.assertEqual(
            phone_to_e164(cell("n", Decimal("1000000001")), "EG"),
            ("1000000001", "+201000000001", None),
        )
        self.assertEqual(phone_to_e164(cell("s", "0120 000 0002"), "EG")[1], "+201200000002")
        self.assertEqual(
            phone_to_e164(cell("n", Decimal("100000000")), "EG")[2], "phone_invalid"
        )  # 9 digits
        self.assertEqual(
            phone_to_e164(cell("n", Decimal("1000000001")), "none")[2], "phone_invalid"
        )
        self.assertEqual(phone_to_e164(None, "EG")[2], "phone_missing")

    def test_money_rounds_only_storage_noise(self):
        self.assertEqual(money(Decimal("2349.4500000000007")), (Decimal("2349.45"), True))
        self.assertEqual(money(Decimal("10.125")), (Decimal("10.125"), False))
        self.assertEqual(money(None), (None, True))

    def test_returned_sale_keeps_negative_net(self):
        returned = self.parse()[4]
        self.assertEqual(returned.values["payment_status"], v.STATUS_RETURNED)
        self.assertEqual(returned.values["net_amount"], Decimal("-169.73"))

    def test_workbook_period(self):
        self.assertEqual(workbook_period("APR - 2026.xlsx"), (2026, 4))
        self.assertEqual(workbook_period("March-2026.xlsx"), (2026, 3))
        self.assertEqual(workbook_period("JUN - 2026 (1).xlsx"), (2026, 6))
        self.assertIsNone(workbook_period("customers.xlsx"))

    def test_dedup_key_ignores_file_and_row(self):
        with TempLocal() as folder:
            a = parse_workbook(feb_workbook(folder, name="FEB - 2026.xlsx"), country_policy="EG")[1]
            b = parse_workbook(
                feb_workbook(folder, name="FEB - 2026 (copy).xlsx"), country_policy="EG"
            )[1]
        self.assertEqual(dedup_key(a), dedup_key(b))


class PlanningTests(SimpleTestCase):
    def plan(self, *names, extra_rows=()):
        with TempLocal() as folder:
            records = []
            for name in names or ("FEB - 2026.xlsx",):
                records += parse_workbook(
                    feb_workbook(folder, name=name, extra_rows=extra_rows), country_policy="EG"
                )
        return build_plan(records, country_policy="EG")

    def resolutions(self, plan):
        return {
            (d.record.workbook, d.record.row_number): (d.resolution, d.reason)
            for d in plan.decisions
        }

    def test_row_decisions(self):
        res = self.resolutions(self.plan())
        wb = "FEB - 2026.xlsx"
        self.assertEqual(res[(wb, 1)], (v.RES_EXCLUDED, v.EXCLUDED_HEADER))
        self.assertEqual(res[(wb, 2)], (v.RES_PENDING, ""))
        self.assertEqual(res[(wb, 6)], (v.RES_NEEDS_REVIEW, v.REVIEW_PHONE_MISSING))
        self.assertEqual(res[(wb, 7)], (v.RES_EXCLUDED, v.EXCLUDED_BLANK_SLOT))
        self.assertEqual(res[(wb, 8)], (v.RES_NEEDS_REVIEW, v.REVIEW_NO_CUSTOMER))
        self.assertEqual(res[(wb, 9)], (v.RES_EXCLUDED, v.EXCLUDED_EMPTY))
        self.assertEqual(res[(wb, 10)], (v.RES_EXCLUDED, v.EXCLUDED_SUMMARY))

    def test_overlapping_workbooks_are_duplicates_not_new_sales(self):
        plan = self.plan("FEB - 2026.xlsx", "FEB - 2026 (copy).xlsx")
        stats = statistics(plan)
        self.assertEqual(stats["transactions_to_import"], 4)
        self.assertEqual(stats["duplicates_prevented"], 5)
        dup = next(d for d in plan.decisions if d.resolution == v.RES_DUPLICATE)
        self.assertTrue(dup.duplicate_of)

    def test_one_customer_per_number_and_compatible_names(self):
        plan = self.plan()
        group = plan.groups["+201000000001"]
        self.assertEqual(len(group.importable), 2)  # two sales, one customer
        self.assertFalse(group.conflict)
        self.assertEqual(group.creation_name, "Sample Customer")  # earliest sale's name

    def test_conflicting_names_wait_for_review(self):
        conflict = sale_row(
            invoice="120",
            name="Completely Different",
            phone="1000000001",
            serial=serial(date(2026, 2, 20)),
            total="10",
            row=10,
        )
        plan = self.plan(extra_rows=[conflict])
        group = plan.groups["+201000000001"]
        self.assertTrue(group.conflict)
        self.assertTrue(all(d.reason == v.REVIEW_NAME_CONFLICT for d in group.decisions))

    def test_name_rules(self):
        # Fictional placeholder names only (never names from the source workbooks).
        self.assertTrue(names_compatible(["عميل تجريبي", "الأستاذ عميل", "عميل تجريبى"]))
        self.assertFalse(names_compatible(["عميل تجريبي", "مثال آخر"]))
        self.assertTrue(is_business_name("شركة المثال للتجارة"))
        self.assertTrue(is_business_name("Sample Trading Company"))
        self.assertFalse(is_business_name("Sample Customer"))

    def test_paid_purchases_exclude_returns_unpaid_and_zero(self):
        plan = self.plan()
        self.assertEqual(plan.groups["+201000000001"].paid_sale_count, 2)
        self.assertEqual(plan.groups["+201100000003"].paid_sale_count, 0)  # returned, total 0

    def test_money_reconciles(self):
        plan = self.plan()
        money_rows = [
            d
            for d in plan.decisions
            if d.record.kind in (v.ROW_TRANSACTION, v.ROW_AMOUNT_WITHOUT_CUSTOMER)
        ]
        source = money_totals(money_rows)
        imported = money_totals([d for d in plan.decisions if d.resolution == v.RES_PENDING])
        review = money_totals([d for d in money_rows if d.resolution == v.RES_NEEDS_REVIEW])
        for metric in source:
            self.assertEqual(source[metric], imported[metric] + review[metric])
        self.assertEqual(source["total_amount"], Decimal("4500.00"))  # = the workbook's own SUM

    def test_digest_is_stable_and_sensitive(self):
        a, b = self.plan(), self.plan()
        self.assertEqual(a.digest, b.digest)
        with TempLocal() as folder:
            records = parse_workbook(feb_workbook(folder), country_policy="none")
        self.assertNotEqual(build_plan(records, country_policy="none").digest, a.digest)

    def test_statistics_contain_no_personal_data(self):
        text = repr(statistics(self.plan()))
        for secret in ("Sample Customer", "1000000001", "+2010", "Sample address", "101"):
            self.assertNotIn(secret, text)


class CommandTests(SimpleTestCase):
    def run_command(self, *args):
        out = io.StringIO()
        call_command("import_sales_history", *args, stdout=out)
        return out.getvalue()

    def test_dry_run_writes_nothing_and_prints_aggregates_only(self):
        with TempLocal() as folder:
            feb_workbook(folder)
            with mock.patch.object(services, "execute") as execute:
                output = self.run_command("--source", str(folder), "--country-policy", "EG")
        execute.assert_not_called()
        self.assertIn("Dry run only", output)
        self.assertIn("plan digest:", output)
        for secret in ("Sample Customer", "1000000001", "Sample address"):
            self.assertNotIn(secret, output)

    def test_source_and_review_file_must_stay_in_local(self):
        with tempfile.TemporaryDirectory() as plain, self.assertRaises(CommandError):
            self.run_command("--source", plain, "--country-policy", "EG")
        with TempLocal() as folder:
            feb_workbook(folder)
            with tempfile.TemporaryDirectory() as plain, self.assertRaises(CommandError):
                self.run_command(
                    "--source",
                    str(folder),
                    "--country-policy",
                    "EG",
                    "--review-file",
                    str(Path(plain) / "r.csv"),
                )

    def test_review_file_has_locations_and_reasons_only(self):
        with TempLocal() as folder:
            feb_workbook(folder)
            target = folder / "review.csv"
            self.run_command(
                "--source", str(folder), "--country-policy", "EG", "--review-file", str(target)
            )
            content = target.read_text(encoding="utf-8")
        self.assertIn("phone_missing", content)
        for secret in ("No Phone", "700", "Sample address"):
            self.assertNotIn(secret, content)

    def test_execute_needs_digest_label_and_database_confirmation(self):
        with TempLocal() as folder:
            feb_workbook(folder)
            with mock.patch.object(services, "execute") as execute:
                for extra in ([], ["--plan-digest", "x"], ["--plan-digest", "x", "--label", "l"]):
                    with self.subTest(extra=extra), self.assertRaises(CommandError):
                        self.run_command(
                            "--source", str(folder), "--country-policy", "EG", "--execute", *extra
                        )
        execute.assert_not_called()

    def test_execute_refuses_a_plan_that_changed(self):
        with TempLocal() as folder:
            feb_workbook(folder)
            prepared = services.prepare(folder, country_policy="EG")
        with (
            mock.patch.object(services.ImportBatch.objects, "create") as create,
            self.assertRaises(services.PlanMismatch),
        ):
            services.execute(prepared, label="test", expected_digest="0" * 64)
        create.assert_not_called()


class SchemaAndMigrationTests(SimpleTestCase):
    def test_tables_live_in_schema_sales_history(self):
        models = list(django_apps.get_app_config("sales_history").get_models())
        # 5 import tables + the append-only historical corrections (sales_history.0003).
        self.assertEqual(len(models), 6)
        for model in models:
            self.assertTrue(model._meta.db_table.startswith('sales_history"."'), model.__name__)
            self.assertEqual(model._meta.default_permissions, ())

    def test_migration_creates_schema_first_and_guards_last(self):
        first, last = H1.Migration.operations[0], H1.Migration.operations[-1]
        self.assertEqual(
            first.sql[:2],
            ["CREATE SCHEMA sales_history", "REVOKE ALL ON SCHEMA sales_history FROM PUBLIC"],
        )
        self.assertEqual(first.reverse_sql, ["DROP SCHEMA sales_history RESTRICT"])
        joined = "\n".join(last.sql)
        for table in H1.GUARDED_TABLES:
            self.assertIn(f"BEFORE DELETE ON sales_history.{table}", joined)
            self.assertIn(f"BEFORE TRUNCATE ON sales_history.{table}", joined)
        self.assertIn("REVOKE ALL ON FUNCTION sales_history.tg_forbid_delete() FROM PUBLIC", joined)

    def test_no_grants_or_destructive_statements(self):
        forward = "\n".join(
            s for op in H1.Migration.operations if hasattr(op, "sql") for s in op.sql
        ).upper()
        forward += "\n".join([*C5.OPERATIONS, C5.CONTRACT]).upper()
        for token in (
            "GRANT ",
            "CREATE ROLE",
            "ALTER ROLE",
            "DROP ",
            "TRUNCATE TABLE",
            "DELETE FROM",
            "PUBLIC.",
        ):
            self.assertNotIn(token, forward)

    def test_sales_reference_the_crm_customer_only_one_way(self):
        from apps.sales_history.models import Sale

        self.assertEqual(
            Sale._meta.get_field("customer").related_model._meta.db_table, 'crm"."customer'
        )
        for model in django_apps.get_app_config("crm").get_models():
            for field in model._meta.get_fields():
                if field.is_relation and field.concrete:
                    self.assertNotEqual(field.related_model._meta.app_label, "sales_history")


class CrmHistoricalOperationTests(SimpleTestCase):
    def test_operations_are_engagement_center_only_and_hardened(self):
        for sql in C5.OPERATIONS:
            self.assertIn("PERFORM crm._require_engagement_center()", sql)
            self.assertIn("SECURITY DEFINER SET search_path = pg_catalog, pg_temp", sql)
            self.assertNotIn("EXECUTE format", sql)
        self.assertEqual(
            C5.Migration.operations[0].sql[-1],
            importlib.import_module(
                "apps.crm.migrations.0002_integrity_and_operations"
            ).REVOKE_PUBLIC,
        )

    def test_resolution_follows_b036(self):
        sql = next(s for s in C5.OPERATIONS if "resolve_historical_customer(" in s)
        body = sql.split("$$", 1)[1]
        self.assertIn("PERFORM crm._lock_phone(v_phone)", body)
        self.assertNotIn("UPDATE crm.", body)  # never overwrites an existing customer
        self.assertIn("'historical_import'", body)
        self.assertIn(
            "crm._add_contact(v_customer, 'phone', v_phone, '', true, '', 'historical_import')",
            body,
        )

    def test_purchase_stage_needs_evidence_and_moves_forward_only(self):
        sql = next(s for s in C5.OPERATIONS if "record_historical_purchase(" in s)
        self.assertIn("v_ref !~ '^sales_history:'", sql)
        self.assertIn("<= crm._stage_rank(r.lifecycle_stage)", sql)
        self.assertIn("set_config('crm.lifecycle_evidence', v_ref, true)", sql)
        self.assertIn("set_config('crm.lifecycle_evidence', '', true)", sql)

    def test_website_is_not_granted_historical_operations(self):
        active = "\n".join(
            line for line in ROLE_SQL.splitlines() if not line.lstrip().startswith("--")
        )
        self.assertNotIn("resolve_historical_customer", active)
        self.assertNotIn("record_historical_purchase", active)
        self.assertNotIn("sales_history", active)

    def test_contract_versions(self):
        self.assertEqual(C5.CONTRACT_VERSION, "2.1.0")  # crm.0006 (B040/T028) moved on to 2.2.0
        self.assertEqual(C4.CONTRACT_VERSION, "2.0.0")
        self.assertIn("'2.1.0'", C5.CONTRACT)
        self.assertEqual(C5.Migration.operations[0].reverse_sql[-2], C4.CONTRACT)


class NoLiveSideEffectsTests(SimpleTestCase):
    def test_module_has_no_outbound_integrations(self):
        root = Path(__file__).resolve().parents[1]
        files = [p for p in root.rglob("*.py") if "tests" not in p.parts]
        source = "\n".join(p.read_text(encoding="utf-8") for p in files)
        imports = "\n".join(
            line for line in source.splitlines() if re.match(r"\s*(from|import)\s", line)
        )
        for forbidden in (
            "telephony",
            "notifications",
            "leads",
            "calls",
            "requests",
            "httpx",
            "celery",
            "signals",
        ):
            self.assertNotRegex(imports, rf"\b{re.escape(forbidden)}\b")
        for forbidden in ("send_mail", "on_commit", "post_save", ".delay("):
            self.assertNotIn(forbidden, source)


class CorrectionMigrationTests(SimpleTestCase):
    """sales_history.0003: the corrections table is append-only and nothing else changes."""

    def test_only_creates_the_corrections_table_and_its_guards(self):
        import importlib

        from django.db import migrations

        module = importlib.import_module("apps.sales_history.migrations.0003_sale_correction")
        ops = module.Migration.operations
        self.assertIsInstance(ops[0], migrations.CreateModel)
        self.assertEqual(ops[0].name, "SaleCorrection")
        self.assertEqual(len(ops), 2)
        sql = " ".join(ops[1].sql)
        self.assertIn("BEFORE UPDATE OR DELETE ON sales_history.sale_correction", sql)
        self.assertIn("BEFORE TRUNCATE ON sales_history.sale_correction", sql)
        self.assertNotIn("sales_history.sale ", sql.replace("sales_history.sale_correction", ""))
