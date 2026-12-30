from apps.shopify.adapters.base import ProviderUnavailable, ShopifyProvider

PROVIDER_CODE = "disabled"


class DisabledProvider(ShopifyProvider):
    """Default everywhere: nothing is fetched."""

    code = PROVIDER_CODE

    def fetch_page(self, store, resource, *, since, cursor):
        raise ProviderUnavailable("provider_disabled")

    def check_connection(self, store):
        return "provider_disabled"
