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
from apps.core.errors import Conflict, NotFound


class CallbackUnavailable(Conflict):
    code = "callback_unavailable"
    default_message = "This callback is no longer available."


class CallbackAlreadyReserved(Conflict):
    code = "callback_reservation_exists"
    default_message = "Finish or release your current callback first."


def list_for_agent(agent, *, limit: int = 50) -> list[Callback]:
    """Open callbacks plus the one this agent has reserved, oldest first; only callbacks of the
    current mode (test callbacks only while the test adapter is active, O-03)."""
    from apps.calls import scope

    qs = Callback.objects.filter(
        Q(status=Callback.OPEN) | Q(status=Callback.RESERVED, reserved_by=agent),
        **scope.callback_filter(),
    ).select_related("source_call")
    return list(qs.order_by("created_at", "id")[: max(1, min(limit, 100))])


def _lock(callback_id) -> Callback:
    callback = Callback.objects.select_for_update().filter(pk=callback_id).first()
    if callback is None:
        raise NotFound()
    return callback


def reserve(agent, callback_id, now: datetime | None = None) -> Callback:
    """Preview: the callback is held for this agent for `callback_reservation_seconds`."""
    now = now or timezone.now()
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
