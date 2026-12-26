"""Spreadsheet writer (apps.core.spreadsheet): valid workbooks, typed cells, Excel tables with a
frozen header, right-to-left Arabic, and protection against formula injection. Offline; the
workbooks are read back with the project's own reader (apps.sales_history.xlsx)."""

import io
import tempfile
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as ET

from django.test import SimpleTestCase

from apps.core import spreadsheet as sp
from apps.sales_history import xlsx

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
COLUMNS = [
    sp.Column("ref", "Reference"),
    sp.Column("amount", "Amount", sp.MONEY),
    sp.Column("day", "Date", sp.DATE),
    sp.Column("at", "Recorded at", sp.DATETIME),
    sp.Column("n", "Count", sp.INTEGER),
    sp.Column("rate", "Rate", sp.PERCENT),
    sp.Column("flag", "Flag", sp.BOOLEAN),
]
ROWS = [
    {
        "ref": "A-1",
        "amount": Decimal("1234.50"),
        "day": date(2026, 12, 18),
        "at": datetime(2026, 12, 18, 10, 0, tzinfo=UTC),
        "n": 3,
        "rate": Decimal("0.992"),
        "flag": True,
    },
    {"ref": "عميل", "amount": None, "day": "2026-01-02", "at": None, "n": 0, "flag": False},
]


def parse(data):
    return ET.fromstring(data)  # noqa: S314 -- the workbook was written by this test


def read_back(data: bytes):
    folder = tempfile.mkdtemp()
    path = Path(folder) / "book.xlsx"
    path.write_bytes(data)
    return xlsx.read_workbook(path)


def values(sheet):
    return {r: {c: sheet.rows[r][c].value for c in sheet.rows[r]} for r in sorted(sheet.rows)}


class WorkbookStructureTests(SimpleTestCase):
    def setUp(self):
        self.data = sp.build_xlsx(
            [sp.Sheet("Sales", COLUMNS, ROWS), sp.Sheet("Sales", COLUMNS, [])], rtl=True
        )
        self.zip = zipfile.ZipFile(io.BytesIO(self.data))

    def test_every_part_is_well_formed_xml(self):
        for name in self.zip.namelist():
            parse(self.zip.read(name))
        self.assertIn("xl/tables/table1.xml", self.zip.namelist())
        self.assertIn("xl/tables/table2.xml", self.zip.namelist())

    def test_each_sheet_is_an_excel_table_with_filters(self):
        table = parse(self.zip.read("xl/tables/table1.xml"))
        self.assertEqual(table.get("ref"), "A1:G3")
        self.assertEqual(table.find("m:autoFilter", NS).get("ref"), "A1:G3")
        names = [c.get("name") for c in table.find("m:tableColumns", NS)]
        self.assertEqual(names, [c.header for c in COLUMNS])
        # An empty export still has a valid table (header and one empty row).
        empty = parse(self.zip.read("xl/tables/table2.xml"))
        self.assertEqual(empty.get("ref"), "A1:G2")

    def test_header_is_frozen_and_arabic_is_right_to_left(self):
        sheet = parse(self.zip.read("xl/worksheets/sheet1.xml"))
        view = sheet.find("m:sheetViews/m:sheetView", NS)
        self.assertEqual(view.get("rightToLeft"), "1")
        pane = view.find("m:pane", NS)
        self.assertEqual((pane.get("ySplit"), pane.get("state")), ("1", "frozen"))

    def test_sheet_names_are_unique_and_valid(self):
        workbook = parse(self.zip.read("xl/workbook.xml"))
        names = [s.get("name") for s in workbook.find("m:sheets", NS)]
        self.assertEqual(names, ["Sales", "Sales (2)"])
        self.assertEqual(sp._sheet_name("a/b:c*d?" + "x" * 40, set()), "a b c d " + "x" * 23)

    def test_values_read_back_with_their_types(self):
        first = read_back(self.data)[0]
        rows = values(first)
        self.assertEqual(rows[1][1], "Reference")
        self.assertEqual(rows[2][2], Decimal("1234.50"))
        self.assertEqual(rows[2][3], datetime(2026, 12, 18))
        self.assertEqual(rows[2][4], datetime(2026, 12, 18, 12, 0))  # Cairo time (UTC+2)
        self.assertEqual(rows[2][5], Decimal("3"))
        self.assertEqual(rows[2][6], Decimal("0.992"))
        self.assertEqual(rows[2][7], "Yes")
        self.assertEqual(rows[3][1], "عميل")
        self.assertNotIn(2, rows[3])  # no amount: empty, never zero
        self.assertEqual(rows[3][3], datetime(2026, 1, 2))

    def test_duplicate_or_empty_headers_become_unique(self):
        columns = [sp.Column("a", "Name"), sp.Column("b", "name"), sp.Column("c", "")]
        self.assertEqual(sp._unique_headers(columns), ["Name", "name (2)", "Column 3"])

    def test_values_that_are_not_numbers_stay_as_text(self):
        data = sp.build_xlsx([sp.Sheet("S", [sp.Column("n", "N", sp.MONEY)], [{"n": "n/a"}])])
        self.assertEqual(values(read_back(data)[0])[2][1], "n/a")

    def test_illegal_xml_characters_are_removed(self):
        data = sp.build_xlsx([sp.Sheet("S", [sp.Column("t", "T")], [{"t": "a\x00b\x1fc"}])])
        self.assertEqual(values(read_back(data)[0])[2][1], "abc")


class FormulaInjectionTests(SimpleTestCase):
    DANGEROUS = ['=HYPERLINK("x")', "+1+2", "-3+4", "@SUM(1)", "\tx", "\rx"]

    def test_no_formula_is_ever_written(self):
        rows = [{"t": text} for text in self.DANGEROUS]
        data = sp.build_xlsx([sp.Sheet("S", [sp.Column("t", "T")], rows)])
        sheet = zipfile.ZipFile(io.BytesIO(data)).read("xl/worksheets/sheet1.xml").decode()
        self.assertNotIn("<f>", sheet)
        cells = parse(sheet).findall(".//m:c", NS)[1:]
        self.assertTrue(all(c.get("t") == "inlineStr" for c in cells))
        self.assertTrue(all(c.get("s") == "7" for c in cells))  # quote-prefix style

    def test_csv_prefixes_formula_like_text_but_not_numbers(self):
        columns = [sp.Column("t", "T"), sp.Column("n", "N", sp.MONEY)]
        rows = [{"t": "=1+1", "n": Decimal("-5")}, {"t": "safe", "n": 2}]
        text = sp.build_csv(sp.Sheet("S", columns, rows)).decode("utf-8")
        self.assertTrue(text.startswith("﻿T,N\r\n"))
        self.assertIn("'=1+1,-5.00\r\n", text)
        self.assertIn("safe,2.00\r\n", text)

    def test_csv_header_is_protected_too(self):
        text = sp.build_csv(sp.Sheet("S", [sp.Column("t", "=cmd")], [])).decode("utf-8")
        self.assertEqual(text, "﻿'=cmd\r\n")


class CsvTests(SimpleTestCase):
    def test_types_and_cairo_time(self):
        text = sp.build_csv(sp.Sheet("S", COLUMNS, ROWS), labels=sp.Labels("نعم", "لا"))
        lines = text.decode("utf-8").lstrip("﻿").split("\r\n")
        self.assertEqual(lines[1], "A-1,1234.50,2026-12-18,2026-12-18 12:00,3,0.992,نعم")
        self.assertEqual(lines[2], "عميل,,2026-01-02,,0,,لا")

    def test_quotes_and_commas_are_escaped(self):
        text = sp.build_csv(sp.Sheet("S", [sp.Column("t", "T")], [{"t": 'a,"b"'}]))
        self.assertIn('"a,""b"""', text.decode("utf-8"))


class SerialTests(SimpleTestCase):
    def test_excel_serials(self):
        self.assertEqual(sp.excel_serial(date(1900, 3, 1)), Decimal(61))
        self.assertEqual(sp.excel_serial(date(2026, 12, 18)), Decimal(46374))
        noon_cairo = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
        self.assertEqual(sp.excel_serial(noon_cairo), Decimal("46374.50000000"))
