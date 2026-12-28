# ruff: noqa: E501, S608  -- SQL text is built from module constants only.
"""Owner-approved historical payment settlement (final B042 owner decision, owner prompt
"Complete the final targeted corrections to B042", 2026-12-28).

The owner approved treating imported historical sales with an outstanding (unpaid) or unknown
payment status as paid for the historical business baseline. This module is the only writer of
`business_historical_settlement` and is driven by `manage.py historical_settlement`:

- `impact()` — read-only: the eligible sales and the exact financial figures before and after
  the settlement (the same finance rules, computed once without and once with every eligible
  sale settled), plus the checks that nothing is counted twice and that the purchase
  classification does not change.
- `apply()` — one transaction, owner-approved run only: one row per eligible sale not yet
  settled, refused unless the caller repeats the count and total it reviewed in the preview (so
  a change since the preview stops the run), one audit event.
- `void_batch()` — correction: voids every active row of one batch (rows are kept); the sales
  return to their imported payment status in every figure.

What it never does: modify an imported sale or its payment status; create a payment record,
gateway transaction, receipt, staff or employee verification or payment date; touch website or
native orders or any future transaction (eligibility is `finance.SETTLEMENT_ELIGIBLE`: imported
historical sales only). Every figure reports settled money under its own evidence basis
`historical_settlement`.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from django.db import connection, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.business import finance
from apps.business.models import HistoricalSettlement
from apps.core.errors import Conflict, DomainError

REASON_MIN = 10
APPROVAL_MIN = 10

_PENDING = f"""
SELECT e.sale_key, e.sale_id, coalesce(e.source_payment_status, '') AS original_payment_status,
       e.net_amount, coalesce(e.currency, '') AS currency
  FROM ({finance.ELIGIBLE_SETTLEMENT_SQL}) e
 WHERE NOT EXISTS (SELECT 1 FROM public.{finance.SETTLEMENT_TABLE} t
                    WHERE t.sale_id = e.sale_id AND t.voided_at IS NULL)
 ORDER BY e.sale_key"""

_PENDING_BEFORE_TABLE = f"""
SELECT e.sale_key, e.sale_id, coalesce(e.source_payment_status, '') AS original_payment_status,
       e.net_amount, coalesce(e.currency, '') AS currency
  FROM ({finance.ELIGIBLE_SETTLEMENT_SQL}) e ORDER BY e.sale_key"""


def _rows(sql: str, params=None) -> list[dict]:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        names = [d.name for d in cursor.description]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def pending() -> list[dict]:
    """Eligible imported sales without an active settlement (identifiers stay server-side)."""
    return _rows(_PENDING if finance.settlements_ready() else _PENDING_BEFORE_TABLE)


def _totals(settlements: str) -> dict:
    facts = finance.facts_sql(settlements=settlements)
    by_class = _rows(
        f"""SELECT s.financial_class, count(*)::int AS records,
                   coalesce(sum(s.net_amount), 0) AS net_amount,
                   coalesce(sum(s.collected_amount), 0) AS collected_amount,
                   coalesce(sum(s.receivable_amount), 0) AS receivable_amount
              FROM {facts} s WHERE NOT s.is_test GROUP BY 1 ORDER BY 1"""
    )
    by_basis = _rows(
        f"""SELECT coalesce(s.collection_basis, 'none') AS collection_basis, count(*)::int AS records,
                   coalesce(sum(s.collected_amount), 0) AS collected_amount
              FROM {facts} s WHERE NOT s.is_test AND s.financial_class = 'confirmed'
             GROUP BY 1 ORDER BY 1"""
    )
    historical = _rows(
        f"""SELECT count(*)::int AS historical_sales,
                   (count(*) FILTER (WHERE s.financial_class = 'confirmed'))::int AS confirmed,
                   coalesce(sum(s.net_amount) FILTER (WHERE s.financial_class = 'confirmed'), 0) AS confirmed_value,
                   coalesce(sum(s.collected_amount) FILTER (WHERE s.collected_amount > 0), 0) AS collected_value,
                   (count(*) FILTER (WHERE s.financial_class = 'payment_unknown'))::int AS payment_unknown,
                   coalesce(sum(s.net_amount) FILTER (WHERE s.financial_class = 'payment_unknown'), 0) AS payment_unknown_value,
                   (count(*) FILTER (WHERE s.financial_class = 'not_paid'))::int AS not_paid,
                   coalesce(sum(s.net_amount) FILTER (WHERE s.financial_class = 'not_paid'), 0) AS not_paid_value,
                   (count(*) FILTER (WHERE s.is_purchase))::int AS purchases,
                   (count(*) FILTER (WHERE s.is_historical_settlement))::int AS settled,
                   coalesce(sum(s.collected_amount) FILTER (WHERE s.is_historical_settlement), 0) AS settled_value
              FROM {facts} s WHERE NOT s.is_test AND s.source_system = '{finance.HISTORICAL}'"""
    )[0]
    payments = _rows(
        f"""SELECT coalesce(p.verification, 'not_collected') AS verification, count(*)::int AS records,
                   coalesce(sum(p.amount), 0) AS amount
              FROM {finance.payment_facts_sql(settlements=settlements)} p
             WHERE NOT p.is_test AND p.kind = 'payment' AND p.collected
             GROUP BY 1 ORDER BY 1"""
    )
    return {
        "financial_totals_by_class": by_class,
        "confirmed_collections_by_basis": by_basis,
        "historical": historical,
        "payment_collections_by_verification": payments,
    }


def impact() -> dict:
    """Read-only before/after of the settlement. `before` = the figures now (active settlement
    rows only, none before the first run); `after` = every eligible sale settled."""
    rows = pending()
    by_status: dict[str, dict] = {}
    for row in rows:
        item = by_status.setdefault(
            row["original_payment_status"] or "unknown", {"sales": 0, "net_amount": Decimal(0)}
        )
        item["sales"] += 1
        item["net_amount"] += row["net_amount"] or 0
    currencies = sorted({row["currency"] or "not_recorded" for row in rows})
    before = _totals("none" if not finance.settlements_ready() else None)
    after = _totals("simulate")
    checks = {
        # A sale settled twice or a paid sale settled would change these; both must hold.
        "purchases_unchanged": before["historical"]["purchases"]
        == after["historical"]["purchases"],
        "settled_equals_eligible": after["historical"]["settled"]
        == before["historical"]["settled"] + len(rows),
        "no_paid_sale_eligible": not any(
            r["original_payment_status"] in ("paid", "returned") for r in rows
        ),
    }
    return {
        "eligible_sales": len(rows),
        "eligible_net_amount": sum((r["net_amount"] or 0 for r in rows), Decimal(0)),
        "eligible_by_imported_status": by_status,
        "currencies": currencies,
        "before": before,
        "after": after,
        "checks": checks,
        "table_installed": finance.settlements_ready(),
    }


def apply(
    *,
    actor,
    approval_reference: str,
    reason: str,
    expected_count: int,
    expected_total: Decimal,
) -> dict:
    """Owner-approved run: settle every eligible imported sale not yet settled. Refused unless
    `expected_count` and `expected_total` repeat the reviewed preview exactly."""
    approval_reference = (approval_reference or "").strip()
    reason = (reason or "").strip()
    if len(approval_reference) < APPROVAL_MIN or len(approval_reference) > 300:
        raise DomainError(code="approval_reference_required")
    if len(reason) < REASON_MIN or len(reason) > 500:
        raise DomainError(code="reason_required")
    if actor is None or not getattr(actor, "is_active", False):
        raise DomainError(code="actor_required")
    if not finance.settlements_ready():
        raise DomainError(code="settlement_not_installed")
    with transaction.atomic():
        with connection.cursor() as cursor:
            # One run at a time; concurrent runs or voids wait instead of double-settling.
            cursor.execute(
                f"LOCK TABLE public.{finance.SETTLEMENT_TABLE} IN SHARE ROW EXCLUSIVE MODE"
            )
        rows = pending()
        total = sum((r["net_amount"] or 0 for r in rows), Decimal(0))
        if len(rows) != expected_count or total != Decimal(str(expected_total)):
            raise Conflict(
                code="settlement_preview_changed",
                fields={"eligible_sales": [str(len(rows))], "eligible_net_amount": [str(total)]},
            )
        batch = uuid.uuid7()
        HistoricalSettlement.objects.bulk_create(
            [
                HistoricalSettlement(
                    batch_id=batch,
                    sale_id=r["sale_id"],
                    sale_key=r["sale_key"],
                    original_payment_status=r["original_payment_status"][:30],
                    amount=r["net_amount"],
                    currency=(r["currency"] or "")[:3],
                    approval_reference=approval_reference,
                    reason=reason,
                    settled_by=actor,
                )
                for r in rows
            ]
        )
        audit.record(
            "business.historical_settlement_applied",
            actor=actor,
            target_type="business.historical_settlement",
            target_id=str(batch),
            metadata={
                "batch_id": str(batch),
                "sales": len(rows),
                "net_amount": str(total),
                "approval_reference": approval_reference,
                "reason": reason,
            },
        )
    return {"batch_id": batch, "sales": len(rows), "net_amount": total}


def void_batch(batch_id, *, actor, reason: str) -> int:
    """Correction: void every active settlement of one batch (rows are kept, audited)."""
    reason = (reason or "").strip()
    if len(reason) < REASON_MIN or len(reason) > 500:
        raise DomainError(code="reason_required")
    if actor is None or not getattr(actor, "is_active", False):
        raise DomainError(code="actor_required")
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                f"LOCK TABLE public.{finance.SETTLEMENT_TABLE} IN SHARE ROW EXCLUSIVE MODE"
            )
        voided = HistoricalSettlement.objects.filter(
            batch_id=batch_id, voided_at__isnull=True
        ).update(voided_at=timezone.now(), voided_by=actor, void_reason=reason)
        if not voided:
            raise DomainError(code="settlement_batch_not_found")
        audit.record(
            "business.historical_settlement_voided",
            actor=actor,
            target_type="business.historical_settlement",
            target_id=str(batch_id),
            metadata={"batch_id": str(batch_id), "sales": voided, "reason": reason},
        )
    return voided
