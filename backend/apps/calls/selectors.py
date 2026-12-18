"""Call history and operational overview queries (data-access layer, T003).

Metric definitions (also in Engineering/API_CONTRACTS.md §4 and shown in the UI):
- "Today" is the current calendar day in Africa/Cairo (B010); a call belongs to the day it
  started.
- Agents: active, non-suspended accounts whose role can handle calls. Their availability is the
  effective presence: an agent whose workspace has not reported for HEARTBEAT_TIMEOUT counts
  as Offline.
- Incoming / Outgoing: calls started today, by direction.
- Active: calls ringing or connected right now (any day).
- Completed: calls started today that were connected and ended normally.
- Missed: inbound calls started today that ended without being answered (the caller hung up,
  the agent declined, or the agent signed out or lost connection while it rang).
- Average talk time: mean connected time of today's completed calls (hold time included).
- Test calls (test telephony adapter) are counted separately and never in the figures above
  (T025 §7.9). Live and queued calls show every call, test calls labelled.
"""

from __future__ import annotations

import zoneinfo
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.db.models import Avg, Count, DurationField, ExpressionWrapper, F, Max, Q, QuerySet

from apps.accounts.selectors import active_users_with_permission
from apps.calls import lifecycle as lc
from apps.calls import scope
from apps.calls.models import Call, Callback, CallOutcome
from apps.presence import lifecycle as presence_lc
from apps.presence import selectors as presence_selectors
from apps.telephony.simulated import PROVIDER_CODE as TEST_PROVIDER

BUSINESS_TZ = zoneinfo.ZoneInfo(settings.TIME_ZONE)
MISSED_STATUSES = (lc.MISSED, lc.DECLINED)


def business_day_start(now: datetime) -> datetime:
    """Midnight of `now`'s calendar day in Africa/Cairo, as an aware datetime."""
    local = now.astimezone(BUSINESS_TZ)
    return datetime.combine(local.date(), time.min, tzinfo=BUSINESS_TZ)


def business_day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=BUSINESS_TZ)
    return start, datetime.combine(day + timedelta(days=1), time.min, tzinfo=BUSINESS_TZ)


# ---------------------------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------------------------
def call_history(
    *,
    agent_id=None,
    include_test: bool = True,
    direction: str = "",
    status: str = "",
    search: str = "",
    date_from: date | None = None,
    date_to: date | None = None,
) -> QuerySet[Call]:
    qs = Call.objects.select_related("agent")
    if agent_id:
        qs = qs.filter(agent_id=agent_id)
    if not include_test:
        qs = qs.exclude(provider=TEST_PROVIDER)
    if direction in lc.DIRECTIONS:
        qs = qs.filter(direction=direction)
    if status == "missed":
        qs = qs.filter(direction=lc.INBOUND, status__in=MISSED_STATUSES)
    elif status in lc.STATUSES:
        qs = qs.filter(status=status)
    digits = "".join(ch for ch in search if ch.isdigit())[:15]
    if digits:
        qs = qs.filter(Q(from_e164__contains=digits) | Q(to_e164__contains=digits))
    if date_from:
        qs = qs.filter(started_at__gte=business_day_bounds(date_from)[0])
    if date_to:
        qs = qs.filter(started_at__lt=business_day_bounds(date_to)[1])
    return qs.order_by("-started_at", "-id")


def call_with_events(call_id, *, agent_id=None) -> Call | None:
    qs = Call.objects.select_related("agent", "initiated_by", "parent_call").prefetch_related(
        "events__actor"
    )
    if agent_id:
        qs = qs.filter(agent_id=agent_id)
    return qs.filter(pk=call_id).first()


def open_call_of(agent_id) -> Call | None:
    return (
        Call.objects.select_related("parent_call__agent")
        .filter(agent_id=agent_id, status__in=lc.AGENT_OPEN_STATUSES)
        .first()
    )


def open_transfer_of(call_id) -> Call | None:
    """The open consultation/transfer leg started from this call, if any."""
    return (
        Call.objects.select_related("agent")
        .filter(parent_call_id=call_id, status__in=lc.OPEN_STATUSES)
        .first()
    )


def queued_calls(limit: int = 50) -> list[Call]:
    return list(Call.objects.filter(status=lc.QUEUED).order_by("started_at", "id")[:limit])


def recent_calls_of(agent_id, limit: int = 5) -> list[Call]:
    return list(
        Call.objects.filter(agent_id=agent_id, status__in=lc.FINAL_STATUSES).order_by(
            "-started_at", "-id"
        )[:limit]
    )


# ---------------------------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class AgentRow:
    id: str
    full_name: str
    stored_state: str
    state_since: datetime | None
    last_heartbeat_at: datetime | None
    current_call: Call | None
    calls_today: int
    last_call_at: datetime | None
    wrap_up_until: datetime | None = None
    device_status: str = presence_lc.DEVICE_UNKNOWN


def summarize_agents(rows: list[AgentRow], now: datetime) -> tuple[dict, list[dict]]:
    """Counts by effective availability plus one monitoring row per agent (pure function)."""
    counts = {state: 0 for state in presence_lc.STATES}
    agents = []
    for row in rows:
        state = presence_lc.effective_state(row.stored_state, row.last_heartbeat_at, now)
        counts[state] += 1
        connected = state == row.stored_state
        agents.append(
            {
                "id": row.id,
                "full_name": row.full_name,
                "state": state,
                # Since when the shown state holds; unknown when the connection timed out.
                "state_since": row.state_since if connected else None,
                "connection_lost": not connected,
                "current_call": row.current_call if state == presence_lc.ON_CALL else None,
                "calls_today": row.calls_today,
                "last_call_at": row.last_call_at,
                "wrap_up_until": row.wrap_up_until if state == presence_lc.WRAP_UP else None,
                "device_status": row.device_status,
            }
        )
    summary = {
        "total": len(rows),
        "available": counts[presence_lc.AVAILABLE],
        "busy": counts[presence_lc.BUSY],
        "on_call": counts[presence_lc.ON_CALL],
        "on_break": counts[presence_lc.BREAK],
        "wrap_up": counts[presence_lc.WRAP_UP],
        "offline": counts[presence_lc.OFFLINE],
    }
    return summary, agents


def overview(now: datetime) -> dict:
    """Everything the operational dashboard shows, in a fixed number of queries."""
    day_start = business_day_start(now)
    agents = list(active_users_with_permission("calls", "handle_calls").only("id", "full_name"))
    agent_ids = [agent.pk for agent in agents]
    presences = presence_selectors.presences_for(agent_ids)
    open_calls = list(
        Call.objects.filter(status__in=lc.AGENT_OPEN_STATUSES)
        .select_related("agent")
        .order_by("started_at")
    )
    open_by_agent = {call.agent_id: call for call in open_calls}
    real_today = Call.objects.filter(started_at__gte=day_start).exclude(provider=TEST_PROVIDER)
    per_agent = {
        row["agent_id"]: row
        for row in real_today.filter(agent_id__in=agent_ids)
        .exclude(leg=lc.LEG_CONSULT)
        .values("agent_id")
        .annotate(total=Count("id"), last=Max("started_at"))
    }
    rows = []
    for agent in agents:
        presence = presences.get(agent.pk)
        stats = per_agent.get(agent.pk, {})
        rows.append(
            AgentRow(
                id=str(agent.pk),
                full_name=agent.full_name,
                stored_state=presence.state if presence else presence_lc.OFFLINE,
                state_since=presence.state_since if presence else None,
                last_heartbeat_at=presence.last_heartbeat_at if presence else None,
                current_call=open_by_agent.get(agent.pk),
                calls_today=stats.get("total", 0),
                last_call_at=stats.get("last"),
                wrap_up_until=presence.wrap_up_until if presence else None,
                device_status=presence.device_status if presence else presence_lc.DEVICE_UNKNOWN,
            )
        )
    agent_summary, agent_rows = summarize_agents(rows, now)

    talk = ExpressionWrapper(F("ended_at") - F("answered_at"), output_field=DurationField())
    today = real_today.filter(leg=lc.LEG_CUSTOMER).aggregate(
        incoming=Count("id", filter=Q(direction=lc.INBOUND)),
        outgoing=Count("id", filter=Q(direction=lc.OUTBOUND)),
        completed=Count("id", filter=Q(status=lc.COMPLETED)),
        missed=Count("id", filter=Q(direction=lc.INBOUND, status__in=MISSED_STATUSES)),
        average_talk=Avg(talk, filter=Q(status=lc.COMPLETED)),
    )
    average_talk = today.pop("average_talk")
    queued = queued_calls()
    calls_summary = {
        **today,
        "active": len(open_calls),
        "queued": len(queued),
        "test_calls_today": Call.objects.filter(
            started_at__gte=day_start, provider=TEST_PROVIDER, leg=lc.LEG_CUSTOMER
        ).count(),
        "open_callbacks": Callback.objects.filter(
            status__in=Callback.ACTIVE_STATUSES, **scope.callback_filter()
        ).count(),
        "average_talk_seconds": None if average_talk is None else int(average_talk.total_seconds()),
    }
    recent = list(Call.objects.select_related("agent").order_by("-started_at", "-id")[:8])
    return {
        "day_start": day_start,
        "agents": agent_summary,
        "calls": calls_summary,
        "agent_rows": agent_rows,
        "live_calls": open_calls,
        "queued_calls": queued,
        "recent_calls": recent,
    }


def own_call(call_id, agent_id) -> Call | None:
    """One of the agent's own calls (None for another agent's call or an unknown ID)."""
    return Call.objects.filter(pk=call_id, agent_id=agent_id).first()


def outcome_of(call_id) -> CallOutcome | None:
    return CallOutcome.objects.filter(call_id=call_id).first()
