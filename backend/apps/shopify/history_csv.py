"""Shopify admin CSV exports → the B049 record shapes (one-time historical import of a former
store; owner prompt of 2026-12-30). Pure and offline: reads files only, no Django.

The seven standard exports are recognised by their header row, not their file name: orders,
transactions, customers, products, inventory, abandoned checkouts and discounts. Each parser
returns the same dictionaries as `apps.shopify.parsing` (so `apps.shopify.ingest` writes them
unchanged) plus the evidence the exports carry beyond the API shapes (order tags, discount codes,
shipping method).

Identifiers: orders, customers and abandoned checkouts keep their Shopify IDs. Products, variants,
order lines, transactions, fulfilments, addresses and discounts have no ID in the exports, so they
get a stable *negative* synthetic ID derived from their natural key (a real Shopify ID is always
positive, so the two can never collide). The natural key is kept as the record's source key.

Nothing is invented: a missing value stays empty; payment and delivery evidence is exactly what
the export states (a `Fulfilled at` date is a fulfilment, never a delivery confirmation).
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from apps.shopify import parsing
from apps.shopify import vocabulary as v

csv.field_size_limit(16 * 1024 * 1024)

# Header columns that identify each export (all must be present).
SIGNATURES = {
    "orders": ("Name", "Financial Status", "Fulfillment Status", "Lineitem name", "Id"),
    "transactions": ("Order", "Name", "Kind", "Gateway", "Status", "Amount"),
    "customers": ("Customer ID", "First Name", "Last Name", "Total Spent", "Total Orders"),
    "products": ("Handle", "Title", "Variant Price", "Image Src", "Variant Inventory Tracker"),
    "inventory": ("Handle", "Location", "On hand (current)", "Available (not editable)"),
    "abandoned_checkouts": ("Name", "Email", "Lineitem name", "Id", "Created at"),
    "discounts": ("Name", "Value", "Value Type", "Discount Class", "Times Used In Total"),
}
# Orders and abandoned checkouts share columns; checkouts lack these order-only columns.
ORDER_ONLY = ("Outstanding Balance", "Payment Terms Name")
MAX_FILE_BYTES = 50 * 1024 * 1024
_NON_DIGIT = re.compile(r"\D")


class ExportError(ValueError):
    """A file that is not a usable Shopify export (code only; never personal data)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}{': ' + detail if detail else ''}")
        self.code = code


# --- primitives ---------------------------------------------------------------------------------
def synthetic_id(kind: str, natural_key: str) -> int:
    """A stable negative 62-bit ID for a record the export gives no ID."""
    digest = hashlib.sha256(f"{kind}\x1f{natural_key}".encode()).digest()
    return -(int.from_bytes(digest[:8], "big") & ((1 << 62) - 1)) - 1


def clean(value) -> str:
    """Cell text without the spreadsheet guard apostrophe Shopify prefixes to IDs and phones."""
    text = ("" if value is None else str(value)).strip()
    return text[1:].strip() if text.startswith("'") else text


def shopify_id(value) -> int | None:
    text = clean(value)
    return int(text) if text.isdigit() else None


def money(value) -> Decimal | None:
    text = clean(value)
    if not text:
        return None
    try:
        return Decimal(text).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def integer(value) -> int | None:
    text = clean(value)
    try:
        return int(Decimal(text)) if text else None
    except InvalidOperation:
        return None


def when(value) -> datetime | None:
    """`2024-03-05 14:20:11 +0200` (the export format) → aware datetime."""
    text = clean(value)
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %H:%M %z"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return parsing.when(text)


def yes(value) -> bool:
    return clean(value).lower() in ("yes", "true", "1")


def content_hash(data) -> str:
    """Fingerprint of a parsed record (re-runs with identical content change nothing)."""
    return hashlib.sha256(repr(_canonical(data)).encode()).hexdigest()


def _canonical(value):
    if isinstance(value, dict):
        return tuple(sorted((k, _canonical(x)) for k, x in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_canonical(x) for x in value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


# --- files --------------------------------------------------------------------------------------
@dataclass
class ExportFile:
    kind: str
    name: str
    sha256: str
    size_bytes: int
    rows: list[dict]


def read_rows(raw: bytes) -> tuple[list[str], list[dict]]:
    text = raw.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    header = [h.strip() for h in (reader.fieldnames or [])]
    reader.fieldnames = header
    return header, [dict(r) for r in reader]


def detect_kind(header: list[str]) -> str | None:
    names = set(header)
    matches = [kind for kind, cols in SIGNATURES.items() if set(cols) <= names]
    if "orders" in matches and "abandoned_checkouts" in matches:
        matches.remove("abandoned_checkouts" if set(ORDER_ONLY) <= names else "orders")
    return matches[0] if len(matches) == 1 else None


def load_directory(directory: Path) -> tuple[dict[str, ExportFile], list[dict]]:
    """The exports in `directory` (by header) and the files left out, with the reason."""
    found: dict[str, ExportFile] = {}
    skipped: list[dict] = []
    for path in sorted(p for p in directory.iterdir() if p.is_file()):
        if path.name.startswith(("~$", ".")) or path.suffix.lower() != ".csv":
            skipped.append({"file": path.name, "reason": "not_a_csv_export"})
            continue
        if path.stat().st_size > MAX_FILE_BYTES:
            skipped.append({"file": path.name, "reason": "file_too_large"})
            continue
        raw = path.read_bytes()
        try:
            header, rows = read_rows(raw)
        except UnicodeDecodeError, csv.Error:
            skipped.append({"file": path.name, "reason": "unreadable"})
            continue
        kind = detect_kind(header)
        if kind is None:
            skipped.append({"file": path.name, "reason": "unknown_export"})
            continue
        digest = hashlib.sha256(raw).hexdigest()
        if kind in found:
            reason = "duplicate_copy" if found[kind].sha256 == digest else "second_export_of_kind"
            skipped.append({"file": path.name, "reason": reason, "kind": kind})
            continue
        found[kind] = ExportFile(kind, path.name, digest, len(raw), rows)
    return found, skipped


# --- the parsed export set ------------------------------------------------------------------------
@dataclass
class Record:
    entity: str  # customer | product | order | abandoned_checkout | discount
    source_key: str  # Shopify ID, product handle or discount name (never personal data)
    data: dict
    issues: list[str] = field(default_factory=list)

    @property
    def digest(self) -> str:
        return content_hash(self.data)


@dataclass
class ExportSet:
    files: dict[str, ExportFile]
    skipped: list[dict]
    records: list[Record]
    issues: Counter
    checks: dict  # internal reconciliation of the files (aggregates only)

    def by_entity(self, entity: str) -> list[Record]:
        return [r for r in self.records if r.entity == entity]


def _phone(*values) -> str:
    for value in values:
        text = clean(value)
        if text:
            return text[:40]
    return ""


def phone_digits(value: str) -> str:
    return _NON_DIGIT.sub("", value or "")


# --- customers ----------------------------------------------------------------------------------
def customers(rows: list[dict]) -> list[Record]:
    out = []
    for row in rows:
        cid = shopify_id(row.get("Customer ID"))
        if cid is None:
            continue
        address = {
            "id": synthetic_id("address", f"{cid}:default"),
            "name": " ".join(
                filter(None, [clean(row.get("First Name")), clean(row.get("Last Name"))])
            )[:200],
            "phone": clean(row.get("Default Address Phone"))[:40],
            "address1": clean(row.get("Default Address Address1"))[:300],
            "address2": clean(row.get("Default Address Address2"))[:300],
            "city": clean(row.get("Default Address City"))[:120],
            "province": clean(row.get("Default Address Province Code"))[:120],
            "country_code": clean(row.get("Default Address Country Code"))[:2].upper(),
            "zip": clean(row.get("Default Address Zip"))[:20],
            "is_default": True,
        }
        has_address = any(address[k] for k in ("address1", "address2", "city", "phone", "zip"))
        data = {
            "id": cid,
            "first_name": clean(row.get("First Name"))[:200],
            "last_name": clean(row.get("Last Name"))[:200],
            "email": clean(row.get("Email"))[:254],
            "phone": _phone(row.get("Phone"), row.get("Default Address Phone")),
            "state": "",
            "email_marketing": "subscribed"
            if yes(row.get("Accepts Email Marketing"))
            else "not_subscribed",
            "tags": parsing.tags(clean(row.get("Tags"))),
            "created_at": None,
            "updated_at": None,
            "addresses": [address] if has_address else [],
            # Export aggregates, used only to reconcile the files.
            "_total_spent": money(row.get("Total Spent")),
            "_total_orders": integer(row.get("Total Orders")),
        }
        out.append(Record("customer", str(cid), data))
    return out


# --- products and inventory -------------------------------------------------------------------
def _options(row: dict, names: dict[int, str]) -> dict:
    options = {}
    for i in (1, 2, 3):
        name = clean(row.get(f"Option{i} Name")) or names.get(i, "")
        value = clean(row.get(f"Option{i} Value"))
        if name:
            names[i] = name
        if name and value:
            options[name[:60]] = value[:120]
    return options


def _variant_key(handle: str, options: dict) -> str:
    return handle + "|" + "|".join(f"{k}={options[k]}" for k in sorted(options))


def products(rows: list[dict], inventory_rows: list[dict]) -> tuple[list[Record], list[dict]]:
    """Products with variants and images; inventory levels keyed by the variant's synthetic
    inventory item. Returns (product records, inventory levels)."""
    grouped: dict[str, list[dict]] = defaultdict(list)
    order: list[str] = []
    for row in rows:
        handle = clean(row.get("Handle"))
        if not handle:
            continue
        if handle not in grouped:
            order.append(handle)
        grouped[handle].append(row)
    levels: list[dict] = []
    stock: dict[str, dict] = {}
    for row in inventory_rows:
        handle = clean(row.get("Handle"))
        if not handle:
            continue
        options = {}
        for i in (1, 2, 3):
            name, value = clean(row.get(f"Option{i} Name")), clean(row.get(f"Option{i} Value"))
            if name and value:
                options[name[:60]] = value[:120]
        location = clean(row.get("Location")) or "default"
        stock[_variant_key(handle, options)] = {
            "location": location,
            "available": integer(row.get("Available (not editable)")),
            "on_hand": integer(row.get("On hand (current)")),
        }
    records = []
    for handle in order:
        group = grouped[handle]
        head = next((r for r in group if clean(r.get("Title"))), group[0])
        pid = synthetic_id("product", handle)
        names: dict[int, str] = {}
        variants = []
        media = []
        for position, row in enumerate(group, start=1):
            if clean(row.get("Variant Price")) or clean(row.get("Variant SKU")):
                options = _options(row, names)
                vkey = _variant_key(handle, options)
                vid = synthetic_id("variant", vkey)
                level = stock.get(vkey)
                variants.append(
                    {
                        "id": vid,
                        "title": " / ".join(
                            x for x in options.values() if x.lower() != "default title"
                        )[:500]
                        or "Default Title",
                        "sku": clean(row.get("Variant SKU"))[:255],
                        "price": money(row.get("Variant Price")),
                        "compare_at_price": money(row.get("Variant Compare At Price")),
                        "position": len(variants) + 1,
                        "options": options,
                        "inventory_item_id": vid,
                        "inventory_tracked": clean(row.get("Variant Inventory Tracker")).lower()
                        == "shopify",
                        "inventory_quantity": integer(row.get("Variant Inventory Qty")),
                        "image_id": None,
                    }
                )
                if level is not None:
                    levels.append(
                        {
                            "inventory_item_id": vid,
                            "location_id": synthetic_id("location", level["location"]),
                            "available": level["available"],
                            "on_hand": level["on_hand"],
                            "updated_at": None,
                            "_source_key": vkey,
                        }
                    )
            else:
                _options(row, names)
            src = clean(row.get("Image Src"))
            if src:
                media.append(
                    {
                        "src": src[:1000],
                        "alt": clean(row.get("Image Alt Text"))[:500],
                        "position": integer(row.get("Image Position")) or position,
                    }
                )
        # Positions renumbered 1..n in the export's image order (as the webhook parser does).
        media.sort(key=lambda m: m["position"])
        seen = set()
        unique_media = []
        for m in media:
            if m["src"] in seen:
                continue
            seen.add(m["src"])
            unique_media.append({**m, "position": len(unique_media) + 1})
        data = {
            "id": pid,
            "title": clean(head.get("Title"))[:500],
            "handle": handle[:255],
            "description": parsing.plain_text(head.get("Body (HTML)")),
            "product_type": clean(head.get("Type"))[:255],
            "vendor": clean(head.get("Vendor"))[:255],
            "status": clean(head.get("Status")).lower()[:20],
            "tags": parsing.tags(clean(head.get("Tags"))),
            "created_at": None,
            "updated_at": None,
            "variants": variants,
            "media": unique_media,
        }
        records.append(Record("product", handle, data))
    return records, levels


# --- orders and transactions --------------------------------------------------------------------
def _fulfillment_status(value: str) -> str:
    raw = clean(value).lower()
    return "fulfilled" if raw == "fulfilled" else "partial" if raw == "partial" else ""


def transactions_by_order(rows: list[dict]) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = defaultdict(list)
    seen: Counter = Counter()
    for row in rows:
        oid = shopify_id(row.get("Order"))
        if oid is None:
            continue
        gateway = clean(row.get("Gateway"))[:120]
        natural = "|".join(
            [
                str(oid),
                clean(row.get("Created At")),
                clean(row.get("Kind")).lower(),
                clean(row.get("Status")).lower(),
                clean(row.get("Amount")),
                gateway,
            ]
        )
        seen[natural] += 1
        item = {
            "id": synthetic_id("transaction", f"{natural}#{seen[natural]}"),
            "order_id": oid,
            "kind": clean(row.get("Kind")).lower()[:20],
            "status": clean(row.get("Status")).lower()[:30],
            "gateway": gateway,
            "payment_method": parsing.payment_method([gateway]),
            "amount": money(row.get("Amount")),
            "currency": clean(row.get("Currency")).upper()[:3],
            "processed_at": when(row.get("Created At")),
            "test": False,
            "parent_id": None,
            # Not in the export: never confirmed, so a CSV payment is never gateway-verified.
            "manual_gateway": None,
        }
        item["gateway_verified"] = parsing.gateway_verified(item)
        out[oid].append(item)
    return out


def _match_product(title: str, catalogue: dict[str, tuple[int, int | None]]) -> tuple:
    hit = catalogue.get(title.strip().lower())
    return hit if hit else (None, None)


def product_catalogue(product_records: list[Record]) -> dict[str, tuple[int, int | None]]:
    """Line-item names → (product id, variant id) when the name identifies exactly one."""
    names: dict[str, list[tuple[int, int | None]]] = defaultdict(list)
    for record in product_records:
        p = record.data
        variants = p["variants"]
        title = p["title"].strip().lower()
        if not title:
            continue
        names[title].append((p["id"], variants[0]["id"] if len(variants) == 1 else None))
        for x in variants:
            if x["title"] and x["title"] != "Default Title":
                names[f"{title} - {x['title'].lower()}"].append((p["id"], x["id"]))
    return {k: hits[0] for k, hits in names.items() if len(hits) == 1}


def orders(
    rows: list[dict],
    tx_rows: list[dict],
    catalogue: dict[str, tuple[int, int | None]],
) -> list[Record]:
    by_name: dict[str, list[dict]] = defaultdict(list)
    sequence: list[str] = []
    for row in rows:
        name = clean(row.get("Name"))
        if not name:
            continue
        if name not in by_name:
            sequence.append(name)
        by_name[name].append(row)
    transactions = transactions_by_order(tx_rows)
    out = []
    for name in sequence:
        group = by_name[name]
        head = next((r for r in group if clean(r.get("Financial Status"))), None)
        issues = []
        oid = shopify_id(head.get("Id")) if head else None
        if head is None or oid is None:
            out.append(Record("order", name, {}, [v.EXCLUDE_NO_IDENTIFIER]))
            continue
        lines = []
        line_total = Decimal(0)
        for index, row in enumerate(group, start=1):
            title = clean(row.get("Lineitem name"))[:500]
            qty = integer(row.get("Lineitem quantity")) or 0
            price = money(row.get("Lineitem price"))
            line_total += (price or Decimal(0)) * qty
            product_id, variant_id = _match_product(title, catalogue)
            lines.append(
                {
                    "id": synthetic_id("line", f"{oid}:{index}:{title}"),
                    "product_id": product_id,
                    "variant_id": variant_id,
                    "title": title,
                    "variant_title": "",
                    "sku": clean(row.get("Lineitem sku"))[:255],
                    "quantity": qty,
                    "price": price,
                    "total_discount": money(row.get("Lineitem discount")),
                }
            )
        created = when(head.get("Created at"))
        fulfilled_at = when(head.get("Fulfilled at"))
        fstatus = _fulfillment_status(head.get("Fulfillment Status"))
        gateways = [
            g.strip()[:120] for g in clean(head.get("Payment Method")).split("+") if g.strip()
        ]
        fulfillments = []
        if fstatus and fulfilled_at is not None:
            fulfillments.append(
                {
                    "id": synthetic_id("fulfillment", f"{oid}:1"),
                    "order_id": oid,
                    "status": v.SUCCESS,
                    "shipment_status": "",  # the export has no carrier delivery evidence
                    "tracking_company": "",
                    "tracking_number": "",
                    "created_at": fulfilled_at,
                    "updated_at": fulfilled_at,
                }
            )
        total = money(head.get("Total"))
        tx = transactions.get(oid, [])
        if not tx:
            issues.append("no_transactions")
        data = {
            "id": oid,
            "name": name[:60],
            "customer_id": None,  # resolved against the customers export (link_customers)
            "contact_name": (clean(head.get("Billing Name")) or clean(head.get("Shipping Name")))[
                :200
            ],
            "contact_email": clean(head.get("Email"))[:254],
            "contact_phone": _phone(
                head.get("Phone"), head.get("Billing Phone"), head.get("Shipping Phone")
            ),
            "currency": clean(head.get("Currency")).upper()[:3],
            "presentment_currency": clean(head.get("Currency")).upper()[:3],
            "subtotal_price": money(head.get("Subtotal")),
            "total_line_items_price": line_total.quantize(Decimal("0.01")),
            "total_discounts": money(head.get("Discount Amount")),
            "total_shipping": money(head.get("Shipping")),
            "total_tax": money(head.get("Taxes")),
            "total_price": total,
            "current_total_price": total,
            "financial_status": clean(head.get("Financial Status")).lower()[:30],
            "fulfillment_status": fstatus,
            "payment_method": parsing.payment_method(gateways) if gateways else "",
            "gateway_names": gateways[:10],
            "cancelled_at": when(head.get("Cancelled at")),
            "cancel_reason": "",
            "closed_at": None,
            "processed_at": created,
            "created_at": created,
            "updated_at": None,
            "test": False,
            "source_name": clean(head.get("Source"))[:60],
            "note": clean(head.get("Notes"))[:2000],
            "shipping_city": clean(head.get("Shipping City"))[:120],
            "shipping_province": (
                clean(head.get("Shipping Province Name")) or clean(head.get("Shipping Province"))
            )[:120],
            "shipping_address1": (
                clean(head.get("Shipping Address1")) or clean(head.get("Shipping Street"))
            )[:300],
            "shipping_address2": clean(head.get("Shipping Address2"))[:300],
            "shipping_country": clean(head.get("Shipping Country")).upper()[:2],
            "landing_site": "",
            "referring_site": "",
            "utm_source": "",
            "utm_medium": "",
            "utm_campaign": "",
            "lines": lines,
            "transactions": tx,
            "refunds": [],
            "fulfillments": fulfillments,
            # Export evidence beyond the API shapes (stored on the order by the importer).
            "_tags": parsing.tags(clean(head.get("Tags"))),
            "_discount_codes": [c for c in [clean(head.get("Discount Code"))[:200]] if c],
            "_shipping_method": clean(head.get("Shipping Method"))[:120],
            "_outstanding": money(head.get("Outstanding Balance")),
            "_refunded": money(head.get("Refunded Amount")),
        }
        out.append(Record("order", str(oid), data, issues))
    return out


# --- abandoned checkouts ------------------------------------------------------------------------
def checkouts(rows: list[dict]) -> list[Record]:
    grouped: dict[int, list[dict]] = defaultdict(list)
    for row in rows:
        cid = shopify_id(row.get("Id"))
        if cid is not None:
            grouped[cid].append(row)
    out = []
    for cid, group in grouped.items():
        head = group[0]
        data = {
            "id": cid,
            "customer_id": None,
            "contact_name": (clean(head.get("Billing Name")) or clean(head.get("Shipping Name")))[
                :200
            ],
            "contact_email": clean(head.get("Email"))[:254],
            "contact_phone": _phone(
                head.get("Phone"), head.get("Billing Phone"), head.get("Shipping Phone")
            ),
            "currency": clean(head.get("Currency")).upper()[:3],
            "total_price": money(head.get("Total")),
            "lines": [
                {
                    "title": clean(r.get("Lineitem name"))[:200],
                    "quantity": integer(r.get("Lineitem quantity")) or 0,
                    "price": str(money(r.get("Lineitem price")) or ""),
                }
                for r in group
                if clean(r.get("Lineitem name"))
            ][:50],
            "recovery_url": "",  # not in the export
            "created_at": when(head.get("Created at")),
            "updated_at": None,
            "completed_at": None,
            "_accepts_marketing": yes(head.get("Accepts Marketing")),
        }
        out.append(Record("abandoned_checkout", str(cid), data))
    return out


# --- discounts ----------------------------------------------------------------------------------
def discounts(rows: list[dict]) -> list[Record]:
    out = []
    for row in rows:
        name = clean(row.get("Name"))
        if not name:
            continue
        data = {
            "id": synthetic_id("discount", name),
            "code": name[:255],
            "value": money(row.get("Value")),
            "value_type": clean(row.get("Value Type")).lower()[:30],
            "discount_type": clean(row.get("Type"))[:60],
            "discount_class": clean(row.get("Discount Class")).lower()[:30],
            "minimum_requirement": clean(row.get("Minimum Purchase Requirements"))[:120],
            "customer_selection": clean(row.get("Customer Selection")).lower()[:60],
            "context": clean(row.get("Context")).lower()[:60],
            "combines_with": {
                "order": yes(row.get("Combines with Order Discounts")),
                "product": yes(row.get("Combines with Product Discounts")),
                "shipping": yes(row.get("Combines with Shipping Discounts")),
            },
            "times_used": integer(row.get("Times Used In Total")) or 0,
            "once_per_customer": yes(row.get("Applies Once Per Customer")),
            "usage_limit": integer(row.get("Usage Limit Per Code")),
            "status": clean(row.get("Status")).lower()[:30],
            "starts_at": when(row.get("Start")),
            "ends_at": when(row.get("End")),
        }
        out.append(Record("discount", name, data))
    return out


# --- linking within the export set ----------------------------------------------------------------
def _contact_index(customer_records: list[Record]) -> tuple[dict, dict]:
    by_email: dict[str, set[int]] = defaultdict(set)
    by_phone: dict[str, set[int]] = defaultdict(set)
    for r in customer_records:
        d = r.data
        if d["email"]:
            by_email[d["email"].strip().lower()].add(d["id"])
        for raw in [d["phone"], *(a["phone"] for a in d["addresses"])]:
            digits = phone_digits(raw)[-10:]
            if len(digits) == 10:
                by_phone[digits].add(d["id"])
    return by_email, by_phone


def link_customers(records: list[Record], customer_records: list[Record]) -> Counter:
    """An order or checkout gets the export customer whose email, else phone, identifies exactly
    one customer; otherwise it stays a guest record (resolved by its own contact details)."""
    by_email, by_phone = _contact_index(customer_records)
    outcome: Counter = Counter()
    for r in records:
        d = r.data
        if not d:
            continue
        email = (d.get("contact_email") or "").strip().lower()
        hits = by_email.get(email, set()) if email else set()
        if len(hits) != 1:
            digits = phone_digits(d.get("contact_phone") or "")[-10:]
            hits = by_phone.get(digits, set()) if len(digits) == 10 else set()
        if len(hits) == 1:
            d["customer_id"] = next(iter(hits))
            outcome["linked"] += 1
        else:
            outcome["guest" if not hits else "ambiguous_guest"] += 1
    return outcome


# --- reconciliation of the files themselves -----------------------------------------------------
def _sum(values) -> Decimal:
    return sum((x for x in values if x is not None), Decimal(0)).quantize(Decimal("0.01"))


def file_checks(export: ExportSet) -> dict:
    """Internal consistency of the exports (aggregates only, strings for money)."""
    orders_ = [r.data for r in export.by_entity("order") if r.data]
    custs = [r.data for r in export.by_entity("customer")]
    by_status: dict[str, list] = defaultdict(list)
    for o in orders_:
        by_status[o["financial_status"]].append(o)
    tx = [t for o in orders_ for t in o["transactions"]]
    tx_sum: dict[str, Decimal] = defaultdict(Decimal)
    for t in tx:
        tx_sum[f"{t['kind']}/{t['status']}"] += t["amount"] or Decimal(0)
    paid = by_status.get("paid", [])
    paid_success = _sum(
        t["amount"]
        for o in paid
        for t in o["transactions"]
        if t["kind"] in v.PAYMENT_KINDS and t["status"] == v.SUCCESS
    )
    line_mismatch = sum(
        1
        for o in orders_
        if (o["subtotal_price"] or 0) + (o["total_discounts"] or 0) != o["total_line_items_price"]
    )
    order_names = {o["name"] for o in orders_}
    return {
        "orders": len(orders_),
        "orders_by_financial_status": {k: len(x) for k, x in sorted(by_status.items())},
        "order_total_by_financial_status": {
            k: str(_sum(o["total_price"] for o in x)) for k, x in sorted(by_status.items())
        },
        "order_total": str(_sum(o["total_price"] for o in orders_)),
        "order_subtotal": str(_sum(o["subtotal_price"] for o in orders_)),
        "order_discounts": str(_sum(o["total_discounts"] for o in orders_)),
        "order_shipping": str(_sum(o["total_shipping"] for o in orders_)),
        "order_tax": str(_sum(o["total_tax"] for o in orders_)),
        "order_outstanding": str(_sum(o["_outstanding"] for o in orders_)),
        "order_refunded": str(_sum(o["_refunded"] for o in orders_)),
        "orders_cancelled": sum(1 for o in orders_ if o["cancelled_at"]),
        "orders_by_fulfillment_status": dict(
            sorted(Counter(o["fulfillment_status"] or "unfulfilled" for o in orders_).items())
        ),
        "orders_by_source": dict(sorted(Counter(o["source_name"] for o in orders_).items())),
        "orders_by_payment_method": dict(
            sorted(Counter(o["payment_method"] or "none" for o in orders_).items())
        ),
        "orders_by_year": dict(
            sorted(Counter(str(o["created_at"].year) for o in orders_ if o["created_at"]).items())
        ),
        "first_order_at": min((o["created_at"] for o in orders_ if o["created_at"]), default=None),
        "last_order_at": max((o["created_at"] for o in orders_ if o["created_at"]), default=None),
        "currencies": sorted({o["currency"] for o in orders_}),
        "order_lines": sum(len(o["lines"]) for o in orders_),
        "order_lines_matched_to_product": sum(
            1 for o in orders_ for line in o["lines"] if line["product_id"] is not None
        ),
        "orders_line_sum_mismatch": line_mismatch,
        "orders_without_transactions": sum(1 for o in orders_ if not o["transactions"]),
        "transactions": len(tx),
        "transaction_sum_by_kind_status": {k: str(x) for k, x in sorted(tx_sum.items())},
        "paid_orders_total": str(_sum(o["total_price"] for o in paid)),
        "paid_orders_successful_payments": str(paid_success),
        "paid_orders_outstanding": str(_sum(o["_outstanding"] for o in paid)),
        "paid_reconciles": _sum(o["total_price"] for o in paid)
        == paid_success + _sum(o["_outstanding"] for o in paid),
        "transactions_for_unknown_orders": sum(
            1
            for kind_rows in [export.files.get("transactions")]
            if kind_rows
            for row in kind_rows.rows
            if clean(row.get("Name")) not in order_names
        ),
        "customers": len(custs),
        "customers_with_email": sum(1 for c in custs if c["email"]),
        "customers_with_phone": sum(1 for c in custs if c["phone"]),
        "customers_total_orders": sum(c["_total_orders"] or 0 for c in custs),
        "customers_total_spent": str(_sum(c["_total_spent"] for c in custs)),
        "customers_with_orders": sum(1 for c in custs if (c["_total_orders"] or 0) > 0),
        "products": len(export.by_entity("product")),
        "variants": sum(len(r.data["variants"]) for r in export.by_entity("product")),
        "images": sum(len(r.data["media"]) for r in export.by_entity("product")),
        "products_by_status": dict(
            sorted(Counter(r.data["status"] for r in export.by_entity("product")).items())
        ),
        "abandoned_checkouts": len(export.by_entity("abandoned_checkout")),
        "abandoned_checkout_total": str(
            _sum(r.data["total_price"] for r in export.by_entity("abandoned_checkout"))
        ),
        "discounts": len(export.by_entity("discount")),
        "discount_times_used": sum(r.data["times_used"] for r in export.by_entity("discount")),
        "order_discount_codes": len({c for o in orders_ for c in o["_discount_codes"]}),
    }


def parse(directory: Path) -> ExportSet:
    """Read and parse the exports in `directory` (files only)."""
    files, skipped = load_directory(directory)
    issues: Counter = Counter()
    missing = [k for k in v.HISTORY_FILE_KINDS if k not in files]
    for kind in missing:
        issues[f"missing_file:{kind}"] += 1

    def rows(kind):
        return files[kind].rows if kind in files else []

    product_records, levels = products(rows("products"), rows("inventory"))
    customer_records = customers(rows("customers"))
    order_records = orders(rows("orders"), rows("transactions"), product_catalogue(product_records))
    checkout_records = checkouts(rows("abandoned_checkouts"))
    discount_records = discounts(rows("discounts"))
    link = link_customers(order_records, customer_records)
    link_checkouts = link_customers(checkout_records, customer_records)
    inventory_records = [
        Record("inventory_level", level.pop("_source_key"), level) for level in levels
    ]
    records = [
        *customer_records,
        *product_records,
        *inventory_records,
        *order_records,
        *checkout_records,
        *discount_records,
    ]
    for r in records:
        for issue in r.issues:
            issues[f"{r.entity}:{issue}"] += 1
    unmatched_inventory = len(rows("inventory")) - len(inventory_records)
    if unmatched_inventory:
        issues["inventory:row_without_variant"] += unmatched_inventory
    export = ExportSet(files, skipped, records, issues, {})
    export.checks = file_checks(export)
    export.checks["orders_linked_to_export_customer"] = link.get("linked", 0)
    export.checks["orders_guest"] = link.get("guest", 0) + link.get("ambiguous_guest", 0)
    export.checks["checkouts_linked_to_export_customer"] = link_checkouts.get("linked", 0)
    return export
