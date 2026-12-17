"""Provider event intake (T025 §7.1): the only way a telephony provider reaches the application.

The endpoint stays closed (404) unless all three hold:
- the active adapter matches the URL and declares `webhooks_enabled`;
- a webhook secret is configured (FTEC_TELEPHONY_WEBHOOK_SECRET);
- the request passes the adapter's `verify_webhook` (authentication and replay protection).

Then each parsed event goes through `services.ingest_provider_event`, which is idempotent on
(provider, provider event id): a repeated delivery changes nothing. Bodies are capped before
they are read, and nothing from the request is logged or echoed back.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass

from django.utils import timezone

from apps.calls import services
from apps.core.errors import DomainError, NotFound
from apps.telephony import webhooks
from apps.telephony.ports import WebhookRejected
from apps.telephony.registry import get_provider, webhook_secret

logger = logging.getLogger(__name__)


class WebhookUnauthorized(DomainError):
    status_code = 401
    code = "webhook_rejected"
    default_message = "The event could not be verified."


class WebhookTooLarge(DomainError):
    status_code = 413
    code = "payload_too_large"
    default_message = "The event body is too large."


class WebhookMalformed(DomainError):
    status_code = 400
    code = "webhook_malformed"
    default_message = "The event body could not be read."


@dataclass(frozen=True)
class IntakeResult:
    received: int
    applied: int
    duplicates: int
    unknown_calls: int


def endpoint_enabled(provider_code: str) -> bool:
    provider = get_provider()
    return (
        provider.code == provider_code
        and bool(getattr(provider, "webhooks_enabled", False))
        and bool(webhook_secret())
    )


def receive(provider_code: str, headers: Mapping[str, str], body: bytes, *, declared_length=None):
    if not endpoint_enabled(provider_code):
        raise NotFound()
    if (declared_length or 0) > webhooks.MAX_BODY_BYTES or len(body) > webhooks.MAX_BODY_BYTES:
        webhooks.note_rejected("too_large")
        raise WebhookTooLarge()
    provider = get_provider()
    now = timezone.now()
    try:
        provider.verify_webhook(headers, body, now)
    except WebhookRejected as exc:
        webhooks.note_rejected(exc.reason, now)
        raise WebhookUnauthorized() from exc
    try:
        events = provider.parse_webhook(body)
    except WebhookRejected as exc:
        webhooks.note_rejected(exc.reason, now)
        raise WebhookMalformed() from exc
    applied = duplicates = unknown = 0
    for event in events:
        try:
            _call, was_applied = services.ingest_provider_event(event)
        except NotFound:
            unknown += 1
            webhooks.count("unknown_call")
            continue
        if was_applied:
            applied += 1
        else:
            duplicates += 1
            webhooks.count("duplicate")
    if applied:
        webhooks.count("accepted", applied)
    webhooks.note_accepted(now)
    return IntakeResult(len(events), applied, duplicates, unknown)
