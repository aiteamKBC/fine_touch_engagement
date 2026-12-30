"""Meta webhook intake and processing (T033; the T025 intake pattern).

The endpoint answers 404 unless FTEC_MESSAGING_WEBHOOKS_ENABLED is on and both
FTEC_META_APP_SECRET and FTEC_META_WEBHOOK_VERIFY_TOKEN are set. A POST is size-capped (1 MiB,
413), authenticated (X-Hub-Signature-256, 401), parsed (400), stored once in the raw event store
(dedupe on the body's SHA-256: a repeated delivery returns 200 without a new row) and processed
after commit. Nothing from the request is logged.

Processing normalises the payload (parsing.normalise) and applies each typed event idempotently
(natural keys: message mid/wamid, status (wamid, status), comment id + verb, leadgen id). A
failure marks the event failed with an error code and schedules a retry (1, 5, 15, 60, 240
minutes; 6 attempts), after which a Super Admin may reprocess it. Events for an account that is
not registered or not receiving are kept and marked ignored (`unknown_account`).
"""

from __future__ import annotations

import json
import logging
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.errors import DomainError, NotFound
from apps.messaging import attribution, identity, media, outbound, parsing, signatures
from apps.messaging import services as inbox
from apps.messaging import vocabulary as v

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 1024 * 1024


class WebhookUnauthorized(DomainError):
    status_code = 401
    code = "webhook_rejected"
    default_message = "The event could not be verified."


class WebhookTooLarge(DomainError):
    status_code = 413
    code = "payload_too_large"
    default_message = "The event body is too large."


class WebhookMalformed(DomainError):
    status_code = 400
    code = "webhook_malformed"
    default_message = "The event body could not be read."


class VerificationRejected(DomainError):
    status_code = 403
    code = "verification_rejected"
    default_message = "The subscription could not be verified."


def endpoint_enabled() -> bool:
    from apps.messaging import activation

    return bool(
        activation.approved()
        and getattr(settings, "FTEC_MESSAGING_WEBHOOKS_ENABLED", False)
        and getattr(settings, "FTEC_META_APP_SECRET", "")
        and getattr(settings, "FTEC_META_WEBHOOK_VERIFY_TOKEN", "")
    )


def verify_subscription(params) -> str:
    if not endpoint_enabled():
        raise NotFound()
    challenge = signatures.verify_subscription(params, settings.FTEC_META_WEBHOOK_VERIFY_TOKEN)
    if challenge is None:
        raise VerificationRejected()
    return challenge


def authenticate(headers, body: bytes, *, declared_length: int = 0) -> dict:
    """Checks of a POST in order: enabled (404), size (413), signature (401), JSON (400).
    Returns the parsed payload."""
    if not endpoint_enabled():
        raise NotFound()
    if declared_length > MAX_BODY_BYTES or len(body) > MAX_BODY_BYTES:
        raise WebhookTooLarge()
    if not signatures.verify_meta_signature(
        settings.FTEC_META_APP_SECRET, body, headers.get("X-Hub-Signature-256")
    ):
        raise WebhookUnauthorized()
    try:
        payload = json.loads(body)
    except ValueError, UnicodeDecodeError:
        raise WebhookMalformed() from None
    if not isinstance(payload, dict):
        raise WebhookMalformed()
    return payload


def store(source: str, payload: dict, dedupe_key: str):
    """(event, created): one row per dedupe key."""
    from apps.messaging.models import WebhookEvent

    existing = WebhookEvent.objects.filter(dedupe_key=dedupe_key).first()
    if existing is not None:
        return existing, False
    try:
        with transaction.atomic():
            event = WebhookEvent.objects.create(
                source=source,
                object_type=str(payload.get("object") or payload.get("type") or "")[:40],
                dedupe_key=dedupe_key,
                payload=payload,
                next_attempt_at=timezone.now() + timedelta(minutes=1),
            )
    except IntegrityError:
        return WebhookEvent.objects.get(dedupe_key=dedupe_key), False
    return event, True


def receive(headers, body: bytes, *, declared_length: int = 0):
    payload = authenticate(headers, body, declared_length=declared_length)
    inbox.require_ready()
    with transaction.atomic():
        event, created = store("meta", payload, signatures.body_digest(body))
        if created:
            schedule(event.pk)
    return event, created


def schedule(event_id) -> None:
    def _enqueue():
        from apps.messaging import tasks

        try:
            tasks.process_event.delay(str(event_id))
        except Exception:  # no broker: the retry job processes it later
            logger.warning("Webhook processing could not be scheduled (no background worker)")

    transaction.on_commit(_enqueue)


# --- processing ----------------------------------------------------------------------------------
class UnknownAccount(Exception):
    pass


def backoff(attempts: int) -> timedelta | None:
    if attempts >= v.EVENT_MAX_ATTEMPTS:
        return None
    index = min(attempts, len(v.EVENT_BACKOFF_MINUTES)) - 1
    return timedelta(minutes=v.EVENT_BACKOFF_MINUTES[max(index, 0)])


def process_event(event_id) -> str:
    """Process one stored event. Returns its final status."""
    from apps.messaging.models import WebhookEvent

    with transaction.atomic():
        event = WebhookEvent.objects.select_for_update().filter(pk=event_id).first()
        if event is None:
            return ""
        if event.status in (v.E_PROCESSED, v.E_IGNORED):
            return event.status
        items = parsing.normalise(event.payload) if event.source == "meta" else []
        now = timezone.now()
        applied = unknown = 0
        try:
            if event.source == "automation":
                from apps.messaging import automation

                automation.apply(event.payload)
                applied = 1
            else:
                for item in items:
                    try:
                        with transaction.atomic():
                            if apply(item) != "unsupported":
                                applied += 1
                    except UnknownAccount:
                        unknown += 1
        except Exception as exc:  # recorded with a code; never the payload or a message
            event.attempts += 1
            delay = backoff(event.attempts)
            event.status = v.E_FAILED
            event.last_error = type(exc).__name__[:60]
            event.next_attempt_at = now + delay if delay else None
            event.item_count = len(items)
            event.save(
                update_fields=["attempts", "status", "last_error", "next_attempt_at", "item_count"]
            )
            logger.warning("Webhook event processing failed (%s)", event.last_error)
            return event.status
        event.attempts += 1
        event.item_count = len(items)
        event.processed_at = now
        event.next_attempt_at = None
        if unknown and not applied:
            event.status = v.E_IGNORED
            event.last_error = "unknown_account"
        else:
            event.status = v.E_PROCESSED
            event.last_error = ""
        event.save(
            update_fields=[
                "attempts",
                "item_count",
                "processed_at",
                "next_attempt_at",
                "status",
                "last_error",
            ]
        )
        return event.status


def retry_due(now=None) -> int:
    from apps.messaging.models import WebhookEvent

    now = now or timezone.now()
    ids = list(
        WebhookEvent.objects.filter(
            status__in=(v.E_RECEIVED, v.E_FAILED),
            next_attempt_at__lte=now,
            attempts__lt=v.EVENT_MAX_ATTEMPTS,
        )
        .order_by("received_at")
        .values_list("pk", flat=True)[:200]
    )
    for event_id in ids:
        process_event(event_id)
    return len(ids)


def reprocess(actor, event_id, *, context=None) -> str:
    """Super Admin: process a failed or ignored event again (after a fix or registration)."""
    from apps.messaging.models import WebhookEvent

    with transaction.atomic():
        event = WebhookEvent.objects.select_for_update().filter(pk=event_id).first()
        if event is None:
            raise NotFound()
        if event.status not in (v.E_FAILED, v.E_IGNORED, v.E_RECEIVED):
            from apps.core.errors import Conflict

            raise Conflict(code="already_processed")
        previous = event.status
        event.status = v.E_RECEIVED
        event.next_attempt_at = timezone.now()
        event.save(update_fields=["status", "next_attempt_at"])
        audit.record(
            "messaging.event_reprocessed",
            actor=actor,
            target=event,
            context=context,
            metadata={"previous_status": previous, "attempts": event.attempts},
        )
    return process_event(event_id)


# --- applying typed events -----------------------------------------------------------------------
def _account(platform: str, external_id: str):
    from apps.messaging.models import ChannelAccount

    account = ChannelAccount.objects.filter(platform=platform, external_id=external_id).first()
    if account is None or not account.receive_enabled or account.status == v.ACCOUNT_DISABLED:
        raise UnknownAccount()
    now = timezone.now()
    if account.last_event_at is None or (now - account.last_event_at) > timedelta(seconds=30):
        account.last_event_at = now
        account.save(update_fields=["last_event_at"])
    return account


def apply(item) -> str:
    if isinstance(item, parsing.InboundMessage):
        return apply_message(item)
    if isinstance(item, parsing.StatusUpdate):
        _account(item.platform, item.account_external_id)
        return outbound.apply_status(item)
    if isinstance(item, parsing.CommentEvent):
        return apply_comment(item)
    if isinstance(item, parsing.LeadgenEvent):
        from apps.messaging import leadads

        account = _account(v.FACEBOOK, item.page_id)
        return leadads.receive(account, item)
    if isinstance(item, parsing.ReferralEvent):
        return apply_referral(item)
    if isinstance(item, parsing.HandoverEvent):
        return apply_handover(item)
    if isinstance(item, parsing.ReactionEvent):
        return apply_reaction(item)
    return "unsupported"


def _conversation(account, contact, *, channel, thread_key, occurred_at, post_id="", permalink=""):
    """(conversation, opened) — get or create; a closed thread reopens with a new cycle."""
    from apps.messaging.models import Conversation

    conversation = (
        Conversation.objects.select_for_update()
        .filter(channel_account=account, channel=channel, thread_key=thread_key)
        .first()
    )
    if conversation is None:
        try:
            with transaction.atomic():
                conversation = Conversation.objects.create(
                    channel=channel,
                    channel_account=account,
                    contact=contact,
                    thread_key=thread_key,
                    post_id=post_id,
                    post_permalink=permalink if permalink.startswith("http") else "",
                    cycle_opened_at=occurred_at,
                )
        except IntegrityError:
            conversation = Conversation.objects.select_for_update().get(
                channel_account=account, channel=channel, thread_key=thread_key
            )
        else:
            inbox.event(conversation, "opened")
            return conversation, True
    if conversation.status == v.CLOSED:
        conversation.status = v.OPEN
        conversation.cycle += 1
        conversation.cycle_opened_at = occurred_at
        conversation.first_response_at = None
        conversation.closed_at = None
        conversation.version += 1
        conversation.save(
            update_fields=[
                "status",
                "cycle",
                "cycle_opened_at",
                "first_response_at",
                "closed_at",
                "version",
            ]
        )
        inbox.event(conversation, "reopened", to_value=conversation.cycle)
        return conversation, True
    return conversation, False


def _record_interaction(conversation, contact, *, direction: str, occurred_at) -> None:
    """One business interaction per conversation cycle (no message content copied)."""
    from apps.business import interactions

    if not interactions.available():
        return
    customer_id = contact.customer_id
    interactions.record(
        channel=v.interaction_channel_of(conversation.channel),
        direction=direction,
        occurred_at=occurred_at,
        customer_id=customer_id,
        platform_system="" if customer_id else contact.platform,
        platform_identity="" if customer_id else identity.platform_identity(contact),
        summary="",
        source_reference=f"messaging:{conversation.pk}:{conversation.cycle}",
    )


def _after_inbound(conversation, contact, *, occurred_at, preview: str, opened: bool) -> None:
    fields = ["last_inbound_at", "last_message_at", "last_message_preview", "awaiting_reply"]
    if conversation.last_inbound_at is None or occurred_at >= conversation.last_inbound_at:
        conversation.last_inbound_at = occurred_at
    if conversation.last_message_at is None or occurred_at >= conversation.last_message_at:
        conversation.last_message_at = occurred_at
        conversation.last_message_preview = preview[: v.PREVIEW_MAX]
    conversation.awaiting_reply = True
    if conversation.status == v.PENDING:  # the customer answered
        conversation.status = v.OPEN
        fields.append("status")
    conversation.updated_at = timezone.now()
    conversation.save(update_fields=[*fields, "updated_at"])
    _record_interaction(conversation, contact, direction=v.INBOUND, occurred_at=occurred_at)
    if conversation.assigned_to_id is None:
        inbox.auto_assign(conversation)
    inbox.notify(conversation)
    from apps.messaging import automation

    automation.enqueue("conversation_message", conversation, opened=opened)


def _preview(kind: str, body: str) -> str:
    return body if body else f"[{kind}]"


def _insert_message(conversation, account, **fields):
    """(message, created): a repeated provider message ID changes nothing."""
    from apps.messaging.models import Message

    provider_id = fields.get("provider_message_id") or ""
    if provider_id:
        existing = Message.objects.filter(
            channel_account=account, provider_message_id=provider_id
        ).first()
        if existing is not None:
            return existing, False
    try:
        with transaction.atomic():
            return (
                Message.objects.create(
                    conversation=conversation, channel_account=account, **fields
                ),
                True,
            )
    except IntegrityError:
        if not provider_id:
            raise
        return Message.objects.get(channel_account=account, provider_message_id=provider_id), False


def _reply_target(account, provider_id: str):
    from apps.messaging.models import Message

    if not provider_id:
        return None
    return Message.objects.filter(channel_account=account, provider_message_id=provider_id).first()


def apply_message(item: parsing.InboundMessage) -> str:
    # An echo of a message this CRM sent itself is already recorded by the outbound path
    # (its provider ID may not be stored yet when the echo arrives): never record it twice.
    # Echoes from other apps (for example an existing bot) are kept as automation messages.
    own_app = getattr(settings, "FTEC_META_APP_ID", "")
    if item.direction == v.OUTBOUND and own_app and item.from_app_id == own_app:
        return "own_echo"
    account = _account(item.platform, item.account_external_id)
    if not item.scoped_id:
        return "unsupported"
    contact, _ = identity.get_or_create_contact(
        account,
        scoped_id=item.scoped_id,
        phone=item.phone,
        display_name=item.display_name,
        username=item.username,
    )
    if item.direction == v.INBOUND:
        identity.auto_link(contact)
    from apps.messaging.models import Message

    if (
        item.provider_message_id
        and Message.objects.filter(
            channel_account=account, provider_message_id=item.provider_message_id
        ).exists()
    ):
        return "duplicate"
    conversation, opened = _conversation(
        account,
        contact,
        channel=item.channel,
        thread_key=item.scoped_id,
        occurred_at=item.occurred_at,
    )
    has_media = item.media is not None
    outbound_echo = item.direction == v.OUTBOUND
    message, created = _insert_message(
        conversation,
        account,
        direction=item.direction,
        kind=item.kind,
        body=item.body[: v.BODY_MAX],
        provider_message_id=item.provider_message_id,
        occurred_at=item.occurred_at,
        sent_by_automation=outbound_echo,
        delivery_status=v.SENT if outbound_echo else "",
        reply_to=_reply_target(account, item.reply_to_provider_id),
        media_state=media.media_state_for(item.kind, has_media),
        media_mime=item.media.mime if has_media else "",
        media_provider_id=item.media.provider_id if has_media else "",
        media_caption=item.media.caption if has_media else "",
        media_size=item.media.size if has_media else None,
        observed_in_standby=item.standby,
    )
    if not created:
        return "duplicate"
    if item.standby and conversation.thread_owner != v.OWNER_OTHER_APP:
        # Meta delivers standby events only to apps that do not control the thread: another
        # app (an existing bot) owns it, so replying needs a take-over first.
        previous = conversation.thread_owner
        conversation.thread_owner = v.OWNER_OTHER_APP
        conversation.version += 1
        conversation.save(update_fields=["thread_owner", "version"])
        inbox.event(
            conversation,
            "thread_released",
            from_value=previous,
            to_value=v.OWNER_OTHER_APP,
            reason="platform",
        )
    if item.referral is not None:
        _attach_referral(conversation, contact, item.referral)
    if outbound_echo:
        conversation.last_outbound_at = item.occurred_at
        conversation.last_message_at = max(
            conversation.last_message_at or item.occurred_at, item.occurred_at
        )
        conversation.last_message_preview = _preview(item.kind, item.body)[: v.PREVIEW_MAX]
        conversation.awaiting_reply = False
        conversation.save(
            update_fields=[
                "last_outbound_at",
                "last_message_at",
                "last_message_preview",
                "awaiting_reply",
            ]
        )
        inbox.notify(conversation)
        return "applied"
    _after_inbound(
        conversation,
        contact,
        occurred_at=item.occurred_at,
        preview=_preview(item.kind, item.body),
        opened=opened,
    )
    return "applied"


def _attach_referral(conversation, contact, referral) -> None:
    row = attribution.from_referral(
        referral, conversation=conversation, customer_id=contact.customer_id
    )
    if referral.is_ad:
        conversation.referral_attribution = row
        conversation.window_basis = v.WINDOW_CLICK_TO_MESSAGE
        conversation.save(update_fields=["referral_attribution", "window_basis"])


def apply_referral(item: parsing.ReferralEvent) -> str:
    account = _account(item.platform, item.account_external_id)
    if not item.scoped_id:
        return "unsupported"
    contact, _ = identity.get_or_create_contact(account, scoped_id=item.scoped_id)
    conversation, _ = _conversation(
        account,
        contact,
        channel=item.channel,
        thread_key=item.scoped_id,
        occurred_at=item.occurred_at,
    )
    _attach_referral(conversation, contact, item.referral)
    if conversation.assigned_to_id is None:
        inbox.auto_assign(conversation)
    inbox.notify(conversation)
    return "applied"


def apply_comment(item: parsing.CommentEvent) -> str:
    account = _account(item.platform, item.account_external_id)
    if item.verb != "add":
        return "ignored"  # edits and removals keep the original (append-only history)
    if not item.comment_id or not item.from_id:
        return "unsupported"
    if item.from_business:
        # A reply by the business (the CRM's own reply is already stored under the same ID).
        from apps.messaging.models import Conversation

        conversation = (
            Conversation.objects.select_for_update()
            .filter(channel_account=account, channel=item.channel, thread_key=item.root_id)
            .first()
        )
        if conversation is None:
            return "ignored"
        _, created = _insert_message(
            conversation,
            account,
            direction=v.OUTBOUND,
            kind=v.K_COMMENT,
            body=item.body[: v.BODY_MAX],
            provider_message_id=item.comment_id,
            occurred_at=item.occurred_at,
            sent_by_automation=True,
            delivery_status=v.SENT,
            reply_to=_reply_target(account, item.parent_id),
        )
        if created:
            conversation.last_outbound_at = item.occurred_at
            conversation.last_message_at = item.occurred_at
            conversation.last_message_preview = item.body[: v.PREVIEW_MAX]
            conversation.awaiting_reply = False
            conversation.save(
                update_fields=[
                    "last_outbound_at",
                    "last_message_at",
                    "last_message_preview",
                    "awaiting_reply",
                ]
            )
            inbox.notify(conversation)
        return "applied" if created else "duplicate"
    contact, _ = identity.get_or_create_contact(
        account, scoped_id=item.from_id, display_name=item.from_name, username=item.username
    )
    from apps.messaging.models import Message

    if Message.objects.filter(
        channel_account=account, provider_message_id=item.comment_id
    ).exists():
        return "duplicate"
    conversation, opened = _conversation(
        account,
        contact,
        channel=item.channel,
        thread_key=item.root_id,
        occurred_at=item.occurred_at,
        post_id=item.post_id,
        permalink=item.permalink,
    )
    _, created = _insert_message(
        conversation,
        account,
        direction=v.INBOUND,
        kind=v.K_COMMENT,
        body=item.body[: v.BODY_MAX],
        provider_message_id=item.comment_id,
        occurred_at=item.occurred_at,
        reply_to=_reply_target(account, item.parent_id),
    )
    if not created:
        return "duplicate"
    if opened and item.post_id:
        attribution.for_comment(
            conversation=conversation,
            post_id=item.post_id,
            promoted=item.is_ad_post,
            customer_id=contact.customer_id,
        )
    _after_inbound(
        conversation,
        contact,
        occurred_at=item.occurred_at,
        preview=_preview(v.K_COMMENT, item.body),
        opened=opened,
    )
    return "applied"


def apply_handover(item: parsing.HandoverEvent) -> str:
    from apps.messaging.models import Conversation

    account = _account(item.platform, item.account_external_id)
    conversation = (
        Conversation.objects.select_for_update()
        .filter(channel_account=account, channel=item.channel, thread_key=item.scoped_id)
        .first()
    )
    if conversation is None:
        return "ignored"
    if item.action == "request":
        return "ignored"  # another app asks for control: staff decide (release action)
    # Meta sends `pass_thread_control` to the app receiving control (the CRM now owns the thread)
    # and `take_thread_control` to the app that lost it (another app now owns it).
    target = v.OWNER_CRM if item.action == "pass" else v.OWNER_OTHER_APP
    if conversation.thread_owner == target:
        return "ignored"
    previous = conversation.thread_owner
    conversation.thread_owner = target
    conversation.version += 1
    conversation.save(update_fields=["thread_owner", "version"])
    inbox.event(
        conversation,
        "thread_taken" if target == v.OWNER_CRM else "thread_released",
        from_value=previous,
        to_value=target,
        reason="platform",
    )
    inbox.notify(conversation)
    return "applied"


def apply_reaction(item: parsing.ReactionEvent) -> str:
    from apps.messaging.models import Conversation

    account = _account(item.platform, item.account_external_id)
    conversation = Conversation.objects.filter(
        channel_account=account, channel=item.channel, thread_key=item.scoped_id
    ).first()
    if conversation is None:
        return "ignored"
    target = _reply_target(account, item.provider_message_id)
    key = f"reaction:{item.provider_message_id}:{item.action}:{item.emoji}"[:255]
    _, created = _insert_message(
        conversation,
        account,
        direction=v.INBOUND,
        kind=v.K_REACTION,
        body=item.emoji if item.action == "react" else "",
        provider_message_id=key,
        occurred_at=item.occurred_at,
        reply_to=target,
    )
    if created:
        inbox.notify(conversation)
    return "applied" if created else "duplicate"


# --- Meta data-deletion callback -----------------------------------------------------------------
def receive_deletion(signed_request: str, *, status_url_base: str = ""):
    """Verify the signed request and record a deletion request for manual handling (B046 open).
    Returns (request, status_url). The platform user ID is kept only as a keyed hash."""
    import secrets

    from apps.messaging.models import DataDeletionRequest

    if not endpoint_enabled():
        raise NotFound()
    payload = signatures.parse_signed_request(signed_request, settings.FTEC_META_APP_SECRET)
    if payload is None or not payload.get("user_id"):
        raise WebhookUnauthorized()
    inbox.require_ready()
    with transaction.atomic():
        request = DataDeletionRequest.objects.create(
            platform_user_ref=signatures.hash_reference(
                settings.FTEC_META_APP_SECRET, str(payload["user_id"])
            ),
            confirmation_code=secrets.token_hex(10),
        )
        audit.record(
            "messaging.deletion_request_received",
            target=request,
            system=True,
            metadata={"confirmation_code": request.confirmation_code},
        )
    base = status_url_base.rstrip("/")
    url = f"{base}/data-deletion/{request.confirmation_code}" if base else ""
    return request, url
