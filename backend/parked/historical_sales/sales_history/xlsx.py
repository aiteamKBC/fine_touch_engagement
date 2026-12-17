"""Minimal, read-only .xlsx reader built on the standard library (zipfile + ElementTree).

Why not openpyxl/pandas: they are not project dependencies, and a new dependency needs a TDR and
owner approval (AGENTS.md §2). The historical workbooks only need cell values, so a small reader
is enough. It never writes, never evaluates formulas (it returns the value Excel cached when the
file was saved, plus the formula text), and keeps numbers exact (`Decimal` from the stored text).

Supported: shared strings, inline strings, numbers, booleans, errors, formulas with cached values,
date detection from the cell's number format (built-in and custom), sheet visibility.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
}
_R_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
# Built-in number formats that display dates or times (ECMA-376 §18.8.30).
_BUILTIN_DATE_FORMATS = {14, 15, 16, 17, 18, 19, 20, 21, 22, 45, 46, 47}
_EXCEL_EPOCH = datetime(1899, 12, 30)  # 1900 date system (Excel's leap-year bug included)
_CELL_REF = re.compile(r"^([A-Z]+)(\d+)$")


@dataclass(frozen=True)
class Cell:
    ref: str
    column: int  # 1-based
    kind: str  # "s" string, "n" number, "d" date, "b" bool, "e" error, "empty"
    value: object  # str | Decimal | datetime | bool | None
    raw: str  # the stored text, exactly as in the file
    formula: str | None = None


@dataclass
class Sheet:
    name: str
    state: str  # "visible", "hidden", "veryHidden"
    rows: dict[int, dict[int, Cell]] = field(default_factory=dict)  # row → column → cell
    tables: list[str] = field(default_factory=list)

    @property
    def max_row(self) -> int:
        return max(self.rows, default=0)


MAX_PART_BYTES = 50 * 1024 * 1024  # an uncompressed workbook part larger than this is refused


class UnsafeWorkbook(ValueError):
    """The file is not a plain workbook (DTD/entities, or an oversized part)."""


def _xml(archive: zipfile.ZipFile, part: str) -> ET.Element:
    """Parse one XML part defensively: size-capped (zip bombs) and without any DTD or entity
    declaration (entity-expansion attacks). Spreadsheet parts never need either."""
    if archive.getinfo(part).file_size > MAX_PART_BYTES:
        raise UnsafeWorkbook(f"{part} is larger than {MAX_PART_BYTES} bytes")
    data = archive.read(part)
    if b"<!DOCTYPE" in data or b"<!ENTITY" in data:
        raise UnsafeWorkbook(f"{part} declares a DTD or entities")
    return ET.fromstring(data)  # noqa: S314 -- DTD/entities refused and size capped above


def column_index(letters: str) -> int:
    index = 0
    for char in letters:
        index = index * 26 + (ord(char) - 64)
    return index


def _is_date_format(code: str) -> bool:
    cleaned = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", code.lower())
    return bool(re.search(r"[dmyhs]", cleaned)) and "general" not in cleaned


def _date_styles(archive: zipfile.ZipFile) -> set[int]:
    """Indexes of cell styles (cellXfs) whose number format shows a date or time."""
    if "xl/styles.xml" not in archive.namelist():
        return set()
    root = _xml(archive, "xl/styles.xml")
    custom = {
        int(fmt.get("numFmtId")): fmt.get("formatCode", "")
        for fmt in root.findall("m:numFmts/m:numFmt", NS)
    }
    dates = set()
    for index, xf in enumerate(root.findall("m:cellXfs/m:xf", NS)):
        fmt_id = int(xf.get("numFmtId", "0"))
        if fmt_id in _BUILTIN_DATE_FORMATS or (
            fmt_id in custom and _is_date_format(custom[fmt_id])
        ):
            dates.add(index)
    return dates


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in archive.namelist():
        return []
    root = _xml(archive, "xl/sharedStrings.xml")
    return [
        "".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")) for si in root.findall("m:si", NS)
    ]


def excel_serial_to_datetime(serial: Decimal) -> datetime:
    return _EXCEL_EPOCH + timedelta(days=float(serial))


def _number(raw: str) -> Decimal | None:
    try:
        return Decimal(raw)
    except InvalidOperation:
        return None


def read_workbook(path: Path) -> list[Sheet]:
    """All worksheets of a workbook, with every non-empty cell."""
    with zipfile.ZipFile(path) as archive:
        strings = _shared_strings(archive)
        date_styles = _date_styles(archive)
        workbook = _xml(archive, "xl/workbook.xml")
        rels = _xml(archive, "xl/_rels/workbook.xml.rels")
        targets = {rel.get("Id"): rel.get("Target") for rel in rels.findall("rel:Relationship", NS)}
        sheets = []
        for node in workbook.findall("m:sheets/m:sheet", NS):
            target = targets[node.get(_R_ID)].lstrip("/")
            part = target if target.startswith("xl/") else f"xl/{target}"
            sheet = Sheet(name=node.get("name"), state=node.get("state", "visible"))
            rels_part = part.replace("worksheets/", "worksheets/_rels/") + ".rels"
            if rels_part in archive.namelist():
                sheet_rels = _xml(archive, rels_part)
                sheet.tables = [
                    r.get("Target")
                    for r in sheet_rels.findall("rel:Relationship", NS)
                    if r.get("Type", "").endswith("/table")
                ]
            root = _xml(archive, part)
            for row in root.findall("m:sheetData/m:row", NS):
                for c in row.findall("m:c", NS):
                    cell = _cell(c, strings, date_styles)
                    if cell is not None:
                        number = int(_CELL_REF.match(cell.ref).group(2))
                        sheet.rows.setdefault(number, {})[cell.column] = cell
            sheets.append(sheet)
        return sheets


def _cell(c, strings: list[str], date_styles: set[int]) -> Cell | None:
    ref = c.get("r")
    letters = _CELL_REF.match(ref).group(1)
    kind_attr = c.get("t", "n")
    formula_node = c.find("m:f", NS)
    formula = None if formula_node is None else (formula_node.text or "")
    if formula == "" and formula_node.get("t") == "shared":
        # A cell reusing a shared formula stores no text, only the group index (`si`).
        formula = f"shared:{formula_node.get('si', '')}"
    value_node = c.find("m:v", NS)
    raw = "" if value_node is None or value_node.text is None else value_node.text
    if kind_attr == "inlineStr":
        raw = "".join(t.text or "" for t in c.iter(f"{{{NS['m']}}}t"))
        kind, value = "s", raw
    elif kind_attr == "s":
        kind, value = "s", strings[int(raw)] if raw else ""
        raw = value
    elif kind_attr == "str":  # formula result that is text
        kind, value = "s", raw
    elif kind_attr == "b":
        kind, value = "b", raw == "1"
    elif kind_attr == "e":
        kind, value = "e", raw
    elif raw == "":
        if formula is None:
            return None
        kind, value = "empty", None
    else:
        number = _number(raw)
        if number is not None and int(c.get("s", "0")) in date_styles:
            kind, value = "d", excel_serial_to_datetime(number)
        else:
            kind, value = "n", number
    if kind == "s" and value == "" and formula is None:
        return None
    return Cell(
        ref=ref, column=column_index(letters), kind=kind, value=value, raw=raw, formula=formula
    )
