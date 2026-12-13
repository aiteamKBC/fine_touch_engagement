"""Call and presence use cases (T020 workflows 3.5–3.7; T021 Phase 3A).

Rules applied by every function here:
- One use case = one `transaction.atomic()` block (R1).
- Lock order: the agent's presence row first, then the call row (R5). The agent of a call
  never changes in Phase 3A (no transfers), so the order is always well defined.
- Unique constraints are the final arbiter of duplicates (R6): one open call per agent,
  (provider, provider_call_id), (provider, provider_event_id), (agent, request_key).
- Provider commands run only after commit (R2/R3) through `transaction.on_commit`. With the
  simulated provider they are no-ops: nothing leaves the application.
- Presence changes caused by a call happen in the same transaction as the call change.
"""

from __future__ import annotations

import logging
from datetime import datetime

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.selectors import active_users_with_permission
from apps.audit.services import record
from apps.calls import lifecycle as lc
from apps.calls.models import Call, CallEvent
from apps.calls.phone import normalize_number
from apps.core.errors import Conflict, NotFound
from apps.core.request_context import RequestContext
from apps.presence import lifecycle as presence_lc
from apps.presence import selectors as presence_selectors
from apps.presence import services as presence_services
from apps.presence.models import AgentPresence
from apps.telephony.ports import (
    EVENT_ABANDONED,
    EVENT_ANSWERED,
    EVENT_HANGUP,
    EVENT_NO_ANSWER,
    ProviderEvent,
)
from apps.telephony.registry import get_provider, simulation_enabled

logger = logging.getLogger(__name__)

HANDLE_CALLS = ("calls", "handle_calls")
SWEEP_CACHE_KEY = "calls:disconnected-agent-sweep"
SWEEP_INTERVAL_SECONDS = 15
SIMULATED_REMOTE_EVENTS = (EVENT_ANSWERED, EVENT_NO_ANSWER, EVENT_HANGUP, EVENT_ABANDONED)

# Agent action → provider command (sent after commit).
_COMMANDS = {
    lc.ANSWER: "answer",
    lc.DECLINE: "reject",
    lc.HOLD: "hold",
    lc.RESUME: "resume",
    lc.MUTE: "mute",
    lc.UNMUTE: "unmute",
    lc.HANGUP: "hangup",
}


class CallInProgress(Conflict):
    code = "call_in_progress"
    default_message = "Finish the current call before starting another one."


class SimulationDisabled(NotFound):
    """Simulation endpoints do not exist unless the simulated provider is active."""


# ---------------------------------------------------------------------------------------------
# Internal helpers (always called inside a transaction)
# ---------------------------------------------------------------------------------------------
def _add_event(
    call: Call,
    event_type: str,
    source: str,
    now: datetime,
    *,
    actor=None,
    provider: str = "",
    provider_event_id: str | None = None,
    occurred_at: datetime | None = None,
    applied: bool = True,
) -> CallEvent:
    return CallEvent.objects.create(
        call=call,
        event_type=event_type,
        source=source,
        occurred_at=occurred_at or now,
        received_at=now,
        actor=actor,
        provider=provider,
        provider_event_id=provider_event_id,
        applied=applied,
    )


def _apply_plan(
    call: Call,
    presence: AgentPresence,
    plan: lc.Plan,
    now: datetime,
    *,
    offline_reason: str | None = None,
) -> None:
    call.status = plan.status
    call.on_hold = plan.on_hold
    call.muted = plan.muted
    if plan.set_answered:
        call.answered_at = now
    if plan.ends_call:
        call.ended_at = now
        call.end_reason = plan.end_reason
        call.on_hold = False
        call.muted = False
    call.save()
    if plan.ends_call:
        presence_services.finish_call(presence, call, now, offline_reason=offline_reason)


def _lock_call(call_id) -> tuple[AgentPresence, Call]:
    agent_id = Call.objects.filter(pk=call_id).values_list("agent_id", flat=True).first()
    if agent_id is None:
        raise NotFound()
    presence = presence_services.lock_presence(agent_id)
    call = Call.objects.select_for_update().get(pk=call_id)
    return presence, call


def _after_commit(command: str, provider_call_id: str | None) -> None:
    if not provider_call_id:
        return
    provider = get_provider()
    transaction.on_commit(lambda: getattr(provider, command)(provider_call_id))


def _require_simulation() -> None:
    if not simulation_enabled():
        raise SimulationDisabled()


# ---------------------------------------------------------------------------------------------
# Agent: availability
# ---------------------------------------------------------------------------------------------
def set_availability(agent, state: str) -> AgentPresence:
    """The agent changes their own availability (API passes request.user only)."""
    return presence_services.change_own_availability(agent, state)


# ---------------------------------------------------------------------------------------------
# Agent: outbound calls and call controls
# ---------------------------------------------------------------------------------------------
def place_call(agent, number: str, *, request_key=None) -> Call:
    """Start a (simulated) outbound call from the agent's workspace.

    A retried request with the same `request_key` returns the call it already created.
    """
    to_e164 = normalize_number(number)
    provider = get_provider()
    now = timezone.now()
    with transaction.atomic():
        presence = presence_services.lock_presence(agent.pk)
        if request_key:
            existing = Call.objects.filter(agent=agent, request_key=request_key).first()
            if existing is not None:
                return existing
        if presence.state == presence_lc.ON_CALL:
            raise CallInProgress()
        presence_lc.check_can_place_call(presence.state)
        call = Call(
            direction=lc.OUTBOUND,
            status=lc.RINGING,
            to_e164=to_e164,
            agent=agent,
            provider=provider.code,
            request_key=request_key,
            started_at=now,
            created_at=now,
        )
        call.provider_call_id = provider.new_call_id(str(call.pk))
        try:
            with transaction.atomic():
                call.save(force_insert=True)
        except IntegrityError as exc:  # concurrent second call for this agent
            raise CallInProgress() from exc
        _add_event(call, lc.EV_INITIATED, lc.SOURCE_AGENT, now, actor=agent)
        presence.last_heartbeat_at = now
        presence_services.begin_call(presence, call, now)
        provider_call_id = call.provider_call_id
        transaction.on_commit(lambda: provider.originate(provider_call_id, to_e164))
    return call


def agent_action(agent, call_id, action: str) -> Call:
    """Answer, decline, hold, resume, mute, unmute or hang up one of the agent's own calls."""
    if action not in lc.AGENT_ACTIONS:
        raise NotFound()
    # Ownership before locking: another agent's call is reported as not found.
    owner = Call.objects.filter(pk=call_id).values_list("agent_id", flat=True).first()
    if owner is None or owner != agent.pk:
        raise NotFound()
    now = timezone.now()
    with transaction.atomic():
        presence, call = _lock_call(call_id)
        if call.agent_id != agent.pk:
            raise NotFound()
        plan = lc.plan_agent_action(
            action,
            direction=call.direction,
            status=call.status,
            on_hold=call.on_hold,
            muted=call.muted,
        )
        if plan.noop:
            return call
        _add_event(call, plan.event_type, lc.SOURCE_AGENT, now, actor=agent)
        _apply_plan(call, presence, plan, now)
        _after_commit(_COMMANDS[action], call.provider_call_id)
    return call


# ---------------------------------------------------------------------------------------------
# Provider events (idempotent ingestion, T020 workflow 3.7)
# ---------------------------------------------------------------------------------------------
def apply_provider_event(event: ProviderEvent) -> tuple[Call, bool]:
    """Store a provider event once and apply it if the lifecycle allows.

    Returns (call, applied). A duplicate event (same provider and event id) changes nothing and
    returns applied=False; so does a late or out-of-order event, which is still recorded.
    """
    row = (
        Call.objects.filter(provider=event.provider, provider_call_id=event.provider_call_id)
        .values_list("pk", "agent_id")
        .first()
    )
    if row is None:
        raise NotFound()
    call_id, agent_id = row
    now = timezone.now()
    with transaction.atomic():
        presence = presence_services.lock_presence(agent_id)
        call = Call.objects.select_for_update().get(pk=call_id)
        if CallEvent.objects.filter(
            provider=event.provider, provider_event_id=event.provider_event_id
        ).exists():
            return call, False
        plan = lc.plan_provider_event(
            event.event_type, direction=call.direction, status=call.status
        )
        try:
            with transaction.atomic():
                _add_event(
                    call,
                    event.event_type,
                    lc.SOURCE_PROVIDER,
                    now,
                    provider=event.provider,
                    provider_event_id=event.provider_event_id,
                    occurred_at=event.occurred_at,
                    applied=plan is not None,
                )
        except IntegrityError:  # a concurrent duplicate won the race
            return call, False
        if plan is None:
            return call, False
        _apply_plan(call, presence, plan, now)
    return call, True


# ---------------------------------------------------------------------------------------------
# Simulation (owner acceptance testing; simulated provider only)
# ---------------------------------------------------------------------------------------------
def simulate_incoming_call(
    actor, *, agent_id, number: str, request_key, context: RequestContext
) -> Call:
    """Present a simulated inbound call to one Available agent (routing B020 is not decided,
    so the Super Admin chooses the agent explicitly)."""
    _require_simulation()
    from_e164 = normalize_number(number)
    agent = active_users_with_permission(*HANDLE_CALLS).filter(pk=agent_id).first()
    if agent is None:
        raise NotFound(fields={"agent_id": ["Choose an active agent."]})
    provider = get_provider()
    event = provider.incoming_call(from_e164=from_e164, request_key=str(request_key))
    now = timezone.now()
    with transaction.atomic():
        presence = presence_services.lock_presence(agent.pk)
        existing = Call.objects.filter(
            provider=event.provider, provider_call_id=event.provider_call_id
        ).first()
        if existing is not None:  # the same request again
            return existing
        if not presence_lc.is_connected(presence.state, presence.last_heartbeat_at, now):
            raise presence_lc.AgentUnavailable()
        presence_lc.check_can_receive_call(presence.state)
        call = Call(
            direction=lc.INBOUND,
            status=lc.RINGING,
            from_e164=from_e164,
            agent=agent,
            initiated_by=actor,
            provider=event.provider,
            provider_call_id=event.provider_call_id,
            started_at=now,
            created_at=now,
        )
        try:
            with transaction.atomic():
                call.save(force_insert=True)
        except IntegrityError as exc:
            raise presence_lc.AgentUnavailable() from exc
        _add_event(
            call,
            lc.EV_RINGING,
            lc.SOURCE_PROVIDER,
            now,
            provider=event.provider,
            provider_event_id=event.provider_event_id,
            occurred_at=event.occurred_at,
        )
        presence_services.begin_call(presence, call, now)
        # Security-relevant administrative action: audited without the phone number.
        record(
            "calls.simulated_incoming_call",
            actor=actor,
            target=call,
            context=context,
            metadata={"agent_id": str(agent.pk), "simulated": True},
        )
    return call


def simulate_remote_event(actor, call_id, event_type: str, *, own_calls_only: bool) -> Call:
    """A simulated remote-party event (customer answers, no answer, hangs up, caller abandons).

    Agents may simulate events on their own calls only; a Super Admin with `run_simulation` on
    any call. Invalid events are refused (409) instead of being recorded as no-ops.
    """
    _require_simulation()
    if event_type not in SIMULATED_REMOTE_EVENTS:
        raise NotFound()
    call = Call.objects.filter(pk=call_id).first()
    if call is None or (own_calls_only and call.agent_id != actor.pk):
        raise NotFound()
    if call.status in lc.FINAL_STATUSES:
        raise lc.CallAlreadyEnded()
    if lc.plan_provider_event(event_type, direction=call.direction, status=call.status) is None:
        raise lc.InvalidCallTransition()
    provider = get_provider()
    call, applied = apply_provider_event(provider.remote_event(call.provider_call_id, event_type))
    if not applied:
        raise lc.InvalidCallTransition()
    return call


# ---------------------------------------------------------------------------------------------
# Sign-out and lost connection
# ---------------------------------------------------------------------------------------------
def end_agent_activity(user_id, reason: str, *, only_if_disconnected: bool = False) -> bool:
    """End the agent's open call (if any) and set them offline. Returns True if anything changed.

    `reason` is `lifecycle.SIGN_OUT` or `lifecycle.CONNECTION_LOST` (the same strings are the
    presence reasons). With `only_if_disconnected`, nothing happens if a heartbeat arrived
    meanwhile (re-checked under the lock).
    """
    now = timezone.now()
    with transaction.atomic():
        presence = AgentPresence.objects.select_for_update().filter(user_id=user_id).first()
        if presence is None or presence.state == presence_lc.OFFLINE:
            return False
        if only_if_disconnected and presence_lc.is_connected(
            presence.state, presence.last_heartbeat_at, now
        ):
            return False
        if presence.current_call_id:
            call = Call.objects.select_for_update().get(pk=presence.current_call_id)
            plan = lc.plan_system_end(reason, direction=call.direction, status=call.status)
            if plan is not None:
                _add_event(call, plan.event_type, lc.SOURCE_SYSTEM, now)
                _apply_plan(call, presence, plan, now, offline_reason=reason)
                _after_commit("hangup", call.provider_call_id)
        if presence.state != presence_lc.OFFLINE:
            presence_services.go_offline(presence, reason, now)
    return True


def expire_disconnected_agents(now: datetime | None = None, *, force: bool = False) -> int:
    """Record agents whose workspace stopped reporting as offline (ending any open call).

    Runs at most every SWEEP_INTERVAL_SECONDS per process (it is triggered by the dashboard and
    workspace refreshes, so no background worker is needed). Each agent is its own transaction.
    """
    if not force and not cache.add(SWEEP_CACHE_KEY, 1, timeout=SWEEP_INTERVAL_SECONDS):
        return 0
    now = now or timezone.now()
    user_ids = list(presence_selectors.disconnected(now).values_list("user_id", flat=True))
    return sum(
        end_agent_activity(user_id, lc.CONNECTION_LOST, only_if_disconnected=True)
        for user_id in user_ids
    )


def on_sessions_ended(user, reason: str) -> None:
    """Receiver of `accounts.signals.sessions_ended`: the agent signed out or lost the session.

    Runs inside the sign-out transaction, in a savepoint: a failure here is logged and must
    never prevent the sign-out itself (the heartbeat sweep then repairs presence).
    """
    if getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
        return  # native Django accounts have no application role and never hold presence (T005)
    try:
        with transaction.atomic():
            end_agent_activity(user.pk, lc.SIGN_OUT)  # no presence row (not an agent) → no-op
    except Exception:  # sign-out must succeed; the heartbeat sweep repairs presence
        logger.exception("Could not end agent activity at sign-out")


# ---------------------------------------------------------------------------------------------
# Workspace refresh (server-backed heartbeat)
# ---------------------------------------------------------------------------------------------
def workspace_refresh(agent) -> datetime:
    """Called on every workspace refresh: closes a disconnected period, then records the
    heartbeat. Returns the server time used."""
    now = timezone.now()
    presence = presence_selectors.presence_of(agent.pk)
    if presence is None:
        AgentPresence.objects.get_or_create(user_id=agent.pk)
    elif not presence_lc.is_connected(presence.state, presence.last_heartbeat_at, now):
        end_agent_activity(agent.pk, lc.CONNECTION_LOST, only_if_disconnected=True)
    presence_services.record_heartbeat(agent.pk, now)
    expire_disconnected_agents(now)
    return now
