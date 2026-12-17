"""Call-centre maintenance cycle (T025 §7.5).

One cycle, in order:
1. agents whose workspace stopped reporting → offline (their call ends or is re-queued);
2. after-call work whose time ran out ends;
3. offers not answered in time → back to the queue;
4. calls waiting longer than the queue limit → missed (callback created);
5. consultations whose customer call already ended → ended;
6. expired callback reservations → open again;
7. routing (offer queued calls to free agents).

Runners (each step is idempotent, so overlapping runners are harmless):
- the Celery beat task `calls.run_maintenance` every 5 s (Linux server with cloud Redis);
- `manage.py run_call_center_maintenance` (a supervised process on the Linux server);
- request fallback: workspace and overview refreshes run it at most every 5 s per process.
The last run (time, source, counts) is kept in the cache for the diagnostics page.
"""

from __future__ import annotations

import logging
from datetime import datetime

from django.core.cache import cache
from django.utils import timezone

from apps.calls import callbacks, dispatch, transfers
from apps.calls import services as call_services
from apps.telephony import status as telephony_status

logger = logging.getLogger(__name__)

SOURCE_REQUEST = "request"
SOURCE_WORKER = "worker"
SOURCE_COMMAND = "command"
INTERVAL_SECONDS = 5
_THROTTLE_KEY = "calls:maintenance:throttle"
LAST_RUN_KEY = "calls:maintenance:last-run"
LAST_WORKER_RUN_KEY = "calls:maintenance:last-worker-run"


def run(now: datetime | None = None, *, source: str = SOURCE_REQUEST) -> dict:
    now = now or timezone.now()
    steps = (
        ("telephony_health", _refresh_telephony_health),
        ("disconnected_agents", lambda: call_services.expire_disconnected_agents(now, force=True)),
        ("wrap_ups_ended", lambda: dispatch.expire_wrap_ups(now)),
        ("offers_expired", lambda: dispatch.expire_offers(now)),
        ("queue_timeouts", lambda: dispatch.expire_queue(now)),
        ("orphan_consults", lambda: transfers.cancel_orphan_consults()),
        ("callback_reservations", lambda: callbacks.expire_reservations(now)),
        ("offers_made", lambda: dispatch.dispatch(now)),
    )
    counts: dict = {}
    errors = 0
    for name, step in steps:
        try:
            counts[name] = step()
        except Exception:  # one failing step must not stop the others
            logger.exception("Maintenance step %s failed", name)
            counts[name] = None
            errors += 1
    summary = {"at": now.isoformat(), "source": source, "counts": counts, "errors": errors}
    cache.set(LAST_RUN_KEY, summary, timeout=None)
    if source in (SOURCE_WORKER, SOURCE_COMMAND):
        cache.set(LAST_WORKER_RUN_KEY, summary, timeout=None)
    return summary


def _refresh_telephony_health() -> str | None:
    """Re-check a real provider's health (throttled); None when nothing was checked."""
    health = telephony_status.refresh_if_due()
    return health.state if health is not None else None


def run_if_due(*, source: str = SOURCE_REQUEST) -> dict | None:
    """The request fallback: at most one cycle per INTERVAL_SECONDS per process."""
    if not cache.add(_THROTTLE_KEY, 1, timeout=INTERVAL_SECONDS):
        return None
    try:
        return run(source=source)
    except Exception:  # never fail the request that triggered it
        logger.exception("Maintenance cycle failed")
        return None


def last_run() -> dict | None:
    return cache.get(LAST_RUN_KEY)


def last_worker_run() -> dict | None:
    return cache.get(LAST_WORKER_RUN_KEY)
