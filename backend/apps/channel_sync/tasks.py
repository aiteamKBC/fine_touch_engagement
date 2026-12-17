"""Celery tasks of the channel synchronisation (T010; T028). Run only by a Linux worker with the
cloud Redis broker (beat schedule in settings). Without a broker the same cycles run from the
`channel_sync` management command; they do nothing for a channel that is not enabled and live.

Overlap safety (hardening 2026-12-16): every engine operation takes a per-channel advisory lock
and skips a busy channel (`busy`, not a failure); the beat entries expire, so a stopped worker
does not find a backlog of stale cycles when it restarts."""

import logging

from celery import shared_task

from apps.channel_sync import engine, identity, outbound
from apps.channel_sync.models import Source

logger = logging.getLogger(__name__)


def _live_codes() -> list[str]:
    return list(Source.objects.filter(enabled=True, state="live").values_list("pk", flat=True))


def _after_changes(code: str) -> None:
    """Identity work after mirror changes: new identities (D3), linked-identity changes (C1) and
    the website purchase stages of the customer lifecycle (inactive until activated). All are
    idempotent and recompute from the mirror, so a failure here is retried next cycle."""
    from apps.business import lifecycle

    identity.resolve(code)
    identity.detect_changes(code)
    lifecycle.qualify_safely(channel=code)


@shared_task(name="channel_sync.consume_all", ignore_result=True)
def consume_all() -> dict:
    results = {}
    for code in _live_codes():
        try:
            result = engine.consume(code)
            results[code] = result.status
            if result.status in ("applied", "reconciled"):
                _after_changes(code)
            outbound.deliver_due(code)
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
