"""Staff verification of cash-on-delivery collections (owner decision D-A, 2026-12-27; model
`business.CollectionVerification`; API_CONTRACTS §6.3a).

An approved exception to B040 §15c P5: the CRM keeps its own permanent record that cash of a
cash-on-delivery website order was physically collected. The website stays authoritative for the
order, its payment records and amounts: nothing here changes a mirror row, writes to a website or
creates a payment or a sale. A verification only moves money from "recorded" to "verified" in the
CRM figures (apps.business.finance).

Rules (the backend is authoritative):
- Super Admins only (`business.confirm_payments`). Website orders paid cash on delivery only:
  online payments are verified automatically by gateway evidence (P2), never by staff.
- SH-16 (owner decision 2027-01-01, B049 §4.9): manual payments of a permanently closed Shopify
  store (status `closed`, history only) can be verified the same way, as their own basis
  (`closed_store_manual_payment`, never classed as cash on delivery). Manual payments of any other
  store stay recorded, not verified (`manual_payment_not_verifiable`).
- Orders in progress, completed or returned (cash may have been collected before a return);
  cancelled or unclassified orders are refused. The order amount must be known.
- Full or partial: the active verifications of an order never exceed its amount less any
  gateway-verified amount (over-collection is refused).
- Collection date and time (Cairo time on screen), not in the future and not before the order;
  the responsible employee or a named collection agent; a reference is required, a note optional.
- Duplicates: one record per (employee, request key): a repeated submission returns the first.
  Concurrency: a per-order transaction lock serialises verifications and corrections, and the
  screen's verified amount (`expected_verified_amount`) must still be current.
- Corrections: a record is voided with a required reason and, optionally, replaced by a corrected
  record in the same transaction. Records are append-only (database trigger, business.0006).
- Every verification and correction is audited.
- Until migration business.0006 is applied, nothing can be recorded (`verification_unavailable`)
  and every figure is computed as before.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.business import finance
from apps.business.models import (
    COLLECTOR_NAME_MAX_LENGTH,
    VERIFICATION_REFERENCE_MAX_LENGTH,
    VERIFICATION_TEXT_MAX_LENGTH,
    CollectionVerification,
)
from apps.core import idempotency
from apps.core.errors import Conflict, DomainError, NotFound
from apps.core.request_context import RequestContext
from apps.crm import vocabulary as cv

# Shopify cash-on-delivery orders are eligible too (owner decision 2026-12-30, B049 4.5).
WEBSITE_CHANNELS = (cv.SOURCE_KENT_WNL, cv.SOURCE_KENT_FINE_TOUCH, cv.SOURCE_SHOPIFY)
CASH_ON_DELIVERY = ("cod",)  # source payment-method values, compared lower-case
MANUAL_PAYMENT = ("manual",)  # SH-16: closed Shopify stores only
ELIGIBLE_CLASSES = (finance.OPEN, finance.CONFIRMED, finance.RETURNED)
CLOCK_SKEW = timedelta(minutes=5)

# Eligibility reasons (stable codes; the interface translates them).
UNAVAILABLE = "verification_unavailable"
NOT_WEBSITE_ORDER = "not_website_order"
ONLINE_PAYMENT = "online_payment_verified_automatically"
ORDER_NOT_ELIGIBLE = "order_not_eligible"
AMOUNT_MISSING = "order_amount_missing"
FULLY_VERIFIED = "fully_verified"
MANUAL_NOT_VERIFIABLE = "manual_payment_not_verifiable"

# Verification basis (stable codes): why staff may verify this order's recorded money.
BASIS_CASH_ON_DELIVERY = "cash_on_delivery"
BASIS_CLOSED_STORE_MANUAL = "closed_store_manual_payment"


class VerificationUnavailable(Conflict):
    code = UNAVAILABLE
    default_message = "Collection verification is not available yet."


def available() -> bool:
    return finance.verifications_ready()


def _dec(value) -> Decimal:
    return Decimal(0) if value is None else Decimal(str(value))


def _money(value: Decimal | None) -> str | None:
    return None if value is None else str(value.quantize(Decimal("0.01")))


def is_cash_on_delivery(sale: dict) -> bool:
    return (sale.get("payment_method") or "").strip().lower() in CASH_ON_DELIVERY


def is_manual_payment(sale: dict) -> bool:
    return (sale.get("payment_method") or "").strip().lower() in MANUAL_PAYMENT


def _closed_shopify_store(sale: dict) -> bool:
    """The sale belongs to a Shopify store with status `closed` (a former store, history only)."""
    key = sale.get("sale_key") or ""
    if sale.get("source_system") != cv.SOURCE_SHOPIFY or not key.startswith(
        f"{cv.SOURCE_SHOPIFY}:"
    ):
        return False
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT 1 FROM public.shopify_store WHERE ref = %s AND status = 'closed'",
            [key.split(":")[1]],
        )
        return cursor.fetchone() is not None


def verification_basis(sale: dict) -> str | None:
    """How staff may verify this order's recorded money, or None when they may not."""
    if sale.get("source_system") not in WEBSITE_CHANNELS:
        return None
    if is_cash_on_delivery(sale):
        return BASIS_CASH_ON_DELIVERY
    if is_manual_payment(sale) and _closed_shopify_store(sale):
        return BASIS_CLOSED_STORE_MANUAL
    return None


def eligibility(
    sale: dict, *, ready: bool | None = None
) -> tuple[bool, str | None, Decimal | None]:
    """(eligible, reason, maximum amount still verifiable) for one sale's facts row."""
    if ready is None:
        ready = available()
    if sale.get("source_system") not in WEBSITE_CHANNELS:
        return False, NOT_WEBSITE_ORDER, None
    if verification_basis(sale) is None:
        return False, (MANUAL_NOT_VERIFIABLE if is_manual_payment(sale) else ONLINE_PAYMENT), None
    if sale.get("financial_class") not in ELIGIBLE_CLASSES:
        return False, ORDER_NOT_ELIGIBLE, None
    if sale.get("net_amount") is None:
        return False, AMOUNT_MISSING, None
    remaining = max(
        _dec(sale["net_amount"])
        - _dec(sale.get("gateway_verified_amount"))
        - _dec(sale.get("staff_verified_amount")),
        Decimal(0),
    )
    if remaining <= 0:
        return False, FULLY_VERIFIED, None
    if not ready:
        return False, UNAVAILABLE, None
    return True, None, remaining


# --- read side ---
def _person(user) -> dict | None:
    return None if user is None else {"id": str(user.pk), "full_name": user.full_name}


def record_payload(record: CollectionVerification) -> dict:
    return {
        "id": str(record.pk),
        "amount": _money(record.amount),
        "currency": record.currency or None,
        "collected_at": record.collected_at,
        "collected_by": _person(record.collected_by),
        "collector_name": record.collector_name or None,
        "reference": record.reference,
        "note": record.note or None,
        "recorded_by": _person(record.recorded_by),
        "recorded_at": record.recorded_at,
        "replaces_id": None if record.replaces_id is None else str(record.replaces_id),
        "voided": record.voided_at is not None,
        "voided_at": record.voided_at,
        "voided_by": _person(record.voided_by),
        "void_reason": record.void_reason or None,
    }


def records_of(sale_key: str) -> list[dict]:
    """Every verification of an order, active and voided, oldest first (permanent history)."""
    if not available():
        return []
    records = (
        CollectionVerification.objects.filter(sale_key=sale_key)
        .select_related("collected_by", "recorded_by", "voided_by")
        .order_by("recorded_at", "id")
    )
    return [record_payload(r) for r in records]


def collection_staff() -> list[dict]:
    """Active employees who can be named as responsible for a collection (any application role;
    native superuser/staff accounts hold none)."""
    users = (
        get_user_model()
        .objects.filter(
            is_active=True,
            suspended_at__isnull=True,
            is_superuser=False,
            is_staff=False,
            groups__isnull=False,
        )
        .distinct()
        .only("id", "full_name")
        .order_by("full_name", "id")
    )
    return [{"id": str(u.pk), "full_name": u.full_name} for u in users]


def _sale_facts(sale_key: str) -> dict:
    from apps.business import selectors  # read side; imported here to keep the modules acyclic

    sale = selectors.one(
        f"SELECT s.* FROM {finance.facts_sql()} s WHERE s.sale_key = %(k)s",  # noqa: S608
        {"k": sale_key},
    )
    if sale is None:
        raise NotFound(code="sale_not_found")
    return sale


def _lock(sale_key: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            [f"business.collection_verification:{sale_key}"],
        )


# --- write side ---
def _validated(data: dict, sale: dict, *, now: datetime) -> dict:
    """Field validation shared by a new verification and a corrected replacement."""
    fields: dict[str, list[str]] = {}
    amount = data.get("amount")
    amount = None if amount is None else Decimal(str(amount))
    if amount is None:
        fields["amount"] = ["required"]
    elif amount <= 0:
        fields["amount"] = ["must_be_positive"]
    collected_at = data.get("collected_at")
    if collected_at is None:
        fields["collected_at"] = ["required"]
    else:
        if collected_at > now + CLOCK_SKEW:
            fields["collected_at"] = ["in_future"]
        else:
            earliest = sale.get("sale_at")
            if earliest is None and sale.get("sale_date") is not None:
                earliest = timezone.make_aware(datetime.combine(sale["sale_date"], time.min))
            if earliest is not None and collected_at < earliest:
                fields["collected_at"] = ["before_order"]
    collected_by_id = data.get("collected_by_id")
    collector_name = (data.get("collector_name") or "").strip()
    if len(collector_name) > COLLECTOR_NAME_MAX_LENGTH:
        fields["collector_name"] = ["too_long"]
    if collected_by_id is None and not collector_name:
        fields["collected_by_id"] = ["collector_required"]
    elif collected_by_id is not None and not any(
        p["id"] == str(collected_by_id) for p in collection_staff()
    ):
        fields["collected_by_id"] = ["employee_not_eligible"]
    reference = (data.get("reference") or "").strip()
    if not reference:
        fields["reference"] = ["required"]
    elif len(reference) > VERIFICATION_REFERENCE_MAX_LENGTH:
        fields["reference"] = ["too_long"]
    note = (data.get("note") or "").strip()
    if len(note) > VERIFICATION_TEXT_MAX_LENGTH:
        fields["note"] = ["too_long"]
    if fields:
        raise DomainError(code="invalid_collection_verification", fields=fields)
    return {
        "amount": amount.quantize(Decimal("0.01")),
        "collected_at": collected_at,
        "collected_by_id": collected_by_id,
        "collector_name": collector_name,
        "reference": reference,
        "note": note,
    }


def _check_state(sale: dict, expected_verified_amount) -> Decimal:
    """Eligibility and the optimistic check; returns the amount still verifiable."""
    eligible, reason, remaining = eligibility(sale, ready=True)
    if not eligible:
        raise Conflict(code="verification_not_eligible", fields={"sale": [reason]})
    if expected_verified_amount is not None and _dec(expected_verified_amount) != _dec(
        sale.get("staff_verified_amount")
    ):
        raise Conflict(code="verification_changed")
    return remaining


def _create(sale_key: str, sale: dict, values: dict, *, actor, request_key, replaces=None):
    return CollectionVerification.objects.create(
        sale_key=sale_key,
        channel_code=sale.get("channel_code") or sale.get("source_system"),
        amount=values["amount"],
        currency=(sale.get("currency") or "")[:3],
        collected_at=values["collected_at"],
        collected_by_id=values["collected_by_id"],
        collector_name=values["collector_name"],
        reference=values["reference"],
        note=values["note"],
        recorded_by_id=actor.pk,
        recorded_at=timezone.now(),
        request_key=request_key,
        replaces=replaces,
    )


def _audit_metadata(record: CollectionVerification) -> dict:
    return {
        "verification_id": str(record.pk),
        "amount": _money(record.amount),
        "currency": record.currency,
        "collected_at": record.collected_at.isoformat(),
        "collected_by_id": None if record.collected_by_id is None else str(record.collected_by_id),
        "collector_named": bool(record.collector_name),
        "reference": record.reference,
    }


def _basis_metadata(sale: dict) -> dict:
    """The verification basis and the order's original payment method, kept unchanged (SH-16)."""
    return {
        "verification_basis": verification_basis(sale),
        "payment_method": sale.get("payment_method"),
    }


VERIFIED_ACTION = "business.collection_verified"


def _replay(actor, request_key, sale_key: str, request_digest: str):
    """The record already created for (actor, request key): same sale and content, or 409."""
    existing = CollectionVerification.objects.filter(
        recorded_by_id=actor.pk, request_key=request_key
    ).first()
    if existing is None:
        return None
    if existing.sale_key != sale_key:
        raise idempotency.IdempotencyConflict()
    idempotency.ensure_same(
        existing,
        action=VERIFIED_ACTION,
        request_digest=request_digest,
        target=("business.sale", sale_key),
        metadata_filter={"verification_id": str(existing.pk)},
    )
    return existing


def verify(
    sale_key: str,
    data: dict,
    *,
    actor,
    context: RequestContext | None = None,
) -> tuple[CollectionVerification, bool]:
    """Record a (full or partial) cash collection; returns (record, created)."""
    if not available():
        raise VerificationUnavailable()
    request_key: UUID = data["request_key"]
    request_digest = idempotency.digest(
        "business.collection_verification", request_key, {**data, "sale": sale_key}
    )
    existing = _replay(actor, request_key, sale_key, request_digest)
    if existing is not None:
        return existing, False
    now = timezone.now()
    try:
        with transaction.atomic():
            _lock(sale_key)
            # A concurrent submission with the same key may have committed while this one waited
            # for the lock: return its record instead of a misleading amount error (CORE-08).
            existing = _replay(actor, request_key, sale_key, request_digest)
            if existing is not None:
                return existing, False
            sale = _sale_facts(sale_key)
            values = _validated(data, sale, now=now)
            remaining = _check_state(sale, data.get("expected_verified_amount"))
            if values["amount"] > remaining:
                raise DomainError(
                    code="invalid_collection_verification",
                    fields={"amount": ["exceeds_unverified_amount"]},
                )
            record = _create(sale_key, sale, values, actor=actor, request_key=request_key)
            audit.record(
                VERIFIED_ACTION,
                actor=actor,
                target_type="business.sale",
                target_id=sale_key,
                context=context,
                metadata={
                    **_audit_metadata(record),
                    **_basis_metadata(sale),
                    idempotency.DIGEST_KEY: request_digest,
                },
            )
    except IntegrityError:
        # A concurrent submission with the same key won: return its record.
        existing = _replay(actor, request_key, sale_key, request_digest)
        if existing is None:
            raise
        return existing, False
    return record, True


def correct(
    sale_key: str,
    verification_id: UUID,
    data: dict,
    *,
    actor,
    context: RequestContext | None = None,
) -> tuple[CollectionVerification, CollectionVerification | None]:
    """Void a wrong verification with a reason and, when a replacement is given, record the
    corrected collection in the same transaction. Returns (voided record, replacement)."""
    if not available():
        raise VerificationUnavailable()
    reason = (data.get("reason") or "").strip()
    if not reason:
        raise DomainError(code="reason_required", fields={"reason": ["reason_required"]})
    if len(reason) > VERIFICATION_TEXT_MAX_LENGTH:
        raise DomainError(code="too_long", fields={"reason": ["too_long"]})
    replacement_data = data.get("replacement")
    now = timezone.now()
    with transaction.atomic():
        _lock(sale_key)
        record = (
            CollectionVerification.objects.select_for_update()
            .filter(pk=verification_id, sale_key=sale_key)
            .first()
        )
        if record is None:
            raise NotFound()
        if record.voided_at is not None:
            raise Conflict(code="verification_already_corrected")
        record.voided_at = now
        record.voided_by_id = actor.pk
        record.void_reason = reason
        record.save(update_fields=["voided_at", "voided_by", "void_reason"])
        replacement = None
        sale = _sale_facts(sale_key)  # sees the void above (same transaction)
        if replacement_data:
            try:
                values = _validated(replacement_data, sale, now=now)
            except DomainError as error:
                error.fields = {f"replacement.{k}": v for k, v in error.fields.items()}
                raise
            eligible, why, remaining = eligibility(sale, ready=True)
            if not eligible:
                raise Conflict(code="verification_not_eligible", fields={"sale": [why]})
            if values["amount"] > remaining:
                raise DomainError(
                    code="invalid_collection_verification",
                    fields={"replacement.amount": ["exceeds_unverified_amount"]},
                )
            if CollectionVerification.objects.filter(
                recorded_by_id=actor.pk, request_key=replacement_data["request_key"]
            ).exists():
                raise idempotency.IdempotencyConflict(
                    fields={"replacement.request_key": ["already_used"]}
                )
            replacement = _create(
                sale_key,
                sale,
                values,
                actor=actor,
                request_key=replacement_data["request_key"],
                replaces=record,
            )
        audit.record(
            "business.collection_verification_corrected",
            actor=actor,
            target_type="business.sale",
            target_id=sale_key,
            context=context,
            metadata={
                "voided": _audit_metadata(record),
                "reason": reason,
                "replacement": None if replacement is None else _audit_metadata(replacement),
                **_basis_metadata(sale),
            },
        )
    return record, replacement
