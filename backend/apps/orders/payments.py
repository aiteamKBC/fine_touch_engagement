"""Payments, verification and refunds of native orders (B041 §9 / T029; reuses the D-A and D-D
patterns of apps.business.collection_verification and financial_actions).

Definitions (one per figure, apps.business.finance reads the same records through
unified.payment):
- recorded payment: money an employee entered as received (`orders.record_payments`);
  it counts as collected, unverified.
- verified payment: a recorded payment confirmed by a second authorised employee
  (`orders.verify_payments`; the verifier can never be the employee who recorded it, database
  CHECK). Verified money is reported as staff-verified.
- voided payment: entered by mistake; voided with a reason (optionally replaced by a corrected
  record in the same transaction). It stays visible and never counts.
- outstanding balance (receivable): order total − active payments (confirmed sales only).
- refund request → initiated → completed (or cancelled with a reason). Only completed refunds are
  confirmed refunds. A refund request never exceeds the active payments less refunds not
  cancelled; completing a refund never exceeds the VERIFIED payments less completed refunds (D-D:
  money is returned only from money proven to have been received).

Rules: an order's money operations take a row lock on the order; payments of a cancelled order
are refused (a cancelled order is refunded instead); the active payments never exceed the order
total (overpayment refused); dates are not in the future and not before the order; request keys
make repeated submissions return the first record; every operation is audited. No real payment,
refund or notification is ever executed: these are records of what happened.
"""

from __future__ import annotations

from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.audit import services as audit
from apps.core import idempotency
from apps.core.errors import Conflict, DomainError, Forbidden, NotFound
from apps.orders import common as c
from apps.orders import permissions as p
from apps.orders import pricing
from apps.orders import vocabulary as v
from apps.orders.models import Order, Payment, Refund


class PaymentNotAllowed(Conflict):
    code = "payment_not_allowed"
    default_message = "Payments cannot be recorded for this order."


def _sum(qs, field="amount") -> Decimal:
    return qs.aggregate(s=Sum(field))["s"] or Decimal(0)


def balances(order: Order) -> dict:
    """Money facts of one order (same definitions as the unified views)."""
    active = order.payments.filter(voided_at__isnull=True)
    paid = _sum(active)
    verified = _sum(active.filter(verified_at__isnull=False))
    refunds = order.refunds.all()
    completed = _sum(refunds.filter(status=v.REFUND_COMPLETED))
    pending = _sum(refunds.filter(status__in=(v.REFUND_REQUESTED, v.REFUND_INITIATED)))
    due = order.total - paid if order.status != v.O_CANCELLED else Decimal(0)
    return {
        "total": order.total,
        "paid": paid,
        "verified": verified,
        "unverified": paid - verified,
        "refunds_completed": completed,
        "refunds_pending": pending,
        "net_paid": paid - completed,
        "balance_due": max(due, Decimal(0)),
        "refund_due": max(paid - completed - pending, Decimal(0))
        if order.status == v.O_CANCELLED
        else Decimal(0),
        "refundable": max(paid - completed - pending, Decimal(0)),
        "refund_completable": max(verified - completed, Decimal(0)),
    }


def _locked_order(actor, order_id) -> Order:
    order = Order.objects.select_for_update().filter(pk=order_id).first()
    return c.require_readable(order, actor)


def _payment_values(order: Order, data: dict) -> dict:
    errors: dict = {}
    amount = pricing.money(data.get("amount"), field="amount", errors=errors, allow_zero=False)
    method = data.get("method")
    if method not in v.PAYMENT_METHODS:
        errors["method"] = ["invalid_choice"]
    if errors or amount is None:
        raise DomainError(code="invalid_payment", fields=errors or {"amount": ["invalid_amount"]})
    received_at = c.not_future(data.get("received_at"), field="received_at")
    if received_at < order.created_at - v.CLOCK_SKEW:
        raise DomainError(code="invalid_payment", fields={"received_at": ["before_order"]})
    return {
        "amount": amount,
        "method": method,
        "received_at": received_at,
        "reference": c.text(data.get("reference"), field="reference", maximum=v.REFERENCE_MAX),
        "note": c.text(data.get("note"), field="note", maximum=v.SHORT_TEXT_MAX),
    }


def _payment_meta(payment: Payment) -> dict:
    return {
        "payment_id": str(payment.pk),
        "order": payment.order.number,
        "amount": str(payment.amount),
        "method": payment.method,
        "received_at": payment.received_at.isoformat(),
        "reference": payment.reference,
    }


PAYMENT_RECORDED = "orders.payment_recorded"
REFUND_REQUESTED = "orders.refund_requested"


def _payment_replay(actor, request_key, order_id, request_digest):
    return c.replay(
        Payment,
        actor,
        request_key,
        action=PAYMENT_RECORDED,
        request_digest=request_digest,
        parent_attr="order_id",
        parent_id=order_id,
        actor_field="recorded_by_id",
    )


def _refund_replay(actor, request_key, order_id, request_digest):
    return c.replay(
        Refund,
        actor,
        request_key,
        action=REFUND_REQUESTED,
        request_digest=request_digest,
        parent_attr="order_id",
        parent_id=order_id,
        actor_field="requested_by_id",
    )


def record_payment(actor, order_id, data: dict, *, context=None) -> tuple[Payment, bool]:
    request_key = data["request_key"]
    request_digest = idempotency.digest("orders.payment", request_key, {**data, "order": order_id})
    existing = _payment_replay(actor, request_key, order_id, request_digest)
    if existing is not None:
        return existing, False
    try:
        with transaction.atomic():
            order = _locked_order(actor, order_id)
            # A concurrent request with the same key may have committed while this one waited
            # for the order lock: return its record instead of a misleading balance error.
            existing = _payment_replay(actor, request_key, order_id, request_digest)
            if existing is not None:
                return existing, False
            if order.status == v.O_CANCELLED:
                raise PaymentNotAllowed(fields={"order": ["order_cancelled"]})
            values = _payment_values(order, data)
            facts = balances(order)
            if values["amount"] > order.total - facts["paid"]:
                raise DomainError(code="invalid_payment", fields={"amount": ["exceeds_balance"]})
            payment = Payment.objects.create(
                order=order,
                currency=order.currency,
                recorded_by=actor,
                request_key=request_key,
                **values,
            )
            audit.record(
                PAYMENT_RECORDED,
                actor=actor,
                target=payment,
                context=context,
                metadata={**_payment_meta(payment), idempotency.DIGEST_KEY: request_digest},
            )
    except IntegrityError:
        existing = _payment_replay(actor, request_key, order_id, request_digest)
        if existing is None:
            raise
        return existing, False
    return payment, True


def _locked_payment(actor, payment_id) -> tuple[Payment, Order]:
    payment = Payment.objects.filter(pk=payment_id).first()
    if payment is None:
        raise NotFound()
    order = _locked_order(actor, payment.order_id)
    payment = Payment.objects.select_for_update().get(pk=payment_id)
    return payment, order


def verify_payment(actor, payment_id, *, note: str = "", context=None) -> Payment:
    note = c.text(note, field="note", maximum=v.SHORT_TEXT_MAX)
    with transaction.atomic():
        payment, _order = _locked_payment(actor, payment_id)
        if payment.voided_at is not None:
            raise Conflict(code="payment_voided")
        if payment.verified_at is not None:
            return payment  # already verified: nothing changes, nothing is recorded twice
        if str(payment.recorded_by_id) == str(actor.pk):
            raise Forbidden(code="verifier_must_differ")
        payment.verified_at = timezone.now()
        payment.verified_by = actor
        payment.verification_note = note
        payment.save(update_fields=["verified_at", "verified_by", "verification_note"])
        audit.record(
            "orders.payment_verified",
            actor=actor,
            target=payment,
            context=context,
            metadata=_payment_meta(payment),
        )
    return payment


def void_payment(
    actor, payment_id, *, reason: str, replacement: dict | None = None, context=None
) -> tuple[Payment, Payment | None]:
    """Void a wrong payment with a reason; optionally record the corrected payment."""
    reason = c.text(reason, field="reason", maximum=v.SHORT_TEXT_MAX, required=True)
    with transaction.atomic():
        payment, order = _locked_payment(actor, payment_id)
        if payment.voided_at is not None:
            raise Conflict(code="payment_voided")
        facts = balances(order)
        verified_after = facts["verified"] - (payment.amount if payment.verified_at else 0)
        if facts["refunds_completed"] > verified_after:
            raise Conflict(
                code="payment_refunded", fields={"payment": ["completed_refunds_exceed_verified"]}
            )
        values = None
        if replacement:
            values = _payment_values(order, replacement)
            if values["amount"] > order.total - (facts["paid"] - payment.amount):
                raise DomainError(
                    code="invalid_payment", fields={"replacement.amount": ["exceeds_balance"]}
                )
            if Payment.objects.filter(
                recorded_by_id=actor.pk, request_key=replacement["request_key"]
            ).exists():
                raise c.IdempotencyConflict(fields={"replacement.request_key": ["already_used"]})
        # CORE-07: refunds requested or initiated against this order must stay covered by the
        # remaining active payments (the same cap as a refund request); otherwise cancel or
        # complete those refunds first.
        paid_after = facts["paid"] - payment.amount + (values["amount"] if values else 0)
        if facts["refunds_completed"] + facts["refunds_pending"] > paid_after:
            raise Conflict(
                code="payment_refunded", fields={"payment": ["open_refunds_exceed_payments"]}
            )
        payment.voided_at = timezone.now()
        payment.voided_by = actor
        payment.void_reason = reason
        payment.save(update_fields=["voided_at", "voided_by", "void_reason"])
        audit.record(
            "orders.payment_voided",
            actor=actor,
            target=payment,
            context=context,
            metadata={**_payment_meta(payment), "reason": reason},
        )
        corrected = None
        if values is not None:
            corrected = Payment.objects.create(
                order=order,
                currency=order.currency,
                recorded_by=actor,
                request_key=replacement["request_key"],
                replaces=payment,
                **values,
            )
            audit.record(
                PAYMENT_RECORDED,
                actor=actor,
                target=corrected,
                context=context,
                metadata={**_payment_meta(corrected), "replaces": str(payment.pk)},
            )
    return payment, corrected


# --- refunds --------------------------------------------------------------------------------------
def _refund_meta(refund: Refund) -> dict:
    return {
        "refund_id": str(refund.pk),
        "order": refund.order.number,
        "amount": str(refund.amount),
        "method": refund.method,
        "status": refund.status,
        "reference": refund.reference,
    }


def request_refund(actor, order_id, data: dict, *, context=None) -> tuple[Refund, bool]:
    request_key = data["request_key"]
    request_digest = idempotency.digest("orders.refund", request_key, {**data, "order": order_id})
    existing = _refund_replay(actor, request_key, order_id, request_digest)
    if existing is not None:
        return existing, False
    errors: dict = {}
    amount = pricing.money(data.get("amount"), field="amount", errors=errors, allow_zero=False)
    if data.get("method") not in v.PAYMENT_METHODS:
        errors["method"] = ["invalid_choice"]
    if errors or amount is None:
        raise DomainError(code="invalid_refund", fields=errors or {"amount": ["invalid_amount"]})
    reason = c.text(data.get("reason"), field="reason", maximum=v.SHORT_TEXT_MAX, required=True)
    try:
        with transaction.atomic():
            order = _locked_order(actor, order_id)
            existing = _refund_replay(actor, request_key, order_id, request_digest)
            if existing is not None:  # concurrent duplicate committed while waiting (CORE-08)
                return existing, False
            if amount > balances(order)["refundable"]:
                raise DomainError(code="invalid_refund", fields={"amount": ["exceeds_refundable"]})
            refund = Refund.objects.create(
                order=order,
                amount=amount,
                currency=order.currency,
                method=data["method"],
                reason=reason,
                requested_by=actor,
                request_key=request_key,
            )
            audit.record(
                REFUND_REQUESTED,
                actor=actor,
                target=refund,
                context=context,
                metadata={
                    **_refund_meta(refund),
                    "reason": reason,
                    idempotency.DIGEST_KEY: request_digest,
                },
            )
    except IntegrityError:
        existing = _refund_replay(actor, request_key, order_id, request_digest)
        if existing is None:
            raise
        return existing, False
    return refund, True


def transition_refund(
    actor, refund_id, *, status: str, reference: str = "", reason: str = "", context=None
) -> Refund:
    if not actor.has_perm(p.MANAGE_REFUNDS):
        raise Forbidden(code="refund_not_allowed")
    c.choice(
        status, field="status", allowed=(v.REFUND_INITIATED, v.REFUND_COMPLETED, v.REFUND_CANCELLED)
    )
    reference = c.text(reference, field="reference", maximum=v.REFERENCE_MAX)
    reason = c.text(
        reason, field="reason", maximum=v.SHORT_TEXT_MAX, required=status == v.REFUND_CANCELLED
    )
    with transaction.atomic():
        refund = Refund.objects.filter(pk=refund_id).first()
        if refund is None:
            raise NotFound()
        order = _locked_order(actor, refund.order_id)
        refund = Refund.objects.select_for_update().get(pk=refund_id)
        c.check_transition(v.REFUND_TRANSITIONS, refund.status, status)
        now = timezone.now()
        if status == v.REFUND_COMPLETED:
            if refund.amount > balances(order)["refund_completable"]:
                raise Conflict(
                    code="refund_exceeds_verified", fields={"amount": ["exceeds_verified_amount"]}
                )
            refund.completed_at, refund.completed_by = now, actor
        elif status == v.REFUND_INITIATED:
            refund.initiated_at, refund.initiated_by = now, actor
        else:
            refund.cancelled_at, refund.cancelled_by, refund.cancel_reason = now, actor, reason
        if reference:
            refund.reference = reference
        refund.status = status
        refund.save()
        audit.record(
            f"orders.refund_{status}",
            actor=actor,
            target=refund,
            context=context,
            metadata={**_refund_meta(refund), "reason": reason},
        )
    return refund
