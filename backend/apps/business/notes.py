"""Internal customer notes (owner approval 2026-12-18; model `business.CustomerNote`).

- Anyone who can see the customer can read its notes; anyone who can manage customers can add a
  note. The author can withdraw their own note; data reviewers (Super Admin) can withdraw any.
- Notes are append-only (trigger in business.0005). A withdrawn note keeps its text in the table
  and leaves the list; the withdrawal and its reason are audited.
- Never sent to a website; the audit trail records the note id and length, never its text.
- Until migration business.0005 is applied, every call answers 409 `notes_unavailable`.
"""

from __future__ import annotations

from uuid import UUID

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.business.models import NOTE_MAX_LENGTH, NOTE_REASON_MAX_LENGTH, CustomerNote
from apps.core.errors import Conflict, DomainError, Forbidden, NotFound
from apps.core.request_context import RequestContext
from apps.crm import vocabulary as crm_v
from apps.crm.models import Customer

_available = False


class NotesUnavailable(Conflict):
    code = "notes_unavailable"
    default_message = "Customer notes are not available yet."


def available() -> bool:
    """Whether the notes table exists (migration business.0005 applied); remembered once true."""
    global _available
    if not _available:
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('public.business_customer_note') IS NOT NULL")
            _available = bool(cursor.fetchone()[0])
    return _available


def _require_available() -> None:
    if not available():
        raise NotesUnavailable()


def _customer(customer_id: UUID) -> Customer:
    customer = Customer.objects.filter(pk=customer_id).only("id", "status").first()
    if customer is None:
        raise NotFound(code="customer_not_found")
    if customer.status == crm_v.MERGED:
        raise Conflict(code="customer_not_active")
    return customer


def _payload(note: CustomerNote, viewer, *, can_manage: bool, can_withdraw_any: bool) -> dict:
    """A note for the screen; `can_withdraw` tells the screen whether to offer withdrawal (the
    server checks it again on the request)."""
    author = note.author
    own = str(note.author_id) == str(viewer.pk)
    return {
        "id": str(note.pk),
        "body": note.body,
        "author": {"id": str(author.pk), "full_name": author.full_name},
        "created_at": note.created_at,
        "can_withdraw": can_manage and (can_withdraw_any or own),
    }


def list_notes(
    customer_id: UUID,
    viewer,
    *,
    can_manage: bool,
    can_withdraw_any: bool,
    page: int,
    page_size: int,
) -> dict:
    """The customer's current notes, newest first (paged)."""
    if not available():
        return {"available": False, "count": 0, "page": 1, "page_size": page_size, "results": []}
    _customer(customer_id)
    page_size = max(1, min(page_size, 100))
    page = max(1, page)
    # A merged customer's notes are read under the surviving customer (B042 §5).
    from apps.crm.selectors import customer_group

    rows = CustomerNote.objects.filter(
        customer_id__in=customer_group(customer_id), deleted_at__isnull=True
    )
    count = rows.count()
    notes = rows.select_related("author").order_by("-created_at", "-id")[
        (page - 1) * page_size : page * page_size
    ]
    return {
        "available": True,
        "count": count,
        "page": page,
        "page_size": page_size,
        "results": [
            _payload(n, viewer, can_manage=can_manage, can_withdraw_any=can_withdraw_any)
            for n in notes
        ],
    }


def add_note(
    customer_id: UUID,
    *,
    body: str,
    request_key: UUID | None,
    actor,
    context: RequestContext | None = None,
) -> tuple[CustomerNote, bool]:
    """Add a note; returns (note, created). A repeated request with the same key returns the
    first note (double submission, retry after a lost response)."""
    body = (body or "").strip()
    if not body:
        raise DomainError(code="required", fields={"body": ["required"]})
    if len(body) > NOTE_MAX_LENGTH:
        raise DomainError(code="too_long", fields={"body": [str(NOTE_MAX_LENGTH)]})
    _require_available()
    _customer(customer_id)
    if request_key is not None:
        existing = CustomerNote.objects.filter(author_id=actor.pk, request_key=request_key).first()
        if existing is not None:
            # The same key with another customer or another text is a different request (a note's
            # text never changes after it is added).
            if existing.customer_id != customer_id or existing.body != body:
                raise Conflict(code="idempotency_conflict")
            return existing, False
    try:
        with transaction.atomic():
            note = CustomerNote.objects.create(
                customer_id=customer_id,
                body=body,
                author_id=actor.pk,
                request_key=request_key,
                created_at=timezone.now(),
            )
            audit.record(
                "business.customer_note_added",
                actor=actor,
                target_type="crm.customer",
                target_id=str(customer_id),
                context=context,
                metadata={"note_id": str(note.pk), "length": len(body)},
            )
    except IntegrityError:
        # A concurrent request with the same key won: return its note.
        existing = CustomerNote.objects.filter(author_id=actor.pk, request_key=request_key).first()
        if request_key is None or existing is None:
            raise
        if existing.customer_id != customer_id or existing.body != body:
            raise Conflict(code="idempotency_conflict") from None
        return existing, False
    return note, True


def withdraw_note(
    customer_id: UUID,
    note_id: UUID,
    *,
    reason: str,
    actor,
    can_withdraw_any: bool,
    context: RequestContext | None = None,
) -> CustomerNote:
    """Withdraw a note written by mistake. Idempotent; the text stays in the table."""
    reason = (reason or "").strip()
    if len(reason) > NOTE_REASON_MAX_LENGTH:
        raise DomainError(code="too_long", fields={"reason": [str(NOTE_REASON_MAX_LENGTH)]})
    _require_available()
    with transaction.atomic():
        note = (
            CustomerNote.objects.select_for_update()
            .filter(pk=note_id, customer_id=customer_id)
            .first()
        )
        if note is None:
            raise NotFound()
        if not can_withdraw_any and str(note.author_id) != str(actor.pk):
            raise Forbidden(code="note_not_own")
        if note.deleted_at is not None:
            return note
        note.deleted_at = timezone.now()
        note.deleted_by_id = actor.pk
        note.delete_reason = reason
        note.save(update_fields=["deleted_at", "deleted_by", "delete_reason"])
        audit.record(
            "business.customer_note_withdrawn",
            actor=actor,
            target_type="crm.customer",
            target_id=str(customer_id),
            context=context,
            metadata={"note_id": str(note.pk), "reason": reason},
        )
    return note


def note_payload(note: CustomerNote, viewer, *, can_withdraw_any: bool) -> dict:
    note = CustomerNote.objects.select_related("author").get(pk=note.pk)
    return _payload(note, viewer, can_manage=True, can_withdraw_any=can_withdraw_any)
