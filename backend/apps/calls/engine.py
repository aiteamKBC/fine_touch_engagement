"""Shared building blocks of the call use cases (T020 rules; T025).

Used by `services`, `dispatch`, `transfers` and `callbacks`; never by other modules.

- `locked_call`: lock the call's agent presence row first, then the call row (R5). A call can
  change agent while it is being locked (routing, re-queue); the attempt is then rolled back
  and retried, so locks are never taken in the wrong order.
- `apply_plan`: the single place where a lifecycle plan changes a call, its agent's presence
  (on call, after-call work, re-queue) and the call's callback.
- `send_command`: provider commands after commit. A failure never undoes the committed change;
  it is recorded as a `provider_error` event and counted for diagnostics.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.calls import lifecycle as lc
from apps.calls import realtime
from apps.calls.config import get_config
from apps.calls.models import Call, Callback, CallEvent
from apps.core.errors import Conflict, NotFound
from apps.presence import lifecycle as presence_lc
from apps.presence import services as presence_services
from apps.presence.models import AgentPresence
from apps.telephony import status as telephony_status
from apps.telephony.ports import AgentEndpoint, ProviderError
from apps.telephony.registry import get_provider

logger = logging.getLogger(__name__)

_LOCK_ATTEMPTS = 3
PROVIDER_ERROR_COUNT_KEY = "calls:provider-errors"
PROVIDER_LAST_ERROR_KEY = "calls:provider-last-error"


class CallChanged(Conflict):
    code = "call_changed"
    default_message = "The call changed while it was being updated. Please try again."


class _Retry(Exception):
    pass


def add_event(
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
    payload: dict | None = None,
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
        payload=payload or {},
    )


def run_locked[T](call_id, work: Callable[[AgentPresence | None, Call], T]) -> T:
    """Run `work(presence, call)` in one transaction with the agent's presence and the call
    locked in the approved order. `presence` is None for a call without an agent (queued)."""
    for _ in range(_LOCK_ATTEMPTS):
        agent_id = Call.objects.filter(pk=call_id).values_list("agent_id", flat=True).first()
        if agent_id is None and not Call.objects.filter(pk=call_id).exists():
            raise NotFound()
        try:
            with transaction.atomic():
                presence = presence_services.lock_presence(agent_id) if agent_id else None
                call = Call.objects.select_for_update().get(pk=call_id)
                if call.agent_id != agent_id:
                    raise _Retry()
                return work(presence, call)
        except _Retry:
            continue
    raise CallChanged()


def lock_presences(user_ids) -> dict:
    """Several agents' presence rows, locked in a fixed order (by ID) to avoid deadlocks."""
    return {uid: presence_services.lock_presence(uid) for uid in sorted(set(user_ids), key=str)}


# ---------------------------------------------------------------------------------------------
# Applying a plan
# ---------------------------------------------------------------------------------------------
def apply_plan(
    call: Call,
    presence: AgentPresence | None,
    plan: lc.Plan,
    now: datetime,
    *,
    offline_reason: str | None = None,
) -> None:
    """Apply a lifecycle plan to a locked call and its locked agent presence."""
    agent_id = call.agent_id
    if plan.requeue:
        call.status = lc.QUEUED
        call.agent = None
        call.offered_at = None
        call.queued_at = now
        call.on_hold = False
        call.muted = False
        call.save()
        if presence is not None:
            presence_services.finish_call(presence, call, now, offline_reason=offline_reason)
        realtime.call_changed(agent_id)
        transaction.on_commit(_dispatch_soon)
        return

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
        if presence is not None:
            config = get_config()
            wrap = call.leg != lc.LEG_CONSULT and presence_lc.wrap_up_target(
                answered=call.answered_at is not None,
                wrap_up_seconds=config.wrap_up_seconds,
                after_unanswered=config.wrap_up_after_unanswered,
            )
            presence_services.finish_call(
                presence,
                call,
                now,
                offline_reason=offline_reason,
                wrap_up_seconds=config.wrap_up_seconds if wrap and not offline_reason else 0,
            )
        _after_call_ended(call, now)
        transaction.on_commit(_dispatch_soon)
    realtime.call_changed(agent_id)


def _dispatch_soon() -> None:
    """An agent may have become free, or a call may need one: route after commit."""
    from apps.calls import dispatch  # local import: dispatch builds on this module

    try:
        dispatch.dispatch()
    except Exception:  # routing is retried by maintenance; never fail the committed request
        logger.exception("Dispatch after commit failed")


def _after_call_ended(call: Call, now: datetime) -> None:
    config = get_config()
    if call.callback_id:
        callback = Callback.objects.select_for_update().get(pk=call.callback_id)
        if callback.status == Callback.RESERVED and callback.reserved_by_id == call.agent_id:
            if call.answered_at is not None:
                callback.status = Callback.COMPLETED
                callback.closed_at = now
                callback.closed_by_id = call.agent_id
            else:
                callback.status = Callback.OPEN
            callback.reserved_by = None
            callback.reserved_until = None
            callback.save()
    if (
        config.callback_auto_create
        and call.leg in (lc.LEG_CUSTOMER, lc.LEG_TRANSFER)
        and lc.is_presented(call.direction, call.leg)
        and call.end_reason in lc.MISSED_CUSTOMER_REASONS
        and call.remote_number
    ):
        register_missed_call(call, now)
    # An attended consultation for this call can no longer complete.
    if (
        call.leg in (lc.LEG_CUSTOMER, lc.LEG_TRANSFER)
        and Call.objects.filter(
            parent_call=call, leg=lc.LEG_CONSULT, status__in=lc.OPEN_STATUSES
        ).exists()
    ):
        call_id = call.pk
        transaction.on_commit(lambda: _cancel_orphan_consults(call_id))
    realtime.operations_changed()


def register_missed_call(call: Call, now: datetime) -> Callback:
    """One active callback per number and kind: a new missed call creates it or counts on it.
    A test call never counts on the callback of a real customer, nor the reverse (O-02)."""
    number = call.remote_number
    existing = (
        Callback.objects.select_for_update()
        .filter(number_e164=number, is_test=call.is_test, status__in=Callback.ACTIVE_STATUSES)
        .first()
    )
    if existing is not None:
        existing.missed_count += 1
        existing.save(update_fields=["missed_count", "updated_at"])
        return existing
    callback = Callback(
        number_e164=number,
        source_call=call,
        is_test=call.is_test,
        created_at=now,
    )
    try:
        with transaction.atomic():
            callback.save(force_insert=True)
    except IntegrityError:  # a concurrent missed call from the same number won
        existing = Callback.objects.select_for_update().get(
            number_e164=number, is_test=call.is_test, status__in=Callback.ACTIVE_STATUSES
        )
        existing.missed_count += 1
        existing.save(update_fields=["missed_count", "updated_at"])
        return existing
    return callback


def _cancel_orphan_consults(parent_id) -> None:
    from apps.calls import transfers

    try:
        transfers.cancel_orphan_consults(parent_id)
    except Exception:  # maintenance repeats this
        logger.exception("Could not cancel an orphan consultation")


# ---------------------------------------------------------------------------------------------
# Provider commands (after commit)
# ---------------------------------------------------------------------------------------------
def channel_id(call: Call) -> str | None:
    """The provider's identifier of the customer channel this call record controls.

    A transfer leg is a new Engagement Center record for the same customer channel, so its
    commands go to the original call's provider identifier. Consultations have none.
    """
    current = call
    for _ in range(10):
        if current.provider_call_id:
            return current.provider_call_id
        if current.leg != lc.LEG_TRANSFER or current.parent_call_id is None:
            return None
        current = Call.objects.only("provider_call_id", "leg", "parent_call_id").get(
            pk=current.parent_call_id
        )
    return None


def send_command(command: str, call: Call, *args) -> None:
    """Send a provider command once the current transaction commits."""
    provider_call_id = channel_id(call)
    if not provider_call_id:
        return
    call_id = call.pk
    transaction.on_commit(lambda: _run_command(command, call_id, provider_call_id, args))


def endpoint_of(agent_id) -> AgentEndpoint:
    return AgentEndpoint(agent_id=str(agent_id))


def _run_command(command: str, call_id, provider_call_id: str, args: tuple) -> None:
    provider = get_provider()
    try:
        getattr(provider, command)(provider_call_id, *args)
    except ProviderError as exc:
        logger.warning("Provider command %s failed: %s", command, exc.code)
        record_provider_error(call_id, command, exc.code)


# A failed hold/resume/mute/unmute is undone, so the workspace never shows a state the
# provider did not reach: command -> (flag, value to restore, event recorded for the undo).
_UNDO_FLAG = {
    "hold": ("on_hold", False, lc.EV_RESUMED),
    "resume": ("on_hold", True, lc.EV_HELD),
    "mute": ("muted", False, lc.EV_UNMUTED),
    "unmute": ("muted", True, lc.EV_MUTED),
}


def record_provider_error(call_id, command: str, code: str) -> None:
    """Store the failure on the call (best effort) and count it for diagnostics.

    The call record is corrected so it never claims what the provider did not do:
    - a failed originate or answer fails the call (`provider_failure`);
    - a failed offer returns the call to the queue;
    - a failed hold, resume, mute or unmute is undone.
    A connectivity failure also marks the telephone service unreachable (status module).
    """
    now = timezone.now()
    _count_provider_error(command, code, now)
    telephony_status.mark_unreachable(code)
    try:

        def work(presence, call):
            add_event(
                call,
                lc.EV_PROVIDER_ERROR,
                lc.SOURCE_SYSTEM,
                now,
                applied=False,
                payload={"command": command, "code": code},
            )
            plan = None
            if (command == "originate" and call.status == lc.RINGING) or (
                command == "answer" and call.status == lc.IN_PROGRESS
            ):
                plan = lc.plan_provider_event(
                    lc.EV_FAILED, direction=call.direction, status=call.status, leg=call.leg
                )
            elif command in _UNDO_FLAG and call.status == lc.IN_PROGRESS:
                flag, value, event_type = _UNDO_FLAG[command]
                if getattr(call, flag) != value:
                    setattr(call, flag, value)
                    call.save(update_fields=[flag, "updated_at"])
                    add_event(call, event_type, lc.SOURCE_SYSTEM, now, payload={"undo": command})
            elif command == "connect_agent" and call.status == lc.RINGING:
                plan = lc.plan_offer_expired(status=call.status, leg=call.leg)
            if plan is not None:
                add_event(call, plan.event_type, lc.SOURCE_SYSTEM, now)
                apply_plan(call, presence, plan, now)

        run_locked(call_id, work)
    except Exception:
        logger.exception("Could not record a provider error")


def _count_provider_error(command: str, code: str, now: datetime) -> None:
    if not cache.add(PROVIDER_ERROR_COUNT_KEY, 1, timeout=None):
        try:
            cache.incr(PROVIDER_ERROR_COUNT_KEY)
        except ValueError:
            cache.set(PROVIDER_ERROR_COUNT_KEY, 1, timeout=None)
    cache.set(
        PROVIDER_LAST_ERROR_KEY,
        {"command": command, "code": code, "at": now.isoformat()},
        timeout=None,
    )


def provider_error_stats() -> dict:
    return {
        "count": cache.get(PROVIDER_ERROR_COUNT_KEY, 0),
        "last": cache.get(PROVIDER_LAST_ERROR_KEY),
    }
