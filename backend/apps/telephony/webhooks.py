"""Provider-event request security (T025 §8).

A generic HMAC-SHA256 verifier that real adapters can use when the provider's specification
allows it. It is not a claim about how any particular provider signs its requests: an adapter
implements whatever its provider documents, but must give the same guarantees:
- authenticity: constant-time comparison of a keyed signature over timestamp + body;
- freshness: requests outside the tolerance window are refused;
- replay: a signature is accepted once within the window (one-time cache entry), and each event
  is stored once anyway (unique provider event id).

Counters for the diagnostics page live in the Django cache. With the default local-memory cache
they are per server process and reset on restart; the page says so.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping
from datetime import datetime

from django.core.cache import cache
from django.utils import timezone

from apps.telephony.ports import WebhookRejected

DEFAULT_TOLERANCE_SECONDS = 300
MAX_BODY_BYTES = 64 * 1024
TIMESTAMP_HEADER = "x-ftec-timestamp"
SIGNATURE_HEADER = "x-ftec-signature"
_REPLAY_PREFIX = "telephony:webhook:sig:"

# Diagnostics counters.
STAT_ACCEPTED = "accepted"
STAT_REJECTED = "rejected"
STAT_DUPLICATE = "duplicate"
STAT_UNKNOWN_CALL = "unknown_call"
STATS = (STAT_ACCEPTED, STAT_REJECTED, STAT_DUPLICATE, STAT_UNKNOWN_CALL)
_STAT_PREFIX = "telephony:webhook:stat:"
_LAST_ACCEPTED = "telephony:webhook:last_accepted_at"
_LAST_REJECTED = "telephony:webhook:last_rejection"


def sign(secret: str, timestamp: str, body: bytes) -> str:
    message = timestamp.encode("ascii") + b"." + body
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify_hmac(
    headers: Mapping[str, str],
    body: bytes,
    *,
    secret: str,
    now: datetime,
    tolerance_seconds: int = DEFAULT_TOLERANCE_SECONDS,
) -> None:
    """Raise WebhookRejected unless the request carries a fresh, valid, unused signature."""
    if not secret:
        raise WebhookRejected("no_secret")
    lowered = {key.lower(): value for key, value in headers.items()}
    timestamp = lowered.get(TIMESTAMP_HEADER, "")
    signature = lowered.get(SIGNATURE_HEADER, "")
    if not timestamp.isdigit() or not signature:
        raise WebhookRejected("missing_signature")
    if abs(now.timestamp() - int(timestamp)) > tolerance_seconds:
        raise WebhookRejected("stale_timestamp")
    expected = sign(secret, timestamp, body)
    if not hmac.compare_digest(expected, signature.lower()):
        raise WebhookRejected("bad_signature")
    # One-time use inside the window: a captured request cannot be replayed.
    if not cache.add(_REPLAY_PREFIX + expected, 1, timeout=tolerance_seconds * 2):
        raise WebhookRejected("replayed")


def count(stat: str, amount: int = 1) -> None:
    key = _STAT_PREFIX + stat
    if not cache.add(key, amount, timeout=None):
        try:
            cache.incr(key, amount)
        except ValueError:  # evicted between add and incr
            cache.set(key, amount, timeout=None)


def note_accepted(now: datetime | None = None) -> None:
    cache.set(_LAST_ACCEPTED, (now or timezone.now()).isoformat(), timeout=None)


def note_rejected(reason: str, now: datetime | None = None) -> None:
    count(STAT_REJECTED)
    cache.set(
        _LAST_REJECTED,
        {"reason": reason, "at": (now or timezone.now()).isoformat()},
        timeout=None,
    )


def statistics() -> dict:
    return {
        "counts": {stat: cache.get(_STAT_PREFIX + stat, 0) for stat in STATS},
        "last_accepted_at": cache.get(_LAST_ACCEPTED),
        "last_rejection": cache.get(_LAST_REJECTED),
    }
