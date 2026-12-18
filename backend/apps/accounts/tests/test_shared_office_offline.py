"""Shared office network and session findings (owner prompt "Master Implementation, Remediation &
Operational Readiness", 2026-12-18): sign-in limits per address and per account, lockout per
account and source plus account-wide (S-03), idle timeout not extended by background requests
(S-02) and reset links revoked by a role change (S-04).

Offline: the cache is Django's in-memory cache; every database call is mocked.
"""

from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts import middleware, policy, services
from apps.accounts.api import views
from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.accounts.tests.test_review_fixes_offline import _user
from apps.core.errors import AuthenticationFailed
from apps.core.request_context import RequestContext


class OfficeSignInLimitTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def attempt(self, email, remote="203.0.113.7"):
        with mock.patch.object(views.services, "begin_login", side_effect=AuthenticationFailed()):
            return (
                APIClient()
                .post(
                    reverse("accounts:login"),
                    {"email": email, "password": "pw"},
                    format="json",
                    REMOTE_ADDR=remote,
                )
                .status_code
            )

    def test_many_employees_behind_one_address_can_sign_in(self):
        codes = [self.attempt(f"employee{i}@example.com") for i in range(30)]
        self.assertEqual(codes, [401] * 30)

    def test_one_account_from_one_address_is_still_limited(self):
        codes = [self.attempt("same@example.com") for _ in range(11)]
        self.assertEqual(codes[:10], [401] * 10)
        self.assertEqual(codes[10], 429)
        # Another employee at the same office is not affected.
        self.assertEqual(self.attempt("colleague@example.com"), 401)


class SourceLockoutTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        patcher = mock.patch.object(services, "record")
        self.record = patcher.start()
        self.addCleanup(patcher.stop)

    def test_guessing_from_one_address_locks_that_address_only(self):
        user = _user(AGENT)
        attacker = RequestContext(ip_address="198.51.100.9")
        office = RequestContext(ip_address="203.0.113.7")
        for _ in range(policy.LOCKOUT_THRESHOLD):
            services._register_failure(user, attacker, "bad_password")
        self.assertTrue(services.source_locked(user, attacker))
        self.assertFalse(services.source_locked(user, office))
        self.assertIsNone(user.locked_until)  # the employee can still sign in from the office
        self.assertEqual(self.record.call_args.kwargs["metadata"], {"scope": "source"})

    def test_guessing_spread_over_addresses_locks_the_account(self):
        user = _user(AGENT)
        for i in range(policy.ACCOUNT_LOCKOUT_THRESHOLD):
            services._register_failure(user, RequestContext(ip_address=f"10.0.{i}.1"), "x")
        self.assertTrue(policy.is_locked(user.locked_until, timezone.now()))

    def test_a_successful_sign_in_clears_the_source_counter(self):
        user = _user(AGENT)
        context = RequestContext(ip_address="203.0.113.7")
        for _ in range(policy.LOCKOUT_THRESHOLD - 1):
            services._register_failure(user, context, "bad_password")
        services._clear_source_failures(user, context)
        services._register_failure(user, context, "bad_password")
        self.assertFalse(services.source_locked(user, context))

    def test_wrong_mfa_codes_lock_the_account_at_the_b013_threshold(self):
        user = _user(SUPER_ADMIN)
        for i in range(policy.LOCKOUT_THRESHOLD):
            request = SimpleNamespace(session={})
            pending = {"attempts": 0}
            services._mfa_failure(request, user, pending, RequestContext(ip_address=f"10.1.{i}.1"))
        self.assertTrue(policy.is_locked(user.locked_until, timezone.now()))


class IdleActivityTests(SimpleTestCase):
    def session(self, seen_ago):
        now = timezone.now()
        return SimpleNamespace(
            pk=1,
            last_seen_at=now - seen_ago,
            expires_at=now + timedelta(hours=1),
            mfa_verified=True,
        )

    def check(self, *, activity, seen_ago=timedelta(minutes=5)):
        session = self.session(seen_ago)
        manager = mock.MagicMock()
        manager.filter.return_value.first.return_value = session
        with (
            mock.patch.object(services.UserSession, "objects", manager),
            mock.patch.object(services, "role_of", return_value=SUPER_ADMIN),
        ):
            result = services.validate_active_session(_user(SUPER_ADMIN), "key", activity=activity)
        return result, manager

    def test_background_requests_do_not_extend_the_idle_timeout(self):
        result, manager = self.check(activity=False)
        self.assertIsNotNone(result)
        manager.filter.return_value.update.assert_not_called()

    def test_employee_activity_extends_it(self):
        _result, manager = self.check(activity=True)
        manager.filter.return_value.update.assert_called_once()

    def test_idle_screen_still_expires(self):
        with mock.patch.object(services, "record"), mock.patch.object(services, "transaction"):
            result, _manager = self.check(activity=False, seen_ago=timedelta(minutes=31))
        self.assertIsNone(result)

    def test_middleware_reads_the_idle_marker(self):
        user = SimpleNamespace(is_authenticated=True)
        for header, expected in ((policy.CLIENT_IDLE_VALUE, False), (None, True)):
            headers = {policy.CLIENT_IDLE_HEADER: header} if header else {}
            request = SimpleNamespace(
                user=user, session=SimpleNamespace(session_key="k"), headers=headers
            )
            with mock.patch.object(
                middleware, "validate_active_session", return_value=object()
            ) as check:
                middleware.SessionEnforcementMiddleware(lambda r: "ok")(request)
            self.assertEqual(check.call_args.kwargs["activity"], expected)


class RoleChangeResetTests(SimpleTestCase):
    def test_open_reset_links_are_revoked_when_the_role_changes(self):
        user = _user(AGENT)
        resets = mock.MagicMock()
        with (
            mock.patch.object(services, "transaction"),
            mock.patch.object(services, "_role_group", return_value=SimpleNamespace(name="x")),
            mock.patch.object(services, "_serialize_privileged_changes"),
            mock.patch.object(services, "_lock_user", return_value=user),
            mock.patch.object(services, "role_of", return_value=AGENT),
            mock.patch.object(services, "_revoke_sessions"),
            mock.patch.object(services, "record"),
            mock.patch.object(services.PasswordReset, "objects", resets),
        ):
            user.groups = mock.MagicMock()
            services.change_role(_user(SUPER_ADMIN, pk="other"), user.pk, SUPER_ADMIN, context=None)
        resets.select_for_update.return_value.filter.assert_called_once()
        resets.select_for_update.return_value.filter.return_value.update.assert_called_once()
