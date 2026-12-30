"""Shopify provider selection (T037 §5.9).

FTEC_SHOPIFY_PROVIDER: `disabled` (default), `simulated` (test environment only; refused
everywhere else, development included because it shares the primary database) or `graphql` (the
read-only GraphQL adapter; refused until the owner's activation approval is recorded).
"""

from __future__ import annotations

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from apps.shopify import activation
from apps.shopify.adapters.base import ShopifyProvider, StoreRef
from apps.shopify.adapters.disabled import PROVIDER_CODE as DISABLED
from apps.shopify.adapters.disabled import DisabledProvider
from apps.shopify.adapters.graphql import PROVIDER_CODE as GRAPHQL
from apps.shopify.adapters.graphql import GraphqlProvider
from apps.shopify.adapters.simulated import PROVIDER_CODE as SIMULATED
from apps.shopify.adapters.simulated import SimulatedProvider

ADAPTERS = {DISABLED: DisabledProvider, SIMULATED: SimulatedProvider, GRAPHQL: GraphqlProvider}
NON_PRODUCTION_ENVIRONMENTS = frozenset({"test"})


def provider_code() -> str:
    return getattr(settings, "FTEC_SHOPIFY_PROVIDER", DISABLED) or DISABLED


def configuration_error(code: str, environment: str) -> str | None:
    adapter = ADAPTERS.get(code)
    if adapter is None:
        return f"Shopify provider {code!r} has no adapter. Available: {', '.join(ADAPTERS)}."
    if adapter.is_simulated and environment not in NON_PRODUCTION_ENVIRONMENTS:
        return "The simulated Shopify provider is used only in the test environment."
    if code == GRAPHQL and not activation.approved():
        return (
            "The Shopify provider stays closed until the owner's activation approval is recorded "
            "(FTEC_SHOPIFY_ACTIVATION_APPROVAL)."
        )
    return None


def get_provider() -> ShopifyProvider:
    code = provider_code()
    problem = configuration_error(code, activation.environment())
    if problem:
        raise ImproperlyConfigured(problem)
    return ADAPTERS[code]()


def store_ref(store) -> StoreRef:
    return StoreRef(
        ref=store.ref, shop_domain=store.shop_domain, credential_ref=store.credential_ref
    )


def live() -> bool:
    """A provider that can fetch (not disabled, not refused)."""
    code = provider_code()
    return code != DISABLED and configuration_error(code, activation.environment()) is None
