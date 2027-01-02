"""Historical payment acceptance of a closed (former) Shopify store (SH-17, owner decision
2027-01-01; B049 §4.9 item 4b, T037 §7a; runbook Engineering/integration/shopify-history-import.md
§12).

The owner accepts the successful payments recorded in the former store's own historical exports
as evidence that the money was received. Each accepted transaction gets one audited row in
`shopify_history_payment_acceptance`; the financial rules (apps.business.finance) then give it the
evidence basis `historical_acceptance`:

- it is never gateway- or staff-verified and is reported separately;
- its amount was already counted as collected (a successful Shopify transaction), so no total,
  collection, receivable, sale or lifecycle figure changes: only the evidence basis, and the
  payment leaves the verification queue;
- nothing imported changes: no order, transaction, status, payment method or amount;
- eligibility (`finance.ELIGIBLE_ACCEPTANCE_SQL`) excludes unpaid, pending, failed, voided, test,
  refunded, cancelled, removed, held, linked and gateway- or staff-verified records;
- one active row per transaction (unique constraint) and re-runs accept nothing twice;
- staff verification (D-A / SH-16) and its corrections remain available and take precedence.

Safeguards: a read-only preview with the figures before and after and a digest of the exact
transactions; the apply repeats that digest (any change in the data refuses the run), runs in one
transaction under a row lock on the store, and is audited. `void` withdraws every active
acceptance of the store with a reason (rows kept, never deleted).
"""

from __future__ import annotations

import hashlib
from decimal import Decimal

from django.db import connection, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.errors import Conflict, DomainError, NotFound
from apps.shopify import vocabulary as v
from apps.shopify.models import HistoryPaymentAcceptance, Store


class AcceptanceChanged(Conflict):
    code = "shopify_acceptance_plan_changed"
    default_message = "The eligible payments differ from the reviewed preview."


def _rows(sql: str, params=None) -> list[tuple]:
    with connection.cursor() as cursor:
        cursor.execute(sql, params or [])
        return cursor.fetchall()


def _closed_store(store_ref: str, *, lock: bool = False) -> Store:
    query = Store.objects.filter(ref=store_ref)
    store = (query.select_for_update() if lock else query).first()
    if store is None:
        raise NotFound()
    if store.status != v.STORE_CLOSED:
        raise Conflict(code="shopify_acceptance_store_not_closed")
    return store


def eligible(store: Store) -> list[dict]:
    """Eligible transactions of the closed store not yet accepted, ordered by key."""
    from apps.business import finance

    if not finance.acceptances_ready():
        raise Conflict(code="shopify_acceptance_unavailable")
    rows = _rows(
        # SQL built only from module constants, never input.
        f"""SELECT e.transaction_key, e.order_key, e.sale_key, e.payment_key, e.amount, e.currency
              FROM ({finance.ELIGIBLE_ACCEPTANCE_SQL}) e
             WHERE e.store_id = %s
               AND NOT EXISTS (SELECT 1 FROM public.{finance.ACCEPTANCE_TABLE} a
                                WHERE a.transaction_key = e.transaction_key AND a.voided_at IS NULL)
             ORDER BY e.transaction_key""",  # noqa: S608
        [store.pk],
    )
    keys = ("transaction_key", "order_key", "sale_key", "payment_key", "amount", "currency")
    return [dict(zip(keys, row, strict=True)) for row in rows]


def digest(items: list[dict]) -> str:
    """SHA-256 of the exact transactions and amounts to accept (the reviewed plan)."""
    text = "\n".join(f"{i['transaction_key']}|{Decimal(i['amount']):.2f}" for i in items)
    return hashlib.sha256(text.encode()).hexdigest()


def _excluded(store: Store) -> dict:
    """Successful money transactions of the store that are not eligible, by first reason (the
    same order of checks as the eligibility rule; aggregates only)."""
    from apps.business import finance

    rows = _rows(
        # SQL built only from module constants, never input.
        f"""SELECT CASE
                 WHEN t.test THEN 'test'
                 WHEN t.removed_at IS NOT NULL OR o.removed_at IS NOT NULL THEN 'removed'
                 WHEN coalesce(t.amount, 0) <= 0 THEN 'no_amount'
                 WHEN t.gateway_verified THEN 'gateway_verified'
                 WHEN o.cancelled_at IS NOT NULL THEN 'cancelled'
                 WHEN o.financial_status IS NULL
                      OR o.financial_status NOT IN ('paid', 'partially_paid') THEN 'order_not_paid'
                 WHEN EXISTS (SELECT 1 FROM {finance.SHOPIFY_TRANSACTION_TABLE} r
                               WHERE r.order_key = o.key AND r.kind = 'refund'
                                 AND r.status = 'success' AND r.removed_at IS NULL) THEN 'refunded'
                 WHEN EXISTS (SELECT 1 FROM public.shopify_history_record hr
                               WHERE hr.entity = 'order' AND hr.target_key = o.key
                                 AND ((hr.action = 'held_for_review' AND hr.resolved_at IS NULL)
                                      OR hr.action = 'linked_existing'
                                      OR hr.resolution = 'duplicate')) THEN 'held_or_linked'
                 WHEN EXISTS (SELECT 1 FROM public.{finance.VERIFICATION_TABLE} cv
                               WHERE cv.sale_key = '{v.SOURCE}:' || o.key
                                 AND cv.voided_at IS NULL) THEN 'staff_verified'
                 ELSE NULL END AS reason,
                 count(*)::int, coalesce(sum(t.amount), 0)
              FROM {finance.SHOPIFY_TRANSACTION_TABLE} t
              JOIN src_shopify."order" o ON o.key = t.order_key
             WHERE o.store_id = %s AND t.kind IN ('sale', 'capture') AND t.status = 'success'
             GROUP BY 1 ORDER BY 1""",  # noqa: S608
        [store.pk],
    )
    return {
        reason: {"transactions": n, "amount": str(amount)}
        for reason, n, amount in rows
        if reason is not None
    }


def _figures(store: Store, mode: str | None) -> dict:
    """The store's figures now (`None`) or with every eligible payment accepted (`simulate`)."""
    from apps.business import finance

    like = f"{v.SOURCE}:{store.ref}:%"
    sale = _rows(
        # SQL built only from module constants, never input.
        f"""SELECT count(*) FILTER (WHERE f.financial_class = 'confirmed'),
                coalesce(sum(f.net_amount) FILTER (WHERE f.financial_class = 'confirmed'), 0),
                coalesce(sum(f.collected_amount) FILTER (WHERE f.financial_class = 'confirmed'), 0),
                coalesce(sum(f.receivable_amount)
                         FILTER (WHERE f.financial_class = 'confirmed'), 0),
                count(*) FILTER (WHERE f.collection_basis = 'recorded_unverified'),
                count(*) FILTER (WHERE f.collection_basis = 'historical_acceptance'),
                count(*) FILTER (WHERE f.verification_status IS NOT NULL)
              FROM {finance.facts_sql(acceptances=mode)} f
             WHERE f.source_system = 'shopify' AND f.sale_key LIKE %s AND NOT f.is_test""",  # noqa: S608
        [like],
    )[0]
    pay = _rows(
        # SQL built only from module constants, never input.
        f"""SELECT coalesce(sum(p.amount) FILTER (WHERE p.collected), 0),
                count(*) FILTER (WHERE p.needs_verification),
                coalesce(sum(p.amount) FILTER (WHERE p.needs_verification), 0),
                count(*) FILTER (WHERE p.collected AND p.verification = 'historical_acceptance'),
                coalesce(sum(p.amount) FILTER (WHERE p.collected
                                                 AND p.verification = 'historical_acceptance'), 0)
              FROM {finance.payment_facts_sql(acceptances=mode)} p
             WHERE p.source_system = 'shopify' AND p.sale_key LIKE %s AND NOT p.is_test""",  # noqa: S608
        [like],
    )[0]
    return {
        "confirmed_sales": sale[0],
        "confirmed_sales_value": str(sale[1]),
        "collected_value": str(sale[2]),
        "receivables_value": str(sale[3]),
        "sales_recorded_unverified": sale[4],
        "sales_historical_acceptance": sale[5],
        "sales_with_verification_status": sale[6],
        "gross_collections_value": str(pay[0]),
        "payments_to_verify": pay[1],
        "payments_to_verify_value": str(pay[2]),
        "payments_accepted": pay[3],
        "payments_accepted_value": str(pay[4]),
    }


def preview(store_ref: str) -> dict:
    """Read-only: what `accept` would record, with its digest, the exclusions and the store's
    figures before and after (aggregates only; no personal data)."""
    store = _closed_store(store_ref)
    items = eligible(store)
    already = HistoryPaymentAcceptance.objects.filter(store=store, voided_at__isnull=True)
    return {
        "store": store.ref,
        "to_accept": len(items),
        "to_accept_amount": str(sum((Decimal(i["amount"]) for i in items), Decimal(0))),
        "orders": len({i["order_key"] for i in items}),
        "currencies": sorted({i["currency"] or "" for i in items}),
        "already_accepted": already.count(),
        "excluded": _excluded(store),
        "plan_digest": digest(items),
        "figures_now": _figures(store, None),
        "figures_after": _figures(store, "simulate"),
    }


def accept(
    store_ref: str, *, plan_digest: str, approval_reference: str, actor_reference: str
) -> dict:
    """Record the owner-approved acceptance (SH-17) of exactly the reviewed transactions, in one
    transaction. Refused when the eligible set no longer matches `plan_digest`. Idempotent:
    accepted transactions are never eligible again."""
    if not (approval_reference or "").strip():
        raise DomainError(code="shopify_history_approval_required")
    if not (plan_digest or "").strip():
        raise DomainError(code="shopify_acceptance_digest_required")
    with transaction.atomic():
        store = _closed_store(store_ref, lock=True)
        items = eligible(store)
        if digest(items) != plan_digest.strip():
            raise AcceptanceChanged()
        actor = (actor_reference or "system")[:200]
        approval = approval_reference.strip()[:200]
        HistoryPaymentAcceptance.objects.bulk_create(
            [
                HistoryPaymentAcceptance(
                    store=store,
                    transaction_key=i["transaction_key"],
                    order_key=i["order_key"],
                    sale_key=i["sale_key"],
                    payment_key=i["payment_key"],
                    amount=i["amount"],
                    currency=(i["currency"] or "")[:3],
                    approval_reference=approval,
                    accepted_by_reference=actor,
                )
                for i in items
            ]
        )
        total = sum((Decimal(i["amount"]) for i in items), Decimal(0))
        audit.record(
            v.AUDIT_HISTORY_PAYMENTS_ACCEPTED,
            system=True,
            target_type="shopify_store",
            target_id=str(store.pk),
            metadata={
                "accepted": len(items),
                "orders": len({i["order_key"] for i in items}),
                "total": str(total),
                "basis": v.PAYMENT_ACCEPTANCE_BASIS,
                "plan_digest": plan_digest.strip(),
                "approval": approval,
                "actor": actor,
            },
        )
    return {"accepted": len(items), "total": str(total)}


def void(store_ref: str, *, reason: str, approval_reference: str, actor_reference: str) -> dict:
    """Withdraw every active acceptance of the store (audited; rows kept). The payments return
    to "recorded, not verified" and to the verification queue; no amount changes."""
    if not (reason or "").strip() or not (approval_reference or "").strip():
        raise DomainError(code="shopify_history_approval_required")
    with transaction.atomic():
        store = Store.objects.select_for_update().filter(ref=store_ref).first()
        if store is None:
            raise NotFound()
        count = HistoryPaymentAcceptance.objects.filter(store=store, voided_at__isnull=True).update(
            voided_at=timezone.now(),
            void_reason=reason.strip()[:300],
            voided_by_reference=(actor_reference or "system")[:200],
        )
        audit.record(
            v.AUDIT_HISTORY_PAYMENT_ACCEPTANCE_VOIDED,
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
