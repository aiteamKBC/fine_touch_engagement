"""Telephony provider port (T011 boundary; T021 Phase 3A).

Business modules (`calls`) depend only on this interface. A provider adapter translates between
the provider's commands and events and these normalised shapes. No provider-specific detail
(SIP, PBX, Orange API) appears outside an adapter.

Rules for every adapter:
- Commands (`originate`, `answer`, `hangup`, ...) are called **outside** database transactions
  (T020 R2), normally from `transaction.on_commit`.
- Provider events are normalised into `ProviderEvent` and passed to
  `calls.services.apply_provider_event`, which stores them idempotently by
  (`provider`, `provider_event_id`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

# Normalised provider event vocabulary (the real provider's mapping is pending B018).
EVENT_RINGING = "ringing"  # a new inbound call is presented (or an outbound call rings)
EVENT_ANSWERED = "answered"  # the remote party answered an outbound call
EVENT_HANGUP = "hangup"  # the remote party ended a connected call
EVENT_NO_ANSWER = "no_answer"  # an outbound call was not answered
EVENT_ABANDONED = "abandoned"  # the caller hung up before an inbound call was answered

PROVIDER_EVENT_TYPES = (
    EVENT_RINGING,
    EVENT_ANSWERED,
    EVENT_HANGUP,
    EVENT_NO_ANSWER,
    EVENT_ABANDONED,
)


@dataclass(frozen=True)
class ProviderEvent:
    """One normalised event received from a telephony provider."""

    provider: str
    provider_call_id: str
    provider_event_id: str
    event_type: str
    occurred_at: datetime
    # Only for a new inbound call (`ringing` without an existing call).
    from_e164: str = ""
    to_e164: str = ""
    payload: dict = field(default_factory=dict)


class TelephonyProvider(Protocol):
    """Call-control commands. Results arrive later as `ProviderEvent`s."""

    code: str
    is_simulated: bool

    def new_call_id(self, call_id: str) -> str:
        """The provider's identifier for a call the application originates."""

    def originate(self, provider_call_id: str, to_e164: str) -> None: ...

    def answer(self, provider_call_id: str) -> None: ...

    def reject(self, provider_call_id: str) -> None: ...

    def hangup(self, provider_call_id: str) -> None: ...

    def hold(self, provider_call_id: str) -> None: ...

    def resume(self, provider_call_id: str) -> None: ...

    def mute(self, provider_call_id: str) -> None: ...

    def unmute(self, provider_call_id: str) -> None: ...
