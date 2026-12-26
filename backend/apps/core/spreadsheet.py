"""Spreadsheet exports (XLSX and CSV) built on the standard library (2026-12-18).

Why not openpyxl/xlsxwriter: they are not project dependencies, and a new dependency needs a TDR
and owner approval (AGENTS.md §2); the historical import reads workbooks the same way
(`apps.sales_history.xlsx`). The format written here is a small, valid subset of Office Open XML
(ECMA-376) that Excel, LibreOffice and Google Sheets open without repair:

- every sheet is a real **Excel table** (filter and sort buttons on the header row, banded rows)
  with the header row **frozen**; a key/value sheet (summary, filters) is a plain two-column
  table;
- cells are typed: text (inline strings), whole numbers, amounts (two decimals, thousands
  separator), percentages, dates and date-times (true Excel dates, shown in Cairo time) and
  yes/no; amounts keep their exact decimal value;
- Arabic workbooks are right-to-left;
- **no formulas are ever written.** Text that starts with a character a spreadsheet would read
  as a formula (= + - @, tab, carriage return) is stored as text with Excel's quote prefix in the
  XLSX, and prefixed with an apostrophe in the CSV (OWASP "CSV injection").

CSV: UTF-8 with a byte-order mark (Excel opens Arabic correctly), comma separated, CRLF line
ends, one header row, the same typed values (amounts with a dot and two decimals, ISO dates).
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from xml.sax.saxutils import escape

from django.utils import timezone

TEXT = "text"
INTEGER = "integer"
MONEY = "money"
PERCENT = "percent"  # a ratio: 0.25 is shown as 25.0%
DATE = "date"
DATETIME = "datetime"
BOOLEAN = "boolean"
KINDS = (TEXT, INTEGER, MONEY, PERCENT, DATE, DATETIME, BOOLEAN)

# Spreadsheets treat these leading characters as the start of a formula.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
MAX_TEXT = 32_767  # Excel's limit for one cell
_ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_EXCEL_EPOCH = datetime(1899, 12, 30)
_SHEET_NAME_BAD = re.compile(r"[\[\]:*?/\\]")


@dataclass(frozen=True)
class Column:
    key: str
    header: str
    kind: str = TEXT
    width: float | None = None


@dataclass
class Sheet:
    """A table. A row may set `_kinds` ({column key: kind}) to type one cell differently from
    its column (key/value sheets such as a summary mix amounts, counts, dates and text)."""

    name: str
    columns: Sequence[Column]
    rows: Iterable[dict] = field(default_factory=list)


def _kind(row: dict, column: Column) -> str:
    return (row.get("_kinds") or {}).get(column.key, column.kind)


@dataclass(frozen=True)
class Labels:
    """Words the writer itself shows (yes / no), in the workbook's language."""

    yes: str = "Yes"
    no: str = "No"


def is_formula_like(text: str) -> bool:
    return text.startswith(FORMULA_PREFIXES)


def clean_text(value) -> str:
    text = _ILLEGAL_XML.sub("", str(value))
    return text[:MAX_TEXT]


def _decimal(value) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        return Decimal(int(value))
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _local(value: datetime) -> datetime:
    if timezone.is_aware(value):
        value = timezone.localtime(value)  # settings.TIME_ZONE (Africa/Cairo)
    return value.replace(tzinfo=None)


def _parse_temporal(value, kind: str):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value) if kind == DATETIME else date.fromisoformat(value)
        except ValueError:
            return None
    return value


def excel_serial(value) -> Decimal:
    """Days since 1899-12-30 (Excel's 1900 date system), with the time as the fraction."""
    if isinstance(value, datetime):
        delta = _local(value) - _EXCEL_EPOCH
        seconds = delta.days * 86_400 + delta.seconds
        return (Decimal(seconds) / Decimal(86_400)).quantize(Decimal("0.00000001"))
    return Decimal((value - _EXCEL_EPOCH.date()).days)


# --- XLSX ---------------------------------------------------------------------------------------
# Cell formats (cellXfs index): 0 text, 1 header, 2 amount, 3 date, 4 date-time, 5 whole number,
# 6 percentage, 7 text with quote prefix (formula-like text), 8 bold label (key/value sheets).
_XF = {TEXT: 0, MONEY: 2, DATE: 3, DATETIME: 4, INTEGER: 5, PERCENT: 6, BOOLEAN: 0}
_XF_HEADER, _XF_QUOTED, _XF_LABEL = 1, 7, 8

_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
_OOXML = "http://schemas.openxmlformats.org"
_NS_MAIN = f"{_OOXML}/spreadsheetml/2006/main"
_NS_DOC_REL = f"{_OOXML}/officeDocument/2006/relationships"
_NS_PKG_REL = f"{_OOXML}/package/2006/relationships"
_CT = "application/vnd.openxmlformats-officedocument.spreadsheetml"


def _attr(value: str) -> str:
    return escape(value, {'"': "&quot;"})


def _xf(fmt: int = 0, font: int = 0, extra: str = "") -> str:
    return f'<xf numFmtId="{fmt}" fontId="{font}" fillId="0" borderId="0" xfId="0"{extra}/>'


_NUMBER_FORMATS = {164: "#,##0.00", 165: "yyyy-mm-dd", 166: "yyyy-mm-dd hh:mm", 167: "0.0%"}
_FONT = '<sz val="11"/><name val="Calibri"/><family val="2"/>'
_CELL_FORMATS = (
    _xf(),  # 0 text
    _xf(font=1, extra=' applyFont="1"'),  # 1 header
    _xf(164, extra=' applyNumberFormat="1"'),  # 2 amount
    _xf(165, extra=' applyNumberFormat="1"'),  # 3 date
    _xf(166, extra=' applyNumberFormat="1"'),  # 4 date-time
    _xf(3, extra=' applyNumberFormat="1"'),  # 5 whole number (#,##0)
    _xf(167, extra=' applyNumberFormat="1"'),  # 6 percentage
    _xf(extra=' quotePrefix="1"'),  # 7 formula-like text kept as text
    _xf(font=1, extra=' applyFont="1"'),  # 8 bold label
)
_STYLES = (
    f'{_XML}<styleSheet xmlns="{_NS_MAIN}">'
    f'<numFmts count="{len(_NUMBER_FORMATS)}">'
    + "".join(
        f'<numFmt numFmtId="{k}" formatCode="{_attr(v)}"/>' for k, v in _NUMBER_FORMATS.items()
    )
    + f'</numFmts><fonts count="2"><font>{_FONT}</font><font><b/>{_FONT}</font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    f'<cellXfs count="{len(_CELL_FORMATS)}">{"".join(_CELL_FORMATS)}</cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    "</styleSheet>"
)


def _relationships(*items: tuple[str, str, str]) -> str:
    """(id, type URL, target) → a relationships part."""
    body = "".join(
        f'<Relationship Id="{rid}" Type="{kind}" Target="{target}"/>' for rid, kind, target in items
    )
    return f'{_XML}<Relationships xmlns="{_NS_PKG_REL}">{body}</Relationships>'


def _column_letter(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _sheet_name(name: str, used: set[str]) -> str:
    base = _SHEET_NAME_BAD.sub(" ", name).strip().strip("'")[:31] or "Sheet"
    candidate, n = base, 2
    while candidate.lower() in used:
        suffix = f" ({n})"
        candidate = base[: 31 - len(suffix)] + suffix
        n += 1
    used.add(candidate.lower())
    return candidate


def _unique_headers(columns: Sequence[Column]) -> list[str]:
    """Table column names must be unique and non-empty (case-insensitive)."""
    seen: set[str] = set()
    names = []
    for i, column in enumerate(columns):
        name = clean_text(column.header).replace("\n", " ").strip() or f"Column {i + 1}"
        candidate, n = name, 2
        while candidate.lower() in seen:
            candidate = f"{name} ({n})"
            n += 1
        seen.add(candidate.lower())
        names.append(candidate)
    return names


def _text_cell(ref: str, value: str, style: int | None = None) -> str:
    text = clean_text(value)
    if style is None:
        style = _XF_QUOTED if is_formula_like(text) else 0
    attr = f' s="{style}"' if style else ""
    body = f'<is><t xml:space="preserve">{escape(text)}</t></is>'
    return f'<c r="{ref}" t="inlineStr"{attr}>{body}</c>'


def _cell(ref: str, value, kind: str, labels: Labels) -> str:
    if value is None or value == "":
        return ""
    if kind in (INTEGER, MONEY, PERCENT):
        number = _decimal(value)
        if number is None:  # not a number: kept as text rather than lost
            return _text_cell(ref, str(value))
        return f'<c r="{ref}" s="{_XF[kind]}"><v>{format(number, "f")}</v></c>'
    if kind in (DATE, DATETIME):
        moment = _parse_temporal(value, kind)
        if moment is None:
            return _text_cell(ref, str(value))
        if kind == DATE and isinstance(moment, datetime):
            moment = _local(moment).date()
        return f'<c r="{ref}" s="{_XF[kind]}"><v>{format(excel_serial(moment), "f")}</v></c>'
    if kind == BOOLEAN:
        return _text_cell(ref, labels.yes if value else labels.no)
    return _text_cell(ref, value)


def _width(column: Column, header: str) -> float:
    if column.width:
        return column.width
    base = {MONEY: 16, INTEGER: 10, PERCENT: 11, DATE: 12, DATETIME: 17, BOOLEAN: 9}.get(
        column.kind, 22
    )
    return float(min(max(base, len(header) + 4), 60))


def _worksheet(sheet: Sheet, headers: list[str], table_id: int, rtl: bool, labels: Labels):
    columns = sheet.columns
    last_col = _column_letter(len(columns) - 1)
    header_cells = "".join(
        _text_cell(f"{_column_letter(i)}1", h, _XF_HEADER) for i, h in enumerate(headers)
    )
    out = [f'<row r="1">{header_cells}</row>']
    count = 0
    for count, row in enumerate(sheet.rows, start=1):
        r = count + 1
        cells = "".join(
            _cell(f"{_column_letter(i)}{r}", row.get(column.key), _kind(row, column), labels)
            for i, column in enumerate(columns)
        )
        out.append(f'<row r="{r}">{cells}</row>')
    # A table needs at least one data row: an empty one is kept for an empty export.
    last_row = max(count, 1) + 1
    ref = f"A1:{last_col}{last_row}"
    cols = "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{_width(c, headers[i]):.1f}" customWidth="1"/>'
        for i, c in enumerate(columns)
    )
    direction = ' rightToLeft="1"' if rtl else ""
    view = (
        f'<sheetViews><sheetView workbookViewId="0"{direction}>'
        '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
        '<selection pane="bottomLeft" activeCell="A2" sqref="A2"/></sheetView></sheetViews>'
    )
    xml = (
        f'{_XML}<worksheet xmlns="{_NS_MAIN}" xmlns:r="{_NS_DOC_REL}">'
        f'<dimension ref="{ref}"/>{view}'
        f'<sheetFormatPr defaultRowHeight="15"/><cols>{cols}</cols>'
        f"<sheetData>{''.join(out)}</sheetData>"
        '<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/>'
        '<tableParts count="1"><tablePart r:id="rId1"/></tableParts></worksheet>'
    )
    table_columns = "".join(
        f'<tableColumn id="{i + 1}" name="{_attr(h)}"/>' for i, h in enumerate(headers)
    )
    name = f"Table{table_id}"
    table = (
        f'{_XML}<table xmlns="{_NS_MAIN}" id="{table_id}" name="{name}" displayName="{name}" '
        f'ref="{ref}" totalsRowShown="0"><autoFilter ref="{ref}"/>'
        f'<tableColumns count="{len(headers)}">{table_columns}</tableColumns>'
        '<tableStyleInfo name="TableStyleMedium2" showFirstColumn="0" showLastColumn="0" '
        'showRowStripes="1" showColumnStripes="0"/></table>'
    )
    return xml, table, count


def build_xlsx(
    sheets: Sequence[Sheet], *, rtl: bool = False, labels: Labels | None = None, title: str = ""
) -> bytes:
    """A workbook with one Excel table per sheet. Returns the file's bytes."""
    if not sheets:
        raise ValueError("A workbook needs at least one sheet.")
    labels = labels or Labels()
    used: set[str] = set()
    names = [_sheet_name(sheet.name, used) for sheet in sheets]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        overrides = []
        for n, sheet in enumerate(sheets, start=1):
            headers = _unique_headers(sheet.columns)
            xml, table, _ = _worksheet(sheet, headers, n, rtl, labels)
            zf.writestr(f"xl/worksheets/sheet{n}.xml", xml)
            zf.writestr(f"xl/tables/table{n}.xml", table)
            zf.writestr(
                f"xl/worksheets/_rels/sheet{n}.xml.rels",
                _relationships(("rId1", f"{_NS_DOC_REL}/table", f"../tables/table{n}.xml")),
            )
            overrides += [
                (f"/xl/worksheets/sheet{n}.xml", f"{_CT}.worksheet+xml"),
                (f"/xl/tables/table{n}.xml", f"{_CT}.table+xml"),
            ]
        overrides += [
            ("/xl/workbook.xml", f"{_CT}.sheet.main+xml"),
            ("/xl/styles.xml", f"{_CT}.styles+xml"),
            ("/docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml"),
        ]
        parts = "".join(
            f'<Override PartName="{part}" ContentType="{kind}"/>' for part, kind in overrides
        )
        zf.writestr(
            "[Content_Types].xml",
            f'{_XML}<Types xmlns="{_OOXML}/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Default Extension="xml" ContentType="application/xml"/>{parts}</Types>',
        )
        zf.writestr(
            "_rels/.rels",
            _relationships(
                ("rId1", f"{_NS_DOC_REL}/officeDocument", "xl/workbook.xml"),
                ("rId2", f"{_NS_PKG_REL}/metadata/core-properties", "docProps/core.xml"),
            ),
        )
        created = timezone.now().strftime("%Y-%m-%dT%H:%M:%SZ")
        zf.writestr(
            "docProps/core.xml",
            f'{_XML}<cp:coreProperties xmlns:cp="{_OOXML}/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f"<dc:title>{escape(clean_text(title))}</dc:title>"
            "<dc:creator>Fine Touch Engagement Center</dc:creator>"
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{created}</dcterms:created>'
            "</cp:coreProperties>",
        )
        sheet_entries = "".join(
            f'<sheet name="{_attr(name)}" sheetId="{n}" r:id="rId{n}"/>'
            for n, name in enumerate(names, start=1)
        )
        direction = ' rightToLeft="1"' if rtl else ""
        zf.writestr(
            "xl/workbook.xml",
            f'{_XML}<workbook xmlns="{_NS_MAIN}" xmlns:r="{_NS_DOC_REL}">'
            f"<bookViews><workbookView{direction}/></bookViews>"
            f"<sheets>{sheet_entries}</sheets></workbook>",
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            _relationships(
                *(
                    (f"rId{n}", f"{_NS_DOC_REL}/worksheet", f"worksheets/sheet{n}.xml")
                    for n in range(1, len(sheets) + 1)
                ),
                (f"rId{len(sheets) + 1}", f"{_NS_DOC_REL}/styles", "styles.xml"),
            ),
        )
        zf.writestr("xl/styles.xml", _STYLES)
    return buffer.getvalue()


# --- CSV ----------------------------------------------------------------------------------------
def _csv_value(value, kind: str, labels: Labels) -> str:
    if value is None or value == "":
        return ""
    if kind in (INTEGER, MONEY, PERCENT):
        number = _decimal(value)
        if number is None:
            return _safe_text(str(value))
        if kind == MONEY:
            number = number.quantize(Decimal("0.01"))
        return format(number, "f")
    if kind in (DATE, DATETIME):
        moment = _parse_temporal(value, kind)
        if moment is None:
            return _safe_text(str(value))
        if isinstance(moment, datetime):
            local = _local(moment)
            return local.date().isoformat() if kind == DATE else local.strftime("%Y-%m-%d %H:%M")
        return moment.isoformat()
    if kind == BOOLEAN:
        return labels.yes if value else labels.no
    return _safe_text(str(value))


def _safe_text(text: str) -> str:
    text = clean_text(text)
    return "'" + text if is_formula_like(text) else text


def build_csv(sheet: Sheet, *, labels: Labels | None = None) -> bytes:
    """One table as CSV (UTF-8 with BOM, CRLF)."""
    labels = labels or Labels()
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([_safe_text(h) for h in _unique_headers(sheet.columns)])
    for row in sheet.rows:
        writer.writerow([_csv_value(row.get(c.key), _kind(row, c), labels) for c in sheet.columns])
    return ("﻿" + buffer.getvalue()).encode("utf-8")
