"""Call transfer between agents (T025 §7.4).

Blind: the transferring agent's leg ends (`completed`, reason `transferred`) and a new `transfer`
leg for the same customer rings at the target agent. If the target declines or does not answer,
the leg joins the queue like any waiting caller.

Attended: the customer is put on hold and a `consult` leg rings at the target. When the target
has answered, the transferring agent completes the transfer: the original leg ends `transferred`
and the consult leg becomes the customer's `transfer` leg. Cancelling, or the target declining
or not answering, ends the consultation; the customer stays with the transferring agent.

Locks: both agents' presence rows in ID order, then the original call, then the consult leg.
Transfers to destinations outside the Engagement Center (numbers, other systems) are not
offered: they depend on the provider and an approved routing decision (B020).
"""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.selectors import active_users_with_permission
from apps.calls import engine, realtime
from apps.calls import lifecycle as lc
from apps.calls.config import get_config
from apps.calls.models import Call
from apps.core.errors import Conflict, DomainError, NotFound
from apps.presence import lifecycle as presence_lc
from apps.presence import selectors as presence_selectors
from apps.presence import services as presence_services
from apps.telephony.ports import TRANSFER_ATTENDED, TRANSFER_BLIND, TRANSFER_MODES


class TransferNotAllowed(Conflict):
    code = "transfer_not_allowed"
    default_message = "This call cannot be transferred now."


class TransferTargetUnavailable(Conflict):
    code = "transfer_target_unavailable"
    default_message = "The selected colleague is not available to take the call."


class NoTransferInProgress(Conflict):
    code = "no_transfer_in_progress"
    default_message = "There is no transfer in progress for this call."


class TransferNotReady(Conflict):
    code = "transfer_not_ready"
    default_message = "Your colleague has not answered yet."


def _open_consult(call: Call) -> Call | None:
    return (
        Call.objects.select_for_update()
        .filter(parent_call=call, leg=lc.LEG_CONSULT, status__in=lc.OPEN_STATUSES)
        .first()
    )


def transfer_targets(agent, now=None) -> list[dict]:
    """Colleagues the agent can transfer to, with whether they can take a call now."""
    now = now or timezone.now()
    config = get_config()
    users = list(
        active_users_with_permission("calls", "handle_calls")
        .exclude(pk=agent.pk)
        .only("id", "full_name")
        .order_by("full_name")
    )
    presences = presence_selectors.presences_for([u.pk for u in users])
    rows = []
    for user in users:
        p = presences.get(user.pk)
        state = (
            presence_lc.effective_state(p.state, p.last_heartbeat_at, now)
            if p
            else presence_lc.OFFLINE
        )
        available = p is not None and presence_lc.routable(
            state=p.state,
            last_heartbeat_at=p.last_heartbeat_at,
            has_call=p.current_call_id is not None,
            device_status=p.device_status,
            requires_ready_device=config.routing_requires_ready_device,
            wrap_up_until=p.wrap_up_until,
            return_state=p.return_state,
            now=now,
        )
        rows.append(
            {
                "id": str(user.pk),
                "full_name": user.full_name,
                "state": state,
                "available": available,
            }
        )
    return rows


def start_transfer(agent, call_id, *, target_agent_id, mode: str) -> Call:
    """Start a blind or attended transfer of one of the agent's own connected calls."""
    if mode not in TRANSFER_MODES:
        raise DomainError(code="invalid_choice", fields={"mode": list(TRANSFER_MODES)})
    if str(target_agent_id) == str(agent.pk):
        raise TransferTargetUnavailable()
    from apps.calls.services import require_telephony  # local: services imports this module

    require_telephony()
    target = (
        active_users_with_permission("calls", "handle_calls").filter(pk=target_agent_id).first()
    )
    if target is None:
        raise NotFound(fields={"target_agent_id": ["Choose an active colleague."]})
    owner = Call.objects.filter(pk=call_id).values_list("agent_id", flat=True).first()
    if owner is None or owner != agent.pk:
        raise NotFound()
    config = get_config()
    now = timezone.now()
    try:
        with transaction.atomic():
            presences = engine.lock_presences([agent.pk, target.pk])
            call = Call.objects.select_for_update().get(pk=call_id)
            if call.agent_id != agent.pk:
                raise NotFound()
            if call.status != lc.IN_PROGRESS or call.leg == lc.LEG_CONSULT:
                raise TransferNotAllowed()
            if _open_consult(call) is not None:
                raise TransferNotAllowed()
            target_presence = presences[target.pk]
            if presence_lc.wrap_up_expired(
                target_presence.state, target_presence.wrap_up_until, now
            ):
                presence_services.end_wrap_up(target_presence, now, expired=True)
            if not presence_lc.routable(
                state=target_presence.state,
                last_heartbeat_at=target_presence.last_heartbeat_at,
                has_call=target_presence.current_call_id is not None,
                device_status=target_presence.device_status,
                requires_ready_device=config.routing_requires_ready_device,
                wrap_up_until=target_presence.wrap_up_until,
                return_state=target_presence.return_state,
                now=now,
            ):
                raise TransferTargetUnavailable()
            payload = {"mode": mode, "target_agent_id": str(target.pk)}
            engine.add_event(
                call, lc.EV_TRANSFER_REQUESTED, lc.SOURCE_AGENT, now, actor=agent, payload=payload
            )
            if mode == TRANSFER_BLIND:
                leg = _new_leg(call, target.pk, lc.LEG_TRANSFER, TRANSFER_BLIND, now)
                presence_services.begin_call(target_presence, leg, now)
                plan = lc.Plan(lc.EV_TRANSFER_COMPLETED, lc.COMPLETED, end_reason=lc.TRANSFERRED)
                engine.add_event(call, plan.event_type, lc.SOURCE_AGENT, now, actor=agent)
                engine.apply_plan(call, presences[agent.pk], plan, now)
                engine.send_command("transfer", call, engine.endpoint_of(target.pk), mode)
            else:
                if not call.on_hold:
                    engine.add_event(call, lc.EV_HELD, lc.SOURCE_AGENT, now, actor=agent)
                    call.on_hold = True
                    call.save(update_fields=["on_hold", "updated_at"])
                    engine.send_command("hold", call)
                leg = _new_leg(call, target.pk, lc.LEG_CONSULT, TRANSFER_ATTENDED, now)
                presence_services.begin_call(target_presence, leg, now)
            realtime.call_changed(target.pk)
            realtime.call_changed(agent.pk)
    except IntegrityError as exc:  # concurrent transfer of the same call, or target got a call
        raise TransferNotAllowed() from exc
    return call


def _new_leg(call: Call, target_id, leg: str, mode: str, now) -> Call:
    consult = leg == lc.LEG_CONSULT
    new = Call(
        direction=lc.OUTBOUND if consult else call.direction,
        status=lc.RINGING,
        from_e164="" if consult else call.from_e164,
        to_e164="" if consult else call.to_e164,
        agent_id=target_id,
        leg=leg,
        parent_call=call,
        transfer_mode=mode,
        provider=call.provider,
        provider_call_id=None,
        started_at=now,
        offered_at=now,
        offer_count=1,
        created_at=now,
    )
    with transaction.atomic():
        new.save(force_insert=True)
    engine.add_event(
        new, lc.EV_OFFERED, lc.SOURCE_SYSTEM, now, payload={"agent_id": str(target_id)}
    )
    return new


def complete_transfer(agent, call_id) -> Call:
    """Attended transfer: hand the customer to the colleague who answered the consultation."""
    owner = Call.objects.filter(pk=call_id).values_list("agent_id", flat=True).first()
    if owner is None or owner != agent.pk:
        raise NotFound()
    consult_agent = (
        Call.objects.filter(parent_call_id=call_id, leg=lc.LEG_CONSULT, status__in=lc.OPEN_STATUSES)
        .values_list("agent_id", flat=True)
        .first()
    )
    if consult_agent is None:
        raise NoTransferInProgress()
    now = timezone.now()
    with transaction.atomic():
        presences = engine.lock_presences([agent.pk, consult_agent])
        call = Call.objects.select_for_update().get(pk=call_id)
        if call.agent_id != agent.pk or call.status != lc.IN_PROGRESS:
            raise TransferNotAllowed()
        consult = _open_consult(call)
        if consult is None or consult.agent_id != consult_agent:
            raise NoTransferInProgress()
        if consult.status != lc.IN_PROGRESS:
            raise TransferNotReady()
        consult.leg = lc.LEG_TRANSFER
        consult.direction = call.direction
        consult.from_e164 = call.from_e164
        consult.to_e164 = call.to_e164
        consult.on_hold = False
        consult.muted = False
        consult.save()
        engine.add_event(consult, lc.EV_TRANSFER_COMPLETED, lc.SOURCE_AGENT, now, actor=agent)
        plan = lc.Plan(lc.EV_TRANSFER_COMPLETED, lc.COMPLETED, end_reason=lc.TRANSFERRED)
        engine.add_event(call, plan.event_type, lc.SOURCE_AGENT, now, actor=agent)
        engine.apply_plan(call, presences[agent.pk], plan, now)
        engine.send_command("transfer", call, engine.endpoint_of(consult_agent), TRANSFER_ATTENDED)
        realtime.call_changed(consult_agent)
    return call


def cancel_transfer(agent, call_id) -> Call:
    """Attended transfer: end the consultation; the customer stays on hold with the agent."""
    owner = Call.objects.filter(pk=call_id).values_list("agent_id", flat=True).first()
    if owner is None or owner != agent.pk:
        raise NotFound()
    consult_agent = (
        Call.objects.filter(parent_call_id=call_id, leg=lc.LEG_CONSULT, status__in=lc.OPEN_STATUSES)
        .values_list("agent_id", flat=True)
        .first()
    )
    if consult_agent is None:
        raise NoTransferInProgress()
    now = timezone.now()
    with transaction.atomic():
        presences = engine.lock_presences([agent.pk, consult_agent])
        call = Call.objects.select_for_update().get(pk=call_id)
        consult = _open_consult(call)
        if call.agent_id != agent.pk or consult is None:
            raise NoTransferInProgress()
        engine.add_event(call, lc.EV_TRANSFER_CANCELLED, lc.SOURCE_AGENT, now, actor=agent)
        _end_consult(consult, presences.get(consult.agent_id), now, actor=agent)
    return call


def _end_consult(consult: Call, presence, now, *, actor=None) -> None:
    status = lc.COMPLETED if consult.status == lc.IN_PROGRESS else lc.CANCELLED
    plan = lc.Plan(lc.EV_TRANSFER_CANCELLED, status, end_reason=lc.TRANSFER_CANCELLED)
    engine.add_event(
        consult, plan.event_type, lc.SOURCE_AGENT if actor else lc.SOURCE_SYSTEM, now, actor=actor
    )
    engine.apply_plan(consult, presence, plan, now)


def cancel_orphan_consults(parent_id=None) -> int:
    """End consultations whose customer call has already ended (customer hung up meanwhile)."""
    qs = Call.objects.filter(leg=lc.LEG_CONSULT, status__in=lc.OPEN_STATUSES).filter(
        parent_call__status__in=lc.FINAL_STATUSES
    )
    if parent_id is not None:
        qs = qs.filter(parent_call_id=parent_id)
    ended = 0
    now = timezone.now()
    for consult_id in qs.values_list("pk", flat=True):

        def work(presence, consult):
            if consult.status not in lc.OPEN_STATUSES:
                return False
            _end_consult(consult, presence, now)
            return True

        ended += bool(engine.run_locked(consult_id, work))
    return ended
