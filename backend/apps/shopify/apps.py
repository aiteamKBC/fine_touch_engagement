from django.apps import AppConfig


class ShopifyConfig(AppConfig):
    """Shopify stores as a read-only commerce source (B049 / T037). Inbound only; every live path
    ships disabled; provider code lives only in `apps.shopify.adapters`."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.shopify"
    label = "shopify"
    verbose_name = "Shopify commerce"

    def ready(self):
        from apps.shopify import checks  # noqa: F401  (registers the system checks)
