"""Authorised completion and correction of historical sales (owner prompt "Master Implementation,
Remediation & Operational Readiness", 2026-12-18, section 7; Engineering/schema/sales-history.md
section 10).

Rules:
- Only the fields in `vocabulary.CORRECTABLE_FIELDS`; identity, provenance and the original
  texts are never edited. Customer details are corrected on the CRM customer.
- Every change needs a reason (an evidence reference is optional) and the employee is the actor.
- Optimistic concurrency: the caller sends the value it saw for every field it changes
  (`expected`); a different current value is a conflict (409), so a repeated or concurrent
  submission can never apply twice or silently overwrite someone else's correction.
- Unknown and zero stay different: `None` means unknown (NULL), `0` is a confirmed zero.
- Validation keeps the financial state coherent: amounts with at most two decimals, total and
  deduction not negative, deduction not above total, a returned entry's net amount not positive
  and any other net amount not negative, currency a three-letter code, date not in the future and
  not before 2000.
- The sale is updated in place (every report, drawer and figure reads it, so the correction
  appears everywhere) and each changed field is written to `sale_correction` (append-only) and to
  the audit log, in the same transaction.
- Nothing is corrected automatically: this runs only on an explicit staff request.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from apps.core.errors import Conflict, DomainError, NotFound
from apps.sales_history import vocabulary as v
from apps.sales_history.models import ORIGIN_HISTORICAL_IMPORT, Sale, SaleCorrection

MAX_MONEY = Decimal("999999999999.99")
EARLIEST_DATE = date(2000, 1, 1)
TEXT_LIMITS = {"invoice_number": 50, "collection_details": 200, "items_description": 2000}
AUDITED_VALUE_FIELDS = (
    *v.MONEY_CORRECTION_FIELDS,
    "sale_date",
    "payment_status",
    "currency",
    "payment_method_code",
)


def as_text(value) -> str | None:
    """Stored representation used for previous/new values and the concurrency check."""
    if value is None:
        return None
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _money(field: str, raw) -> Decimal | None:
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return None
    try:
        value = Decimal(str(raw).strip())
    except InvalidOperation, ValueError:
        raise DomainError(code="invalid_amount", fields={field: ["invalid_amount"]}) from None
    if not value.is_finite() or value != value.quantize(Decimal("0.01")):
        raise DomainError(code="invalid_amount", fields={field: ["invalid_amount"]})
    if abs(value) > MAX_MONEY:
        raise DomainError(code="amount_too_large", fields={field: ["amount_too_large"]})
    return value.quantize(Decimal("0.01"))


def _date(raw) -> date | None:
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return None
    if isinstance(raw, date):
        value = raw
    else:
        try:
            value = date.fromisoformat(str(raw).strip())
        except ValueError:
            raise DomainError(code="invalid_date", fields={"sale_date": ["invalid_date"]}) from None
    if value > timezone.localdate() or value < EARLIEST_DATE:
        raise DomainError(code="date_out_of_range", fields={"sale_date": ["date_out_of_range"]})
    return value


def clean_value(field: str, raw):
    """The typed value for one correctable field (raises DomainError naming the field)."""
    if field not in v.CORRECTABLE_FIELDS:
        raise DomainError(code="field_not_correctable", fields={field: ["field_not_correctable"]})
    if field in v.MONEY_CORRECTION_FIELDS:
        return _money(field, raw)
    if field == "sale_date":
        return _date(raw)
    text = "" if raw is None else str(raw).strip()
    if field == "payment_status":
        if text not in v.PAYMENT_STATUSES:
            raise DomainError(code="invalid_choice", fields={field: ["invalid_choice"]})
        return text
    if field == "payment_method_code":
        if text not in v.PAYMENT_METHOD_CODES:
            raise DomainError(code="invalid_choice", fields={field: ["invalid_choice"]})
        return text
    if field == "currency":
        text = text.upper()
        if text and (len(text) != 3 or not text.isascii() or not text.isalpha()):
            raise DomainError(code="invalid_currency", fields={field: ["invalid_currency"]})
        return text
    if len(text) > TEXT_LIMITS[field]:
        raise DomainError(code="too_long", fields={field: ["too_long"]})
    return text


def validate_state(values: dict) -> None:
    """The resulting sale must be financially coherent (see the module rules)."""
    total, deduction, net = values["total_amount"], values["deduction_amount"], values["net_amount"]
    errors: dict = {}
    if total is not None and total < 0:
        errors["total_amount"] = ["must_not_be_negative"]
    if deduction is not None and deduction < 0:
        errors["deduction_amount"] = ["must_not_be_negative"]
    if total is not None and deduction is not None and deduction > total:
        errors["deduction_amount"] = ["deduction_exceeds_total"]
    if net is not None:
        if values["payment_status"] == v.STATUS_RETURNED and net > 0:
            errors["net_amount"] = ["returned_net_must_not_be_positive"]
        elif values["payment_status"] != v.STATUS_RETURNED and net < 0:
            errors["net_amount"] = ["must_not_be_negative"]
    if errors:
        raise DomainError(code="inconsistent_values", fields=errors)


def _expected_text(field: str, raw) -> str | None:
    """The caller's expected value in the stored representation (parsed like a new value)."""
    if field in v.MONEY_CORRECTION_FIELDS or field == "sale_date":
        try:
            return as_text(clean_value(field, raw))
        except DomainError:
            return "\x00invalid"  # never equal to a stored value: a conflict
    return "" if raw is None else str(raw).strip()


def available() -> bool:
    """True once migration 0003 is applied (the append-only correction log exists). Checked with
    `to_regclass`, a catalogue lookup that never aborts the surrounding transaction."""
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('sales_history.sale_correction') IS NOT NULL")
        return bool(cursor.fetchone()[0])


def correct_sale(
    sale_id,
    *,
    changes: dict,
    expected: dict,
    reason: str,
    evidence_reference: str = "",
    actor,
    context=None,
) -> dict:
    """Apply one correction request. Returns {"correction_group", "changed": [fields]}."""
    from apps.audit import services as audit

    reason = (reason or "").strip()
    evidence_reference = (evidence_reference or "").strip()
    if not reason:
        raise DomainError(code="reason_required", fields={"reason": ["required"]})
    if len(reason) > 500:
        raise DomainError(code="too_long", fields={"reason": ["too_long"]})
    if len(evidence_reference) > 200:
        raise DomainError(code="too_long", fields={"evidence_reference": ["too_long"]})
    if not changes:
        raise DomainError(code="nothing_to_update")
    cleaned = {field: clean_value(field, raw) for field, raw in changes.items()}
    missing = [f for f in cleaned if f not in (expected or {})]
    if missing:
        raise DomainError(
            code="expected_required", fields={f: ["expected_required"] for f in missing}
        )
    if not available():
        # Never correct a record without its append-only history (migration 0003 not applied).
        raise Conflict(code="corrections_unavailable")

    with transaction.atomic():
        sale = Sale.objects.select_for_update().filter(pk=sale_id).first()
        if sale is None or sale.origin != ORIGIN_HISTORICAL_IMPORT:
            raise NotFound()
        stale = [f for f in cleaned if as_text(getattr(sale, f)) != _expected_text(f, expected[f])]
        if stale:
            raise Conflict(code="record_changed", fields={f: ["record_changed"] for f in stale})
        changed = {
            f: val for f, val in cleaned.items() if as_text(getattr(sale, f)) != as_text(val)
        }
        if not changed:
            raise DomainError(code="nothing_to_update")
        current = {f: getattr(sale, f) for f in v.CORRECTABLE_FIELDS}
        validate_state({**current, **changed})

        group = uuid.uuid7()
        has_actor = bool(getattr(actor, "pk", None))
        request_id = (getattr(context, "request_id", "") or "")[:100]
        corrections = []
        for field, value in changed.items():
            corrections.append(
                SaleCorrection(
                    correction_group=group,
                    sale=sale,
                    field=field,
                    previous_value=as_text(getattr(sale, field)),
                    new_value=as_text(value),
                    reason=reason,
                    evidence_reference=evidence_reference,
                    actor=actor if has_actor else None,
                    actor_reference=f"user:{actor.pk}" if has_actor else "unknown",
                    request_id=request_id,
                )
            )
            setattr(sale, field, value)
        update_fields = list(changed)
        if (
            "sale_date" in changed
            and sale.date_as_recorded is not None
            and sale.sale_date is not None
            and sale.sale_date != sale.date_as_recorded
            and not sale.date_interpretation
        ):
            sale.date_interpretation = v.DATE_MANUAL_CORRECTION
            update_fields.append("date_interpretation")
        sale.save(update_fields=update_fields)
        SaleCorrection.objects.bulk_create(corrections)
        audit.record(
            "business.historical_correction",
            actor=actor,
            target=sale,
            context=context,
            metadata={
                "correction_group": str(group),
                "fields": sorted(changed),
                "changes": {
                    c.field: {"previous": c.previous_value, "new": c.new_value}
                    for c in corrections
                    if c.field in AUDITED_VALUE_FIELDS
                },
                "evidence_reference": evidence_reference,
            },
        )
    _after_correction(sale)
    return {"correction_group": group, "changed": sorted(changed)}


def _after_correction(sale: Sale) -> None:
    """A corrected payment status or amount can change the customer's qualifying purchases. The
    website lifecycle evaluation covers customers with website purchases (inactive until
    activated); the Customer 360 lifecycle check reports any other difference for staff. A
    failure is logged and picked up by the next evaluation, never undoing the correction."""
    from apps.business import lifecycle

    lifecycle.qualify_safely(customer_ids=[sale.customer_id])


def history(sale_id) -> list[dict]:
    """The corrections of one sale, newest first (record drawer)."""
    return [
        {
            "id": c.id,
            "correction_group": c.correction_group,
            "field": c.field,
            "previous_value": c.previous_value,
            "new_value": c.new_value,
            "reason": c.reason,
            "evidence_reference": c.evidence_reference,
            "actor_name": c.actor.full_name if c.actor_id else "",
            "created_at": c.created_at,
        }
        for c in SaleCorrection.objects.filter(sale_id=sale_id).select_related("actor")
    ]


def original_values(sale_id) -> dict:
    """The first recorded previous value per corrected field: the value as imported."""
    first: dict = {}
    for c in SaleCorrection.objects.filter(sale_id=sale_id).order_by("created_at", "id"):
        first.setdefault(c.field, c.previous_value)
    return first
