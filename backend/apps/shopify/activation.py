"""Owner activation gate and switches of the Shopify integration (B049 §8b SH-1, T037 §5.9).

Outside the test environment nothing live opens (webhook endpoint, import, reconciliation, the
GraphQL provider, store activation) until FTEC_SHOPIFY_ACTIVATION_APPROVAL records the owner's
approval. The test environment uses synthetic data only and is exempt so the suites can exercise
every path.
"""

from django.conf import settings

TEST_ENVIRONMENT = "test"


def environment() -> str:
    return getattr(settings, "FTEC_ENVIRONMENT", "") or ""


def approval_reference() -> str:
    return (getattr(settings, "FTEC_SHOPIFY_ACTIVATION_APPROVAL", "") or "").strip()


def approved() -> bool:
    if environment() == TEST_ENVIRONMENT:
        return True
    return bool(approval_reference())


def webhooks_switch() -> bool:
    return bool(getattr(settings, "FTEC_SHOPIFY_WEBHOOKS_ENABLED", False))


def sync_switch() -> bool:
    return bool(getattr(settings, "FTEC_SHOPIFY_SYNC_ENABLED", False))


def api_version() -> str:
    return (getattr(settings, "FTEC_SHOPIFY_API_VERSION", "") or "2026-10").strip()


def payload_retention_days() -> int:
    return max(0, int(getattr(settings, "FTEC_SHOPIFY_PAYLOAD_RETENTION_DAYS", 0) or 0))
