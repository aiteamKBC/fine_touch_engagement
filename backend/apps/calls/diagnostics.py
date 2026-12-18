"""Telephony and operations diagnostics (T025 §8; System status, MFA-verified Super Admins).

Reports states, counts and configuration values only: never credentials, secrets, connection
strings, phone numbers or customer data. Cache-based counters (webhook statistics, provider
errors, maintenance runs) are per server process with the default local-memory cache.
"""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Max, Min
from django.utils import timezone

from apps.accounts.selectors import active_users_with_permission
from apps.calls import dispatch, engine, maintenance, realtime, scope
from apps.calls import lifecycle as lc
from apps.calls.config import get_config
from apps.calls.models import Call, Callback, CallEvent
from apps.core.services import check_health
from apps.customer_directory.services import directory_code
from apps.presence import lifecycle as presence_lc
from apps.presence.selectors import presences_for
from apps.recordings import engines
from apps.recordings.models import FAILED, PENDING, Recording
from apps.recordings.storage import get_storage
from apps.telephony import status as telephony_status
from apps.telephony import webhooks
from apps.telephony.registry import get_provider, webhook_secret


def telephony_diagnostics() -> dict:
    now = timezone.now()
    provider = get_provider()
    health = telephony_status.current()
    secret_set = bool(webhook_secret())
    webhooks_active = provider.webhooks_enabled and secret_set
    config = get_config()

    since = now - timedelta(hours=24)
    recent_events = CallEvent.objects.filter(received_at__gte=since)
    event_totals = recent_events.aggregate(
        total=Count("id"),
        from_provider=Count("id", filter=_q(source=lc.SOURCE_PROVIDER)),
        not_applied=Count("id", filter=_q(source=lc.SOURCE_PROVIDER, applied=False)),
        provider_errors=Count("id", filter=_q(event_type=lc.EV_PROVIDER_ERROR)),
        last_provider_event_at=Max("received_at", filter=_q(source=lc.SOURCE_PROVIDER)),
    )

    open_calls = Call.objects.filter(status__in=lc.OPEN_STATUSES)
    queue = open_calls.aggregate(
        queued=Count("id", filter=_q(status=lc.QUEUED)),
        ringing=Count("id", filter=_q(status=lc.RINGING)),
        connected=Count("id", filter=_q(status=lc.IN_PROGRESS)),
        oldest_queued_at=Min("started_at", filter=_q(status=lc.QUEUED)),
    )
    oldest = queue.pop("oldest_queued_at")

    agents = list(active_users_with_permission("calls", "handle_calls").only("id", "full_name"))
    presences = presences_for([a.pk for a in agents])
    agent_rows, by_state, devices = [], {s: 0 for s in presence_lc.STATES}, {}
    for agent in agents:
        p = presences.get(agent.pk)
        state = (
            presence_lc.effective_state(p.state, p.last_heartbeat_at, now)
            if p
            else presence_lc.OFFLINE
        )
        device = p.device_status if p else presence_lc.DEVICE_UNKNOWN
        by_state[state] += 1
        devices[device] = devices.get(device, 0) + 1
        agent_rows.append(
            {
                "id": str(agent.pk),
                "full_name": agent.full_name,
                "state": state,
                "device_status": device,
                "device_checked_at": p.device_checked_at if p else None,
                "last_heartbeat_at": p.last_heartbeat_at if p else None,
            }
        )

    storage = get_storage()
    health_report = check_health()
    return {
        "generated_at": now,
        "telephony": {
            "adapter": provider.code,
            "is_test_adapter": provider.is_simulated,
            "state": health.state,
            "detail": health.detail,
            "checked_at": health.checked_at,
            "available": telephony_status.is_available(health),
            "provider_events": {
                "endpoint_enabled": webhooks_active,
                "adapter_supports_events": provider.webhooks_enabled,
                "secret_configured": secret_set,
                **webhooks.statistics(),
            },
            "provider_errors": engine.provider_error_stats(),
        },
        "events_last_24h": event_totals,
        "queue": {
            **queue,
            "oldest_wait_seconds": None
            if oldest is None
            else max(0, int((now - oldest).total_seconds())),
            "lines_in_use": dispatch.lines_in_use(),
            "open_callbacks": Callback.objects.filter(
                status__in=Callback.ACTIVE_STATUSES, **scope.callback_filter()
            ).count(),
        },
        "agents": {"by_state": by_state, "devices": devices, "rows": agent_rows},
        "realtime": {
            "channel_layer": "configured" if realtime.available() else "not_configured",
            "websocket_path": "/ws/live/",
            "fallback": "polling",
        },
        "worker": {
            "broker_configured": bool(settings.CELERY_BROKER_URL),
            "last_worker_run": maintenance.last_worker_run(),
            "last_run": maintenance.last_run(),
            "interval_seconds": maintenance.INTERVAL_SECONDS,
        },
        "infrastructure": health_report.as_dict(),
        "customer_directory": {"adapter": directory_code()},
        "recordings": {
            "capture_policy": getattr(settings, "RECORDING_POLICY", "off"),
            "storage": storage.code,
            "transcription_engine": engines.transcription_engine().code,
            "summary_engine": engines.summary_engine().code,
            "pending": Recording.objects.filter(status=PENDING).count(),
            "failed": Recording.objects.filter(status=FAILED).count(),
        },
        "configuration": config.as_dict(),
    }


def _q(**kwargs):
    from django.db.models import Q

    return Q(**kwargs)
