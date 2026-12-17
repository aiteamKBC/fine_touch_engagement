"""Simulated telephony provider: a **test adapter** (T021; T025 §7.9).

It exists only to exercise the production call-centre application (queue, routing, after-call
work, transfer, DTMF, outcomes) while no licensed telephone network is connected. It never
contacts a network, SIP/PBX system or external service. It never opens a microphone, produces
audio or makes recordings. Every call it handles is stored with `provider = "simulated"` and
reported as a test call, so its records never count as real operations.

Commands are deliberate no-ops: nothing leaves the application. Remote-party events (the customer
answers, is busy, hangs up) are produced only when an authorised user explicitly asks for them.
It has no webhook: test events are injected through the authenticated simulation API only.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime

from django.utils import timezone

from apps.telephony.ports import (
    EVENT_RINGING,
    HEALTH_SIMULATED,
    AgentEndpoint,
    ProviderError,
    ProviderEvent,
    ProviderHealth,
    WebhookRejected,
)

PROVIDER_CODE = "simulated"
_PREFIX = "sim-"


class SimulatedProvider:
    code = PROVIDER_CODE
    is_simulated = True
    webhooks_enabled = False

    # --- identifiers -------------------------------------------------------------------------
    def new_call_id(self, call_id: str) -> str:
        return f"{_PREFIX}call-{call_id}"

    def new_event_id(self, key: str | None = None) -> str:
        """A unique event id. A caller-supplied key makes it deterministic (duplicate tests)."""
        return f"{_PREFIX}evt-{key or uuid.uuid7()}"

    # --- commands (no-ops: nothing leaves the application) ------------------------------------
    def originate(self, provider_call_id: str, to_e164: str, agent: AgentEndpoint) -> None:
        return None

    def connect_agent(self, provider_call_id: str, agent: AgentEndpoint) -> None:
        return None

    def answer(self, provider_call_id: str) -> None:
        return None

    def reject(self, provider_call_id: str) -> None:
        return None

    def hangup(self, provider_call_id: str) -> None:
        return None

    def hold(self, provider_call_id: str) -> None:
        return None

    def resume(self, provider_call_id: str) -> None:
        return None

    def mute(self, provider_call_id: str) -> None:
        return None

    def unmute(self, provider_call_id: str) -> None:
        return None

    def send_dtmf(self, provider_call_id: str, digits: str) -> None:
        return None

    def transfer(self, provider_call_id: str, target: AgentEndpoint, mode: str) -> None:
        return None

    def start_recording(self, provider_call_id: str) -> None:
        return None

    def stop_recording(self, provider_call_id: str) -> None:
        return None

    def fetch_recording(self, provider_recording_id: str):
        raise ProviderError("no_recordings", "The test adapter never produces recordings.")

    # --- operations ------------------------------------------------------------------------------
    def health(self) -> ProviderHealth:
        return ProviderHealth(HEALTH_SIMULATED, "test_adapter", timezone.now())

    def verify_webhook(self, headers: Mapping[str, str], body: bytes, now: datetime) -> None:
        raise WebhookRejected("webhooks_disabled")

    def parse_webhook(self, body: bytes) -> list[ProviderEvent]:
        raise WebhookRejected("webhooks_disabled")

    # --- test events -----------------------------------------------------------------------------
    def incoming_call(self, *, from_e164: str, request_key: str) -> ProviderEvent:
        """A new inbound call arriving from the simulated network."""
        provider_call_id = f"{_PREFIX}in-{request_key}"
        return ProviderEvent(
            provider=self.code,
            provider_call_id=provider_call_id,
            provider_event_id=self.new_event_id(f"{provider_call_id}-ringing"),
            event_type=EVENT_RINGING,
            occurred_at=timezone.now(),
            from_e164=from_e164,
        )

    def remote_event(
        self, provider_call_id: str, event_type: str, *, key: str | None = None
    ) -> ProviderEvent:
        """A remote-party event on an existing call (answered, busy, no answer, hang-up, …)."""
        return ProviderEvent(
            provider=self.code,
            provider_call_id=provider_call_id,
            provider_event_id=self.new_event_id(key),
            event_type=event_type,
            occurred_at=timezone.now(),
        )
