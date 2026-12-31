"""Inbox use cases (B045 / T034-T035): staff actions on conversations.

Every action checks access first (agents act only on conversations assigned to them; holders of
view_all_conversations on all), takes the conversation row lock, applies the change, writes a
conversation event and an audit record (ids and codes only: never message bodies, phone numbers
or tokens) and sends a live hint after commit. Updates that carry `version` refuse a stale
screen (409 conversation_changed).
"""

from __future__ import annotations

import re

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core import idempotency
from apps.core.errors import Conflict, DomainError, Forbidden, NotFound
from apps.messaging import identity, outbound, selectors
from apps.messaging import permissions as p
from apps.messaging import policy as pol
from apps.messaging import vocabulary as v


class ConversationChanged(Conflict):
    code = "conversation_changed"
    default_message = "This conversation was changed by someone else. Refresh and try again."


IdempotencyConflict = idempotency.IdempotencyConflict  # one definition (apps.core)


class PhoneHasOwner(Conflict):
    code = "phone_has_owner"
    default_message = "This phone number already belongs to a customer."

    def __init__(self, existing_customer_id):
        self.existing_customer_id = str(existing_customer_id)
        super().__init__(fields={"phone": ["has_owner"]})


class MessagingNotReady(Conflict):
    code = "messaging_not_ready"
    default_message = "Conversations are not available yet."


def require_ready() -> None:
    if not selectors.available():
        raise MessagingNotReady()


# --- helpers -------------------------------------------------------------------------------------
def event(conversation, kind, *, actor=None, from_value="", to_value="", reason="", seconds=None):
    from apps.messaging.models import ConversationEvent

    return ConversationEvent.objects.create(
        conversation=conversation,
        kind=kind,
        actor=actor,
        from_value=str(from_value or "")[:60],
        to_value=str(to_value or "")[:60],
        reason=(reason or "")[: v.REASON_MAX],
        seconds=seconds,
    )


def notify(conversation, *extra_user_ids) -> None:
    from apps.calls import realtime

    users = {str(u) for u in (conversation.assigned_to_id, *extra_user_ids) if u}
    groups = tuple(realtime.agent_group(u) for u in sorted(users)) + (realtime.OPERATIONS_GROUP,)
    realtime.notify(groups, "conversations")


def _check_version(conversation, version) -> None:
    if version is not None and int(version) != conversation.version:
        raise ConversationChanged()


def _save(conversation, fields: list[str]) -> None:
    conversation.version += 1
    conversation.updated_at = timezone.now()
    conversation.save(update_fields=[*fields, "version", "updated_at"])


def _locked(actor, conversation_id):
    require_ready()
    return selectors.visible(actor, conversation_id, lock=True)


def eligible_assignee(user_id, field: str = "user_id"):
    from apps.accounts.selectors import active_users_with_permission

    user = (
        active_users_with_permission("messaging", "handle_conversations").filter(pk=user_id).first()
    )
    if user is None:
        raise DomainError(code="employee_not_eligible", fields={field: ["employee_not_eligible"]})
    return user


def _reason(value, *, required: bool = False) -> str:
    value = (value or "").strip()
    if required and not value:
        raise DomainError(code="invalid_value", fields={"reason": ["required"]})
    if len(value) > v.REASON_MAX:
        raise DomainError(code="invalid_value", fields={"reason": ["too_long"]})
    return value


# --- assignment ----------------------------------------------------------------------------------
def _set_assignee(conversation, user, *, actor, kind, reason, context, action) -> None:
    previous = conversation.assigned_to_id
    conversation.assigned_to = user
    conversation.assigned_at = timezone.now() if user else None
    _save(conversation, ["assigned_to", "assigned_at"])
    event(
        conversation,
        kind,
        actor=actor,
        from_value=previous or "",
        to_value=user.pk if user else "",
        reason=reason,
    )
    audit.record(
        action,
        actor=actor,
        target=conversation,
        context=context,
        system=actor is None,
        metadata={
            "from_user_id": str(previous) if previous else None,
            "to_user_id": str(user.pk) if user else None,
            "reason": reason,
        },
    )
    notify(conversation, previous)


def assign(actor, conversation_id, *, user_id, reason="", version=None, context=None):
    if not actor.has_perm(p.ASSIGN):
        raise Forbidden(code="assignment_not_allowed")
    reason = _reason(reason)
    with transaction.atomic():
        conversation = _locked(actor, conversation_id)
        _check_version(conversation, version)
        if user_id is None:
            if conversation.assigned_to_id is None:
                return conversation
            _set_assignee(
                conversation,
                None,
                actor=actor,
                kind="unassigned",
                reason=reason,
                context=context,
                action="messaging.assigned",
            )
            return conversation
        user = eligible_assignee(user_id)
        if str(conversation.assigned_to_id) == str(user.pk):
            return conversation
        _set_assignee(
            conversation,
            user,
            actor=actor,
            kind="assigned",
            reason=reason,
            context=context,
            action="messaging.assigned",
        )
        return conversation


def transfer(actor, conversation_id, *, user_id, reason, version=None, context=None):
    reason = _reason(reason, required=True)
    with transaction.atomic():
        conversation = _locked(actor, conversation_id)
        is_assignee = str(conversation.assigned_to_id or "") == str(actor.pk)
        if not (actor.has_perm(p.ASSIGN) or (is_assignee and actor.has_perm(p.HANDLE))):
            raise Forbidden(code="transfer_not_allowed")
        _check_version(conversation, version)
        user = eligible_assignee(user_id)
        if str(conversation.assigned_to_id) == str(user.pk):
            raise DomainError(code="invalid_value", fields={"user_id": ["same_employee"]})
        _set_assignee(
            conversation,
            user,
            actor=actor,
            kind="transferred",
            reason=reason,
            context=context,
            action="messaging.transferred",
        )
        return conversation


def auto_assign(conversation) -> bool:
    """Routing of an unassigned conversation (inside the caller's transaction)."""
    from apps.messaging import routing

    if conversation.assigned_to_id is not None:
        return False
    user = routing.pick_assignee(conversation.contact_id, exclude_conversation_id=conversation.pk)
    if user is None:
        return False
    conversation.assigned_to = user
    conversation.assigned_at = timezone.now()
    _save(conversation, ["assigned_to", "assigned_at"])
    event(conversation, "assigned", to_value=user.pk, reason="automatic")
    audit.record(
        "messaging.assigned",
        target=conversation,
        system=True,
        metadata={"from_user_id": None, "to_user_id": str(user.pk), "reason": "automatic"},
    )
    return True


def transfer_open_conversations(actor, *, from_user_id, to_user_id, reason, context=None) -> dict:
    """Work handover (orders.handover kind `conversations`): move every open or pending
    conversation of an employee. Inside the caller's transaction."""
    from apps.messaging.models import Conversation

    if not (actor.has_perm(p.ASSIGN) or actor.has_perm("orders.supervise_work")):
        raise Forbidden(code="assignment_not_allowed")
    rows = list(
        Conversation.objects.select_for_update().filter(
            assigned_to_id=from_user_id, status__in=v.ACTIVE_STATUSES
        )
    )
    if not rows:
        return {"moved": 0, "skipped": []}
    target = eligible_assignee(to_user_id, "to_user_id")
    now = timezone.now()
    for conversation in rows:
        conversation.assigned_to = target
        conversation.assigned_at = now
        _save(conversation, ["assigned_to", "assigned_at"])
        event(
            conversation,
            "transferred",
            actor=actor,
            from_value=from_user_id,
            to_value=target.pk,
            reason=reason,
        )
    if rows:
        audit.record(
            "messaging.transferred",
            actor=actor,
            target_type="accounts.user",
            target_id=str(from_user_id),
            context=context,
            metadata={"to_user_id": str(target.pk), "reason": reason, "moved": len(rows)},
        )
        from apps.calls import realtime

        realtime.notify(
            (
                realtime.agent_group(from_user_id),
                realtime.agent_group(target.pk),
                realtime.OPERATIONS_GROUP,
            ),
            "conversations",
        )
    return {"moved": len(rows), "skipped": []}


# --- status --------------------------------------------------------------------------------------
def change_status(actor, conversation_id, *, status, version=None, context=None):
    if status not in v.CONVERSATION_STATUSES:
        raise DomainError(code="invalid_value", fields={"status": ["invalid_choice"]})
    with transaction.atomic():
        conversation = _locked(actor, conversation_id)
        _check_version(conversation, version)
        previous = conversation.status
        if previous == status:
            return conversation
        now = timezone.now()
        fields = ["status"]
        conversation.status = status
        if status == v.CLOSED:
            conversation.closed_at = now
            conversation.awaiting_reply = False
            fields += ["closed_at", "awaiting_reply"]
        elif previous == v.CLOSED:  # staff reopen: a new cycle
            conversation.cycle += 1
            conversation.cycle_opened_at = now
            conversation.first_response_at = None
            conversation.closed_at = None
            fields += ["cycle", "cycle_opened_at", "first_response_at", "closed_at"]
        _save(conversation, fields)
        event(conversation, "status_changed", actor=actor, from_value=previous, to_value=status)
        if previous == v.CLOSED:
            event(conversation, "reopened", actor=actor, to_value=conversation.cycle)
        audit.record(
            "messaging.status_changed",
            actor=actor,
            target=conversation,
            context=context,
            metadata={"from": previous, "to": status, "cycle": conversation.cycle},
        )
        notify(conversation)
        return conversation


# --- notes ---------------------------------------------------------------------------------------
def add_note(actor, conversation_id, *, body, context=None):
    from apps.messaging.models import ConversationNote

    body = (body or "").strip()
    if not body:
        raise DomainError(code="invalid_value", fields={"body": ["required"]})
    if len(body) > v.NOTE_MAX:
        raise DomainError(code="invalid_value", fields={"body": ["too_long"]})
    with transaction.atomic():
        conversation = _locked(actor, conversation_id)
        note = ConversationNote.objects.create(conversation=conversation, author=actor, body=body)
        notify(conversation)
        return note


# --- sending -------------------------------------------------------------------------------------
TEMPLATE_PLACEHOLDER = re.compile(r"\{\{(\d+)\}\}")


def render_template(preview: str, params: list) -> str:
    def replace(match):
        index = int(match.group(1)) - 1
        return str(params[index]) if 0 <= index < len(params) else match.group(0)

    return TEMPLATE_PLACEHOLDER.sub(replace, preview or "")


def _latest_inbound_comment(conversation):
    from apps.messaging.models import Message

    return (
        Message.objects.filter(conversation=conversation, direction=v.INBOUND, kind=v.K_COMMENT)
        .order_by("-occurred_at", "-id")
        .first()
    )


def _message_in(conversation, message_id):
    from apps.messaging.models import Message

    if not message_id:
        return None
    message = Message.objects.filter(pk=message_id, conversation=conversation).first()
    if message is None:
        raise DomainError(code="invalid_value", fields={"reply_to_id": ["not_this_conversation"]})
    return message


MESSAGE_SENT = "messaging.message_sent"


def _same_message(existing, conversation_id, request_digest: str) -> None:
    """A repeated request key is the same request only for the same conversation and content
    (5B-B04); otherwise 409 `idempotency_conflict`."""
    if str(existing.conversation_id) != str(conversation_id):
        raise IdempotencyConflict()
    idempotency.ensure_same(
        existing,
        action=MESSAGE_SENT,
        request_digest=request_digest,
        target=("messaging.conversation", str(existing.conversation_id)),
        metadata_filter={"message_id": str(existing.pk)},
    )


def send_message(actor, conversation_id, data: dict, *, context=None):
    """Queue a staff message. Returns (message, created); a repeated request key returns the
    first message."""
    from apps.messaging.models import Message, MessageTemplate

    require_ready()
    request_key = str(data.get("request_key") or "").strip()[:64]
    if not request_key:
        raise DomainError(code="invalid_value", fields={"request_key": ["required"]})
    request_digest = idempotency.digest(
        "messaging.message", request_key, {**data, "conversation": conversation_id}
    )
    existing = Message.objects.filter(sender_user_id=actor.pk, request_key=request_key).first()
    if existing is not None:
        _same_message(existing, conversation_id, request_digest)
        selectors.visible(actor, conversation_id)
        return existing, False
    mode = data.get("mode") or ""
    if mode not in v.OUTBOUND_MODES:
        raise DomainError(code="invalid_value", fields={"mode": ["invalid_choice"]})
    with transaction.atomic():
        conversation = _locked(actor, conversation_id)
        now = timezone.now()
        body = (data.get("body") or "").strip()
        template = None
        params = [str(x)[:1024] for x in (data.get("template_params") or [])]
        if mode == v.M_TEMPLATE:
            template = MessageTemplate.objects.filter(
                pk=data.get("template_id"),
                channel_account_id=conversation.channel_account_id,
                status="approved",
            ).first()
            if template is None:
                raise DomainError(code="invalid_value", fields={"template_id": ["not_available"]})
            if len(params) != template.parameter_count:
                raise DomainError(
                    code="invalid_value",
                    fields={"template_params": [str(template.parameter_count)]},
                )
            body = render_template(template.body_preview, params)[: v.BODY_MAX]
        reply_to = _message_in(conversation, data.get("reply_to_id"))
        private_for = None
        if mode in (v.M_COMMENT_REPLY, v.M_PRIVATE_REPLY):
            target = reply_to if reply_to and reply_to.kind == v.K_COMMENT else None
            target = target or _latest_inbound_comment(conversation)
            if target is None:
                raise Conflict(code=v.R_NO_INBOUND)
            if mode == v.M_COMMENT_REPLY:
                reply_to = target
            else:
                private_for, reply_to = target, None
        conv_input = selectors.policy_input(conversation)
        if private_for is not None:  # the chosen comment, not necessarily the latest one
            conv_input.private_reply_target_at = private_for.occurred_at
            conv_input.private_reply_used = Message.objects.filter(
                private_reply_for=private_for
            ).exists()
        decision = pol.evaluate(conv_input, now, selectors.policy_settings())
        refusal = pol.check_send(
            conv_input,
            decision,
            mode=mode,
            body=body,
            template_category=template.category if template else None,
        )
        if refusal:
            raise Conflict(code=refusal)
        try:
            with transaction.atomic():
                message = Message.objects.create(
                    conversation=conversation,
                    channel_account_id=conversation.channel_account_id,
                    direction=v.OUTBOUND,
                    kind=v.K_TEMPLATE
                    if mode == v.M_TEMPLATE
                    else (v.K_COMMENT if mode == v.M_COMMENT_REPLY else v.K_TEXT),
                    body=body,
                    occurred_at=now,
                    sender_user=actor,
                    mode=mode,
                    template=template,
                    template_params=params,
                    reply_to=reply_to,
                    private_reply_for=private_for,
                    delivery_status=v.QUEUED,
                    delivery_updated_at=now,
                    request_key=request_key,
                )
        except IntegrityError:
            existing = Message.objects.filter(
                sender_user_id=actor.pk, request_key=request_key
            ).first()
            if existing is not None:
                _same_message(existing, conversation_id, request_digest)
                return existing, False
            raise Conflict(code=v.R_PRIVATE_REPLY_USED) from None
        fields = ["last_outbound_at", "last_message_at", "last_message_preview", "awaiting_reply"]
        if conversation.first_response_at is None:
            seconds = max(0, int((now - conversation.cycle_opened_at).total_seconds()))
            conversation.first_response_at = now
            fields.append("first_response_at")
            event(conversation, "first_response", actor=actor, seconds=seconds)
        conversation.last_outbound_at = now
        conversation.last_message_at = now
        conversation.last_message_preview = body[: v.PREVIEW_MAX]
        conversation.awaiting_reply = False
        _save(conversation, fields)
        audit.record(
            MESSAGE_SENT,
            actor=actor,
            target=conversation,
            context=context,
            metadata={
                "message_id": str(message.pk),
                "mode": mode,
                "template_id": str(template.pk) if template else None,
                idempotency.DIGEST_KEY: request_digest,
            },
        )
        outbound.schedule(message.pk)
        notify(conversation)
        return message, True


def retry_message(actor, message_id, *, context=None):
    from apps.messaging.models import Message

    require_ready()
    with transaction.atomic():
        message = Message.objects.select_for_update().filter(pk=message_id).first()
        if message is None or message.direction != v.OUTBOUND:
            raise NotFound()
        conversation = selectors.visible(actor, message.conversation_id)
        if str(message.sender_user_id or "") != str(actor.pk) and not p.sees_all(actor):
            raise NotFound()
        if message.delivery_status != v.FAILED:
            raise Conflict(code="not_failed")
        decision = selectors.evaluate_policy(conversation)
        if not decision["can_reply"]:
            raise Conflict(code=decision["reason"] or v.R_MODE_NOT_ALLOWED)
        message.delivery_status = v.QUEUED
        message.delivery_updated_at = timezone.now()
        message.error_code = ""
        message.error_title = ""
        message.attempts = 0
        message.save(
            update_fields=[
                "delivery_status",
                "delivery_updated_at",
                "error_code",
                "error_title",
                "attempts",
            ]
        )
        audit.record(
            "messaging.message_retried",
            actor=actor,
            target=conversation,
            context=context,
            metadata={"message_id": str(message.pk)},
        )
        outbound.schedule(message.pk)
        notify(conversation)
        return message


# --- identity ------------------------------------------------------------------------------------
def link_customer(actor, conversation_id, *, customer_id, reason="", version=None, context=None):
    from apps.crm import vocabulary as cv
    from apps.crm.models import Customer
    from apps.crm.selectors import surviving_customer_id

    reason = _reason(reason)
    with transaction.atomic():
        conversation = _locked(actor, conversation_id)
        _check_version(conversation, version)
        contact = conversation.contact
        target = surviving_customer_id(customer_id)
        if target is None or not Customer.objects.filter(pk=target, status=cv.ACTIVE).exists():
            raise DomainError(code="customer_not_found", fields={"customer_id": ["not_found"]})
        previous = contact.customer_id
        if previous and str(previous) == str(target):
            return conversation
        if previous:
            if not p.sees_all(actor):
                raise Forbidden(code="relink_not_allowed")
            if not reason:
                raise DomainError(code="invalid_value", fields={"reason": ["required"]})
        attached = identity.set_link(contact, target, method=v.LINK_STAFF_CONFIRMED, actor=actor)
        _save(conversation, [])
        event(
            conversation,
            "customer_linked",
            actor=actor,
            from_value=previous or "",
            to_value=target,
            reason=reason,
        )
        audit.record(
            "messaging.customer_linked",
            actor=actor,
            target=conversation,
            context=context,
            metadata={
                "customer_id": str(target),
                "previous_customer_id": str(previous) if previous else None,
                "contact_id": str(contact.pk),
                "interactions_attached": attached,
                "reason": reason,
            },
        )
        notify(conversation)
        return conversation


def create_customer(actor, conversation_id, data: dict, *, context=None):
    """Register a customer from the conversation and link it. A phone number that already has
    an owner is refused with that owner's ID so the screen offers linking instead (never an
    automatic merge)."""
    from apps.crm import services as crm
    from apps.crm import vocabulary as cv
    from apps.crm.normalization import InvalidEmail, InvalidPhone, normalize_email, normalize_phone

    full_name = (data.get("full_name") or "").strip()[:200]
    if not full_name:
        raise DomainError(code="invalid_value", fields={"full_name": ["required"]})
    request_key = str(data.get("request_key") or "").strip()
    if not request_key:
        raise DomainError(code="invalid_value", fields={"request_key": ["required"]})
    phone = None
    if data.get("phone"):
        try:
            phone = normalize_phone(data["phone"])
        except InvalidPhone:
            raise DomainError(code="invalid_value", fields={"phone": ["invalid"]}) from None
    email = None
    if data.get("email"):
        try:
            email = normalize_email(data["email"])
        except InvalidEmail:
            raise DomainError(code="invalid_value", fields={"email": ["invalid"]}) from None
    with transaction.atomic():
        conversation = _locked(actor, conversation_id)
        contact = conversation.contact
        if contact.customer_id:
            # A repeated request (same request key) returns the customer it already created.
            from apps.audit import selectors as audit_selectors

            replay = audit_selectors.audit_events(
                target_id=str(conversation.pk), action_prefix="messaging.customer_created"
            ).filter(
                metadata__request_key=str(request_key),
                metadata__customer_id=str(contact.customer_id),
            )
            if replay.exists():
                return contact.customer_id
            raise Conflict(code="already_linked")
        if phone:
            owners = identity.phone_owners(phone)
            if owners:
                raise PhoneHasOwner(owners[0])
        registration = crm.register_customer(
            idempotency_key=f"messaging:{conversation.pk}:{request_key}"[:200],
            full_name=full_name,
            phone=phone,
            email=email,
            source_system=cv.SOURCE_ENGAGEMENT_CENTER,
            source_reference=f"{contact.platform}:{identity.platform_identity(contact)}"[:200],
            external_system=contact.platform,
            external_reference_type=cv.PLATFORM_USER,
            external_id=identity.platform_identity(contact),
            actor=actor,
            context=context,
        )
        attached = identity.set_link(
            contact, registration.customer_id, method=v.LINK_CREATED, actor=actor
        )
        _save(conversation, [])
        event(conversation, "customer_linked", actor=actor, to_value=registration.customer_id)
        audit.record(
            "messaging.customer_created",
            actor=actor,
            target=conversation,
            context=context,
            metadata={
                "customer_id": str(registration.customer_id),
                "created": registration.created,
                "request_key": str(request_key),
                "contact_id": str(contact.pk),
                "interactions_attached": attached,
            },
        )
        notify(conversation)
        return registration.customer_id


# --- sales and service handoffs ------------------------------------------------------------------
def link_records(conversation, records, *, actor, request_key=None) -> None:
    """Link created records to the conversation (idempotent per kind and record)."""
    from apps.messaging.models import ConversationLink

    for kind, object_id in records:
        if object_id is None:
            continue
        ConversationLink.objects.get_or_create(
            conversation=conversation,
            kind=kind,
            object_id=object_id,
            defaults={"created_by": actor, "request_key": request_key},
        )


def open_lead(actor, conversation_id, data: dict, *, context=None):
    """An open opportunity from the conversation (leads.services.open_opportunity). Returns
    (opportunity, created); one opportunity per employee and request key."""
    from apps.leads import services as leads
    from apps.leads import vocabulary as lv
    from apps.leads.models import Opportunity
    from apps.messaging.models import ConversationLink

    require_ready()
    request_key = data["request_key"]
    existing = ConversationLink.objects.filter(
        created_by_id=actor.pk, request_key=request_key, kind=v.LINK_OPPORTUNITY
    ).first()
    if existing is not None:
        if str(existing.conversation_id) != str(conversation_id):
            raise IdempotencyConflict()
        return Opportunity.objects.get(pk=existing.object_id), False
    kind = data.get("kind") or lv.KIND_ENQUIRY
    if kind not in lv.PROFILE_FOLLOW_UP_KINDS:
        raise DomainError(code="invalid_value", fields={"kind": ["invalid_choice"]})
    due = data.get("follow_up_due_at")
    with transaction.atomic():
        conversation = _locked(actor, conversation_id)
        # A concurrent request with the same key may have committed while this one waited for
        # the conversation lock: return its opportunity instead of failing (5B-B06).
        existing = ConversationLink.objects.filter(
            created_by_id=actor.pk, request_key=request_key, kind=v.LINK_OPPORTUNITY
        ).first()
        if existing is not None:
            if str(existing.conversation_id) != str(conversation_id):
                raise IdempotencyConflict()
            return Opportunity.objects.get(pk=existing.object_id), False
        contact = conversation.contact
        if due is not None:
            due = leads.validate_follow_up_due(due, now=timezone.now())
        customer_id = contact.customer_id
        opportunity = leads.open_opportunity(
            kind=kind,
            source_channel=v.LEAD_SOURCE_OF_PLATFORM[contact.platform],
            owner=actor,
            created_by=actor,
            registration=lv.REGISTERED if customer_id else lv.PENDING,
            customer_reference=str(customer_id) if customer_id else "",
            customer_id=customer_id,
            contact_e164=contact.phone_e164 if not customer_id else "",
            contact_name=contact.display_name or contact.username,
            interest_summary=data.get("interest_summary") or "",
            follow_up_due_at=due,
            context=context,
        )
        link_records(
            conversation,
            [(v.LINK_OPPORTUNITY, opportunity.pk)],
            actor=actor,
            request_key=request_key,
        )
        audit.record(
            "messaging.lead_created",
            actor=actor,
            target=opportunity,
            context=context,
            metadata={
                "origin": "conversation",
                "conversation_id": str(conversation.pk),
                "source_channel": opportunity.source_channel,
                "kind": kind,
            },
        )
        notify(conversation)
        return opportunity, True


def open_case(actor, conversation_id, data: dict, *, context=None):
    """A customer service case from the conversation (orders.cases.create_case). The contact
    must be linked to a customer first."""
    from apps.orders import cases

    if not actor.has_perm("orders.manage_cases"):
        raise Forbidden(code="cases_not_allowed")
    with transaction.atomic():
        conversation = _locked(actor, conversation_id)
        customer_id = conversation.contact.customer_id
        if not customer_id:
            raise Conflict(code="customer_required")
        case, created = cases.create_case(
            actor,
            {
                "request_key": data["request_key"],
                "customer_id": customer_id,
                "category": data.get("category"),
                "priority": data.get("priority") or "normal",
                "subject": data.get("subject"),
                "description": data.get("description") or "",
                "order_id": data.get("order_id"),
            },
            context=context,
        )
        link_records(conversation, [(v.LINK_CASE, case.pk)], actor=actor)
        notify(conversation)
        return case, created


def link_workspace_outcome(actor, conversation_id, row) -> None:
    """Sales workspace (orders.workspace): link the outcome's records to the conversation, in
    the outcome's transaction. The actor must be able to access the conversation."""
    conversation = selectors.visible(actor, conversation_id, lock=True)
    link_records(
        conversation,
        [
            (v.LINK_OPPORTUNITY, row.opportunity_id),
            (v.LINK_QUOTATION, row.quotation_id),
            (v.LINK_RESERVATION, row.reservation_id),
            (v.LINK_ORDER, row.order_id),
        ],
        actor=actor,
    )
    notify(conversation)


def check_workspace_access(actor, conversation_id) -> None:
    if not selectors.available():
        raise MessagingNotReady()
    selectors.visible(actor, conversation_id)


# --- consent -------------------------------------------------------------------------------------
def record_consent(actor, conversation_id, *, purpose, state, evidence="", context=None):
    from apps.messaging.models import ConsentRecord

    if purpose not in v.CONSENT_PURPOSES:
        raise DomainError(code="invalid_value", fields={"purpose": ["invalid_choice"]})
    if state not in v.CONSENT_STATES:
        raise DomainError(code="invalid_value", fields={"state": ["invalid_choice"]})
    evidence = (evidence or "").strip()
    if not evidence:
        raise DomainError(code="invalid_value", fields={"evidence": ["required"]})
    if len(evidence) > v.EVIDENCE_MAX:
        raise DomainError(code="invalid_value", fields={"evidence": ["too_long"]})
    with transaction.atomic():
        conversation = _locked(actor, conversation_id)
        contact = conversation.contact
        record = ConsentRecord.objects.create(
            contact=contact,
            customer_id=contact.customer_id,
            platform=contact.platform,
            purpose=purpose,
            state=state,
            source="staff_recorded",
            evidence=evidence,
            recorded_by=actor,
        )
        event(conversation, "consent", actor=actor, from_value=purpose, to_value=state)
        audit.record(
            "messaging.consent_recorded",
            actor=actor,
            target=conversation,
            context=context,
            metadata={"purpose": purpose, "state": state, "consent_id": str(record.pk)},
        )
        notify(conversation)
        return record


# --- thread control ------------------------------------------------------------------------------
def _thread_control(actor, conversation_id, *, take: bool, context=None):
    from apps.messaging import registry

    with transaction.atomic():
        conversation = _locked(actor, conversation_id)
        target = v.OWNER_CRM if take else v.OWNER_OTHER_APP
        if conversation.thread_owner == target:
            return conversation
        if conversation.channel not in v.DM_CHANNELS:
            raise Conflict(code="thread_control_not_supported")
        provider = registry.get_provider()
        account = registry.account_ref(conversation.channel_account)
        scoped = conversation.contact.scoped_id
        result = (
            provider.take_thread_control(account, scoped)
            if take
            else provider.pass_thread_control(account, scoped)
        )
        if not result.ok:
            raise Conflict(code=result.error_code or v.R_SENDING_UNAVAILABLE)
        previous = conversation.thread_owner
        conversation.thread_owner = target
        _save(conversation, ["thread_owner"])
        kind = "thread_taken" if take else "thread_released"
        event(conversation, kind, actor=actor, from_value=previous, to_value=target)
        audit.record(
            f"messaging.{kind}",
            actor=actor,
            target=conversation,
            context=context,
            metadata={"from": previous, "to": target},
        )
        notify(conversation)
        return conversation


def take_over(actor, conversation_id, *, context=None):
    return _thread_control(actor, conversation_id, take=True, context=context)


def release(actor, conversation_id, *, context=None):
    return _thread_control(actor, conversation_id, take=False, context=context)


# --- channel administration (manage_channels) ----------------------------------------------------
ACCOUNT_FIELDS = ("display_name", "status", "receive_enabled", "sending_enabled", "credential_ref")
CREDENTIAL_REF = re.compile(r"^[A-Za-z0-9_]{0,40}$")


def _account_values(data: dict) -> dict:
    values = {k: data[k] for k in ACCOUNT_FIELDS if k in data}
    if "status" in values and values["status"] not in v.ACCOUNT_STATES:
        raise DomainError(code="invalid_value", fields={"status": ["invalid_choice"]})
    if "credential_ref" in values:
        values["credential_ref"] = (values["credential_ref"] or "").strip().upper()
        if not CREDENTIAL_REF.match(values["credential_ref"]):
            raise DomainError(code="invalid_value", fields={"credential_ref": ["invalid"]})
    if "display_name" in values:
        values["display_name"] = (values["display_name"] or "").strip()[:200]
        if not values["display_name"]:
            raise DomainError(code="invalid_value", fields={"display_name": ["required"]})
    return values


def _account_audit(values: dict) -> dict:
    return {k: val for k, val in values.items() if k != "display_name"}


def create_account(actor, data: dict, *, context=None):
    from apps.messaging.models import ChannelAccount

    require_ready()
    if not actor.has_perm(p.MANAGE_CHANNELS):
        raise Forbidden()
    platform = data.get("platform")
    if platform not in v.PLATFORMS:
        raise DomainError(code="invalid_value", fields={"platform": ["invalid_choice"]})
    external_id = (data.get("external_id") or "").strip()[:64]
    if not external_id:
        raise DomainError(code="invalid_value", fields={"external_id": ["required"]})
    values = _account_values({"status": v.ACCOUNT_DISABLED, **data})
    with transaction.atomic():
        if ChannelAccount.objects.filter(platform=platform, external_id=external_id).exists():
            raise Conflict(code="account_exists", fields={"external_id": ["exists"]})
        account = ChannelAccount.objects.create(
            platform=platform,
            external_id=external_id,
            business_account_id=(data.get("business_account_id") or "").strip()[:64],
            **values,
        )
        audit.record(
            "messaging.account_created",
            actor=actor,
            target=account,
            context=context,
            metadata={"platform": platform, **_account_audit(values)},
        )
        return account


def update_account(actor, account_id, data: dict, *, context=None):
    from apps.messaging.models import ChannelAccount

    require_ready()
    if not actor.has_perm(p.MANAGE_CHANNELS):
        raise Forbidden()
    values = _account_values(data)
    with transaction.atomic():
        account = ChannelAccount.objects.select_for_update().filter(pk=account_id).first()
        if account is None:
            raise NotFound()
        if data.get("version") is not None and int(data["version"]) != account.version:
            raise Conflict(code="account_changed")
        changes = {k: val for k, val in values.items() if getattr(account, k) != val}
        if not changes:
            return account
        for k, val in changes.items():
            setattr(account, k, val)
        account.version += 1
        account.updated_at = timezone.now()
        account.save(update_fields=[*changes, "version", "updated_at"])
        audit.record(
            "messaging.account_updated",
            actor=actor,
            target=account,
            context=context,
            metadata={"changed": sorted(changes), **_account_audit(changes)},
        )
        return account


def save_template(actor, data: dict, *, template_id=None, context=None):
    from apps.messaging.models import ChannelAccount, MessageTemplate

    require_ready()
    if not actor.has_perm(p.MANAGE_CHANNELS):
        raise Forbidden()
    with transaction.atomic():
        if template_id is None:
            account = ChannelAccount.objects.filter(
                pk=data.get("channel_account_id"), platform=v.WHATSAPP
            ).first()
            if account is None:
                raise DomainError(
                    code="invalid_value", fields={"channel_account_id": ["not_whatsapp"]}
                )
            template = MessageTemplate(channel_account=account)
        else:
            template = MessageTemplate.objects.select_for_update().filter(pk=template_id).first()
            if template is None:
                raise NotFound()
            if data.get("version") is not None and int(data["version"]) != template.version:
                raise Conflict(code="template_changed")
            template.version += 1
        for key, limit in (("name", 512), ("language", 15)):
            if key in data or template_id is None:
                value = (data.get(key) or "").strip()[:limit]
                if not value:
                    raise DomainError(code="invalid_value", fields={key: ["required"]})
                setattr(template, key, value)
        if "category" in data or template_id is None:
            if data.get("category") not in v.TEMPLATE_CATEGORIES:
                raise DomainError(code="invalid_value", fields={"category": ["invalid_choice"]})
            template.category = data["category"]
        if "status" in data:
            if data["status"] not in v.TEMPLATE_STATES:
                raise DomainError(code="invalid_value", fields={"status": ["invalid_choice"]})
            template.status = data["status"]
        if "body_preview" in data:
            template.body_preview = (data.get("body_preview") or "")[: v.TEMPLATE_PREVIEW_MAX]
        template.parameter_count = template_parameter_count(template.body_preview)
        if template.parameter_count > v.MAX_TEMPLATE_PARAMS:
            raise DomainError(code="invalid_value", fields={"body_preview": ["too_many_params"]})
        template.updated_at = timezone.now()
        try:
            with transaction.atomic():
                template.save()
        except IntegrityError:
            raise Conflict(code="template_exists", fields={"name": ["exists"]}) from None
        audit.record(
            "messaging.template_saved",
            actor=actor,
            target=template,
            context=context,
            metadata={
                "name": template.name,
                "language": template.language,
                "category": template.category,
                "status": template.status,
                "created": template_id is None,
            },
        )
        return template


def template_parameter_count(preview: str) -> int:
    numbers = {int(n) for n in TEMPLATE_PLACEHOLDER.findall(preview or "")}
    return max(numbers) if numbers else 0
