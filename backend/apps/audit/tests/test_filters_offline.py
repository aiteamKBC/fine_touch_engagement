"""Audit log filters (S-07, 2026-12-18): a malformed identifier is a 400, never a 500, and is
refused before any query runs. Offline: no database."""

import uuid
from unittest import mock

from django.test import SimpleTestCase
from rest_framework.test import APIRequestFactory

from apps.audit.api import views
from apps.core.errors import DomainError


class AuditFilterValidationTests(SimpleTestCase):
    def call(self, query: str):
        request = APIRequestFactory().get(f"/api/v1/audit-events/?{query}")
        view = views.AuditEventListView()
        view.request = view.initialize_request(request)
        return view.get(view.request)

    def test_malformed_identifiers_are_refused_before_querying(self):
        for name in ("actor", "user"):
            with self.subTest(name=name), mock.patch.object(views, "audit_events") as query:
                with self.assertRaises(DomainError) as ctx:
                    self.call(f"{name}=not-a-uuid")
                self.assertEqual(ctx.exception.code, "invalid_filter")
                self.assertEqual(ctx.exception.fields, {name: ["invalid"]})
                query.assert_not_called()

    def test_valid_identifier_reaches_the_query(self):
        actor = str(uuid.uuid4())
        with (
            mock.patch.object(views, "audit_events") as query,
            mock.patch.object(views.AuditPagination, "paginate_queryset", return_value=[]),
            mock.patch.object(views.AuditPagination, "get_paginated_response", return_value={}),
        ):
            self.assertEqual(self.call(f"actor={actor}"), {"Cache-Control": "no-store"})
        self.assertEqual(query.call_args.kwargs["actor_id"], actor)
