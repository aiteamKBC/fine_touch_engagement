"""Interaction history (B042 §6 / T030 §6): readiness for communication platforms.

No platform adapter exists yet (WhatsApp, Facebook, Instagram, website chat and telephony
integrations are not authorised). This module is the single write path a future adapter or
staff screen will use, so every platform records interactions the same way:

- an interaction belongs to a CRM customer or carries a platform identity (platform code from
  the `communication` registry, crm.0010, plus the platform's user ID); anonymous visitors are
  never recorded and no contact detail is ever invented;
- `source_reference` (the provider's message or conversation ID) makes a repeated delivery
  return the first row instead of a duplicate;
- rows are append-only (database trigger, business.0008); an interaction recorded under a
  platform identity is attached once to a customer when the person is identified
  (`attach_platform_identity`), never moved afterwards;
- after a customer merge the rows keep their original customer and are read under the
  surviving customer (`of_customer`).

Acquisition source (CustomerProfile), communication channel (here), sales channel (where a sale
was made) and lifecycle stage (crm.customer) stay separate concepts.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from django.db import IntegrityError, connection, transaction

from apps.business.models import (
    INTERACTION_CHANNELS,
    INTERACTION_DIRECTIONS,
    INTERACTION_SUMMARY_MAX_LENGTH,
    CustomerInteraction,
)
from apps.core.errors import DomainError
from apps.crm import vocabulary as cv
from apps.crm.models import Customer

PLATFORM_CODES = frozenset(code for code, *_ in cv.COMMUNICATION_PLATFORMS)


def available() -> bool:
    """False until migration business.0008 is applied."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('public.business_customer_interaction') IS NOT NULL")
        return bool(cursor.fetchone()[0])


def validate(
    *,
    customer_id,
    channel: str,
    direction: str,
    platform_system: str,
    platform_identity: str,
    summary: str,
) -> None:
    errors: dict[str, list[str]] = {}
    if channel not in INTERACTION_CHANNELS:
        errors["channel"] = ["invalid"]
    if direction not in INTERACTION_DIRECTIONS:
        errors["direction"] = ["invalid"]
    if bool(platform_system) != bool(platform_identity):
        errors["platform_identity"] = ["platform_pair_required"]
    if platform_system and platform_system not in PLATFORM_CODES:
        errors["platform_system"] = ["unknown_platform"]
    if customer_id is None and not platform_identity:
        errors["customer_id"] = ["customer_or_platform_identity_required"]
    if len(summary) > INTERACTION_SUMMARY_MAX_LENGTH:
        errors["summary"] = [str(INTERACTION_SUMMARY_MAX_LENGTH)]
    if errors:
        raise DomainError(code="invalid_interaction", fields=errors)


def record(
    *,
    channel: str,
    direction: str,
    occurred_at: datetime,
    customer_id: UUID | None = None,
    platform_system: str = "",
    platform_identity: str = "",
    summary: str = "",
    source_reference: str = "",
    recorded_by=None,
) -> tuple[CustomerInteraction, bool]:
    """Record one interaction. Returns (row, created); a repeated `source_reference` on the same
    channel returns the existing row."""
    platform_system = (platform_system or "").strip()
    platform_identity = (platform_identity or "").strip()[:200]
    summary = (summary or "").strip()
    source_reference = (source_reference or "").strip()[:200]
    validate(
        customer_id=customer_id,
        channel=channel,
        direction=direction,
        platform_system=platform_system,
        platform_identity=platform_identity,
        summary=summary,
    )
    if customer_id is not None:
        if not Customer.objects.filter(pk=customer_id).exists():
            raise DomainError(code="customer_not_found", fields={"customer_id": ["not_found"]})
        # A merged customer's new interactions are recorded on the surviving customer.
        from apps.crm.selectors import surviving_customer_id

        customer_id = surviving_customer_id(customer_id)
    if source_reference:
        existing = CustomerInteraction.objects.filter(
            channel=channel, source_reference=source_reference
        ).first()
        if existing:
            return existing, False
    try:
        with transaction.atomic():
            row = CustomerInteraction.objects.create(
                customer_id=customer_id,
                channel=channel,
                direction=direction,
                platform_system=platform_system,
                platform_identity=platform_identity,
                occurred_at=occurred_at,
                summary=summary,
                source_reference=source_reference,
                recorded_by=recorded_by,
            )
    except IntegrityError:
        existing = CustomerInteraction.objects.filter(
            channel=channel, source_reference=source_reference
        ).first()
        if existing is None:
            raise
        return existing, False
    return row, True


def attach_platform_identity(*, platform_system: str, platform_identity: str, customer_id) -> int:
    """Attach every unattached interaction of this platform identity to the customer (after staff
    or an approved rule identified the person). Returns the number attached."""
    if platform_system not in PLATFORM_CODES or not platform_identity:
        raise DomainError(code="invalid_interaction", fields={"platform_identity": ["invalid"]})
    if not Customer.objects.filter(pk=customer_id, status=cv.ACTIVE).exists():
        raise DomainError(code="customer_not_active", fields={"customer_id": ["inactive"]})
    return CustomerInteraction.objects.filter(
        platform_system=platform_system,
        platform_identity=platform_identity,
        customer__isnull=True,
    ).update(customer_id=customer_id)


def of_customer(customer_id, *, limit: int = 50) -> list[dict]:
    """The customer's interactions (with those of customers merged into it), newest first."""
    if not available():
        return []
    from apps.crm.selectors import customer_group

    rows = (
        CustomerInteraction.objects.filter(customer_id__in=customer_group(customer_id))
        .order_by("-occurred_at", "-id")
        .values(
            "id",
            "channel",
            "direction",
            "platform_system",
            "occurred_at",
            "summary",
            "customer_id",
        )[: max(1, min(limit, 200))]
    )
    return list(rows)
