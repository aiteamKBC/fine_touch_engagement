"""Messaging provider selection (T033).

FTEC_MESSAGING_PROVIDER: `disabled` (default, everywhere), `simulated` (test adapter: the test
environment only; every other environment, development included because it shares the primary
database, refuses it with ImproperlyConfigured instead of silently producing test
messages) or `meta` (the Graph API adapter, which still refuses to send until live sending and the
account's sending flag are on). An unknown code is refused in every environment.
"""

from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from apps.messaging import activation
from apps.messaging.adapters.base import AccountRef, MessagingProvider
from apps.messaging.adapters.disabled import PROVIDER_CODE as DISABLED
from apps.messaging.adapters.disabled import DisabledProvider
from apps.messaging.adapters.meta import PROVIDER_CODE as META
from apps.messaging.adapters.meta import MetaProvider, token_configured
from apps.messaging.adapters.simulated import PROVIDER_CODE as SIMULATED
from apps.messaging.adapters.simulated import SimulatedProvider

ADAPTERS = {DISABLED: DisabledProvider, SIMULATED: SimulatedProvider, META: MetaProvider}
# Simulated adapters only in the test environment: development shares the primary database
# (B034), so test messages would mix with real work (coordinator decision 2026-12-29).
NON_PRODUCTION_ENVIRONMENTS = frozenset({"test"})


def configuration_error(code: str, environment: str) -> str | None:
    adapter = ADAPTERS.get(code)
    if adapter is None:
        return f"Messaging provider {code!r} has no adapter. Available: {', '.join(ADAPTERS)}."
    if adapter.is_simulated and environment not in NON_PRODUCTION_ENVIRONMENTS:
        return "The simulated messaging provider is used only in the test environment."
    if code == META and not activation.approved():
        return (
            "The Meta messaging provider stays closed until the owner's activation approval is "
            "recorded (FTEC_MESSAGING_ACTIVATION_APPROVAL)."
        )
    return None


def provider_code() -> str:
    return getattr(settings, "FTEC_MESSAGING_PROVIDER", DISABLED) or DISABLED


def get_provider() -> MessagingProvider:
    code = provider_code()
    problem = configuration_error(code, getattr(settings, "FTEC_ENVIRONMENT", "") or "")
    if problem:
        raise ImproperlyConfigured(problem)
    return ADAPTERS[code]()


def account_ref(account) -> AccountRef:
    return AccountRef(
        platform=account.platform,
        external_id=account.external_id,
        credential_ref=account.credential_ref,
        sending_enabled=bool(account.sending_enabled) and account.status == "active",
    )


def sending_available() -> bool:
    """Whether sending is possible at all (provider and global switch), whatever the account."""
    code = provider_code()
    if code == DISABLED:
        return False
    if code == SIMULATED:
        return configuration_error(code, getattr(settings, "FTEC_ENVIRONMENT", "")) is None
    return bool(getattr(settings, "FTEC_MESSAGING_LIVE_SENDING", False)) and activation.approved()


def can_send(account) -> bool:
    try:
        provider = get_provider()
    except ImproperlyConfigured:
        return False
    return provider.can_send(account_ref(account))


def effective_sending(account) -> bool:
    return can_send(account)


__all__ = ["account_ref", "can_send", "get_provider", "sending_available", "token_configured"]
