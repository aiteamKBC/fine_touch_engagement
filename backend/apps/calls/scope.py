"""Separation of test telephony from real operations (O-01/O-02/O-03, owner prompt "Master
Implementation, Remediation & Operational Readiness", 2026-12-18).

Development and production share the central CRM database (B034). Calls carry their provider
and callbacks an `is_test` flag; routing, timeouts, callbacks, preview dialling and the open
counts only ever work on the records of the ACTIVE provider:

- real operation (production; `none` or a real provider): test calls and test callbacks are
  never queued to, offered to, reserved by or counted for real agents;
- authorised testing (FTEC_TELEPHONY_PROVIDER=simulated, development only): only test records
  are worked, so testing never reserves or dials the callback of a real customer.

Nothing is deleted or reclassified: existing test records stay as they are.
"""

from django.conf import settings

from apps.telephony.simulated import PROVIDER_CODE as TEST_PROVIDER


def active_provider() -> str:
    """The configured provider code ('' when not set)."""
    return getattr(settings, "TELEPHONY_PROVIDER", "") or ""


def test_mode() -> bool:
    """True only while the test adapter is the active provider (never in production)."""
    return active_provider() == TEST_PROVIDER


def call_filter() -> dict:
    """Queryset filter for calls of the active provider."""
    return {"provider": active_provider()}


def callback_filter() -> dict:
    """Queryset filter for callbacks of the current mode (test callbacks only while testing)."""
    return {"is_test": test_mode()}
