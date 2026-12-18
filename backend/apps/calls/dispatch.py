"""Inbound queue and routing (T025 §7.2; owner defaults 2026-12-14).

- Arrival: a new inbound call is `queued` (capacity checked under an advisory lock).
- Order: first in, first out (by arrival time; a re-queued call keeps its place).
- Choice: the longest-idle eligible agent (presence.selectors.routing_candidates), excluding
  agents who already declined this call or let its offer expire.
- Offer: the call rings at the agent (`offered`, presence on_call) and the provider is told to
  connect it after commit. Decline or offer timeout puts it back in the queue.
- Queue timeout ends a waiting call as missed (a callback is created).

Each assignment is its own transaction: the agent's presence row is locked first, then the
oldest queued call is taken with `FOR UPDATE SKIP LOCKED`, so concurrent dispatchers never
offer the same call twice or two calls to one agent (the unique "one open call per agent"
constraint is the final arbiter).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.accounts.selectors import active_users_with_permission
from apps.calls import engine, realtime, scope
from apps.calls import lifecycle as lc
from apps.calls.config import get_config
from apps.calls.models import Call, CallEvent
from apps.core.errors import Conflict
from apps.presence import lifecycle as presence_lc
from apps.presence import selectors as presence_selectors
from apps.presence import services as presence_services
from apps.telephony.ports import ProviderEvent

logger = logging.getLogger(__name__)

# PostgreSQL transaction-level advisory lock serialising capacity checks (arbitrary constant).
CAPACITY_LOCK_KEY = 7_419_200_001
_MAX_ASSIGNMENTS_PER_RUN = 50


class CapacityReached(Conflict):
    code = "capacity_reached"
    default_message = "All lines are in use. Try again when a call has ended."


# ---------------------------------------------------------------------------------------------
# Capacity
# ---------------------------------------------------------------------------------------------
def lock_capacity() -> None:
    """Serialise capacity checks across processes until the transaction ends."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [CAPACITY_LOCK_KEY])


def lines_in_use() -> int:
    """Customer calls holding a line: queued, ringing or connected (consultations excluded)."""
    return (
        Call.objects.filter(status__in=lc.OPEN_STATUSES, **scope.call_filter())
        .exclude(leg=lc.LEG_CONSULT)
        .count()
    )


def queue_length() -> int:
    return Call.objects.filter(status=lc.QUEUED, **scope.call_filter()).count()


def has_capacity(*, in_use: int, max_concurrent: int) -> bool:
    return in_use < max_concurrent


def queue_accepts(*, queued: int, max_length: int) -> bool:
    return queued < max_length


# ---------------------------------------------------------------------------------------------
# Arrival
# ---------------------------------------------------------------------------------------------
def enqueue_inbound(event: ProviderEvent, *, initiated_by=None) -> tuple[Call, bool]:
    """Store a new inbound call from its provider `ringing` event. Returns (call, created).

    The same provider call again returns the existing call. Over capacity or with a full queue
    the call is stored as missed (reason `capacity_exceeded`), so it is never lost and its
    callback is created.
    """
    config = get_config()
    now = timezone.now()
    with transaction.atomic():
        lock_capacity()
        existing = Call.objects.filter(
            provider=event.provider, provider_call_id=event.provider_call_id
        ).first()
        if existing is not None:
            return existing, False
        accepted = has_capacity(
            in_use=lines_in_use(), max_concurrent=config.max_concurrent_calls
        ) and queue_accepts(queued=queue_length(), max_length=config.queue_max_length)
        call = Call(
            direction=lc.INBOUND,
            status=lc.QUEUED,
            from_e164=event.from_e164,
            to_e164=event.to_e164,
            initiated_by=initiated_by,
            provider=event.provider,
            provider_call_id=event.provider_call_id,
            started_at=now,
            queued_at=now,
            created_at=now,
        )
        try:
            with transaction.atomic():
                call.save(force_insert=True)
        except IntegrityError:  # the same provider call arrived concurrently
            return Call.objects.get(
                provider=event.provider, provider_call_id=event.provider_call_id
            ), False
        engine.add_event(
            call,
            lc.EV_RINGING,
            lc.SOURCE_PROVIDER,
            now,
            provider=event.provider,
            provider_event_id=event.provider_event_id,
            occurred_at=event.occurred_at,
        )
        if accepted:
            engine.add_event(call, lc.EV_QUEUED, lc.SOURCE_SYSTEM, now)
            realtime.operations_changed()
            transaction.on_commit(engine._dispatch_soon)
        else:
            engine.add_event(call, lc.EV_CAPACITY_EXCEEDED, lc.SOURCE_SYSTEM, now)
            plan = lc.Plan(lc.EV_CAPACITY_EXCEEDED, lc.MISSED, end_reason=lc.CAPACITY_EXCEEDED)
            engine.apply_plan(call, None, plan, now)
            engine.send_command("hangup", call)
    return call, True


# ---------------------------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------------------------
def pick_agent(candidates: list, excluded: set, eligible) -> object | None:
    """The first (longest-idle) candidate that is eligible and not excluded. Pure."""
    for candidate in candidates:
        if candidate.user_id in excluded:
            continue
        if eligible(candidate):
            return candidate
    return None


def _excluded_agents(call_id) -> set:
    """Agents who declined this call or let its offer expire (they are not offered it again)."""
    return set(
        CallEvent.objects.filter(
            call_id=call_id,
            event_type__in=(lc.EV_DECLINED, lc.EV_REQUEUED),
            actor_id__isnull=False,
        ).values_list("actor_id", flat=True)
    )


def _routable_agent_ids() -> set:
    return set(active_users_with_permission("calls", "handle_calls").values_list("pk", flat=True))


def dispatch(now: datetime | None = None) -> int:
    """Offer queued calls to free agents until no pair remains. Returns the number of offers."""
    offers = 0
    for _ in range(_MAX_ASSIGNMENTS_PER_RUN):
        result = _assign_one(now or timezone.now())
        if result == _NONE:
            break
        offers += result == _OFFERED
    return offers


_OFFERED, _STALE, _NONE = "offered", "stale", "none"


def _assign_one(now: datetime) -> str:
    """One routing step: offer the oldest routable queued call to its best agent."""
    config = get_config()
    queued = list(
        Call.objects.filter(status=lc.QUEUED, **scope.call_filter())
        .order_by("started_at", "id")
        .values_list("pk", flat=True)[:20]
    )
    if not queued:
        return _NONE
    candidates = presence_selectors.routing_candidates(now)
    if not candidates:
        return _NONE
    allowed = _routable_agent_ids()

    def eligible(row) -> bool:
        return row.user_id in allowed and presence_lc.routable(
            state=row.state,
            last_heartbeat_at=row.last_heartbeat_at,
            has_call=row.current_call_id is not None,
            device_status=row.device_status,
            requires_ready_device=config.routing_requires_ready_device,
            wrap_up_until=row.wrap_up_until,
            return_state=row.return_state,
            now=now,
        )

    for call_id in queued:
        candidate = pick_agent(candidates, _excluded_agents(call_id), eligible)
        if candidate is None:
            continue  # FIFO, but a call nobody can take does not block the calls behind it
        if _offer(call_id, candidate.user_id, now, config.routing_requires_ready_device):
            return _OFFERED
        return _STALE  # the snapshot changed under us: start again with fresh data
    return _NONE


def _offer(call_id, agent_id, now: datetime, requires_ready_device: bool) -> bool:
    """Offer one queued call to one agent, re-checking both under their locks."""
    try:
        with transaction.atomic():
            presence = presence_services.lock_presence(agent_id)
            if presence_lc.wrap_up_expired(presence.state, presence.wrap_up_until, now):
                presence_services.end_wrap_up(presence, now, expired=True)
            if not presence_lc.routable(
                state=presence.state,
                last_heartbeat_at=presence.last_heartbeat_at,
                has_call=presence.current_call_id is not None,
                device_status=presence.device_status,
                requires_ready_device=requires_ready_device,
                wrap_up_until=presence.wrap_up_until,
                return_state=presence.return_state,
                now=now,
            ):
                return False
            call = (
                Call.objects.select_for_update(skip_locked=True)
                .filter(pk=call_id, status=lc.QUEUED, **scope.call_filter())
                .first()
            )
            if call is None:
                return False
            call.status = lc.RINGING
            call.agent_id = agent_id
            call.offered_at = now
            call.offer_count += 1
            with transaction.atomic():
                call.save()
            engine.add_event(
                call, lc.EV_OFFERED, lc.SOURCE_SYSTEM, now, payload={"agent_id": str(agent_id)}
            )
            presence_services.begin_call(presence, call, now)
            engine.send_command("connect_agent", call, engine.endpoint_of(agent_id))
            realtime.call_changed(agent_id)
    except IntegrityError:  # the agent got another call concurrently
        return False
    return True


# ---------------------------------------------------------------------------------------------
# Timeouts
# ---------------------------------------------------------------------------------------------
def expire_offers(now: datetime) -> int:
    """Offers not answered in time go back to the queue (consultations end as missed)."""
    limit = now - timedelta(seconds=get_config().offer_timeout_seconds)
    call_ids = list(
        Call.objects.filter(
            status=lc.RINGING, offered_at__lte=limit, **scope.call_filter()
        ).values_list("pk", flat=True)
    )
    expired = 0
    for call_id in call_ids:

        def work(presence, call):
            if call.status != lc.RINGING or call.offered_at is None or call.offered_at > limit:
                return False
            plan = lc.plan_offer_expired(status=call.status, leg=call.leg)
            if plan is None:
                return False
            engine.add_event(call, plan.event_type, lc.SOURCE_SYSTEM, now, actor=call.agent)
            engine.apply_plan(call, presence, plan, now)
            return True

        try:
            expired += bool(engine.run_locked(call_id, work))
        except Exception:
            logger.exception("Could not expire an offer")
    return expired


def expire_queue(now: datetime) -> int:
    """Calls that waited longer than the queue limit end as missed."""
    limit = now - timedelta(seconds=get_config().queue_max_wait_seconds)
    call_ids = list(
        Call.objects.filter(
            status=lc.QUEUED, started_at__lte=limit, **scope.call_filter()
        ).values_list("pk", flat=True)
    )
    expired = 0
    for call_id in call_ids:

        def work(presence, call):
            plan = lc.plan_queue_timeout(status=call.status)
            if plan is None or call.started_at > limit:
                return False
            engine.add_event(call, plan.event_type, lc.SOURCE_SYSTEM, now)
            engine.apply_plan(call, presence, plan, now)
            engine.send_command("hangup", call)
            return True

        try:
            expired += bool(engine.run_locked(call_id, work))
        except Exception:
            logger.exception("Could not expire a queued call")
    return expired


def expire_wrap_ups(now: datetime) -> int:
    """After-call work whose time ran out ends (the agent returns to the earlier state)."""
    user_ids = list(presence_selectors.expired_wrap_ups(now).values_list("user_id", flat=True))
    ended = 0
    for user_id in user_ids:
        with transaction.atomic():
            presence = presence_services.lock_presence(user_id)
            if presence_lc.wrap_up_expired(presence.state, presence.wrap_up_until, now):
                ended += presence_services.end_wrap_up(presence, now, expired=True)
                realtime.presence_changed(user_id)
    return ended
