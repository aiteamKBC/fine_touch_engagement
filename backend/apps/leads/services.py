"""Lead management use cases (B036 / T023; follow-ups T025 §7.7).

`open_opportunity` and `update_follow_up_from_call` are called inside the caller's transaction
(for example `calls.services.record_call_outcome`), so an opportunity is saved together with the
call outcome that produced it, or not at all. The agent's follow-up actions are their own
transactions and lock the opportunity row.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.errors import Conflict, DomainError, NotFound
from apps.core.request_context import RequestContext
from apps.crm import selectors as crm_selectors
from apps.crm import vocabulary as crm_v
from apps.customer_directory.adapters import local_reference
from apps.leads import selectors
from apps.leads import vocabulary as v
from apps.leads.models import Opportunity


class FollowUpNotOpen(Conflict):
    code = "follow_up_not_open"
    default_message = "This follow-up is no longer open."


class FollowUpExists(Conflict):
    code = "follow_up_exists"
    default_message = "You already have an open follow-up for this customer."


class CustomerNotActive(Conflict):
    code = "customer_not_active"
    default_message = "The customer is archived or merged."


class FollowUpChanged(Conflict):
    code = "follow_up_changed"
    default_message = "This follow-up was changed by someone else. Refresh and try again."


class OwnerNotEligible(DomainError):
    code = "owner_not_eligible"
    default_message = "Follow-ups can be assigned only to active employees who handle calls."


def _lock_follow_ups(owner_id, customer_id) -> None:
    """Serialise follow-up decisions for one (employee, customer) inside the current
    transaction: the one-open-follow-up rule holds under concurrent requests on every path
    (customer profile, call outcome, reassignment)."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            [f"leads.follow_up:{owner_id}:{customer_id}"],
        )


def validate_follow_up_due(
    due_at: datetime | None, *, now: datetime, field: str = "follow_up_due_at"
) -> datetime:
    """A follow-up time must be given, not in the past and at most a year ahead. Times are
    compared as instants: the API carries the offset, and a time without one is read in the
    business time zone (settings.TIME_ZONE, Africa/Cairo)."""
    if due_at is None:
        raise DomainError(code="required", fields={field: ["required"]})
    if timezone.is_naive(due_at):
        due_at = timezone.make_aware(due_at)
    if due_at < now - v.FOLLOW_UP_PAST_GRACE:
        raise DomainError(code="follow_up_in_past", fields={field: ["follow_up_in_past"]})
    if due_at > now + v.FOLLOW_UP_MAX_AHEAD:
        raise DomainError(code="follow_up_too_far", fields={field: ["follow_up_too_far"]})
    return due_at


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
    context: RequestContext | None = None,
) -> Opportunity:
    """Record a new open opportunity. Retry-safe per call: the call's existing opportunity is
    returned instead of a second one.

    One open follow-up per employee and customer (2026-12-18): when the new opportunity carries
    a follow-up time and its owner already has an open follow-up for the same CRM customer, that
    earlier follow-up is marked done — the call that produced this opportunity was the contact
    it asked for — and the new time is kept on the new opportunity. Nothing is deleted: the
    earlier opportunity keeps its due time and gets a done time, and the decision is audited.
    (A call outcome cannot be refused for this, unlike scheduling from the customer profile.)"""
    interest_summary = _validate(kind, source_channel, registration, interest_summary)
    with transaction.atomic():
        if follow_up_due_at is not None and customer_id is not None:
            _lock_follow_ups(owner.pk, customer_id)
        if origin_call is not None:
            existing = Opportunity.objects.filter(origin_call=origin_call).first()
            if existing is not None:
                return existing
        if follow_up_due_at is not None and customer_id is not None:
            _supersede_follow_ups(owner, customer_id, origin_call=origin_call, context=context)
        return _insert_opportunity(
            kind=kind,
            source_channel=source_channel,
            owner=owner,
            created_by=created_by,
            registration=registration,
            customer_reference=customer_reference,
            customer_id=customer_id,
            contact_e164=contact_e164,
            contact_name=contact_name,
            is_test=is_test,
            interest_summary=interest_summary,
            origin_call=origin_call,
            follow_up_due_at=follow_up_due_at,
        )


def _supersede_follow_ups(owner, customer_id: UUID, *, origin_call, context) -> None:
    now = timezone.now()
    for previous in selectors.open_follow_ups_of_customer(owner.pk, customer_id, lock=True):
        previous.follow_up_done_at = now
        previous.save(update_fields=["follow_up_done_at", "updated_at"])
        audit.record(
            "calls.follow_up_completed",
            actor=owner,
            target=previous,
            context=context,
            metadata={
                "due_at": previous.follow_up_due_at.isoformat(),
                "origin": "superseded_by_call",
                "call_id": None if origin_call is None else str(origin_call.pk),
            },
        )


def _insert_opportunity(
    *,
    kind,
    source_channel,
    owner,
    created_by,
    registration,
    customer_reference,
    customer_id,
    contact_e164,
    contact_name,
    is_test,
    interest_summary,
    origin_call,
    follow_up_due_at,
) -> Opportunity:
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
    kind: str = v.KIND_QUOTE_REQUEST,
) -> tuple[Opportunity, bool]:
    """One opportunity per sales-channel record (a Kent WNL quotation request, B040 #8; a Shopify
    abandoned checkout followed up by a Super Admin, B049, with `kind` product interest):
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
    summary = _validate(kind, "website", v.REGISTERED, interest_summary)
    registered = customer_id is not None
    opportunity = Opportunity(
        customer_id=customer_id,
        customer_reference=str(customer_id) if registered else "",
        registration=v.REGISTERED if registered else v.PENDING,
        contact_e164=contact_e164,
        contact_name=(contact_name or "").strip()[: v.CONTACT_NAME_MAX_LENGTH],
        is_test=is_test,
        kind=kind,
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


def schedule_follow_up(
    owner, opportunity_id: UUID, due_at: datetime, *, context: RequestContext | None = None
) -> Opportunity:
    """The agent sets or moves the follow-up time of one of their own open opportunities."""
    due_at = validate_follow_up_due(due_at, now=timezone.now(), field="due_at")
    with transaction.atomic():
        opportunity = _own_open(opportunity_id, owner)
        previous = opportunity.follow_up_due_at
        opportunity.follow_up_due_at = due_at
        opportunity.follow_up_done_at = None
        opportunity.save()
        audit.record(
            "calls.follow_up_rescheduled",
            actor=owner,
            target=opportunity,
            context=context,
            metadata={
                "previous_due_at": previous.isoformat() if previous else None,
                "due_at": due_at.isoformat(),
            },
        )
    return opportunity


def complete_follow_up(
    owner, opportunity_id: UUID, *, context: RequestContext | None = None
) -> Opportunity:
    """The agent marks the follow-up as done (the opportunity itself stays open). Idempotent:
    a repeated request changes and records nothing."""
    with transaction.atomic():
        opportunity = _own_open(opportunity_id, owner)
        if opportunity.follow_up_due_at is None:
            raise FollowUpNotOpen()
        if opportunity.follow_up_done_at is None:
            opportunity.follow_up_done_at = timezone.now()
            opportunity.save()
            audit.record(
                "calls.follow_up_completed",
                actor=owner,
                target=opportunity,
                context=context,
                metadata={"due_at": opportunity.follow_up_due_at.isoformat()},
            )
    return opportunity


def schedule_customer_follow_up(
    owner,
    *,
    customer_id: UUID,
    due_at: datetime,
    kind: str = v.KIND_ENQUIRY,
    interest_summary: str = "",
    context: RequestContext | None = None,
) -> Opportunity:
    """The agent schedules a follow-up from the customer profile, without a call (2026-12-18).

    The result is an ordinary open opportunity owned by the agent, so it appears in their
    follow-up list and in preview dialling exactly like one captured during a call. Rules:
    - the customer must exist and be active (archived or merged customers are refused);
    - the number to call is the customer's primary active phone, chosen by the server; a
      customer without a phone can still be followed up (the follow-up shows no number);
    - one open follow-up per agent and customer: a second request is refused with the existing
      one's id, which the agent reschedules instead. A transaction-level lock per (agent,
      customer) keeps this true under concurrent requests (double submission, two tabs);
    - the decision is audited in the same transaction.
    """
    if kind not in v.PROFILE_FOLLOW_UP_KINDS:
        raise DomainError(code="invalid_choice", fields={"kind": list(v.PROFILE_FOLLOW_UP_KINDS)})
    summary = _validate(kind, v.CHANNEL_OTHER, v.REGISTERED, interest_summary)
    now = timezone.now()
    due_at = validate_follow_up_due(due_at, now=now, field="due_at")
    with transaction.atomic():
        _lock_follow_ups(owner.pk, customer_id)
        target = crm_selectors.follow_up_target(customer_id)
        if target is None:
            raise NotFound()
        if target.status != crm_v.ACTIVE:
            raise CustomerNotActive()
        existing = selectors.open_follow_up_of_customer(owner.pk, target.customer_id)
        if existing is not None:
            raise FollowUpExists(fields={"follow_up_id": [str(existing.pk)]})
        opportunity = Opportunity(
            customer_id=target.customer_id,
            customer_reference=local_reference(target.customer_id),
            registration=v.REGISTERED,
            contact_e164=target.phone_e164,
            contact_name=(target.display_name or "")[: v.CONTACT_NAME_MAX_LENGTH],
            is_test=False,
            kind=kind,
            source_channel=v.CHANNEL_OTHER,
            interest_summary=summary,
            owner_id=owner.pk,
            created_by_id=owner.pk,
            follow_up_due_at=due_at,
            created_at=now,
        )
        opportunity.save(force_insert=True)
        audit.record(
            "calls.follow_up_scheduled",
            actor=owner,
            target=opportunity,
            context=context,
            metadata={
                "customer_id": str(target.customer_id),
                "due_at": due_at.isoformat(),
                "kind": kind,
                "origin": "customer_profile",
                "has_phone": bool(target.phone_e164),
            },
        )
    return opportunity


# --- Supervision by Super Admins (G-2, 2026-12-18) ----------------------------------------------
# Operations staff (`calls.view_operations`) oversee every employee's open follow-ups: move one to
# another employee, change its time, or cancel it with a reason. Each action locks the record,
# refuses stale requests and is audited; the one-open-follow-up rule is kept on reassignment.


def _open_follow_up(opportunity_id: UUID) -> Opportunity:
    opportunity = Opportunity.objects.select_for_update().filter(pk=opportunity_id).first()
    if opportunity is None:
        raise NotFound()
    if (
        opportunity.status != v.OPEN
        or opportunity.follow_up_due_at is None
        or opportunity.follow_up_done_at is not None
    ):
        raise FollowUpNotOpen()
    return opportunity


def _reason(reason: str, *, required: bool) -> str:
    reason = (reason or "").strip()
    if required and not reason:
        raise DomainError(code="reason_required", fields={"reason": ["reason_required"]})
    if len(reason) > v.SUPERVISION_REASON_MAX_LENGTH:
        raise DomainError(
            code="too_long", fields={"reason": [str(v.SUPERVISION_REASON_MAX_LENGTH)]}
        )
    return reason


def reassign_follow_up(
    actor,
    opportunity_id: UUID,
    *,
    owner_id,
    expected_owner_id,
    reason: str = "",
    context: RequestContext | None = None,
) -> Opportunity:
    """Move an open follow-up (with its opportunity) to another employee who handles calls.

    Refused when the follow-up changed hands since the screen loaded it (`expected_owner_id`),
    when the new owner is not an active call-handling employee, or when the new owner already
    has an open follow-up for the same customer (one per employee and customer)."""
    reason = _reason(reason, required=False)
    from apps.accounts.selectors import active_users_with_permission

    if not active_users_with_permission("calls", "handle_calls").filter(pk=owner_id).exists():
        raise OwnerNotEligible(fields={"owner_id": ["owner_not_eligible"]})
    with transaction.atomic():
        opportunity = _open_follow_up(opportunity_id)
        if str(opportunity.owner_id) != str(expected_owner_id):
            raise FollowUpChanged()
        if str(opportunity.owner_id) == str(owner_id):
            return opportunity  # already there: nothing to change or record
        if opportunity.customer_id is not None:
            _lock_follow_ups(owner_id, opportunity.customer_id)
            existing = selectors.open_follow_up_of_customer(owner_id, opportunity.customer_id)
            if existing is not None:
                raise FollowUpExists(fields={"follow_up_id": [str(existing.pk)]})
        previous_owner = opportunity.owner_id
        opportunity.owner_id = owner_id
        opportunity.save(update_fields=["owner", "updated_at"])
        audit.record(
            "calls.follow_up_reassigned",
            actor=actor,
            target=opportunity,
            context=context,
            metadata={
                "previous_owner_id": str(previous_owner),
                "owner_id": str(owner_id),
                "reason": reason,
            },
        )
    return opportunity


def supervisor_reschedule_follow_up(
    actor, opportunity_id: UUID, due_at: datetime, *, context: RequestContext | None = None
) -> Opportunity:
    due_at = validate_follow_up_due(due_at, now=timezone.now(), field="due_at")
    with transaction.atomic():
        opportunity = _open_follow_up(opportunity_id)
        previous = opportunity.follow_up_due_at
        opportunity.follow_up_due_at = due_at
        opportunity.save(update_fields=["follow_up_due_at", "updated_at"])
        audit.record(
            "calls.follow_up_rescheduled",
            actor=actor,
            target=opportunity,
            context=context,
            metadata={
                "previous_due_at": previous.isoformat(),
                "due_at": due_at.isoformat(),
                "owner_id": str(opportunity.owner_id),
                "origin": "supervision",
            },
        )
    return opportunity


def cancel_follow_up(
    actor, opportunity_id: UUID, *, reason: str, context: RequestContext | None = None
) -> Opportunity:
    """Cancel an open follow-up with a reason: it leaves every follow-up list. The opportunity
    itself stays open (it is a sales enquiry, closed only by the future won/lost rules). The
    cancelled due time, the owner and the reason are kept in the audit trail."""
    reason = _reason(reason, required=True)
    with transaction.atomic():
        opportunity = _open_follow_up(opportunity_id)
        previous = opportunity.follow_up_due_at
        opportunity.follow_up_due_at = None
        opportunity.save(update_fields=["follow_up_due_at", "updated_at"])
        audit.record(
            "calls.follow_up_cancelled",
            actor=actor,
            target=opportunity,
            context=context,
            metadata={
                "previous_due_at": previous.isoformat(),
                "owner_id": str(opportunity.owner_id),
                "reason": reason,
            },
        )
    return opportunity


# --- quotation request assignment (owner decision D-C, 2026-12-27) ---
# A Super Admin names the employee who follows up a website quotation request, and when. The
# assignment is the request's opportunity (one per request, open_channel_opportunity) with an open
# follow-up owned by that employee, so it appears in their follow-up list and preview dialling.
# No automatic rule exists: nobody is ever assigned without a person choosing them.
# Channel reference of an opportunity opened from a Shopify abandoned checkout
# (apps.shopify.checkouts; the same value as apps.shopify.vocabulary.CHECKOUT_REFERENCE_PREFIX).
CHECKOUT_CHANNEL = "shopify"
CHECKOUT_REFERENCE_PREFIX = "checkout:"


class OpportunityClosed(Conflict):
    code = "opportunity_closed"
    default_message = "This quotation request is already closed."


def assign_channel_follow_up(
    actor,
    opportunity_id: UUID,
    *,
    owner_id,
    due_at: datetime,
    expected_owner_id,
    reason: str = "",
    first: bool = False,
    audit_actions: tuple[str, str] = ("business.quote_assigned", "business.quote_reassigned"),
    context: RequestContext | None = None,
) -> Opportunity:
    """Give a channel record's opportunity (and its follow-up) to an employee who handles calls,
    due at `due_at`: a Kent WNL quotation request (D-C) or a Shopify abandoned checkout followed up
    by a Super Admin (B049 §4.6, revision 2027-01-01). Refused when the record changed hands since
    the screen loaded it (`expected_owner_id`), when the opportunity is closed, when the new owner
    is not eligible, or when the new owner already has another open follow-up for the same
    customer. Audited with `audit_actions` (first assignment, reassignment): by default
    `business.quote_assigned` or `business.quote_reassigned`."""
    reason = _reason(reason, required=False)
    from apps.accounts.selectors import active_users_with_permission

    if not active_users_with_permission("calls", "handle_calls").filter(pk=owner_id).exists():
        raise OwnerNotEligible(fields={"owner_id": ["owner_not_eligible"]})
    due_at = validate_follow_up_due(due_at, now=timezone.now(), field="due_at")
    with transaction.atomic():
        opportunity = Opportunity.objects.select_for_update().filter(pk=opportunity_id).first()
        if opportunity is None:
            raise NotFound()
        checkout = (
            opportunity.kind == v.KIND_PRODUCT_INTEREST
            and opportunity.channel_id == CHECKOUT_CHANNEL
            and (opportunity.channel_reference or "").startswith(CHECKOUT_REFERENCE_PREFIX)
        )
        if not opportunity.channel_reference or (
            opportunity.kind != v.KIND_QUOTE_REQUEST and not checkout
        ):
            raise DomainError(code="not_quote_request")
        if opportunity.status != v.OPEN:
            raise OpportunityClosed()
        if str(opportunity.owner_id) != str(expected_owner_id):
            raise FollowUpChanged()
        if opportunity.customer_id is not None:
            _lock_follow_ups(owner_id, opportunity.customer_id)
            existing = selectors.open_follow_up_of_customer(owner_id, opportunity.customer_id)
            if existing is not None and existing.pk != opportunity.pk:
                raise FollowUpExists(fields={"follow_up_id": [str(existing.pk)]})
        previous_owner = opportunity.owner_id
        previous_due = opportunity.follow_up_due_at
        opportunity.owner_id = owner_id
        opportunity.follow_up_due_at = due_at
        opportunity.follow_up_done_at = None
        opportunity.save(
            update_fields=["owner", "follow_up_due_at", "follow_up_done_at", "updated_at"]
        )
        audit.record(
            audit_actions[0] if first else audit_actions[1],
            actor=actor,
            target=opportunity,
            context=context,
            metadata={
                "channel": opportunity.channel_id,
                "channel_reference": opportunity.channel_reference,
                "previous_owner_id": None if first else str(previous_owner),
                "owner_id": str(owner_id),
                "previous_due_at": (
                    None if first or previous_due is None else previous_due.isoformat()
                ),
                "due_at": due_at.isoformat(),
                "reason": reason,
            },
        )
    return opportunity


# --- pipeline (B041 §5, 2026-12-27) ---------------------------------------------------------------
# Stage, estimated value and closing of opportunities. The responsible employee or a supervisor
# (`orders.supervise_work`) may change an open opportunity; `won` is set only from a native order
# created from the opportunity (mark_won, inside the order's transaction, BD-10 default); `lost`
# needs a reason from the fixed list. Every change locks the row, refuses stale screens
# (`expected_stage`) and is audited.
SUPERVISE_WORK = "orders.supervise_work"


class OpportunityNotOpen(Conflict):
    code = "opportunity_not_open"
    default_message = "This opportunity is already closed."


def _pipeline_open(actor, opportunity_id: UUID) -> Opportunity:
    opportunity = Opportunity.objects.select_for_update().filter(pk=opportunity_id).first()
    if opportunity is None or (
        str(opportunity.owner_id) != str(actor.pk) and not actor.has_perm(SUPERVISE_WORK)
    ):
        raise NotFound()
    if opportunity.status != v.OPEN:
        raise OpportunityNotOpen()
    return opportunity


def update_pipeline(
    actor,
    opportunity_id: UUID,
    *,
    stage: str | None = None,
    estimated_value=None,
    clear_estimated_value: bool = False,
    expected_stage: str,
    context: RequestContext | None = None,
) -> Opportunity:
    if stage is not None and stage not in v.STAGES:
        raise DomainError(code="invalid_value", fields={"stage": ["invalid_choice"]})
    if estimated_value is not None and estimated_value < 0:
        raise DomainError(code="invalid_value", fields={"estimated_value": ["invalid_amount"]})
    with transaction.atomic():
        opportunity = _pipeline_open(actor, opportunity_id)
        if opportunity.stage != expected_stage:
            raise FollowUpChanged()
        before_stage, before_value = opportunity.stage, opportunity.estimated_value
        if stage is not None:
            opportunity.stage = stage
        if clear_estimated_value:
            opportunity.estimated_value = None
        elif estimated_value is not None:
            opportunity.estimated_value = estimated_value
        opportunity.save(update_fields=["stage", "estimated_value", "updated_at"])
        audit.record(
            "leads.opportunity_pipeline_updated",
            actor=actor,
            target=opportunity,
            context=context,
            metadata={
                "stage_before": before_stage,
                "stage": opportunity.stage,
                "estimated_value_before": None if before_value is None else str(before_value),
                "estimated_value": None
                if opportunity.estimated_value is None
                else str(opportunity.estimated_value),
            },
        )
    return opportunity


def close_lost(
    actor,
    opportunity_id: UUID,
    *,
    reason: str,
    note: str = "",
    context: RequestContext | None = None,
) -> Opportunity:
    if reason not in v.LOST_REASONS:
        raise DomainError(code="invalid_value", fields={"reason": ["invalid_choice"]})
    note = (note or "").strip()
    if reason == "other" and not note:
        raise DomainError(code="reason_required", fields={"note": ["reason_required"]})
    if len(note) > v.CLOSE_NOTE_MAX_LENGTH:
        raise DomainError(code="too_long", fields={"note": [str(v.CLOSE_NOTE_MAX_LENGTH)]})
    with transaction.atomic():
        opportunity = _pipeline_open(actor, opportunity_id)
        opportunity.status = v.LOST
        opportunity.lost_reason = reason
        opportunity.close_note = note
        opportunity.closed_at = max(timezone.now(), opportunity.created_at)
        opportunity.closed_by_id = actor.pk
        opportunity.save(
            update_fields=[
                "status",
                "lost_reason",
                "close_note",
                "closed_at",
                "closed_by",
                "updated_at",
            ]
        )
        audit.record(
            "leads.opportunity_lost",
            actor=actor,
            target=opportunity,
            context=context,
            metadata={"reason": reason, "note": note},
        )
    return opportunity


def mark_won(opportunity_id: UUID, *, sale_key: str, actor, context: RequestContext | None = None):
    """Close an open opportunity as won by a native order. Called inside the order's transaction:
    the order and the outcome are saved together or not at all. An already closed opportunity is
    left unchanged (returns None)."""
    opportunity = Opportunity.objects.select_for_update().filter(pk=opportunity_id).first()
    if opportunity is None or opportunity.status != v.OPEN:
        return None
    opportunity.status = v.WON
    opportunity.outcome_reference = sale_key
    opportunity.closed_at = max(timezone.now(), opportunity.created_at)
    opportunity.closed_by_id = actor.pk
    opportunity.save(
        update_fields=["status", "outcome_reference", "closed_at", "closed_by", "updated_at"]
    )
    audit.record(
        "leads.opportunity_won",
        actor=actor,
        target=opportunity,
        context=context,
        metadata={"sale_key": sale_key},
    )
    return opportunity


def advance_stage(opportunity_id: UUID, stage: str) -> None:
    """Move an open opportunity forward to `stage` (never backwards); used when a quotation is
    prepared from it. Inside the caller's transaction."""
    rank = {s: i for i, s in enumerate(v.STAGES)}
    opportunity = Opportunity.objects.select_for_update().filter(pk=opportunity_id).first()
    if opportunity is None or opportunity.status != v.OPEN:
        return
    if rank[stage] > rank.get(opportunity.stage, 0):
        opportunity.stage = stage
        opportunity.save(update_fields=["stage", "updated_at"])


def transfer_open_opportunities(
    actor, *, from_user_id, to_user_id, reason: str, context=None
) -> dict:
    """Move every open opportunity (with its follow-up) of one employee to another (work handover,
    B041 §7). An opportunity with an open follow-up whose customer already has an open follow-up
    of the new owner stays where it is and is reported (one open follow-up per employee and
    customer). Runs inside the caller's transaction."""
    from apps.accounts.selectors import active_users_with_permission

    if not active_users_with_permission("calls", "handle_calls").filter(pk=to_user_id).exists():
        raise OwnerNotEligible(fields={"to_user_id": ["owner_not_eligible"]})
    moved, skipped = [], []
    candidates = list(
        Opportunity.objects.select_for_update()
        .filter(owner_id=from_user_id, status=v.OPEN)
        .order_by("created_at", "id")
    )
    for opportunity in candidates:
        open_due = (
            opportunity.follow_up_due_at is not None and opportunity.follow_up_done_at is None
        )
        if open_due and opportunity.customer_id is not None:
            _lock_follow_ups(to_user_id, opportunity.customer_id)
            if selectors.open_follow_up_of_customer(to_user_id, opportunity.customer_id):
                skipped.append(str(opportunity.pk))
                continue
        opportunity.owner_id = to_user_id
        opportunity.save(update_fields=["owner", "updated_at"])
        moved.append(str(opportunity.pk))
    audit.record(
        "leads.opportunities_transferred",
        actor=actor,
        target_type="accounts.user",
        target_id=str(from_user_id),
        context=context,
        metadata={
            "to_user_id": str(to_user_id),
            "moved": len(moved),
            "skipped": len(skipped),
            "reason": reason,
        },
    )
    return {"moved": moved, "skipped": skipped}


# --- Unified sales workspace (B043 / T031) -------------------------------------------------------
class OpportunityOtherCustomer(DomainError):
    code = "invalid_value"
    default_message = "This opportunity belongs to another customer."


def workspace_opportunity(
    actor,
    *,
    customer_id: UUID,
    kind: str,
    source_channel: str,
    interest_summary: str = "",
    opportunity_id: UUID | None = None,
    follow_up_due_at: datetime | None = None,
    lost_reason: str = "",
    lost_note: str = "",
    context: RequestContext | None = None,
) -> Opportunity:
    """Record the outcome of a workspace conversation on an opportunity (inside the caller's
    transaction). Every rule is an existing one:

    - continue `opportunity_id` (open, this customer or a customer merged into it, owned by the
      employee or supervised with `orders.supervise_work`), or open a new opportunity owned by
      the employee; the lifecycle stage of the customer is never changed here;
    - a follow-up time follows the call-outcome rule: this conversation was the contact the
      owner's other open follow-ups of the customer asked for, so they are marked done (audited,
      nothing deleted) and the new time is kept on this opportunity — one open follow-up per
      employee and customer;
    - a lost reason closes the opportunity as lost (`close_lost`: same reasons and checks).
    """
    summary = _validate(kind, source_channel, v.REGISTERED, interest_summary)
    now = timezone.now()
    if follow_up_due_at is not None:
        follow_up_due_at = validate_follow_up_due(follow_up_due_at, now=now)
    target = crm_selectors.follow_up_target(customer_id)
    if target is None:
        raise NotFound()
    if target.status != crm_v.ACTIVE:
        raise CustomerNotActive()
    with transaction.atomic():
        if opportunity_id is not None:
            opportunity = _pipeline_open(actor, opportunity_id)
            group = {str(x) for x in crm_selectors.customer_group(customer_id)}
            if str(opportunity.customer_id) not in group:
                raise OpportunityOtherCustomer(fields={"opportunity_id": ["not_this_customer"]})
            if summary and summary != opportunity.interest_summary:
                opportunity.interest_summary = summary
                opportunity.save(update_fields=["interest_summary", "updated_at"])
            owner_id = opportunity.owner_id
        else:
            opportunity = None
            owner_id = actor.pk
        if follow_up_due_at is not None:
            _lock_follow_ups(owner_id, target.customer_id)
        if opportunity is None:
            opportunity = Opportunity(
                customer_id=target.customer_id,
                customer_reference=local_reference(target.customer_id),
                registration=v.REGISTERED,
                contact_e164=target.phone_e164,
                contact_name=(target.display_name or "")[: v.CONTACT_NAME_MAX_LENGTH],
                is_test=False,
                kind=kind,
                source_channel=source_channel,
                interest_summary=summary,
                owner_id=owner_id,
                created_by_id=actor.pk,
                created_at=now,
            )
            opportunity.save(force_insert=True)
        if follow_up_due_at is not None:
            for previous in selectors.open_follow_ups_of_customer(
                owner_id, target.customer_id, lock=True
            ):
                if previous.pk == opportunity.pk:
                    continue
                previous.follow_up_done_at = now
                previous.save(update_fields=["follow_up_done_at", "updated_at"])
                audit.record(
                    "calls.follow_up_completed",
                    actor=actor,
                    target=previous,
                    context=context,
                    metadata={
                        "due_at": previous.follow_up_due_at.isoformat(),
                        "origin": "superseded_by_sales_workspace",
                    },
                )
            previous_due = opportunity.follow_up_due_at
            opportunity.follow_up_due_at = follow_up_due_at
            opportunity.follow_up_done_at = None
            opportunity.save(update_fields=["follow_up_due_at", "follow_up_done_at", "updated_at"])
            audit.record(
                "calls.follow_up_scheduled",
                actor=actor,
                target=opportunity,
                context=context,
                metadata={
                    "customer_id": str(target.customer_id),
                    "due_at": follow_up_due_at.isoformat(),
                    "previous_due_at": previous_due.isoformat() if previous_due else None,
                    "kind": opportunity.kind,
                    "origin": "sales_workspace",
                    "has_phone": bool(opportunity.contact_e164),
                },
            )
        if lost_reason:
            opportunity = close_lost(
                actor, opportunity.pk, reason=lost_reason, note=lost_note, context=context
            )
    return opportunity
