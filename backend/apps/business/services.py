"""Business CRM write use cases (B040 D2/D3/D7/D11; T028). Thin orchestration over the CRM
services: customer changes go through the CRM SQL operations (validation, duplicate prevention,
audit); review decisions through `apps.crm.review_services`. Every action is a staff decision
with the employee recorded as the actor."""

from __future__ import annotations

from uuid import UUID

from django.db import transaction

from apps.audit import services as audit
from apps.channel_sync import identity
from apps.core.errors import Conflict, DomainError, NotFound
from apps.core.request_context import RequestContext
from apps.crm import review_services
from apps.crm import services as crm
from apps.crm import vocabulary as cv
from apps.crm.models import ChannelProductLink, ContactPoint, MasterProduct
from apps.crm.normalization import normalize_phone


def _phone(raw: str | None) -> str | None:
    if not (raw or "").strip():
        return None
    return identity.egyptian_phone(raw) or normalize_phone(raw)  # raises invalid_phone


def create_customer(
    *,
    idempotency_key: str,
    customer_type: str,
    full_name: str,
    organization_name: str,
    preferred_language: str,
    phone: str | None,
    email: str | None,
    actor,
    context: RequestContext | None,
):
    """A staff-created customer (D2). The CRM refuses a phone number another customer owns."""
    if not (phone or email):
        raise DomainError(code="contact_required", fields={"phone": ["contact_required"]})
    return crm.register_customer(
        idempotency_key=idempotency_key,
        customer_type=customer_type,
        full_name=full_name,
        organization_name=organization_name,
        preferred_language=preferred_language,
        phone=_phone(phone),
        email=(email or "").strip() or None,
        source_system=cv.SOURCE_ENGAGEMENT_CENTER,
        actor=actor,
        context=context,
    )


def update_customer(
    customer_id: UUID, *, expected_version: int, changes: dict, actor, context
) -> int:
    allowed = {"customer_type", "full_name", "organization_name", "preferred_language"}
    changes = {k: v for k, v in changes.items() if k in allowed}
    if not changes:
        raise DomainError(code="nothing_to_update")
    return crm.update_customer(
        customer_id,
        expected_version=expected_version,
        changes=changes,
        actor=actor,
        context=context,
    )


def add_contact(customer_id: UUID, *, kind: str, value: str, make_primary: bool, actor, context):
    if kind not in (cv.PHONE, cv.EMAIL):
        raise DomainError(code="invalid_kind", fields={"kind": ["invalid"]})
    value = _phone(value) if kind == cv.PHONE else (value or "").strip()
    return crm.add_contact_point(
        customer_id, kind=kind, value=value, make_primary=make_primary, actor=actor, context=context
    )


# --- reviews ------------------------------------------------------------------------------------
def review_link(review_id: UUID, customer_id: UUID, *, actor, context):
    review = review_services.resolve_review_link(
        review_id, customer_id, actor=actor, context=context
    )
    _after_identity_decision(review)
    return review


def review_create(review_id: UUID, *, actor):
    review = identity.create_from_review(review_id, actor=actor)
    _after_identity_decision(review)
    return review


def _after_identity_decision(review) -> None:
    """A resolved identity can make its orders qualifying purchases: re-evaluate that customer's
    website purchase stage (owner decision 2026-12-16). Inactive until activated; a failure is
    logged and picked up by the next evaluation, never undoing the staff decision."""
    from apps.business import lifecycle

    if review.customer_id:
        lifecycle.qualify_safely(customer_ids=[review.customer_id])


def review_dismiss(
    review_id: UUID,
    *,
    mark_test: bool,
    reason: str,
    actor,
    context: RequestContext | None = None,
):
    """Dismiss; optionally confirm the underlying channel record as a test record (D7).

    A reason is required (2026-12-18): dismissing leaves the identity unlinked, so the decision
    and why it was taken are recorded in the audit trail in the same transaction."""
    reason = (reason or "").strip()
    if not reason:
        raise DomainError(code="reason_required", fields={"reason": ["reason_required"]})
    if len(reason) > 500:
        raise DomainError(code="too_long", fields={"reason": ["500"]})
    with transaction.atomic():
        review = review_services.dismiss_review(review_id, actor=actor)
        if mark_test:
            entity = {
                "customer_account": "customer_account",
                "order_contact": "order",
                "quote_contact": "quote_request",
            }.get(review.reference_type)
            if entity:
                review_services.mark_test_record(
                    channel=review.source_system_id,
                    entity=entity,
                    source_pk=review.external_id,
                    reason=f"Confirmed during identity review: {reason}"[:300],
                    actor=actor,
                )
        audit.record(
            "business.identity_review_dismissed",
            actor=actor,
            target=review,
            context=context,
            metadata={
                "reason": reason,
                "mark_test": mark_test,
                "channel": review.source_system_id,
                "reference_type": review.reference_type,
            },
        )
        return review


def decide_master(master_id: UUID, *, confirm: bool, actor) -> int:
    """Confirm or reject every suggested link of a proposed master product."""
    links = list(
        ChannelProductLink.objects.filter(
            master_product_id=master_id, link_status=cv.LINK_SUGGESTED
        )
    )
    if not links:
        raise DomainError(code="nothing_to_decide")
    with transaction.atomic():
        for link in links:
            review_services.decide_link(link.pk, confirm=confirm, actor=actor)
        if not confirm:
            master = MasterProduct.objects.select_for_update().get(pk=master_id)
            if (
                master.status == cv.MASTER_PROPOSED
                and not master.channel_links.filter(link_status=cv.LINK_CONFIRMED).exists()
            ):
                master.status = cv.MASTER_RETIRED
                master.save(update_fields=["status"])
    return len(links)


def link_listing_to_new_master(
    *, product_key: str, kind: str, name_ar: str, name_en: str, product_code, actor
):
    """Create a master product from a channel listing and link the listing (confirmed)."""
    channel, _, product_pk = product_key.partition(":")
    if not product_pk:
        raise DomainError(code="invalid_product")
    with transaction.atomic():
        master = review_services.create_master_product(
            kind=kind, name_ar=name_ar, name_en=name_en, product_code=product_code, actor=actor
        )
        review_services.link_listing(master.pk, channel=channel, product_pk=product_pk, actor=actor)
        return master


def link_listing_to_master(*, product_key: str, master_id: UUID, actor):
    channel, _, product_pk = product_key.partition(":")
    if not product_pk:
        raise DomainError(code="invalid_product")
    return review_services.link_listing(
        master_id, channel=channel, product_pk=product_pk, actor=actor
    )


# --- contacts, archive and restore (owner approval 2026-12-18) ---------------------------------
def _contact_of(customer_id: UUID, contact_id: UUID) -> ContactPoint:
    contact = (
        ContactPoint.objects.filter(pk=contact_id, customer_id=customer_id)
        .select_related("customer")
        .first()
    )
    if contact is None:
        raise NotFound(code="contact_point_not_found")
    if contact.customer.status != cv.ACTIVE:
        raise Conflict(code="customer_not_active")
    return contact


def remove_contact(customer_id: UUID, contact_id: UUID, *, actor, context) -> dict:
    """Remove a phone number or e-mail address (it stays in the history, status `removed`).

    The customer keeps at least one active contact: removing the last one is refused
    (`last_contact`). Removing the primary contact makes the oldest remaining contact of the same
    kind primary. Everything happens in one transaction under the customer's row lock (taken by
    the CRM operation), so two concurrent removals cannot leave a customer without contacts.
    Idempotent: removing an already removed contact changes nothing. A contact a website still
    holds may be added again by a later change from that website."""
    contact = _contact_of(customer_id, contact_id)
    if contact.status != cv.ACTIVE:
        return {"removed": False, "primary_contact_id": None}
    with transaction.atomic():
        crm.remove_contact_point(contact_id, actor=actor, context=context)  # locks the customer
        remaining = ContactPoint.objects.filter(customer_id=customer_id, status=cv.ACTIVE)
        if not remaining.exists():
            raise DomainError(code="last_contact", fields={"contact_id": ["last_contact"]})
        promoted = None
        if contact.is_primary:
            successor = (
                remaining.filter(kind=contact.kind)
                .order_by("created_at", "id")
                .values_list("pk", flat=True)
            ).first()
            if successor is not None:
                crm.set_primary_contact_point(successor, actor=actor, context=context)
                promoted = successor
    return {"removed": True, "primary_contact_id": promoted}


def set_primary_contact(customer_id: UUID, contact_id: UUID, *, actor, context) -> None:
    """Make an active contact the primary one of its kind (the previous primary stays active)."""
    contact = _contact_of(customer_id, contact_id)
    if contact.status != cv.ACTIVE:
        raise Conflict(code="contact_point_removed")
    if contact.is_primary:
        return
    crm.set_primary_contact_point(contact_id, actor=actor, context=context)


def _reason(reason: str) -> str:
    reason = (reason or "").strip()
    if not reason:
        raise DomainError(code="reason_required", fields={"reason": ["reason_required"]})
    if len(reason) > 500:
        raise DomainError(code="too_long", fields={"reason": ["500"]})
    return reason


def archive_customer(
    customer_id: UUID, *, expected_version: int, reason: str, actor, context
) -> int:
    """Archive a customer (existing CRM operation): the customer leaves the default customer
    list and cannot be edited or scheduled until restored; orders, payments, notes, calls and
    history stay. Refused on a stale version (`version_conflict`). The reason is audited."""
    reason = _reason(reason)
    with transaction.atomic():
        version = crm.archive_customer(
            customer_id, expected_version=expected_version, actor=actor, context=context
        )
        audit.record(
            "business.customer_archived",
            actor=actor,
            target_type="crm.customer",
            target_id=str(customer_id),
            context=context,
            metadata={"reason": reason},
        )
    return version


def restore_customer(
    customer_id: UUID, *, expected_version: int, reason: str, actor, context
) -> int:
    reason = _reason(reason)
    with transaction.atomic():
        version = crm.restore_customer(
            customer_id, expected_version=expected_version, actor=actor, context=context
        )
        audit.record(
            "business.customer_restored",
            actor=actor,
            target_type="crm.customer",
            target_id=str(customer_id),
            context=context,
            metadata={"reason": reason},
        )
    return version
