"""Presence read queries (data-access layer, T003)."""

from __future__ import annotations

from datetime import datetime

from django.db.models import QuerySet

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
        last_heartbeat_at__lt=now - lc.HEARTBEAT_TIMEOUT
    ) | AgentPresence.objects.exclude(state=lc.OFFLINE).filter(last_heartbeat_at__isnull=True)
