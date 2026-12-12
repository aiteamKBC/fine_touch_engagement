"""Single-use link tokens: 256-bit random values; only the SHA-256 digest is stored."""

import hashlib
import secrets


def new_token() -> tuple[str, str]:
    """Return (raw_token, token_hash). The raw token is shown once and never persisted."""
    raw = secrets.token_urlsafe(32)
    return raw, hash_token(raw)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# Links carry the token in the URL fragment, which browsers never send to the server and which
# is not included in the Referer header.
def invitation_path(raw: str) -> str:
    return f"/activate#token={raw}"


def password_reset_path(raw: str) -> str:
    return f"/reset-password#token={raw}"
