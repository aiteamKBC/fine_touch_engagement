"""Outbound delivery and delivery status (T033/T034).

A staff message is stored as `queued` in the request's transaction; after commit
`tasks.deliver(message_id)` hands it to the adapter: `sent` with the provider message ID, or
`failed` with an error code. Transient errors are retried (at most OUTBOUND_MAX_ATTEMPTS attempts,
backoff OUTBOUND_BACKOFF_MINUTES) by the messaging-retry beat entry; staff may retry a failed
message. Status webhooks only move a status forward (vocabulary.status_advances).
Nothing here logs message bodies or recipients.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.messaging import registry
from apps.messaging import vocabulary as v
from apps.messaging.adapters.base import OutboundRequest

logger = logging.getLogger(__name__)


def schedule(message_id) -> None:
    """Enqueue delivery after the current transaction commits."""

    def _enqueue():
        from apps.messaging import tasks

        try:
            tasks.deliver.delay(str(message_id))
        except Exception:  # no broker: the retry job (or a staff retry) delivers it later
            logger.warning("Message delivery could not be scheduled (no background worker)")

    transaction.on_commit(_enqueue)


def build_request(message) -> OutboundRequest:
    conversation = message.conversation
    contact = conversation.contact
    recipient = contact.scoped_id
    if message.mode == v.M_COMMENT_REPLY:
        target = message.reply_to
        recipient = target.provider_message_id if target else conversation.thread_key
    elif message.mode == v.M_PRIVATE_REPLY:
        recipient = message.private_reply_for.provider_message_id
    template = message.template
    return OutboundRequest(
        channel=conversation.channel,
        mode=message.mode,
        recipient=recipient,
        body=message.body,
        recipient_phone=contact.phone_e164 if conversation.channel == v.WHATSAPP_CHANNEL else "",
        template_name=template.name if template else "",
        template_language=template.language if template else "",
        template_params=tuple(message.template_params or ()),
        reply_to_provider_id=message.reply_to.provider_message_id
        if message.reply_to_id and message.mode in (v.M_REPLY, v.M_TEMPLATE)
        else "",
    )


def deliver(message_id) -> str:
    """Send one queued message. Returns the resulting delivery status."""
    from apps.messaging.models import Message

    with transaction.atomic():
        message = (
            Message.objects.select_for_update(of=("self",))
            .select_related(
                "conversation",
                "conversation__contact",
                "conversation__channel_account",
                "template",
                "reply_to",
                "private_reply_for",
            )
            .filter(pk=message_id)
            .first()
        )
        if message is None or message.delivery_status != v.QUEUED:
            return "" if message is None else message.delivery_status
        account = message.conversation.channel_account
        provider = registry.get_provider()
        result = provider.send(registry.account_ref(account), build_request(message))
        now = timezone.now()
        message.attempts += 1
        message.delivery_updated_at = now
        fields = ["attempts", "delivery_updated_at", "delivery_status", "error_code", "error_title"]
        if result.ok:
            message.delivery_status = v.SENT
            message.error_code = ""
            message.error_title = ""
            if result.provider_message_id and not message.provider_message_id:
                message.provider_message_id = result.provider_message_id
                fields.append("provider_message_id")
        elif result.transient and message.attempts < v.OUTBOUND_MAX_ATTEMPTS:
            message.delivery_status = v.QUEUED  # retried by retry_due
            message.error_code = result.error_code[:60]
            message.error_title = result.error_title[:200]
        else:
            message.delivery_status = v.FAILED
            message.error_code = (result.error_code or "send_failed")[:60]
            message.error_title = result.error_title[:200]
            account.last_error_at = now
            account.last_error_code = message.error_code
            account.save(update_fields=["last_error_at", "last_error_code"])
        message.save(update_fields=fields)
        _notify(message.conversation)
        return message.delivery_status


def _notify(conversation) -> None:
    from apps.calls import realtime

    groups = (realtime.OPERATIONS_GROUP,)
    if conversation.assigned_to_id:
        groups = (realtime.agent_group(conversation.assigned_to_id), realtime.OPERATIONS_GROUP)
    realtime.notify(groups, "conversations")


def retry_transient(now=None) -> int:
    """Re-attempt queued messages whose last transient failure is past its backoff."""
    from apps.messaging.models import Message

    now = now or timezone.now()
    count = 0
    for attempts, minutes in enumerate(v.OUTBOUND_BACKOFF_MINUTES, start=1):
        due = Message.objects.filter(
            direction=v.OUTBOUND,
            delivery_status=v.QUEUED,
            attempts=attempts,
            delivery_updated_at__lte=now - timedelta(minutes=minutes),
        ).values_list("pk", flat=True)[:200]
        for message_id in list(due):
            deliver(message_id)
            count += 1
    # Never attempted (no worker when it was queued): try once now.
    stale = Message.objects.filter(
        direction=v.OUTBOUND,
        delivery_status=v.QUEUED,
        attempts=0,
        created_at__lte=now - timedelta(minutes=1),
    ).values_list("pk", flat=True)[:200]
    for message_id in list(stale):
        deliver(message_id)
        count += 1
    return count


def apply_status(item) -> str:
    """Apply a StatusUpdate. Returns applied / ignored / unknown."""
    from apps.messaging.models import ChannelAccount, Message

    account = ChannelAccount.objects.filter(
        platform=item.platform, external_id=item.account_external_id
    ).first()
    if account is None:
        return "unknown"
    if item.provider_message_id:
        messages = Message.objects.select_for_update(of=("self",)).filter(
            channel_account=account, provider_message_id=item.provider_message_id
        )
    elif item.watermark is not None:
        # Messenger watermark: every outbound message to this person up to that time.
        messages = Message.objects.select_for_update(of=("self",)).filter(
            channel_account=account,
            direction=v.OUTBOUND,
            conversation__contact__scoped_id=item.scoped_id,
            occurred_at__lte=item.watermark,
            delivery_status__in=(v.SENT, v.DELIVERED),
        )
    else:
        return "ignored"
    applied = False
    now = timezone.now()
    for message in messages:
        if message.direction != v.OUTBOUND:
            continue
        current = message.delivery_status or v.SENT  # an echo observed has no status yet
        if not v.status_advances(current, item.status):
            continue
        message.delivery_status = item.status
        message.delivery_updated_at = now
        fields = ["delivery_status", "delivery_updated_at"]
        if item.status == v.FAILED:
            message.error_code = (item.error_code or "failed")[:60]
            message.error_title = (item.error_title or "")[:200]
            fields += ["error_code", "error_title"]
        message.save(update_fields=fields)
        applied = True
    return "applied" if applied else "ignored"
