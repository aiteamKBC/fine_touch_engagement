"""Presence write service (T020: one transition = one transaction; T021; T025 after-call work).

Every change locks the agent's row (`select_for_update`), validates it against
`presence.lifecycle`, updates the row and inserts a PresenceEvent in the same transaction.
Functions that take an `AgentPresence` expect it to be locked already by the caller
(`calls.services`), which holds the lock order: presence row first, then the call row.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from apps.presence import lifecycle as lc
from apps.presence.models import AgentPresence, PresenceEvent


def lock_presence(user_id) -> AgentPresence:
    """The agent's presence row, created on first use (offline) and locked for update."""
    AgentPresence.objects.get_or_create(user_id=user_id)
    return AgentPresence.objects.select_for_update().get(user_id=user_id)


def _transition(presence: AgentPresence, to_state: str, reason: str, now: datetime, call=None):
    if presence.state == to_state:
        return
    PresenceEvent.objects.create(
        user_id=presence.user_id,
        from_state=presence.state,
        to_state=to_state,
        reason=reason,
        call=call,
        occurred_at=now,
    )
    presence.state = to_state
    presence.state_since = now
    presence.version += 1


def _clear_wrap_up(presence: AgentPresence) -> None:
    presence.wrap_up_call = None
    presence.wrap_up_until = None
    presence.return_state = ""


def change_own_availability(user, state: str) -> AgentPresence:
    """The agent sets their own availability (never another agent's: the API passes
    request.user). A manual change also ends after-call work."""
    now = timezone.now()
    with transaction.atomic():
        presence = lock_presence(user.pk)
        if lc.check_manual_change(presence.state, state):
            leaving_wrap_up = presence.state == lc.WRAP_UP
            wrap_up_call = presence.wrap_up_call
            _transition(
                presence,
                state,
                lc.REASON_AGENT,
                now,
                call=wrap_up_call if leaving_wrap_up else None,
            )
            if leaving_wrap_up:
                _clear_wrap_up(presence)
        presence.last_heartbeat_at = now
        presence.save()
    return presence


def begin_call(presence: AgentPresence, call, now: datetime) -> None:
    """available/busy → on_call. Caller validated the start (lifecycle.check_can_*)."""
    presence.return_state = presence.state
    _transition(presence, lc.ON_CALL, lc.REASON_CALL, now, call=call)
    presence.current_call = call
    presence.save()


def finish_call(
    presence: AgentPresence,
    call,
    now: datetime,
    *,
    offline_reason: str | None = None,
    wrap_up_seconds: int = 0,
) -> None:
    """on_call → after-call work (`wrap_up_seconds` > 0), the state held before the call, or
    offline when the agent signed out or lost connection. Does nothing if this call is not the
    agent's current call."""
    if presence.state != lc.ON_CALL or presence.current_call_id != call.pk:
        return
    presence.current_call = None
    if offline_reason:
        _transition(presence, lc.OFFLINE, offline_reason, now, call=call)
        presence.return_state = ""
    elif wrap_up_seconds > 0:
        _transition(presence, lc.WRAP_UP, lc.REASON_CALL, now, call=call)
        presence.wrap_up_call = call
        presence.wrap_up_until = now + timedelta(seconds=wrap_up_seconds)
    else:
        _transition(presence, presence.return_state, lc.REASON_CALL, now, call=call)
        presence.return_state = ""
    presence.save()


def end_wrap_up(presence: AgentPresence, now: datetime, *, expired: bool) -> bool:
    """wrap_up → the state held before the call. Returns False if not in after-call work."""
    if presence.state != lc.WRAP_UP:
        return False
    reason = lc.REASON_WRAP_UP_EXPIRED if expired else lc.REASON_WRAP_UP_DONE
    _transition(presence, presence.return_state, reason, now, call=presence.wrap_up_call)
    _clear_wrap_up(presence)
    presence.save()
    return True


def go_offline(presence: AgentPresence, reason: str, now: datetime) -> None:
    """Any idle state (including after-call work) → offline. A call must be ended first."""
    if presence.state == lc.ON_CALL:
        raise lc.PresenceOnCall()
    _transition(presence, lc.OFFLINE, reason, now)
    _clear_wrap_up(presence)
    presence.save()


def record_heartbeat(user_id, now: datetime) -> int:
    """Note that the agent's workspace is open. At most one write per HEARTBEAT_WRITE_INTERVAL."""
    return (
        AgentPresence.objects.filter(user_id=user_id)
        .exclude(last_heartbeat_at__gte=now - lc.HEARTBEAT_WRITE_INTERVAL)
        .update(last_heartbeat_at=now)
    )


def report_device_status(user_id, status: str, now: datetime) -> AgentPresence:
    """The agent's browser reports its audio-device check result (no presence transition)."""
    if status not in lc.REPORTABLE_DEVICE_STATUSES:
        raise lc.InvalidPresenceState(fields={"device_status": [status]})
    with transaction.atomic():
        presence = lock_presence(user_id)
        presence.device_status = status
        presence.device_checked_at = now
        presence.save(update_fields=["device_status", "device_checked_at", "updated_at"])
    return presence
