"""Call lifecycle rules (T021; design: Engineering/schema/telephony-calls.md §5).

Pure functions: no database, no HTTP. `calls.services` applies the returned plans under row
locks. Keeping the rules here makes every valid and invalid transition testable offline.

Statuses
    open:  ringing, in_progress
    final: completed, missed, declined, no_answer, cancelled, failed

    inbound:  ringing → in_progress → completed
              ringing → declined | missed
    outbound: ringing → in_progress → completed
              ringing → no_answer | cancelled
    any open status → failed / missed / cancelled when the agent signs out or loses connection
    No transition leaves a final status.

Hold and mute are flags of a connected call (`in_progress`), not statuses.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from apps.core.errors import Conflict
from apps.telephony import ports

INBOUND = "inbound"
OUTBOUND = "outbound"
DIRECTIONS = (INBOUND, OUTBOUND)

RINGING = "ringing"
IN_PROGRESS = "in_progress"
COMPLETED = "completed"
MISSED = "missed"
DECLINED = "declined"
NO_ANSWER = "no_answer"
CANCELLED = "cancelled"
FAILED = "failed"
OPEN_STATUSES = (RINGING, IN_PROGRESS)
FINAL_STATUSES = (COMPLETED, MISSED, DECLINED, NO_ANSWER, CANCELLED, FAILED)
STATUSES = OPEN_STATUSES + FINAL_STATUSES

# Why a call ended.
AGENT_HANGUP = "agent_hangup"
REMOTE_HANGUP = "remote_hangup"
END_DECLINED = "declined"
END_NO_ANSWER = "no_answer"
CALLER_ABANDONED = "caller_abandoned"
END_CANCELLED = "cancelled"
AGENT_SIGNED_OUT = "agent_signed_out"
AGENT_DISCONNECTED = "agent_disconnected"
END_REASONS = (
    AGENT_HANGUP,
    REMOTE_HANGUP,
    END_DECLINED,
    END_NO_ANSWER,
    CALLER_ABANDONED,
    END_CANCELLED,
    AGENT_SIGNED_OUT,
    AGENT_DISCONNECTED,
)

# CallEvent vocabulary.
EV_INITIATED = "initiated"
EV_RINGING = ports.EVENT_RINGING
EV_ANSWERED = ports.EVENT_ANSWERED
EV_DECLINED = "declined"
EV_HELD = "held"
EV_RESUMED = "resumed"
EV_MUTED = "muted"
EV_UNMUTED = "unmuted"
EV_HANGUP = ports.EVENT_HANGUP
EV_NO_ANSWER = ports.EVENT_NO_ANSWER
EV_ABANDONED = ports.EVENT_ABANDONED
EV_DISCONNECTED = "disconnected"
EV_SIGNED_OUT = "signed_out"
EVENT_TYPES = (
    EV_INITIATED,
    EV_RINGING,
    EV_ANSWERED,
    EV_DECLINED,
    EV_HELD,
    EV_RESUMED,
    EV_MUTED,
    EV_UNMUTED,
    EV_HANGUP,
    EV_NO_ANSWER,
    EV_ABANDONED,
    EV_DISCONNECTED,
    EV_SIGNED_OUT,
)

SOURCE_PROVIDER = "provider"
SOURCE_AGENT = "agent"
SOURCE_SYSTEM = "system"
SOURCES = (SOURCE_PROVIDER, SOURCE_AGENT, SOURCE_SYSTEM)

# Agent actions (API: POST .../calls/<id>/<action>/).
ANSWER = "answer"
DECLINE = "decline"
HOLD = "hold"
RESUME = "resume"
MUTE = "mute"
UNMUTE = "unmute"
HANGUP = "hangup"
AGENT_ACTIONS = (ANSWER, DECLINE, HOLD, RESUME, MUTE, UNMUTE, HANGUP)

# System reasons for ending an agent's call.
SIGN_OUT = "sign_out"
CONNECTION_LOST = "connection_lost"


class InvalidCallTransition(Conflict):
    code = "invalid_call_state"
    default_message = "This action is not available in the call's current state."


class CallAlreadyEnded(Conflict):
    code = "call_ended"
    default_message = "This call has already ended."


@dataclass(frozen=True)
class Plan:
    """What applying an action or event does to a call. `noop` means: already done."""

    event_type: str
    status: str
    on_hold: bool = False
    muted: bool = False
    set_answered: bool = False
    end_reason: str = ""
    noop: bool = False

    @property
    def ends_call(self) -> bool:
        return self.status in FINAL_STATUSES and not self.noop


def _noop(event_type: str, status: str, on_hold: bool, muted: bool) -> Plan:
    return Plan(event_type, status, on_hold, muted, noop=True)


def plan_agent_action(
    action: str, *, direction: str, status: str, on_hold: bool, muted: bool
) -> Plan:
    """The effect of an agent's action, or an error if it is not valid now.

    Repeating an action that already took effect (double click, retried request) is a no-op.
    """
    if status in FINAL_STATUSES:
        if action == HANGUP:
            return _noop(EV_HANGUP, status, on_hold, muted)
        if (action, status) == (DECLINE, DECLINED):
            return _noop(EV_DECLINED, status, on_hold, muted)
        raise CallAlreadyEnded()

    if action == ANSWER:
        if direction == INBOUND and status == RINGING:
            return Plan(EV_ANSWERED, IN_PROGRESS, set_answered=True)
        if direction == INBOUND and status == IN_PROGRESS:
            return _noop(EV_ANSWERED, status, on_hold, muted)
    elif action == DECLINE:
        if direction == INBOUND and status == RINGING:
            return Plan(EV_DECLINED, DECLINED, end_reason=END_DECLINED)
    elif action == HANGUP:
        if status == IN_PROGRESS:
            return Plan(EV_HANGUP, COMPLETED, end_reason=AGENT_HANGUP)
        if direction == OUTBOUND and status == RINGING:
            return Plan(EV_HANGUP, CANCELLED, end_reason=END_CANCELLED)
    elif status == IN_PROGRESS:
        if action == HOLD:
            return (
                _noop(EV_HELD, status, on_hold, muted)
                if on_hold
                else Plan(EV_HELD, status, on_hold=True, muted=muted)
            )
        if action == RESUME:
            return (
                Plan(EV_RESUMED, status, on_hold=False, muted=muted)
                if on_hold
                else _noop(EV_RESUMED, status, on_hold, muted)
            )
        if action == MUTE:
            return (
                _noop(EV_MUTED, status, on_hold, muted)
                if muted
                else Plan(EV_MUTED, status, on_hold=on_hold, muted=True)
            )
        if action == UNMUTE:
            return (
                Plan(EV_UNMUTED, status, on_hold=on_hold, muted=False)
                if muted
                else _noop(EV_UNMUTED, status, on_hold, muted)
            )
    raise InvalidCallTransition()


def plan_provider_event(event_type: str, *, direction: str, status: str) -> Plan | None:
    """The effect of a provider event on an existing call.

    `None` means the event is recorded but does not change the call (late, duplicate in meaning
    or out of order, e.g. "ringing" after "answered", anything after a final status).
    """
    if status in FINAL_STATUSES:
        return None
    if event_type == EV_ANSWERED and direction == OUTBOUND and status == RINGING:
        return Plan(EV_ANSWERED, IN_PROGRESS, set_answered=True)
    if event_type == EV_NO_ANSWER and direction == OUTBOUND and status == RINGING:
        return Plan(EV_NO_ANSWER, NO_ANSWER, end_reason=END_NO_ANSWER)
    if event_type == EV_ABANDONED and direction == INBOUND and status == RINGING:
        return Plan(EV_ABANDONED, MISSED, end_reason=CALLER_ABANDONED)
    if event_type == EV_HANGUP:
        if status == IN_PROGRESS:
            return Plan(EV_HANGUP, COMPLETED, end_reason=REMOTE_HANGUP)
        if direction == INBOUND:
            return Plan(EV_HANGUP, MISSED, end_reason=CALLER_ABANDONED)
        return Plan(EV_HANGUP, NO_ANSWER, end_reason=END_NO_ANSWER)
    return None


def plan_system_end(reason: str, *, direction: str, status: str) -> Plan | None:
    """End an open call because its agent signed out or lost connection."""
    if status in FINAL_STATUSES:
        return None
    signed_out = reason == SIGN_OUT
    event = EV_SIGNED_OUT if signed_out else EV_DISCONNECTED
    end_reason = AGENT_SIGNED_OUT if signed_out else AGENT_DISCONNECTED
    if status == IN_PROGRESS:
        return Plan(event, FAILED, end_reason=end_reason)
    return Plan(event, MISSED if direction == INBOUND else CANCELLED, end_reason=end_reason)


def durations(
    *,
    started_at: datetime,
    answered_at: datetime | None,
    ended_at: datetime | None,
    now: datetime,
) -> tuple[int, int | None]:
    """(total_seconds, talk_seconds).

    - total: from the start of the call (ringing) to its end, or to `now` while open;
    - talk (connected time): from answer to end, or to `now` while connected; `None` if the
      call was never answered. Hold time is part of talk time.
    """
    end = ended_at or now
    total = max(0, int((end - started_at).total_seconds()))
    talk = None if answered_at is None else max(0, int((end - answered_at).total_seconds()))
    return total, talk
