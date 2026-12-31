"""Database-backed Phase 2 tests (tag `cloud`).

They create and roll back records, so they must run only against an isolated test database
(`FTEC_TEST_DATABASE_URL`). Under the owner decision of 2026-12-12 no separate Neon test
database exists, so these tests are reported as BLOCKED and never run against the primary
database (the test runner refuses).
"""

import threading
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.db import connection
from django.test import TestCase, TransactionTestCase, tag
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts import crypto, services, totp
from apps.accounts.models import (
    Invitation,
    MfaDevice,
    PasswordReset,
    RevokedReason,
    User,
    UserSession,
)
from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.audit.models import AuditEvent
from apps.core.request_context import RequestContext

STRONG = "Correct-Horse-Battery-9"
CTX = RequestContext(ip_address="127.0.0.1", request_id="test")


def make_user(email, role, *, active=True, password=STRONG):
    user = User.objects.create_user(email, email.split("@")[0], password)
    user.is_active = active
    user.save()
    user.groups.set([Group.objects.get(name=role)])
    return user


def token_from(path):
    return path.split("#token=", 1)[1]


@tag("cloud")
class InvitationLifecycleTests(TestCase):
    def setUp(self):
        self.admin = make_user("admin@example.com", SUPER_ADMIN)

    def test_create_user_issues_single_open_invitation_and_audits(self):
        issued = services.create_user(
            self.admin, email="Agent@Example.com", full_name="Agent", role=AGENT, context=CTX
        )
        user = issued.user
        self.assertEqual(user.email, "agent@example.com")
        self.assertFalse(user.is_active)
        self.assertFalse(user.has_usable_password())
        self.assertEqual(Invitation.objects.filter(user=user).count(), 1)
        raw = token_from(issued.path)
        self.assertFalse(Invitation.objects.filter(token_hash=raw).exists(), "raw token not stored")
        actions = set(AuditEvent.objects.values_list("action", flat=True))
        self.assertLessEqual({"accounts.user_created", "accounts.invitation_issued"}, actions)

    def test_duplicate_email_is_a_conflict(self):
        services.create_user(
            self.admin, email="a@example.com", full_name="A", role=AGENT, context=CTX
        )
        with self.assertRaises(services.Conflict):
            services.create_user(
                self.admin, email="A@example.com", full_name="A", role=AGENT, context=CTX
            )

    def test_reissue_revokes_previous_link(self):
        first = services.create_user(
            self.admin, email="a@example.com", full_name="A", role=AGENT, context=CTX
        )
        second = services.reissue_invitation(self.admin, first.user.pk, context=CTX)
        with self.assertRaises(services.InvalidLink):
            services.inspect_invitation(token_from(first.path))
        self.assertEqual(services.inspect_invitation(token_from(second.path)), first.user)

    def test_accept_activates_once(self):
        issued = services.create_user(
            self.admin, email="a@example.com", full_name="A", role=AGENT, context=CTX
        )
        raw = token_from(issued.path)
        user = services.accept_invitation(None, raw, STRONG)
        self.assertTrue(user.is_active)
        self.assertTrue(user.check_password(STRONG))
        with self.assertRaises(services.InvalidLink):
            services.accept_invitation(None, raw, STRONG)

    def test_expired_and_weak_password(self):
        issued = services.create_user(
            self.admin, email="a@example.com", full_name="A", role=AGENT, context=CTX
        )
        raw = token_from(issued.path)
        with self.assertRaises(services.DomainError) as ctx:
            services.accept_invitation(None, raw, "short")
        self.assertEqual(ctx.exception.code, "weak_password")
        Invitation.objects.filter(user=issued.user).update(
            created_at=timezone.now() - timedelta(days=3),
            expires_at=timezone.now() - timedelta(days=1),
        )
        with self.assertRaises(services.InvalidLink):
            services.accept_invitation(None, raw, STRONG)


@tag("cloud")
class AuthenticationFlowTests(TestCase):
    def setUp(self):
        # The sign-in throttle counts in the process-wide cache; start every test from zero.
        cache.clear()
        self.client = APIClient()
        self.agent = make_user("agent@example.com", AGENT)
        self.admin = make_user("admin@example.com", SUPER_ADMIN)
        self.client.get(reverse("accounts:session"))

    def login(self, email, password=STRONG, client=None):
        return (client or self.client).post(
            reverse("accounts:login"), {"email": email, "password": password}, format="json"
        )

    def test_agent_signs_in_without_mfa_and_sees_own_payload(self):
        response = self.login("agent@example.com")
        self.assertEqual(response.json()["state"], "authenticated")
        me = self.client.get(reverse("accounts:me")).json()
        self.assertEqual(me["role"], AGENT)
        self.assertEqual(self.client.get(reverse("accounts:users")).status_code, 403)

    def test_lockout_after_five_failures(self):
        for _ in range(5):
            self.assertEqual(self.login("agent@example.com", "wrong").status_code, 401)
        self.agent.refresh_from_db()
        self.assertIsNotNone(self.agent.locked_until)
        self.assertEqual(self.login("agent@example.com").status_code, 401, "locked even if correct")

    def _device(self):
        client = APIClient()
        client.get(reverse("accounts:session"))
        return client

    def _active(self, user):
        return UserSession.objects.filter(user=user, revoked_at=None)

    def test_web_and_mobile_sessions_coexist(self):
        # B013 revision 2026-12-31: a second device no longer signs the first one out.
        web, mobile = self._device(), self._device()
        self.assertEqual(self.login("agent@example.com", client=web).status_code, 200)
        self.assertEqual(self.login("agent@example.com", client=mobile).status_code, 200)
        self.assertEqual(self._active(self.agent).count(), 2)
        self.assertEqual(sorted(self._active(self.agent).values_list("slot", flat=True)), [1, 2])
        self.assertEqual(web.get(reverse("accounts:me")).status_code, 200)
        self.assertEqual(mobile.get(reverse("accounts:me")).status_code, 200)

    def test_third_sign_in_is_refused_and_keeps_both_sessions(self):
        web, mobile, third = self._device(), self._device(), self._device()
        self.login("agent@example.com", client=web)
        self.login("agent@example.com", client=mobile)
        refused = self.login("agent@example.com", client=third)
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(refused.json()["error"]["code"], "session_limit_reached")
        self.assertEqual(third.get(reverse("accounts:me")).status_code, 403)
        self.assertEqual(web.get(reverse("accounts:me")).status_code, 200)
        self.assertEqual(mobile.get(reverse("accounts:me")).status_code, 200)
        self.agent.refresh_from_db()
        self.assertEqual(self.agent.failed_login_count, 0, "not a failed password")
        self.assertTrue(
            AuditEvent.objects.filter(
                action="auth.login_failed", metadata__reason="session_limit"
            ).exists()
        )

    def test_signing_in_again_on_the_same_device_replaces_its_own_session(self):
        web, mobile = self._device(), self._device()
        self.login("agent@example.com", client=web)
        self.login("agent@example.com", client=mobile)
        self.assertEqual(self.login("agent@example.com", client=web).status_code, 200)
        self.assertEqual(self._active(self.agent).count(), 2)
        self.assertEqual(mobile.get(reverse("accounts:me")).status_code, 200)

    def test_logout_and_expiry_are_per_session(self):
        web, mobile = self._device(), self._device()
        self.login("agent@example.com", client=web)
        self.login("agent@example.com", client=mobile)
        mobile.post(reverse("accounts:logout"))
        self.assertEqual(mobile.get(reverse("accounts:me")).status_code, 403)
        self.assertEqual(web.get(reverse("accounts:me")).status_code, 200)
        self.login("agent@example.com", client=mobile)
        web_key = web.cookies[settings.SESSION_COOKIE_NAME].value
        self._active(self.agent).filter(session_key=web_key).update(
            last_seen_at=timezone.now() - timedelta(hours=9)
        )
        self.assertEqual(web.get(reverse("accounts:me")).status_code, 403)
        self.assertEqual(mobile.get(reverse("accounts:me")).status_code, 200)

    def test_an_expired_session_frees_its_slot_for_a_new_sign_in(self):
        web, mobile, tablet = self._device(), self._device(), self._device()
        self.login("agent@example.com", client=web)
        self.login("agent@example.com", client=mobile)
        web_key = web.cookies[settings.SESSION_COOKIE_NAME].value
        self._active(self.agent).filter(session_key=web_key).update(
            last_seen_at=timezone.now() - timedelta(hours=9)
        )
        self.assertEqual(self.login("agent@example.com", client=tablet).status_code, 200)
        self.assertEqual(self._active(self.agent).count(), 2)
        self.assertEqual(mobile.get(reverse("accounts:me")).status_code, 200)

    def test_account_wide_revocation_ends_every_session(self):
        web, mobile = self._device(), self._device()
        self.login("agent@example.com", client=web)
        self.login("agent@example.com", client=mobile)
        services.revoke_user_sessions(self.admin, self.agent.pk, context=CTX)
        self.assertEqual(self._active(self.agent).count(), 0)
        self.assertEqual(web.get(reverse("accounts:me")).status_code, 403)
        self.assertEqual(mobile.get(reverse("accounts:me")).status_code, 403)

    def test_suspension_ends_every_session(self):
        web, mobile = self._device(), self._device()
        self.login("agent@example.com", client=web)
        self.login("agent@example.com", client=mobile)
        services.suspend_user(self.admin, self.agent.pk, context=CTX)
        self.assertEqual(web.get(reverse("accounts:me")).status_code, 403)
        self.assertEqual(mobile.get(reverse("accounts:me")).status_code, 403)

    def test_two_super_admin_sessions_with_mfa_and_a_third_refused_before_mfa(self):
        secret = totp.generate_secret()
        device = MfaDevice.objects.create(
            user=self.admin, secret_encrypted=crypto.encrypt(secret), confirmed_at=timezone.now()
        )
        clients = [self._device(), self._device()]
        for client in clients:
            self.assertEqual(
                self.login("admin@example.com", client=client).json()["state"], "mfa_required"
            )
            MfaDevice.objects.filter(pk=device.pk).update(last_used_counter=None)
            code = totp.hotp(secret, totp.counter_at(timezone.now().timestamp()))
            verified = client.post(reverse("accounts:mfa-verify"), {"code": code}, format="json")
            self.assertEqual(verified.status_code, 200)
        for client in clients:
            self.assertEqual(client.get(reverse("accounts:me")).status_code, 200)
        self.assertTrue(all(s.mfa_verified for s in self._active(self.admin)))
        refused = self.login("admin@example.com", client=self._device())
        self.assertEqual(refused.status_code, 409, "refused at the password step, before MFA")

    def test_mfa_step_rechecks_the_limit(self):
        secret = totp.generate_secret()
        MfaDevice.objects.create(
            user=self.admin, secret_encrypted=crypto.encrypt(secret), confirmed_at=timezone.now()
        )
        pending = self._device()
        self.assertEqual(self.login("admin@example.com", client=pending).status_code, 200)
        for index in range(2):  # two other devices complete sign-in meanwhile (recovery codes)
            client = self._device()
            self.login("admin@example.com", client=client)
            raw = f"ABCD-EFGH-JK{index:02d}"
            services.MfaRecoveryCode.objects.create(
                user=self.admin, code_hash=services._hash_recovery_code(raw)
            )
            client.post(reverse("accounts:mfa-verify"), {"recovery_code": raw}, format="json")
        code = totp.hotp(secret, totp.counter_at(timezone.now().timestamp()))
        late = pending.post(reverse("accounts:mfa-verify"), {"code": code}, format="json")
        self.assertEqual(late.status_code, 409)
        self.assertEqual(self._active(self.admin).count(), 2)

    def test_password_change_keeps_this_device_and_ends_the_other(self):
        web, mobile = self._device(), self._device()
        self.login("agent@example.com", client=web)
        self.login("agent@example.com", client=mobile)
        changed = web.post(
            reverse("accounts:password-change"),
            {"current_password": STRONG, "new_password": "Another-Strong-Pass-42"},
            format="json",
        )
        self.assertEqual(changed.status_code, 204)
        self.assertEqual(web.get(reverse("accounts:me")).status_code, 200)
        self.assertEqual(mobile.get(reverse("accounts:me")).status_code, 403)
        self.assertEqual(self._active(self.agent).count(), 1)

    def test_database_refuses_a_third_live_session(self):
        from django.db import IntegrityError

        now = timezone.now()
        for slot in (1, 2):
            UserSession.objects.create(
                user=self.agent,
                session_key=f"k{slot}",
                slot=slot,
                expires_at=now + timedelta(hours=1),
            )
        with self.assertRaises(IntegrityError):
            UserSession.objects.create(
                user=self.agent, session_key="k3", slot=3, expires_at=now + timedelta(hours=1)
            )

    def test_super_admin_must_enroll_then_verify_mfa(self):
        self.assertEqual(self.login("admin@example.com").json()["state"], "mfa_enrollment_required")
        self.assertEqual(self.client.get(reverse("accounts:me")).status_code, 403)
        secret = self.client.post(reverse("accounts:mfa-enroll")).json()["secret"]
        code = totp.hotp(secret, totp.counter_at(timezone.now().timestamp()))
        confirmed = self.client.post(
            reverse("accounts:mfa-enroll-confirm"), {"code": code}, format="json"
        ).json()
        self.assertEqual(confirmed["state"], "authenticated")
        self.assertEqual(len(confirmed["recovery_codes"]), 10)
        device = MfaDevice.objects.get(user=self.admin, revoked_at=None)
        self.assertNotIn(secret, device.secret_encrypted)
        self.assertEqual(crypto.decrypt(device.secret_encrypted), secret)

        # Next sign-in requires a code; a recovery code works exactly once.
        self.client.post(reverse("accounts:logout"))
        self.client.get(reverse("accounts:session"))
        self.assertEqual(self.login("admin@example.com").json()["state"], "mfa_required")
        recovery = confirmed["recovery_codes"][0]
        ok = self.client.post(
            reverse("accounts:mfa-verify"), {"recovery_code": recovery}, format="json"
        )
        self.assertEqual(ok.status_code, 200)
        self.client.post(reverse("accounts:logout"))
        self.client.get(reverse("accounts:session"))
        self.login("admin@example.com")
        reused = self.client.post(
            reverse("accounts:mfa-verify"), {"recovery_code": recovery}, format="json"
        )
        self.assertEqual(reused.status_code, 401)

    def test_mfa_failures_in_parallel_challenges_lock_the_account(self):
        # Review S1 (2026-12-12): one per-account counter across concurrent challenges.
        secret = totp.generate_secret()
        MfaDevice.objects.create(
            user=self.admin,
            secret_encrypted=crypto.encrypt(secret),
            confirmed_at=timezone.now(),
        )
        clients = [APIClient(), APIClient()]
        for client in clients:
            client.get(reverse("accounts:session"))
            self.assertEqual(
                self.login("admin@example.com", client=client).json()["state"], "mfa_required"
            )
        for attempt in range(5):
            client = clients[attempt % 2]
            client.post(reverse("accounts:mfa-verify"), {"code": "000000"}, format="json")
        self.admin.refresh_from_db()
        self.assertIsNotNone(self.admin.locked_until)
        good = totp.hotp(secret, totp.counter_at(timezone.now().timestamp()))
        late = clients[1].post(reverse("accounts:mfa-verify"), {"code": good}, format="json")
        self.assertEqual(late.status_code, 401, "a correct code is refused once the account locks")

    def test_idle_timeout_signs_out(self):
        self.login("agent@example.com")
        UserSession.objects.filter(user=self.agent).update(
            last_seen_at=timezone.now() - timedelta(hours=9)
        )
        self.assertEqual(self.client.get(reverse("accounts:me")).status_code, 403)


@tag("cloud")
class UserManagementRuleTests(TestCase):
    def setUp(self):
        self.admin = make_user("admin@example.com", SUPER_ADMIN)
        self.agent = make_user("agent@example.com", AGENT)

    def test_last_super_admin_is_protected(self):
        other = make_user("admin2@example.com", SUPER_ADMIN)
        services.suspend_user(other, self.admin.pk, context=CTX)
        with self.assertRaises(services.LastSuperAdmin):
            services.change_role(self.agent, other.pk, AGENT, context=CTX)

    def test_cannot_act_on_self(self):
        with self.assertRaises(services.SelfAction):
            services.suspend_user(self.admin, self.admin.pk, context=CTX)
        with self.assertRaises(services.SelfAction):
            services.change_role(self.admin, self.admin.pk, AGENT, context=CTX)

    def test_suspend_revokes_access_and_reactivate_restores(self):
        services.suspend_user(self.admin, self.agent.pk, context=CTX)
        self.agent.refresh_from_db()
        self.assertFalse(self.agent.is_active)
        self.assertIsNotNone(self.agent.suspended_at)
        services.reactivate_user(self.admin, self.agent.pk, context=CTX)
        self.agent.refresh_from_db()
        self.assertTrue(self.agent.is_active)

    def test_password_reset_link_is_single_use_and_revokes_sessions(self):
        issued = services.issue_password_reset(self.admin, self.agent.pk, context=CTX)
        raw = token_from(issued.path)
        services.complete_password_reset(None, raw, "Another-Strong-Pass-7")
        self.agent.refresh_from_db()
        self.assertTrue(self.agent.check_password("Another-Strong-Pass-7"))
        self.assertTrue(
            PasswordReset.objects.filter(user=self.agent, used_at__isnull=False).exists()
        )
        with self.assertRaises(services.InvalidLink):
            services.complete_password_reset(None, raw, "Another-Strong-Pass-8")

    def test_privileged_recovery_is_break_glass_only(self):
        # Review S2 (2026-12-12): no in-app recovery for current or former Super Admins.
        other = make_user("admin2@example.com", SUPER_ADMIN)
        with self.assertRaises(services.PrivilegedRecoveryForbidden):
            services.issue_password_reset(self.admin, other.pk, context=CTX)
        services.change_role(self.admin, other.pk, AGENT, context=CTX)  # demote
        with self.assertRaises(services.PrivilegedRecoveryForbidden):
            services.issue_password_reset(self.admin, other.pk, context=CTX)
        self.assertFalse(PasswordReset.objects.filter(user=other).exists())
        self.assertTrue(
            AuditEvent.objects.filter(
                action="accounts.privileged_recovery_denied", target_id=str(other.pk)
            ).exists(),
            "the denial is audited even though the request fails",
        )
        issued = services.recover_super_admin(email="admin2@example.com")  # break-glass works
        self.assertTrue(issued.path.startswith("/reset-password#token="))

    def test_reactivating_a_never_activated_account_restores_the_invitation_state(self):
        # Review S3 (2026-12-12).
        issued = services.create_user(
            self.admin, email="new@example.com", full_name="New", role=AGENT, context=CTX
        )
        services.suspend_user(self.admin, issued.user.pk, context=CTX)
        services.reactivate_user(self.admin, issued.user.pk, context=CTX)
        user = User.objects.get(pk=issued.user.pk)
        self.assertFalse(user.is_active)
        self.assertIsNone(user.suspended_at)
        link = services.reissue_invitation(self.admin, user.pk, context=CTX)
        services.accept_invitation(None, token_from(link.path), STRONG)
        self.assertTrue(User.objects.get(pk=user.pk).is_active)

    def test_audit_events_cannot_be_modified(self):
        services.unlock_user(self.admin, self.agent.pk, context=CTX)
        event = AuditEvent.objects.first()
        from apps.audit.models import AppendOnlyError

        with self.assertRaises(AppendOnlyError):
            event.save()

    def test_bootstrap_refuses_when_active_super_admin_exists(self):
        with self.assertRaises(services.Conflict):
            services.bootstrap_super_admin(
                email="new@example.com", full_name="New", preferred_language="ar"
            )


@tag("cloud")
class SystemStatusAccessDbTests(TestCase):
    """Owner decision 2026-12-12: detailed diagnostics for MFA-verified Super Admins only."""

    def setUp(self):
        self.client = APIClient()
        self.client.get(reverse("accounts:session"))
        make_user("agent@example.com", AGENT)
        self.admin = make_user("admin@example.com", SUPER_ADMIN)
        self.secret = totp.generate_secret()
        MfaDevice.objects.create(
            user=self.admin,
            secret_encrypted=crypto.encrypt(self.secret),
            confirmed_at=timezone.now(),
        )

    def login(self, email):
        return self.client.post(
            reverse("accounts:login"), {"email": email, "password": STRONG}, format="json"
        )

    def status(self):
        return self.client.get(reverse("core:system-status"))

    def test_anonymous_and_agent_are_refused(self):
        self.assertEqual(self.status().status_code, 403)
        self.login("agent@example.com")
        self.assertEqual(self.status().status_code, 403)

    def test_super_admin_needs_completed_mfa(self):
        self.assertEqual(self.login("admin@example.com").json()["state"], "mfa_required")
        self.assertEqual(self.status().status_code, 403, "password step alone is not enough")
        code = totp.hotp(self.secret, totp.counter_at(timezone.now().timestamp()))
        self.client.post(reverse("accounts:mfa-verify"), {"code": code}, format="json")
        response = self.status()
        self.assertIn(response.status_code, (200, 503))
        self.assertEqual(set(response.json()), {"status", "checks", "version", "time"})


@tag("cloud")
class ConcurrentSignInRaceTests(TransactionTestCase):
    """Real race: simultaneous sign-ins of one account from several devices, each thread on its
    own database connection and committing, so only the user-row lock and the partial unique
    constraint keep the limit (B013 revision 2026-12-31)."""

    DEVICES = 6
    EMAIL = "race@example.com"

    def setUp(self):
        cache.clear()
        self.user = make_user(self.EMAIL, AGENT)

    def _fixture_teardown(self):
        # A full flush of the disposable test database fails on cross-app foreign keys (known
        # harness limitation); end what this test created instead. The test database itself is
        # destroyed at the end of the run.
        from django.contrib.sessions.models import Session

        keys = UserSession.objects.filter(user=self.user).values_list("session_key", flat=True)
        Session.objects.filter(session_key__in=list(keys)).delete()
        UserSession.objects.filter(user=self.user, revoked_at=None).update(
            revoked_at=timezone.now(), revoked_reason=RevokedReason.LOGOUT
        )

    def _race(self):
        clients = []
        for _ in range(self.DEVICES):
            client = APIClient()
            client.get(reverse("accounts:session"))
            clients.append(client)
        barrier = threading.Barrier(self.DEVICES)
        results = [None] * self.DEVICES

        def sign_in(index):
            try:
                barrier.wait()
                results[index] = clients[index].post(
                    reverse("accounts:login"),
                    {"email": self.EMAIL, "password": STRONG},
                    format="json",
                )
            finally:
                connection.close()

        threads = [threading.Thread(target=sign_in, args=(i,)) for i in range(self.DEVICES)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        return clients, results

    def test_simultaneous_sign_ins_never_exceed_two_sessions(self):
        for _round in range(3):
            UserSession.objects.filter(user=self.user, revoked_at=None).update(
                revoked_at=timezone.now(), revoked_reason=RevokedReason.LOGOUT
            )
            cache.clear()
            clients, results = self._race()
            codes = sorted(r.status_code for r in results)
            self.assertEqual(codes, [200, 200] + [409] * (self.DEVICES - 2), codes)
            for response in results:
                if response.status_code == 409:
                    self.assertEqual(response.json()["error"]["code"], "session_limit_reached")
            active = UserSession.objects.filter(user=self.user, revoked_at=None)
            self.assertEqual(sorted(active.values_list("slot", flat=True)), [1, 2])
            winners = [c for c, r in zip(clients, results, strict=True) if r.status_code == 200]
            for client in winners:
                self.assertEqual(client.get(reverse("accounts:me")).status_code, 200)
        refused = AuditEvent.objects.filter(
            action="auth.login_failed", metadata__reason="session_limit"
        )
        self.assertEqual(refused.count(), 3 * (self.DEVICES - 2))
