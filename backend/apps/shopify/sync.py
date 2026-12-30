"""Initial import and hourly reconciliation (B049 §4.2, T037 §5.5). Inbound only.

A run reads every resource page by page through the provider and applies each node with the same
idempotent writes as the webhooks, so a re-run, an overlap with webhooks or an interrupted run
never duplicates anything. Reconciliation reads what changed since the store's cursor (minus a
safety margin); the cursor advances only when the whole run succeeded. Each run is recorded.

Manual runs (B049 finalisation, 2026-12-30) are queued and executed by the background worker
(`shopify.run_sync`); the run records its progress (resource being read, records so far) after
every page, and runs a stopped worker left behind are closed as failed (`expire_stale`).
"""

from __future__ import annotations

import logging
from collections import Counter

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.audit import services as audit
from apps.core.errors import Conflict
from apps.shopify import activation, ingest, parsing, registry
from apps.shopify import vocabulary as v
from apps.shopify.adapters.base import ProviderUnavailable
from apps.shopify.models import Store, SyncRun

logger = logging.getLogger(__name__)
MAX_PAGES = 10_000  # safety bound per resource and run

APPLY = {
    "customers": ingest.customer,
    "products": ingest.product,
    "orders": ingest.order,
    "abandoned_checkouts": ingest.checkout,
}


class SyncUnavailable(Conflict):
    code = "shopify_sync_unavailable"
    default_message = "Synchronisation is not available for this store."


class SyncBusy(Conflict):
    code = "shopify_sync_busy"
    default_message = "A synchronisation of this store is already running."


def unavailable_reason(store) -> str | None:
    if not activation.approved():
        return "activation_not_approved"
    if not activation.sync_switch():
        return "sync_switched_off"
    if not registry.live():
        return "provider_unavailable"
    if store.status != v.STORE_ACTIVE:
        return "store_not_active"
    if not store.sync_enabled:
        return "store_sync_off"
    return None


def expire_stale(store=None) -> int:
    """Close runs a stopped worker left behind, so they never block a store for good: a queued
    run not started within RUN_QUEUE_TIMEOUT, or a running run without progress for
    RUN_STALL_TIMEOUT, becomes failed (nothing already applied is undone; the next run re-reads)."""
    now = timezone.now()
    qs = SyncRun.objects.all() if store is None else SyncRun.objects.filter(store=store)
    closed = qs.filter(status=v.RUN_QUEUED, started_at__lt=now - v.RUN_QUEUE_TIMEOUT).update(
        status=v.RUN_FAILED, error_code=v.RUN_ERROR_NOT_STARTED, finished_at=now
    )
    stalled = Q(progressed_at__lt=now - v.RUN_STALL_TIMEOUT) | Q(
        progressed_at__isnull=True, started_at__lt=now - v.RUN_STALL_TIMEOUT
    )
    closed += qs.filter(stalled, status=v.RUN_RUNNING).update(
        status=v.RUN_FAILED, error_code=v.RUN_ERROR_INTERRUPTED, finished_at=now
    )
    return closed


def _open(store_id, kind: str, status: str, *, actor=None, context=None) -> SyncRun:
    """Lock the store, check it can synchronise and that no run is queued or running, then
    record the run (audited when started by a person)."""
    with transaction.atomic():
        store = Store.objects.select_for_update(nowait=False).get(pk=store_id)
        reason = unavailable_reason(store)
        if reason:
            raise SyncUnavailable(fields={"store": [reason]})
        expire_stale(store)
        if SyncRun.objects.filter(store=store, status__in=v.RUN_ACTIVE).exists():
            raise SyncBusy()
        since = None
        if kind == v.RUN_RECONCILE and store.reconcile_cursor:
            since = store.reconcile_cursor - v.RECONCILE_OVERLAP
        record = SyncRun.objects.create(
            store=store, kind=kind, status=status, since=since, started_by=actor
        )
        if actor is not None:
            audit.record(
                v.AUDIT_SYNC_STARTED,
                actor=actor,
                target_type="shopify_store",
                target_id=str(store.pk),
                metadata={"kind": kind},
                context=context,
            )
        if status == v.RUN_QUEUED:
            run_id = record.pk
            transaction.on_commit(lambda: _enqueue(run_id))
    return record


def _enqueue(run_id) -> None:
    from apps.shopify import tasks

    try:
        tasks.run_sync.delay(str(run_id))
    except Exception as exc:  # broker unreachable: the run is closed with a clear reason
        logger.warning("Shopify run could not be queued (%s)", type(exc).__name__)
        SyncRun.objects.filter(pk=run_id, status=v.RUN_QUEUED).update(
            status=v.RUN_FAILED, error_code=v.RUN_ERROR_QUEUE, finished_at=timezone.now()
        )


def request(store_id, kind: str, *, actor, context=None) -> SyncRun:
    """A manual import or reconciliation (B049 finalisation, 2026-12-30): recorded as `queued`
    and executed by the background worker, so the request returns at once. Progress and the
    outcome are read from the run (store detail)."""
    return _open(store_id, kind, v.RUN_QUEUED, actor=actor, context=context)


def execute(run_id) -> SyncRun | None:
    """Worker entry for a queued run. Does nothing for a run that is no longer queued (already
    executed, expired or closed), so a duplicate delivery never runs twice."""
    with transaction.atomic():
        record = SyncRun.objects.select_for_update().filter(pk=run_id).first()
        if record is None or record.status != v.RUN_QUEUED:
            return record
        store = Store.objects.get(pk=record.store_id)
        now = timezone.now()
        record.status = v.RUN_RUNNING
        record.started_at = now
        record.progressed_at = now
        record.save(update_fields=["status", "started_at", "progressed_at"])
    reason = unavailable_reason(store)  # switched off while it waited
    if reason:
        return _finish(record, store, Counter(), error=reason)
    return _execute(record, store)


def run(store_id, kind: str, *, actor=None, context=None) -> SyncRun:
    """A run executed at once in the calling process: the hourly reconciliation (already in the
    worker) and tests. Manual runs from the screen use `request`."""
    record = _open(store_id, kind, v.RUN_RUNNING, actor=actor, context=context)
    return _execute(record, Store.objects.get(pk=record.store_id))


def _progress(record: SyncRun, counts: Counter, resource: str) -> bool:
    """Save the progress of a running run; False when the run was closed meanwhile (expired)."""
    return bool(
        SyncRun.objects.filter(pk=record.pk, status=v.RUN_RUNNING).update(
            counts=dict(counts), current_resource=resource, progressed_at=timezone.now()
        )
    )


def _execute(record: SyncRun, store) -> SyncRun:
    started = record.started_at or timezone.now()
    counts: Counter = Counter()
    provider = registry.get_provider()
    ref = registry.store_ref(store)
    try:
        for resource in v.RESOURCES:
            cursor = None
            if not _progress(record, counts, resource):
                return _closed(record)
            for _ in range(MAX_PAGES):
                page = provider.fetch_page(ref, resource, since=record.since, cursor=cursor)
                for node in page.nodes:
                    data = parsing.FROM_GRAPHQL[resource](node)
                    if data.get("id") is None:
                        counts[f"{resource}:skipped"] += 1
                        continue
                    with transaction.atomic():
                        counts[f"{resource}:{APPLY[resource](store, data)}"] += 1
                if page.withheld:
                    counts[f"{resource}:withheld_fields"] += page.withheld
                if not _progress(record, counts, resource):
                    return _closed(record)
                cursor = page.next_cursor
                if not cursor:
                    break
    except ProviderUnavailable as exc:
        return _finish(record, store, counts, error=exc.code)
    except Exception as exc:  # recorded with a code; never data
        logger.warning("Shopify synchronisation failed (%s)", type(exc).__name__)
        return _finish(record, store, counts, error=type(exc).__name__[:60])
    from apps.shopify import identity

    _progress(record, counts, "identity")
    counts.update({f"identity:{k}": n for k, n in identity.after_changes().items()})
    return _finish(record, store, counts, cursor=started)


def _closed(record: SyncRun) -> SyncRun:
    record.refresh_from_db()
    return record


def _finish(record: SyncRun, store, counts: Counter, *, error: str = "", cursor=None) -> SyncRun:
    now = timezone.now()
    finished = SyncRun.objects.filter(pk=record.pk, status=v.RUN_RUNNING).update(
        status=v.RUN_FAILED if error else v.RUN_COMPLETED,
        error_code=error,
        finished_at=now,
        counts=dict(counts),
        current_resource="",
        progressed_at=now,
    )
    record.refresh_from_db()
    if not finished:  # closed meanwhile (expired): the store state is left as it is
        return record
    updates = {"updated_at": now}
    if error:
        updates |= {"last_error": error, "last_error_at": now}
    else:
        updates["reconcile_cursor"] = cursor
        updates["last_error"] = ""
        updates["last_reconcile_at" if record.kind == v.RUN_RECONCILE else "last_import_at"] = now
        if record.kind == v.RUN_IMPORT:
            updates["last_reconcile_at"] = now
    Store.objects.filter(pk=store.pk).update(**updates)
    return record


def reconcile_all() -> dict:
    """Beat entry: reconcile every store that can synchronise (none while Shopify is disabled)."""
    results = {}
    expire_stale()
    for store in Store.objects.filter(status=v.STORE_ACTIVE, sync_enabled=True):
        if unavailable_reason(store):
            continue
        kind = v.RUN_RECONCILE if store.reconcile_cursor else v.RUN_IMPORT
        try:
            results[store.ref] = run(store.pk, kind).status
        except (SyncBusy, SyncUnavailable) as exc:
            results[store.ref] = exc.code
    return results
