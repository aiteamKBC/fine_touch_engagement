"""Callbacks and preview dialling (T025 §7.7).

Missed inbound customer calls create callbacks (engine.register_missed_call). An agent works on
them one at a time: reserve (preview the number and its history) → place the call explicitly.
An attempt that connects completes the callback; one that does not returns it to the list.
Reservations expire so an abandoned preview never hides a callback.

There is no automatic, predictive or bulk dialling: every call is placed by the agent.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.calls import realtime
from apps.calls.config import get_config
from apps.calls.models import Call, Callback
from apps.core.errors import Conflict, DomainError, NotFound


class CallbackUnavailable(Conflict):
    code = "callback_unavailable"
    default_message = "This callback is no longer available."


class CallbackTelephonyUnavailable(DomainError):
    """No telephone service is configured: a callback cannot be dialled, so it is not reserved
    (B044 D6): an employee never holds work that cannot be completed."""

    status_code = 503
    code = "telephony_not_configured"
    default_message = "Telephone calls are not available: no telephony provider is configured."


def _require_telephony() -> None:
    from apps.telephony.registry import get_provider
    from apps.telephony.unconfigured import PROVIDER_CODE as NOT_CONFIGURED

    if get_provider().code == NOT_CONFIGURED:
        raise CallbackTelephonyUnavailable()


class CallbackAlreadyReserved(Conflict):
    code = "callback_reservation_exists"
    default_message = "Finish or release your current callback first."


def list_for_agent(agent, *, limit: int = 50, offset: int = 0) -> list[Callback]:
    """Open callbacks plus the one this agent has reserved, oldest first; only callbacks of the
    current mode (test callbacks only while the test adapter is active, O-03)."""
    qs = _for_agent(agent).select_related("source_call")
    offset = max(0, offset)
    return list(qs.order_by("created_at", "id")[offset : offset + max(1, min(limit, 100))])


def count_for_agent(agent) -> int:
    return _for_agent(agent).count()


def _for_agent(agent):
    from apps.calls import scope

    return Callback.objects.filter(
        Q(status=Callback.OPEN) | Q(status=Callback.RESERVED, reserved_by=agent),
        **scope.callback_filter(),
    )


def _lock(callback_id) -> Callback:
    callback = Callback.objects.select_for_update().filter(pk=callback_id).first()
    if callback is None:
        raise NotFound()
    return callback


def reserve(agent, callback_id, now: datetime | None = None) -> Callback:
    """Preview: the callback is held for this agent for `callback_reservation_seconds`."""
    now = now or timezone.now()
    _require_telephony()
    seconds = get_config().callback_reservation_seconds
    try:
        with transaction.atomic():
            callback = _lock(callback_id)
            from apps.calls import scope

            if callback.is_test != scope.test_mode():
                raise CallbackUnavailable()  # never mix test and real callbacks (O-03)
            if callback.status == Callback.RESERVED and callback.reserved_by_id == agent.pk:
                callback.reserved_until = now + timedelta(seconds=seconds)
                callback.save(update_fields=["reserved_until", "updated_at"])
                return callback
            if callback.status != Callback.OPEN:
                raise CallbackUnavailable()
            callback.status = Callback.RESERVED
            callback.reserved_by = agent
            callback.reserved_until = now + timedelta(seconds=seconds)
            with transaction.atomic():
                callback.save()
    except IntegrityError as exc:  # the agent already holds another callback
        raise CallbackAlreadyReserved() from exc
    realtime.call_changed(agent.pk)
    return callback


def release(agent, callback_id) -> Callback:
    with transaction.atomic():
        callback = _lock(callback_id)
        if callback.status != Callback.RESERVED or callback.reserved_by_id != agent.pk:
            raise CallbackUnavailable()
        if Call.objects.filter(callback=callback, status__in=("ringing", "in_progress")).exists():
            raise CallbackUnavailable()  # an attempt is in progress
        callback.status = Callback.OPEN
        callback.reserved_by = None
        callback.reserved_until = None
        callback.save()
    return callback


def close(agent, callback_id, *, resolved: bool) -> Callback:
    """The agent closes a callback they reserved: resolved (e.g. reached by other means) or
    cancelled (e.g. wrong number). The source call record is untouched."""
    now = timezone.now()
    with transaction.atomic():
        callback = _lock(callback_id)
        if callback.status != Callback.RESERVED or callback.reserved_by_id != agent.pk:
            raise CallbackUnavailable()
        if Call.objects.filter(callback=callback, status__in=("ringing", "in_progress")).exists():
            raise CallbackUnavailable()
        callback.status = Callback.COMPLETED if resolved else Callback.CANCELLED
        callback.reserved_by = None
        callback.reserved_until = None
        callback.closed_by = agent
        callback.closed_at = now
        callback.save()
    return callback


def lock_for_attempt(agent, callback_id, now: datetime) -> Callback:
    """Inside the place-call transaction: the agent must hold the reservation."""
    callback = _lock(callback_id)
    if callback.status != Callback.RESERVED or callback.reserved_by_id != agent.pk:
        raise CallbackUnavailable()
    callback.attempt_count += 1
    callback.reserved_until = now + timedelta(seconds=get_config().callback_reservation_seconds)
    callback.save(update_fields=["attempt_count", "reserved_until", "updated_at"])
    return callback


def expire_reservations(now: datetime) -> int:
    """Reservations whose time ran out (and that have no attempt in progress) reopen."""
    expired = 0
    ids = list(
        Callback.objects.filter(status=Callback.RESERVED, reserved_until__lte=now).values_list(
            "pk", flat=True
        )
    )
    for callback_id in ids:
        with transaction.atomic():
            callback = Callback.objects.select_for_update().filter(pk=callback_id).first()
            if (
                callback is None
                or callback.status != Callback.RESERVED
                or callback.reserved_until > now
                or Call.objects.filter(
                    callback=callback, status__in=("ringing", "in_progress")
                ).exists()
            ):
                continue
            callback.status = Callback.OPEN
            callback.reserved_by = None
            callback.reserved_until = None
            callback.save()
            expired += 1
    return expired


# --- Supervision by Super Admins (G-2, 2026-12-18) ----------------------------------------------
# Operations staff (`calls.view_operations`) see every open or reserved callback, free a
# reservation an agent left behind, or cancel a callback with a reason. Never while an attempt is
# in progress; every action is audited.


def team_list(*, state: str = "active", page: int = 1, page_size: int = 25) -> dict:
    """Open and reserved callbacks of the current mode, oldest first (paged)."""
    from apps.calls import scope

    statuses = {
        "open": (Callback.OPEN,),
        "reserved": (Callback.RESERVED,),
    }.get(state, Callback.ACTIVE_STATUSES)
    base = Callback.objects.filter(**scope.callback_filter())
    counts = {
        "open": base.filter(status=Callback.OPEN).count(),
        "reserved": base.filter(status=Callback.RESERVED).count(),
    }
    page_size = max(1, min(page_size, 100))
    page = max(1, page)
    rows = (
        base.filter(status__in=statuses)
        .select_related("reserved_by")
        .order_by("created_at", "id")[(page - 1) * page_size : page * page_size]
    )
    return {
        "count": sum(counts[s] for s in statuses),
        "page": page,
        "page_size": page_size,
        "results": list(rows),
        "counts": counts,
    }


def _attempt_in_progress(callback: Callback) -> bool:
    return Call.objects.filter(callback=callback, status__in=("ringing", "in_progress")).exists()


def supervisor_release(actor, callback_id, *, context=None) -> Callback:
    """Free a reservation (the agent stepped away): the callback returns to the open list."""
    from apps.audit import services as audit

    with transaction.atomic():
        callback = _lock(callback_id)
        if callback.status != Callback.RESERVED or _attempt_in_progress(callback):
            raise CallbackUnavailable()
        holder = callback.reserved_by_id
        callback.status = Callback.OPEN
        callback.reserved_by = None
        callback.reserved_until = None
        callback.save()
        audit.record(
            "calls.callback_released",
            actor=actor,
            target=callback,
            context=context,
            metadata={"previous_holder_id": str(holder)},
        )
    realtime.call_changed(holder)
    return callback


def supervisor_cancel(actor, callback_id, *, reason: str, context=None) -> Callback:
    """Cancel an open or reserved callback with a reason (e.g. the customer was reached by other
    means, or the number is wrong). The missed call itself is untouched."""
    from apps.audit import services as audit

    reason = (reason or "").strip()
    if not reason:
        raise DomainError(code="reason_required", fields={"reason": ["reason_required"]})
    if len(reason) > 500:
        raise DomainError(code="too_long", fields={"reason": ["500"]})
    with transaction.atomic():
        callback = _lock(callback_id)
        if callback.status not in Callback.ACTIVE_STATUSES or _attempt_in_progress(callback):
            raise CallbackUnavailable()
        holder = callback.reserved_by_id
        previous = callback.status
        callback.status = Callback.CANCELLED
        callback.reserved_by = None
        callback.reserved_until = None
        callback.closed_by = actor
        callback.closed_at = timezone.now()
        callback.save()
        audit.record(
            "calls.callback_cancelled",
            actor=actor,
            target=callback,
            context=context,
            metadata={
                "previous_status": previous,
                "previous_holder_id": None if holder is None else str(holder),
                "reason": reason,
            },
        )
    if holder is not None:
        realtime.call_changed(holder)
    return callback


def with_holder(callback_id) -> Callback:
    return Callback.objects.select_related("reserved_by").get(pk=callback_id)
