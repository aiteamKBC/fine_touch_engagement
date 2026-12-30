"""Owner activation gate of live omnichannel integration (validation 2026-12-29).

Live integration (the Meta provider, the Meta webhook and data-deletion endpoints, the automation
endpoints) needs more than technical switches: the owner's open decisions (OC-1..OC-15: privacy
and cross-border processing, retention, consent, App Review...) must be settled first. Outside the
test environment nothing live opens until FTEC_MESSAGING_ACTIVATION_APPROVAL records that approval.
The test environment uses synthetic data only and is exempt so the suites can exercise the paths.
"""

from django.conf import settings

TEST_ENVIRONMENT = "test"


def approval_reference() -> str:
    return (getattr(settings, "FTEC_MESSAGING_ACTIVATION_APPROVAL", "") or "").strip()


def approved() -> bool:
    if (getattr(settings, "FTEC_ENVIRONMENT", "") or "") == TEST_ENVIRONMENT:
        return True
    return bool(approval_reference())


def erasure_enabled() -> bool:
    return bool(getattr(settings, "FTEC_MESSAGING_ERASURE_ENABLED", False))


def message_retention_days() -> int:
    return max(0, int(getattr(settings, "FTEC_MESSAGING_MESSAGE_RETENTION_DAYS", 0) or 0))
