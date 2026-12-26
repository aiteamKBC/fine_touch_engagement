"""Call and presence use cases (T020 workflows 3.5–3.7; T021; T025).

Rules applied by every function here:
- One use case = one `transaction.atomic()` block (R1).
- Lock order: agent presence row(s) first (several in ID order), then the call row, then its
  callback (R5). `engine.run_locked` retries when a call changes agent while being locked.
- Unique constraints are the final arbiter of duplicates (R6): one open call per agent, one open
  transfer per call, (provider, provider_call_id), (provider, provider_event_id),
  (agent, request_key), one active callback per number.
- Provider commands run only after commit (R2/R3) through `engine.send_command`.
- Presence changes caused by a call happen in the same transaction as the call change.
- Call outcomes (B036 / T023 / B038) lock only the call row, then the customer directory
  serialises per phone number; they never change the call itself.
"""

from __future__ import annotations

import logging
from datetime import datetime

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.services import record
from apps.calls import callbacks as callback_services
from apps.calls import dispatch, dispositions, engine, realtime
from apps.calls import lifecycle as lc
from apps.calls.config import get_config
from apps.calls.models import Call, CallEvent, CallOutcome
from apps.calls.phone import normalize_number
from apps.core.errors import Conflict, DomainError, NotFound
from apps.core.request_context import RequestContext
from apps.customer_directory import services as directory
from apps.leads import selectors as leads_selectors
from apps.leads import services as leads_services
from apps.presence import lifecycle as presence_lc
from apps.presence import selectors as presence_selectors
from apps.presence import services as presence_services
from apps.presence.models import AgentPresence
from apps.telephony import status as telephony_status
from apps.telephony.ports import (
    EVENT_ABANDONED,
    EVENT_ANSWERED,
    EVENT_BUSY,
    EVENT_FAILED,
    EVENT_HANGUP,
    EVENT_NO_ANSWER,
    EVENT_RECORDING_AVAILABLE,
    EVENT_RINGING,
    ProviderEvent,
)
from apps.telephony.registry import get_provider, simulation_enabled
from apps.telephony.unconfigured import PROVIDER_CODE as NOT_CONFIGURED

logger = logging.getLogger(__name__)

HANDLE_CALLS = ("calls", "handle_calls")
SWEEP_CACHE_KEY = "calls:disconnected-agent-sweep"
SWEEP_INTERVAL_SECONDS = 15
SIMULATED_REMOTE_EVENTS = (
    EVENT_ANSWERED,
    EVENT_NO_ANSWER,
    EVENT_BUSY,
    EVENT_HANGUP,
    EVENT_ABANDONED,
    EVENT_FAILED,
)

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
    """Test-call endpoints do not exist unless the test adapter is active."""


class TelephonyNotConfigured(DomainError):
    status_code = 503
    code = "telephony_not_configured"
    default_message = "Telephone calls are not available: no telephony provider is configured."


class TelephonyUnavailable(DomainError):
    status_code = 503
    code = "telephony_unavailable"
    default_message = "The telephone service cannot be reached at the moment. Try again shortly."


class NoContactNumber(DomainError):
    code = "number_required"
    default_message = "There is no number to call for this follow-up."


def _require_simulation() -> None:
    if not simulation_enabled():
        raise SimulationDisabled()


def _require_telephony():
    """Refuse an operation that needs the telephone service when it is not configured or cannot
    be reached, so it is never shown as done when it was not (owner decision 2026-12-14)."""
    provider = get_provider()
    if provider.code == NOT_CONFIGURED:
        raise TelephonyNotConfigured()
    if not telephony_status.is_available(telephony_status.current()):
        raise TelephonyUnavailable()
    return provider


require_telephony = _require_telephony  # used by the transfer use cases


# Actions that only release or refuse a call stay possible without the provider, so an agent is
# never stuck; the others need the telephone service.
_ACTIONS_WITHOUT_PROVIDER = frozenset({lc.DECLINE, lc.HANGUP})


# ---------------------------------------------------------------------------------------------
# Agent: availability, after-call work, devices
# ---------------------------------------------------------------------------------------------
def set_availability(agent, state: str) -> AgentPresence:
    """The agent changes their own availability (API passes request.user only)."""
    presence = presence_services.change_own_availability(agent, state)
    realtime.presence_changed(agent.pk)
    if presence.state == presence_lc.AVAILABLE:
        engine._dispatch_soon()
    return presence


def finish_wrap_up(agent) -> AgentPresence:
    """The agent is ready: after-call work ends now."""
    now = timezone.now()
    with transaction.atomic():
        presence = presence_services.lock_presence(agent.pk)
        if not presence_services.end_wrap_up(presence, now, expired=False):
            raise presence_lc.NotInWrapUp()
        realtime.presence_changed(agent.pk)
    engine._dispatch_soon()
    return presence


def report_device_status(agent, status: str) -> AgentPresence:
    presence = presence_services.report_device_status(agent.pk, status, timezone.now())
    realtime.presence_changed(agent.pk)
    return presence


# ---------------------------------------------------------------------------------------------
# Agent: outbound calls and call controls
# ---------------------------------------------------------------------------------------------
def place_call(
    agent,
    number: str = "",
    *,
    request_key=None,
    callback_id=None,
    follow_up_id=None,
) -> Call:
    """Start an outbound call from the agent's workspace (preview dialling: always explicit).

    For a callback or follow-up the number comes from the record, never from the client.
    A retried request with the same `request_key` returns the call it already created.
    """
    provider = _require_telephony()
    # A typed number is validated before any database work; record numbers are already E.164.
    to_e164 = normalize_number(number) if callback_id is None and follow_up_id is None else ""
    follow_up = None
    if follow_up_id is not None:
        follow_up = leads_selectors.own_opportunity(follow_up_id, agent.pk)
        if follow_up is None:
            raise NotFound()
        if not follow_up.contact_e164:
            raise NoContactNumber()
        to_e164 = follow_up.contact_e164
    now = timezone.now()
    config = get_config()
    with transaction.atomic():
        presence = presence_services.lock_presence(agent.pk)
        if request_key:
            existing = Call.objects.filter(agent=agent, request_key=request_key).first()
            if existing is not None:
                return existing
        if presence.state == presence_lc.ON_CALL:
            raise CallInProgress()
        presence_lc.check_can_place_call(presence.state)
        callback = None
        if callback_id is not None:
            callback = callback_services.lock_for_attempt(agent, callback_id, now)
            to_e164 = callback.number_e164
        dispatch.lock_capacity()
        if not dispatch.has_capacity(
            in_use=dispatch.lines_in_use(), max_concurrent=config.max_concurrent_calls
        ):
            raise dispatch.CapacityReached()
        call = Call(
            direction=lc.OUTBOUND,
            status=lc.RINGING,
            to_e164=to_e164,
            agent=agent,
            provider=provider.code,
            request_key=request_key,
            callback=callback,
            follow_up=follow_up,
            started_at=now,
            created_at=now,
        )
        call.provider_call_id = provider.new_call_id(str(call.pk))
        try:
            with transaction.atomic():
                call.save(force_insert=True)
        except IntegrityError as exc:  # concurrent second call for this agent
            raise CallInProgress() from exc
        engine.add_event(call, lc.EV_INITIATED, lc.SOURCE_AGENT, now, actor=agent)
        presence.last_heartbeat_at = now
        presence_services.begin_call(presence, call, now)
        engine.send_command("originate", call, to_e164, engine.endpoint_of(agent.pk))
        realtime.call_changed(agent.pk)
    return call


def _own(call_id, agent) -> None:
    """Ownership before locking: another agent's call is reported as not found."""
    owner = Call.objects.filter(pk=call_id).values_list("agent_id", flat=True).first()
    if owner is None or owner != agent.pk:
        raise NotFound()


def agent_action(agent, call_id, action: str) -> Call:
    """Answer, decline, hold, resume, mute, unmute or hang up one of the agent's own calls."""
    if action not in lc.AGENT_ACTIONS:
        raise NotFound()
    _own(call_id, agent)
    if action not in _ACTIONS_WITHOUT_PROVIDER:
        _require_telephony()
    now = timezone.now()

    def work(presence, call):
        if call.agent_id != agent.pk:
            raise NotFound()
        plan = lc.plan_agent_action(
            action,
            direction=call.direction,
            status=call.status,
            on_hold=call.on_hold,
            muted=call.muted,
            leg=call.leg,
        )
        if plan.noop:
            return call
        # The actor is recorded so routing never offers a declined call to the same agent.
        engine.add_event(call, plan.event_type, lc.SOURCE_AGENT, now, actor=agent)
        engine.apply_plan(call, presence, plan, now)
        engine.send_command(_COMMANDS[action], call)
        return call

    return engine.run_locked(call_id, work)


def send_dtmf(agent, call_id, digits: str) -> Call:
    """Keypad tones on the agent's connected call. Only the number of digits is stored."""
    _own(call_id, agent)
    _require_telephony()
    now = timezone.now()

    def work(presence, call):
        if call.agent_id != agent.pk:
            raise NotFound()
        value = lc.check_dtmf(digits, status=call.status, on_hold=call.on_hold, leg=call.leg)
        engine.add_event(
            call, lc.EV_DTMF, lc.SOURCE_AGENT, now, actor=agent, payload={"count": len(value)}
        )
        engine.send_command("send_dtmf", call, value)
        return call

    return engine.run_locked(call_id, work)


# ---------------------------------------------------------------------------------------------
# Provider events (idempotent ingestion, T020 workflow 3.7)
# ---------------------------------------------------------------------------------------------
def _active_leg_id(call_id) -> object:
    """Follow blind/attended transfers: provider events for the customer channel apply to the
    leg that currently carries the customer."""
    current = call_id
    for _ in range(10):
        child = (
            Call.objects.filter(parent_call_id=current, leg=lc.LEG_TRANSFER)
            .order_by("-started_at")
            .values_list("pk", flat=True)
            .first()
        )
        if child is None:
            return current
        current = child
    return current


def ingest_provider_event(event: ProviderEvent) -> tuple[Call, bool]:
    """Entry point for every provider event (webhook adapter or test adapter).

    A `ringing` event for an unknown provider call is a new inbound call: it is queued and
    routed. Other events apply to the call (or its current transfer leg). Returns
    (call, applied).
    """
    known = (
        Call.objects.filter(provider=event.provider, provider_call_id=event.provider_call_id)
        .values_list("pk", flat=True)
        .first()
    )
    if known is None:
        if event.event_type == EVENT_RINGING and event.from_e164:
            event = ProviderEvent(
                provider=event.provider,
                provider_call_id=event.provider_call_id,
                provider_event_id=event.provider_event_id,
                event_type=event.event_type,
                occurred_at=event.occurred_at,
                from_e164=normalize_number(event.from_e164),
                to_e164=normalize_number(event.to_e164) if event.to_e164 else "",
                payload=event.payload,
            )
            return dispatch.enqueue_inbound(event)
        raise NotFound()
    return apply_provider_event(event, call_id=_active_leg_id(known))


def apply_provider_event(event: ProviderEvent, *, call_id=None) -> tuple[Call, bool]:
    """Store a provider event once and apply it if the lifecycle allows.

    Returns (call, applied). A duplicate event (same provider and event id) changes nothing and
    returns applied=False; so does a late or out-of-order event, which is still recorded.
    """
    if call_id is None:
        call_id = (
            Call.objects.filter(provider=event.provider, provider_call_id=event.provider_call_id)
            .values_list("pk", flat=True)
            .first()
        )
        if call_id is None:
            raise NotFound()
    now = timezone.now()

    def work(presence, call):
        if CallEvent.objects.filter(
            provider=event.provider, provider_event_id=event.provider_event_id
        ).exists():
            return call, False
        if event.event_type == EVENT_RECORDING_AVAILABLE:
            plan = None
        else:
            plan = lc.plan_provider_event(
                event.event_type, direction=call.direction, status=call.status, leg=call.leg
            )
        try:
            with transaction.atomic():
                engine.add_event(
                    call,
                    event.event_type,
                    lc.SOURCE_PROVIDER,
                    now,
                    provider=event.provider,
                    provider_event_id=event.provider_event_id,
                    occurred_at=event.occurred_at,
                    applied=plan is not None or event.event_type == EVENT_RECORDING_AVAILABLE,
                    payload=_safe_payload(event.payload),
                )
        except IntegrityError:  # a concurrent duplicate won the race
            return call, False
        if event.event_type == EVENT_RECORDING_AVAILABLE:
            from apps.recordings import services as recordings

            recordings.register_provider_recording(call, event.payload, now)
            return call, True
        if plan is None:
            return call, False
        engine.apply_plan(call, presence, plan, now)
        return call, True

    return engine.run_locked(call_id, work)


_SAFE_PAYLOAD_KEYS = ("recording_id", "duration_seconds", "content_type", "reason", "code")


def _safe_payload(payload: dict) -> dict:
    """Keep only known, non-sensitive keys of a provider payload (never tokens or URLs)."""
    return {key: payload[key] for key in _SAFE_PAYLOAD_KEYS if key in (payload or {})}


# ---------------------------------------------------------------------------------------------
# Test adapter (acceptance testing without a telephone network; never in analytics)
# ---------------------------------------------------------------------------------------------
def simulate_incoming_call(actor, *, number: str, request_key, context: RequestContext) -> Call:
    """A test inbound call: it arrives exactly like a provider call (queue, routing)."""
    _require_simulation()
    from_e164 = normalize_number(number)
    provider = get_provider()
    event = provider.incoming_call(from_e164=from_e164, request_key=str(request_key))
    call, created = dispatch.enqueue_inbound(event, initiated_by=actor)
    if created:
        # Security-relevant administrative action: audited without the phone number.
        record(
            "calls.simulated_incoming_call",
            actor=actor,
            target=call,
            context=context,
            metadata={"simulated": True},
        )
    return Call.objects.get(pk=call.pk)


def simulate_remote_event(actor, call_id, event_type: str, *, own_calls_only: bool) -> Call:
    """A test remote-party event (customer answers, is busy, hangs up, caller abandons, …).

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
    if (
        lc.plan_provider_event(
            event_type, direction=call.direction, status=call.status, leg=call.leg
        )
        is None
    ):
        raise lc.InvalidCallTransition()
    channel = engine.channel_id(call)
    if channel is None:
        raise lc.InvalidCallTransition()
    provider = get_provider()
    call, applied = ingest_provider_event(provider.remote_event(channel, event_type))
    if not applied:
        raise lc.InvalidCallTransition()
    return call


# ---------------------------------------------------------------------------------------------
# Sign-out and lost connection
# ---------------------------------------------------------------------------------------------
def end_agent_activity(user_id, reason: str, *, only_if_disconnected: bool = False) -> bool:
    """End or re-queue the agent's open call (if any) and set them offline. Returns True if
    anything changed.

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
            plan = lc.plan_system_end(
                reason, direction=call.direction, status=call.status, leg=call.leg
            )
            if plan is not None:
                engine.add_event(call, plan.event_type, lc.SOURCE_SYSTEM, now, actor=call.agent)
                command = "reject" if plan.requeue else "hangup"
                engine.apply_plan(call, presence, plan, now, offline_reason=reason)
                engine.send_command(command, call)
        if presence.state != presence_lc.OFFLINE:
            presence_services.go_offline(presence, reason, now)
        realtime.presence_changed(user_id)
    return True


def expire_disconnected_agents(now: datetime | None = None, *, force: bool = False) -> int:
    """Record agents whose workspace stopped reporting as offline (ending any open call).

    Without `force` it runs at most every SWEEP_INTERVAL_SECONDS per process; the complete
    maintenance cycle (calls.maintenance) calls it with `force`.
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
    """Called on every workspace refresh: closes a disconnected period, records the heartbeat
    and runs the (throttled) maintenance cycle. Returns the server time used."""
    from apps.calls import maintenance

    now = timezone.now()
    presence = presence_selectors.presence_of(agent.pk)
    if presence is None:
        AgentPresence.objects.get_or_create(user_id=agent.pk)
    elif not presence_lc.is_connected(presence.state, presence.last_heartbeat_at, now):
        end_agent_activity(agent.pk, lc.CONNECTION_LOST, only_if_disconnected=True)
    presence_services.record_heartbeat(agent.pk, now)
    maintenance.run_if_due(source=maintenance.SOURCE_REQUEST)
    return now


# ---------------------------------------------------------------------------------------------
# Call outcomes and lead capture (B036 / T023; directory boundary B038)
# ---------------------------------------------------------------------------------------------
def record_call_outcome(
    agent,
    call_id,
    *,
    outcome: str,
    full_name: str = "",
    preferred_language: str = "",
    interest_summary: str = "",
    follow_up_due_at: datetime | None = None,
    note: str = "",
    context: RequestContext | None = None,
) -> tuple[CallOutcome, bool]:
    """The agent records the business outcome of one of their own calls.

    Returns (outcome, created). Repeating the same outcome returns the recorded one
    (created=False); a different outcome is refused. Everything happens in one transaction:
    directory registration, the lifecycle step, the opportunity (or the follow-up update) and
    the outcome are saved together or not at all. The call record itself is never changed.
    With `wrap_up_ends_on_outcome`, the agent's after-call work for this call then ends.
    """
    plan = dispositions.plan_outcome(
        outcome,
        full_name=full_name,
        interest_summary=interest_summary,
        follow_up_due_at=follow_up_due_at,
        note=note,
    )
    _own(call_id, agent)
    now = timezone.now()
    with transaction.atomic():
        call = Call.objects.select_for_update().get(pk=call_id)
        if call.agent_id != agent.pk:
            raise NotFound()
        existing = CallOutcome.objects.filter(call=call).first()
        if existing is not None:
            if existing.outcome == outcome:
                return existing, False
            raise dispositions.OutcomeAlreadyRecorded()
        if follow_up_due_at is not None:
            # Checked after the repeat check: retrying a recorded outcome never fails on time.
            follow_up_due_at = leads_services.validate_follow_up_due(follow_up_due_at, now=now)
        dispositions.check_call(
            plan, status=call.status, remote_number=call.remote_number, leg=call.leg
        )
        test_call = call.is_test
        reference, local_id, created, registration = "", None, False, ""
        identity_name = ""
        if plan.saves_customer:
            result = directory.register_lead(
                phone=call.remote_number,
                full_name=full_name,
                preferred_language=preferred_language,
                idempotency_key=f"call:{call.pk}:lead",
                source_reference=f"call:{call.pk}",
                test_call=test_call,
                actor=agent,
                context=context,
            )
            registration = result.state
            if result.lead is not None:
                reference = result.lead.reference
                local_id = result.lead.local_customer_id
                created = result.lead.created
        elif plan.links_existing:
            found = directory.identify_caller(call.remote_number, test_call=test_call)
            if found.identity is not None:
                reference = found.identity.reference
                local_id = found.identity.local_customer_id
                identity_name = found.identity.display_name

        if plan.advance_to and reference:
            directory.qualify(
                reference,
                stage=plan.advance_to,
                reason=plan.lifecycle_reason,
                actor=agent,
                context=context,
            )
        if call.follow_up_id and plan.saves_customer:
            leads_services.update_follow_up_from_call(
                call.follow_up_id, follow_up_due_at=follow_up_due_at, now=now
            )
        elif plan.opportunity_kind:
            leads_services.open_opportunity(
                kind=plan.opportunity_kind,
                source_channel=dispositions.source_channel(call.direction),
                owner=agent,
                created_by=agent,
                registration=registration,
                customer_reference=reference,
                customer_id=local_id,
                contact_e164=call.remote_number,
                contact_name=full_name or identity_name,
                is_test=test_call,
                interest_summary=interest_summary,
                origin_call=call,
                follow_up_due_at=follow_up_due_at,
                context=context,
            )
        result = CallOutcome.objects.create(
            call=call,
            outcome=outcome,
            customer_id=local_id,
            customer_reference=reference,
            registration=registration if plan.saves_customer else "",
            customer_created=created,
            note=(note or "").strip(),
            recorded_by=agent,
            recorded_at=now,
        )
    if get_config().wrap_up_ends_on_outcome:
        _end_wrap_up_for(agent, call_id, now)
    return result, True


def _end_wrap_up_for(agent, call_id, now: datetime) -> None:
    """End after-call work if it belongs to the call whose outcome was just saved."""
    with transaction.atomic():
        presence = presence_services.lock_presence(agent.pk)
        if presence.state == presence_lc.WRAP_UP and presence.wrap_up_call_id == call_id:
            presence_services.end_wrap_up(presence, now, expired=False)
            realtime.presence_changed(agent.pk)
            transaction.on_commit(engine._dispatch_soon)
