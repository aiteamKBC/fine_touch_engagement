"""Presence write service (T020: one transition = one transaction; T021 Phase 3A).

Every change locks the agent's row (`select_for_update`), validates it against
`presence.lifecycle`, updates the row and inserts a PresenceEvent in the same transaction.
Functions that take an `AgentPresence` expect it to be locked already by the caller
(`calls.services`), which holds the lock order: presence row first, then the call row.
"""

from __future__ import annotations

from datetime import datetime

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


def change_own_availability(user, state: str) -> AgentPresence:
    """The agent sets their own availability (never another agent's: the API passes
    request.user)."""
    now = timezone.now()
    with transaction.atomic():
        presence = lock_presence(user.pk)
        if lc.check_manual_change(presence.state, state):
            _transition(presence, state, lc.REASON_AGENT, now)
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
    presence: AgentPresence, call, now: datetime, *, offline_reason: str | None = None
) -> None:
    """on_call → the state held before the call, or offline when the agent signed out or lost
    connection. Does nothing if this call is not the agent's current call."""
    if presence.state != lc.ON_CALL or presence.current_call_id != call.pk:
        return
    target = lc.OFFLINE if offline_reason else presence.return_state
    _transition(presence, target, offline_reason or lc.REASON_CALL, now, call=call)
    presence.current_call = None
    presence.return_state = ""
    presence.save()


def go_offline(presence: AgentPresence, reason: str, now: datetime) -> None:
    """Any idle state → offline (sign-out, lost connection). A call must be ended first."""
    if presence.state == lc.ON_CALL:
        raise lc.PresenceOnCall()
    _transition(presence, lc.OFFLINE, reason, now)
    presence.save()


def record_heartbeat(user_id, now: datetime) -> int:
    """Note that the agent's workspace is open. At most one write per HEARTBEAT_WRITE_INTERVAL."""
    return (
        AgentPresence.objects.filter(user_id=user_id)
        .exclude(last_heartbeat_at__gte=now - lc.HEARTBEAT_WRITE_INTERVAL)
        .update(last_heartbeat_at=now)
    )
