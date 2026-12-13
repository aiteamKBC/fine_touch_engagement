"""Agent presence rules (T021 Phase 3A state model; B022 remains Open for wrap-up/auto-away).

States
    offline    signed out, disconnected, or chose Offline
    available  ready to place calls and to receive incoming calls
    busy       working but not receiving incoming calls (may still place calls)
    break      on a break: no calls
    on_call    controlled by call activity only: a call is ringing or connected

Manual transitions (by the agent, own presence only):
    offline | available | busy | break  →  offline | available | busy | break
    Not allowed while on a call.
Call-controlled transitions (by `calls.services`, same transaction as the call change):
    available → on_call (place or receive a call)      busy → on_call (place a call)
    on_call  → the state held before the call (available or busy) when the call ends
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
STATES = (OFFLINE, AVAILABLE, BUSY, BREAK, ON_CALL)
MANUAL_STATES = (OFFLINE, AVAILABLE, BUSY, BREAK)
RETURN_STATES = (AVAILABLE, BUSY)  # states a call can start from and return to

# PresenceEvent reasons.
REASON_AGENT = "agent"
REASON_CALL = "call"
REASON_SIGN_OUT = "sign_out"
REASON_CONNECTION_LOST = "connection_lost"
REASONS = (REASON_AGENT, REASON_CALL, REASON_SIGN_OUT, REASON_CONNECTION_LOST)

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


class AgentUnavailable(Conflict):
    code = "agent_unavailable"
    default_message = "The agent is not available to receive a call."


def check_manual_change(current: str, target: str) -> bool:
    """Validate an agent's own change. Returns False when it is already in that state."""
    if target not in MANUAL_STATES:
        raise InvalidPresenceState(fields={"state": [str(InvalidPresenceState.default_message)]})
    if current == ON_CALL:
        raise PresenceOnCall()
    return current != target


def check_can_place_call(state: str) -> None:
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
