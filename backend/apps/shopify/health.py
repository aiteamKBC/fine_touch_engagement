"""Store connection health (B049 §4.2.6). Computed from local facts only (no call to Shopify):
recent failed events, the last run, the last event and whether the store was uninstalled."""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from apps.shopify import vocabulary as v
from apps.shopify.models import Store, SyncRun, WebhookEvent

RECONCILE_LATE = timedelta(hours=3)


def evaluate(store) -> tuple[str, list[str]]:
    """(health, reasons) of one store. Reasons are stable codes the interface translates."""
    if store.status != v.STORE_ACTIVE:
        return v.HEALTH_UNKNOWN, [f"store_{store.status}"]
    reasons = []
    now = timezone.now()
    dead = WebhookEvent.objects.filter(
        store=store, status=v.E_FAILED, next_attempt_at__isnull=True
    ).count()
    failing = WebhookEvent.objects.filter(store=store, status=v.E_FAILED).count()
    last_run = SyncRun.objects.filter(store=store).exclude(status=v.RUN_RUNNING).first()
    if dead:
        reasons.append("events_need_reprocessing")
    elif failing:
        reasons.append("events_retrying")
    if last_run is not None and last_run.status == v.RUN_FAILED:
        reasons.append("last_sync_failed")
    if store.sync_enabled and (
        store.last_reconcile_at is None or now - store.last_reconcile_at > RECONCILE_LATE
    ):
        reasons.append("reconciliation_late")
    if dead or (last_run is not None and last_run.status == v.RUN_FAILED):
        return v.HEALTH_FAILING, reasons
    if reasons:
        return v.HEALTH_DEGRADED, reasons
    return v.HEALTH_HEALTHY, reasons


def refresh_all() -> int:
    count = 0
    now = timezone.now()
    for store in Store.objects.all():
        health, _ = evaluate(store)
        Store.objects.filter(pk=store.pk).update(health=health, health_checked_at=now)
        count += 1
    return count
