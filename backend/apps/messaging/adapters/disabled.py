"""Default adapter: nothing is sent, no thread control moves, no lead data is retrieved."""

from apps.messaging.adapters.base import ControlResult, LeadFetch, MessagingProvider, SendResult

PROVIDER_CODE = "disabled"
UNAVAILABLE = "sending_unavailable"


class DisabledProvider(MessagingProvider):
    code = PROVIDER_CODE

    def can_send(self, account) -> bool:
        return False

    def send(self, account, request) -> SendResult:
        return SendResult(ok=False, error_code=UNAVAILABLE)

    def take_thread_control(self, account, scoped_id) -> ControlResult:
        return ControlResult(ok=False, error_code=UNAVAILABLE)

    def pass_thread_control(self, account, scoped_id) -> ControlResult:
        return ControlResult(ok=False, error_code=UNAVAILABLE)

    def fetch_lead(self, account, leadgen_id) -> LeadFetch:
        return LeadFetch(ok=False, error_code=UNAVAILABLE)
