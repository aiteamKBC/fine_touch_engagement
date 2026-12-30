"""Test adapter (test environment only; refused elsewhere by the registry).

Deterministic and offline: nothing leaves the process. A body containing `#fail` fails
permanently, `#transient` fails with a retryable error. Lead data is synthetic (an
example.com address; no phone number, so no real person can be matched).
"""

import hashlib

from apps.messaging.adapters.base import ControlResult, LeadFetch, MessagingProvider, SendResult

PROVIDER_CODE = "simulated"


class SimulatedProvider(MessagingProvider):
    code = PROVIDER_CODE
    is_simulated = True

    def can_send(self, account) -> bool:
        return bool(account.sending_enabled)

    def send(self, account, request) -> SendResult:
        if not account.sending_enabled:
            return SendResult(ok=False, error_code="sending_unavailable")
        if "#fail" in (request.body or ""):
            return SendResult(ok=False, error_code="simulated_failure", error_title="Rejected")
        if "#transient" in (request.body or ""):
            return SendResult(ok=False, error_code="simulated_transient", transient=True)
        digest = hashlib.sha256(
            f"{account.external_id}|{request.recipient}|{request.mode}|{request.body}|"
            f"{request.template_name}|{request.reply_to_provider_id}".encode()
        ).hexdigest()[:24]
        prefix = "wamid.SIM" if request.channel == "whatsapp" else "m_sim"
        return SendResult(ok=True, provider_message_id=f"{prefix}{digest}")

    def take_thread_control(self, account, scoped_id) -> ControlResult:
        return ControlResult(ok=True)

    def pass_thread_control(self, account, scoped_id) -> ControlResult:
        return ControlResult(ok=True)

    def fetch_lead(self, account, leadgen_id) -> LeadFetch:
        return LeadFetch(
            ok=True,
            field_data=[
                {"name": "full_name", "values": ["Sample Lead"]},
                {"name": "email", "values": [f"lead-{leadgen_id}@example.com"]},
                {"name": "which_product_are_you_interested_in", "values": ["Wardrobe"]},
            ],
            campaign_id="sim-campaign",
            adset_id="sim-adset",
            ad_id="sim-ad",
            form_id="sim-form",
        )
