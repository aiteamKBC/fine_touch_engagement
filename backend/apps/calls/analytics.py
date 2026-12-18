"""Operational analytics (T025; KPI catalogue still open in B031 — these are the operational
measures the owner asked for, computed only from recorded data).

Test calls (test adapter) are excluded unless `include_test` is set, so no simulated activity is
ever reported as real performance. Definitions (also shown in the UI). Internal consultation
legs (an agent ringing a colleague during an attended transfer) are excluded from every agent
measure, so offered, missed and handled count the same kinds of calls (O-04, 2026-12-18); a
consultation that becomes the transfer is a transfer leg and is counted as such.
- Offered: offers made to the agent (routed or transferred), from `offered` events.
- Missed offers: offers the agent declined or let time out.
- Offers abandoned: offers that ended while ringing for the agent because the caller hung up
  (customer or transfer leg), neither answered nor missed by the agent.
- Handled: calls of the agent that were answered; `handled_in_progress` of them had not ended at
  the time of the report.
- Talk time: answer to end of handled calls that have ended (hold included).
- After-call work: time in wrap-up after a call (PresenceEvent history).
- Averages (talk, handle = talk + after-call work) are over handled calls that have ended: a call
  still in progress has no talk time yet and never lowers an average.
- Queue: inbound customer calls that arrived in the period; wait = arrival to answer;
  service level = share of answered calls answered within SERVICE_LEVEL_SECONDS. A transferred
  caller who hangs up before the colleague answers is counted apart (`transfers_abandoned`): the
  customer leg already ended as transferred, so the queue figures never count it.
"""

from __future__ import annotations

from datetime import date, timedelta

from django.db.models import Avg, Count, Q

from apps.accounts.selectors import active_users_with_permission
from apps.calls import dispositions
from apps.calls import lifecycle as lc
from apps.calls.models import Call, Callback, CallEvent, CallOutcome
from apps.calls.selectors import business_day_bounds
from apps.core.errors import DomainError
from apps.presence import lifecycle as presence_lc
from apps.presence.models import PresenceEvent
from apps.quality.models import SUBMITTED, QualityEvaluation
from apps.telephony.simulated import PROVIDER_CODE as TEST_PROVIDER

SERVICE_LEVEL_SECONDS = 20
MAX_RANGE_DAYS = 92


def _range(date_from: date, date_to: date):
    if date_to < date_from:
        raise DomainError(
            code="invalid_range", fields={"date_to": ["Must not be before the start."]}
        )
    if (date_to - date_from).days >= MAX_RANGE_DAYS:
        raise DomainError(
            code="invalid_range", fields={"date_to": [f"At most {MAX_RANGE_DAYS} days."]}
        )
    return business_day_bounds(date_from)[0], business_day_bounds(date_to)[1]


def _seconds(delta: timedelta | None) -> int:
    return 0 if delta is None else max(0, int(delta.total_seconds()))


def agent_performance(date_from: date, date_to: date, *, include_test: bool = False) -> dict:
    start, end = _range(date_from, date_to)
    calls = Call.objects.filter(started_at__gte=start, started_at__lt=end)
    events = CallEvent.objects.filter(occurred_at__gte=start, occurred_at__lt=end)
    outcomes = CallOutcome.objects.filter(recorded_at__gte=start, recorded_at__lt=end)
    evaluations = QualityEvaluation.objects.filter(
        status=SUBMITTED, submitted_at__gte=start, submitted_at__lt=end
    )
    if not include_test:
        calls = calls.exclude(provider=TEST_PROVIDER)
        events = events.exclude(call__provider=TEST_PROVIDER)
        outcomes = outcomes.exclude(call__provider=TEST_PROVIDER)
        evaluations = evaluations.filter(is_test=False)

    agents = list(active_users_with_permission("calls", "handle_calls").only("id", "full_name"))
    rows: dict = {
        a.pk: {
            "agent": {"id": str(a.pk), "full_name": a.full_name},
            "offered": 0,
            "missed_offers": 0,
            "offers_abandoned": 0,
            "handled": 0,
            "handled_in_progress": 0,
            "outbound_placed": 0,
            "outbound_connected": 0,
            "talk_seconds": 0,
            "wrap_up_seconds": 0,
            "outcomes": {o: 0 for o in dispositions.OUTCOMES},
            "leads_saved": 0,
            "quality_average": None,
            "quality_evaluations": 0,
        }
        for a in agents
    }

    by_text_id = {str(pk): row for pk, row in rows.items()}
    for payload in (
        events.filter(event_type=lc.EV_OFFERED)
        .exclude(call__leg=lc.LEG_CONSULT)
        .values_list("payload", flat=True)
    ):
        row = by_text_id.get((payload or {}).get("agent_id"))
        if row is not None:
            row["offered"] += 1
    for row in (
        events.filter(event_type__in=(lc.EV_DECLINED, lc.EV_REQUEUED), actor_id__isnull=False)
        .exclude(call__leg=lc.LEG_CONSULT)
        .values("actor_id")
        .annotate(n=Count("id"))
    ):
        if row["actor_id"] in rows:
            rows[row["actor_id"]]["missed_offers"] = row["n"]

    for row in (
        calls.filter(agent_id__in=rows, answered_at__isnull=True, end_reason=lc.CALLER_ABANDONED)
        .exclude(leg=lc.LEG_CONSULT)
        .values("agent_id")
        .annotate(n=Count("id"))
    ):
        rows[row["agent_id"]]["offers_abandoned"] = row["n"]

    handled = calls.filter(agent_id__in=rows, answered_at__isnull=False).exclude(leg=lc.LEG_CONSULT)
    ended_handled: dict = dict.fromkeys(rows, 0)
    for agent_id, answered_at, ended_at in handled.values_list(
        "agent_id", "answered_at", "ended_at"
    ):
        rows[agent_id]["handled"] += 1
        if ended_at is None:
            rows[agent_id]["handled_in_progress"] += 1
        else:
            ended_handled[agent_id] += 1
            rows[agent_id]["talk_seconds"] += _seconds(ended_at - answered_at)
    for row in (
        calls.filter(agent_id__in=rows, direction=lc.OUTBOUND, leg=lc.LEG_CUSTOMER)
        .values("agent_id")
        .annotate(n=Count("id"), connected=Count("id", filter=Q(answered_at__isnull=False)))
    ):
        rows[row["agent_id"]]["outbound_placed"] = row["n"]
        rows[row["agent_id"]]["outbound_connected"] = row["connected"]

    # After-call work: from entering wrap-up to the next change of the same agent.
    transitions = PresenceEvent.objects.filter(
        user_id__in=rows, occurred_at__gte=start, occurred_at__lt=end
    )
    if not include_test:
        transitions = transitions.exclude(call__provider=TEST_PROVIDER)
    entered: dict = {}
    for user_id, from_state, to_state, at in transitions.order_by("occurred_at", "id").values_list(
        "user_id", "from_state", "to_state", "occurred_at"
    ):
        if from_state == presence_lc.WRAP_UP and user_id in entered:
            rows[user_id]["wrap_up_seconds"] += _seconds(at - entered.pop(user_id))
        if to_state == presence_lc.WRAP_UP:
            entered[user_id] = at

    for row in (
        outcomes.filter(recorded_by_id__in=rows)
        .values("recorded_by_id", "outcome")
        .annotate(n=Count("id"))
    ):
        target = rows[row["recorded_by_id"]]
        target["outcomes"][row["outcome"]] = row["n"]
        if row["outcome"] in dispositions.SAVES_CUSTOMER:
            target["leads_saved"] += row["n"]

    for row in (
        evaluations.filter(agent_id__in=rows)
        .values("agent_id")
        .annotate(avg=Avg("score_percent"), n=Count("id"))
    ):
        rows[row["agent_id"]]["quality_average"] = (
            None if row["avg"] is None else float(round(row["avg"], 2))
        )
        rows[row["agent_id"]]["quality_evaluations"] = row["n"]

    for agent_id, row in rows.items():
        ended_count = ended_handled[agent_id]
        row["average_talk_seconds"] = row["talk_seconds"] // ended_count if ended_count else None
        row["average_handle_seconds"] = (
            (row["talk_seconds"] + row["wrap_up_seconds"]) // ended_count if ended_count else None
        )

    return {
        "date_from": date_from,
        "date_to": date_to,
        "include_test": include_test,
        "agents": sorted(rows.values(), key=lambda r: r["agent"]["full_name"]),
        "queue": _queue_summary(calls),
        "callbacks": _callback_summary(start, end, include_test),
    }


def _queue_summary(calls) -> dict:
    inbound = calls.filter(direction=lc.INBOUND, leg=lc.LEG_CUSTOMER)
    totals = inbound.aggregate(
        arrived=Count("id"),
        answered=Count("id", filter=Q(answered_at__isnull=False)),
        abandoned=Count("id", filter=Q(end_reason=lc.CALLER_ABANDONED)),
        queue_timeout=Count("id", filter=Q(end_reason=lc.QUEUE_TIMEOUT)),
        capacity_exceeded=Count("id", filter=Q(end_reason=lc.CAPACITY_EXCEEDED)),
    )
    waits = [
        _seconds(answered - started)
        for started, answered in inbound.filter(answered_at__isnull=False).values_list(
            "started_at", "answered_at"
        )
    ]
    within = sum(1 for wait in waits if wait <= SERVICE_LEVEL_SECONDS)
    transfers_abandoned = calls.filter(
        leg=lc.LEG_TRANSFER, answered_at__isnull=True, end_reason=lc.CALLER_ABANDONED
    ).count()
    return {
        **totals,
        "transfers_abandoned": transfers_abandoned,
        "average_wait_seconds": sum(waits) // len(waits) if waits else None,
        "longest_wait_seconds": max(waits) if waits else None,
        "service_level_percent": round(within * 100 / len(waits), 1) if waits else None,
        "service_level_seconds": SERVICE_LEVEL_SECONDS,
    }


def _callback_summary(start, end, include_test: bool) -> dict:
    callbacks = Callback.objects.all()
    if not include_test:
        callbacks = callbacks.filter(is_test=False)
    created = callbacks.filter(created_at__gte=start, created_at__lt=end)
    return {
        "created": created.count(),
        "completed": callbacks.filter(
            status=Callback.COMPLETED, closed_at__gte=start, closed_at__lt=end
        ).count(),
        "open_now": callbacks.filter(status__in=Callback.ACTIVE_STATUSES).count(),
    }
