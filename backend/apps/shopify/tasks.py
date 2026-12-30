"""Celery tasks of the Shopify integration (T010; T037). Run only by a Linux worker with the cloud
Redis broker. Each task does nothing while Shopify is disabled or before migration shopify.0001."""

import logging

from celery import shared_task
from django.db import connection

logger = logging.getLogger(__name__)


def _installed() -> bool:
    with connection.cursor() as cur:
        cur.execute("SELECT to_regclass('public.shopify_store') IS NOT NULL")
        return bool(cur.fetchone()[0])


@shared_task(name="shopify.process_event")
def process_event(event_id: str) -> str:
    from apps.shopify import intake

    return intake.process_event(event_id)


@shared_task(name="shopify.run_sync", ignore_result=True)
def run_sync(run_id: str) -> str:
    """A manual import or reconciliation queued from the screen (B049 finalisation)."""
    from apps.shopify import sync

    record = sync.execute(run_id)
    return record.status if record else "missing"


@shared_task(name="shopify.retry_due")
def retry_due() -> int:
    if not _installed():
        return 0
    from apps.shopify import intake

    return intake.retry_due()


@shared_task(name="shopify.reconcile_all")
def reconcile_all() -> dict:
    if not _installed():
        return {}
    from apps.shopify import sync

    return sync.reconcile_all()


@shared_task(name="shopify.refresh_health")
def refresh_health() -> int:
    if not _installed():
        return 0
    from apps.shopify import health

    return health.refresh_all()


@shared_task(name="shopify.purge_payloads")
def purge_payloads() -> int:
    if not _installed():
        return 0
    from apps.shopify import intake

    return intake.purge_payloads()
