"""Telephony provider port (T011 boundary; T021; v2 in T025).

Business modules (`calls`, `recordings`) depend only on this interface. A provider adapter turns
the Engagement Center's commands into the provider's requests, and the provider's events into the
normalised `ProviderEvent`s below. No provider-specific detail (SIP, a carrier API, a browser
SDK, a signature scheme) appears outside an adapter.

Rules for every adapter:
- Commands are called **outside** database transactions (T020 R2), from `transaction.on_commit`.
  A command that fails raises `ProviderError`. The caller records it; it never undoes the
  committed business change.
- Provider events are normalised into `ProviderEvent` and passed to
  `calls.services.ingest_provider_event`, which stores each one once, keyed by
  (`provider`, `provider_event_id`).
- Webhook verification (`verify_webhook`) must authenticate the sender and reject replays before
  `parse_webhook` reads the body.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import BinaryIO, Protocol

# Normalised provider event vocabulary. The real provider's mapping is defined by its adapter
# once its official specification exists (B018).
EVENT_RINGING = "ringing"  # a new inbound call arrives (or an outbound call rings remotely)
EVENT_ANSWERED = "answered"  # the remote party answered an outbound call
EVENT_HANGUP = "hangup"  # the remote party ended the call
EVENT_NO_ANSWER = "no_answer"  # an outbound call was not answered
EVENT_BUSY = "busy"  # an outbound call reached a busy line
EVENT_ABANDONED = "abandoned"  # the caller hung up before being connected to an agent
EVENT_FAILED = "failed"  # the provider could not set up or keep the call
EVENT_RECORDING_AVAILABLE = "recording_available"  # a recording of the call can be fetched

PROVIDER_EVENT_TYPES = (
    EVENT_RINGING,
    EVENT_ANSWERED,
    EVENT_HANGUP,
    EVENT_NO_ANSWER,
    EVENT_BUSY,
    EVENT_ABANDONED,
    EVENT_FAILED,
    EVENT_RECORDING_AVAILABLE,
)

# Provider health states, as shown on the diagnostics page.
HEALTH_SIMULATED = "simulated"  # the test adapter is active: no telephone network is connected
HEALTH_NOT_CONFIGURED = "not_configured"  # no provider is configured
HEALTH_CONFIGURED = "configured"  # an adapter is configured but has not been checked yet
HEALTH_UNREACHABLE = "unreachable"  # the adapter's last check could not reach the provider
HEALTH_HEALTHY = "healthy"  # the adapter's last check succeeded
HEALTH_STATES = (
    HEALTH_SIMULATED,
    HEALTH_NOT_CONFIGURED,
    HEALTH_CONFIGURED,
    HEALTH_UNREACHABLE,
    HEALTH_HEALTHY,
)

TRANSFER_BLIND = "blind"
TRANSFER_ATTENDED = "attended"
TRANSFER_MODES = (TRANSFER_BLIND, TRANSFER_ATTENDED)


class ProviderError(Exception):
    """A provider command failed. `code` is a short machine-readable reason (no secrets)."""

    def __init__(self, code: str = "provider_error", message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


class ProviderNotConfigured(ProviderError):
    def __init__(self) -> None:
        super().__init__("provider_not_configured", "No telephony provider is configured.")


class WebhookRejected(Exception):
    """An inbound provider request failed authentication, replay or format checks.

    `reason` is for logs and diagnostics only; the HTTP response never reveals it.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ProviderEvent:
    """One normalised event received from a telephony provider."""

    provider: str
    provider_call_id: str
    provider_event_id: str
    event_type: str
    occurred_at: datetime
    # Only for a new inbound call (`ringing` for a call the application does not know yet).
    from_e164: str = ""
    to_e164: str = ""
    # Event-specific data, e.g. {"recording_id": ..., "duration_seconds": ...}. Never secrets.
    payload: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderHealth:
    state: str
    # Short machine-readable detail (e.g. "timeout", "auth_failed"); never credentials.
    detail: str = ""
    checked_at: datetime | None = None


@dataclass(frozen=True)
class AgentEndpoint:
    """Where the provider should deliver audio for an agent. Today only the agent's ID is known.
    The provider adapter maps it to the provider's identity (SIP user, WebRTC client, …)."""

    agent_id: str


class TelephonyProvider(Protocol):
    """Call-control commands. Their results arrive later as `ProviderEvent`s."""

    code: str
    is_simulated: bool
    # Whether this adapter receives provider events over HTTP (`verify_webhook`/`parse_webhook`).
    webhooks_enabled: bool

    def new_call_id(self, call_id: str) -> str:
        """The provider's identifier for a call the application originates."""

    # --- call control ---------------------------------------------------------------------------
    def originate(self, provider_call_id: str, to_e164: str, agent: AgentEndpoint) -> None: ...

    def connect_agent(self, provider_call_id: str, agent: AgentEndpoint) -> None:
        """Offer a queued or transferred call to an agent (Engagement Center routing)."""

    def answer(self, provider_call_id: str) -> None: ...

    def reject(self, provider_call_id: str) -> None: ...

    def hangup(self, provider_call_id: str) -> None: ...

    def hold(self, provider_call_id: str) -> None: ...

    def resume(self, provider_call_id: str) -> None: ...

    def mute(self, provider_call_id: str) -> None: ...

    def unmute(self, provider_call_id: str) -> None: ...

    def send_dtmf(self, provider_call_id: str, digits: str) -> None: ...

    def transfer(self, provider_call_id: str, target: AgentEndpoint, mode: str) -> None: ...

    # --- recording hooks (used only when an approved recording policy enables them, B024) ------
    def start_recording(self, provider_call_id: str) -> None: ...

    def stop_recording(self, provider_call_id: str) -> None: ...

    def fetch_recording(self, provider_recording_id: str) -> BinaryIO:
        """The recording's audio as a binary stream (raises ProviderError if unavailable)."""

    # --- operations ------------------------------------------------------------------------------
    def health(self) -> ProviderHealth: ...

    def verify_webhook(self, headers: Mapping[str, str], body: bytes, now: datetime) -> None:
        """Raise WebhookRejected unless the request is authentic and fresh."""

    def parse_webhook(self, body: bytes) -> list[ProviderEvent]:
        """Normalise a verified request body. Raise WebhookRejected("malformed") if invalid."""
