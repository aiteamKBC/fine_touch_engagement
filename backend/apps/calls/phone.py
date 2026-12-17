"""Phone-number input normalisation (E.164, database.md §7).

Only the international format is accepted: the country cannot be guessed from a local number,
and assuming one would store wrong data. Spaces, dashes, dots and brackets are ignored, and a
leading `00` is read as `+`.
"""

import re

from apps.core.errors import DomainError

E164_PATTERN = r"^\+[1-9][0-9]{6,14}$"
_E164 = re.compile(E164_PATTERN)
_SEPARATORS = re.compile(r"[\s\-.()]")


class InvalidPhoneNumber(DomainError):
    code = "invalid_phone_number"
    default_message = "Enter the number in international format, for example +20 10 0000 0000."


def normalize_number(raw: str) -> str:
    value = _SEPARATORS.sub("", raw or "")
    if value.startswith("00"):
        value = "+" + value[2:]
    if not _E164.match(value):
        raise InvalidPhoneNumber(fields={"number": [str(InvalidPhoneNumber.default_message)]})
    return value
