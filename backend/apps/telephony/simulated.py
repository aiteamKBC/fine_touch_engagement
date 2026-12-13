"""Simulated telephony provider (T021, owner-authorised Phase 3A, 2026-12-12).

For development and owner acceptance testing only. It never contacts a telephone network,
SIP/PBX system or external service, never opens a microphone and never produces audio or
recordings. Every call it handles is stored with `provider = "simulated"`, so simulated records
can always be told apart from real ones once a real provider is integrated.

Commands are deliberate no-ops: in a real adapter they would send a request to the provider,
outside any database transaction. Simulated remote-party events (customer answers, no answer,
caller hangs up) are produced only when an authorised user explicitly asks for them.
"""

from __future__ import annotations

import uuid

from django.utils import timezone

from apps.telephony.ports import EVENT_RINGING, ProviderEvent

PROVIDER_CODE = "simulated"
_PREFIX = "sim-"


class SimulatedProvider:
    code = PROVIDER_CODE
    is_simulated = True

    # --- identifiers -------------------------------------------------------------------------
    def new_call_id(self, call_id: str) -> str:
        return f"{_PREFIX}call-{call_id}"

    def new_event_id(self, key: str | None = None) -> str:
        """A unique event id. A caller-supplied key makes it deterministic (duplicate tests)."""
        return f"{_PREFIX}evt-{key or uuid.uuid7()}"

    # --- commands (no-ops: nothing leaves the application) ------------------------------------
    def originate(self, provider_call_id: str, to_e164: str) -> None:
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

    # --- simulated remote-party events --------------------------------------------------------
    def incoming_call(self, *, from_e164: str, request_key: str) -> ProviderEvent:
        """A new inbound call presented by the simulated network."""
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
        """A remote-party event on an existing call (answered, no answer, hang-up, abandoned)."""
        return ProviderEvent(
            provider=self.code,
            provider_call_id=provider_call_id,
            provider_event_id=self.new_event_id(key),
            event_type=event_type,
            occurred_at=timezone.now(),
        )
