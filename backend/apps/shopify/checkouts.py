"""Abandoned checkouts (B049 §4.6; owner decision 2026-12-30: show only, manual follow-up).

Nothing here runs automatically. A Super Admin may turn one abandoned checkout into a follow-up
opportunity with an explicitly chosen responsible employee (the existing channel-opportunity use
case: idempotent per checkout). Checkouts never create CRM customers: the opportunity carries the
CRM customer only when the checkout belongs to a linked Shopify customer.

With a follow-up time (revision 2027-01-01, owner prompt "Unified Abandoned Checkouts") the
follow-up is scheduled for an employee who handles calls through the same use case as quotation
requests (apps.leads.services.assign_channel_follow_up): it appears in that employee's follow-up
list and in follow-up supervision, it can be reassigned (the owner the screen showed is checked),
and one employee never holds two open follow-ups for the same customer. The imported checkout is
never changed beyond its follow-up link; nobody is contacted and nothing becomes a sale.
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


class CheckoutAlreadyFollowedUp(Conflict):
    code = "checkout_already_followed_up"
    default_message = "This checkout already has a follow-up. Refresh and try again."


class CheckoutCompleted(Conflict):
    code = "checkout_completed"
    default_message = "This checkout was completed and is not abandoned."


def follow_up(
    checkout_key: str,
    *,
    owner_id,
    actor,
    due_at=None,
    expected_owner_id=None,
    reason: str = "",
    context=None,
):
    """Returns (opportunity, created).

    Without `due_at`: the original behaviour (an opportunity for the chosen employee, idempotent).
    With `due_at`: schedule (first time) or reassign the checkout's follow-up. A second first
    request for a checkout that already has a follow-up is refused (`expected_owner_id` None),
    so two supervisors never overwrite each other."""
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
        if due_at is not None and checkout.opportunity_id is not None and not expected_owner_id:
            raise CheckoutAlreadyFollowedUp()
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
            channel_reference=f"{v.CHECKOUT_REFERENCE_PREFIX}{checkout.key}",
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
        if due_at is not None:
            if not created and not expected_owner_id:
                raise CheckoutAlreadyFollowedUp()
            opportunity = lead_services.assign_channel_follow_up(
                actor,
                opportunity.pk,
                owner_id=owner.pk,
                due_at=due_at,
                expected_owner_id=owner.pk if created else expected_owner_id,
                reason=reason,
                first=created,
                audit_actions=(
                    v.AUDIT_CHECKOUT_FOLLOW_UP_ASSIGNED,
                    v.AUDIT_CHECKOUT_FOLLOW_UP_REASSIGNED,
                ),
                context=context,
            )
    return opportunity, created


def follow_up_state(opportunity_id) -> dict | None:
    """The follow-up of a checkout as the detail shows it (responsible employee, status, time)."""
    from apps.leads.models import Opportunity

    if opportunity_id is None:
        return None
    opportunity = Opportunity.objects.select_related("owner").filter(pk=opportunity_id).first()
    if opportunity is None:
        return None
    return {
        "opportunity_id": str(opportunity.pk),
        "owner": {"id": str(opportunity.owner_id), "full_name": opportunity.owner.full_name},
        "status": opportunity.status,
        "follow_up_due_at": opportunity.follow_up_due_at,
        "follow_up_done_at": opportunity.follow_up_done_at,
    }
