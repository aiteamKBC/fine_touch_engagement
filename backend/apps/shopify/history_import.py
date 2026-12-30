"""One-time historical import of a former Shopify store from its CSV exports (owner prompt of
2026-12-30: the former Kent Shopify store ceased trading; no live connection, its history is kept
in the CRM). Design: Engineering/integration/shopify-history-import.md.

Reuses B049: the store becomes a `closed` Shopify store (never activated), its records go through
`apps.shopify.ingest` into the same `src_shopify` copy, its customers through the B049/B042
identity rules, and the unified views present them in Customer 360, sales, dashboards and the
store report like any Shopify store.

Duplicate prevention across sources:
- customers: the B042 identity rules (phone, then e-mail) link an existing CRM customer, create a
  new one or open an identity review; never two customers for one phone number;
- sales: before an order is written it is compared with the existing sales of the same CRM
  customer in every other channel (the B039 historical register, the websites, direct sales) and
  with B039 register rows still under review. Only an identifier is proof: an existing sale of
  the same customer that records this Shopify order number is the same sale, and the order is
  linked to it and never imported (no second sale, payment or figure). Phone, amount and date
  proximity are never proof on their own (owner prompt 2026-12-30): a probable or possible match
  goes to review, is not imported meanwhile, and is imported only if a Super Admin decides it
  is a separate sale; a "duplicate" decision keeps the Shopify association with the existing
  sale (history record) without a second financial record;
- products: a Shopify product whose handle is the handle of exactly one Kent Fine Touch product
  (that catalogue was copied from this store) is suggested to the same master product. Links are
  suggestions only (B040 D11): staff confirm them as for every channel.

Safeguards: dry run (files only, or with a read-only database comparison), a plan digest that the
execution must repeat, one transaction (all or nothing), a post-write reconciliation that rolls
back on any difference, an audited batch with one record per source record (no deletes), re-runs
that change nothing, and an audited reversal that tombstones what the batch created.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from django.db import connection, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.errors import Conflict, DomainError, NotFound
from apps.shopify import history_csv as h
from apps.shopify import ingest
from apps.shopify import vocabulary as v
from apps.shopify.models import (
    AbandonedCheckout,
    Address,
    Customer,
    Discount,
    Fulfillment,
    HistoryBatch,
    HistoryRecognition,
    HistoryRecord,
    InventoryLevel,
    Media,
    Order,
    OrderLine,
    Product,
    Store,
    Transaction,
    Variant,
)

LOCK_KEY = 4_904_917  # pg advisory lock: one historical import at a time
CAIRO = ZoneInfo("Africa/Cairo")
MONEY_KEYS = frozenset(
    {
        "subtotal_price",
        "total_line_items_price",
        "total_discounts",
        "total_shipping",
        "total_tax",
        "total_price",
        "current_total_price",
        "price",
        "total_discount",
        "amount",
        "compare_at_price",
        "value",
        "_outstanding",
        "_refunded",
        "_total_spent",
    }
)
TIME_KEYS = frozenset(
    {
        "cancelled_at",
        "closed_at",
        "processed_at",
        "created_at",
        "updated_at",
        "completed_at",
        "starts_at",
        "ends_at",
    }
)
WRITTEN = (v.H_CREATED, v.H_UNCHANGED, v.H_UPDATED)
REVERT_ACTOR = "system:shopify_history_revert"


class PlanMismatch(Conflict):
    code = "shopify_history_plan_mismatch"
    default_message = "The files or the database changed since the reviewed dry run."


class StoreNotClosed(Conflict):
    code = "shopify_history_store_not_closed"
    default_message = "Historical files can only be imported into a closed store."


class AlreadyImported(Conflict):
    code = "shopify_history_already_imported"
    default_message = "These exports were already imported into this store."


class ReconciliationFailed(Conflict):
    code = "shopify_history_reconciliation_failed"
    default_message = "The imported records do not reconcile with the files; nothing was kept."


class IncompleteExports(DomainError):
    code = "shopify_history_incomplete_exports"
    default_message = "All seven Shopify exports are needed."


# --- (de)serialisation of held payloads ---------------------------------------------------------
def jsonable(value):
    if isinstance(value, dict):
        return {k: jsonable(x) for k, x in value.items()}
    if isinstance(value, list):
        return [jsonable(x) for x in value]
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def restore(value, key: str = ""):
    if isinstance(value, dict):
        return {k: restore(x, k) for k, x in value.items()}
    if isinstance(value, list):
        return [restore(x, key) for x in value]
    if value is not None and key in MONEY_KEYS and isinstance(value, str) and value:
        return Decimal(value)
    if value is not None and key in TIME_KEYS and isinstance(value, str):
        return datetime.fromisoformat(value)
    return value


# --- plan ---------------------------------------------------------------------------------------
@dataclass
class Decision:
    record: h.Record
    action: str
    reason: str = ""
    matched: list[str] = field(default_factory=list)

    @property
    def key(self) -> tuple[str, str]:
        return (self.record.entity, self.record.source_key)


@dataclass
class Plan:
    store_ref: str
    export: h.ExportSet
    decisions: list[Decision]
    database_checked: bool
    comparison: dict  # read-only database comparison (aggregates)
    digest: str = ""

    def by(self, entity: str, *actions) -> list[Decision]:
        return [
            d
            for d in self.decisions
            if d.record.entity == entity and (not actions or d.action in actions)
        ]

    def manifest(self) -> list[dict]:
        return [
            {
                "kind": f.kind,
                "file_name": f.name,
                "sha256": f.sha256,
                "size_bytes": f.size_bytes,
                "rows": len(f.rows),
            }
            for f in sorted(self.export.files.values(), key=lambda f: f.kind)
        ]


def _digest(plan: Plan) -> str:
    body = {
        "parser": v.HISTORY_PARSER_VERSION,
        "store": plan.store_ref,
        "database_checked": plan.database_checked,
        "files": [(m["kind"], m["sha256"]) for m in plan.manifest()],
        "decisions": sorted(
            (
                d.record.entity,
                d.record.source_key,
                d.action,
                d.reason,
                sorted(d.matched),
                d.record.digest,
            )
            for d in plan.decisions
        ),
    }
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def _rows(sql: str, params=None) -> list[tuple]:
    with connection.cursor() as cur:
        cur.execute(sql, params or [])
        return cur.fetchall()


def _target(store_ref: str, record: h.Record) -> str:
    if record.entity == "inventory_level":
        d = record.data
        return f"{store_ref}:{d['inventory_item_id']}:{d['location_id']}"
    return f"{store_ref}:{record.data['id']}"


MODELS = {
    "customer": Customer,
    "product": Product,
    "order": Order,
    "abandoned_checkout": AbandonedCheckout,
    "discount": Discount,
    "inventory_level": InventoryLevel,
}


def _existing_state(store_ref: str, export: h.ExportSet) -> tuple[set, dict, dict]:
    """(target keys present in the copy, last recorded content hash per source record, earlier
    held/linked decisions per order). Empty before the first import."""
    present: set[str] = set()
    for entity, model in MODELS.items():
        keys = [_target(store_ref, r) for r in export.by_entity(entity) if r.data]
        if keys:
            present.update(
                model.objects.filter(pk__in=keys, removed_at__isnull=True).values_list(
                    "pk", flat=True
                )
            )
    hashes: dict[tuple, str] = {}
    earlier: dict[str, HistoryRecord] = {}
    records = HistoryRecord.objects.filter(
        batch__store__ref=store_ref, batch__status=v.HISTORY_BATCH_COMPLETED
    ).order_by("batch__created_at", "id")
    for r in records:
        if r.action in WRITTEN or r.resolution == v.RESOLVE_IMPORT:
            hashes[(r.entity, r.source_key)] = r.content_hash
        if r.entity == "order" and r.action in (v.H_LINKED, v.H_HELD):
            earlier[r.source_key] = r
    return present, hashes, earlier


# --- matching an order with the CRM's existing sales -----------------------------------------
def _customers_for(phones: set[str], emails: set[str]) -> set:
    """CRM customers owning these phone numbers or e-mail addresses (following merges)."""
    from apps.crm.models import ContactPoint
    from apps.crm.models import Customer as CrmCustomer

    ids = set(
        ContactPoint.objects.filter(kind="phone", status="active", value__in=phones).values_list(
            "customer_id", flat=True
        )
    ) | set(
        ContactPoint.objects.filter(kind="email", status="active", value__in=emails).values_list(
            "customer_id", flat=True
        )
    )
    result = set()
    for cid in ids:
        for _ in range(10):
            nxt = (
                CrmCustomer.objects.filter(pk=cid).values_list("merged_into_id", flat=True).first()
            )
            if nxt is None:
                break
            cid = nxt
        result.add(cid)
    return result


def order_contacts(order: dict, customers: dict[int, dict]) -> tuple[set[str], set[str]]:
    """Normalised phones and e-mails of an order and of its export customer."""
    from apps.channel_sync.identity import clean_email, egyptian_phone

    raw_phones = [order.get("contact_phone")]
    raw_emails = [order.get("contact_email")]
    customer = customers.get(order.get("customer_id"))
    if customer:
        raw_phones += [customer["phone"], *(a["phone"] for a in customer["addresses"])]
        raw_emails.append(customer["email"])
    phones = {p for p in (egyptian_phone(x) for x in raw_phones if x) if p}
    emails = {e for e in (clean_email(x) for x in raw_emails if x) if e}
    return phones, emails


def _amounts(order: dict) -> set[Decimal]:
    total, subtotal, shipping = (
        order.get("total_price"),
        order.get("subtotal_price"),
        order.get("total_shipping") or Decimal(0),
    )
    values = {total, subtotal, (total - shipping) if total is not None else None}
    return {x for x in values if x is not None and x > 0}


def _held_register_rows() -> dict[str, list[tuple]]:
    """B039 register rows still awaiting review, by phone: (date, amounts)."""
    out: dict[str, list[tuple]] = defaultdict(list)
    for parsed in _rows(
        "SELECT parsed_values FROM sales_history.source_row WHERE resolution = 'needs_review'"
    ):
        values = parsed[0] or {}
        if isinstance(values, str):  # jsonb through a raw cursor arrives as text
            values = json.loads(values)
        phone = values.get("phone_e164")
        day = values.get("sale_date")
        if not phone or not day:
            continue
        amounts = set()
        for k in ("total_amount", "net_amount"):
            try:
                if values.get(k) not in (None, ""):
                    amounts.add(Decimal(str(values[k])).quantize(Decimal("0.01")))
            except ArithmeticError:
                continue
        out[phone].append((datetime.fromisoformat(str(day)).date(), amounts))
    return out


def match_order(order: dict, phones: set[str], emails: set[str], held_rows: dict) -> tuple:
    """(action, reason, matched sale keys) for one order against the CRM's existing sales."""
    created = order.get("created_at")
    if created is None:
        return v.H_CREATED, "", []
    day = created.astimezone(CAIRO).date()  # the unified views date sales in Cairo time
    amounts = _amounts(order)
    customers = _customers_for(phones, emails) if (phones or emails) else set()
    exact, near = [], []
    name = str(order.get("name") or "").strip()
    if customers and name:
        same_reference = [
            key
            for (key,) in _rows(
                "SELECT sale_key FROM unified.sale"
                " WHERE channel_code IS DISTINCT FROM 'shopify' AND removed_at_source IS NULL"
                " AND customer_id = ANY(%s) AND source_reference = %s",
                [list(customers), name],
            )
        ]
        if len(same_reference) == 1:
            return v.H_LINKED, "", same_reference
        if same_reference:
            return v.H_HELD, v.HOLD_SALE_SEVERAL, sorted(same_reference)
    if customers:
        low, high = (
            day - timedelta(days=v.SALE_MATCH_NEAR_DAYS),
            day + timedelta(days=v.SALE_MATCH_NEAR_DAYS),
        )
        for sale_key, sale_date, gross, net in _rows(
            "SELECT sale_key, sale_date, gross_amount, net_amount FROM unified.sale"
            " WHERE channel_code IS DISTINCT FROM 'shopify' AND removed_at_source IS NULL"
            " AND customer_id = ANY(%s) AND sale_date BETWEEN %s AND %s",
            [list(customers), low, high],
        ):
            gap = abs((sale_date - day).days)
            same_amount = bool({x for x in (gross, net) if x is not None} & amounts)
            if gap <= v.SALE_MATCH_EXACT_DAYS and same_amount:
                exact.append(sale_key)
            elif same_amount or gap <= v.SALE_MATCH_DATE_ONLY_DAYS:
                near.append(sale_key)
    if len(exact) == 1:
        return v.H_HELD, v.HOLD_SALE_PROBABLE, exact
    if len(exact) > 1:
        return v.H_HELD, v.HOLD_SALE_SEVERAL, sorted(exact)
    for phone in phones:
        for row_day, row_amounts in held_rows.get(phone, []):
            gap = abs((row_day - day).days)
            if (
                gap <= v.SALE_MATCH_NEAR_DAYS and row_amounts & amounts
            ) or gap <= v.SALE_MATCH_DATE_ONLY_DAYS:
                return v.H_HELD, v.HOLD_HELD_REGISTER_ROW, []
    if near:
        return v.H_HELD, v.HOLD_SALE_NEAR_MATCH, sorted(near)
    return v.H_CREATED, "", []


def _kft_handles() -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for pid, handle in _rows(
        "SELECT id, handle FROM src_kent_fine_touch.product"
        " WHERE sync_deleted_at IS NULL AND coalesce(handle, '') <> ''"
    ):
        out[handle.strip().lower()].append(pid)
    return out


def plan(directory: Path, *, store_ref: str, check_database: bool) -> Plan:
    """Dry run. Without the database: the files only (every order would be imported). With it:
    read-only comparison with the CRM (existing records, existing sales, catalogue handles)."""
    export = h.parse(directory)
    decisions: list[Decision] = []
    comparison: dict = {}
    customers = {r.data["id"]: r.data for r in export.by_entity("customer")}
    if check_database:
        present, hashes, earlier = _existing_state(store_ref, export)
        held_rows = _held_register_rows()
    else:
        present, hashes, earlier, held_rows = set(), {}, {}, {}
    order_customers = Counter()
    for record in export.records:
        if not record.data or (
            record.entity == "order" and v.EXCLUDE_NO_IDENTIFIER in record.issues
        ):
            decisions.append(Decision(record, v.H_EXCLUDED, v.EXCLUDE_NO_IDENTIFIER))
            continue
        target = _target(store_ref, record)
        if target in present:
            same = hashes.get((record.entity, record.source_key)) == record.digest
            decisions.append(Decision(record, v.H_UNCHANGED if same else v.H_UPDATED))
            continue
        if record.entity == "order" and check_database:
            before = earlier.get(record.source_key)
            if before is not None and (
                before.action == v.H_LINKED or before.resolution == v.RESOLVE_DUPLICATE
            ):
                decisions.append(Decision(record, v.H_LINKED, "", list(before.matched_sale_keys)))
                continue
            phones, emails = order_contacts(record.data, customers)
            order_customers[
                "with_known_crm_customer" if _customers_for(phones, emails) else "new"
            ] += 1
            action, reason, matched = match_order(record.data, phones, emails, held_rows)
            decisions.append(Decision(record, action, reason, matched))
            continue
        decisions.append(Decision(record, v.H_CREATED))
    if check_database:
        comparison = _comparison(export, customers, order_customers)
    result = Plan(store_ref, export, decisions, check_database, comparison)
    result.digest = _digest(result)
    return result


def _comparison(export: h.ExportSet, customers: dict, order_customers: Counter) -> dict:
    """Read-only overlap with the CRM (aggregates only)."""
    from apps.channel_sync.identity import clean_email, egyptian_phone

    phones = {p for c in customers.values() for p in [egyptian_phone(c["phone"])] if p}
    emails = {e for c in customers.values() for e in [clean_email(c["email"])] if e}
    owned_phones = {
        r[0]
        for r in _rows(
            "SELECT DISTINCT value FROM crm.contact_point WHERE kind = 'phone'"
            " AND status = 'active' AND value = ANY(%s)",
            [list(phones)],
        )
    }
    owned_emails = {
        r[0]
        for r in _rows(
            "SELECT DISTINCT value FROM crm.contact_point WHERE kind = 'email'"
            " AND status = 'active' AND value = ANY(%s)",
            [list(emails)],
        )
    }
    known = sum(
        1
        for c in customers.values()
        if (egyptian_phone(c["phone"]) in owned_phones) or (clean_email(c["email"]) in owned_emails)
    )
    handles = _kft_handles()
    product_handles = [r.source_key.strip().lower() for r in export.by_entity("product")]
    return {
        "customers_with_crm_phone_or_email": known,
        "customers_phones_normalised": len(phones),
        "customers_phones_in_crm": len(owned_phones),
        "customers_emails_in_crm": len(owned_emails),
        "orders_of_known_crm_customers": order_customers.get("with_known_crm_customer", 0),
        "products_same_handle_kent_fine_touch": sum(
            1 for x in product_handles if len(handles.get(x, [])) == 1
        ),
        "products_handle_ambiguous_kent_fine_touch": sum(
            1 for x in product_handles if len(handles.get(x, [])) > 1
        ),
    }


def statistics(p: Plan) -> dict:
    """Plan outcome (aggregates only)."""
    actions = Counter((d.record.entity, d.action, d.reason) for d in p.decisions)
    out: dict = {
        "store_ref": p.store_ref,
        "database_checked": p.database_checked,
        "files": p.manifest(),
        "skipped_files": p.export.skipped,
        "file_issues": dict(p.export.issues),
        "file_checks": p.export.checks,
        "decisions": {
            f"{e}:{a}{':' + r if r else ''}": n for (e, a, r), n in sorted(actions.items())
        },
        "comparison": p.comparison,
    }

    def total(decisions):
        return str(
            sum((d.record.data.get("total_price") or Decimal(0) for d in decisions), Decimal(0))
        )

    out["orders_to_import"] = len(p.by("order", v.H_CREATED))
    out["orders_to_import_total"] = total(p.by("order", v.H_CREATED))
    out["orders_linked_existing"] = len(p.by("order", v.H_LINKED))
    out["orders_linked_existing_total"] = total(p.by("order", v.H_LINKED))
    out["orders_held"] = len(p.by("order", v.H_HELD))
    out["orders_held_total"] = total(p.by("order", v.H_HELD))
    return json.loads(json.dumps(out, default=str))


# --- execution ----------------------------------------------------------------------------------
def _write(store: Store, record: h.Record) -> None:
    data = {k: x for k, x in record.data.items() if not k.startswith("_")}
    entity = record.entity
    if entity == "customer":
        ingest.customer(store, data)
    elif entity == "product":
        ingest.product(store, data)
    elif entity == "inventory_level":
        ingest.inventory_level(store, data)
    elif entity == "abandoned_checkout":
        ingest.checkout(store, data)
    elif entity == "discount":
        values = {k: x for k, x in data.items() if k != "id"}
        ingest._save(Discount, store, data["id"], values)  # noqa: SLF001
    elif entity == "order":
        ingest.order(store, data)
        Order.objects.filter(pk=ingest.key(store, data["id"])).update(
            tags=record.data.get("_tags") or [],
            discount_codes=record.data.get("_discount_codes") or [],
            shipping_method=record.data.get("_shipping_method") or "",
        )


def _closed_store(store_ref: str, *, name_ar: str, name_en: str, shop_domain: str) -> Store:
    store = Store.objects.select_for_update().filter(ref=store_ref).first()
    if store is None:
        try:
            with transaction.atomic():
                store = Store.objects.create(
                    ref=store_ref,
                    shop_domain=shop_domain,
                    name_ar=name_ar,
                    name_en=name_en,
                    currency="EGP",
                    status=v.STORE_CLOSED,
                    credential_ref=store_ref.upper()[:40],
                )
        except Exception as exc:
            raise DomainError(code="shopify_history_store_invalid") from exc
    if store.status != v.STORE_CLOSED or store.webhooks_enabled or store.sync_enabled:
        raise StoreNotClosed()
    return store


def _suggest_products(store: Store, batch: HistoryBatch, decisions: list[Decision]) -> Counter:
    """Suggest each imported product to the master product of the Kent Fine Touch product with the
    same handle (suggestions only; staff confirm)."""
    from apps.crm import review_services
    from apps.crm import vocabulary as cv
    from apps.crm.models import ChannelProductLink, MasterProduct

    outcome: Counter = Counter()
    handles = _kft_handles()
    for d in decisions:
        if d.record.entity != "product" or d.action != v.H_CREATED:
            continue
        matches = handles.get(d.record.source_key.strip().lower(), [])
        if len(matches) != 1:
            outcome["no_single_handle_match" if not matches else "ambiguous_handle"] += 1
            continue
        kft_id = matches[0]
        product_key = ingest.key(store, d.record.data["id"])
        evidence = {"signals": ["same_handle"], "kent_fine_touch_product": kft_id}
        existing = (
            ChannelProductLink.objects.filter(
                channel_id=cv.SOURCE_KENT_FINE_TOUCH,
                source_product_pk=kft_id,
                source_variant_pk="",
                link_status__in=(cv.LINK_CONFIRMED, cv.LINK_SUGGESTED),
            )
            .order_by("-link_status")  # suggested < confirmed alphabetically: confirmed first
            .first()
        )
        if existing is not None:
            master = existing.master_product
        else:
            p = d.record.data
            master = MasterProduct.objects.create(
                kind="set" if "set" in (p["product_type"] or "").lower() else "item",
                name_ar=p["title"][:300],
                name_en="",
                status=cv.MASTER_PROPOSED,
                created_by_reference="system:shopify_history",
            )
            HistoryRecord.objects.create(
                batch=batch,
                entity="master_product",
                source_key=d.record.source_key,
                target_key=str(master.pk),
                action=v.H_CREATED,
                content_hash=d.record.digest,
            )
            kft_link = review_services.suggest_link(
                master,
                channel=cv.SOURCE_KENT_FINE_TOUCH,
                product_pk=kft_id,
                score=1.0,
                evidence=evidence,
            )
            if kft_link is not None:
                HistoryRecord.objects.create(
                    batch=batch,
                    entity="product_link",
                    source_key=f"{cv.SOURCE_KENT_FINE_TOUCH}:{kft_id}",
                    target_key=str(kft_link.pk),
                    action=v.H_CREATED,
                    content_hash=d.record.digest,
                )
        link = review_services.suggest_link(
            master, channel=v.SOURCE, product_pk=product_key, score=1.0, evidence=evidence
        )
        if link is None:
            outcome["already_linked"] += 1
            continue
        HistoryRecord.objects.create(
            batch=batch,
            entity="product_link",
            source_key=d.record.source_key,
            target_key=str(link.pk),
            action=v.H_CREATED,
            content_hash=d.record.digest,
        )
        outcome["suggested_to_existing_master" if existing else "suggested_new_master"] += 1
    return outcome


def _show_channel() -> None:
    from apps.crm.models import SourceSystem

    SourceSystem.objects.filter(code=v.SOURCE, is_active=False).update(is_active=True)
    if not Store.objects.exclude(status__in=(v.STORE_CLOSED, v.STORE_DISABLED)).exists():
        SourceSystem.objects.filter(code=v.SOURCE).update(
            name_en=v.HISTORICAL_CHANNEL_NAME_EN, name_ar=v.HISTORICAL_CHANNEL_NAME_AR
        )


def reconcile(store: Store, expected: dict) -> dict:
    """Database aggregates of the store's copy and of its unified sales, compared with what the
    files and the plan expect. Returns {"ok", "checks": {name: {"expected", "actual"}}}."""
    live = {"store": store, "removed_at__isnull": True}
    order_keys = list(Order.objects.filter(**live).values_list("pk", flat=True))
    actual = {
        "customers": Customer.objects.filter(**live).count(),
        "products": Product.objects.filter(**live).count(),
        "variants": Variant.objects.filter(**live).count(),
        "images": Media.objects.filter(**live).count(),
        "inventory_levels": InventoryLevel.objects.filter(**live).count(),
        "orders": len(order_keys),
        "order_lines": OrderLine.objects.filter(**live).count(),
        "transactions": Transaction.objects.filter(**live).count(),
        "fulfillments": Fulfillment.objects.filter(**live).count(),
        "abandoned_checkouts": AbandonedCheckout.objects.filter(**live).count(),
        "discounts": Discount.objects.filter(**live).count(),
        "order_total": str(
            sum(
                (
                    o or Decimal(0)
                    for o in Order.objects.filter(**live).values_list("total_price", flat=True)
                ),
                Decimal(0),
            )
        ),
    }
    sale = _rows(
        "SELECT count(*), coalesce(sum(net_amount), 0) FROM unified.sale"
        " WHERE channel_code = 'shopify' AND source_pk = ANY(%s)",
        [order_keys],
    )[0]
    pay = _rows(
        "SELECT count(*), coalesce(sum(amount), 0) FROM unified.payment"
        " WHERE channel_code = 'shopify' AND sale_key = ANY(%s)",
        [["shopify:" + k for k in order_keys]],
    )[0]
    actual["unified_sales"] = sale[0]
    actual["unified_sales_net"] = str(Decimal(sale[1]).quantize(Decimal("0.01")))
    actual["unified_payments"] = pay[0]
    actual["unified_payments_amount"] = str(Decimal(pay[1]).quantize(Decimal("0.01")))
    checks = {k: {"expected": expected[k], "actual": actual[k]} for k in expected}
    ok = all(str(c["expected"]) == str(c["actual"]) for c in checks.values())
    return {"ok": ok, "checks": checks, "actual": actual}


def expected_counts(decisions: list[Decision]) -> dict:
    written = [d for d in decisions if d.action in WRITTEN]
    orders = [d.record.data for d in written if d.record.entity == "order"]
    products = [d.record.data for d in written if d.record.entity == "product"]
    customers = [d.record.data for d in written if d.record.entity == "customer"]
    money_in = [
        t for o in orders for t in o["transactions"] if t["kind"] in v.COUNTED_TRANSACTION_KINDS
    ]
    total = sum((o["total_price"] or Decimal(0) for o in orders), Decimal(0))
    return {
        "customers": len(customers),
        "products": len(products),
        "variants": sum(len(x["variants"]) for x in products),
        "images": sum(len(x["media"]) for x in products),
        "inventory_levels": sum(1 for d in written if d.record.entity == "inventory_level"),
        "orders": len(orders),
        "order_lines": sum(len(o["lines"]) for o in orders),
        "transactions": sum(len(o["transactions"]) for o in orders),
        "fulfillments": sum(len(o["fulfillments"]) for o in orders),
        "abandoned_checkouts": sum(1 for d in written if d.record.entity == "abandoned_checkout"),
        "discounts": sum(1 for d in written if d.record.entity == "discount"),
        "order_total": str(total.quantize(Decimal("0.01"))),
        "unified_sales": len(orders),
        "unified_sales_net": str(total.quantize(Decimal("0.01"))),
        "unified_payments": len(money_in),
        "unified_payments_amount": str(
            sum((t["amount"] or Decimal(0) for t in money_in), Decimal(0)).quantize(Decimal("0.01"))
        ),
    }


def execute(
    directory: Path,
    *,
    store_ref: str,
    expected_digest: str,
    approval_reference: str,
    actor_reference: str,
    name_ar: str,
    name_en: str,
    shop_domain: str,
) -> HistoryBatch:
    """Write the reviewed plan in one transaction. Any refusal or reconciliation difference rolls
    everything back."""
    if not (approval_reference or "").strip():
        raise DomainError(code="shopify_history_approval_required")
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK_KEY])
        store = _closed_store(store_ref, name_ar=name_ar, name_en=name_en, shop_domain=shop_domain)
        # A repeat of an executed plan: once written, the same files plan as "unchanged" and get
        # another digest, so recognise the executed digest before re-planning.
        if HistoryBatch.objects.filter(
            store=store, plan_digest=expected_digest, status=v.HISTORY_BATCH_COMPLETED
        ).exists():
            raise AlreadyImported()
        p = plan(directory, store_ref=store_ref, check_database=True)
        missing = [k for k in v.HISTORY_FILE_KINDS if k not in p.export.files]
        if missing:
            raise IncompleteExports(fields={"files": missing})
        if p.digest != expected_digest:
            raise PlanMismatch()
        batch = HistoryBatch.objects.create(
            store=store,
            parser_version=v.HISTORY_PARSER_VERSION,
            plan_digest=p.digest,
            manifest=p.manifest(),
            approval_reference=approval_reference.strip()[:200],
            actor_reference=(actor_reference or "system")[:200],
        )
        # Customers and products first (orders reference them), then everything else.
        rank = {
            "customer": 0,
            "product": 1,
            "inventory_level": 2,
            "discount": 3,
            "order": 4,
            "abandoned_checkout": 5,
        }
        for d in sorted(p.decisions, key=lambda d: rank[d.record.entity]):
            if d.action in (v.H_CREATED, v.H_UPDATED):
                _write(store, d.record)
            HistoryRecord.objects.create(
                batch=batch,
                entity=d.record.entity,
                source_key=d.record.source_key[:300],
                target_key=_target(store_ref, d.record) if d.record.data else "",
                action=d.action,
                reason=d.reason,
                matched_sale_keys=d.matched,
                content_hash=d.record.digest,
                payload=jsonable(d.record.data) if d.action == v.H_HELD else None,
            )
        links = _suggest_products(store, batch, p.decisions)
        _show_channel()
        identity = _identity()
        result = reconcile(store, expected_counts(p.decisions))
        if not result["ok"]:
            raise ReconciliationFailed()
        batch.statistics = {**statistics(p), "product_links": dict(links), "identity": identity}
        batch.reconciliation = result
        batch.save(update_fields=["statistics", "reconciliation"])
        audit.record(
            v.AUDIT_HISTORY_IMPORTED,
            system=True,
            target_type="shopify_store",
            target_id=str(store.pk),
            metadata={
                "batch": str(batch.pk),
                "plan_digest": p.digest,
                "approval": batch.approval_reference,
                "actor": batch.actor_reference,
                "orders_imported": len(p.by("order", v.H_CREATED)),
                "orders_linked_existing": len(p.by("order", v.H_LINKED)),
                "orders_held": len(p.by("order", v.H_HELD)),
            },
        )
    return batch


def _identity() -> dict:
    """B049/B042 identity resolution for the new records (links, new customers or reviews), then
    the lifecycle evaluation. Any failure aborts the import (nothing half-linked is kept)."""
    from apps.shopify import identity

    outcome = identity.after_changes()
    if outcome.get("identity_failed") or outcome.get("changes_failed"):
        raise Conflict(code="shopify_history_identity_failed")
    return dict(outcome)


# --- review of held orders ----------------------------------------------------------------------
def resolve_held(
    record_id, *, resolution: str, approval_reference: str, actor_reference: str
) -> HistoryRecord:
    """A Super Admin decision on a held order: `import` (a separate sale: written now, like the
    batch would have) or `duplicate` (the existing sale is the same one: never imported)."""
    if resolution not in v.HISTORY_RESOLUTIONS:
        raise DomainError(code="validation_error", fields={"resolution": ["invalid"]})
    if not (approval_reference or "").strip():
        raise DomainError(code="shopify_history_approval_required")
    with transaction.atomic():
        record = (
            HistoryRecord.objects.select_for_update()
            .select_related("batch__store")
            .filter(pk=record_id)
            .first()
        )
        if record is None or record.action != v.H_HELD:
            raise NotFound()
        if record.resolution or record.batch.status != v.HISTORY_BATCH_COMPLETED:
            raise Conflict(code="shopify_history_record_decided")
        store = record.batch.store
        if resolution == v.RESOLVE_IMPORT:
            data = restore(record.payload or {})
            _write(store, h.Record(record.entity, record.source_key, data))
        record.resolution = resolution
        record.resolved_at = timezone.now()
        record.resolved_by_reference = (actor_reference or "system")[:200]
        record.save(update_fields=["resolution", "resolved_at", "resolved_by_reference"])
        if resolution == v.RESOLVE_IMPORT:
            _identity()
            _reconcile_resolved(record.batch, data)
        audit.record(
            v.AUDIT_HISTORY_RECORD_RESOLVED,
            system=True,
            target_type="shopify_history_record",
            target_id=str(record.pk),
            metadata={
                "batch": str(record.batch_id),
                "resolution": resolution,
                "reason": record.reason,
                "approval": approval_reference.strip()[:200],
                "actor": record.resolved_by_reference,
            },
        )
    return record


def _reconcile_resolved(batch: HistoryBatch, data: dict) -> None:
    """A held order imported later joins the batch's expected figures; the store is reconciled
    again and any difference rolls the decision back."""
    added = expected_counts([Decision(h.Record("order", "", data), v.H_CREATED)])
    expected = {}
    for key, check in (batch.reconciliation.get("checks") or {}).items():
        before = check["expected"]
        if isinstance(before, str):
            expected[key] = str(
                (Decimal(before) + Decimal(added.get(key, "0"))).quantize(Decimal("0.01"))
            )
        else:
            expected[key] = before + int(added.get(key, 0))
    result = reconcile(batch.store, expected)
    if not result["ok"]:
        raise ReconciliationFailed(fields={"checks": result["checks"]})
    result["resolved_imports"] = int(batch.reconciliation.get("resolved_imports", 0)) + 1
    batch.reconciliation = jsonable(result)
    batch.save(update_fields=["reconciliation"])


# --- owner-approved historical recognition (SH-14) ----------------------------------------------
def recognition_preview(store_ref: str) -> dict:
    """Read-only: what `recognise` would do for the closed store (aggregates only), and the
    figures with and without the recognition (financial facts, "simulate")."""
    from apps.business import finance

    store = Store.objects.filter(ref=store_ref).first()
    if store is None:
        raise NotFound()
    if store.status != v.STORE_CLOSED:
        raise Conflict(code="shopify_recognition_store_not_closed")
    eligible = _eligible_orders(store)
    already = set(
        HistoryRecognition.objects.filter(store=store, voided_at__isnull=True).values_list(
            "order_key", flat=True
        )
    )
    out = {
        "store": store.ref,
        "eligible_orders": len(eligible),
        "eligible_total": str(sum((a or Decimal(0) for _, a in eligible), Decimal(0))),
        "already_recognised": len(already),
        "to_recognise": len([k for k, _ in eligible if k not in already]),
    }
    for label, mode in (("without", "none"), ("with", "simulate")):
        row = _rows(
            # SQL built only from module constants, never input.
            f"""SELECT count(*) FILTER (WHERE f.financial_class = 'confirmed'),
                coalesce(sum(f.net_amount) FILTER (WHERE f.financial_class = 'confirmed'), 0),
                coalesce(sum(f.collected_amount) FILTER (WHERE f.financial_class = 'confirmed'), 0),
            coalesce(sum(f.receivable_amount) FILTER (WHERE f.financial_class = 'confirmed'), 0),
                count(DISTINCT f.customer_id) FILTER (WHERE f.is_purchase)
                  FROM {finance.facts_sql(recognitions=mode)} f
                 WHERE f.source_system = 'shopify' AND f.source_pk LIKE %s AND NOT f.is_test""",  # noqa: S608
            [f"{store.ref}:%"],
        )[0]
        out[f"confirmed_{label}"] = {
            "sales": row[0],
            "value": str(row[1]),
            "collected": str(row[2]),
            "receivable": str(row[3]),
            "buyers": row[4],
        }
    return out


def _eligible_orders(store: Store) -> list[tuple[str, Decimal | None]]:
    from apps.business import finance

    return [
        (sale_key.split(":", 1)[1], net)
        for sale_key, net in _rows(
            f"SELECT e.sale_key, s.net_amount FROM ({finance.ELIGIBLE_RECOGNITION_SQL}) e"  # noqa: S608
            " JOIN unified.sale s ON s.sale_key = e.sale_key"
            " WHERE e.sale_key LIKE %s ORDER BY e.sale_key",
            [f"{v.SOURCE}:{store.ref}:%"],
        )
    ]


def recognise(store_ref: str, *, approval_reference: str, actor_reference: str) -> dict:
    """Record the owner-approved recognition (SH-14) of every eligible order of the closed store
    not yet recognised, in one transaction, then re-evaluate the lifecycle of their customers.
    Idempotent: a second run recognises nothing. Never for an active store."""
    from apps.business import lifecycle

    if not (approval_reference or "").strip():
        raise DomainError(code="shopify_history_approval_required")
    with transaction.atomic():
        store = Store.objects.select_for_update().filter(ref=store_ref).first()
        if store is None:
            raise NotFound()
        if store.status != v.STORE_CLOSED:
            raise Conflict(code="shopify_recognition_store_not_closed")
        already = set(
            HistoryRecognition.objects.filter(store=store, voided_at__isnull=True).values_list(
                "order_key", flat=True
            )
        )
        created = [
            HistoryRecognition(
                store=store,
                order_key=key,
                sale_key=f"{v.SOURCE}:{key}",
                net_amount=net,
                approval_reference=approval_reference.strip()[:200],
                recognised_by_reference=(actor_reference or "system")[:200],
            )
            for key, net in _eligible_orders(store)
            if key not in already
        ]
        HistoryRecognition.objects.bulk_create(created)
        total = sum((r.net_amount or Decimal(0) for r in created), Decimal(0))
        audit.record(
            v.AUDIT_HISTORY_RECOGNISED,
            system=True,
            target_type="shopify_store",
            target_id=str(store.pk),
            metadata={
                "recognised": len(created),
                "total": str(total),
                "basis": v.RECOGNITION_BASIS,
                "approval": approval_reference.strip()[:200],
                "actor": (actor_reference or "system")[:200],
            },
        )
        customers = _recognised_customers([r.sale_key for r in created])
    life = lifecycle.qualify_safely(customer_ids=customers) if customers else {}
    return {
        "recognised": len(created),
        "total": str(total),
        "already_recognised": len(already),
        "lifecycle": dict(life),
    }


def _recognised_customers(sale_keys: list[str]) -> list:
    if not sale_keys:
        return []
    return [
        cid
        for (cid,) in _rows(
            "SELECT DISTINCT customer_id FROM unified.sale"
            " WHERE sale_key = ANY(%s) AND customer_id IS NOT NULL",
            [sale_keys],
        )
    ]


def void_recognition(
    store_ref: str, *, reason: str, approval_reference: str, actor_reference: str
) -> dict:
    """Withdraw every active recognition of the store (audited; rows kept). Lifecycle stages
    are never downgraded automatically (B042): the customer profile shows when a stage is no
    longer backed by purchases."""
    if not (reason or "").strip() or not (approval_reference or "").strip():
        raise DomainError(code="shopify_history_approval_required")
    with transaction.atomic():
        store = Store.objects.select_for_update().filter(ref=store_ref).first()
        if store is None:
            raise NotFound()
        count = HistoryRecognition.objects.filter(store=store, voided_at__isnull=True).update(
            voided_at=timezone.now(),
            void_reason=reason.strip()[:300],
            voided_by_reference=(actor_reference or "system")[:200],
        )
        audit.record(
            v.AUDIT_HISTORY_RECOGNITION_VOIDED,
            system=True,
            target_type="shopify_store",
            target_id=str(store.pk),
            metadata={
                "voided": count,
                "reason": reason.strip()[:300],
                "approval": approval_reference.strip()[:200],
                "actor": (actor_reference or "system")[:200],
            },
        )
    return {"voided": count}


# --- reversal -----------------------------------------------------------------------------------
CHILDREN = {
    "customer": ((Address, "customer_key"),),
    "product": ((Variant, "product_key"), (Media, "product_key")),
    "order": (
        (OrderLine, "order_key"),
        (Transaction, "order_key"),
        (Fulfillment, "order_key"),
    ),
}


def revert(batch_id, *, approval_reference: str, actor_reference: str) -> dict:
    """Undo a batch without deleting anything from the copy: what it created (or a held order it
    later imported) is tombstoned, so every view drops it; still-pending product suggestions it
    created are withdrawn (rejected) and its proposed master products retired. Records it only
    updated keep their newer content (reported). CRM customers created by the identity rules are
    kept (their links point to removed records)."""
    from apps.crm import vocabulary as cv
    from apps.crm.models import ChannelProductLink, MasterProduct

    if not (approval_reference or "").strip():
        raise DomainError(code="shopify_history_approval_required")
    now = timezone.now()
    outcome: Counter = Counter()
    with transaction.atomic():
        batch = HistoryBatch.objects.select_for_update().filter(pk=batch_id).first()
        if batch is None:
            raise NotFound()
        if batch.status != v.HISTORY_BATCH_COMPLETED:
            raise Conflict(code="shopify_history_batch_not_completed")
        records = list(batch.records.all())
        for r in records:
            if r.entity in MODELS and (r.action == v.H_CREATED or r.resolution == v.RESOLVE_IMPORT):
                model = MODELS[r.entity]
                outcome[f"{r.entity}:tombstoned"] += model.objects.filter(
                    pk=r.target_key, removed_at__isnull=True
                ).update(removed_at=now)
                for child, parent in CHILDREN.get(r.entity, ()):
                    child.objects.filter(**{parent: r.target_key}, removed_at__isnull=True).update(
                        removed_at=now
                    )
            elif r.entity in MODELS and r.action == v.H_UPDATED:
                outcome[f"{r.entity}:updated_kept"] += 1
        # A recognised order removed by the reversal loses its recognition (rows kept, voided).
        removed_orders = [
            r.target_key
            for r in records
            if r.entity == "order" and (r.action == v.H_CREATED or r.resolution == v.RESOLVE_IMPORT)
        ]
        voided = HistoryRecognition.objects.filter(
            order_key__in=removed_orders, voided_at__isnull=True
        ).update(
            voided_at=now,
            void_reason="history batch reverted",
            voided_by_reference=(actor_reference or "system")[:200],
        )
        if voided:
            outcome["recognition:voided"] += voided
        for r in records:
            if r.entity == "product_link":
                withdrawn = ChannelProductLink.objects.filter(
                    pk=r.target_key, link_status=cv.LINK_SUGGESTED
                ).update(
                    link_status=cv.LINK_REJECTED,
                    decided_by_reference=REVERT_ACTOR,
                    decided_at=now,
                    updated_at=now,
                )
                outcome["product_link:withdrawn" if withdrawn else "product_link:decided_kept"] += 1
        for r in records:
            if r.entity == "master_product":
                retired = (
                    MasterProduct.objects.filter(pk=r.target_key, status=cv.MASTER_PROPOSED)
                    .exclude(channel_links__link_status=cv.LINK_CONFIRMED)
                    .update(status=cv.MASTER_RETIRED, updated_at=now)
                )
                outcome["master_product:retired" if retired else "master_product:kept"] += 1
        batch.status = v.HISTORY_BATCH_REVERTED
        batch.reverted_at = now
        batch.reverted_by_reference = (actor_reference or "system")[:200]
        batch.save(update_fields=["status", "reverted_at", "reverted_by_reference"])
        audit.record(
            v.AUDIT_HISTORY_REVERTED,
            system=True,
            target_type="shopify_history_batch",
            target_id=str(batch.pk),
            metadata={
                "approval": approval_reference.strip()[:200],
                "actor": batch.reverted_by_reference,
                **dict(outcome),
            },
        )
    return dict(outcome)
