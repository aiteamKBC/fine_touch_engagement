"""Encryption at rest for MFA secrets (Fernet: AES-128-CBC + HMAC-SHA256).

Key: FTEC_MFA_ENCRYPTION_KEY (a Fernet key, kept only in .env / the server's secret store, distinct
per environment). Uses `cryptography`, already locked in base.txt (Twisted/daphne) and now declared
directly in base.in (T001 revision 2026-12-12).
"""

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


def _fernet() -> Fernet:
    key = getattr(settings, "FTEC_MFA_ENCRYPTION_KEY", None)
    if not key:
        raise ImproperlyConfigured(
            "FTEC_MFA_ENCRYPTION_KEY is not configured; MFA cannot be used. There is no fallback."
        )
    try:
        return Fernet(key.encode("ascii") if isinstance(key, str) else key)
    except (ValueError, TypeError) as exc:
        raise ImproperlyConfigured("FTEC_MFA_ENCRYPTION_KEY is not a valid Fernet key.") from exc


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ImproperlyConfigured(
            "An MFA secret could not be decrypted (wrong FTEC_MFA_ENCRYPTION_KEY?)."
        ) from exc
