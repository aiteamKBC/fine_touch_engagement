"""Celery tasks of omnichannel conversations (T033/T036). Each task does nothing before
migration messaging.0001 is applied. Scheduled entries: settings.CELERY_BEAT_SCHEDULE
(messaging-retry, messaging-health, messaging-purge-payloads)."""

from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from apps.messaging import selectors


@shared_task(name="messaging.process_event", ignore_result=True)
def process_event(event_id: str) -> str:
    if not selectors.available():
        return ""
    from apps.messaging import intake

    return intake.process_event(event_id)


@shared_task(name="messaging.deliver", ignore_result=True)
def deliver(message_id: str) -> str:
    if not selectors.available():
        return ""
    from apps.messaging import outbound

    return outbound.deliver(message_id)


@shared_task(name="messaging.retry_due", ignore_result=True)
def retry_due() -> dict:
    """Failed webhook events past their backoff, transient outbound failures, lead retrievals
    waiting for approval and the automation outbox."""
    if not selectors.available():
        return {}
    from apps.messaging import automation, intake, leadads, outbound

    return {
        "events": intake.retry_due(),
        "messages": outbound.retry_transient(),
        "leads": leadads.retry_waiting(),
        "automation": automation.deliver_pending(),
    }


@shared_task(name="messaging.refresh_health", ignore_result=True)
def refresh_health() -> int:
    if not selectors.available():
        return 0
    from apps.messaging import health

    return health.refresh()


def purge_payloads_now(now=None) -> int:
    """Blank raw payloads of processed or ignored events older than the retention period.
    Retention 0 (the default, pending B025) keeps everything."""
    from apps.messaging import vocabulary as v
    from apps.messaging.models import WebhookEvent

    days = int(getattr(settings, "FTEC_MESSAGING_RAW_PAYLOAD_RETENTION_DAYS", 0))
    if days <= 0:
        return 0
    cutoff = (now or timezone.now()) - timedelta(days=days)
    return (
        WebhookEvent.objects.filter(status__in=(v.E_PROCESSED, v.E_IGNORED), received_at__lt=cutoff)
        .exclude(payload={})
        .update(payload={})
    )


@shared_task(name="messaging.purge_payloads", ignore_result=True)
def purge_payloads() -> int:
    """Raw payload retention, then message-content retention (both 0 = keep, pending B025)."""
    if not selectors.available():
        return 0
    from apps.messaging import privacy

    return purge_payloads_now() + privacy.redact_expired()
