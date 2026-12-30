"""Shopify webhook authentication (T037 §5.4). Pure functions: no settings, no database.

`X-Shopify-Hmac-Sha256` = base64(HMAC-SHA256(client secret, raw request body)). The comparison is
constant time. During a secret rotation the previous secret is also accepted.
"""

from __future__ import annotations

import base64
import hashlib
import hmac


def compute(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def verify(secrets: list[str] | tuple[str, ...], body: bytes, header: str | None) -> bool:
    """True when the header matches the HMAC of the body under one of the (non-empty) secrets."""
    supplied = (header or "").strip()
    if not supplied:
        return False
    ok = False
    for secret in secrets:
        if secret and hmac.compare_digest(compute(secret, body), supplied):
            ok = True  # keep looping: same work whichever secret matches
    return ok


def body_digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()
