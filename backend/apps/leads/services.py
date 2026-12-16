"""Lead management use cases (B036 / T023; follow-ups T025 §7.7).

`open_opportunity` and `update_follow_up_from_call` are called inside the caller's transaction
(for example `calls.services.record_call_outcome`), so an opportunity is saved together with the
call outcome that produced it, or not at all. The agent's follow-up actions are their own
transactions and lock the opportunity row.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.errors import Conflict, DomainError, NotFound
from apps.leads import vocabulary as v
from apps.leads.models import Opportunity


class FollowUpNotOpen(Conflict):
    code = "follow_up_not_open"
    default_message = "This follow-up is no longer open."


def _validate(kind: str, source_channel: str, registration: str, interest_summary: str) -> str:
    if kind not in v.KINDS:
        raise DomainError(code="invalid_choice", fields={"kind": [kind]})
    if source_channel not in v.CHANNELS:
        raise DomainError(code="invalid_choice", fields={"source_channel": [source_channel]})
    if registration not in v.REGISTRATION_STATES:
        raise DomainError(code="invalid_choice", fields={"registration": [registration]})
    interest_summary = (interest_summary or "").strip()
    if len(interest_summary) > v.INTEREST_MAX_LENGTH:
        raise DomainError(
            code="too_long", fields={"interest_summary": [str(v.INTEREST_MAX_LENGTH)]}
        )
    return interest_summary


def open_opportunity(
    *,
    kind: str,
    source_channel: str,
    owner,
    created_by,
    registration: str = v.REGISTERED,
    customer_reference: str = "",
    customer_id: UUID | None = None,
    contact_e164: str = "",
    contact_name: str = "",
    is_test: bool = False,
    interest_summary: str = "",
    origin_call=None,
    follow_up_due_at: datetime | None = None,
) -> Opportunity:
    """Record a new open opportunity. Retry-safe per call: the call's existing opportunity is
    returned instead of a second one."""
    interest_summary = _validate(kind, source_channel, registration, interest_summary)
    if origin_call is not None:
        existing = Opportunity.objects.filter(origin_call=origin_call).first()
        if existing is not None:
            return existing
    opportunity = Opportunity(
        customer_id=customer_id,
        customer_reference=customer_reference if registration == v.REGISTERED else "",
        registration=registration,
        contact_e164=contact_e164,
        contact_name=(contact_name or "").strip()[: v.CONTACT_NAME_MAX_LENGTH],
        is_test=is_test,
        kind=kind,
        source_channel=source_channel,
        interest_summary=interest_summary,
        owner=owner,
        created_by=created_by,
        origin_call=origin_call,
        follow_up_due_at=follow_up_due_at,
        created_at=timezone.now(),
    )
    try:
        with transaction.atomic():
            opportunity.save(force_insert=True)
    except IntegrityError:  # a concurrent request for the same call won
        if origin_call is None:
            raise
        return Opportunity.objects.get(origin_call=origin_call)
    return opportunity


def open_channel_opportunity(
    *,
    channel_code: str,
    channel_reference: str,
    owner,
    created_by,
    customer_id: UUID | None = None,
    contact_e164: str = "",
    contact_name: str = "",
    interest_summary: str = "",
    is_test: bool = False,
) -> tuple[Opportunity, bool]:
    """One opportunity per sales-channel record (a Kent WNL quotation request, B040 #8):
    idempotent on (channel, channel_reference); returns (opportunity, created). The owner is
    always an explicit choice of the caller: this function never assigns anybody."""
    if not channel_reference:
        raise DomainError(code="required", fields={"channel_reference": ["required"]})
    if owner is None:
        raise DomainError(code="owner_required")
    existing = Opportunity.objects.filter(
        channel_id=channel_code, channel_reference=channel_reference
    ).first()
    if existing is not None:
        return existing, False
    summary = _validate(v.KIND_QUOTE_REQUEST, "website", v.REGISTERED, interest_summary)
    registered = customer_id is not None
    opportunity = Opportunity(
        customer_id=customer_id,
        customer_reference=str(customer_id) if registered else "",
        registration=v.REGISTERED if registered else v.PENDING,
        contact_e164=contact_e164,
        contact_name=(contact_name or "").strip()[: v.CONTACT_NAME_MAX_LENGTH],
        is_test=is_test,
        kind=v.KIND_QUOTE_REQUEST,
        source_channel="website",
        channel_id=channel_code,
        channel_reference=channel_reference[:200],
        interest_summary=summary,
        owner=owner,
        created_by=created_by,
        created_at=timezone.now(),
    )
    try:
        with transaction.atomic():
            opportunity.save(force_insert=True)
    except IntegrityError:  # a concurrent request for the same channel record won
        return (
            Opportunity.objects.get(channel_id=channel_code, channel_reference=channel_reference),
            False,
        )
    return opportunity, True


def update_follow_up_from_call(
    opportunity_id: UUID, *, follow_up_due_at: datetime | None, now: datetime
) -> Opportunity:
    """A follow-up call was classified: schedule the next follow-up, or mark it done."""
    opportunity = Opportunity.objects.select_for_update().get(pk=opportunity_id)
    if opportunity.status != v.OPEN:
        return opportunity
    if follow_up_due_at is not None:
        opportunity.follow_up_due_at = follow_up_due_at
        opportunity.follow_up_done_at = None
    elif opportunity.follow_up_due_at is not None and opportunity.follow_up_done_at is None:
        opportunity.follow_up_done_at = now
    opportunity.save()
    return opportunity


def _own_open(opportunity_id: UUID, owner) -> Opportunity:
    opportunity = (
        Opportunity.objects.select_for_update().filter(pk=opportunity_id, owner_id=owner.pk).first()
    )
    if opportunity is None:
        raise NotFound()  # another agent's opportunity is reported as not found
    if opportunity.status != v.OPEN:
        raise FollowUpNotOpen()
    return opportunity


def schedule_follow_up(owner, opportunity_id: UUID, due_at: datetime) -> Opportunity:
    """The agent sets or moves the follow-up time of one of their own open opportunities."""
    if due_at is None:
        raise DomainError(code="required", fields={"follow_up_due_at": ["Required."]})
    with transaction.atomic():
        opportunity = _own_open(opportunity_id, owner)
        opportunity.follow_up_due_at = due_at
        opportunity.follow_up_done_at = None
        opportunity.save()
    return opportunity


def complete_follow_up(owner, opportunity_id: UUID) -> Opportunity:
    """The agent marks the follow-up as done (the opportunity itself stays open). Idempotent."""
    with transaction.atomic():
        opportunity = _own_open(opportunity_id, owner)
        if opportunity.follow_up_due_at is None:
            raise FollowUpNotOpen()
        if opportunity.follow_up_done_at is None:
            opportunity.follow_up_done_at = timezone.now()
            opportunity.save()
    return opportunity
