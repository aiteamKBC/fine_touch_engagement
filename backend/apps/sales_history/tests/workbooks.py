# ruff: noqa: E501  -- literal OOXML fragments read better unwrapped.
"""Synthetic .xlsx builder for tests (fictional data only; never the real workbooks).

Cells: ("s", text) inline string · ("n", "123.5") number · ("d", serial) date-formatted number ·
("b", "1") boolean · ("f", formula, cached) formula with a cached numeric value · None (empty).
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

STANDARD_HEADER = [
    ("s", " "),
    ("s", "الصافي"),
    ("s", "حالة السداد"),
    ("s", "الاجمالي "),
    ("s", " رقم البوليصه "),
    ("s", "طريقه الدفع"),
    ("s", "طريقه الشحن "),
    ("s", "اسم العميل"),
    ("s", "رقم الفاتوره "),
    ("s", "التاريخ"),
    ("s", "رقم التليفون "),
    ("s", "العنوان "),
    ("s", "ملاحظات/الاوردر"),
    ("s", "Cost"),
    ("s", "NO."),
]


def _col(index: int) -> str:
    out = ""
    while index:
        index, rem = divmod(index - 1, 26)
        out = chr(65 + rem) + out
    return out


def _cell(ref: str, spec) -> str:
    kind = spec[0]
    if kind == "s":
        return (
            f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(spec[1])}</t></is></c>'
        )
    if kind == "n":
        return f'<c r="{ref}"><v>{spec[1]}</v></c>'
    if kind == "d":
        return f'<c r="{ref}" s="1"><v>{spec[1]}</v></c>'
    if kind == "b":
        return f'<c r="{ref}" t="b"><v>{spec[1]}</v></c>'
    if kind == "fs":  # a cell reusing shared formula group spec[1] (no formula text)
        return f'<c r="{ref}"><f t="shared" si="{spec[1]}"/><v>{spec[2]}</v></c>'
    if kind == "f":
        return f'<c r="{ref}"><f>{escape(spec[1])}</f><v>{spec[2]}</v></c>'
    raise ValueError(kind)


def build_workbook(
    path: Path, rows: list[list], *, sheet_name: str = "SALES", hidden: bool = False
) -> Path:
    body = []
    for r, row in enumerate(rows, start=1):
        cells = "".join(_cell(f"{_col(c)}{r}", spec) for c, spec in enumerate(row, start=1) if spec)
        body.append(f'<row r="{r}">{cells}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel_ns = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    state = ' state="hidden"' if hidden else ""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(
            "xl/workbook.xml",
            f'<workbook {ns} {rel_ns}><sheets><sheet name="{escape(sheet_name)}" sheetId="1"{state} r:id="rId1"/></sheets></workbook>',
        )
        z.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>",
        )
        z.writestr(
            "xl/styles.xml",
            f'<styleSheet {ns}><cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>',
        )
        z.writestr(
            "xl/worksheets/sheet1.xml",
            f"<worksheet {ns}><sheetData>{''.join(body)}</sheetData></worksheet>",
        )
    return path


def sale_row(
    *,
    invoice="101",
    name="Sample Customer",
    phone="1000000001",
    serial="46054",
    total="1000",
    deduction=None,
    status=("b", "1"),
    method="Cash",
    shipping="شحن خاص",
    row=2,
    notes="Sample set",
):
    """A standard-layout sale row; net is the workbook formula D-A with its cached value."""
    net = str(float(total) - float(deduction or 0)) if total is not None else "0"
    return [
        ("n", deduction) if deduction else None,
        ("f", f"D{row}-A{row}", net),
        status,
        ("n", total) if total is not None else None,
        None,
        ("s", method) if method else None,
        ("s", shipping) if shipping else None,
        ("s", name) if name else None,
        ("n", invoice) if invoice else None,
        ("d", serial) if serial else None,
        ("n", phone) if phone else None,
        ("s", "Sample address"),
        ("s", notes),
        None,
        ("n", str(row - 1)),
    ]
