# ruff: noqa: E501, S608  -- SQL text is built from module constants only.
"""Controlled Super Admin cleanup of explicitly selected UAT records (final B042 owner decision,
owner prompt "Complete the final targeted corrections to B042", 2026-12-28).

Every incoming record is an ordinary business record: nothing is classified as a test
automatically. After acceptance testing, a Super Admin (`business.uat_cleanup`) may remove
records they explicitly select from the business figures:

1. `preview(records)` — read-only: each selected record, what blocks it (dependency checks), the
   warnings, the exact impact on the figures and a confirmation token over the selection and the
   state it was previewed in.
2. `apply(records, reason, token)` — refused when anything blocks or the token no longer matches
   (something changed since the preview). One transaction: one `business_uat_cleanup` row per
   record (the audit evidence), selected customers are archived through the normal CRM
   operation, and one audit event. From then on unified.0006 reads the sales, their payments and
   the quotation requests as `is_test`, so every figure, list, report, export and lifecycle
   evaluation that already excludes test records excludes them.
3. `restore(batch_id, reason)` — brings a batch back (rows are kept and marked restored; the
   customers it archived are restored when still archived).

Never: deleting anything (the records stay in their source system and in the CRM), touching a
website, cleaning imported historical sales (refused: they are the approved baseline), cleaning a
customer while records of that customer that count in the figures stay selected out, running
automatically, or running against production without the owner's approval of that run.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from decimal import Decimal
from uuid import UUID

from django.db import connection, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.business import finance
from apps.business.models import (
    UAT_KIND_CUSTOMER,
    UAT_KIND_QUOTE_REQUEST,
    UAT_KIND_SALE,
    UAT_KINDS,
    UAT_REASON_MAX,
    UAT_REASON_MIN,
    UatCleanup,
)
from apps.core.errors import Conflict, DomainError
from apps.core.request_context import RequestContext
from apps.crm import services as crm
from apps.crm import vocabulary as cv

MAX_RECORDS = 500
TABLE = "public.business_uat_cleanup"

_SALE = """
SELECT s.sale_key, s.source_system, s.customer_id, s.financial_class, s.net_amount,
       s.collected_amount, s.receivable_amount, s.is_purchase, s.currency, s.is_test
  FROM {facts} s WHERE s.sale_key = ANY(%(keys)s)"""

_QUOTE = """
SELECT q.quote_key, q.customer_id, q.opportunity_id, q.is_test
  FROM unified.quote_request q WHERE q.quote_key = ANY(%(keys)s)"""

_CUSTOMER = """
SELECT c.id, c.status, c.version, c.lifecycle_stage,
       (SELECT count(*) FROM unified.sale s WHERE s.customer_id = c.id
           AND s.source_system = 'historical_import')::int AS historical_sales,
       coalesce((SELECT array_agg(s.sale_key ORDER BY s.sale_key) FROM unified.sale s
                  WHERE s.customer_id = c.id AND s.source_system <> 'historical_import'
                    AND NOT s.is_test), '{}') AS sales,
       coalesce((SELECT array_agg(q.quote_key ORDER BY q.quote_key) FROM unified.quote_request q
                  WHERE q.customer_id = c.id AND NOT q.is_test), '{}') AS quote_requests
  FROM crm.customer c WHERE c.id::text = ANY(%(keys)s)"""

# Engagement Center work that stays in the customer's history after a cleanup (shown, never
# changed). Skipped when the table does not exist yet.
_WORK = (
    (
        "opportunities",
        "public.leads_opportunity",
        "SELECT count(*) FROM public.leads_opportunity WHERE customer_id = %(id)s",
    ),
    (
        "quotations",
        "public.orders_quotation",
        "SELECT count(*) FROM public.orders_quotation WHERE customer_id = %(id)s",
    ),
    (
        "reservations",
        "public.orders_reservation",
        "SELECT count(*) FROM public.orders_reservation WHERE customer_id = %(id)s",
    ),
    (
        "service_cases",
        "public.orders_service_case",
        "SELECT count(*) FROM public.orders_service_case WHERE customer_id = %(id)s",
    ),
    (
        # Unified sales workspace outcomes (B043, orders.0003).
        "sales_interactions",
        "public.orders_sales_interaction",
        "SELECT count(*) FROM public.orders_sales_interaction WHERE customer_id = %(id)s",
    ),
    (
        "notes",
        "public.business_customer_note",
        "SELECT count(*) FROM public.business_customer_note WHERE customer_id = %(id)s AND deleted_at IS NULL",
    ),
)


def _rows(sql: str, params: dict) -> list[dict]:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        names = [d.name for d in cursor.description]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def _table_exists(table: str) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [table])
        return bool(cursor.fetchone()[0])


def normalise(records) -> list[tuple[str, str]]:
    """[(kind, key)] without duplicates, in a stable order; refuses unknown kinds and oversize."""
    if not isinstance(records, list) or not records:
        raise DomainError(code="records_required", fields={"records": ["required"]})
    if len(records) > MAX_RECORDS:
        raise DomainError(code="too_many_records", fields={"records": [str(MAX_RECORDS)]})
    seen: set[tuple[str, str]] = set()
    for item in records:
        kind = str((item or {}).get("kind", "")).strip()
        key = str((item or {}).get("key", "")).strip()
        if kind not in UAT_KINDS or not key or len(key) > 200:
            raise DomainError(code="invalid_record", fields={"records": ["invalid"]})
        if kind == UAT_KIND_CUSTOMER:
            try:
                key = str(UUID(key))
            except ValueError as exc:
                raise DomainError(code="invalid_record", fields={"records": ["invalid"]}) from exc
        seen.add((kind, key))
    return sorted(seen)


def _customer_work(customer_id) -> dict[str, int]:
    counts: dict[str, int] = {}
    with connection.cursor() as cursor:
        for name, table, sql in _WORK:
            cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [table])
            if not cursor.fetchone()[0]:
                continue
            cursor.execute(sql, {"id": str(customer_id)})
            counts[name] = int(cursor.fetchone()[0])
    return counts


def preview(records) -> dict:
    """Read-only. `blockers` empty → `apply` accepts the same selection with `confirmation_token`."""
    selection = normalise(records)
    keys = {kind: [k for kd, k in selection if kd == kind] for kind in UAT_KINDS}
    installed = _table_exists(TABLE)
    items: list[dict] = []
    blockers: list[dict] = []
    warnings: list[dict] = []

    sales = {
        r["sale_key"]: r
        for r in (
            _rows(_SALE.format(facts=finance.facts_sql()), {"keys": keys[UAT_KIND_SALE]})
            if keys[UAT_KIND_SALE]
            else []
        )
    }
    quotes = {
        r["quote_key"]: r
        for r in (
            _rows(_QUOTE, {"keys": keys[UAT_KIND_QUOTE_REQUEST]})
            if keys[UAT_KIND_QUOTE_REQUEST]
            else []
        )
    }
    customers = {
        str(r["id"]): r
        for r in (
            _rows(_CUSTOMER, {"keys": keys[UAT_KIND_CUSTOMER]}) if keys[UAT_KIND_CUSTOMER] else []
        )
    }
    selected_sales = set(keys[UAT_KIND_SALE])
    selected_quotes = set(keys[UAT_KIND_QUOTE_REQUEST])

    totals = {
        "sales": 0,
        "order_value": Decimal(0),
        "confirmed_sales": 0,
        "confirmed_sales_value": Decimal(0),
        "collected_value": Decimal(0),
        "receivables_value": Decimal(0),
        "purchases": 0,
        "quote_requests": 0,
        "customers": 0,
    }
    state: list = []

    def block(kind, key, code):
        blockers.append({"kind": kind, "key": key, "code": code})

    for kind, key in selection:
        item: dict = {"kind": kind, "key": key}
        if kind == UAT_KIND_SALE:
            row = sales.get(key)
            if key.startswith(f"{finance.HISTORICAL}:"):
                block(kind, key, "historical_record")
            elif row is None:
                block(kind, key, "not_found")
            elif row["is_test"]:
                block(kind, key, "already_cleaned")
            else:
                item.update(
                    source_system=row["source_system"],
                    financial_class=row["financial_class"],
                    net_amount=row["net_amount"],
                    collected_amount=row["collected_amount"],
                    currency=row["currency"],
                    customer_id=row["customer_id"],
                )
                totals["sales"] += 1
                totals["order_value"] += row["net_amount"] or 0
                if row["financial_class"] == finance.CONFIRMED:
                    totals["confirmed_sales"] += 1
                    totals["confirmed_sales_value"] += row["net_amount"] or 0
                    totals["receivables_value"] += row["receivable_amount"] or 0
                if (row["collected_amount"] or 0) > 0:
                    totals["collected_value"] += row["collected_amount"]
                    warnings.append({"kind": kind, "key": key, "code": "has_collected_money"})
                if row["is_purchase"]:
                    totals["purchases"] += 1
                state.append(
                    (
                        kind,
                        key,
                        row["financial_class"],
                        str(row["net_amount"]),
                        str(row["collected_amount"]),
                    )
                )
        elif kind == UAT_KIND_QUOTE_REQUEST:
            row = quotes.get(key)
            if row is None:
                block(kind, key, "not_found")
            elif row["is_test"]:
                block(kind, key, "already_cleaned")
            else:
                item.update(
                    customer_id=row["customer_id"],
                    has_opportunity=row["opportunity_id"] is not None,
                )
                if row["opportunity_id"] is not None:
                    warnings.append({"kind": kind, "key": key, "code": "has_opportunity"})
                totals["quote_requests"] += 1
                state.append((kind, key, str(row["opportunity_id"])))
        else:
            row = customers.get(key)
            if row is None:
                block(kind, key, "not_found")
                items.append(item)
                continue
            if (
                installed
                and UatCleanup.objects.filter(
                    record_kind=UAT_KIND_CUSTOMER, record_key=key, restored_at__isnull=True
                ).exists()
            ):
                block(kind, key, "already_cleaned")
            if row["status"] == cv.MERGED:
                block(kind, key, "customer_merged")
            if row["historical_sales"]:
                block(kind, key, "customer_has_historical_sales")
            unselected_sales = [k for k in row["sales"] if k not in selected_sales]
            unselected_quotes = [k for k in row["quote_requests"] if k not in selected_quotes]
            if unselected_sales or unselected_quotes:
                block(kind, key, "customer_has_unselected_records")
            work = _customer_work(row["id"])
            if any(work.values()):
                warnings.append(
                    {"kind": kind, "key": key, "code": "customer_has_engagement_history"}
                )
            item.update(
                status=row["status"],
                lifecycle_stage=row["lifecycle_stage"],
                unselected_sales=len(unselected_sales),
                unselected_quote_requests=len(unselected_quotes),
                engagement_history=work,
            )
            totals["customers"] += 1
            state.append((kind, key, row["status"], row["version"]))
        items.append(item)
    if not installed:
        blockers.append({"kind": "", "key": "", "code": "cleanup_not_installed"})
    token = hashlib.sha256(
        json.dumps({"selection": selection, "state": state}, default=str, sort_keys=True).encode()
    ).hexdigest()
    return {
        "records": items,
        "blockers": blockers,
        "warnings": warnings,
        "impact": totals,
        "confirmation_token": token,
    }


def validate_reason(reason: str) -> str:
    reason = (reason or "").strip()
    if len(reason) < UAT_REASON_MIN:
        raise DomainError(code="reason_required", fields={"reason": ["reason_required"]})
    if len(reason) > UAT_REASON_MAX:
        raise DomainError(code="too_long", fields={"reason": [str(UAT_REASON_MAX)]})
    return reason


def apply(
    records, *, reason: str, confirmation_token: str, actor, context: RequestContext | None = None
) -> dict:
    """Remove the previewed selection from the business figures (nothing is deleted)."""
    reason = validate_reason(reason)
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(f"LOCK TABLE {TABLE} IN SHARE ROW EXCLUSIVE MODE")
        check = preview(records)
        if check["blockers"]:
            raise DomainError(
                code=check["blockers"][0]["code"], fields={"records": check["blockers"]}
            )
        if check["confirmation_token"] != (confirmation_token or ""):
            raise Conflict(code="preview_changed")
        batch = uuid.uuid7()
        archived: list[str] = []
        for item in check["records"]:
            impact = {k: v for k, v in item.items() if k not in ("kind", "key")}
            if item["kind"] == UAT_KIND_CUSTOMER and item.get("status") == cv.ACTIVE:
                version = _customer_version(item["key"])
                crm.archive_customer(
                    UUID(item["key"]), expected_version=version, actor=actor, context=context
                )
                impact["archived_by_cleanup"] = True
                archived.append(item["key"])
            UatCleanup.objects.create(
                batch_id=batch,
                record_kind=item["kind"],
                record_key=item["key"],
                reason=reason,
                impact=json.loads(json.dumps(impact, default=str)),
                cleaned_by=actor,
            )
        audit.record(
            "business.uat_records_cleaned",
            actor=actor,
            target_type="business.uat_cleanup",
            target_id=str(batch),
            context=context,
            metadata={
                "batch_id": str(batch),
                "reason": reason,
                "records": len(check["records"]),
                "customers_archived": len(archived),
                "impact": json.loads(json.dumps(check["impact"], default=str)),
            },
        )
    return {"batch_id": batch, "records": len(check["records"]), "impact": check["impact"]}


def _customer_version(customer_id: str) -> int:
    with connection.cursor() as cursor:
        cursor.execute("SELECT version FROM crm.customer WHERE id = %s", [customer_id])
        return int(cursor.fetchone()[0])


def restore(batch_id, *, reason: str, actor, context: RequestContext | None = None) -> dict:
    """Bring one cleanup batch back into the figures (rows kept, marked restored)."""
    reason = validate_reason(reason)
    with transaction.atomic():
        rows = list(
            UatCleanup.objects.select_for_update().filter(
                batch_id=batch_id, restored_at__isnull=True
            )
        )
        if not rows:
            raise DomainError(code="cleanup_batch_not_found")
        restored_customers = 0
        now = timezone.now()
        for row in rows:
            if row.record_kind == UAT_KIND_CUSTOMER and (row.impact or {}).get(
                "archived_by_cleanup"
            ):
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT status, version FROM crm.customer WHERE id = %s", [row.record_key]
                    )
                    status, version = cursor.fetchone()
                if status == cv.ARCHIVED:
                    crm.restore_customer(
                        UUID(row.record_key), expected_version=version, actor=actor, context=context
                    )
                    restored_customers += 1
            row.restored_at = now
            row.restored_by = actor
            row.restore_reason = reason
            row.save(update_fields=["restored_at", "restored_by", "restore_reason"])
        audit.record(
            "business.uat_records_restored",
            actor=actor,
            target_type="business.uat_cleanup",
            target_id=str(batch_id),
            context=context,
            metadata={
                "batch_id": str(batch_id),
                "reason": reason,
                "records": len(rows),
                "customers_restored": restored_customers,
            },
        )
    return {"batch_id": batch_id, "records": len(rows), "customers_restored": restored_customers}


def batches() -> list[dict]:
    """Cleanup batches, newest first (counts per kind; no personal data)."""
    if not _table_exists(TABLE):
        return []
    return _rows(
        f"""SELECT u.batch_id, min(u.cleaned_at) AS cleaned_at, min(u.reason) AS reason,
                   (count(*) FILTER (WHERE u.record_kind = '{UAT_KIND_SALE}'))::int AS sales,
                   (count(*) FILTER (WHERE u.record_kind = '{UAT_KIND_QUOTE_REQUEST}'))::int AS quote_requests,
                   (count(*) FILTER (WHERE u.record_kind = '{UAT_KIND_CUSTOMER}'))::int AS customers,
                   bool_and(u.restored_at IS NOT NULL) AS restored
              FROM {TABLE} u GROUP BY u.batch_id ORDER BY min(u.cleaned_at) DESC""",
        {},
    )
