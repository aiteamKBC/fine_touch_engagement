"""Celery tasks of the channel synchronisation (T010; T028). Run only by a Linux worker with the
cloud Redis broker (beat schedule in settings). Without a broker the same cycles run from the
`channel_sync` management command; they do nothing for a channel that is not enabled and live.

Overlap safety (hardening 2026-12-16): every engine operation takes a per-channel advisory lock
and skips a busy channel (`busy`, not a failure); the beat entries expire, so a stopped worker
does not find a backlog of stale cycles when it restarts."""

import logging

from celery import shared_task
from django.core.cache import cache

from apps.channel_sync import engine, identity, outbound
from apps.channel_sync.models import Source

logger = logging.getLogger(__name__)


def _live_codes() -> list[str]:
    return list(Source.objects.filter(enabled=True, state="live").values_list("pk", flat=True))


FOLLOW_UP_KEY = "channel_sync:follow-up-pending:{code}"
FOLLOW_UP_TTL = 7 * 24 * 3600


def _after_changes(code: str) -> None:
    """Identity work after mirror changes: new identities (D3), linked-identity changes (C1) and
    the website purchase stages of the customer lifecycle (inactive until activated). All are
    idempotent and recompute from the mirror. Until it succeeds a pending marker is kept, so the
    next cycle retries it even when that cycle applies nothing (Y-03, 2026-12-18); the hourly
    reconciliation runs it too."""
    from apps.business import lifecycle

    key = FOLLOW_UP_KEY.format(code=code)
    cache.set(key, True, FOLLOW_UP_TTL)
    identity.resolve(code)
    identity.detect_changes(code)
    lifecycle.qualify_safely(channel=code)
    cache.delete(key)


def follow_up_pending(code: str) -> bool:
    return bool(cache.get(FOLLOW_UP_KEY.format(code=code)))


def run_cycle(code: str) -> tuple[str, int]:
    """One incremental cycle of one channel: apply the captured changes, then the identity
    follow-up (when changes were applied or an earlier follow-up has not completed), then the
    outbound deliveries. A failing step never prevents the independent later ones; the first
    failure is raised after them so the caller reports the cycle as failed."""
    result = engine.consume(code)
    failure: Exception | None = None
    if result.status in ("applied", "reconciled") or follow_up_pending(code):
        try:
            _after_changes(code)
        except Exception as exc:
            logger.warning("Channel %s identity follow-up failed: %s", code, type(exc).__name__)
            failure = exc
    delivered = 0
    try:
        delivered = outbound.deliver_due(code)
    except Exception as exc:
        logger.warning("Channel %s outbound delivery failed: %s", code, type(exc).__name__)
        failure = failure or exc
    if failure is not None:
        raise failure
    return result.status, delivered


@shared_task(name="channel_sync.consume_all", ignore_result=True)
def consume_all() -> dict:
    results = {}
    for code in _live_codes():
        try:
            results[code] = run_cycle(code)[0]
        except Exception as exc:  # one failing channel never stops the others
            logger.warning("Channel %s synchronisation failed: %s", code, type(exc).__name__)
            results[code] = "failed"
    return results


@shared_task(name="channel_sync.reconcile_all", ignore_result=True)
def reconcile_all() -> dict:
    results = {}
    for code in _live_codes():
        try:
            engine.reconcile(code)
            _after_changes(code)
            results[code] = "reconciled"
        except engine.SyncBusy:
            results[code] = "busy"  # an incremental window is running; next hour
        except Exception as exc:
            logger.warning("Channel %s reconciliation failed: %s", code, type(exc).__name__)
            results[code] = "failed"
    return results
