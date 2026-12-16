"""Contact normalisation for the shared CRM (B035 / T022).

This module mirrors the SQL functions `crm.normalize_phone` and `crm.normalize_email` created by
migration crm.0002. The database functions are authoritative: every write operation normalises
again inside PostgreSQL, so the e-commerce application and the Engagement Center always store
identical values. This Python copy exists for form validation and offline tests; the parity
test vectors live in apps/crm/tests/test_normalization.py and in the integration package.

Rules
- Phone: international (E.164) only; spaces, dashes, dots and brackets are ignored; a leading
  `00` becomes `+`; Arabic-Indic and Eastern Arabic-Indic digits are converted to ASCII. The
  country is never guessed from a local number.
- E-mail: trimmed and lower-cased; ASCII only; one `@`, no whitespace, a dot in the domain, at
  most 254 characters. No provider-specific rewriting (dots or `+tags` are kept).
"""

import re

from apps.core.errors import DomainError

E164_PATTERN = r"^\+[1-9][0-9]{6,14}$"
EMAIL_PATTERN = r"^[^\s@]+@[^\s@]+\.[^\s@]+$"
EMAIL_MAX_LENGTH = 254

# Arabic-Indic (U+0660–U+0669) and Eastern Arabic-Indic (U+06F0–U+06F9) digits.
ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹"
ASCII_DIGITS = "01234567890123456789"
_DIGITS = str.maketrans(ARABIC_DIGITS, ASCII_DIGITS)
# Characters ignored in phone input (same class as the SQL regexp_replace).
_SEPARATORS = re.compile(r"[\s\-.()]")
_E164 = re.compile(E164_PATTERN)
_EMAIL = re.compile(EMAIL_PATTERN)


class InvalidPhone(DomainError):
    code = "invalid_phone"
    default_message = "Enter the number in international format, for example +20 10 0000 0000."


class InvalidEmail(DomainError):
    code = "invalid_email"
    default_message = "Enter a valid e-mail address."


def normalize_phone(raw: str | None) -> str:
    value = _SEPARATORS.sub("", (raw or "").translate(_DIGITS))
    if value.startswith("00"):
        value = "+" + value[2:]
    if not _E164.match(value):
        raise InvalidPhone(fields={"phone": [InvalidPhone.default_message]})
    return value


def normalize_email(raw: str | None) -> str:
    value = (raw or "").strip().lower()
    # ASCII only: lower-casing non-ASCII letters is collation-dependent in PostgreSQL, so the
    # two implementations could disagree; internationalised addresses are rejected for now.
    if (
        not value.isascii()
        or len(value) > EMAIL_MAX_LENGTH
        or value.count("@") != 1
        or not _EMAIL.match(value)
    ):
        raise InvalidEmail(fields={"email": [InvalidEmail.default_message]})
    return value
