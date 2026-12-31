# ruff: noqa: S608
"""Line validation, catalogue price snapshots and totals (B041 §6; BD-5 default).

Rules (the backend is authoritative):
- A product line names a catalogue product (`product_key` of unified.channel_product) and,
  optionally, one of its variants. The title, SKU, master product and catalogue unit price are
  read from the catalogue at that moment and stored on the line: later catalogue changes never
  change the document. A product removed at its source cannot be added.
- A custom line (made-to-order or a service) has a title and an agreed price and no catalogue
  price. Custom lines need `orders.override_price` (their price is not a catalogue price).
- The agreed unit price defaults to the catalogue price. A different agreed price, or a product
  without a catalogue price (price on request), needs `orders.override_price`.
- Any line or document discount needs `orders.apply_discount`.
- Discount ceiling (BD-5, owner prompt "Final Release Closure", 2026-12-27): nobody has unlimited
  discount authority. Line and document discounts, plus agreed prices below the catalogue price
  (a hidden discount), may together remove at most FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT of the
  document's list value (catalogue price where it is higher than the agreed price). The default
  is 0: no reduction at all until the owner approves a figure. A higher agreed price, a custom
  line or a price on request is not a reduction (no catalogue price to compare with).
- The website stock is shown for information only and never reserved or deducted (BD-4).
- Totals: subtotal = Σ unit price × quantity; discount total = Σ line discounts + document
  discount; total = subtotal − discount total + delivery charge (also a database CHECK).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import connection

from apps.core.errors import DomainError
from apps.orders import permissions as p
from apps.orders import vocabulary as v

CENT = Decimal("0.01")


def discount_limit() -> int:
    """Approved discount ceiling in percent of the list value (0 = no reduction allowed)."""
    return int(getattr(settings, "FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT", 0))


@dataclass
class PricedLines:
    lines: list[dict]
    subtotal: Decimal
    discount_total: Decimal
    delivery_charge: Decimal
    total: Decimal
    price_overridden: bool
    discounted: bool


def money(value, *, field: str, errors: dict, allow_zero: bool = True) -> Decimal | None:
    if value is None or value == "":
        return Decimal(0)
    try:
        amount = Decimal(str(value))
    except InvalidOperation, ValueError:
        errors[field] = ["invalid_amount"]
        return None
    if not amount.is_finite() or amount < 0 or (amount == 0 and not allow_zero):
        errors[field] = ["invalid_amount"]
        return None
    if amount > v.MAX_AMOUNT or amount != amount.quantize(CENT):
        errors[field] = ["invalid_amount"]
        return None
    return amount.quantize(CENT)


def _product(product_key: str) -> dict | None:
    with connection.cursor() as cur:
        cur.execute(
            """SELECT p.product_key, p.name_ar, p.name_en, p.product_code, p.price_min, p.price_max,
                      p.price_on_request, p.master_product_id, p.removed_at_source, p.status,
                      p.variants
                 FROM unified.channel_product p WHERE p.product_key = %s""",
            [product_key],
        )
        row = cur.fetchone()
    if row is None:
        return None
    keys = [
        "product_key",
        "name_ar",
        "name_en",
        "product_code",
        "price_min",
        "price_max",
        "price_on_request",
        "master_product_id",
        "removed_at_source",
        "status",
        "variants",
    ]
    return dict(zip(keys, row, strict=True))


def _variant(variant_key: str, product_key: str) -> dict | None:
    with connection.cursor() as cur:
        cur.execute(
            """SELECT x.variant_key, x.sku, x.price, x.master_product_id, x.removed_at_source,
                      x.options
                 FROM unified.channel_variant x WHERE x.variant_key = %s AND x.product_key = %s""",
            [variant_key, product_key],
        )
        row = cur.fetchone()
    if row is None:
        return None
    return dict(
        zip(
            ["variant_key", "sku", "price", "master_product_id", "removed_at_source", "options"],
            row,
            strict=True,
        )
    )


def catalogue_snapshot(product_key: str, variant_key: str = "") -> dict | None:
    """The catalogue values a line keeps, or None when the product (or variant) is unknown or
    removed at its source."""
    product = _product(product_key)
    if product is None or product["removed_at_source"] is not None:
        return None
    price = None
    sku = product["product_code"] or ""
    master = product["master_product_id"]
    title_suffix = ""
    if variant_key:
        variant = _variant(variant_key, product_key)
        if variant is None or variant["removed_at_source"] is not None:
            return None
        price = variant["price"]
        sku = variant["sku"] or sku
        master = variant["master_product_id"] or master
        options = variant["options"] or {}
        if isinstance(options, dict):
            label = options.get("name_ar") or options.get("name_en") or options.get("finish")
            if not label:
                label = " / ".join(str(x) for x in options.values() if isinstance(x, (str, int)))
            title_suffix = f" — {label}" if label else ""
    elif not product["price_on_request"] and product["price_min"] == product["price_max"]:
        price = product["price_min"]
    title = (product["name_ar"] or product["name_en"] or product_key) + title_suffix
    return {
        "title": title[: v.TITLE_MAX],
        "title_en": ((product["name_en"] or "") + title_suffix)[: v.TITLE_MAX]
        if product["name_en"]
        else "",
        "sku": (sku or "")[:100],
        "master_product_id": master,
        "catalogue_unit_price": None if price is None else Decimal(str(price)).quantize(CENT),
    }


def price_lines(
    raw_lines: list[dict],
    *,
    user,
    document_discount=None,
    delivery_charge=None,
    snapshot=catalogue_snapshot,
    saved: list[dict | None] | None = None,
) -> PricedLines:
    """Validate the submitted lines, take the catalogue snapshots and compute the totals.

    `saved` (editing only, never from the request body) is aligned with `raw_lines`: for a line
    that is an existing line of the document with its agreed price kept, the snapshot stored when
    it was added (title, SKU, master product, catalogue price). That line keeps its saved snapshot
    instead of today's catalogue values, even if the product was later removed at its source
    (CORE-06: an edit never changes the price of an unchanged item)."""
    errors: dict[str, list[str]] = {}
    if not raw_lines:
        raise DomainError(code="invalid_lines", fields={"lines": ["required"]})
    if len(raw_lines) > v.MAX_LINES:
        raise DomainError(code="invalid_lines", fields={"lines": ["too_many"]})
    lines: list[dict] = []
    overridden = discounted = False
    below_catalogue = Decimal(0)  # agreed prices under the catalogue price (hidden discount)
    for index, raw in enumerate(raw_lines, start=1):
        prefix = f"lines.{index - 1}"
        quantity = raw.get("quantity")
        if (
            not isinstance(quantity, int)
            or isinstance(quantity, bool)
            or not 1 <= quantity <= v.MAX_QUANTITY
        ):
            errors[f"{prefix}.quantity"] = ["invalid_quantity"]
            continue
        product_key = (raw.get("product_key") or "").strip()
        variant_key = (raw.get("variant_key") or "").strip()
        description = (raw.get("description") or "").strip()[: v.SHORT_TEXT_MAX]
        if product_key:
            kept = saved[index - 1] if saved and index - 1 < len(saved) else None
            snap = kept or snapshot(product_key, variant_key)
            if snap is None:
                errors[f"{prefix}.product_key"] = ["product_not_available"]
                continue
            catalogue_price = snap["catalogue_unit_price"]
            line = {
                "product_key": product_key,
                "variant_key": variant_key,
                "master_product_id": snap["master_product_id"],
                "is_custom": False,
                "title": snap["title"],
                "title_en": snap["title_en"],
                "sku": snap["sku"],
                "catalogue_unit_price": catalogue_price,
            }
        else:
            title = (raw.get("title") or "").strip()
            if not title:
                errors[f"{prefix}.title"] = ["required"]
                continue
            if len(title) > v.TITLE_MAX:
                errors[f"{prefix}.title"] = ["too_long"]
                continue
            catalogue_price = None
            line = {
                "product_key": "",
                "variant_key": "",
                "master_product_id": None,
                "is_custom": True,
                "title": title,
                "title_en": "",
                "sku": "",
                "catalogue_unit_price": None,
            }
        submitted = raw.get("unit_price")
        if submitted is None or submitted == "":
            if catalogue_price is None:
                errors[f"{prefix}.unit_price"] = ["price_required"]
                continue
            unit_price = catalogue_price
        else:
            unit_price = money(submitted, field=f"{prefix}.unit_price", errors=errors)
            if unit_price is None:
                continue
        if catalogue_price is None or unit_price != catalogue_price:
            overridden = True
        if catalogue_price is not None and unit_price < catalogue_price:
            below_catalogue += (catalogue_price - unit_price) * quantity
        discount = money(
            raw.get("discount_amount"), field=f"{prefix}.discount_amount", errors=errors
        )
        if discount is None:
            continue
        gross = unit_price * quantity
        if discount > gross:
            errors[f"{prefix}.discount_amount"] = ["exceeds_line_value"]
            continue
        if discount > 0:
            discounted = True
        line.update(
            {
                "position": index,
                "description": description,
                "unit_price": unit_price,
                "quantity": quantity,
                "discount_amount": discount,
                "line_total": gross - discount,
            }
        )
        lines.append(line)
    doc_discount = money(document_discount, field="discount_amount", errors=errors)
    delivery = money(delivery_charge, field="delivery_charge", errors=errors)
    if errors:
        raise DomainError(code="invalid_lines", fields=errors)
    subtotal = sum((line["unit_price"] * line["quantity"] for line in lines), Decimal(0))
    line_discounts = sum((line["discount_amount"] for line in lines), Decimal(0))
    if doc_discount > subtotal - line_discounts:
        raise DomainError(code="invalid_lines", fields={"discount_amount": ["exceeds_value"]})
    if doc_discount > 0:
        discounted = True
    discount_total = line_discounts + doc_discount
    if overridden and not user.has_perm(p.OVERRIDE_PRICE):
        raise DomainError(
            code="price_override_not_allowed", fields={"lines": ["price_override_not_allowed"]}
        )
    if discounted and not user.has_perm(p.APPLY_DISCOUNT):
        raise DomainError(
            code="discount_not_allowed", fields={"discount_amount": ["discount_not_allowed"]}
        )
    reduction = discount_total + below_catalogue
    list_value = subtotal + below_catalogue
    if reduction > 0 and reduction * 100 > list_value * discount_limit():
        raise DomainError(
            code="discount_limit_exceeded", fields={"lines": ["discount_limit_exceeded"]}
        )
    return PricedLines(
        lines=lines,
        subtotal=subtotal,
        discount_total=discount_total,
        delivery_charge=delivery,
        total=subtotal - discount_total + delivery,
        price_overridden=overridden,
        discounted=discounted,
    )


def copy_lines(source_lines) -> list[dict]:
    """Snapshots of existing lines (quotation → order, reservation → order, revision)."""
    fields = [
        "position",
        "product_key",
        "variant_key",
        "master_product_id",
        "is_custom",
        "title",
        "title_en",
        "sku",
        "description",
        "catalogue_unit_price",
        "unit_price",
        "quantity",
        "discount_amount",
        "line_total",
    ]
    return [{f: getattr(line, f) for f in fields} for line in source_lines]
