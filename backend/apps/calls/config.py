"""Call-centre operating rules (T025 §7.8), read from `settings.CALL_CENTER` and validated.

Owner-approved interim defaults (2026-12-14): three agents and one Super Admin, one active call
per agent (database constraint), FIFO queue, longest-idle routing, 60 s after-call work, preview
dialling only. Capacity follows the future telecom contract (B019).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


@dataclass(frozen=True)
class CallCenterConfig:
    max_concurrent_calls: int = 3
    queue_max_length: int = 20
    queue_max_wait_seconds: int = 300
    offer_timeout_seconds: int = 30
    wrap_up_seconds: int = 60
    wrap_up_after_unanswered: bool = False
    wrap_up_ends_on_outcome: bool = True
    routing_requires_ready_device: bool = False
    callback_auto_create: bool = True
    callback_reservation_seconds: int = 300
    dialing_mode: str = "preview"

    def as_dict(self) -> dict:
        return asdict(self)


_LIMITS = {
    "max_concurrent_calls": (1, 1000),
    "queue_max_length": (0, 1000),
    "queue_max_wait_seconds": (10, 3600),
    "offer_timeout_seconds": (5, 300),
    "wrap_up_seconds": (0, 1800),
    "callback_reservation_seconds": (30, 3600),
}


def validate(values: dict) -> CallCenterConfig:
    """A validated configuration; refuses unknown keys, out-of-range values and dialing modes
    other than preview (no predictive or bulk dialling is approved)."""
    known = set(CallCenterConfig.__dataclass_fields__)
    unknown = set(values) - known
    if unknown:
        raise ImproperlyConfigured(f"Unknown CALL_CENTER settings: {', '.join(sorted(unknown))}")
    config = CallCenterConfig(**values)
    for key, (low, high) in _LIMITS.items():
        value = getattr(config, key)
        if not isinstance(value, int) or not low <= value <= high:
            raise ImproperlyConfigured(f"CALL_CENTER[{key!r}] must be between {low} and {high}.")
    if config.dialing_mode != "preview":
        raise ImproperlyConfigured("Only preview dialling is approved (CALL_CENTER dialing_mode).")
    return config


def get_config() -> CallCenterConfig:
    return validate(dict(getattr(settings, "CALL_CENTER", {})))
