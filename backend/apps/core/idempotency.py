"""Request-key fingerprints (API_CONTRACTS §8 "Creating documents"; mobile readiness CORE-09,
5B-B04, 2026-12-31).

A create call carries a request key. Repeating the key with the same content returns the first
record; repeating it with different content is refused with 409 `idempotency_conflict`.

The fingerprint (`request_digest`) is a SHA-256 of the validated request content, salted with the
scope and the request key, and is stored in the metadata of the record's creation audit event,
written in the same transaction as the record (audit events are append-only). No table changes.
Records created before fingerprints existed have none: a repeat of their key keeps the earlier
behaviour (the first record is returned when it belongs to the same parent).
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from apps.core.errors import Conflict

DIGEST_KEY = "request_digest"
_IGNORED = frozenset({"request_key", "idempotency_key"})


class IdempotencyConflict(Conflict):
    code = "idempotency_conflict"
    default_message = "This request key was already used for a different request."


def _plain(value):
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items() if k not in _IGNORED}
    if isinstance(value, list | tuple):
        return [_plain(v) for v in value]
    if isinstance(value, Decimal):
        # 10, 10.0 and 10.00 are the same amount.
        return format(value.normalize(), "f")
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, str):
        return value.strip()
    return value


def digest(scope: str, request_key, payload: dict) -> str:
    """Fingerprint of a request's content (request and idempotency keys excluded)."""
    canonical = json.dumps(_plain(payload), sort_keys=True, separators=(",", ":"), default=str)
    raw = f"{scope}\n{request_key}\n{canonical}".encode()
    return hashlib.sha256(raw).hexdigest()


def stored_digest(existing, *, action: str, target=None, metadata_filter=None) -> str | None:
    """The fingerprint recorded when `existing` was created by `action`, if any. `target`
    (type, id) and `metadata_filter` locate an event whose target is another record."""
    from apps.audit import selectors as audit_selectors

    if target is None:
        target = (f"{existing._meta.app_label}.{existing._meta.model_name}", str(existing.pk))
    events = audit_selectors.audit_events(target_type=target[0], target_id=target[1])
    for key, value in (metadata_filter or {}).items():
        events = events.filter(**{f"metadata__{key}": value})
    metadata = (
        events.filter(action=action)
        .order_by("occurred_at")
        .values_list("metadata", flat=True)
        .first()
    )
    return (metadata or {}).get(DIGEST_KEY)


def ensure_same(
    existing, *, action: str, request_digest: str | None, target=None, metadata_filter=None
) -> None:
    """Refuse a repeated request key whose content differs from the first request's."""
    if request_digest is None:
        return
    stored = stored_digest(existing, action=action, target=target, metadata_filter=metadata_filter)
    if stored is not None and stored != request_digest:
        raise IdempotencyConflict()
