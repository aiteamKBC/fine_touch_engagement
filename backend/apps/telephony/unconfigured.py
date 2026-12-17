"""The "no provider configured" adapter (T025 §7.1).

Selected with FTEC_TELEPHONY_PROVIDER=none, for example on a server before the licensed provider
is connected. Every command fails with `provider_not_configured`, so the application never
pretends that a call was placed. The diagnostics page reports the state as "not configured".
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from django.utils import timezone

from apps.telephony.ports import (
    HEALTH_NOT_CONFIGURED,
    ProviderEvent,
    ProviderHealth,
    ProviderNotConfigured,
    WebhookRejected,
)

PROVIDER_CODE = "none"


class UnconfiguredProvider:
    code = PROVIDER_CODE
    is_simulated = False
    webhooks_enabled = False

    def new_call_id(self, call_id: str) -> str:
        raise ProviderNotConfigured()

    def _fail(self, *args, **kwargs) -> None:
        raise ProviderNotConfigured()

    originate = connect_agent = answer = reject = hangup = _fail
    hold = resume = mute = unmute = send_dtmf = transfer = _fail
    start_recording = stop_recording = fetch_recording = _fail

    def health(self) -> ProviderHealth:
        return ProviderHealth(HEALTH_NOT_CONFIGURED, "no_provider", timezone.now())

    def verify_webhook(self, headers: Mapping[str, str], body: bytes, now: datetime) -> None:
        raise WebhookRejected("webhooks_disabled")

    def parse_webhook(self, body: bytes) -> list[ProviderEvent]:
        raise WebhookRejected("webhooks_disabled")
