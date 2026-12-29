"""Calls API shapes (Engineering/API_CONTRACTS.md §4). Input validation only; rules live in
services (T007)."""

from __future__ import annotations

from datetime import datetime

from rest_framework import serializers

from apps.calls import dispositions
from apps.calls import lifecycle as lc
from apps.core.paging import PageQuery
from apps.crm import vocabulary as crm_v
from apps.customer_directory import ports as directory_ports
from apps.leads import vocabulary as leads_v
from apps.presence import lifecycle as presence_lc
from apps.telephony.ports import TRANSFER_MODES
from apps.telephony.simulated import PROVIDER_CODE as SIMULATED


# --- input ------------------------------------------------------------------------------------
class AvailabilitySerializer(serializers.Serializer):
    state = serializers.ChoiceField(choices=presence_lc.MANUAL_STATES)


class DeviceStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=presence_lc.REPORTABLE_DEVICE_STATUSES)


class PlaceCallSerializer(serializers.Serializer):
    """Preview dialling: a typed number, or a callback / follow-up whose number is taken from the
    record on the server (never from the client)."""

    number = serializers.CharField(
        max_length=32, trim_whitespace=True, required=False, default="", allow_blank=True
    )
    request_key = serializers.UUIDField(required=False, allow_null=True)
    callback_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    follow_up_id = serializers.UUIDField(required=False, allow_null=True, default=None)

    def validate(self, attrs):
        sources = [
            bool(attrs.get("number")),
            bool(attrs.get("callback_id")),
            bool(attrs.get("follow_up_id")),
        ]
        if sum(sources) != 1:
            raise serializers.ValidationError(
                {"number": ["Provide exactly one of a number, a callback or a follow-up."]}
            )
        return attrs


class DtmfSerializer(serializers.Serializer):
    digits = serializers.CharField(max_length=lc.DTMF_MAX_DIGITS, trim_whitespace=False)


class TransferSerializer(serializers.Serializer):
    target_agent_id = serializers.UUIDField()
    mode = serializers.ChoiceField(choices=TRANSFER_MODES)


class PreviewNextSerializer(serializers.Serializer):
    """Records the agent skipped in this session (left out of the next preview)."""

    skip_callbacks = serializers.ListField(
        child=serializers.UUIDField(), required=False, default=list, max_length=100
    )
    skip_follow_ups = serializers.ListField(
        child=serializers.UUIDField(), required=False, default=list, max_length=100
    )


def history_payload(call, now: datetime) -> dict:
    """Earlier calls with the same number, for the preview: no other agent's notes."""
    return {
        "id": str(call.pk),
        "direction": call.direction,
        "status": call.status,
        "end_reason": call.end_reason,
        "started_at": call.started_at,
        "simulated": call.provider == "simulated",
        "agent": None if call.agent_id is None else call.agent.full_name,
    }


class CallbackCloseSerializer(serializers.Serializer):
    resolved = serializers.BooleanField()


class FollowUpScheduleSerializer(serializers.Serializer):
    due_at = serializers.DateTimeField()


class FollowUpListQuerySerializer(PageQuery):
    customer = serializers.UUIDField(required=False, allow_null=True, default=None)


class FollowUpCreateSerializer(serializers.Serializer):
    """A follow-up scheduled from the customer profile (no call). The number to call is taken
    from the customer record by the server, never from the request."""

    customer_id = serializers.UUIDField()
    due_at = serializers.DateTimeField()
    kind = serializers.ChoiceField(
        choices=leads_v.PROFILE_FOLLOW_UP_KINDS, required=False, default=leads_v.KIND_ENQUIRY
    )
    interest_summary = serializers.CharField(
        max_length=leads_v.INTEREST_MAX_LENGTH,
        required=False,
        default="",
        allow_blank=True,
        trim_whitespace=True,
    )


class _PageSerializer(serializers.Serializer):
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    page_size = serializers.IntegerField(required=False, min_value=1, max_value=100, default=25)


class TeamFollowUpQuerySerializer(_PageSerializer):
    owner = serializers.UUIDField(required=False, allow_null=True, default=None)
    state = serializers.ChoiceField(choices=leads_v.FOLLOW_UP_STATES, required=False, default="all")


class FollowUpReassignSerializer(serializers.Serializer):
    owner_id = serializers.UUIDField()
    # The owner the screen showed: a follow-up moved by someone else meanwhile is refused.
    expected_owner_id = serializers.UUIDField()
    reason = serializers.CharField(
        max_length=leads_v.SUPERVISION_REASON_MAX_LENGTH,
        required=False,
        default="",
        allow_blank=True,
        trim_whitespace=True,
    )


class ReasonSerializer(serializers.Serializer):
    """A cancellation reason; an empty one is refused by the service (`reason_required`)."""

    reason = serializers.CharField(
        max_length=leads_v.SUPERVISION_REASON_MAX_LENGTH,
        required=False,
        default="",
        allow_blank=True,
        trim_whitespace=True,
    )


class TeamCallbackQuerySerializer(_PageSerializer):
    state = serializers.ChoiceField(
        choices=("active", "open", "reserved"), required=False, default="active"
    )


class SimulateIncomingSerializer(serializers.Serializer):
    number = serializers.CharField(max_length=32, trim_whitespace=True)
    request_key = serializers.UUIDField()


class AnalyticsFilterSerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()
    include_test = serializers.BooleanField(required=False, default=False)


class CallOutcomeSerializer(serializers.Serializer):
    """Agent's call outcome. Customer details apply only to outcomes that save the customer;
    the service enforces the per-outcome rules (calls.dispositions)."""

    outcome = serializers.ChoiceField(choices=dispositions.OUTCOMES)
    full_name = serializers.CharField(
        max_length=200, required=False, default="", allow_blank=True, trim_whitespace=True
    )
    preferred_language = serializers.ChoiceField(
        choices=crm_v.LANGUAGES, required=False, default=""
    )
    interest_summary = serializers.CharField(
        max_length=leads_v.INTEREST_MAX_LENGTH,
        required=False,
        default="",
        allow_blank=True,
        trim_whitespace=True,
    )
    follow_up_due_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    note = serializers.CharField(
        max_length=dispositions.NOTE_MAX_LENGTH,
        required=False,
        default="",
        allow_blank=True,
        trim_whitespace=True,
    )


class HistoryFilterSerializer(serializers.Serializer):
    direction = serializers.ChoiceField(choices=("", *lc.DIRECTIONS), required=False, default="")
    status = serializers.ChoiceField(
        choices=("", "missed", *lc.STATUSES), required=False, default=""
    )
    search = serializers.CharField(required=False, default="", max_length=32, allow_blank=True)
    agent = serializers.UUIDField(required=False, allow_null=True, default=None)
    date_from = serializers.DateField(required=False, allow_null=True, default=None)
    date_to = serializers.DateField(required=False, allow_null=True, default=None)
    include_test = serializers.BooleanField(required=False, default=True)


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
        # A call handled through the test adapter: never a real conversation (T025 §7.9).
        "simulated": call.provider == SIMULATED,
        "leg": call.leg,
        "parent_call_id": None if call.parent_call_id is None else str(call.parent_call_id),
        "transfer_mode": call.transfer_mode,
        "queued_at": call.queued_at,
        "offered_at": call.offered_at,
        "callback_id": None if call.callback_id is None else str(call.callback_id),
        "follow_up_id": None if call.follow_up_id is None else str(call.follow_up_id),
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
            "details": _event_details(event.payload),
        }
        for event in call.events.all()
    ]
    return body


# Event payload keys safe to show on a timeline (never numbers, digits or provider secrets).
_EVENT_DETAIL_KEYS = ("digit_count", "mode", "reason", "target_agent", "offer", "code")


def _event_details(payload) -> dict:
    if not isinstance(payload, dict):
        return {}
    return {k: payload[k] for k in _EVENT_DETAIL_KEYS if k in payload}


def presence_payload(presence, now: datetime) -> dict:
    if presence is None:
        return {
            "state": presence_lc.OFFLINE,
            "since": None,
            "wrap_up_until": None,
            "wrap_up_call_id": None,
            "device_status": presence_lc.DEVICE_UNKNOWN,
            "device_checked_at": None,
        }
    state = presence_lc.effective_state(presence.state, presence.last_heartbeat_at, now)
    in_wrap_up = state == presence_lc.WRAP_UP
    return {
        "state": state,
        "since": presence.state_since if state == presence.state else None,
        "wrap_up_until": presence.wrap_up_until if in_wrap_up else None,
        "wrap_up_call_id": str(presence.wrap_up_call_id)
        if in_wrap_up and presence.wrap_up_call_id
        else None,
        "device_status": presence.device_status,
        "device_checked_at": presence.device_checked_at,
    }


def caller_payload(identification) -> dict:
    """Incoming-call identification through the customer directory. A number match is not proof
    of identity: only the name, type, stage and language are shown (no contact details,
    addresses, orders or payments). States: identified, unidentified, unavailable (the directory
    could not be asked) and not_checked_test (test call: the directory is not consulted).

    `customer_id` (B044, caller-to-customer navigation) is given only when the directory resolved
    the number to one local customer record that is active: the B036/B042 rule of one active owner
    per normalised phone number, following a reviewed merge to the surviving customer. Otherwise
    it is null and the staff member continues from the saved call outcome; nothing is guessed."""
    identity = getattr(identification, "identity", None)
    state = getattr(identification, "state", directory_ports.UNIDENTIFIED)
    if identity is None:
        return {"identified": False, "state": state, "customer": None}
    return {
        "identified": True,
        "state": state,
        "customer": {
            "reference": identity.reference,
            "display_name": identity.display_name,
            "customer_type": identity.customer_type,
            "lifecycle_stage": identity.lifecycle_stage,
            "status": identity.status,
            "preferred_language": identity.preferred_language,
            "customer_id": _navigable_customer(identity),
        },
    }


def _navigable_customer(identity) -> str | None:
    local_id = getattr(identity, "local_customer_id", None)
    if local_id is None or identity.status != crm_v.ACTIVE:
        return None
    return str(local_id)


def outcome_payload(outcome, opportunity=None) -> dict | None:
    if outcome is None:
        return None
    return {
        "id": str(outcome.pk),
        "call_id": str(outcome.call_id),
        "outcome": outcome.outcome,
        "customer_reference": outcome.customer_reference,
        # The CRM customer the outcome is linked to (record drawer link; NULL when none).
        "customer_id": None if outcome.customer_id is None else str(outcome.customer_id),
        "registration": outcome.registration,
        "customer_created": outcome.customer_created,
        "opportunity_id": None if opportunity is None else str(opportunity.pk),
        "note": outcome.note,
        "recorded_at": outcome.recorded_at,
    }


def callback_payload(callback, now: datetime, *, agent_id=None) -> dict:
    return {
        "id": str(callback.pk),
        "number": callback.number_e164,
        "status": callback.status,
        "source": callback.source,
        "source_call_id": None if callback.source_call_id is None else str(callback.source_call_id),
        "simulated": callback.is_test,
        "missed_count": callback.missed_count,
        "attempt_count": callback.attempt_count,
        "reserved": callback.status == "reserved",
        "reserved_by_me": agent_id is not None and callback.reserved_by_id == agent_id,
        "reserved_until": callback.reserved_until,
        "created_at": callback.created_at,
        "updated_at": callback.updated_at,
    }


def _person(user) -> dict | None:
    return None if user is None else {"id": str(user.pk), "full_name": user.full_name}


def team_callback_payload(callback, now: datetime) -> dict:
    """A callback for supervision: who holds the reservation."""
    return {**callback_payload(callback, now), "reserved_by": _person(callback.reserved_by)}


def team_follow_up_payload(opportunity, now: datetime) -> dict:
    """A follow-up for supervision: its owner."""
    return {**follow_up_payload(opportunity, now), "owner": _person(opportunity.owner)}


def follow_up_payload(opportunity, now: datetime) -> dict:
    due = opportunity.follow_up_due_at
    return {
        "id": str(opportunity.pk),
        "customer_id": None if opportunity.customer_id is None else str(opportunity.customer_id),
        "kind": opportunity.kind,
        "status": opportunity.status,
        "contact_name": opportunity.contact_name,
        "contact_number": opportunity.contact_e164,
        "interest_summary": opportunity.interest_summary,
        "registration": opportunity.registration,
        "simulated": opportunity.is_test,
        "origin_call_id": None
        if opportunity.origin_call_id is None
        else str(opportunity.origin_call_id),
        "follow_up_due_at": due,
        "follow_up_done_at": opportunity.follow_up_done_at,
        "overdue": bool(due and opportunity.follow_up_done_at is None and due < now),
        "created_at": opportunity.created_at,
        # A website quotation request assigned to the employee (D-C): its record key, which the
        # assigned employee may open (business QuoteDetailView).
        "quote_key": (
            f"{opportunity.channel_id}:quote:{opportunity.channel_reference}"
            if opportunity.kind == "quote_request"
            and opportunity.channel_id
            and opportunity.channel_reference
            else None
        ),
    }
