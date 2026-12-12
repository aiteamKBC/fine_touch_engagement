"""Core API layer (T003): request handling only; logic lives in services."""

from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsMfaVerifiedSuperAdmin
from apps.core.services import check_health


def _report_response(body: dict, healthy: bool) -> Response:
    code = status.HTTP_200_OK if healthy else status.HTTP_503_SERVICE_UNAVAILABLE
    response = Response(body, status=code)
    response["Cache-Control"] = "no-store"
    return response


class HealthView(APIView):
    """GET /api/v1/health/ — public minimal probe for monitoring (Engineering/API_CONTRACTS.md).

    Returns only {"status": "ok" | "degraded"}: no dependency names, versions or times.
    """

    authentication_classes: list = []  # public: no session lookup, no CSRF, no cookies set
    permission_classes = [AllowAny]

    def get(self, request: Request) -> Response:
        report = check_health()
        return _report_response(report.as_public_dict(), report.healthy)


class SystemStatusView(APIView):
    """GET /api/v1/system/status/ — detailed diagnostics for MFA-verified Super Admins."""

    permission_classes = [IsMfaVerifiedSuperAdmin]

    def get(self, request: Request) -> Response:
        report = check_health()
        return _report_response(report.as_dict(), report.healthy)
