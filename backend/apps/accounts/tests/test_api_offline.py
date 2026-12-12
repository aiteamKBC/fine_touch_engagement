"""Offline API contract tests: routing, CSRF, permissions, error envelope, append-only audit.

Services are mocked where a database would be needed; no query reaches any database.
"""

from types import SimpleNamespace
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework.test import APIClient, APIRequestFactory

from apps.accounts.api import views
from apps.accounts.permissions import CanManageUsers, CanUseAgentWorkspace, CanViewAudit
from apps.accounts.services import LoginResult
from apps.audit.models import AppendOnlyError, AuditEvent
from apps.core.errors import AuthenticationFailed


class RoutingTests(SimpleTestCase):
    def test_phase2_routes_exist(self):
        names = [
            "accounts:session",
            "accounts:login",
            "accounts:logout",
            "accounts:mfa-verify",
            "accounts:mfa-enroll",
            "accounts:mfa-enroll-confirm",
            "accounts:me",
            "accounts:password-change",
            "accounts:inv-inspect",
            "accounts:inv-accept",
            "accounts:pr-inspect",
            "accounts:pr-complete",
            "accounts:users",
            "audit:events",
        ]
        for name in names:
            self.assertTrue(reverse(name).startswith("/api/v1/"), name)
        uid = "0190c0de-0000-7000-8000-000000000000"
        for name in [
            "user",
            "user-role",
            "user-invitation",
            "user-suspend",
            "user-reactivate",
            "user-password-reset",
            "user-mfa-reset",
            "user-sessions-revoke",
            "user-unlock",
            "user-audit",
        ]:
            self.assertIn(uid, reverse(f"accounts:{name}", kwargs={"user_id": uid}))


class CsrfAndEnvelopeTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_login_requires_csrf_token(self):
        client = APIClient(enforce_csrf_checks=True)
        with mock.patch.object(views.services, "begin_login") as begin:
            response = client.post(
                reverse("accounts:login"),
                {"email": "a@example.com", "password": "x"},
                format="json",
            )
        self.assertEqual(response.status_code, 403)
        begin.assert_not_called()
        self.assertEqual(response.json()["error"]["code"], "permission_denied")

    def test_validation_errors_use_the_envelope(self):
        response = APIClient().post(
            reverse("accounts:login"), {"email": "not-an-email"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        body = response.json()["error"]
        self.assertEqual(body["code"], "validation_error")
        self.assertIn("email", body["fields"])
        self.assertIn("password", body["fields"])

    def test_failed_login_is_generic(self):
        with mock.patch.object(views.services, "begin_login", side_effect=AuthenticationFailed()):
            response = APIClient().post(
                reverse("accounts:login"),
                {"email": "a@example.com", "password": "wrong"},
                format="json",
            )
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"]["code"], "authentication_failed")
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_mfa_step_is_reported_without_user_data(self):
        result = LoginResult("mfa_required", SimpleNamespace(pk="x"))
        with mock.patch.object(views.services, "begin_login", return_value=result):
            response = APIClient().post(
                reverse("accounts:login"),
                {"email": "a@example.com", "password": "pw"},
                format="json",
            )
        self.assertEqual(response.json(), {"state": "mfa_required", "user": None})

    def test_login_is_rate_limited(self):
        with mock.patch.object(views.services, "begin_login", side_effect=AuthenticationFailed()):
            codes = [
                APIClient()
                .post(
                    reverse("accounts:login"),
                    {"email": "a@example.com", "password": "pw"},
                    format="json",
                )
                .status_code
                for _ in range(11)
            ]
        self.assertEqual(codes[:10], [401] * 10)
        self.assertEqual(codes[10], 429)

    def test_anonymous_cannot_reach_protected_endpoints(self):
        for name in ("accounts:users", "accounts:me", "audit:events"):
            response = APIClient().get(reverse(name))
            self.assertEqual(response.status_code, 403, name)
            self.assertEqual(response.json()["error"]["code"], "not_authenticated")


class PermissionClassTests(SimpleTestCase):
    def _request(self, perms, authenticated=True):
        user = SimpleNamespace(is_authenticated=authenticated, has_perm=lambda p: p in perms)
        request = APIRequestFactory().get("/")
        request.user = user
        return request

    def test_permissions_are_checked_by_codename(self):
        admin = self._request({"accounts.manage_users", "audit.view_auditevent"})
        agent = self._request({"accounts.access_agent_workspace"})
        self.assertTrue(CanManageUsers().has_permission(admin, None))
        self.assertTrue(CanViewAudit().has_permission(admin, None))
        self.assertFalse(CanManageUsers().has_permission(agent, None))
        self.assertFalse(CanViewAudit().has_permission(agent, None))
        self.assertTrue(CanUseAgentWorkspace().has_permission(agent, None))
        anon = self._request({"accounts.manage_users"}, authenticated=False)
        self.assertFalse(CanManageUsers().has_permission(anon, None))

    def test_every_user_management_view_requires_manage_users(self):
        for name in dir(views):
            obj = getattr(views, name)
            if (
                isinstance(obj, type)
                and name.startswith("User")
                and hasattr(obj, "permission_classes")
            ):
                if name in {"UserPagination"}:
                    continue
                self.assertIn(CanManageUsers, obj.permission_classes, name)


class AuditAppendOnlyTests(SimpleTestCase):
    def test_existing_events_cannot_be_changed_or_deleted(self):
        event = AuditEvent(action="x", actor_type="system", outcome="success")
        event._state.adding = False
        with self.assertRaises(AppendOnlyError):
            event.save()
        with self.assertRaises(AppendOnlyError):
            event.delete()
        with self.assertRaises(AppendOnlyError):
            AuditEvent.objects.all().update(action="y")
        with self.assertRaises(AppendOnlyError):
            AuditEvent.objects.all().delete()

    def test_record_strips_secret_metadata(self):
        from apps.audit import services

        with mock.patch.object(services.AuditEvent.objects, "create") as create:
            services.record("auth.login", metadata={"password": "p", "token": "t", "role": "agent"})
        kwargs = create.call_args.kwargs
        self.assertEqual(kwargs["metadata"], {"role": "agent"})
        self.assertEqual(kwargs["actor_type"], "anonymous")
        self.assertIsNone(kwargs["actor"])


class ManagementCommandTests(SimpleTestCase):
    def test_bootstrap_validates_input_before_touching_the_database(self):
        from django.core.management import CommandError, call_command

        with self.assertRaises(CommandError):
            call_command("bootstrap_super_admin", email="not-an-email", full_name="X")
        with self.assertRaises(CommandError):
            call_command("bootstrap_super_admin", email="owner@example.com", full_name="  ")

    def test_recovery_requires_confirmation(self):
        from django.core.management import CommandError, call_command

        with self.assertRaises(CommandError):
            call_command("recover_super_admin", email="owner@example.com")
