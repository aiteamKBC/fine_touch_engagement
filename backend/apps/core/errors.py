"""Domain errors raised by services and mapped to the API error envelope (T008).

Services raise these instead of returning HTTP objects (T003). The API layer converts them to
`{"error": {"code", "message", "fields"}}` in `apps.core.api.exceptions`.
"""

from django.utils.translation import gettext_lazy as _


class DomainError(Exception):
    """A business rule was violated. `code` is a stable machine-readable identifier."""

    status_code = 400
    code = "invalid_request"
    default_message = _("The request could not be completed.")

    def __init__(self, message=None, *, code: str | None = None, fields: dict | None = None):
        self.message = message or self.default_message
        if code:
            self.code = code
        self.fields = fields or {}
        super().__init__(str(self.message))


class NotFound(DomainError):
    status_code = 404
    code = "not_found"
    default_message = _("The requested record does not exist.")


class Conflict(DomainError):
    status_code = 409
    code = "conflict"
    default_message = _("The record changed or is in a state that does not allow this action.")


class Forbidden(DomainError):
    status_code = 403
    code = "forbidden"
    default_message = _("You are not allowed to perform this action.")


class AuthenticationFailed(DomainError):
    status_code = 401
    code = "authentication_failed"
    default_message = _("The email or password is incorrect, or the account is unavailable.")
