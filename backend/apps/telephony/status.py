"""Whether telephone calls can be made right now (T025 §7.1, owner decision 2026-12-14).

The application never reports a call operation as successful when the telephone service is
not available:

- `not_configured` (adapter `none`): every call operation is refused.
- A real adapter's health is checked at most every REFRESH_SECONDS (maintenance cycle, or the
  first request after the cached result expires). `unreachable` refuses new calls and actions
  that need the provider until a later check succeeds.
- A command failing with a connectivity error marks the service unreachable at once, so the
  next operation is refused instead of failing again after it was shown as done.
- The test adapter is always available; it never contacts a network.

Health details are short machine codes, never credentials or URLs.
"""

from __future__ import annotations

import logging

from django.core.cache import cache
from django.utils import timezone

from apps.telephony.ports import (
    HEALTH_CONFIGURED,
    HEALTH_HEALTHY,
    HEALTH_NOT_CONFIGURED,
    HEALTH_SIMULATED,
    HEALTH_UNREACHABLE,
    ProviderHealth,
)
from apps.telephony.registry import get_provider
from apps.telephony.unconfigured import PROVIDER_CODE as NOT_CONFIGURED

logger = logging.getLogger(__name__)

REFRESH_SECONDS = 30
_HEALTH_KEY = "telephony:status:health"
_REFRESH_KEY = "telephony:status:refresh"

AVAILABLE_STATES = frozenset({HEALTH_HEALTHY, HEALTH_SIMULATED, HEALTH_CONFIGURED})

# Provider error codes that mean the service itself cannot be reached (adapters raise these).
CONNECTIVITY_CODES = frozenset(
    {"unreachable", "timeout", "connection_error", "provider_unavailable", "auth_failed"}
)


def _check(provider) -> ProviderHealth:
    try:
        health = provider.health()
    except Exception:  # an adapter bug or network failure must not break the caller
        logger.warning("Telephony health check failed", exc_info=True)
        health = ProviderHealth(HEALTH_UNREACHABLE, "health_check_failed", timezone.now())
    cache.set(_HEALTH_KEY, health, timeout=REFRESH_SECONDS * 4)
    return health


def current() -> ProviderHealth:
    """The telephone service's state, checked at most every REFRESH_SECONDS for real adapters."""
    provider = get_provider()
    if provider.code == NOT_CONFIGURED or provider.is_simulated:
        return provider.health()  # local, no network
    cached = cache.get(_HEALTH_KEY)
    if cached is not None:
        return cached
    return _check(provider)


def refresh_if_due() -> ProviderHealth | None:
    """Maintenance: re-check a real adapter's health once per REFRESH_SECONDS."""
    provider = get_provider()
    if provider.code == NOT_CONFIGURED or provider.is_simulated:
        return None
    if not cache.add(_REFRESH_KEY, 1, timeout=REFRESH_SECONDS):
        return None
    return _check(provider)


def mark_unreachable(code: str) -> None:
    """A command failed because the provider could not be reached."""
    if code not in CONNECTIVITY_CODES:
        return
    provider = get_provider()
    if provider.code == NOT_CONFIGURED or provider.is_simulated:
        return
    cache.set(
        _HEALTH_KEY,
        ProviderHealth(HEALTH_UNREACHABLE, code, timezone.now()),
        timeout=REFRESH_SECONDS * 4,
    )
    cache.delete(_REFRESH_KEY)  # let the next maintenance cycle re-check promptly


def is_available(health: ProviderHealth) -> bool:
    return health.state in AVAILABLE_STATES


def summary() -> dict:
    """Safe status for the workspace and overview (no details beyond the state)."""
    provider = get_provider()
    health = current()
    return {
        "configured": provider.code != NOT_CONFIGURED,
        "test_mode": provider.is_simulated,
        "state": health.state,
        "available": is_available(health),
    }


__all__ = [
    "AVAILABLE_STATES",
    "CONNECTIVITY_CODES",
    "HEALTH_NOT_CONFIGURED",
    "current",
    "is_available",
    "mark_unreachable",
    "refresh_if_due",
    "summary",
]
