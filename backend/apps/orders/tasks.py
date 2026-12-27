"""Celery task of native sales (B041 R-1; owner prompt "Final Release Closure", 2026-12-27).

Scheduled once a day by Celery Beat (settings.CELERY_BEAT_SCHEDULE["orders-expire"]) on the
Linux server's existing worker and beat services; there is no other scheduler. The work is
`services.expire_due`, the same as `manage.py orders_expire` and the Sales operations action:
idempotent, recorded in the audit log as a system action.
"""

from celery import shared_task

from apps.orders import services


@shared_task(name="orders.expire_due", ignore_result=True)
def expire_due() -> dict:
    return services.expire_due()
