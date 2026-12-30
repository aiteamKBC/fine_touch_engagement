"""Privacy of conversation data: data-deletion requests, erasure and message retention
(B046 / B025 open; validation 2026-12-29; migration messaging.0003).

History stays append-only and no row is ever deleted. Erasure and retention REDACT content in
place (message body, caption, template parameters, provider media id; note body; suggestion
content; conversation preview; raw webhook and automation payloads that mention the person),
inside a transaction that sets the transaction-local flag `messaging.redaction`; the triggers of
messaging.0003 allow exactly those columns and only with `redacted_at` set. Times, direction,
delivery facts, assignments, links and audit remain, so reports and accountability survive.

Policy stays with the owner:
- erasure is refused (409 `erasure_not_approved`) until FTEC_MESSAGING_ERASURE_ENABLED is on
  (B046/B025 decisions); deletion requests are still recorded, reviewed and answered;
- message retention does nothing while FTEC_MESSAGING_MESSAGE_RETENTION_DAYS is 0 (default);
- consent records are kept (they evidence the legal basis of past messages) and the CRM customer
  master record is never touched here (customer data is governed by B025/B042 separately);
- Meta's deletion callback carries an app-scoped user ID, which normally differs from the
  page-scoped IDs of messaging contacts, so a Super Admin identifies the person and erases from
  the conversation (linking the request), or completes the request with a note when no data is
  held.
"""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.db.models import TextField
from django.db.models.functions import Cast
from django.utils import timezone

from apps.audit import services as audit
from apps.core.errors import Conflict, DomainError, NotFound
from apps.messaging import activation, permissions, selectors, signatures
from apps.messaging import vocabulary as v

REQUEST_RECEIVED, REQUEST_IN_REVIEW, REQUEST_COMPLETED = v.DELETION_STATES
# Notes keep a non-blank body (constraint messaging_note_body_present).
REDACTED_NOTE = "-"
ERASED_PREFIX = "erased:"


def _enable_redaction() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('messaging.redaction', 'on', true)")


def _reason(value) -> str:
    reason = (value or "").strip()
    if not reason:
        raise DomainError(code="invalid_value", fields={"reason": ["required"]})
    if len(reason) > v.REASON_MAX:
        raise DomainError(code="invalid_value", fields={"reason": ["too_long"]})
    return reason


def _blank_payloads(model, needles: list[str], **filters) -> int:
    """Blank JSON payloads that mention any of the needles (scoped IDs, conversation IDs)."""
    needles = [n for n in needles if n]
    if not needles:
        return 0
    total = 0
    base = model.objects.filter(**filters).exclude(payload={})
    base = base.annotate(_text=Cast("payload", TextField()))
    for needle in needles:
        total += model.objects.filter(
            pk__in=base.filter(_text__contains=needle).values("pk")
        ).update(payload={})
    return total


# --- deletion requests ---------------------------------------------------------------------------
def request_row(request) -> dict:
    handled = request.handled_by
    return {
        "id": str(request.pk),
        "confirmation_code": request.confirmation_code,
        "status": request.status,
        "received_at": request.received_at,
        "note": request.note,
        "completed_at": request.completed_at,
        "contacts_erased": request.contacts_erased,
        "handled_by": selectors._person(handled) if handled else None,
    }


def deletion_requests(*, status: str = "", page: int = 1, page_size: int = 25) -> dict:
    from apps.messaging.models import DataDeletionRequest

    qs = DataDeletionRequest.objects.select_related("handled_by").order_by("-received_at", "-id")
    if status:
        qs = qs.filter(status=status)
    count = qs.count()
    rows = qs[(page - 1) * page_size : page * page_size]
    return {
        "results": [request_row(r) for r in rows],
        "count": count,
        "page": page,
        "page_size": page_size,
    }


def set_request_status(actor, request_id, *, status: str, note: str = "", context=None):
    """Mark a request in review, or complete it with a note (for example: no data held). A
    request linked to an erasure is completed by erase_contact."""
    from apps.messaging.models import DataDeletionRequest

    if status not in (REQUEST_IN_REVIEW, REQUEST_COMPLETED):
        raise DomainError(code="invalid_value", fields={"status": ["invalid"]})
    note = (note or "").strip()
    if status == REQUEST_COMPLETED and not note:
        raise DomainError(code="invalid_value", fields={"note": ["required"]})
    if len(note) > v.REASON_MAX:
        raise DomainError(code="invalid_value", fields={"note": ["too_long"]})
    with transaction.atomic():
        request = DataDeletionRequest.objects.select_for_update().filter(pk=request_id).first()
        if request is None:
            raise NotFound()
        if request.status == REQUEST_COMPLETED:
            raise Conflict(code="request_completed")
        previous = request.status
        request.status = status
        request.note = note or request.note
        request.handled_by = actor
        fields = ["status", "note", "handled_by"]
        if status == REQUEST_COMPLETED:
            request.completed_at = timezone.now()
            fields.append("completed_at")
        request.save(update_fields=fields)
        audit.record(
            "messaging.deletion_request_status",
            actor=actor,
            target=request,
            context=context,
            metadata={"from": previous, "to": status},
        )
    return request


def deletion_status(confirmation_code: str) -> dict | None:
    """Public status of a request by its confirmation code (Meta's status URL)."""
    from apps.messaging.models import DataDeletionRequest

    code = (confirmation_code or "").strip()
    if not code or len(code) > 40:
        return None
    request = DataDeletionRequest.objects.filter(confirmation_code=code).first()
    if request is None:
        return None
    return {
        "confirmation_code": request.confirmation_code,
        "status": request.status,
        "received_at": request.received_at,
        "completed_at": request.completed_at,
    }


# --- erasure -------------------------------------------------------------------------------------
def erase_contact(actor, conversation_id, *, reason: str, deletion_request_id=None, context=None):
    """Erase the conversation content of the person behind a conversation, on every conversation
    of that platform identity. Returns the counts (never content)."""
    from apps.messaging.models import (
        AiSuggestion,
        AutomationDelivery,
        Contact,
        Conversation,
        ConversationNote,
        DataDeletionRequest,
        Message,
        WebhookEvent,
    )

    if not activation.erasure_enabled():
        raise Conflict(code="erasure_not_approved")
    if not (actor.has_perm(permissions.MANAGE_CHANNELS) and actor.has_perm(permissions.VIEW_ALL)):
        raise NotFound()
    reason = _reason(reason)
    now = timezone.now()
    with transaction.atomic():
        conversation = Conversation.objects.filter(pk=conversation_id).first()
        if conversation is None:
            raise NotFound()
        contact = Contact.objects.select_for_update().get(pk=conversation.contact_id)
        if contact.erased_at is not None:
            raise Conflict(code="already_erased")
        request = None
        if deletion_request_id:
            request = (
                DataDeletionRequest.objects.select_for_update()
                .filter(pk=deletion_request_id)
                .first()
            )
            if request is None:
                raise NotFound()
            if request.status == REQUEST_COMPLETED:
                raise Conflict(code="request_completed")
        _enable_redaction()
        conversations = Conversation.objects.filter(contact=contact)
        conversation_ids = [str(pk) for pk in conversations.values_list("pk", flat=True)]
        counts = {
            "conversations": len(conversation_ids),
            "messages": Message.objects.filter(
                conversation__contact=contact, redacted_at__isnull=True
            ).update(
                body="", media_caption="", template_params=[], media_provider_id="", redacted_at=now
            ),
            "notes": ConversationNote.objects.filter(
                conversation__contact=contact, redacted_at__isnull=True
            ).update(body=REDACTED_NOTE, redacted_at=now),
            "suggestions": AiSuggestion.objects.filter(
                conversation__contact=contact, redacted_at__isnull=True
            ).update(content={}, redacted_at=now),
            "webhook_payloads": _blank_payloads(WebhookEvent, [contact.scoped_id]),
            "automation_payloads": _blank_payloads(
                AutomationDelivery, [contact.scoped_id, *conversation_ids]
            ),
        }
        secret = getattr(settings, "FTEC_META_APP_SECRET", "") or settings.SECRET_KEY
        erased_ref = ERASED_PREFIX + signatures.hash_reference(secret, contact.scoped_id)
        # Direct-message threads are keyed by the platform user ID: replace it too, so the ID is
        # gone and a later message from the person starts a new conversation and contact.
        conversations.filter(thread_key=contact.scoped_id).update(thread_key=erased_ref[:128])
        conversations.update(last_message_preview="")
        contact.scoped_id = erased_ref[:128]
        contact.display_name = ""
        contact.username = ""
        contact.phone_e164 = ""
        contact.customer = None
        contact.identity_state = v.UNLINKED
        contact.link_method = ""
        contact.linked_by = None
        contact.linked_at = None
        contact.erased_at = now
        contact.version += 1
        contact.save()
        if request is not None:
            request.status = REQUEST_COMPLETED
            request.completed_at = now
            request.handled_by = actor
            request.contacts_erased += 1
            request.note = reason
            request.save(
                update_fields=["status", "completed_at", "handled_by", "contacts_erased", "note"]
            )
        audit.record(
            "messaging.contact_erased",
            actor=actor,
            target=contact,
            context=context,
            metadata={
                **counts,
                "deletion_request": request.confirmation_code if request else "",
            },
        )
    return counts


# --- retention -----------------------------------------------------------------------------------
def redact_expired(now=None) -> int:
    """Redact the content of conversations closed longer than the retention period. 0 (the
    default, pending B025) keeps everything. Returns the number of messages redacted."""
    from apps.messaging.models import AiSuggestion, Conversation, Message

    days = activation.message_retention_days()
    if days <= 0:
        return 0
    stamp = now or timezone.now()
    cutoff = stamp - timedelta(days=days)
    with transaction.atomic():
        _enable_redaction()
        expired = Conversation.objects.filter(status=v.CLOSED, closed_at__lt=cutoff)
        redacted = Message.objects.filter(
            conversation__in=expired, redacted_at__isnull=True
        ).update(
            body="", media_caption="", template_params=[], media_provider_id="", redacted_at=stamp
        )
        AiSuggestion.objects.filter(conversation__in=expired, redacted_at__isnull=True).update(
            content={}, redacted_at=stamp
        )
        expired.exclude(last_message_preview="").update(last_message_preview="")
        if redacted:
            audit.record(
                "messaging.retention_applied",
                system=True,
                metadata={"messages": redacted, "days": days},
            )
    return redacted
