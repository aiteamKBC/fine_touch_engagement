"""Automation platform (n8n) integration, optional (T033; existing bots are not touched).

Inbound: POST /api/v1/messaging/automation/events/ is closed (404) unless
FTEC_MESSAGING_AUTOMATION_SECRET is set. Requests carry `X-FTEC-Timestamp` (unix seconds, within
300 s) and `X-FTEC-Signature: sha256=<hex>` = HMAC-SHA256(secret, f"{timestamp}.{body}"). Each
event has an `event_id` (idempotent: stored once in the raw event store, source `automation`).
Types:
- handoff_requested {platform, account_external_id, scoped_id, reason}: the CRM takes the thread
  (thread_owner crm), routes it and records an event.
- bot_message_recorded {platform, account_external_id, scoped_id, provider_message_id, text,
  occurred_at}: an outbound message sent by the bot, so the CRM keeps the full history.

Outbound: an outbox row per event only when FTEC_MESSAGING_AUTOMATION_URL is set; payloads carry
IDs only (no message bodies). Delivery is signed the same way.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
import urllib.error
import urllib.request
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core.errors import DomainError, NotFound
from apps.messaging import identity, parsing, signatures
from apps.messaging import vocabulary as v

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 256 * 1024
EVENT_TYPES = ("handoff_requested", "bot_message_recorded")


class AutomationRejected(DomainError):
    status_code = 401
    code = "webhook_rejected"
    default_message = "The event could not be verified."


def endpoint_enabled() -> bool:
    from apps.messaging import activation

    return activation.approved() and bool(getattr(settings, "FTEC_MESSAGING_AUTOMATION_SECRET", ""))


def outbox_enabled() -> bool:
    from apps.messaging import activation

    return activation.approved() and bool(getattr(settings, "FTEC_MESSAGING_AUTOMATION_URL", ""))


def authenticate(headers, body: bytes, now_epoch: float | None = None) -> dict:
    from apps.messaging.intake import WebhookMalformed, WebhookTooLarge

    if not endpoint_enabled():
        raise NotFound()
    if len(body) > MAX_BODY_BYTES:
        raise WebhookTooLarge()
    reason = signatures.verify_automation(
        settings.FTEC_MESSAGING_AUTOMATION_SECRET,
        headers.get("X-FTEC-Timestamp"),
        headers.get("X-FTEC-Signature"),
        body,
        time.time() if now_epoch is None else now_epoch,
    )
    if reason:
        raise AutomationRejected()
    try:
        payload = json.loads(body)
    except ValueError, UnicodeDecodeError:
        raise WebhookMalformed() from None
    if not isinstance(payload, dict) or payload.get("type") not in EVENT_TYPES:
        raise WebhookMalformed()
    event_id = str(payload.get("event_id") or "").strip()
    if not event_id or len(event_id) > 100:
        raise WebhookMalformed()
    return payload


def receive(headers, body: bytes):
    from apps.messaging import intake
    from apps.messaging import services as inbox

    payload = authenticate(headers, body)
    inbox.require_ready()
    dedupe = hashlib.sha256(f"automation:{payload['event_id']}".encode()).hexdigest()
    with transaction.atomic():
        event, created = intake.store("automation", payload, dedupe)
    if created:
        intake.process_event(event.pk)
        event.refresh_from_db()
    return event, created


def apply(payload: dict) -> None:
    from apps.messaging import intake
    from apps.messaging import services as inbox
    from apps.messaging.models import Conversation

    platform = payload.get("platform")
    if platform not in v.PLATFORMS:
        raise ValueError("unknown_platform")
    account = intake._account(platform, str(payload.get("account_external_id") or ""))
    scoped = str(payload.get("scoped_id") or "")[:128]
    if not scoped:
        raise ValueError("scoped_id_required")
    channel = {
        v.FACEBOOK: v.MESSENGER,
        v.INSTAGRAM: v.INSTAGRAM_DM,
        v.WHATSAPP: v.WHATSAPP_CHANNEL,
    }[platform]
    if payload["type"] == "handoff_requested":
        contact, _ = identity.get_or_create_contact(account, scoped_id=scoped)
        conversation, _ = intake._conversation(
            account, contact, channel=channel, thread_key=scoped, occurred_at=timezone.now()
        )
        if conversation.thread_owner != v.OWNER_CRM:
            previous = conversation.thread_owner
            conversation.thread_owner = v.OWNER_CRM
            conversation.version += 1
            conversation.save(update_fields=["thread_owner", "version"])
            inbox.event(
                conversation,
                "thread_taken",
                from_value=previous,
                to_value=v.OWNER_CRM,
                reason=str(payload.get("reason") or "automation")[: v.REASON_MAX],
            )
        if conversation.assigned_to_id is None:
            inbox.auto_assign(conversation)
        conversation.awaiting_reply = True
        conversation.save(update_fields=["awaiting_reply"])
        inbox.notify(conversation)
        return
    # bot_message_recorded
    contact, _ = identity.get_or_create_contact(account, scoped_id=scoped)
    occurred = parsing._ts(payload.get("occurred_at"))
    conversation = Conversation.objects.filter(
        channel_account=account, channel=channel, thread_key=scoped
    ).first()
    if conversation is None:
        conversation, _ = intake._conversation(
            account, contact, channel=channel, thread_key=scoped, occurred_at=occurred
        )
    text = str(payload.get("text") or "")[: v.BODY_MAX]
    _, created = intake._insert_message(
        conversation,
        account,
        direction=v.OUTBOUND,
        kind=v.K_TEXT,
        body=text,
        provider_message_id=str(payload.get("provider_message_id") or "")[:255],
        occurred_at=occurred,
        sent_by_automation=True,
        delivery_status=v.SENT,
    )
    if created:
        conversation.last_outbound_at = occurred
        conversation.last_message_at = max(conversation.last_message_at or occurred, occurred)
        conversation.last_message_preview = text[: v.PREVIEW_MAX]
        conversation.save(
            update_fields=["last_outbound_at", "last_message_at", "last_message_preview"]
        )
        inbox.notify(conversation)


# --- outbox --------------------------------------------------------------------------------------
def enqueue(event_type: str, conversation=None, **extra) -> None:
    """Write an outbox row (IDs only) when an automation URL is configured."""
    if not outbox_enabled():
        return
    from apps.messaging.models import AutomationDelivery

    payload = {"type": event_type, **{k: val for k, val in extra.items() if k != "body"}}
    if conversation is not None:
        payload.update(
            {
                "conversation_id": str(conversation.pk),
                "channel": conversation.channel,
                "assigned_to_id": str(conversation.assigned_to_id)
                if conversation.assigned_to_id
                else None,
            }
        )
    AutomationDelivery.objects.create(
        event_type=event_type[:40],
        conversation=conversation,
        payload=payload,
        next_attempt_at=timezone.now(),
    )


def deliver_pending(now=None) -> int:
    """POST pending outbox rows to the automation URL (signed). Bounded per run."""
    from apps.messaging.models import AutomationDelivery

    if not outbox_enabled():
        return 0
    now = now or timezone.now()
    secret = getattr(settings, "FTEC_MESSAGING_AUTOMATION_SECRET", "")
    url = settings.FTEC_MESSAGING_AUTOMATION_URL
    count = 0
    for row in AutomationDelivery.objects.filter(status="pending", next_attempt_at__lte=now)[:100]:
        body = json.dumps({"id": str(row.pk), **row.payload}).encode("utf-8")
        ts = int(time.time())
        req = urllib.request.Request(url, data=body, method="POST")  # noqa: S310 (configured URL)
        req.add_header("Content-Type", "application/json")
        req.add_header("X-FTEC-Timestamp", str(ts))
        req.add_header("X-FTEC-Signature", signatures.sign_automation(secret, ts, body))
        try:
            with urllib.request.urlopen(req, timeout=10) as response:  # noqa: S310
                ok = 200 <= response.status < 300
                code = str(response.status)
        except urllib.error.HTTPError as exc:
            ok, code = False, str(exc.code)
        except urllib.error.URLError, TimeoutError, OSError:
            ok, code = False, "network"
        row.attempts += 1
        if ok:
            row.status, row.sent_at, row.last_error = "sent", timezone.now(), ""
        elif row.attempts >= v.EVENT_MAX_ATTEMPTS:
            row.status, row.last_error = "failed", code[:60]
        else:
            row.last_error = code[:60]
            minutes = v.EVENT_BACKOFF_MINUTES[min(row.attempts, len(v.EVENT_BACKOFF_MINUTES)) - 1]
            row.next_attempt_at = now + timedelta(minutes=minutes)
        row.save(update_fields=["attempts", "status", "sent_at", "last_error", "next_attempt_at"])
        count += 1
    return count
