"""Audit log API: read-only, Super Admin (audit.view_auditevent)."""

import uuid

from rest_framework.pagination import CursorPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import CanViewAudit
from apps.audit.api.serializers import AuditEventSerializer
from apps.audit.models import Outcome
from apps.audit.selectors import audit_events
from apps.core.errors import DomainError


class AuditPagination(CursorPagination):
    page_size = 50
    max_page_size = 200
    page_size_query_param = "page_size"
    ordering = ("-occurred_at", "-id")


class AuditEventListView(APIView):
    permission_classes = [CanViewAudit]

    def get(self, request: Request) -> Response:
        params = request.query_params
        outcome = params.get("outcome", "")
        for name in ("actor", "user"):  # S-07: a malformed identifier is a 400, never a 500
            value = params.get(name)
            if value:
                try:
                    uuid.UUID(value)
                except ValueError:
                    raise DomainError(code="invalid_filter", fields={name: ["invalid"]}) from None
        qs = audit_events(
            actor_id=params.get("actor") or None,
            target_type="accounts.user" if params.get("user") else None,
            target_id=params.get("user") or None,
            action_prefix=params.get("action", "")[:64] or None,
            outcome=outcome if outcome in Outcome.values else None,
        )
        paginator = AuditPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        response = paginator.get_paginated_response(AuditEventSerializer(page, many=True).data)
        response["Cache-Control"] = "no-store"
        return response
