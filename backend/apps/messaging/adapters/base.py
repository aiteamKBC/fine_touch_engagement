"""Messaging provider port (T033). Provider-specific code lives only in this package.

An adapter sends messages, moves thread control and retrieves lead form data. It never touches
the database: callers pass plain values (`OutboundRequest`, the account) and store the result.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class AccountRef:
    platform: str
    external_id: str  # Page ID, Instagram account ID or WhatsApp phone_number_id
    credential_ref: str = ""
    sending_enabled: bool = False


@dataclass(frozen=True)
class OutboundRequest:
    channel: str
    mode: str
    recipient: str  # PSID / IGSID / wa_id or BSUID; comment ID for comment modes
    body: str = ""
    recipient_phone: str = ""
    template_name: str = ""
    template_language: str = ""
    template_params: tuple = ()
    reply_to_provider_id: str = ""


@dataclass(frozen=True)
class SendResult:
    ok: bool
    provider_message_id: str = ""
    error_code: str = ""
    error_title: str = ""
    transient: bool = False


@dataclass(frozen=True)
class LeadFetch:
    ok: bool
    field_data: list = field(default_factory=list)
    campaign_id: str = ""
    adset_id: str = ""
    ad_id: str = ""
    form_id: str = ""
    error_code: str = ""
    not_approved: bool = False


@dataclass(frozen=True)
class ControlResult:
    ok: bool
    error_code: str = ""


class MessagingProvider:
    code = "base"
    is_simulated = False

    def can_send(self, account: AccountRef) -> bool:
        return False

    def send(self, account: AccountRef, request: OutboundRequest) -> SendResult:
        raise NotImplementedError

    def take_thread_control(self, account: AccountRef, scoped_id: str) -> ControlResult:
        raise NotImplementedError

    def pass_thread_control(self, account: AccountRef, scoped_id: str) -> ControlResult:
        raise NotImplementedError

    def fetch_lead(self, account: AccountRef, leadgen_id: str) -> LeadFetch:
        raise NotImplementedError
