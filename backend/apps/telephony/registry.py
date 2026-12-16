"""Provider selection (T011/T021/T025; owner decisions 2026-12-14).

`FTEC_TELEPHONY_PROVIDER` chooses the adapter:
- `simulated`: the test adapter (development and acceptance testing only).
- `none`: telephony not configured. Every call command fails explicitly.

Environment rules (revised 2026-12-14, owner prompt "Final Pre-Deployment Preparation"):
- **Development and test** may use either. Their settings default to `simulated`.
- **Production** defaults to `none` (config.settings.production): the application starts and
  everything that does not need a telephone network works, while telephony reports "not
  configured" and refuses every call operation. Production never uses the test adapter, even
  when it is selected explicitly: that stops start-up (system check `telephony.E001`) and every
  attempt to use telephony, instead of silently producing test calls. An unknown provider code
  is refused in every environment.

A real provider is added to ADAPTERS only together with its adapter and an approved TDR (B018).
"""

from functools import cache

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from apps.telephony.ports import TelephonyProvider
from apps.telephony.simulated import PROVIDER_CODE as SIMULATED
from apps.telephony.simulated import SimulatedProvider
from apps.telephony.unconfigured import PROVIDER_CODE as NOT_CONFIGURED
from apps.telephony.unconfigured import UnconfiguredProvider

ADAPTERS = {
    SIMULATED: SimulatedProvider,
    NOT_CONFIGURED: UnconfiguredProvider,
}

# Environments that may run without a real telephone provider.
NON_PRODUCTION_ENVIRONMENTS = frozenset({"development", "test"})


def is_real_adapter(adapter) -> bool:
    return not adapter.is_simulated and adapter.code != NOT_CONFIGURED


def configuration_error(code: str, environment: str) -> str | None:
    """Why `code` cannot be used in `environment`, or None if it can."""
    if not code:
        return "FTEC_TELEPHONY_PROVIDER is not set."
    adapter = ADAPTERS.get(code)
    if adapter is None:
        return (
            f"Telephony provider {code!r} has no adapter. Available: {', '.join(ADAPTERS)}. "
            "A real provider needs its adapter and an approved integration decision (B018)."
        )
    if environment not in NON_PRODUCTION_ENVIRONMENTS and adapter.is_simulated:
        return (
            f"Production never uses the test adapter {code!r}. Use {NOT_CONFIGURED!r} (or leave "
            "FTEC_TELEPHONY_PROVIDER unset) until a real provider is integrated (B018)."
        )
    return None


def _selected() -> tuple[str, str]:
    return (
        getattr(settings, "TELEPHONY_PROVIDER", "") or "",
        getattr(settings, "FTEC_ENVIRONMENT", "") or "",
    )


@cache
def get_provider() -> TelephonyProvider:
    code, environment = _selected()
    problem = configuration_error(code, environment)
    if problem:
        raise ImproperlyConfigured(problem)
    return ADAPTERS[code]()


def simulation_enabled() -> bool:
    return get_provider().is_simulated


def webhook_secret() -> str:
    """The shared secret for provider-event requests ('' = provider events disabled)."""
    return getattr(settings, "TELEPHONY_WEBHOOK_SECRET", "") or ""
