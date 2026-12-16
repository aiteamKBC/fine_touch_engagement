"""Presence read queries (data-access layer, T003)."""

from __future__ import annotations

from datetime import datetime

from django.db.models import Q, QuerySet

from apps.presence import lifecycle as lc
from apps.presence.models import AgentPresence


def presence_of(user_id) -> AgentPresence | None:
    return AgentPresence.objects.filter(user_id=user_id).first()


def presences_for(user_ids) -> dict:
    """{user_id: AgentPresence} for the given agents (one query)."""
    return {p.user_id: p for p in AgentPresence.objects.filter(user_id__in=list(user_ids))}


def disconnected(now: datetime) -> QuerySet[AgentPresence]:
    """Agents whose workspace stopped reporting but who are not yet recorded as offline."""
    return AgentPresence.objects.exclude(state=lc.OFFLINE).filter(
        Q(last_heartbeat_at__lt=now - lc.HEARTBEAT_TIMEOUT) | Q(last_heartbeat_at__isnull=True)
    )


def expired_wrap_ups(now: datetime) -> QuerySet[AgentPresence]:
    """Agents whose after-call work time has run out but who are still recorded in it."""
    return AgentPresence.objects.filter(state=lc.WRAP_UP, wrap_up_until__lte=now)


def routing_candidates(now: datetime) -> list[AgentPresence]:
    """Agents that may be able to take a routed call, longest idle first (unlocked snapshot).

    Longest idle = earliest `state_since` in Available. An agent whose after-call work has
    expired is idle since the end of that work. The dispatcher re-checks every candidate under
    its row lock before offering a call.
    """
    rows = AgentPresence.objects.filter(
        Q(state=lc.AVAILABLE) | Q(state=lc.WRAP_UP, wrap_up_until__lte=now),
        current_call__isnull=True,
        last_heartbeat_at__gte=now - lc.HEARTBEAT_TIMEOUT,
    ).only(
        "user_id",
        "state",
        "state_since",
        "wrap_up_until",
        "return_state",
        "device_status",
        "last_heartbeat_at",
        "current_call_id",
    )

    def idle_since(row: AgentPresence) -> datetime:
        return row.wrap_up_until if row.state == lc.WRAP_UP else row.state_since

    return sorted(rows, key=lambda row: (idle_since(row), str(row.user_id)))
