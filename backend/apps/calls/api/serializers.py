"""Calls API shapes (Engineering/API_CONTRACTS.md §4). Input validation only; rules live in
services (T007)."""

from __future__ import annotations

from datetime import datetime

from rest_framework import serializers

from apps.calls import lifecycle as lc
from apps.presence import lifecycle as presence_lc
from apps.telephony.simulated import PROVIDER_CODE as SIMULATED


# --- input ------------------------------------------------------------------------------------
class AvailabilitySerializer(serializers.Serializer):
    state = serializers.ChoiceField(choices=presence_lc.MANUAL_STATES)


class PlaceCallSerializer(serializers.Serializer):
    number = serializers.CharField(max_length=32, trim_whitespace=True)
    request_key = serializers.UUIDField(required=False, allow_null=True)


class SimulateIncomingSerializer(serializers.Serializer):
    agent_id = serializers.UUIDField()
    number = serializers.CharField(max_length=32, trim_whitespace=True)
    request_key = serializers.UUIDField()


class HistoryFilterSerializer(serializers.Serializer):
    direction = serializers.ChoiceField(choices=("", *lc.DIRECTIONS), required=False, default="")
    status = serializers.ChoiceField(
        choices=("", "missed", *lc.STATUSES), required=False, default=""
    )
    search = serializers.CharField(required=False, default="", max_length=32, allow_blank=True)
    agent = serializers.UUIDField(required=False, allow_null=True, default=None)
    date_from = serializers.DateField(required=False, allow_null=True, default=None)
    date_to = serializers.DateField(required=False, allow_null=True, default=None)


# --- output -----------------------------------------------------------------------------------
def _person(user) -> dict | None:
    return None if user is None else {"id": str(user.pk), "full_name": user.full_name}


def call_payload(call, now: datetime, *, include_agent: bool = True) -> dict:
    """`include_agent` needs `select_related("agent")`; the agent's own views leave it out."""
    total, talk = lc.durations(
        started_at=call.started_at, answered_at=call.answered_at, ended_at=call.ended_at, now=now
    )
    return {
        "id": str(call.pk),
        "direction": call.direction,
        "status": call.status,
        "remote_number": call.remote_number,
        "agent": _person(call.agent) if include_agent else None,
        "started_at": call.started_at,
        "answered_at": call.answered_at,
        "ended_at": call.ended_at,
        "end_reason": call.end_reason,
        "on_hold": call.on_hold,
        "muted": call.muted,
        "simulated": call.provider == SIMULATED,
        "total_seconds": total,
        "talk_seconds": talk,
    }


def call_detail_payload(call, now: datetime) -> dict:
    body = call_payload(call, now)
    body["initiated_by"] = _person(call.initiated_by)
    body["events"] = [
        {
            "id": str(event.pk),
            "event_type": event.event_type,
            "source": event.source,
            "occurred_at": event.occurred_at,
            "actor": _person(event.actor),
            "applied": event.applied,
        }
        for event in call.events.all()
    ]
    return body


def presence_payload(presence, now: datetime) -> dict:
    if presence is None:
        return {"state": presence_lc.OFFLINE, "since": None}
    state = presence_lc.effective_state(presence.state, presence.last_heartbeat_at, now)
    return {
        "state": state,
        "since": presence.state_since if state == presence.state else None,
    }
