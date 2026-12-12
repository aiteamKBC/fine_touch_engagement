"""API error envelope (T008): every error body is {"error": {"code", "message", "fields"}}.

Never includes stack traces, SQL, hostnames or exception text from unexpected errors.
"""

import logging

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from django.utils.translation import gettext as _
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

from apps.core.errors import DomainError

logger = logging.getLogger(__name__)


def _envelope(code: str, message: str, fields: dict | None = None) -> dict:
    return {"error": {"code": code, "message": str(message), "fields": fields or {}}}


def _flatten(detail) -> dict:
    """DRF validation details → {field: [messages]} with plain strings."""
    if isinstance(detail, dict):
        return {
            key: [str(item) for item in (value if isinstance(value, list) else [value])]
            for key, value in detail.items()
        }
    if isinstance(detail, list):
        return {"non_field_errors": [str(item) for item in detail]}
    return {"non_field_errors": [str(detail)]}


def api_exception_handler(exc, context):
    response = _handle(exc, context)
    response["Cache-Control"] = "no-store"  # error bodies are never cached
    return response


def _handle(exc, context) -> Response:
    if isinstance(exc, DomainError):
        return Response(_envelope(exc.code, exc.message, exc.fields), status=exc.status_code)
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    response = drf_exception_handler(exc, context)
    if response is None:
        # Unexpected error: log server-side, return a generic body (no internals leak).
        logger.exception("Unhandled API error")
        return Response(
            _envelope("server_error", _("An unexpected error occurred.")),
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    if isinstance(exc, exceptions.ValidationError):
        response.data = _envelope(
            "validation_error", _("Some fields are invalid."), _flatten(exc.detail)
        )
    else:
        code = getattr(exc, "default_code", "error")
        detail = exc.detail if isinstance(exc, exceptions.APIException) else str(exc)
        message = detail if isinstance(detail, str) else _("The request could not be completed.")
        response.data = _envelope(str(code), message)
    return response
