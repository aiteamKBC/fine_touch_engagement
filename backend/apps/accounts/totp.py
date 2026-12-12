"""TOTP for Super Admin MFA (B014), built on PyOTP (owner-approved 2026-12-12, T001 revision).

RFC 6238 parameters: SHA-1, 6 digits, 30-second step. These are the defaults of Google
Authenticator and Microsoft Authenticator, and unchanged from the earlier standard-library
implementation, so devices enrolled before the switch keep working.

PyOTP computes the codes. This module adds what PyOTP's `verify()` does not return: the matched
time step, which is stored per device to reject replays of an already used code.

The enrollment QR code is rendered on the server as SVG by the `qrcode` library. The secret is
never sent to an external service.
"""

import time

import pyotp
import qrcode
import qrcode.image.svg

STEP_SECONDS = 30
DIGITS = 6
ISSUER = "Fine Touch Engagement Center"


def _totp(secret: str, digits: int = DIGITS) -> pyotp.TOTP:
    return pyotp.TOTP(secret, digits=digits, interval=STEP_SECONDS, issuer=ISSUER)


def generate_secret() -> str:
    """160-bit secret, Base32 without padding (RFC 4226 recommends at least 128 bits)."""
    return pyotp.random_base32(length=32)


def hotp(secret: str, counter: int, digits: int = DIGITS) -> str:
    """The code for one time step (RFC 4226 HOTP over the TOTP counter)."""
    return _totp(secret, digits).generate_otp(counter)


def counter_at(timestamp: float) -> int:
    return int(timestamp // STEP_SECONDS)


def verify(
    secret: str,
    code: str,
    *,
    last_used_counter: int | None = None,
    now: float | None = None,
    window: int = 1,
) -> int | None:
    """Return the matched time step, or None.

    Accepts the current step and +/- `window` steps for clock drift. Any step at or before
    `last_used_counter` is rejected, so a code can be used only once.
    """
    code = (code or "").strip().replace(" ", "")
    if len(code) != DIGITS or not code.isdigit():
        return None
    otp = _totp(secret)
    current = counter_at(time.time() if now is None else now)
    for counter in range(current - window, current + window + 1):
        if last_used_counter is not None and counter <= last_used_counter:
            continue
        if pyotp.utils.strings_equal(otp.generate_otp(counter), code):
            return counter
    return None


def provisioning_uri(secret: str, account_name: str, issuer: str = ISSUER) -> str:
    """otpauth:// URI understood by Google Authenticator and Microsoft Authenticator."""
    return pyotp.TOTP(secret, digits=DIGITS, interval=STEP_SECONDS).provisioning_uri(
        name=account_name, issuer_name=issuer
    )


def qr_svg(uri: str) -> str:
    """The provisioning URI as a self-contained SVG QR code (rendered locally, no network)."""
    image = qrcode.make(
        uri,
        image_factory=qrcode.image.svg.SvgPathImage,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        border=4,
    )
    return image.to_string(encoding="unicode")
