"""Assignment of website quotation requests to employees (owner decision D-C, 2026-12-27;
API_CONTRACTS §6.5a).

A Super Admin (`business.view_quotes` + `calls.view_operations`) assigns a Kent WNL quotation
request to an active employee who handles calls, with a follow-up time, and can reassign it. The
first assignment opens the request's opportunity (one per request, idempotent:
apps.channel_sync.quotes.open_quote_opportunity); every assignment sets the opportunity's owner and
open follow-up (apps.leads.services.assign_channel_follow_up), so the employee finds the request in
their follow-up list. Assignment and reassignment are audited. The website's quotation, its prices
and its status are never changed: quotation pricing stays with the website.
"""

from __future__ import annotations

from datetime import datetime

from django.contrib.auth import get_user_model
from django.db import transaction

from apps.core.errors import Conflict, DomainError
from apps.core.request_context import RequestContext
from apps.leads import selectors as lead_selectors
from apps.leads import services as lead_services

QUOTE_PREFIX = "kent_wnl:quote:"


class QuoteAlreadyAssigned(Conflict):
    code = "quote_already_assigned"
    default_message = "This quotation request was assigned by someone else. Refresh and try again."


def quote_id_of(quote_key: str) -> str:
    if not quote_key.startswith(QUOTE_PREFIX) or len(quote_key) == len(QUOTE_PREFIX):
        raise DomainError(code="quote_not_assignable")
    return quote_key[len(QUOTE_PREFIX) :]


def assign(
    quote_key: str,
    *,
    owner_id,
    due_at: datetime,
    expected_owner_id,
    reason: str = "",
    actor,
    context: RequestContext | None = None,
):
    """Assign (expected_owner_id None: the screen showed no owner) or reassign a request."""
    from apps.channel_sync import quotes  # imported here: business does not load sync at import

    quote_id = quote_id_of(quote_key)
    owner = get_user_model().objects.filter(pk=owner_id).first()
    if owner is None:
        raise DomainError(code="owner_not_eligible", fields={"owner_id": ["owner_not_eligible"]})
    with transaction.atomic():
        opportunity, created = quotes.open_quote_opportunity(quote_id, owner=owner, actor=actor)
        if not created and expected_owner_id is None:
            raise QuoteAlreadyAssigned()
        return lead_services.assign_channel_follow_up(
            actor,
            opportunity.pk,
            owner_id=owner.pk,
            due_at=due_at,
            expected_owner_id=owner.pk if created else expected_owner_id,
            reason=reason,
            first=created,
            context=context,
        )


def _payload(opportunity) -> dict:
    return {
        "opportunity_id": str(opportunity.pk),
        "owner": {"id": str(opportunity.owner_id), "full_name": opportunity.owner.full_name},
        "status": opportunity.status,
        "follow_up_due_at": opportunity.follow_up_due_at,
        "follow_up_done_at": opportunity.follow_up_done_at,
    }


def with_assignments(quotes: list[dict]) -> list[dict]:
    """Adds `assignment` (owner and follow-up, None while awaiting assignment) to quote rows."""
    found = lead_selectors.opportunities_with_owner(
        [str(q["opportunity_id"]) for q in quotes if q.get("opportunity_id")]
    )
    for quote in quotes:
        opportunity = found.get(str(quote.get("opportunity_id")))
        quote["assignment"] = None if opportunity is None else _payload(opportunity)
    return quotes


def is_assigned_to(quote_key: str, user) -> bool:
    """Whether the request's opportunity is owned by `user` (their assigned request)."""
    try:
        quote_id = quote_id_of(quote_key)
    except DomainError:
        return False
    return lead_selectors.channel_opportunity_owned_by("kent_wnl", quote_id, user.pk)
