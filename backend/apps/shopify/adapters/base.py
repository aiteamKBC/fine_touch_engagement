"""Shopify provider port (T037 §5.1). Read-only: the port has no write operation at all."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


class ProviderUnavailable(Exception):
    """The provider cannot be used (disabled, not configured or refused): an error code only."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class StoreRef:
    ref: str
    shop_domain: str
    credential_ref: str


@dataclass(frozen=True)
class Page:
    nodes: list
    next_cursor: str | None
    # Fields Shopify withheld on this page (null with a field-level error), e.g. protected customer
    # data the store's plan or the app's approval does not include. Counted on the run.
    withheld: int = 0


class ShopifyProvider:
    code = "base"
    is_simulated = False

    def fetch_page(
        self, store: StoreRef, resource: str, *, since: datetime | None, cursor: str | None
    ) -> Page:
        raise NotImplementedError

    def check_connection(self, store: StoreRef) -> str | None:
        """None when the store answers, else an error code."""
        raise NotImplementedError
