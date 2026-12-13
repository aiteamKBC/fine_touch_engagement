"""Provider selection (T011/T021).

Only the simulated provider exists. A real provider requires an approved TDR (B018 Orange is
blocked) and its own adapter; until then any other setting is refused at start-up, so a
misconfiguration can never silently turn simulation into something else.
"""

from functools import cache

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from apps.telephony.ports import TelephonyProvider
from apps.telephony.simulated import PROVIDER_CODE as SIMULATED
from apps.telephony.simulated import SimulatedProvider


@cache
def get_provider() -> TelephonyProvider:
    code = getattr(settings, "TELEPHONY_PROVIDER", SIMULATED)
    if code != SIMULATED:
        raise ImproperlyConfigured(
            f"Telephony provider {code!r} is not available. Only the simulated provider exists "
            "until a real provider integration is approved (B018)."
        )
    return SimulatedProvider()


def simulation_enabled() -> bool:
    return get_provider().is_simulated
