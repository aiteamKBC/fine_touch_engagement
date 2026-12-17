"""Customer-register layout, discovery and B039 planning rules: offline (no database).

Synthetic data only: names are "Sample …", numbers are fictitious 10xxxxxxxx mobiles.
"""

import tempfile
from datetime import date
from decimal import Decimal
from pathlib import Path

from django.test import SimpleTestCase

from apps.sales_history import services
from apps.sales_history import vocabulary as v
from apps.sales_history.parsing import (
    clean_customer_name,
    parse_workbook,
    register_phone,
)
from apps.sales_history.planning import build_plan, money_totals, names_compatible, statistics
from apps.sales_history.tests.workbooks import STANDARD_HEADER, build_workbook, sale_row
from apps.sales_history.xlsx import Cell

REGISTER_HEADER = [
    ("s", "م"),
    ("s", "السنة"),
    ("s", "اسم العميل"),
    ("s", "رقم التليفون"),
    ("s", "العنوان"),
    ("s", "التاريخ المضبوط"),
    ("s", "تفاصيل الأوردر / ملاحظات"),
    ("s", "المرجع / الصفحة"),
]


def register_row(seq, name, phone, when="2019/08/01 (8/1)", notes="Sample set", year="2019"):
    return [
        ("n", str(seq)),
        ("s", year),
        ("s", name) if name else None,
        ("s", phone) if phone else None,
        ("s", "Sample address"),
        ("s", when) if when else None,
        ("s", notes),
        ("s", "Batch 1 - Img 1"),
    ]


def text_cell(value):
    return Cell("D3", 4, "s", value, value)


class RegisterParsingTests(SimpleTestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="ftec-register-")) / ".local"
        self.dir.mkdir()
        rows = [
            [("s", "Register 2019")],
            REGISTER_HEADER,
            register_row(1, "Sample One", "01000000001"),
            register_row(2, "واتس / Sample Two", "01000000002 (431)"),
            register_row(3, "Sample Three", "01000000003 / 01100000003"),
            register_row(4, "Sample Four", "0100000004"),  # nine digits after 0: invalid
            register_row(5, "Sample Five", "غير مدون", when="غير واضح"),
            register_row(6, "واتس (425)", "01000000006"),
            [("s", "Total"), ("f", "COUNTA(C3:C8)", "6")],
        ]
        self.path = build_workbook(self.dir / "register.xlsx", rows, sheet_name="سنة 2019")
        self.records = parse_workbook(self.path, country_policy=v.COUNTRY_POLICY_EG)
        self.by_row = {r.row_number: r for r in self.records}

    def test_rows_are_classified(self):
        kinds = [self.by_row[n].kind for n in sorted(self.by_row)]
        self.assertEqual(kinds[:2], [v.ROW_HEADER, v.ROW_HEADER])
        self.assertEqual(set(kinds[2:8]), {v.ROW_TRANSACTION})
        self.assertEqual(self.by_row[9].kind, v.ROW_SUMMARY)
        self.assertTrue(all(r.layout == v.LAYOUT_CUSTOMER_REGISTER for r in self.records))

    def test_phone_numbers(self):
        self.assertEqual(self.by_row[3].values["phone_e164"], "+201000000001")
        two = self.by_row[4]
        self.assertEqual(two.values["phone_e164"], "+201000000002")
        self.assertIn("phone_annotation_removed", two.issues)
        self.assertEqual(two.values["phone_original"], "01000000002 (431)")  # kept as recorded
        three = self.by_row[5]
        self.assertIsNone(three.values["phone_e164"])
        self.assertIn("multiple_phone_numbers", three.issues)
        self.assertEqual(three.values["phone_candidates"], ["+201000000003", "+201100000003"])
        self.assertIn("phone_invalid", self.by_row[6].issues)
        self.assertIn("phone_missing", self.by_row[7].issues)

    def test_dates_are_taken_from_the_corrected_text_or_left_empty(self):
        self.assertEqual(self.by_row[3].values["sale_date"], date(2019, 8, 1))
        self.assertIn("date_from_register_text", self.by_row[3].issues)
        self.assertIsNone(self.by_row[7].values["sale_date"])
        self.assertIn("date_unclear", self.by_row[7].issues)

    def test_no_money_is_invented(self):
        values = self.by_row[3].values
        for name in ("total_amount", "net_amount", "deduction_amount", "cost_amount"):
            self.assertIsNone(values[name])
        self.assertEqual(values["payment_status"], v.STATUS_UNKNOWN)
        self.assertEqual(values["invoice_number"], "")
        self.assertIn("no_financial_values_in_source", self.by_row[3].issues)
        totals = money_totals(build_plan(self.records, country_policy="EG").decisions)
        self.assertEqual(set(totals.values()), {Decimal("0.00")})

    def test_plan_reasons(self):
        plan = build_plan(self.records, country_policy=v.COUNTRY_POLICY_EG)
        reasons = {d.record.row_number: (d.resolution, d.reason) for d in plan.decisions}
        self.assertEqual(reasons[3], (v.RES_PENDING, ""))
        self.assertEqual(reasons[4], (v.RES_PENDING, ""))
        self.assertEqual(reasons[5], (v.RES_NEEDS_REVIEW, v.REVIEW_MULTIPLE_PHONES))
        self.assertEqual(reasons[6], (v.RES_NEEDS_REVIEW, v.REVIEW_PHONE_INVALID))
        self.assertEqual(reasons[7], (v.RES_NEEDS_REVIEW, v.REVIEW_PHONE_MISSING))
        # A name made only of tags is not a name: the customer is not created automatically.
        self.assertEqual(reasons[8], (v.RES_NEEDS_REVIEW, v.REVIEW_NAME_MISSING))
        self.assertEqual(plan.groups["+201000000002"].creation_name, "Sample Two")
        self.assertEqual(statistics(plan)["rows_total"], len(self.records))


class NameAndPhoneRuleTests(SimpleTestCase):
    def test_clean_customer_name(self):
        self.assertEqual(clean_customer_name("واتس / Sample Name"), "Sample Name")
        self.assertEqual(clean_customer_name("Sample Name / واتس (422)"), "Sample Name")
        self.assertEqual(clean_customer_name("واتس (421)"), "")
        self.assertEqual(clean_customer_name("Sample A / Sample B"), "Sample A / Sample B")

    def test_tags_do_not_create_name_conflicts(self):
        self.assertTrue(names_compatible(["واتس / Sample Name", "Sample Name"]))
        self.assertFalse(names_compatible(["Sample Name", "Other Person"]))

    def test_register_phone_variants(self):
        self.assertEqual(register_phone(None, "EG")[3], ["phone_missing"])
        self.assertEqual(register_phone(text_cell("201000000009"), "EG")[1], "+201000000009")
        self.assertEqual(register_phone(text_cell("1000000009"), "none")[3], ["phone_invalid"])


class CrossLayoutTests(SimpleTestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="ftec-cross-")) / ".local"
        self.dir.mkdir()
        build_workbook(
            self.dir / "register.xlsx",
            [[("s", "Register")], REGISTER_HEADER, register_row(1, "Sample One", "01000000001")],
            sheet_name="سنة 2019",
        )
        build_workbook(
            self.dir / "APR - 2026.xlsx",
            [STANDARD_HEADER, sale_row(name="Sample One", phone="1000000001", serial="46113")],
        )

    def test_same_number_across_layouts_is_one_customer_with_two_sales(self):
        prepared = services.prepare(self.dir, country_policy=v.COUNTRY_POLICY_EG)
        group = prepared.plan.groups["+201000000001"]
        self.assertEqual(len(group.importable), 2)
        self.assertEqual(
            {d.record.layout for d in group.importable},
            {v.LAYOUT_CUSTOMER_REGISTER, v.LAYOUT_STANDARD},
        )
        self.assertFalse(group.conflict)


class DiscoveryTests(SimpleTestCase):
    def test_recursive_discovery_excludes_copies_locks_and_other_files(self):
        root = Path(tempfile.mkdtemp(prefix="ftec-discover-")) / ".local"
        (root / "sub").mkdir(parents=True)
        first = build_workbook(root / "APR - 2026.xlsx", [STANDARD_HEADER, sale_row()])
        (root / "sub" / "APR copy.xlsx").write_bytes(first.read_bytes())
        (root / "~$APR - 2026.xlsx").write_bytes(b"lock")
        (root / "notes.txt").write_text("x", encoding="utf-8")
        build_workbook(root / "sub" / "MAY - 2026.xlsx", [STANDARD_HEADER, sale_row(invoice="7")])
        chosen, excluded = services.discover(root)
        self.assertEqual([p.name for p in chosen], ["APR - 2026.xlsx", "MAY - 2026.xlsx"])
        reasons = {e["file"].replace("\\", "/"): e["reason"] for e in excluded}
        self.assertEqual(reasons["sub/APR copy.xlsx"], "duplicate_copy")
        self.assertEqual(reasons["~$APR - 2026.xlsx"], "temporary_or_hidden")
        self.assertEqual(reasons["notes.txt"], "not_an_xlsx_workbook")
