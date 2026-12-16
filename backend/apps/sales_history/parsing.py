"""Parsing and classification of the historical sales workbooks (B037 / T024).

Pure functions: no database. Every worksheet row becomes a `SourceRecord` that keeps the exact
stored text of every cell (provenance) plus the parsed business values and the issues found.
Nothing is discarded: summary rows, blank invoice slots and fragments are classified, not dropped.

Interpretations (documented in Engineering/schema/sales-history.md §3; owner confirmation listed
there where the evidence is not conclusive):
- `net` = `total` − `deduction`: proven by the workbooks' own formula `=D{n}-A{n}` (column A is
  the shipping charge the business deducted; its header varies: blank, "رسوم الشحن", "م.الشحن").
- January uses another layout: column A is the net amount (no formula) and column B is a
  checkbox headed "شحن او عموله" (shipping or commission); it is kept as a flag, never as money.
- Payment-status checkbox TRUE = paid, FALSE = not paid (column "حالة السداد"); text values
  "Paid", "Not-Paid", "مرتجع"/"Returns" (returned) map directly; anything else is `unknown`.
- Phone numbers lost their leading zero (stored as numbers). They become E.164 only through an
  explicit per-batch country policy (`EG`: Egyptian mobiles 0?1[0125]XXXXXXXX → +201…).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from apps.sales_history import vocabulary as v
from apps.sales_history.xlsx import Cell, Sheet, column_index, read_workbook

PARSER_VERSION = "2"  # 2: customer register layout, name tags, multiple phones (2026-12-15)

# Header text (normalised) → canonical field.
HEADER_FIELDS = {
    "الصافي": "net",
    "حالة السداد": "payment_status",
    "الاجمالي": "total",
    "رقم البوليصه": "waybill",
    "تفاصيل التحصيل أو رقم البوليصه": "collection_or_waybill",
    "طريقه الدفع": "payment_method",
    "طريقه الشحن": "shipping_method",
    "اسم العميل": "customer_name",
    "رقم الفاتوره": "invoice_number",
    "التاريخ": "date",
    "رقم التليفون": "phone",
    "العنوان": "address",
    "ملاحظات/الاوردر": "notes",
    "cost": "cost",
    "no.": "sequence",
    "شحن او عموله": "shipping_or_commission_flag",
    "رسوم الشحن": "deduction",
    "م . الشحن": "deduction",
    "م.الشحن": "deduction",
}
IDENTITY_FIELDS = ("invoice_number", "customer_name", "phone")
_NO_INFORMATION = {"payment_status", "shipping_or_commission_flag", "sequence"}

_NET_FORMULA = re.compile(r"^\$?([A-Z]+)\$?\d+\s*-\s*\$?([A-Z]+)\$?\d+$")
_SUM_FORMULA = re.compile(r"(?i)^\s*sum(if)?\(")
_TEXT_DATE = re.compile(r"^\s*(\d{1,2})\s*/\s*(\d{1,2})\s*/\s*(\d{4})\s*$")
_EG_MOBILE = re.compile(r"^0?(1[0125]\d{8})$")


# Register headers (row 2 of each year sheet) → canonical field.
REGISTER_FIELDS = {
    "م": "sequence",
    "السنة": "register_year",
    "اسم العميل": "customer_name",
    "رقم التليفون": "phone",
    "العنوان": "address",
    "التاريخ المضبوط": "date",
    "تفاصيل الأوردر / ملاحظات": "notes",
    "المرجع / الصفحة": "source_reference",
}
_REGISTER_SIGNATURE = {"customer_name", "phone", "date", "source_reference"}
_ISO_DATE_PREFIX = re.compile(r"^\s*(\d{4})\s*/\s*(\d{1,2})\s*/\s*(\d{1,2})")
_CHANNEL_TAG = re.compile(r"(?i)(واتساب|واتس|whats\s*app)")
_REFERENCE_NUMBER = re.compile(r"\(\s*\d+\s*\)")
_PHONE_SEPARATORS = re.compile(r"[/،,;]|\s+و\s+")


def clean_customer_name(name: str) -> str:
    """The name without channel tags ("واتس" = WhatsApp) or bracketed reference numbers such as
    "(431)", with stray separators trimmed. Used to compare names and to name a new customer;
    the text as recorded is always kept separately (snapshot and source row)."""
    text = _REFERENCE_NUMBER.sub(" ", _CHANNEL_TAG.sub(" ", str(name)))
    text = re.sub(r"\s*([/\-])\s*(?=[/\-]|$)", " ", text)
    text = re.sub(r"^[\s/\-]+|[\s/\-]+$", "", text)
    return re.sub(r"\s+", " ", text).strip()


def normalise_text(value: str) -> str:
    """Trim, collapse whitespace, drop Arabic diacritics and tatweel (headers and comparisons)."""
    text = "".join(ch for ch in str(value) if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", text.replace("ـ", "")).strip()


def clean_text(value) -> str:
    """Business text as entered, with only surrounding whitespace removed (no other change)."""
    return "" if value is None else str(value).strip()


@dataclass
class SourceRecord:
    workbook: str
    workbook_sha256: str
    sheet: str
    row_number: int
    layout: str
    kind: str = v.ROW_EMPTY
    raw: dict[str, dict] = field(default_factory=dict)  # column letter → {kind, raw, formula}
    values: dict[str, object] = field(default_factory=dict)  # parsed business values
    issues: list[str] = field(default_factory=list)

    @property
    def reference(self) -> str:
        return f"{self.workbook_sha256[:12]}:{self.sheet}:{self.row_number}"


@dataclass
class SheetLayout:
    name: str
    columns: dict[int, str]  # column index → canonical field
    evidence: list[str]


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _letters(index: int) -> str:
    out = ""
    while index:
        index, rem = divmod(index - 1, 26)
        out = chr(65 + rem) + out
    return out


_COLUMN_TOTAL = re.compile(r"(?i)^\s*sum\(\s*\$?[A-Z]+\$?([12])\s*:")


def footer_start(sheet: Sheet) -> int:
    """First row of the footer: the row holding a column total (a SUM whose range starts at
    row 1 or 2). Rows from there on are totals and summary blocks, never transactions."""
    rows = [
        number
        for number, cells in sheet.rows.items()
        if any(c.formula and _COLUMN_TOTAL.match(c.formula) for c in cells.values())
    ]
    return min(rows, default=sheet.max_row + 1)


def detect_layout(sheet: Sheet) -> SheetLayout:
    header = sheet.rows.get(1, {})
    columns: dict[int, str] = {}
    unmapped: list[int] = []
    for col, cell in header.items():
        key = normalise_text(cell.value).lower() if cell.kind == "s" else ""
        mapped = HEADER_FIELDS.get(key)
        if mapped:
            columns[col] = mapped
        else:
            unmapped.append(col)
    evidence = []
    # The net formula proves which columns are the total and the deduction: =D{n}-A{n}.
    net_col = next((c for c, f in columns.items() if f == "net"), None)
    if net_col is not None:
        for cells in sheet.rows.values():
            cell = cells.get(net_col)
            match = cell is not None and cell.formula and _NET_FORMULA.match(cell.formula)
            if match:
                total_col, deduction_col = (
                    column_index(match.group(1)),
                    column_index(match.group(2)),
                )
                if columns.get(total_col) == "total":
                    columns.setdefault(deduction_col, "deduction")
                    evidence.append(
                        f"net formula {cell.formula!r}: deduction = column {match.group(2)}"
                    )
                break
    for col in unmapped:
        columns.setdefault(col, "unmapped")
    name = v.LAYOUT_NET_FIRST if columns.get(1) == "net" else v.LAYOUT_STANDARD
    return SheetLayout(name=name, columns=columns, evidence=evidence)


def phone_to_e164(raw_cell: Cell | None, policy: str) -> tuple[str, str | None, str | None]:
    """(original text, E.164 or None, issue or None). Original text keeps what the cell holds;
    for numeric cells that is the integer as stored (the lost leading zero cannot be recovered
    from the cell itself and is never invented in the original value)."""
    if raw_cell is None:
        return "", None, "phone_missing"
    if raw_cell.kind == "n":
        number = raw_cell.value
        if number != number.to_integral_value():
            return raw_cell.raw, None, "phone_not_integer"
        original = str(int(number))
    else:
        original = clean_text(raw_cell.value)
    digits = re.sub(
        r"\D", "", original.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789"))
    )
    if not digits:
        return original, None, "phone_invalid"
    if policy == v.COUNTRY_POLICY_EG:
        match = _EG_MOBILE.match(digits)
        if match:
            return original, f"+20{match.group(1)}", None
        if digits.startswith("20") and _EG_MOBILE.match(digits[2:]):
            return original, f"+20{_EG_MOBILE.match(digits[2:]).group(1)}", None
    return original, None, "phone_invalid"


_CENT = Decimal("0.01")
_FLOAT_NOISE = Decimal("0.000001")
_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}


def workbook_period(name: str) -> tuple[int, int] | None:
    """(year, month) from a workbook name such as "APR - 2026.xlsx" or "March-2026.xlsx"."""
    match = re.match(r"^\s*([A-Za-z]+)\s*-\s*(\d{4})", name)
    if not match or match.group(1).lower() not in _MONTHS:
        return None
    return int(match.group(2)), _MONTHS[match.group(1).lower()]


def money(value: Decimal | None) -> tuple[Decimal | None, bool]:
    """(amount, exact). Excel stores binary doubles, so 2349.45 may be saved as
    2349.4500000000007; that storage noise (< 0.000001) is rounded to cents. A value that is
    genuinely finer than a cent is kept unchanged and reported (exact=False)."""
    if value is None:
        return None, True
    cents = value.quantize(_CENT)
    if abs(value - cents) < _FLOAT_NOISE:
        return cents, True
    return value, False


def _decimal(cell: Cell | None) -> Decimal | None:
    if cell is None or cell.kind != "n":
        return None
    return cell.value


def _invoice(cell: Cell | None) -> tuple[str, str | None]:
    """(invoice text as shown, issue). Numbers keep their exact stored digits (12 stays "12",
    12.1 stays "12.1"); text is kept as entered."""
    if cell is None:
        return "", None
    if cell.kind == "n":
        text = cell.raw
        if "E" in text.upper() or text.endswith(".0"):
            text = format(cell.value.normalize(), "f")
        return text, None
    text = clean_text(cell.value)
    if not re.search(r"\d", text):
        return text, "invoice_number_not_numeric"
    return text, None


def _date(cell: Cell | None, period: tuple[int, int] | None) -> tuple[date | None, list[str]]:
    """A real Excel date is taken as stored. A text date ("7/2/2026") is read day/month or
    month/day: the reading that falls in the workbook's own month wins; if both readings are
    possible and neither (or both) match the workbook month, the date is left empty for review
    rather than guessed."""
    if cell is None:
        return None, ["date_missing"]
    issues: list[str] = []
    if cell.kind == "d":
        value = cell.value.date()
        if cell.value.time() != datetime.min.time():
            issues.append("date_has_time")
        # Excel turned "d/m" typed text into m/d when the day was ≤ 12 (seen in January and
        # February: 1/2 … 12/2 stored as 2 January … 2 December, in sheet order). When the stored
        # date is outside the workbook's month and the swapped reading falls inside it, the swap is
        # the evidence-based reading; the stored date is kept alongside (`date_as_recorded`).
        if period and (value.year, value.month) != period and value.day <= 12:
            try:
                swapped = date(value.year, value.day, value.month)
            except ValueError:
                swapped = None
            if swapped and (swapped.year, swapped.month) == period:
                return swapped, [*issues, "date_day_month_swap_corrected"]
    elif cell.kind == "s" and _TEXT_DATE.match(cell.value):
        a, b, year = (int(g) for g in _TEXT_DATE.match(cell.value).groups())
        readings = []
        for day, month, label in ((a, b, "day_month"), (b, a, "month_day")):
            try:
                readings.append((date(year, month, day), label))
            except ValueError:
                continue
        readings = list({d: label for d, label in readings}.items())
        if not readings:
            return None, ["date_invalid"]
        if len(readings) == 1:
            value, label = readings[0]
        else:
            matching = [r for r in readings if period and (r[0].year, r[0].month) == period]
            if len(matching) != 1:
                return None, ["date_ambiguous"]
            value, label = matching[0]
        issues.append(f"date_from_text_{label}")
    else:
        return None, ["date_invalid"]
    if period and (value.year, value.month) != period:
        issues.append("date_outside_workbook_period")
    return value, issues


def _status(cell: Cell | None) -> str:
    if cell is None:
        return v.STATUS_UNKNOWN
    if cell.kind == "b":
        return v.STATUS_PAID if cell.value else v.STATUS_NOT_PAID
    return v.PAYMENT_STATUS_TEXT.get(normalise_text(cell.value).lower(), v.STATUS_UNKNOWN)


def _code(table: dict[str, str], cell: Cell | None) -> str:
    if cell is None or cell.kind != "s":
        return "" if cell is None else v.CODE_OTHER
    return table.get(normalise_text(cell.value).lower(), v.CODE_OTHER)


def parse_workbook(path: Path, *, country_policy: str) -> list[SourceRecord]:
    """Every row of every worksheet as a classified SourceRecord."""
    digest = file_sha256(path)
    records: list[SourceRecord] = []
    for sheet in read_workbook(path):
        register = register_columns(sheet)
        if register is not None or _is_register_summary(sheet):
            records.extend(
                _parse_register_sheet(path.name, digest, sheet, register, country_policy)
            )
            continue
        layout = detect_layout(sheet)
        fields_rows: dict[int, dict[str, Cell]] = {}
        for number, cells in sheet.rows.items():
            fields_rows[number] = {
                layout.columns.get(col, "unmapped"): c for col, c in cells.items()
            }
        footer = footer_start(sheet)
        identity_rows = [
            n
            for n, f in fields_rows.items()
            if 1 < n < footer and any(k in f for k in IDENTITY_FIELDS)
        ]
        # Data area: above the column-total row when the sheet has one (all supplied sheets do);
        # otherwise up to the last row that names a customer, invoice or phone.
        last_identity = footer - 1 if footer <= sheet.max_row else max(identity_rows, default=1)
        for number in sorted(sheet.rows):
            cells = sheet.rows[number]
            record = SourceRecord(
                workbook=path.name,
                workbook_sha256=digest,
                sheet=sheet.name,
                row_number=number,
                layout=layout.name,
                raw={
                    _letters(col): {"kind": c.kind, "raw": c.raw, "formula": c.formula}
                    for col, c in sorted(cells.items())
                },
            )
            _classify(record, fields_rows[number], last_identity, country_policy)
            records.append(record)
    return records


def _meaningful(f: dict[str, Cell]) -> set[str]:
    """Fields carrying information (an unticked checkbox or a zero computed net does not)."""
    present = set()
    for name, cell in f.items():
        if cell.kind == "empty" or (cell.kind == "s" and not clean_text(cell.value)):
            continue
        if cell.kind == "b" and not cell.value:
            continue
        if name == "net" and cell.formula is not None and cell.value in (None, Decimal(0)):
            continue
        present.add(name)
    return present


def _classify(record: SourceRecord, f: dict[str, Cell], last_identity: int, policy: str) -> None:
    if record.row_number == 1:
        record.kind = v.ROW_HEADER
        return
    present = _meaningful(f)
    if record.row_number > last_identity:
        # The footer: column totals and the per-payment-method summary block.
        record.kind = v.ROW_SUMMARY if present else v.ROW_EMPTY
        return
    if any(c.formula and _SUM_FORMULA.match(c.formula) for c in f.values()):
        # A transaction row that also holds a stray total in another column (seen in March):
        # it stays a transaction; the stray formula is kept in `raw` and reported.
        record.issues.append("row_contains_sum_formula")
    if not present or present <= _NO_INFORMATION:
        record.kind = v.ROW_EMPTY  # nothing, or only a ticked box / a running number
        return
    has_identity = bool(present & set(IDENTITY_FIELDS))
    has_amount = bool(present & {"total", "net", "deduction"})
    if not has_identity:
        record.kind = v.ROW_AMOUNT_WITHOUT_CUSTOMER if has_amount else v.ROW_TEXT_FRAGMENT
        _parse_values(record, f, policy)
        return
    if present & {"customer_name", "phone", "date", "total"} or (
        "net" in present and f["net"].formula is None
    ):
        record.kind = v.ROW_TRANSACTION
    else:
        record.kind = v.ROW_BLANK_INVOICE_SLOT  # a pre-numbered invoice line never filled in
    _parse_values(record, f, policy)


def _parse_values(record: SourceRecord, f: dict[str, Cell], policy: str) -> None:
    values = record.values
    issues = record.issues
    invoice, issue = _invoice(f.get("invoice_number"))
    values["invoice_number"] = invoice
    if issue:
        issues.append(issue)
    values["customer_name"] = clean_text(f["customer_name"].value) if "customer_name" in f else ""
    original, e164, issue = phone_to_e164(f.get("phone"), policy)
    values["phone_original"], values["phone_e164"] = original, e164
    if issue:
        issues.append(issue)
    sale_date, date_issues = _date(f.get("date"), workbook_period(record.workbook))
    values["sale_date"] = sale_date
    date_cell = f.get("date")
    values["date_as_recorded"] = (
        date_cell.value.date() if date_cell is not None and date_cell.kind == "d" else None
    )
    values["date_text"] = (
        clean_text(date_cell.value) if date_cell is not None and date_cell.kind == "s" else ""
    )
    issues.extend(date_issues)
    for name in ("address", "notes", "waybill", "collection_or_waybill"):
        cell = f.get(name)
        if cell is None:
            values[name] = ""
        elif cell.kind == "n":
            values[name] = format(cell.value.normalize(), "f")  # identifiers keep every digit
        else:
            values[name] = clean_text(cell.value)
    for name in ("payment_method", "shipping_method"):
        cell = f.get(name)
        values[f"{name}_original"] = (
            "" if cell is None else clean_text(cell.raw if cell.kind == "n" else cell.value)
        )
    values["payment_method_code"] = _code(v.PAYMENT_METHOD_TEXT, f.get("payment_method"))
    values["shipping_method_code"] = _code(v.SHIPPING_METHOD_TEXT, f.get("shipping_method"))
    status_cell = f.get("payment_status")
    values["payment_status_original"] = (
        ""
        if status_cell is None
        else (status_cell.raw if status_cell.kind in ("b", "n") else clean_text(status_cell.value))
    )
    values["payment_status"] = _status(status_cell)
    if values["payment_status"] == v.STATUS_UNKNOWN:
        issues.append("payment_status_unknown")
    for name, source in (
        ("total_amount", "total"),
        ("net_amount", "net"),
        ("deduction_amount", "deduction"),
        ("cost_amount", "cost"),
    ):
        amount, exact = money(_decimal(f.get(source)))
        values[name] = amount
        if not exact:
            issues.append(f"{name}_finer_than_cent")
    total, net, deduction = values["total_amount"], values["net_amount"], values["deduction_amount"]
    values["net_formula"] = f["net"].formula if "net" in f and f["net"].formula else ""
    flag = f.get("shipping_or_commission_flag")
    values["shipping_or_commission_flag"] = None if flag is None or flag.kind != "b" else flag.value
    seq = f.get("sequence")
    values["sequence"] = (
        "" if seq is None else (seq.raw if seq.kind == "n" else clean_text(seq.value))
    )
    if total is None:
        issues.append("total_missing")
    if record.layout == v.LAYOUT_STANDARD and total is not None and net is not None:
        expected = total - (deduction or Decimal(0))
        if net != expected:
            issues.append("net_differs_from_total_minus_deduction")
    for name in ("total_amount", "net_amount", "deduction_amount", "cost_amount"):
        amount = values[name]
        if amount is not None and amount < 0:
            issues.append(f"{name}_negative")
    if not values["customer_name"]:
        issues.append("customer_name_missing")
    if not invoice:
        issues.append("invoice_number_missing")
    elif invoice == "0":
        issues.append("invoice_number_zero")


def dedup_key(record: SourceRecord) -> str:
    """Content fingerprint of a transaction, independent of its file and row: the same sale
    copied into two workbooks (or a re-exported workbook) has the same key."""
    values = record.values
    parts = [
        values.get("invoice_number", ""),
        str(values.get("sale_date") or ""),
        values.get("phone_e164") or values.get("phone_original", ""),
        normalise_text(values.get("customer_name", "")),
        str(values.get("total_amount") if values.get("total_amount") is not None else ""),
        str(values.get("net_amount") if values.get("net_amount") is not None else ""),
        normalise_text(values.get("notes", "")),
    ]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


# --- Customer register layout (B039, 2026-12-15) ------------------------------------------------


def register_columns(sheet: Sheet) -> dict[int, str] | None:
    """Column map of a register year sheet (header in row 2), or None for other layouts."""
    header = sheet.rows.get(2, {})
    columns = {
        col: REGISTER_FIELDS[normalise_text(cell.value)]
        for col, cell in header.items()
        if cell.kind == "s" and normalise_text(cell.value) in REGISTER_FIELDS
    }
    return columns if set(columns.values()) >= _REGISTER_SIGNATURE else None


def _is_register_summary(sheet: Sheet) -> bool:
    header = sheet.rows.get(2, {})
    texts = {normalise_text(c.value) for c in header.values() if c.kind == "s"}
    return {"السنة", "عدد العملاء"} <= texts


def register_phone(cell: Cell | None, policy: str) -> tuple[str, str | None, list[str], list[str]]:
    """(original text, E.164 or None, all valid E.164 numbers found, issues).

    A cell may hold several numbers ("a / b") or annotations ("... (431)"). Exactly one number is
    needed to identify a customer; several numbers are a staff decision (never guessed)."""
    if (
        cell is None
        or cell.kind == "empty"
        or not clean_text(cell.raw if cell.kind == "n" else cell.value)
    ):
        return "", None, [], ["phone_missing"]
    original = clean_text(cell.raw if cell.kind == "n" else cell.value)
    parts = [
        part
        for part in _PHONE_SEPARATORS.split(_REFERENCE_NUMBER.sub(" ", original))
        if re.search(r"[0-9٠-٩۰-۹]", part)
    ]
    found = []
    for part in parts:
        _, e164, _ = phone_to_e164(Cell("", 0, "s", part, part), policy)
        if e164:
            found.append(e164)
    if not parts:
        return original, None, [], ["phone_missing"]
    if len(parts) > 1:
        return original, None, sorted(set(found)), ["multiple_phone_numbers"]
    if not found:
        return original, None, [], ["phone_invalid"]
    issues = ["phone_annotation_removed"] if _REFERENCE_NUMBER.search(original) else []
    return original, found[0], found, issues


def _register_date(cell: Cell | None, sheet_year: int | None) -> tuple[date | None, list[str]]:
    """The register's corrected date ("2019/08/01 (...)": the transcriber's normalised date
    followed by the date as written). Anything else stays empty: never guessed."""
    if cell is None or cell.kind != "s" or not clean_text(cell.value):
        return None, ["date_missing"]
    match = _ISO_DATE_PREFIX.match(cell.value)
    if not match:
        return None, ["date_unclear"]
    try:
        value = date(*(int(g) for g in match.groups()))
    except ValueError:
        return None, ["date_invalid"]
    issues = ["date_from_register_text"]
    if sheet_year and value.year != sheet_year:
        issues.append("date_outside_register_year")
    return value, issues


def _parse_register_sheet(
    workbook: str, digest: str, sheet: Sheet, columns: dict[int, str] | None, policy: str
) -> list[SourceRecord]:
    records = []
    layout = v.LAYOUT_CUSTOMER_REGISTER if columns is not None else v.LAYOUT_REGISTER_SUMMARY
    year_match = re.search(r"(\d{4})", sheet.name)
    sheet_year = int(year_match.group(1)) if year_match else None
    for number in sorted(sheet.rows):
        cells = sheet.rows[number]
        record = SourceRecord(
            workbook=workbook,
            workbook_sha256=digest,
            sheet=sheet.name,
            row_number=number,
            layout=layout,
            raw={
                _letters(col): {"kind": c.kind, "raw": c.raw, "formula": c.formula}
                for col, c in sorted(cells.items())
            },
        )
        records.append(record)
        if number <= 2:
            record.kind = v.ROW_HEADER  # title and column headers
            continue
        present = [c for c in cells.values() if c.kind != "empty" and clean_text(c.raw)]
        if not present:
            record.kind = v.ROW_EMPTY
            continue
        f = {columns.get(col, "unmapped"): c for col, c in cells.items()} if columns else {}
        sequence = f.get("sequence")
        if columns is None or sequence is None or sequence.kind != "n":
            record.kind = v.ROW_SUMMARY  # summary sheet, or the count row under the list
            continue
        _parse_register_values(record, f, sheet_year, policy)
    return records


def _register_text(f: dict[str, Cell], name: str) -> str:
    cell = f.get(name)
    if cell is None or cell.kind == "empty":
        return ""
    return clean_text(cell.raw if cell.kind == "n" else cell.value)


def _parse_register_values(
    record: SourceRecord, f: dict[str, Cell], sheet_year: int | None, policy: str
) -> None:
    values, issues = record.values, record.issues
    text = {
        name: _register_text(f, name)
        for name in ("customer_name", "address", "notes", "source_reference", "register_year")
    }
    original, e164, candidates, phone_issues = register_phone(f.get("phone"), policy)
    if text["customer_name"] or original:
        record.kind = v.ROW_TRANSACTION
    else:
        record.kind = v.ROW_TEXT_FRAGMENT if (text["notes"] or text["address"]) else v.ROW_EMPTY
    sale_date, date_issues = _register_date(f.get("date"), sheet_year)
    values.update(
        invoice_number="",
        customer_name=text["customer_name"],
        phone_original=original,
        phone_e164=e164,
        phone_candidates=candidates,
        sale_date=sale_date,
        date_as_recorded=None,
        date_text=_register_text(f, "date"),
        address=text["address"],
        notes=text["notes"],
        waybill="",
        collection_or_waybill="",
        source_reference=text["source_reference"],
        register_year=text["register_year"],
        payment_method_original="",
        shipping_method_original="",
        payment_method_code="",
        shipping_method_code="",
        payment_status_original="",
        payment_status=v.STATUS_UNKNOWN,
        total_amount=None,
        net_amount=None,
        deduction_amount=None,
        cost_amount=None,
        net_formula="",
        shipping_or_commission_flag=None,
        sequence=_register_text(f, "sequence"),
    )
    issues.extend(phone_issues)
    issues.extend(date_issues)
    # The register has no money columns: amounts stay empty (never zero) and payment unknown.
    issues.extend(["no_financial_values_in_source", "payment_status_unknown"])
    issues.append("invoice_number_not_in_source")
    if not text["customer_name"]:
        issues.append("customer_name_missing")
    elif not clean_customer_name(text["customer_name"]):
        issues.append("customer_name_missing_after_tags")
    elif clean_customer_name(text["customer_name"]) != text["customer_name"]:
        issues.append("customer_name_tags_removed")
