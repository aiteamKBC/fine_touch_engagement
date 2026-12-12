"""Foundation tests: health endpoint, configuration baseline, Celery wiring.

Classes tagged "cloud" need the isolated cloud test database (and Redis where noted); they are
BLOCKED until it is provisioned (T015 rev. 2026-12-12). Run the offline subset with
`--exclude-tag=cloud`.
"""

import os
import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings, tag
from django.urls import reverse
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate

from apps.accounts import selectors
from apps.accounts.permissions import IsMfaVerifiedSuperAdmin
from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.core import services
from apps.core.api import views
from apps.core.tasks import ping
from config.env import neon_endpoint_id


@tag("cloud")
class HealthEndpointTests(TestCase):
    url = "/api/v1/health/"

    def test_reverse(self):
        self.assertEqual(reverse("core:health"), self.url)

    @unittest.skipUnless(
        settings.REDIS_URL, "BLOCKED: no isolated test Redis (FTEC_TEST_REDIS_URL)"
    )
    def test_healthy_against_cloud_services(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        # Public probe: overall state only (owner decision 2026-12-12).
        self.assertEqual(response.json(), {"status": "ok"})
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_public_and_sets_no_cookies(self):
        with mock.patch.object(services, "_check_redis", return_value=services.OK):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.cookies), 0)

    def test_degraded_when_redis_unavailable(self):
        with mock.patch.object(services, "_check_redis", return_value=services.UNAVAILABLE):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "degraded"}, "no dependency names leak")

    def test_degraded_when_database_unavailable(self):
        with mock.patch.object(services, "_check_database", return_value=services.UNAVAILABLE):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "degraded"}, "no dependency names leak")

    def test_redis_check_reports_failure_without_leaking_details(self):
        # Deliberately unreachable address: exercises the failure path, uses no service.
        with (
            self.settings(REDIS_URL="redis://127.0.0.1:1/0"),
            self.assertLogs("apps.core.services", level="ERROR") as logs,
        ):
            self.assertEqual(services._check_redis(), services.UNAVAILABLE)
        self.assertIn("redis unavailable", logs.output[0])

    def test_post_not_allowed(self):
        self.assertEqual(self.client.post(self.url).status_code, 405)

    def test_no_self_registration_or_admin_routes(self):
        # B011: no public self-registration; Django admin is not installed.
        for path in ("/api/v1/auth/register/", "/admin/", "/api/v1/users/"):
            self.assertEqual(self.client.get(path).status_code, 404, path)


def _report(database=services.OK, redis=services.OK):
    return services.HealthReport(
        checks={"database": database, "redis": redis},
        version="9.9.9-test",
        time=datetime(2026, 12, 12, 10, 0, tzinfo=UTC),
    )


class PublicHealthProbeTests(SimpleTestCase):
    """The public probe exposes only the overall state (owner decision 2026-12-12)."""

    url = "/api/v1/health/"

    def test_healthy_probe_reveals_only_status(self):
        with mock.patch.object(views, "check_health", return_value=_report()):
            response = APIClient().get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})
        self.assertNotIn(b"9.9.9-test", response.content)
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertEqual(len(response.cookies), 0)

    def test_degraded_probe_reveals_no_dependency_details(self):
        report = _report(redis=services.NOT_CONFIGURED)
        with mock.patch.object(views, "check_health", return_value=report):
            response = APIClient().get(self.url)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "degraded"})
        for leak in (b"redis", b"database", b"not_configured", b"version", b"time"):
            self.assertNotIn(leak, response.content)


def _user(role, **extra):
    groups = [SimpleNamespace(name=role)] if role else []
    values = {
        "pk": "0190c0de-0000-7000-8000-000000000002",
        "is_authenticated": True,
        "is_active": True,
        "is_superuser": False,
        "is_staff": False,
        "groups": SimpleNamespace(all=lambda: groups),
    }
    values.update(extra)
    return SimpleNamespace(**values)


class SystemStatusAccessTests(SimpleTestCase):
    """Detailed diagnostics: MFA-verified Super Admins only, enforced by the backend."""

    url = "/api/v1/system/status/"

    def _get(self, user, *, mfa_verified, report=None):
        request = APIRequestFactory().get(self.url)
        request.session = SimpleNamespace(session_key="k" * 32)
        force_authenticate(request, user=user)
        with (
            mock.patch.object(selectors, "session_is_mfa_verified", return_value=mfa_verified),
            mock.patch.object(views, "check_health", return_value=report or _report()),
        ):
            return views.SystemStatusView.as_view()(request)

    def test_reverse(self):
        self.assertEqual(reverse("core:system-status"), self.url)

    def test_anonymous_is_refused(self):
        response = APIClient().get(self.url)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"]["code"], "not_authenticated")
        self.assertNotIn(b"database", response.content)

    def test_agent_is_refused(self):
        response = self._get(_user(AGENT), mfa_verified=True)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data["error"]["code"], "permission_denied")
        self.assertNotIn("checks", response.data)

    def test_super_admin_without_mfa_verified_session_is_refused(self):
        response = self._get(_user(SUPER_ADMIN), mfa_verified=False)
        self.assertEqual(response.status_code, 403)

    def test_native_superuser_or_staff_is_refused(self):
        for flags in ({"is_superuser": True}, {"is_staff": True}):
            response = self._get(_user(SUPER_ADMIN, **flags), mfa_verified=True)
            self.assertEqual(response.status_code, 403, flags)

    def test_account_without_role_is_refused(self):
        self.assertEqual(self._get(_user(None), mfa_verified=True).status_code, 403)

    def test_mfa_verified_super_admin_gets_the_detailed_report(self):
        response = self._get(_user(SUPER_ADMIN), mfa_verified=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data,
            {
                "status": "ok",
                "checks": {"database": "ok", "redis": "ok"},
                "version": "9.9.9-test",
                "time": "2026-12-12T10:00:00Z",
            },
        )
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_degraded_detail_is_still_a_report(self):
        report = _report(redis=services.UNAVAILABLE)
        response = self._get(_user(SUPER_ADMIN), mfa_verified=True, report=report)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["checks"]["redis"], "unavailable")

    def test_only_the_minimal_probe_is_public(self):
        self.assertEqual(views.SystemStatusView.permission_classes, [IsMfaVerifiedSuperAdmin])
        self.assertEqual(views.HealthView.authentication_classes, [])

    def test_session_selector_requires_live_mfa_verified_session(self):
        self.assertFalse(selectors.session_is_mfa_verified(_user(SUPER_ADMIN), None))
        with mock.patch.object(selectors.UserSession, "objects") as manager:
            manager.filter.return_value.exists.return_value = True
            self.assertTrue(selectors.session_is_mfa_verified("u", "key"))
        manager.filter.assert_called_once_with(
            user="u", session_key="key", revoked_at__isnull=True, mfa_verified=True
        )


class RedisNotConfiguredTests(SimpleTestCase):
    @override_settings(REDIS_URL=None)
    def test_unconfigured_redis_is_reported_not_replaced(self):
        self.assertEqual(services._check_redis(), services.NOT_CONFIGURED)
        with mock.patch.object(services, "_check_database", return_value=services.OK):
            report = services.check_health()
        self.assertFalse(report.healthy)
        self.assertEqual(report.as_dict()["checks"]["redis"], "not_configured")


class ConfigurationBaselineTests(SimpleTestCase):
    def test_time_and_language_defaults(self):
        self.assertTrue(settings.USE_TZ)
        self.assertEqual(settings.TIME_ZONE, "Africa/Cairo")
        self.assertEqual(settings.LANGUAGE_CODE, "ar")
        self.assertEqual([code for code, _ in settings.LANGUAGES], ["ar", "en"])

    def test_security_baseline(self):
        self.assertTrue(settings.PASSWORD_HASHERS[0].endswith("Argon2PasswordHasher"))
        self.assertEqual(settings.SESSION_ENGINE, "django.contrib.sessions.backends.db")
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, "Lax")
        self.assertEqual(
            settings.REST_FRAMEWORK["DEFAULT_PERMISSION_CLASSES"],
            ["rest_framework.permissions.IsAuthenticated"],
        )
        self.assertNotIn("django.contrib.admin", settings.INSTALLED_APPS)

    def test_tests_run_only_in_the_isolated_test_environment(self):
        self.assertEqual(settings.FTEC_ENVIRONMENT, "test")
        db = settings.DATABASES["default"]
        if settings.FTEC_TEST_DATABASE_CONFIGURED:
            self.assertEqual(db["ENGINE"], "django.db.backends.postgresql")
            self.assertTrue(db["HOST"].endswith(".neon.tech"))
            development_endpoint = os.environ.get("FTEC_DATABASE_NEON_ENDPOINT_ID")
            self.assertNotEqual(neon_endpoint_id(db["HOST"]), development_endpoint)
        else:
            # No silent fallback: Django's dummy backend fails on any database use.
            self.assertEqual(db["ENGINE"], "django.db.backends.dummy")


class CeleryWiringTests(SimpleTestCase):
    def test_ping_task_runs_eagerly(self):
        self.assertEqual(ping.delay().get(timeout=5), "pong")
