"""Abandoned checkouts (B049 §4.6; owner decision 2026-12-30: show only, manual follow-up).

Nothing here runs automatically. A Super Admin may turn one abandoned checkout into a follow-up
opportunity with an explicitly chosen responsible employee (the existing channel-opportunity use
case: idempotent per checkout). Checkouts never create CRM customers: the opportunity carries the
CRM customer only when the checkout belongs to a linked Shopify customer.
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.errors import Conflict, DomainError, NotFound
from apps.crm import vocabulary as cv
from apps.crm.models import ExternalReference
from apps.shopify import vocabulary as v
from apps.shopify.models import AbandonedCheckout


class CheckoutCompleted(Conflict):
    code = "checkout_completed"
    default_message = "This checkout was completed and is not abandoned."


def follow_up(checkout_key: str, *, owner_id, actor, context=None):
    """Returns (opportunity, created)."""
    from apps.channel_sync.identity import egyptian_phone
    from apps.leads import services as lead_services
    from apps.leads import vocabulary as lv

    owner = get_user_model().objects.filter(pk=owner_id, is_active=True).first()
    if owner is None:
        raise DomainError(code="validation_error", fields={"owner": ["invalid"]})
    with transaction.atomic():
        checkout = AbandonedCheckout.objects.select_for_update().filter(pk=checkout_key).first()
        if checkout is None or checkout.removed_at is not None:
            raise NotFound()
        if checkout.completed_at is not None:
            raise CheckoutCompleted()
        link = (
            ExternalReference.objects.filter(
                system=v.SOURCE,
                reference_type="customer_account",
                external_id=checkout.customer_key,
                status=cv.ACTIVE,
            ).first()
            if checkout.customer_key
            else None
        )
        titles = ", ".join(
            str(line.get("title") or "") for line in checkout.lines if line.get("title")
        )
        opportunity, created = lead_services.open_channel_opportunity(
            channel_code=v.SOURCE,
            channel_reference=f"checkout:{checkout.key}",
            owner=owner,
            created_by=actor,
            customer_id=link.customer_id if link else None,
            contact_e164=egyptian_phone(checkout.contact_phone) or "",
            contact_name=checkout.contact_name,
            interest_summary=titles[:200],
            is_test=False,
            kind=lv.KIND_PRODUCT_INTEREST,
        )
        if created:
            checkout.opportunity_id = opportunity.pk
            checkout.followed_up_at = timezone.now()
            checkout.followed_up_by = actor
            checkout.save(update_fields=["opportunity_id", "followed_up_at", "followed_up_by"])
            audit.record(
                v.AUDIT_CHECKOUT_FOLLOW_UP,
                actor=actor,
                target_type="shopify_abandoned_checkout",
                target_id=checkout.key,
                metadata={"opportunity_id": str(opportunity.pk), "owner_id": str(owner.pk)},
                context=context,
            )
    return opportunity, created
