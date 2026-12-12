"""Regression tests for the Phase 2 final-review findings (fixed 2026-12-12).

B1 client IP / rate limiting, S1 account-level MFA lockout, S2 privileged recovery, S3
reactivation, deadlock ordering, lockout timing, stable pagination, native superusers, and the
PyOTP / QR-code enrollment. Offline: transactions and ORM managers are mocked, so no query
reaches any database (the real-database versions are in test_phase2_db.py, tag `cloud`).
"""

import base64
import contextlib
import hashlib
import hmac
import struct
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts import policy, selectors, services, totp
from apps.accounts.api import views
from apps.accounts.permissions import CanManageUsers
from apps.accounts.roles import AGENT, SUPER_ADMIN, role_of
from apps.core.errors import AuthenticationFailed
from apps.core.request_context import RequestContext, client_ip


def _no_transaction():
    return mock.patch.object(services.transaction, "atomic", contextlib.nullcontext)


def _user(role=AGENT, **extra):
    groups = [SimpleNamespace(name=role)] if role else []
    values = {
        "pk": "0190c0de-0000-7000-8000-000000000001",
        "email": "person@example.com",
        "is_active": True,
        "is_superuser": False,
        "is_staff": False,
        "suspended_at": None,
        "failed_login_count": 0,
        "locked_until": None,
        "groups": SimpleNamespace(all=lambda: groups),
        "save": mock.Mock(),
        "has_usable_password": lambda: True,
    }
    values.update(extra)
    return SimpleNamespace(**values)


def _manager_returning(user):
    """A mock `User.objects` whose select_for_update/filter/... chain ends in `user`."""
    chain = mock.MagicMock()
    chain.select_for_update.return_value = chain
    chain.filter.return_value = chain
    chain.prefetch_related.return_value = chain
    chain.first.return_value = user
    return chain


# --------------------------------------------------------------------------------------------
# B1: client IP and rate limiting
# --------------------------------------------------------------------------------------------
class ClientIpTests(SimpleTestCase):
    def test_forwarded_header_is_ignored_without_trusted_proxies(self):
        meta = {"REMOTE_ADDR": "203.0.113.7", "HTTP_X_FORWARDED_FOR": "198.51.100.1"}
        self.assertEqual(client_ip(meta, 0), "203.0.113.7")

    def test_only_the_trusted_hop_is_used(self):
        # Client sent a fake "1.2.3.4"; nginx appended the address it actually saw.
        meta = {"REMOTE_ADDR": "127.0.0.1", "HTTP_X_FORWARDED_FOR": "1.2.3.4, 198.51.100.9"}
        self.assertEqual(client_ip(meta, 1), "198.51.100.9")
        self.assertEqual(client_ip(meta, 2), "1.2.3.4")

    def test_invalid_or_missing_hops_fall_back_to_remote_addr(self):
        self.assertEqual(
            client_ip({"REMOTE_ADDR": "127.0.0.1", "HTTP_X_FORWARDED_FOR": "evil"}, 1), "127.0.0.1"
        )
        self.assertEqual(client_ip({"REMOTE_ADDR": "127.0.0.1"}, 1), "127.0.0.1")
        self.assertIsNone(client_ip({"REMOTE_ADDR": "not-an-ip"}, 0))

    def test_audit_context_uses_the_same_rule(self):
        request = SimpleNamespace(
            META={"REMOTE_ADDR": "203.0.113.7", "HTTP_X_FORWARDED_FOR": "198.51.100.1"},
            request_id="abc12345",
        )
        self.assertEqual(RequestContext.from_request(request).ip_address, "203.0.113.7")


class ThrottleSpoofingTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def _attempts(self, forwarded_values, remote="203.0.113.7"):
        codes = []
        with mock.patch.object(views.services, "begin_login", side_effect=AuthenticationFailed()):
            for value in forwarded_values:
                response = APIClient().post(
                    reverse("accounts:login"),
                    {"email": "a@example.com", "password": "pw"},
                    format="json",
                    REMOTE_ADDR=remote,
                    HTTP_X_FORWARDED_FOR=value,
                )
                codes.append(response.status_code)
        return codes

    def test_rotating_forwarded_for_does_not_bypass_the_limit(self):
        codes = self._attempts([f"10.0.0.{i}" for i in range(11)])
        self.assertEqual(codes[:10], [401] * 10)
        self.assertEqual(codes[10], 429)

    @override_settings(FTEC_TRUSTED_PROXY_COUNT=1)
    def test_behind_a_proxy_spoofed_left_entries_do_not_help(self):
        values = [f"10.0.0.{i}, 198.51.100.9" for i in range(11)]
        codes = self._attempts(values, remote="127.0.0.1")
        self.assertEqual(codes[10], 429)

    @override_settings(FTEC_TRUSTED_PROXY_COUNT=1)
    def test_behind_a_proxy_real_clients_are_limited_separately(self):
        first = self._attempts(["198.51.100.1"] * 10, remote="127.0.0.1")
        second = self._attempts(["198.51.100.2"], remote="127.0.0.1")
        self.assertEqual(first, [401] * 10)
        self.assertEqual(second, [401])


# --------------------------------------------------------------------------------------------
# S1: MFA failures count against the account; a locked account ends every open challenge
# --------------------------------------------------------------------------------------------
class MfaAccountLockoutTests(SimpleTestCase):
    def _request(self):
        pending = {
            "user_id": "u",
            "started": timezone.now().timestamp(),
            "attempts": 0,
            "stage": "verify",
        }
        return SimpleNamespace(session={services.PENDING_LOGIN_KEY: pending})

    def test_wrong_codes_in_parallel_challenges_share_one_counter(self):
        user = _user(SUPER_ADMIN)
        challenges = [self._request() for _ in range(5)]
        context = RequestContext()
        with mock.patch.object(services, "record"):
            for request in challenges:  # one wrong code in each of five parallel challenges
                pending = request.session[services.PENDING_LOGIN_KEY]
                services._mfa_failure(request, user, pending, context)
        self.assertTrue(policy.is_locked(user.locked_until, timezone.now()))
        # A sixth challenge started earlier is now rejected before any code is checked.
        late = self._request()
        with (
            mock.patch.object(services.User, "objects", _manager_returning(user)),
            self.assertRaises(services.LoginStepExpired),
        ):
            services._pending_user(late, stage="verify")
        self.assertNotIn(services.PENDING_LOGIN_KEY, late.session)

    def test_each_wrong_code_is_audited_as_mfa_failure(self):
        user = _user(SUPER_ADMIN)
        request = self._request()
        with mock.patch.object(services, "record") as record:
            services._mfa_failure(
                request, user, request.session[services.PENDING_LOGIN_KEY], RequestContext()
            )
        self.assertEqual(record.call_args_list[0].args[0], "auth.mfa_failed")
        self.assertEqual(user.failed_login_count, 1)


# --------------------------------------------------------------------------------------------
# S2: no in-app password/MFA recovery for privileged accounts
# --------------------------------------------------------------------------------------------
class PrivilegedRecoveryTests(SimpleTestCase):
    actor = SimpleNamespace(pk="0190c0de-0000-7000-8000-0000000000aa", is_authenticated=True)

    def test_password_reset_for_a_super_admin_is_refused_and_audited(self):
        target = _user(SUPER_ADMIN)
        with (
            _no_transaction(),
            mock.patch.object(services, "_lock_user", return_value=target),
            mock.patch.object(services, "_is_privileged", return_value=True),
            mock.patch.object(services, "_issue_password_reset") as issue,
            mock.patch.object(services, "record") as record,
            self.assertRaises(services.PrivilegedRecoveryForbidden),
        ):
            services.issue_password_reset(self.actor, target.pk, context=RequestContext())
        issue.assert_not_called()
        self.assertEqual(record.call_args.args[0], "accounts.privileged_recovery_denied")

    def test_mfa_reset_for_a_privileged_account_is_refused(self):
        target = _user(AGENT)  # e.g. a demoted former Super Admin
        with (
            _no_transaction(),
            mock.patch.object(services, "_lock_user", return_value=target),
            mock.patch.object(services, "_is_privileged", return_value=True),
            mock.patch.object(services, "_reset_mfa_locked") as reset,
            mock.patch.object(services, "record"),
            self.assertRaises(services.PrivilegedRecoveryForbidden),
        ):
            services.reset_mfa(self.actor, target.pk, context=RequestContext())
        reset.assert_not_called()

    def test_agents_can_still_receive_recovery_links(self):
        target = _user(AGENT)
        issued = (SimpleNamespace(expires_at=timezone.now()), "raw-token")
        with (
            _no_transaction(),
            mock.patch.object(services, "_lock_user", return_value=target),
            mock.patch.object(services, "_is_privileged", return_value=False),
            mock.patch.object(services, "_issue_password_reset", return_value=issued),
        ):
            link = services.issue_password_reset(self.actor, target.pk, context=RequestContext())
        self.assertTrue(link.path.startswith("/reset-password#token="))

    def test_privileged_covers_current_and_former_super_admins(self):
        devices = mock.MagicMock()
        devices.filter.return_value.exists.return_value = False
        with (
            mock.patch.object(selectors.MfaDevice, "objects", devices),
            mock.patch.object(selectors, "has_held_role", return_value=False),
        ):
            self.assertTrue(selectors.is_privileged(_user(SUPER_ADMIN)))
            self.assertFalse(selectors.is_privileged(_user(AGENT)))
        with (
            mock.patch.object(selectors.MfaDevice, "objects", devices),
            mock.patch.object(selectors, "has_held_role", return_value=True),
        ):
            self.assertTrue(selectors.is_privileged(_user(AGENT)), "demoted Super Admin")
        devices.filter.return_value.exists.return_value = True
        with mock.patch.object(selectors.MfaDevice, "objects", devices):
            self.assertTrue(selectors.is_privileged(_user(AGENT)), "ever had an MFA device")


# --------------------------------------------------------------------------------------------
# S3: reactivating a never-activated account
# --------------------------------------------------------------------------------------------
class ReactivationTests(SimpleTestCase):
    actor = SimpleNamespace(pk="a", is_authenticated=True)

    def _reactivate(self, user):
        with (
            _no_transaction(),
            mock.patch.object(services, "_serialize_privileged_changes"),
            mock.patch.object(services, "_lock_user", return_value=user),
            mock.patch.object(services, "record") as record,
        ):
            services.reactivate_user(self.actor, user.pk, context=RequestContext())
        return record.call_args.kwargs["metadata"]

    def test_never_activated_account_returns_to_the_invitation_state(self):
        user = _user(
            AGENT, is_active=False, suspended_at=timezone.now(), has_usable_password=lambda: False
        )
        metadata = self._reactivate(user)
        self.assertFalse(user.is_active)
        self.assertIsNone(user.suspended_at)
        self.assertEqual(metadata, {"state": "awaiting_invitation"})

    def test_activated_account_becomes_active(self):
        user = _user(AGENT, is_active=False, suspended_at=timezone.now())
        self.assertEqual(self._reactivate(user), {"state": "active"})
        self.assertTrue(user.is_active)


# --------------------------------------------------------------------------------------------
# Deadlocks: every privileged change takes the advisory lock before any row lock
# --------------------------------------------------------------------------------------------
class LockOrderTests(SimpleTestCase):
    class Stop(Exception):
        pass

    def test_advisory_lock_is_taken_first(self):
        actor = SimpleNamespace(pk="actor", is_authenticated=True)
        calls = {
            "suspend_user": lambda: services.suspend_user(actor, "t", context=RequestContext()),
            "reactivate_user": lambda: services.reactivate_user(
                actor, "t", context=RequestContext()
            ),
            "change_role": lambda: services.change_role(
                actor, "t", SUPER_ADMIN, context=RequestContext()
            ),
        }
        for name, call in calls.items():
            order = mock.Mock()
            order._lock_user.side_effect = self.Stop
            with (
                _no_transaction(),
                mock.patch.object(services, "_role_group"),
                mock.patch.object(
                    services, "_serialize_privileged_changes", order._serialize_privileged_changes
                ),
                mock.patch.object(services, "_lock_user", order._lock_user),
                self.assertRaises(self.Stop),
            ):
                call()
            names = [c[0] for c in order.mock_calls]
            self.assertEqual(names[:2], ["_serialize_privileged_changes", "_lock_user"], name)

    def test_advisory_lock_sql(self):
        connection = mock.MagicMock()
        with mock.patch.object(services, "connection", connection):
            services._serialize_privileged_changes()
        cursor = connection.cursor.return_value.__enter__.return_value
        sql, params = cursor.execute.call_args.args
        self.assertEqual(sql, "SELECT pg_advisory_xact_lock(%s)")
        self.assertEqual(params, [services.PRIVILEGED_CHANGE_LOCK_ID])
        self.assertLess(services.PRIVILEGED_CHANGE_LOCK_ID, 2**63)


# --------------------------------------------------------------------------------------------
# Lockout timing: the password is hashed on every path
# --------------------------------------------------------------------------------------------
class LoginTimingTests(SimpleTestCase):
    def test_locked_account_still_verifies_the_password(self):
        locked = _user(AGENT, locked_until=timezone.now() + timedelta(minutes=10))
        request = SimpleNamespace(META={"REMOTE_ADDR": "203.0.113.7"}, session={})
        with (
            _no_transaction(),
            mock.patch.object(services.User, "objects", _manager_returning(locked)),
            mock.patch.object(services, "_check_password", return_value=True) as check,
            mock.patch.object(services, "record") as record,
            self.assertRaises(AuthenticationFailed),
        ):
            services.begin_login(request, "person@example.com", "right-password")
        check.assert_called_once()
        self.assertEqual(record.call_args.kwargs["metadata"], {"reason": "locked"})

    def test_unusable_password_is_hashed_anyway(self):
        user = _user(AGENT, has_usable_password=lambda: False)
        with mock.patch.object(services.User, "set_password", autospec=True) as hashing:
            self.assertFalse(services._check_password(user, "anything"))
        hashing.assert_called_once()


# --------------------------------------------------------------------------------------------
# Stable pagination; native superusers
# --------------------------------------------------------------------------------------------
class PaginationTests(SimpleTestCase):
    def test_employee_list_has_a_unique_tie_breaker(self):
        self.assertEqual(views.UserPagination.ordering, ("-date_joined", "-id"))


class NativeSuperuserTests(SimpleTestCase):
    def test_superuser_or_staff_flags_mean_no_application_role(self):
        self.assertIsNone(role_of(_user(SUPER_ADMIN, is_superuser=True)))
        self.assertIsNone(role_of(_user(AGENT, is_staff=True)))
        self.assertEqual(role_of(_user(AGENT)), AGENT)

    def test_superuser_fails_permission_checks_despite_has_perm(self):
        request = SimpleNamespace(
            user=SimpleNamespace(
                is_authenticated=True, is_superuser=True, is_staff=True, has_perm=lambda p: True
            )
        )
        self.assertFalse(CanManageUsers().has_permission(request, None))

    def test_superuser_cannot_be_created(self):
        with self.assertRaises(NotImplementedError):
            services.User.objects.create_superuser("root@example.com", "Root", "x" * 20)

    def test_superuser_session_is_rejected(self):
        session = SimpleNamespace(pk="s", last_seen_at=timezone.now(), mfa_verified=True)
        sessions = mock.MagicMock()
        sessions.filter.return_value.first.return_value = session
        with (
            _no_transaction(),
            mock.patch.object(services.UserSession, "objects", sessions),
        ):
            result = services.validate_active_session(_user(AGENT, is_superuser=True), "key")
        self.assertIsNone(result)
        sessions.filter.return_value.update.assert_called_once()


# --------------------------------------------------------------------------------------------
# PyOTP compatibility and QR enrollment
# --------------------------------------------------------------------------------------------
def _reference_hotp(secret: str, counter: int) -> str:
    """The previous standard-library implementation (RFC 4226), kept to prove compatibility."""
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    value = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(value % 10**6).zfill(6)


class PyOtpCompatibilityTests(SimpleTestCase):
    def test_codes_match_the_previous_implementation(self):
        for _ in range(20):
            secret = totp.generate_secret()
            for counter in (0, 1, 59_000_000, 61_234_567):
                self.assertEqual(totp.hotp(secret, counter), _reference_hotp(secret, counter))

    def test_replay_protection_still_applies(self):
        secret = totp.generate_secret()
        now = 1_800_000_000.0
        step = totp.counter_at(now)
        code = totp.hotp(secret, step)
        self.assertEqual(totp.verify(secret, code, now=now), step)
        self.assertIsNone(totp.verify(secret, code, now=now, last_used_counter=step))


class QrEnrollmentTests(SimpleTestCase):
    def test_qr_is_generated_locally_as_svg(self):
        uri = totp.provisioning_uri(totp.generate_secret(), "admin@example.com")
        with mock.patch("socket.socket", side_effect=AssertionError("network used")):
            svg = totp.qr_svg(uri)
        self.assertTrue(svg.startswith("<svg"))
        self.assertNotIn("<script", svg.lower())
        self.assertNotIn("http://", svg.replace("http://www.w3.org/2000/svg", ""))
        self.assertNotIn("https://", svg)

    def test_qr_encodes_the_provisioning_uri(self):
        with mock.patch.object(totp.qrcode, "make") as make:
            totp.qr_svg("otpauth://totp/x?secret=ABC")
        self.assertEqual(make.call_args.args[0], "otpauth://totp/x?secret=ABC")

    def test_enrollment_endpoint_returns_qr_and_manual_key(self):
        start = services.EnrollmentStart("SECRET", "otpauth://totp/x", "<svg></svg>")
        with mock.patch.object(views.services, "start_mfa_enrollment", return_value=start):
            response = APIClient().post(reverse("accounts:mfa-enroll"), {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"secret": "SECRET", "provisioning_uri": "otpauth://totp/x", "qr_svg": "<svg></svg>"},
        )
        self.assertEqual(response["Cache-Control"], "no-store")


# --------------------------------------------------------------------------------------------
# Local preview: insecure cookies only for loopback hosts
# --------------------------------------------------------------------------------------------
class LoopbackCheckTests(SimpleTestCase):
    def _issues(self, hosts):
        from apps.core.checks import environment_checks

        with override_settings(
            FTEC_ENVIRONMENT="development",
            SESSION_COOKIE_SECURE=False,
            ALLOWED_HOSTS=hosts,
            FTEC_MFA_ENCRYPTION_KEY="k",
        ):
            return [issue.id for issue in environment_checks(None)]

    def test_http_cookies_refused_for_public_hosts(self):
        self.assertIn("core.E003", self._issues(["app.example.com", "localhost"]))

    def test_http_cookies_allowed_for_loopback_only(self):
        self.assertNotIn("core.E003", self._issues(["localhost", "127.0.0.1"]))
