"""Integration health (T033; Super Admins with manage_channels). Configuration is reported as
yes/no only: no secret, token or payload is ever shown.

Account health: unknown (no event yet), ok, stale (active and receiving but no event for 24 h),
failing (at least 5 failed events in the last hour, or the last error less than an hour ago).
"""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Q
from django.utils import timezone

from apps.messaging import activation, assist, automation, intake, registry
from apps.messaging import vocabulary as v
from apps.messaging.adapters.meta import token_configured

STALE_AFTER = timedelta(hours=24)
FAILING_WINDOW = timedelta(hours=1)
FAILING_EVENTS = 5


def health_state(
    *, status: str, receive_enabled: bool, last_event_at, last_error_at, failed_last_hour: int, now
) -> str:
    """Pure classification of one account."""
    if failed_last_hour >= FAILING_EVENTS or (
        last_error_at and now - last_error_at < FAILING_WINDOW
    ):
        return "failing"
    if last_event_at is None:
        return "unknown"
    if status == v.ACCOUNT_ACTIVE and receive_enabled and now - last_event_at > STALE_AFTER:
        return "stale"
    return "ok"


def _failed_payloads_last_hour(now) -> list[str]:
    import json

    from apps.messaging.models import WebhookEvent

    return [
        json.dumps(payload)
        for payload in WebhookEvent.objects.filter(
            status=v.E_FAILED, received_at__gte=now - FAILING_WINDOW
        ).values_list("payload", flat=True)
    ]


def _failed_for(account, payloads: list[str]) -> int:
    """Failed events attributable to one account: webhook events carry no account column, so
    match the account's Page / Instagram / phone-number or business-account id in the payload
    (validation 2026-12-29: previously every account counted every failure)."""
    ids = [f'"{i}"' for i in (account.external_id, account.business_account_id) if i]
    return sum(1 for text in payloads if any(i in text for i in ids))


def refresh(now=None) -> int:
    """Recompute every account's health state (Celery: messaging-health)."""
    from apps.messaging.models import ChannelAccount

    now = now or timezone.now()
    failed = _failed_payloads_last_hour(now)
    changed = 0
    for account in ChannelAccount.objects.all():
        state = health_state(
            status=account.status,
            receive_enabled=account.receive_enabled,
            last_event_at=account.last_event_at,
            last_error_at=account.last_error_at,
            failed_last_hour=_failed_for(account, failed),
            now=now,
        )
        if state != account.health_state:
            account.health_state = state
            account.save(update_fields=["health_state"])
            changed += 1
    return changed


def global_flags() -> dict:
    return {
        "provider": registry.provider_code(),
        "webhooks_enabled": bool(getattr(settings, "FTEC_MESSAGING_WEBHOOKS_ENABLED", False)),
        "webhook_endpoint_open": intake.endpoint_enabled(),
        "app_secret_configured": bool(getattr(settings, "FTEC_META_APP_SECRET", "")),
        "verify_token_configured": bool(getattr(settings, "FTEC_META_WEBHOOK_VERIFY_TOKEN", "")),
        "live_sending": bool(getattr(settings, "FTEC_MESSAGING_LIVE_SENDING", False)),
        "sending_available": registry.sending_available(),
        "human_agent_tag_approved": bool(
            getattr(settings, "FTEC_META_HUMAN_AGENT_TAG_APPROVED", False)
        ),
        "leads_retrieval_approved": bool(
            getattr(settings, "FTEC_META_LEADS_RETRIEVAL_APPROVED", False)
        ),
        "graph_version": getattr(settings, "FTEC_META_GRAPH_VERSION", "v27.0"),
        "ai_engine": getattr(settings, "FTEC_MESSAGING_AI_ENGINE", "disabled"),
        "ai_available": assist.engine_available(),
        "automation_inbound_configured": automation.endpoint_enabled(),
        "automation_outbox_configured": automation.outbox_enabled(),
        "media_storage": getattr(settings, "FTEC_MESSAGING_MEDIA_STORAGE", "disabled"),
        "activation_approved": activation.approved(),
        "erasure_enabled": activation.erasure_enabled(),
        "message_retention_days": activation.message_retention_days(),
        "raw_payload_retention_days": max(
            0, int(getattr(settings, "FTEC_MESSAGING_RAW_PAYLOAD_RETENTION_DAYS", 0) or 0)
        ),
    }


def account_payload(account, *, now, counts: dict) -> dict:
    return {
        "id": str(account.pk),
        "platform": account.platform,
        "external_id": account.external_id,
        "business_account_id": account.business_account_id,
        "display_name": account.display_name,
        "status": account.status,
        "receive_enabled": account.receive_enabled,
        "sending_enabled": account.sending_enabled,
        "effective_sending": registry.can_send(account),
        "credential_ref": account.credential_ref,
        "token_configured": token_configured(account.credential_ref),
        "last_event_at": account.last_event_at,
        "last_error_at": account.last_error_at,
        "last_error_code": account.last_error_code,
        "health_state": health_state(
            status=account.status,
            receive_enabled=account.receive_enabled,
            last_event_at=account.last_event_at,
            last_error_at=account.last_error_at,
            failed_last_hour=0,
            now=now,
        )
        if account.health_state == "unknown"
        else account.health_state,
        "outbound_failed_24h": counts.get("outbound_failed", {}).get(account.pk, 0),
        "lead_submissions_waiting": counts.get("leads_waiting", {}).get(account.pk, 0),
        "version": account.version,
    }


def snapshot(now=None) -> dict:
    from apps.messaging.models import ChannelAccount, LeadAdSubmission, Message, WebhookEvent

    now = now or timezone.now()
    day_ago = now - timedelta(hours=24)
    events = WebhookEvent.objects.filter(source="meta").aggregate(
        events_24h=Count("pk", filter=Q(received_at__gte=day_ago)),
        failed=Count("pk", filter=Q(status=v.E_FAILED)),
        pending_retries=Count(
            "pk",
            filter=Q(status__in=(v.E_RECEIVED, v.E_FAILED), next_attempt_at__isnull=False),
        ),
        ignored_24h=Count("pk", filter=Q(status=v.E_IGNORED, received_at__gte=day_ago)),
    )
    counts = {
        "outbound_failed": {
            row["channel_account_id"]: row["n"]
            for row in Message.objects.filter(
                direction=v.OUTBOUND, delivery_status=v.FAILED, delivery_updated_at__gte=day_ago
            )
            .values("channel_account_id")
            .annotate(n=Count("pk"))
        },
        "leads_waiting": {
            row["channel_account_id"]: row["n"]
            for row in LeadAdSubmission.objects.filter(
                status__in=(v.L_AWAITING_RETRIEVAL, v.L_NOT_APPROVED, v.L_AWAITING_ASSIGNMENT)
            )
            .values("channel_account_id")
            .annotate(n=Count("pk"))
        },
    }
    return {
        "generated_at": now,
        "global": global_flags(),
        "events": events,
        "accounts": [
            account_payload(a, now=now, counts=counts) for a in ChannelAccount.objects.all()
        ],
    }
