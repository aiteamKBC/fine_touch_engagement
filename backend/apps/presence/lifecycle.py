"""Agent presence rules (T021; after-call work and device readiness added by T025).

States
    offline    signed out, disconnected, or chose Offline
    available  ready to place calls and to receive routed calls
    busy       working but not receiving routed calls (may still place calls)
    break      on a break: no calls
    on_call    controlled by call activity only: a call is ringing at the agent or connected
    wrap_up    after-call work: set by the system when a connected call ends; no routed calls and
               no new calls until it ends (timer, Ready, saved outcome or a manual change)

Manual transitions (by the agent, own presence only):
    offline | available | busy | break | wrap_up  →  offline | available | busy | break
    Not allowed while on a call.
Call-controlled transitions (by `calls`, same transaction as the call change):
    available → on_call (offered or placed call)      busy → on_call (placed call)
    on_call  → wrap_up, or the state held before the call (available or busy)
    wrap_up  → the state held before the call
System transitions:
    any → offline on sign-out, session end or lost connection (heartbeat timeout)

A browser that stops reporting is never treated as available: after HEARTBEAT_TIMEOUT without a
heartbeat the agent counts as offline everywhere, and the next sweep records the change.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from apps.core.errors import Conflict, DomainError

OFFLINE = "offline"
AVAILABLE = "available"
BUSY = "busy"
BREAK = "break"
ON_CALL = "on_call"
WRAP_UP = "wrap_up"
STATES = (OFFLINE, AVAILABLE, BUSY, BREAK, ON_CALL, WRAP_UP)
MANUAL_STATES = (OFFLINE, AVAILABLE, BUSY, BREAK)
RETURN_STATES = (AVAILABLE, BUSY)  # states a call can start from and return to

# PresenceEvent reasons.
REASON_AGENT = "agent"
REASON_CALL = "call"
REASON_SIGN_OUT = "sign_out"
REASON_CONNECTION_LOST = "connection_lost"
REASON_WRAP_UP_DONE = "wrap_up_done"  # the agent chose Ready, or saved the call outcome
REASON_WRAP_UP_EXPIRED = "wrap_up_expired"
REASONS = (
    REASON_AGENT,
    REASON_CALL,
    REASON_SIGN_OUT,
    REASON_CONNECTION_LOST,
    REASON_WRAP_UP_DONE,
    REASON_WRAP_UP_EXPIRED,
)

# Audio-device readiness reported by the agent's browser (pre-shift device check).
DEVICE_UNKNOWN = "unknown"
DEVICE_READY = "ready"
DEVICE_NO_PERMISSION = "no_permission"
DEVICE_NO_MICROPHONE = "no_microphone"
DEVICE_UNSUPPORTED = "unsupported"
DEVICE_ERROR = "error"
DEVICE_STATUSES = (
    DEVICE_UNKNOWN,
    DEVICE_READY,
    DEVICE_NO_PERMISSION,
    DEVICE_NO_MICROPHONE,
    DEVICE_UNSUPPORTED,
    DEVICE_ERROR,
)
REPORTABLE_DEVICE_STATUSES = DEVICE_STATUSES[1:]

# Heartbeat policy (server-backed refresh; T009 real-time awaits cloud Redis).
HEARTBEAT_WRITE_INTERVAL = timedelta(seconds=20)  # at most one heartbeat write per 20 s
HEARTBEAT_TIMEOUT = timedelta(seconds=150)  # tolerates throttled background tabs


class PresenceOnCall(Conflict):
    code = "presence_on_call"
    default_message = "Availability cannot be changed during a call."


class InvalidPresenceState(DomainError):
    code = "invalid_presence_state"
    default_message = "Unknown availability state."


class CannotPlaceCall(Conflict):
    code = "presence_not_ready"
    default_message = "Set your availability to Available or Busy to place a call."


class WrapUpInProgress(Conflict):
    code = "wrap_up_in_progress"
    default_message = "Finish your after-call work before starting another call."


class AgentUnavailable(Conflict):
    code = "agent_unavailable"
    default_message = "The agent is not available to receive a call."


class NotInWrapUp(Conflict):
    code = "not_in_wrap_up"
    default_message = "There is no after-call work to finish."


def check_manual_change(current: str, target: str) -> bool:
    """Validate an agent's own change. Returns False when it is already in that state."""
    if target not in MANUAL_STATES:
        raise InvalidPresenceState(fields={"state": [str(InvalidPresenceState.default_message)]})
    if current == ON_CALL:
        raise PresenceOnCall()
    return current != target


def check_can_place_call(state: str) -> None:
    if state == WRAP_UP:
        raise WrapUpInProgress()
    if state not in RETURN_STATES:
        raise CannotPlaceCall()


def check_can_receive_call(state: str) -> None:
    if state != AVAILABLE:
        raise AgentUnavailable()


def is_connected(state: str, last_heartbeat_at: datetime | None, now: datetime) -> bool:
    """Whether a non-offline agent is still reporting from an open workspace."""
    if state == OFFLINE:
        return True
    return last_heartbeat_at is not None and now - last_heartbeat_at <= HEARTBEAT_TIMEOUT


def effective_state(state: str, last_heartbeat_at: datetime | None, now: datetime) -> str:
    """The state to show and to route on: offline once the heartbeat has timed out."""
    return state if is_connected(state, last_heartbeat_at, now) else OFFLINE


def wrap_up_target(*, answered: bool, wrap_up_seconds: int, after_unanswered: bool) -> bool:
    """Whether an ended call puts the agent into after-call work."""
    return wrap_up_seconds > 0 and (answered or after_unanswered)


def wrap_up_expired(state: str, wrap_up_until: datetime | None, now: datetime) -> bool:
    return state == WRAP_UP and wrap_up_until is not None and wrap_up_until <= now


def routable(
    *,
    state: str,
    last_heartbeat_at: datetime | None,
    has_call: bool,
    device_status: str,
    requires_ready_device: bool,
    wrap_up_until: datetime | None,
    return_state: str,
    now: datetime,
) -> bool:
    """Whether routing may offer a call to this agent now.

    An agent whose after-call work has expired (but not yet been recorded) counts as the state
    they return to; the dispatcher records the change under the row lock before offering.
    """
    if has_call or not is_connected(state, last_heartbeat_at, now):
        return False
    if requires_ready_device and device_status != DEVICE_READY:
        return False
    if state == AVAILABLE:
        return True
    return wrap_up_expired(state, wrap_up_until, now) and return_state == AVAILABLE
