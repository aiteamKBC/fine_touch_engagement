"""Celery tasks of the calls module (T010; T025 §7.5). Run only by a Linux worker with the
cloud Redis broker; without a broker, requests run the same cycle (calls.maintenance)."""

from celery import shared_task

from apps.calls import maintenance


@shared_task(name="calls.run_maintenance", ignore_result=True)
def run_maintenance() -> dict:
    return maintenance.run(source=maintenance.SOURCE_WORKER)
