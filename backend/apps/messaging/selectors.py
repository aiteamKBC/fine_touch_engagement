"""Read side of omnichannel conversations (T034/T035; API shapes: SPEC §6).

Agents see only the conversations assigned to them; holders of view_all_conversations see all.
A conversation the user may not see is reported as not found. Phone numbers are always masked;
message bodies appear only in the timeline of a conversation the user may see.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from django.conf import settings
from django.db import connection
from django.db.models import Q
from django.utils import timezone

from apps.core.errors import NotFound
from apps.messaging import permissions as p
from apps.messaging import policy, registry
from apps.messaging import vocabulary as v

TABLE = "messaging_conversation"


def available() -> bool:
    """False until migration messaging.0001 is applied (or without a database). Integrations in
    other modules call this first, so nothing breaks before the migration exists."""
    try:
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT to_regclass('public.{TABLE}') IS NOT NULL")
            return bool(cursor.fetchone()[0])
    except Exception:  # no database configured (offline tests) or not reachable
        return False


def mask_phone(e164: str) -> str:
    if not e164:
        return ""
    if len(e164) <= 6:
        return "•" * len(e164)
    return f"{e164[:3]}{'•' * (len(e164) - 7)}{e164[-4:]}"


def first_response_target_seconds() -> int:
    return int(getattr(settings, "FTEC_MESSAGING_FIRST_RESPONSE_TARGET_MINUTES", 15)) * 60


def over_target(conversation, now: datetime) -> bool:
    if not conversation.awaiting_reply or conversation.last_inbound_at is None:
        return False
    return (now - conversation.last_inbound_at).total_seconds() > first_response_target_seconds()


# --- consent -------------------------------------------------------------------------------------
def granted_purposes(contact, platform: str) -> frozenset:
    """Purposes whose latest record (contact, or its linked customer) is `granted`."""
    from apps.messaging.models import ConsentRecord

    subject = Q(contact_id=contact.pk)
    if contact.customer_id:
        subject |= Q(customer_id=contact.customer_id)
    latest: dict = {}
    for row in (
        ConsentRecord.objects.filter(subject, platform=platform)
        .order_by("-recorded_at", "-id")
        .values("purpose", "state", "recorded_at")
    ):
        latest.setdefault(row["purpose"], row)
    return frozenset(k for k, row in latest.items() if row["state"] == v.GRANTED)


def consent_rows(contact, platform: str) -> list[dict]:
    from apps.messaging.models import ConsentRecord

    subject = Q(contact_id=contact.pk)
    if contact.customer_id:
        subject |= Q(customer_id=contact.customer_id)
    latest: dict = {}
    for row in (
        ConsentRecord.objects.filter(subject, platform=platform)
        .order_by("-recorded_at", "-id")
        .values("purpose", "state", "recorded_at")
    ):
        latest.setdefault(row["purpose"], row)
    return [latest[k] for k in v.CONSENT_PURPOSES if k in latest]


# --- policy --------------------------------------------------------------------------------------
def private_reply_target(conversation):
    """The latest inbound comment of a comment thread and whether it already has a private
    reply."""
    from apps.messaging.models import Message

    target = (
        Message.objects.filter(conversation=conversation, direction=v.INBOUND, kind=v.K_COMMENT)
        .order_by("-occurred_at", "-id")
        .first()
    )
    if target is None:
        return None, False
    used = Message.objects.filter(private_reply_for=target).exists()
    return target, used


def policy_input(conversation) -> policy.PolicyInput:
    target_at, used = None, False
    if conversation.channel in v.COMMENT_CHANNELS:
        target, used = private_reply_target(conversation)
        target_at = target.occurred_at if target else None
    return policy.PolicyInput(
        channel=conversation.channel,
        status=conversation.status,
        thread_owner=conversation.thread_owner,
        last_inbound_at=conversation.last_inbound_at,
        window_basis=conversation.window_basis,
        sending_available=registry.can_send(conversation.channel_account),
        consents=granted_purposes(conversation.contact, v.platform_of(conversation.channel))
        if conversation.channel == v.WHATSAPP_CHANNEL
        else frozenset(),
        private_reply_target_at=target_at,
        private_reply_used=used,
    )


def policy_settings() -> policy.PolicySettings:
    return policy.PolicySettings(
        human_agent_tag_approved=bool(
            getattr(settings, "FTEC_META_HUMAN_AGENT_TAG_APPROVED", False)
        )
    )


def evaluate_policy(conversation, now=None) -> dict:
    return policy.evaluate(policy_input(conversation), now or timezone.now(), policy_settings())


def window_ends_at(conversation) -> datetime | None:
    """Cheap list-view estimate of the free-form window end (DM channels only)."""
    if conversation.channel in v.COMMENT_CHANNELS or conversation.last_inbound_at is None:
        return None
    if (
        conversation.window_basis == v.WINDOW_CLICK_TO_MESSAGE
        and conversation.channel in v.DM_CHANNELS
    ):
        return conversation.last_inbound_at + v.CLICK_TO_MESSAGE_WINDOW
    return conversation.last_inbound_at + v.STANDARD_WINDOW


# --- rows ----------------------------------------------------------------------------------------
def _person(user) -> dict | None:
    return None if user is None else {"id": str(user.pk), "name": user.full_name}


def conversation_row(conversation, now: datetime) -> dict:
    contact = conversation.contact
    account = conversation.channel_account
    customer = contact.customer if contact.customer_id else None
    return {
        "id": str(conversation.pk),
        "channel": conversation.channel,
        "account": {
            "id": str(account.pk),
            "display_name": account.display_name,
            "platform": account.platform,
        },
        "contact": {
            "display_name": contact.display_name,
            "username": contact.username,
            "phone_masked": mask_phone(contact.phone_e164),
        },
        "customer": None
        if customer is None
        else {"id": str(customer.pk), "full_name": customer.full_name},
        "identity_state": contact.identity_state,
        "status": conversation.status,
        "thread_owner": conversation.thread_owner,
        "assigned_to": _person(conversation.assigned_to),
        "last_message_at": conversation.last_message_at,
        "last_message_preview": conversation.last_message_preview,
        "awaiting_reply": conversation.awaiting_reply,
        "waiting_since": conversation.last_inbound_at if conversation.awaiting_reply else None,
        "over_target": over_target(conversation, now),
        "window_ends_at": window_ends_at(conversation),
        "version": conversation.version,
    }


def _base_queryset():
    from apps.messaging.models import Conversation

    return Conversation.objects.select_related(
        "contact", "contact__customer", "channel_account", "assigned_to"
    )


def scoped(user, queryset=None):
    queryset = queryset if queryset is not None else _base_queryset()
    if p.sees_all(user):
        return queryset
    return queryset.filter(assigned_to_id=user.pk)


def visible(user, conversation_id, *, lock: bool = False):
    from apps.messaging.models import Conversation

    if not p.can_use_inbox(user):
        raise NotFound()
    qs = Conversation.objects.select_for_update() if lock else _base_queryset()
    conversation = scoped(user, qs).filter(pk=conversation_id).first()
    if conversation is None:
        raise NotFound()
    return conversation


def conversations(
    user,
    *,
    view: str = "mine",
    status: str = "",
    channel: str = "",
    account=None,
    q: str = "",
    awaiting: bool = False,
    page: int = 1,
    page_size: int = 25,
) -> dict:
    from apps.core.errors import Forbidden

    if view in ("unassigned", "all") and not p.sees_all(user):
        raise Forbidden(code="view_not_allowed")
    qs = _base_queryset()
    if view == "mine":
        qs = qs.filter(assigned_to_id=user.pk, status__in=v.ACTIVE_STATUSES)
    elif view == "unassigned":
        qs = qs.filter(assigned_to__isnull=True, status__in=v.ACTIVE_STATUSES)
    elif view == "closed":
        qs = scoped(user, qs).filter(status=v.CLOSED)
    else:
        qs = scoped(user, qs)
    if status:
        qs = qs.filter(status=status)
    if channel:
        qs = qs.filter(channel=channel)
    if account:
        qs = qs.filter(channel_account_id=account)
    if awaiting:
        qs = qs.filter(awaiting_reply=True)
    if q:
        text = q.strip()[:100]
        qs = qs.filter(
            Q(contact__display_name__icontains=text)
            | Q(contact__username__icontains=text)
            | Q(contact__customer__full_name__icontains=text)
            | Q(last_message_preview__icontains=text)
        )
    page_size = max(1, min(int(page_size or 25), v.PAGE_SIZE_MAX))
    page = max(1, int(page or 1))
    count = qs.count()
    rows = qs.order_by("-last_message_at", "-id")[(page - 1) * page_size : page * page_size]
    now = timezone.now()
    return {
        "results": [conversation_row(c, now) for c in rows],
        "count": count,
        "page": page,
        "page_size": page_size,
    }


LINK_LABELS = {
    v.LINK_OPPORTUNITY: ("leads", "Opportunity"),
    v.LINK_QUOTATION: ("orders", "Quotation"),
    v.LINK_RESERVATION: ("orders", "Reservation"),
    v.LINK_ORDER: ("orders", "Order"),
    v.LINK_CASE: ("orders", "ServiceCase"),
}


def _link_label(kind: str, object_id) -> str:
    from django.apps import apps

    app_label, model_name = LINK_LABELS[kind]
    model = apps.get_model(app_label, model_name)
    row = model.objects.filter(pk=object_id).first()
    if row is None:
        return ""
    return getattr(row, "number", "") or getattr(row, "interest_summary", "")[:60] or ""


def candidates_for(contact) -> list[dict]:
    """Customers holding the contact's phone number (staff decides; never automatic here)."""
    if contact.customer_id or not contact.phone_e164:
        return []
    from apps.crm import selectors as crm_selectors
    from apps.crm import vocabulary as cv
    from apps.crm.models import Customer

    ids = [
        m.customer_id for m in crm_selectors.match_customers_by_contact("phone", contact.phone_e164)
    ]
    customers = Customer.objects.filter(pk__in=ids, status=cv.ACTIVE).order_by("full_name")
    return [
        {"customer_id": str(c.pk), "full_name": c.full_name, "reason": v.LINK_PHONE_MATCH}
        for c in customers
    ]


def conversation_detail(user, conversation) -> dict:
    from apps.messaging.models import MessageTemplate

    now = timezone.now()
    data = conversation_row(conversation, now)
    referral = conversation.referral_attribution
    templates = []
    if conversation.channel == v.WHATSAPP_CHANNEL:
        templates = [
            {
                "id": str(t.pk),
                "name": t.name,
                "language": t.language,
                "category": t.category,
                "parameter_count": t.parameter_count,
                "body_preview": t.body_preview,
            }
            for t in MessageTemplate.objects.filter(
                channel_account_id=conversation.channel_account_id, status="approved"
            ).order_by("name", "language")
        ]
    data.update(
        {
            "post_permalink": conversation.post_permalink,
            "cycle": conversation.cycle,
            "cycle_opened_at": conversation.cycle_opened_at,
            "first_response_at": conversation.first_response_at,
            "referral": None
            if referral is None
            else {
                "source": referral.source,
                "campaign_id": referral.campaign_id,
                "ad_id": referral.ad_id,
                "headline": referral.headline,
            },
            "policy": evaluate_policy(conversation, now),
            "links": [
                {
                    "kind": link.kind,
                    "object_id": str(link.object_id),
                    "label": _link_label(link.kind, link.object_id),
                    "created_at": link.created_at,
                }
                for link in conversation.links.order_by("created_at", "id")
            ],
            "consent": consent_rows(conversation.contact, v.platform_of(conversation.channel)),
            "candidates": candidates_for(conversation.contact),
            "templates": templates,
        }
    )
    return data


# --- timeline ------------------------------------------------------------------------------------
def message_item(message) -> dict:
    return {
        "type": "message",
        "id": str(message.pk),
        "at": message.occurred_at,
        "direction": message.direction,
        "kind": message.kind,
        "body": message.body,
        "sender": _person(message.sender_user),
        "automation": message.sent_by_automation,
        "mode": message.mode,
        "delivery_status": message.delivery_status,
        "error_code": message.error_code,
        "media_state": message.media_state,
        "media_mime": message.media_mime,
        "media_caption": message.media_caption,
        "reply_to_id": str(message.reply_to_id) if message.reply_to_id else None,
        "private_reply": message.private_reply_for_id is not None,
        "observed_in_standby": message.observed_in_standby,
        "redacted": message.redacted_at is not None,
    }


def timeline(conversation, *, before: datetime | None = None, limit: int = 50) -> dict:
    from apps.messaging.models import ConversationEvent, ConversationNote, Message

    limit = max(1, min(int(limit or 50), v.TIMELINE_LIMIT_MAX))
    messages = Message.objects.filter(conversation=conversation).select_related("sender_user")
    notes = ConversationNote.objects.filter(conversation=conversation).select_related("author")
    events = ConversationEvent.objects.filter(conversation=conversation).select_related("actor")
    if before is not None:
        messages = messages.filter(occurred_at__lt=before)
        notes = notes.filter(created_at__lt=before)
        events = events.filter(created_at__lt=before)
    items = [message_item(m) for m in messages.order_by("-occurred_at", "-id")[: limit + 1]]
    items += [
        {
            "type": "note",
            "id": str(n.pk),
            "at": n.created_at,
            "author": _person(n.author),
            "body": "" if n.redacted_at else n.body,
            "redacted": n.redacted_at is not None,
        }
        for n in notes.order_by("-created_at", "-id")[: limit + 1]
    ]
    event_rows = list(events.order_by("-created_at", "-id")[: limit + 1])
    names = _employee_names(event_rows)
    items += [
        {
            "type": "event",
            "id": str(e.pk),
            "at": e.created_at,
            "kind": e.kind,
            "actor": _person(e.actor),
            "from_value": e.from_value,
            "to_value": e.to_value,
            # Employee names for assignment events (validation 2026-12-29: the timeline showed
            # the raw user id); empty for other kinds.
            "from_name": names.get(e.from_value, "") if e.kind in _PERSON_EVENTS else "",
            "to_name": names.get(e.to_value, "") if e.kind in _PERSON_EVENTS else "",
            "reason": e.reason,
            "seconds": e.seconds,
        }
        for e in event_rows
    ]
    items.sort(key=lambda item: item["at"], reverse=True)
    has_more = len(items) > limit
    page = items[:limit]
    page.reverse()  # oldest first for display
    return {"items": page, "has_more": has_more}


_PERSON_EVENTS = ("assigned", "transferred", "unassigned")


def _employee_names(event_rows) -> dict[str, str]:
    import uuid

    from apps.accounts.selectors import users_with_state

    ids = set()
    for e in event_rows:
        if e.kind in _PERSON_EVENTS:
            for raw in (e.from_value, e.to_value):
                try:
                    ids.add(uuid.UUID(str(raw)))
                except TypeError, ValueError:
                    continue
    if not ids:
        return {}
    rows = users_with_state().filter(pk__in=ids).values_list("pk", "full_name")
    return {str(pk): name for pk, name in rows}


# --- customer 360 --------------------------------------------------------------------------------
def customer_conversations(user, customer_id) -> dict:
    from apps.crm.selectors import customer_group

    group = customer_group(customer_id)
    qs = _base_queryset().filter(contact__customer_id__in=group).order_by("-last_message_at", "-id")
    total = qs.count()
    mine = scoped(user, qs)
    rows = [
        {
            "id": str(c.pk),
            "channel": c.channel,
            "status": c.status,
            "last_message_at": c.last_message_at,
            "last_message_preview": c.last_message_preview,
            "assigned_to": _person(c.assigned_to),
        }
        for c in mine[:100]
    ]
    return {"results": rows, "count_hidden": max(0, total - mine.count())}


# --- work views (orders.work) --------------------------------------------------------------------
def my_work_counts(user, now=None) -> dict:
    from apps.messaging.models import Conversation

    now = now or timezone.now()
    mine = Conversation.objects.filter(assigned_to_id=user.pk, status__in=v.ACTIVE_STATUSES)
    threshold = now - timedelta(seconds=first_response_target_seconds())
    return {
        "open": mine.count(),
        "awaiting_reply": mine.filter(awaiting_reply=True).count(),
        "over_target": mine.filter(awaiting_reply=True, last_inbound_at__lt=threshold).count(),
    }


def open_counts_by_assignee(user_ids) -> dict:
    from django.db.models import Count

    from apps.messaging.models import Conversation

    return {
        row["assigned_to_id"]: row["n"]
        for row in Conversation.objects.filter(
            assigned_to_id__in=list(user_ids), status__in=v.ACTIVE_STATUSES
        )
        .values("assigned_to_id")
        .annotate(n=Count("pk"))
    }


def unassigned_count() -> int:
    from apps.messaging.models import Conversation

    return Conversation.objects.filter(
        assigned_to__isnull=True, status__in=v.ACTIVE_STATUSES
    ).count()


def open_count_of(user_id) -> int:
    from apps.messaging.models import Conversation

    return Conversation.objects.filter(assigned_to_id=user_id, status__in=v.ACTIVE_STATUSES).count()
