"""Business CRM write use cases (B040 D2/D3/D7/D11; T028). Thin orchestration over the CRM
services: customer changes go through the CRM SQL operations (validation, duplicate prevention,
audit); review decisions through `apps.crm.review_services`. Every action is a staff decision
with the employee recorded as the actor."""

from __future__ import annotations

from uuid import UUID

from django.db import transaction

from apps.channel_sync import identity
from apps.core.errors import DomainError
from apps.core.request_context import RequestContext
from apps.crm import review_services
from apps.crm import services as crm
from apps.crm import vocabulary as cv
from apps.crm.models import ChannelProductLink, MasterProduct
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


def review_dismiss(review_id: UUID, *, mark_test: bool, actor):
    """Dismiss; optionally confirm the underlying channel record as a test record (D7)."""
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
                    reason="Confirmed during identity review",
                    actor=actor,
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
