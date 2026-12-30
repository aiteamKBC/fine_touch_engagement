"""Shopify payload normalisation (T037 §5.4–5.5). Pure functions: no Django, no database.

Two input shapes, one output shape:
- webhook payloads (REST-style snake_case JSON, numeric IDs);
- GraphQL Admin API nodes (camelCase, `gid://shopify/<Type>/<id>` IDs, money in `*Set.shopMoney`).

Each `*_from_webhook` / `*_from_graphql` returns plain dicts whose keys are the local copy's field
names (apps.shopify.models), with numeric Shopify IDs, `Decimal` amounts and aware datetimes.
Values Shopify did not send are None (never invented). Nothing here logs personal data.
"""

from __future__ import annotations

import html
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qs, urlsplit

from apps.shopify import vocabulary as v

_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")


# --- primitives ---------------------------------------------------------------------------------
def gid_id(value) -> int | None:
    """Numeric ID of a GraphQL global ID (`gid://shopify/Order/123?x=y`) or a plain number."""
    if value is None or value == "":
        return None
    if isinstance(value, int):
        return value
    text = str(value)
    if text.startswith("gid://"):
        text = text.rsplit("/", 1)[-1].split("?", 1)[0]
    try:
        return int(text)
    except ValueError:
        return None


def money(value) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, dict):  # MoneyBag / MoneyV2
        value = (value.get("shopMoney") or value).get("amount")
        if value is None:
            return None
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def money_currency(value) -> str:
    if isinstance(value, dict):
        inner = value.get("shopMoney") or value
        return str(inner.get("currencyCode") or "")[:3]
    return ""


def when(value) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else None


def text(value, limit: int) -> str:
    return ("" if value is None else str(value)).strip()[:limit]


def lower(value, limit: int = 30) -> str:
    return text(value, limit).lower()


def tags(value) -> list[str]:
    if isinstance(value, list):
        return [str(t).strip()[:100] for t in value if str(t).strip()][:50]
    if isinstance(value, str):
        return [t.strip()[:100] for t in value.split(",") if t.strip()][:50]
    return []


def plain_text(raw) -> str:
    """Product description without markup (the copy keeps text only)."""
    if not raw:
        return ""
    return _SPACE.sub(" ", html.unescape(_TAG.sub(" ", str(raw)))).strip()[:5000]


def nodes(connection) -> list:
    if isinstance(connection, list):
        return connection
    if isinstance(connection, dict):
        if "nodes" in connection:
            return connection.get("nodes") or []
        if "edges" in connection:
            return [e.get("node") for e in connection.get("edges") or [] if e.get("node")]
    return []


def payment_method(gateways) -> str:
    """`cod` for cash on delivery, `manual` for other staff-recorded methods, else the gateway."""
    names = [lower(g, 120) for g in (gateways or []) if g is not None]
    if any(marker in name for name in names for marker in v.COD_GATEWAY_MARKERS):
        return v.METHOD_COD
    if not names or all(name in v.MANUAL_GATEWAYS for name in names):
        return v.METHOD_MANUAL
    return names[0][:60]


def utm(landing_site: str) -> dict:
    """UTM source, medium and campaign from the landing page address (blank when absent)."""
    result = {"utm_source": "", "utm_medium": "", "utm_campaign": ""}
    if not landing_site:
        return result
    try:
        query = parse_qs(urlsplit(landing_site).query)
    except ValueError:
        return result
    for name in ("source", "medium", "campaign"):
        values = query.get(f"utm_{name}") or []
        result[f"utm_{name}"] = text(values[0], 200) if values else ""
    return result


def gateway_verified(item: dict) -> bool:
    """A successful sale or capture through a gateway Shopify confirmed is not manual, not a test
    transaction and not cash on delivery (B049 §4.5)."""
    return bool(
        item.get("kind") in v.PAYMENT_KINDS
        and item.get("status") == v.SUCCESS
        and not item.get("test")
        and item.get("manual_gateway") is False
        and item.get("payment_method") not in (v.METHOD_COD, v.METHOD_MANUAL)
    )


def _fulfillment_status(value) -> str:
    raw = lower(value)
    if raw in ("fulfilled",):
        return "fulfilled"
    if raw in ("partial", "partially_fulfilled"):
        return "partial"
    return ""


# --- customers ----------------------------------------------------------------------------------
def _address_from_webhook(a: dict, default_id) -> dict:
    return {
        "id": gid_id(a.get("id")),
        "name": text(
            a.get("name") or " ".join(filter(None, [a.get("first_name"), a.get("last_name")])), 200
        ),
        "phone": text(a.get("phone"), 40),
        "address1": text(a.get("address1"), 300),
        "address2": text(a.get("address2"), 300),
        "city": text(a.get("city"), 120),
        "province": text(a.get("province"), 120),
        "country_code": text(a.get("country_code") or a.get("countryCodeV2"), 2).upper(),
        "zip": text(a.get("zip"), 20),
        "is_default": bool(a.get("default"))
        or (default_id is not None and gid_id(a.get("id")) == default_id),
    }


def customer_from_webhook(p: dict) -> dict:
    default = p.get("default_address") or {}
    marketing = p.get("email_marketing_consent") or {}
    return {
        "id": gid_id(p.get("id")),
        "first_name": text(p.get("first_name"), 200),
        "last_name": text(p.get("last_name"), 200),
        "email": text(p.get("email"), 254),
        "phone": text(p.get("phone"), 40),
        "state": lower(p.get("state"), 20),
        "email_marketing": lower(marketing.get("state"), 30),
        "tags": tags(p.get("tags")),
        "created_at": when(p.get("created_at")),
        "updated_at": when(p.get("updated_at")),
        "addresses": [
            _address_from_webhook(a, gid_id(default.get("id")))
            for a in p.get("addresses") or []
            if gid_id(a.get("id")) is not None
        ],
    }


def customer_from_graphql(n: dict) -> dict:
    email = n.get("defaultEmailAddress") or {}
    phone = n.get("defaultPhoneNumber") or {}
    default_id = gid_id((n.get("defaultAddress") or {}).get("id"))
    return {
        "id": gid_id(n.get("legacyResourceId") or n.get("id")),
        "first_name": text(n.get("firstName"), 200),
        "last_name": text(n.get("lastName"), 200),
        "email": text(email.get("emailAddress"), 254),
        "phone": text(phone.get("phoneNumber"), 40),
        "state": lower(n.get("state"), 20),
        "email_marketing": lower(email.get("marketingState"), 30),
        "tags": tags(n.get("tags")),
        "created_at": when(n.get("createdAt")),
        "updated_at": when(n.get("updatedAt")),
        "addresses": [
            _address_from_webhook(a, default_id)
            for a in nodes(n.get("addressesV2"))
            if gid_id(a.get("id")) is not None
        ],
    }


# --- products -----------------------------------------------------------------------------------
def product_from_webhook(p: dict) -> dict:
    images = p.get("images") or []
    image_of = {gid_id(i.get("id")): i for i in images}
    variants = []
    for x in p.get("variants") or []:
        options = {}
        for index, name in enumerate(o.get("name") for o in p.get("options") or []):
            value = x.get(f"option{index + 1}")
            if name and value:
                options[str(name)[:60]] = str(value)[:120]
        variants.append(
            {
                "id": gid_id(x.get("id")),
                "title": text(x.get("title"), 500),
                "sku": text(x.get("sku"), 255),
                "price": money(x.get("price")),
                "compare_at_price": money(x.get("compare_at_price")),
                "position": x.get("position"),
                "options": options,
                "inventory_item_id": gid_id(x.get("inventory_item_id")),
                "inventory_tracked": lower(x.get("inventory_management")) == "shopify",
                "inventory_quantity": x.get("inventory_quantity"),
                "image_id": gid_id(x.get("image_id"))
                if gid_id(x.get("image_id")) in image_of
                else None,
            }
        )
    return {
        "id": gid_id(p.get("id")),
        "title": text(p.get("title"), 500),
        "handle": text(p.get("handle"), 255),
        "description": plain_text(p.get("body_html")),
        "product_type": text(p.get("product_type"), 255),
        "vendor": text(p.get("vendor"), 255),
        "status": lower(p.get("status"), 20),
        "tags": tags(p.get("tags")),
        "created_at": when(p.get("created_at")),
        "updated_at": when(p.get("updated_at")),
        "variants": [x for x in variants if x["id"] is not None],
        "media": [
            {"src": text(i.get("src"), 1000), "alt": text(i.get("alt"), 500), "position": index + 1}
            for index, i in enumerate(sorted(images, key=lambda i: i.get("position") or 0))
            if i.get("src")
        ],
    }


def product_from_graphql(n: dict) -> dict:
    variants = []
    for x in nodes(n.get("variants")):
        item = x.get("inventoryItem") or {}
        variants.append(
            {
                "id": gid_id(x.get("legacyResourceId") or x.get("id")),
                "title": text(x.get("title"), 500),
                "sku": text(x.get("sku"), 255),
                "price": money(x.get("price")),
                "compare_at_price": money(x.get("compareAtPrice")),
                "position": x.get("position"),
                "options": {
                    str(o.get("name"))[:60]: str(o.get("value"))[:120]
                    for o in x.get("selectedOptions") or []
                    if o.get("name") and o.get("value")
                },
                "inventory_item_id": gid_id(item.get("legacyResourceId") or item.get("id")),
                "inventory_tracked": bool(item.get("tracked")),
                "inventory_quantity": x.get("inventoryQuantity"),
                "image_id": None,
            }
        )
    media = []
    for m in nodes(n.get("media")):
        image = m.get("image") or {}
        if image.get("url"):
            media.append(
                {
                    "src": text(image.get("url"), 1000),
                    "alt": text(image.get("altText"), 500),
                    "position": len(media) + 1,
                }
            )
    return {
        "id": gid_id(n.get("legacyResourceId") or n.get("id")),
        "title": text(n.get("title"), 500),
        "handle": text(n.get("handle"), 255),
        "description": plain_text(n.get("descriptionHtml")),
        "product_type": text(n.get("productType"), 255),
        "vendor": text(n.get("vendor"), 255),
        "status": lower(n.get("status"), 20),
        "tags": tags(n.get("tags")),
        "created_at": when(n.get("createdAt")),
        "updated_at": when(n.get("updatedAt")),
        "variants": [x for x in variants if x["id"] is not None],
        "media": media,
    }


def inventory_level_from_webhook(p: dict) -> dict:
    return {
        "inventory_item_id": gid_id(p.get("inventory_item_id")),
        "location_id": gid_id(p.get("location_id")),
        "available": p.get("available"),
        "updated_at": when(p.get("updated_at")),
    }


# --- orders -------------------------------------------------------------------------------------
def transaction_from_webhook(p: dict, order_id=None) -> dict:
    gateway = text(p.get("gateway"), 120)
    # Shop currency when Shopify sends it (`amount_set.shop_money`), else `amount`.
    shop = (p.get("amount_set") or {}).get("shop_money") or {}
    item = {
        "id": gid_id(p.get("id")),
        "order_id": gid_id(p.get("order_id")) or order_id,
        "kind": lower(p.get("kind"), 20),
        "status": lower(p.get("status"), 30),
        "gateway": gateway,
        "payment_method": payment_method([gateway]),
        "amount": money(shop.get("amount"))
        if shop.get("amount") is not None
        else money(p.get("amount")),
        "currency": text(shop.get("currency_code") or p.get("currency"), 3).upper(),
        "processed_at": when(p.get("processed_at") or p.get("created_at")),
        "test": bool(p.get("test")),
        "parent_id": gid_id(p.get("parent_id")),
        "manual_gateway": None,  # not in webhook payloads: confirmed by the next GraphQL read
    }
    item["gateway_verified"] = gateway_verified(item)
    return item


def transaction_from_graphql(n: dict, order_id) -> dict:
    gateway = text(n.get("gateway"), 120)
    amount = n.get("amountSet") or {}
    manual = n.get("manualPaymentGateway")
    item = {
        "id": gid_id(n.get("id")),
        "order_id": order_id,
        "kind": lower(n.get("kind"), 20),
        "status": lower(n.get("status"), 30),
        "gateway": gateway,
        "payment_method": v.METHOD_MANUAL
        if manual and payment_method([gateway]) != v.METHOD_COD
        else payment_method([gateway]),
        "amount": money(amount),
        "currency": money_currency(amount).upper(),
        "processed_at": when(n.get("processedAt") or n.get("createdAt")),
        "test": bool(n.get("test")),
        "parent_id": gid_id((n.get("parentTransaction") or {}).get("id")),
        "manual_gateway": manual if isinstance(manual, bool) else None,
    }
    item["gateway_verified"] = gateway_verified(item)
    return item


def refund_from_webhook(p: dict, order_id=None) -> dict:
    oid = gid_id(p.get("order_id")) or order_id
    return {
        "id": gid_id(p.get("id")),
        "order_id": oid,
        "note": text(p.get("note"), 500),
        "restock": bool(p.get("restock")),
        "created_at": when(p.get("created_at") or p.get("processed_at")),
        "transactions": [
            transaction_from_webhook(t, oid)
            for t in p.get("transactions") or []
            if gid_id(t.get("id"))
        ],
    }


def fulfillment_from_webhook(p: dict, order_id=None) -> dict:
    return {
        "id": gid_id(p.get("id")),
        "order_id": gid_id(p.get("order_id")) or order_id,
        "status": lower(p.get("status")),
        "shipment_status": lower(p.get("shipment_status")),
        "tracking_company": text(p.get("tracking_company"), 200),
        "tracking_number": text(p.get("tracking_number"), 200),
        "created_at": when(p.get("created_at")),
        "updated_at": when(p.get("updated_at")),
    }


def _line_from_webhook(x: dict) -> dict:
    return {
        "id": gid_id(x.get("id")),
        "product_id": gid_id(x.get("product_id")),
        "variant_id": gid_id(x.get("variant_id")),
        "title": text(x.get("title") or x.get("name"), 500),
        "variant_title": text(x.get("variant_title"), 500),
        "sku": text(x.get("sku"), 255),
        "quantity": int(x.get("quantity") or 0),
        "price": money(x.get("price")),
        "total_discount": money(x.get("total_discount")),
    }


def _contact_name(p: dict, *addresses) -> str:
    for a in addresses:
        a = a or {}
        name = a.get("name") or " ".join(filter(None, [a.get("first_name"), a.get("last_name")]))
        if name:
            return text(name, 200)
    customer = p.get("customer") or {}
    return text(
        " ".join(filter(None, [customer.get("first_name"), customer.get("last_name")])), 200
    )


def order_from_webhook(p: dict) -> dict:
    oid = gid_id(p.get("id"))
    shipping = p.get("shipping_address") or {}
    billing = p.get("billing_address") or {}
    customer = p.get("customer") or {}
    landing = text(p.get("landing_site"), 1000)
    shipping_total = money(
        (p.get("total_shipping_price_set") or {}).get("shop_money", {}).get("amount")
    )
    if shipping_total is None and p.get("shipping_lines") is not None:
        shipping_total = sum(
            (money(s.get("price")) or Decimal(0) for s in p.get("shipping_lines") or []), Decimal(0)
        )
    return {
        "id": oid,
        "name": text(p.get("name"), 60),
        "customer_id": gid_id(customer.get("id")),
        "contact_name": _contact_name(p, shipping, billing),
        "contact_email": text(
            p.get("email") or p.get("contact_email") or customer.get("email"), 254
        ),
        "contact_phone": text(
            p.get("phone")
            or shipping.get("phone")
            or billing.get("phone")
            or customer.get("phone"),
            40,
        ),
        "currency": text(p.get("currency"), 3).upper(),
        "presentment_currency": text(p.get("presentment_currency"), 3).upper(),
        "subtotal_price": money(p.get("subtotal_price")),
        "total_line_items_price": money(p.get("total_line_items_price")),
        "total_discounts": money(p.get("total_discounts")),
        "total_shipping": shipping_total,
        "total_tax": money(p.get("total_tax")),
        "total_price": money(p.get("total_price")),
        "current_total_price": money(p.get("current_total_price")),
        "financial_status": lower(p.get("financial_status")),
        "fulfillment_status": _fulfillment_status(p.get("fulfillment_status")),
        "payment_method": payment_method(p.get("payment_gateway_names")),
        "gateway_names": [text(g, 120) for g in p.get("payment_gateway_names") or []][:10],
        "cancelled_at": when(p.get("cancelled_at")),
        "cancel_reason": lower(p.get("cancel_reason")),
        "closed_at": when(p.get("closed_at")),
        "processed_at": when(p.get("processed_at")),
        "created_at": when(p.get("created_at")),
        "updated_at": when(p.get("updated_at")),
        "test": bool(p.get("test")),
        "source_name": text(p.get("source_name"), 60),
        "note": text(p.get("note"), 2000),
        "shipping_city": text(shipping.get("city"), 120),
        "shipping_province": text(shipping.get("province"), 120),
        "shipping_address1": text(shipping.get("address1"), 300),
        "shipping_address2": text(shipping.get("address2"), 300),
        "shipping_country": text(shipping.get("country_code"), 2).upper(),
        "landing_site": landing,
        "referring_site": text(p.get("referring_site"), 1000),
        **utm(landing),
        "lines": [_line_from_webhook(x) for x in p.get("line_items") or [] if gid_id(x.get("id"))],
        # Webhook order payloads carry refunds and fulfilments but not transactions (they come
        # through order_transactions/create and the reconciliation).
        "transactions": None,
        "refunds": [
            refund_from_webhook(r, oid) for r in p.get("refunds") or [] if gid_id(r.get("id"))
        ],
        "fulfillments": [
            fulfillment_from_webhook(f, oid)
            for f in p.get("fulfillments") or []
            if gid_id(f.get("id"))
        ],
    }


def _status_enum(value) -> str:
    return lower(value)


def order_from_graphql(n: dict) -> dict:
    oid = gid_id(n.get("legacyResourceId") or n.get("id"))
    shipping = n.get("shippingAddress") or {}
    customer = n.get("customer") or {}
    journey = n.get("customerJourneySummary") or {}
    visit = (
        (journey.get("lastVisit") or journey.get("firstVisit") or {})
        if journey.get("ready")
        else {}
    )
    params = visit.get("utmParameters") or {}
    landing = text(visit.get("landingPage"), 1000)
    utms = utm(landing)
    for name in ("source", "medium", "campaign"):
        if params.get(name):
            utms[f"utm_{name}"] = text(params.get(name), 200)
    gateways = n.get("paymentGatewayNames") or []
    fulfillment = _status_enum(n.get("displayFulfillmentStatus"))
    return {
        "id": oid,
        "name": text(n.get("name"), 60),
        "customer_id": gid_id(customer.get("legacyResourceId") or customer.get("id")),
        "contact_name": text(
            shipping.get("name")
            or " ".join(filter(None, [customer.get("firstName"), customer.get("lastName")])),
            200,
        ),
        "contact_email": text(n.get("email"), 254),
        "contact_phone": text(n.get("phone") or shipping.get("phone"), 40),
        "currency": text(n.get("currencyCode"), 3).upper(),
        "presentment_currency": text(n.get("presentmentCurrencyCode"), 3).upper(),
        "subtotal_price": money(n.get("subtotalPriceSet")),
        "total_line_items_price": None,
        "total_discounts": money(n.get("totalDiscountsSet")),
        "total_shipping": money(n.get("totalShippingPriceSet")),
        "total_tax": money(n.get("totalTaxSet")),
        "total_price": money(n.get("totalPriceSet")),
        "current_total_price": money(n.get("currentTotalPriceSet")),
        "financial_status": _status_enum(n.get("displayFinancialStatus")),
        "fulfillment_status": "fulfilled"
        if fulfillment == "fulfilled"
        else "partial"
        if fulfillment == "partially_fulfilled"
        else "",
        "payment_method": payment_method(gateways),
        "gateway_names": [text(g, 120) for g in gateways][:10],
        "cancelled_at": when(n.get("cancelledAt")),
        "cancel_reason": lower(n.get("cancelReason")),
        "closed_at": when(n.get("closedAt")),
        "processed_at": when(n.get("processedAt")),
        "created_at": when(n.get("createdAt")),
        "updated_at": when(n.get("updatedAt")),
        "test": bool(n.get("test")),
        "source_name": text(n.get("sourceName"), 60),
        "note": text(n.get("note"), 2000),
        "shipping_city": text(shipping.get("city"), 120),
        "shipping_province": text(shipping.get("province"), 120),
        "shipping_address1": text(shipping.get("address1"), 300),
        "shipping_address2": text(shipping.get("address2"), 300),
        "shipping_country": text(shipping.get("countryCodeV2"), 2).upper(),
        "landing_site": landing,
        "referring_site": text(visit.get("referrerUrl"), 1000),
        **utms,
        "lines": [
            {
                "id": gid_id(x.get("id")),
                "product_id": gid_id((x.get("product") or {}).get("legacyResourceId")),
                "variant_id": gid_id((x.get("variant") or {}).get("legacyResourceId")),
                "title": text(x.get("title"), 500),
                "variant_title": text(x.get("variantTitle"), 500),
                "sku": text(x.get("sku"), 255),
                "quantity": int(x.get("quantity") or 0),
                "price": money(x.get("originalUnitPriceSet")),
                "total_discount": money(x.get("totalDiscountSet")),
            }
            for x in nodes(n.get("lineItems"))
            if gid_id(x.get("id"))
        ],
        "transactions": [
            transaction_from_graphql(t, oid)
            for t in nodes(n.get("transactions"))
            if gid_id(t.get("id"))
        ],
        "refunds": [
            {
                "id": gid_id(r.get("id")),
                "order_id": oid,
                "note": text(r.get("note"), 500),
                "restock": False,
                "created_at": when(r.get("createdAt")),
                "transactions": [],
            }
            for r in nodes(n.get("refunds"))
            if gid_id(r.get("id"))
        ],
        "fulfillments": [
            {
                "id": gid_id(f.get("id")),
                "order_id": oid,
                "status": lower(f.get("status")),
                "shipment_status": lower(f.get("displayStatus")),
                "tracking_company": text(
                    ((f.get("trackingInfo") or [{}])[:1] or [{}])[0].get("company"), 200
                ),
                "tracking_number": text(
                    ((f.get("trackingInfo") or [{}])[:1] or [{}])[0].get("number"), 200
                ),
                "created_at": when(f.get("createdAt")),
                "updated_at": when(f.get("updatedAt")),
            }
            for f in nodes(n.get("fulfillments"))
            if gid_id(f.get("id"))
        ],
    }


# --- abandoned checkouts ------------------------------------------------------------------------
def checkout_from_webhook(p: dict) -> dict:
    customer = p.get("customer") or {}
    shipping = p.get("shipping_address") or p.get("billing_address") or {}
    return {
        "id": gid_id(p.get("id")),
        "customer_id": gid_id(customer.get("id")),
        "contact_name": _contact_name(p, shipping),
        "contact_email": text(p.get("email") or customer.get("email"), 254),
        "contact_phone": text(p.get("phone") or shipping.get("phone") or customer.get("phone"), 40),
        "currency": text(p.get("currency"), 3).upper(),
        "total_price": money(p.get("total_price")),
        "lines": [
            {
                "title": text(x.get("title"), 200),
                "quantity": int(x.get("quantity") or 0),
                "price": str(money(x.get("price")) or ""),
            }
            for x in p.get("line_items") or []
        ][:50],
        "recovery_url": text(p.get("abandoned_checkout_url"), 1000),
        "created_at": when(p.get("created_at")),
        "updated_at": when(p.get("updated_at")),
        "completed_at": when(p.get("completed_at")),
    }


def checkout_from_graphql(n: dict) -> dict:
    customer = n.get("customer") or {}
    total = n.get("totalPriceSet") or {}
    return {
        "id": gid_id(n.get("id")),
        "customer_id": gid_id(customer.get("legacyResourceId") or customer.get("id")),
        "contact_name": text(
            " ".join(filter(None, [customer.get("firstName"), customer.get("lastName")])), 200
        ),
        "contact_email": "",
        "contact_phone": "",
        "currency": money_currency(total).upper(),
        "total_price": money(total),
        "lines": [
            {
                "title": text(x.get("title"), 200),
                "quantity": int(x.get("quantity") or 0),
                "price": str(money(x.get("originalUnitPriceSet")) or ""),
            }
            for x in nodes(n.get("lineItems"))
        ][:50],
        "recovery_url": text(n.get("abandonedCheckoutUrl"), 1000),
        "created_at": when(n.get("createdAt")),
        "updated_at": when(n.get("updatedAt")),
        "completed_at": when(n.get("completedAt")),
    }


FROM_GRAPHQL = {
    "customers": customer_from_graphql,
    "products": product_from_graphql,
    "orders": order_from_graphql,
    "abandoned_checkouts": checkout_from_graphql,
}
