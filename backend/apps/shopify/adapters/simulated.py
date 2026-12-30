"""Simulated Shopify provider: synthetic GraphQL pages registered by tests (test environment only;
refused everywhere else by apps.shopify.registry)."""

from __future__ import annotations

from datetime import UTC

from apps.shopify.adapters.base import Page, ProviderUnavailable, ShopifyProvider

PROVIDER_CODE = "simulated"


class SimulatedProvider(ShopifyProvider):
    code = PROVIDER_CODE
    is_simulated = True
    # (store_ref, resource) -> list of pages (each a list of GraphQL nodes); set by tests.
    pages: dict[tuple[str, str], list[list[dict]]] = {}
    failing: set[str] = set()  # store refs whose calls fail (tests of failure handling)
    calls: list[tuple[str, str, object, object]] = []

    @classmethod
    def reset(cls) -> None:
        cls.pages = {}
        cls.failing = set()
        cls.calls = []

    def fetch_page(self, store, resource, *, since, cursor):
        type(self).calls.append((store.ref, resource, since, cursor))
        if store.ref in type(self).failing:
            raise ProviderUnavailable("connection_failed")
        pages = type(self).pages.get((store.ref, resource), [])
        index = int(cursor or 0)
        if index >= len(pages):
            return Page([], None)
        nodes = pages[index]
        if since is not None:
            nodes = [
                n
                for n in nodes
                if (n.get("updatedAt") or "") >= since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")
            ]
        next_cursor = str(index + 1) if index + 1 < len(pages) else None
        return Page(nodes, next_cursor)

    def check_connection(self, store):
        return "connection_failed" if store.ref in type(self).failing else None
