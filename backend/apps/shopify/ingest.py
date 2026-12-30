"""Idempotent writes to the local Shopify copy (T037 §5.3). Callers hold a transaction.

Every key is `<store_ref>:<shopify id>`, so one store's data never touches another's. A record
is updated only when the incoming `updated_at` is not older than the stored one (Shopify
webhooks are unordered); a record without `updated_at` (transactions) is always upserted, and a
value Shopify did not send (None) never overwrites a known one where that matters (manual
gateway flag, transaction lists absent from order webhooks). Removals are tombstones.
"""

from __future__ import annotations

from django.utils import timezone

from apps.shopify import parsing
from apps.shopify.models import (
    AbandonedCheckout,
    Address,
    Customer,
    Fulfillment,
    IdentityBaseline,
    InventoryLevel,
    Media,
    Order,
    OrderLine,
    Product,
    Refund,
    Transaction,
    Variant,
)

APPLIED, STALE, SKIPPED = "applied", "stale", "skipped"


def key(store, shopify_id) -> str:
    return f"{store.ref}:{shopify_id}"


def _stale(existing, updated_at) -> bool:
    return bool(
        existing is not None
        and existing.source_updated_at is not None
        and updated_at is not None
        and updated_at < existing.source_updated_at
    )


def _save(model, store, shopify_id, values: dict, *, updated_at=None, revive: bool = True) -> str:
    if shopify_id is None:
        return SKIPPED
    k = key(store, shopify_id)
    existing = model.objects.select_for_update().filter(pk=k).first()
    if _stale(existing, updated_at):
        return STALE
    now = timezone.now()
    fields = {**values, "store": store, "shopify_id": shopify_id, "synced_at": now}
    if updated_at is not None:
        fields["source_updated_at"] = updated_at
    if revive:
        fields["removed_at"] = None
    if existing is None:
        model.objects.create(key=k, **fields)
    else:
        for name, value in fields.items():
            setattr(existing, name, value)
        existing.save()
    return APPLIED


def _tombstone_missing(model, store, parent_field: str, parent_key: str, keep: set[str]) -> int:
    return (
        model.objects.filter(store=store, **{parent_field: parent_key}, removed_at__isnull=True)
        .exclude(pk__in=keep)
        .update(removed_at=timezone.now())
    )


def tombstone(model, store, shopify_id) -> int:
    if shopify_id is None:
        return 0
    return model.objects.filter(pk=key(store, shopify_id), removed_at__isnull=True).update(
        removed_at=timezone.now()
    )


# --- customers ----------------------------------------------------------------------------------
def customer(store, data: dict) -> str:
    existing = Customer.objects.filter(pk=key(store, data["id"])).only("redacted_at").first()
    if existing is not None and existing.redacted_at is not None:
        return SKIPPED  # a redacted person is never re-filled from a late delivery
    result = _save(
        Customer,
        store,
        data["id"],
        {
            "first_name": data["first_name"],
            "last_name": data["last_name"],
            "email": data["email"],
            "phone": data["phone"],
            "state": data["state"],
            "email_marketing": data["email_marketing"],
            "tags": data["tags"],
            "source_created_at": data["created_at"],
        },
        updated_at=data["updated_at"],
    )
    if result != APPLIED:
        return result
    ck = key(store, data["id"])
    keep = set()
    for a in data.get("addresses") or []:
        keep.add(key(store, a["id"]))
        _save(Address, store, a["id"], {k: a[k] for k in a if k != "id"} | {"customer_key": ck})
    _tombstone_missing(Address, store, "customer_key", ck, keep)
    return result


def customer_merged(store, source_id, target_id) -> int:
    """customers/merge: the source customer is gone (tombstoned) and points at the survivor."""
    if source_id is None:
        return 0
    return Customer.objects.filter(pk=key(store, source_id)).update(
        removed_at=timezone.now(),
        merged_into_key=key(store, target_id) if target_id else "",
    )


# --- products -----------------------------------------------------------------------------------
def product(store, data: dict) -> str:
    result = _save(
        Product,
        store,
        data["id"],
        {
            "title": data["title"],
            "handle": data["handle"],
            "description": data["description"],
            "product_type": data["product_type"],
            "vendor": data["vendor"],
            "status": data["status"],
            "tags": data["tags"],
            "source_created_at": data["created_at"],
        },
        updated_at=data["updated_at"],
    )
    if result != APPLIED:
        return result
    pk = key(store, data["id"])
    keep = set()
    for x in data.get("variants") or []:
        keep.add(key(store, x["id"]))
        values = {k: x[k] for k in x if k != "id"} | {"product_key": pk}
        if values.get("inventory_quantity") is None:
            values.pop("inventory_quantity")
        _save(Variant, store, x["id"], values)
    _tombstone_missing(Variant, store, "product_key", pk, keep)
    # Media are keyed by product and position (webhook image IDs and GraphQL media IDs differ).
    keep = set()
    for m in data.get("media") or []:
        mkey = f"{pk}:img:{m['position']}"
        keep.add(mkey)
        existing = Media.objects.select_for_update().filter(pk=mkey).first()
        values = {
            "product_key": pk,
            "src": m["src"],
            "alt": m["alt"],
            "position": m["position"],
            "removed_at": None,
            "synced_at": timezone.now(),
        }
        if existing is None:
            Media.objects.create(key=mkey, store=store, shopify_id=data["id"], **values)
        else:
            Media.objects.filter(pk=mkey).update(**values)
    _tombstone_missing(Media, store, "product_key", pk, keep)
    return result


def product_removed(store, shopify_id) -> int:
    pk = key(store, shopify_id)
    now = timezone.now()
    Variant.objects.filter(store=store, product_key=pk, removed_at__isnull=True).update(
        removed_at=now
    )
    Media.objects.filter(store=store, product_key=pk, removed_at__isnull=True).update(
        removed_at=now
    )
    return tombstone(Product, store, shopify_id)


def inventory_level(store, data: dict, *, disconnected: bool = False) -> str:
    item, location = data.get("inventory_item_id"), data.get("location_id")
    if item is None or location is None:
        return SKIPPED
    k = f"{store.ref}:{item}:{location}"
    existing = InventoryLevel.objects.select_for_update().filter(pk=k).first()
    if _stale(existing, data.get("updated_at")):
        return STALE
    values = {
        "store": store,
        "inventory_item_id": item,
        "location_id": location,
        "available": None if disconnected else data.get("available"),
        "source_updated_at": data.get("updated_at"),
        "removed_at": timezone.now() if disconnected else None,
        "synced_at": timezone.now(),
    }
    if existing is None:
        InventoryLevel.objects.create(key=k, **values)
    else:
        InventoryLevel.objects.filter(pk=k).update(**values)
    # The variant's quantity is the sum of its connected locations.
    total = sum(
        level.available or 0
        for level in InventoryLevel.objects.filter(
            store=store, inventory_item_id=item, removed_at__isnull=True
        )
    )
    Variant.objects.filter(store=store, inventory_item_id=item).update(inventory_quantity=total)
    return APPLIED


# --- orders -------------------------------------------------------------------------------------
ORDER_FIELDS = (
    "name", "contact_name", "contact_email", "contact_phone", "currency", "presentment_currency",
    "subtotal_price", "total_line_items_price", "total_discounts", "total_shipping", "total_tax",
    "total_price", "current_total_price", "financial_status", "fulfillment_status",
    "payment_method", "gateway_names", "cancelled_at", "cancel_reason", "closed_at",
    "processed_at", "test", "source_name", "note", "shipping_city", "shipping_province",
    "shipping_address1", "shipping_address2", "shipping_country", "landing_site",
    "referring_site", "utm_source", "utm_medium", "utm_campaign",
)  # fmt: skip


def order(store, data: dict) -> str:
    existing = Order.objects.filter(pk=key(store, data["id"])).only("redacted_at").first()
    redacted = existing is not None and existing.redacted_at is not None
    values = {f: data[f] for f in ORDER_FIELDS}
    if values.get("total_line_items_price") is None:
        values.pop("total_line_items_price")
    if redacted:  # the person's details stay blank after a redaction
        for f in (
            "contact_name",
            "contact_email",
            "contact_phone",
            "shipping_address1",
            "shipping_address2",
            "note",
        ):
            values.pop(f)
    values["customer_key"] = key(store, data["customer_id"]) if data.get("customer_id") else ""
    values["source_created_at"] = data["created_at"]
    result = _save(Order, store, data["id"], values, updated_at=data["updated_at"])
    if result != APPLIED:
        return result
    ok = key(store, data["id"])
    keep = set()
    for line in data.get("lines") or []:
        keep.add(key(store, line["id"]))
        _save(
            OrderLine,
            store,
            line["id"],
            {k: line[k] for k in line if k != "id"} | {"order_key": ok},
        )
    _tombstone_missing(OrderLine, store, "order_key", ok, keep)
    for item in data.get("transactions") or []:
        transaction(store, item)
    for item in data.get("refunds") or []:
        refund(store, item)
    for item in data.get("fulfillments") or []:
        fulfillment(store, item)
    return result


def order_removed(store, shopify_id) -> int:
    ok = key(store, shopify_id)
    now = timezone.now()
    for model in (OrderLine, Transaction, Refund, Fulfillment):
        model.objects.filter(store=store, order_key=ok, removed_at__isnull=True).update(
            removed_at=now
        )
    return tombstone(Order, store, shopify_id)


def transaction(store, data: dict) -> str:
    if data.get("order_id") is None or data.get("id") is None:
        return SKIPPED
    existing = Transaction.objects.filter(pk=key(store, data["id"])).only("manual_gateway").first()
    item = dict(data)
    if item.get("manual_gateway") is None and existing is not None:
        item["manual_gateway"] = existing.manual_gateway  # confirmed earlier by GraphQL
    item["gateway_verified"] = parsing.gateway_verified(item)
    values = {
        "order_key": key(store, item["order_id"]),
        **{
            f: item[f]
            for f in (
                "kind",
                "status",
                "gateway",
                "payment_method",
                "amount",
                "currency",
                "processed_at",
                "test",
                "parent_id",
                "manual_gateway",
                "gateway_verified",
            )
        },
    }
    return _save(Transaction, store, item["id"], values)


def refund(store, data: dict) -> str:
    if data.get("order_id") is None:
        return SKIPPED
    result = _save(
        Refund,
        store,
        data["id"],
        {
            "order_key": key(store, data["order_id"]),
            "note": data["note"],
            "restock": data["restock"],
            "source_created_at": data["created_at"],
        },
    )
    for item in data.get("transactions") or []:
        transaction(store, item)
    return result


def fulfillment(store, data: dict) -> str:
    if data.get("order_id") is None:
        return SKIPPED
    return _save(
        Fulfillment,
        store,
        data["id"],
        {
            "order_key": key(store, data["order_id"]),
            "status": data["status"],
            "shipment_status": data["shipment_status"],
            "tracking_company": data["tracking_company"],
            "tracking_number": data["tracking_number"],
            "source_created_at": data["created_at"],
        },
        updated_at=data["updated_at"],
    )


# --- abandoned checkouts ------------------------------------------------------------------------
def checkout(store, data: dict) -> str:
    existing = (
        AbandonedCheckout.objects.filter(pk=key(store, data["id"])).only("redacted_at").first()
    )
    if existing is not None and existing.redacted_at is not None:
        return SKIPPED
    return _save(
        AbandonedCheckout,
        store,
        data["id"],
        {
            "customer_key": key(store, data["customer_id"]) if data.get("customer_id") else "",
            "contact_name": data["contact_name"],
            "contact_email": data["contact_email"],
            "contact_phone": data["contact_phone"],
            "currency": data["currency"],
            "total_price": data["total_price"],
            "lines": data["lines"],
            "recovery_url": data["recovery_url"],
            "source_created_at": data["created_at"],
            "completed_at": data["completed_at"],
        },
        updated_at=data["updated_at"],
    )


# --- privacy ------------------------------------------------------------------------------------
def redact_customer(store, shopify_customer_id, order_ids=()) -> int:
    """customers/redact: blank the person's personal fields in this store's copy. Orders keep
    their amounts and statuses (business records); names, contact details and addresses go."""
    now = timezone.now()
    ck = key(store, shopify_customer_id) if shopify_customer_id else None
    count = 0
    if ck:
        count += Customer.objects.filter(pk=ck).update(
            first_name="", last_name="", email="", phone="", tags=[], redacted_at=now
        )
        count += Address.objects.filter(store=store, customer_key=ck).update(
            name="", phone="", address1="", address2="", zip="", removed_at=now
        )
    orders = Order.objects.filter(store=store)
    order_keys = [key(store, oid) for oid in order_ids or () if oid]
    if ck and order_keys:
        orders = orders.filter(customer_key=ck) | Order.objects.filter(pk__in=order_keys)
    elif ck:
        orders = orders.filter(customer_key=ck)
    else:
        orders = orders.filter(pk__in=order_keys)
    count += orders.update(
        contact_name="",
        contact_email="",
        contact_phone="",
        shipping_address1="",
        shipping_address2="",
        note="",
        redacted_at=now,
    )
    if ck:
        count += AbandonedCheckout.objects.filter(store=store, customer_key=ck).update(
            contact_name="", contact_email="", contact_phone="", recovery_url="", redacted_at=now
        )
    _blank_baselines(
        IdentityBaseline.objects.filter(store=store, external_id__in=[ck, *order_keys])
    )
    return count


def _blank_baselines(qs) -> None:
    """A redaction also blanks the identity baselines (keyed hashes) of the redacted records
    (SH-9). The CRM link is kept; redacted identities are no longer observed."""
    qs.update(name_hash="", phone_hash="", email_hash="", observed_at=timezone.now())


def redact_shop(store) -> int:
    """shop/redact: blank every person's details of the store (business amounts are kept)."""
    now = timezone.now()
    count = Customer.objects.filter(store=store).update(
        first_name="", last_name="", email="", phone="", tags=[], redacted_at=now
    )
    count += Address.objects.filter(store=store).update(
        name="", phone="", address1="", address2="", zip="", removed_at=now
    )
    count += Order.objects.filter(store=store).update(
        contact_name="",
        contact_email="",
        contact_phone="",
        shipping_address1="",
        shipping_address2="",
        note="",
        redacted_at=now,
    )
    count += AbandonedCheckout.objects.filter(store=store).update(
        contact_name="", contact_email="", contact_phone="", recovery_url="", redacted_at=now
    )
    _blank_baselines(IdentityBaseline.objects.filter(store=store))
    return count
