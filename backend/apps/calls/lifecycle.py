"""Call lifecycle rules (T021, extended by T025; design: Engineering/schema/telephony-calls.md §5).

Pure functions: no database, no HTTP. `calls.services`, `calls.dispatch` and `calls.transfers`
apply the returned plans under row locks, so every valid and invalid transition is testable
offline.

Legs
    customer  a call with the customer (inbound or outbound)
    transfer  a blind-transferred customer call offered to another agent (parent = the original)
    consult   an attended-transfer consultation between two agents (parent = the customer call)
    "Presented" calls ring at an agent who answers or declines them: inbound customer legs,
    transfer legs and consult legs.

Statuses
    open:  queued (waiting for an agent; no agent), ringing, in_progress
    final: completed, missed, declined, no_answer, cancelled, failed

    presented:  queued → ringing (offered) → in_progress → completed
                ringing → queued (agent declined / offer timed out / agent signed out)
                queued | ringing → missed (caller abandoned, queue timeout, capacity)
    consult:    ringing → in_progress → completed;  ringing → declined | missed | cancelled
    outbound:   ringing → in_progress → completed;  ringing → no_answer | cancelled
    any open status → failed (provider failure);    no transition leaves a final status.

Hold and mute are flags of a connected call (`in_progress`), not statuses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime

from apps.core.errors import Conflict, DomainError
from apps.telephony import ports

INBOUND = "inbound"
OUTBOUND = "outbound"
DIRECTIONS = (INBOUND, OUTBOUND)

LEG_CUSTOMER = "customer"
LEG_TRANSFER = "transfer"
LEG_CONSULT = "consult"
LEGS = (LEG_CUSTOMER, LEG_TRANSFER, LEG_CONSULT)

QUEUED = "queued"
RINGING = "ringing"
IN_PROGRESS = "in_progress"
COMPLETED = "completed"
MISSED = "missed"
DECLINED = "declined"
NO_ANSWER = "no_answer"
CANCELLED = "cancelled"
FAILED = "failed"
OPEN_STATUSES = (QUEUED, RINGING, IN_PROGRESS)
AGENT_OPEN_STATUSES = (RINGING, IN_PROGRESS)  # open statuses that belong to an agent
FINAL_STATUSES = (COMPLETED, MISSED, DECLINED, NO_ANSWER, CANCELLED, FAILED)
STATUSES = OPEN_STATUSES + FINAL_STATUSES

# Why a call ended.
AGENT_HANGUP = "agent_hangup"
REMOTE_HANGUP = "remote_hangup"
END_DECLINED = "declined"
END_NO_ANSWER = "no_answer"
END_BUSY = "busy"
CALLER_ABANDONED = "caller_abandoned"
END_CANCELLED = "cancelled"
AGENT_SIGNED_OUT = "agent_signed_out"
AGENT_DISCONNECTED = "agent_disconnected"
QUEUE_TIMEOUT = "queue_timeout"
CAPACITY_EXCEEDED = "capacity_exceeded"
TRANSFERRED = "transferred"
TRANSFER_CANCELLED = "transfer_cancelled"
PROVIDER_FAILURE = "provider_failure"
END_REASONS = (
    AGENT_HANGUP,
    REMOTE_HANGUP,
    END_DECLINED,
    END_NO_ANSWER,
    END_BUSY,
    CALLER_ABANDONED,
    END_CANCELLED,
    AGENT_SIGNED_OUT,
    AGENT_DISCONNECTED,
    QUEUE_TIMEOUT,
    CAPACITY_EXCEEDED,
    TRANSFERRED,
    TRANSFER_CANCELLED,
    PROVIDER_FAILURE,
)
# A presented customer call that ended without reaching an agent: a callback is due.
MISSED_CUSTOMER_REASONS = (CALLER_ABANDONED, QUEUE_TIMEOUT, CAPACITY_EXCEEDED)

# CallEvent vocabulary.
EV_INITIATED = "initiated"
EV_QUEUED = "queued"
EV_OFFERED = "offered"
EV_REQUEUED = "requeued"
EV_RINGING = ports.EVENT_RINGING
EV_ANSWERED = ports.EVENT_ANSWERED
EV_DECLINED = "declined"
EV_HELD = "held"
EV_RESUMED = "resumed"
EV_MUTED = "muted"
EV_UNMUTED = "unmuted"
EV_DTMF = "dtmf"
EV_TRANSFER_REQUESTED = "transfer_requested"
EV_TRANSFER_COMPLETED = "transfer_completed"
EV_TRANSFER_CANCELLED = "transfer_cancelled"
EV_HANGUP = ports.EVENT_HANGUP
EV_NO_ANSWER = ports.EVENT_NO_ANSWER
EV_BUSY = ports.EVENT_BUSY
EV_ABANDONED = ports.EVENT_ABANDONED
EV_FAILED = ports.EVENT_FAILED
EV_RECORDING_AVAILABLE = ports.EVENT_RECORDING_AVAILABLE
EV_QUEUE_TIMEOUT = "queue_timeout"
EV_CAPACITY_EXCEEDED = "capacity_exceeded"
EV_DISCONNECTED = "disconnected"
EV_SIGNED_OUT = "signed_out"
EV_PROVIDER_ERROR = "provider_error"
EVENT_TYPES = (
    EV_INITIATED,
    EV_QUEUED,
    EV_OFFERED,
    EV_REQUEUED,
    EV_RINGING,
    EV_ANSWERED,
    EV_DECLINED,
    EV_HELD,
    EV_RESUMED,
    EV_MUTED,
    EV_UNMUTED,
    EV_DTMF,
    EV_TRANSFER_REQUESTED,
    EV_TRANSFER_COMPLETED,
    EV_TRANSFER_CANCELLED,
    EV_HANGUP,
    EV_NO_ANSWER,
    EV_BUSY,
    EV_ABANDONED,
    EV_FAILED,
    EV_RECORDING_AVAILABLE,
    EV_QUEUE_TIMEOUT,
    EV_CAPACITY_EXCEEDED,
    EV_DISCONNECTED,
    EV_SIGNED_OUT,
    EV_PROVIDER_ERROR,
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

DTMF_MAX_DIGITS = 32
DTMF_PATTERN = re.compile(r"^[0-9*#]{1,32}$")


class InvalidCallTransition(Conflict):
    code = "invalid_call_state"
    default_message = "This action is not available in the call's current state."


class CallAlreadyEnded(Conflict):
    code = "call_ended"
    default_message = "This call has already ended."


class InvalidDigits(DomainError):
    code = "invalid_digits"
    default_message = "Keypad tones accept the digits 0-9, * and # (up to 32 at a time)."


@dataclass(frozen=True)
class Plan:
    """What applying an action or event does to a call. `noop` means: already done.

    `requeue`: the call goes back to the queue (it loses its agent and its offer).
    """

    event_type: str
    status: str
    on_hold: bool = False
    muted: bool = False
    set_answered: bool = False
    end_reason: str = ""
    noop: bool = False
    requeue: bool = False

    @property
    def ends_call(self) -> bool:
        return self.status in FINAL_STATUSES and not self.noop


def _noop(event_type: str, status: str, on_hold: bool, muted: bool) -> Plan:
    return Plan(event_type, status, on_hold, muted, noop=True)


def is_presented(direction: str, leg: str) -> bool:
    """Whether the call rings at an agent who answers or declines it."""
    return direction == INBOUND or leg in (LEG_TRANSFER, LEG_CONSULT)


def _requeue(event_type: str) -> Plan:
    return Plan(event_type, QUEUED, requeue=True)


def plan_agent_action(
    action: str,
    *,
    direction: str,
    status: str,
    on_hold: bool,
    muted: bool,
    leg: str = LEG_CUSTOMER,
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
    if status == QUEUED:
        raise InvalidCallTransition()

    presented = is_presented(direction, leg)
    if action == ANSWER:
        if presented and status == RINGING:
            return Plan(EV_ANSWERED, IN_PROGRESS, set_answered=True)
        if presented and status == IN_PROGRESS:
            return _noop(EV_ANSWERED, status, on_hold, muted)
    elif action == DECLINE:
        if presented and status == RINGING:
            if leg == LEG_CONSULT:  # the consulted colleague declines; the customer stays
                return Plan(EV_DECLINED, DECLINED, end_reason=END_DECLINED)
            return _requeue(EV_DECLINED)  # the customer keeps waiting for another agent
    elif action == HANGUP:
        if status == IN_PROGRESS:
            return Plan(EV_HANGUP, COMPLETED, end_reason=AGENT_HANGUP)
        if not presented and status == RINGING:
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


def check_dtmf(digits: str, *, status: str, on_hold: bool, leg: str = LEG_CUSTOMER) -> str:
    """Keypad tones: only on a connected customer call that is not on hold."""
    value = (digits or "").strip()
    if not DTMF_PATTERN.match(value):
        raise InvalidDigits(fields={"digits": [str(InvalidDigits.default_message)]})
    if status != IN_PROGRESS or on_hold or leg == LEG_CONSULT:
        raise InvalidCallTransition()
    return value


def plan_provider_event(
    event_type: str, *, direction: str, status: str, leg: str = LEG_CUSTOMER
) -> Plan | None:
    """The effect of a provider event on an existing call.

    `None` means the event is recorded but does not change the call (late, duplicate in meaning
    or out of order, e.g. "ringing" after "answered", anything after a final status).
    """
    if status in FINAL_STATUSES:
        return None
    if event_type == EV_FAILED:
        return Plan(EV_FAILED, FAILED, end_reason=PROVIDER_FAILURE)
    if leg == LEG_CONSULT:
        return None  # internal consultation: no remote party
    presented = is_presented(direction, leg)
    if not presented:
        if status == RINGING:
            if event_type == EV_ANSWERED:
                return Plan(EV_ANSWERED, IN_PROGRESS, set_answered=True)
            if event_type in (EV_NO_ANSWER, EV_HANGUP):
                return Plan(event_type, NO_ANSWER, end_reason=END_NO_ANSWER)
            if event_type == EV_BUSY:
                return Plan(EV_BUSY, NO_ANSWER, end_reason=END_BUSY)
        if status == IN_PROGRESS and event_type == EV_HANGUP:
            return Plan(EV_HANGUP, COMPLETED, end_reason=REMOTE_HANGUP)
        return None
    # Presented customer calls (inbound or transferred).
    if status in (QUEUED, RINGING) and event_type in (EV_ABANDONED, EV_HANGUP):
        return Plan(event_type, MISSED, end_reason=CALLER_ABANDONED)
    if status == IN_PROGRESS and event_type == EV_HANGUP:
        return Plan(EV_HANGUP, COMPLETED, end_reason=REMOTE_HANGUP)
    return None


def plan_offer_expired(*, status: str, leg: str) -> Plan | None:
    """An agent did not answer an offered call in time."""
    if status != RINGING:
        return None
    if leg == LEG_CONSULT:
        return Plan(EV_NO_ANSWER, MISSED, end_reason=END_NO_ANSWER)
    return _requeue(EV_REQUEUED)


def plan_queue_timeout(*, status: str) -> Plan | None:
    if status != QUEUED:
        return None
    return Plan(EV_QUEUE_TIMEOUT, MISSED, end_reason=QUEUE_TIMEOUT)


def plan_system_end(
    reason: str, *, direction: str, status: str, leg: str = LEG_CUSTOMER
) -> Plan | None:
    """End or return an agent's open call because the agent signed out or lost connection."""
    if status in FINAL_STATUSES or status == QUEUED:
        return None
    signed_out = reason == SIGN_OUT
    event = EV_SIGNED_OUT if signed_out else EV_DISCONNECTED
    end_reason = AGENT_SIGNED_OUT if signed_out else AGENT_DISCONNECTED
    if status == IN_PROGRESS:
        return Plan(event, FAILED, end_reason=end_reason)
    if leg == LEG_CONSULT:
        return Plan(event, CANCELLED, end_reason=end_reason)
    if is_presented(direction, leg):
        return _requeue(event)  # the caller is still waiting: give the call to someone else
    return Plan(event, CANCELLED, end_reason=end_reason)


def durations(
    *,
    started_at: datetime,
    answered_at: datetime | None,
    ended_at: datetime | None,
    now: datetime,
) -> tuple[int, int | None]:
    """(total_seconds, talk_seconds).

    - total: from the start of the call (arrival or dialling) to its end, or to `now` while open;
    - talk (connected time): from answer to end, or to `now` while connected; `None` if the
      call was never answered. Hold time is part of talk time.
    """
    end = ended_at or now
    total = max(0, int((end - started_at).total_seconds()))
    talk = None if answered_at is None else max(0, int((end - answered_at).total_seconds()))
    return total, talk
