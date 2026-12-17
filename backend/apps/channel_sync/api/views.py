"""Synchronisation monitoring API (hardening 2026-12-16). Technical diagnostics: MFA-verified
Super Admins only (AGENTS §9), like the System status page it belongs to. Read-only."""

from decimal import Decimal

from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsMfaVerifiedSuperAdmin
from apps.channel_sync import monitoring


def _plain(value):
    """Amounts as exact decimal strings (never binary floats)."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, float):
        return round(value, 1)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


class SyncMonitorView(APIView):
    """GET /api/v1/system/sync/ — per-channel health, freshness, latency, events, reconciliation
    evidence, conflicts, financial data quality and audit history."""

    permission_classes = [IsMfaVerifiedSuperAdmin]

    def get(self, request: Request) -> Response:
        return Response(_plain(monitoring.sync_report()))
