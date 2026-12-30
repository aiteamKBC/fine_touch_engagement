"""Request authentication of Meta webhooks and the automation callback (T033). Pure functions:
no Django settings, no database; secrets are passed in.

- Meta: `X-Hub-Signature-256: sha256=<hex>` = HMAC-SHA256(app secret, raw body).
- Subscription handshake: `hub.mode=subscribe`, `hub.verify_token`, `hub.challenge`.
- Data-deletion callback: `signed_request` = base64url(signature) "." base64url(JSON payload),
  signature = HMAC-SHA256(app secret, the encoded payload part).
- Automation (n8n): `X-FTEC-Timestamp` (unix seconds, +/-300 s) and
  `X-FTEC-Signature: sha256=<hex>` = HMAC-SHA256(secret, f"{timestamp}.{body}").
All comparisons are constant time.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json

REPLAY_WINDOW_SECONDS = 300
PREFIX = "sha256="


def hex_digest(secret: str, message: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def sign(secret: str, body: bytes) -> str:
    return PREFIX + hex_digest(secret, body)


def verify_meta_signature(secret: str, body: bytes, header: str | None) -> bool:
    if not secret or not header or not header.startswith(PREFIX):
        return False
    expected = hex_digest(secret, body)
    return hmac.compare_digest(expected, header[len(PREFIX) :].strip().lower())


def verify_subscription(params, verify_token: str) -> str | None:
    """The challenge to echo when the handshake is valid, else None."""
    if not verify_token:
        return None
    if params.get("hub.mode") != "subscribe":
        return None
    supplied = params.get("hub.verify_token") or ""
    if not hmac.compare_digest(supplied.encode("utf-8"), verify_token.encode("utf-8")):
        return None
    challenge = params.get("hub.challenge")
    return challenge if challenge else None


def body_digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _b64url_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def make_signed_request(secret: str, payload: dict) -> str:
    """Build a signed request the way Meta does (tests and the simulator)."""
    encoded = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest()
    return f"{_b64url_encode(signature)}.{encoded}"


def parse_signed_request(signed_request: str, secret: str) -> dict | None:
    if not secret or not signed_request or signed_request.count(".") != 1:
        return None
    encoded_sig, encoded_payload = signed_request.split(".", 1)
    try:
        signature = _b64url_decode(encoded_sig)
        payload = json.loads(_b64url_decode(encoded_payload))
    except ValueError, json.JSONDecodeError:
        return None
    expected = hmac.new(
        secret.encode("utf-8"), encoded_payload.encode("ascii"), hashlib.sha256
    ).digest()
    if not hmac.compare_digest(signature, expected):
        return None
    if not isinstance(payload, dict):
        return None
    algorithm = str(payload.get("algorithm") or "HMAC-SHA256").upper()
    if algorithm != "HMAC-SHA256":
        return None
    return payload


def hash_reference(secret: str, value: str) -> str:
    """Keyed hash of a platform user ID (data-deletion requests never keep the raw ID)."""
    return hex_digest(secret or "ftec", value.encode("utf-8"))


# --- automation (n8n) ----------------------------------------------------------------------------
def sign_automation(secret: str, timestamp: int | str, body: bytes) -> str:
    return PREFIX + hex_digest(secret, f"{timestamp}.".encode() + body)


def verify_automation(
    secret: str, timestamp: str | None, signature: str | None, body: bytes, now_epoch: float
) -> str | None:
    """None when valid, else a reason code: missing, stale, bad_signature."""
    if not secret or not timestamp or not signature:
        return "missing"
    try:
        ts = int(timestamp)
    except ValueError:
        return "missing"
    if abs(now_epoch - ts) > REPLAY_WINDOW_SECONDS:
        return "stale"
    if not signature.startswith(PREFIX):
        return "bad_signature"
    expected = sign_automation(secret, ts, body)
    if not hmac.compare_digest(expected, signature.strip().lower()):
        return "bad_signature"
    return None
