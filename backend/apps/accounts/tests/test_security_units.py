"""Offline unit tests for Phase 2 security primitives (no database, no network)."""

import base64
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from apps.accounts import crypto, policy, roles, tokens, totp

# RFC 6238 Appendix B test secret (ASCII "12345678901234567890").
RFC_SECRET = base64.b32encode(b"12345678901234567890").decode().rstrip("=")


class TotpTests(SimpleTestCase):
    def test_rfc6238_vectors_sha1(self):
        # RFC 6238 Appendix B (8-digit values; the 6-digit code is the last six digits).
        vectors = {59: "94287082", 1111111109: "07081804", 1234567890: "89005924"}
        for timestamp, expected in vectors.items():
            counter = totp.counter_at(timestamp)
            self.assertEqual(totp.hotp(RFC_SECRET, counter, digits=8), expected)
            self.assertEqual(totp.hotp(RFC_SECRET, counter), expected[-6:])

    def test_verify_accepts_current_and_adjacent_steps(self):
        now = 1_000_000_000.0
        current = totp.counter_at(now)
        for counter in (current - 1, current, current + 1):
            code = totp.hotp(RFC_SECRET, counter)
            self.assertEqual(totp.verify(RFC_SECRET, code, now=now), counter)

    def test_verify_rejects_out_of_window_and_malformed_codes(self):
        now = 1_000_000_000.0
        far = totp.hotp(RFC_SECRET, totp.counter_at(now) + 5)
        self.assertIsNone(totp.verify(RFC_SECRET, far, now=now))
        for bad in ("", "12345", "1234567", "abcdef", None):
            self.assertIsNone(totp.verify(RFC_SECRET, bad, now=now))

    def test_verify_rejects_replayed_counter(self):
        now = 1_000_000_000.0
        current = totp.counter_at(now)
        code = totp.hotp(RFC_SECRET, current)
        self.assertIsNone(totp.verify(RFC_SECRET, code, now=now, last_used_counter=current))

    def test_generated_secret_is_160_bits_base32(self):
        secret = totp.generate_secret()
        self.assertEqual(len(base64.b32decode(secret + "=" * (-len(secret) % 8))), 20)
        self.assertNotEqual(secret, totp.generate_secret())

    def test_provisioning_uri(self):
        # PyOTP format (2026-12-12); SHA-1/6 digits/30 s are the defaults, so they are implied.
        secret = totp.generate_secret()
        uri = totp.provisioning_uri(secret, "admin@example.com")
        self.assertTrue(uri.startswith("otpauth://totp/Fine%20Touch%20Engagement%20Center:"))
        self.assertIn("admin%40example.com", uri)
        self.assertIn(f"secret={secret}", uri)
        self.assertIn("issuer=Fine%20Touch%20Engagement%20Center", uri)


class TokenTests(SimpleTestCase):
    def test_raw_token_is_random_and_only_hash_is_derived(self):
        raw, digest = tokens.new_token()
        self.assertGreaterEqual(len(raw), 43)  # 256 bits, URL-safe base64
        self.assertEqual(len(digest), 64)
        self.assertEqual(tokens.hash_token(raw), digest)
        self.assertNotIn(raw, digest)
        self.assertNotEqual(raw, tokens.new_token()[0])

    def test_links_carry_the_token_in_the_fragment(self):
        self.assertEqual(tokens.invitation_path("abc"), "/activate#token=abc")
        self.assertEqual(tokens.password_reset_path("abc"), "/reset-password#token=abc")


class PolicyTests(SimpleTestCase):
    now = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)

    def test_approved_b013_values(self):
        admin = policy.session_policy_for(roles.SUPER_ADMIN)
        agent = policy.session_policy_for(roles.AGENT)
        self.assertEqual(admin.idle_timeout, timedelta(minutes=30))
        self.assertEqual(agent.idle_timeout, timedelta(hours=8))
        self.assertEqual(admin.absolute_timeout, timedelta(hours=12))
        self.assertEqual(agent.absolute_timeout, timedelta(hours=12))
        self.assertEqual(policy.LOCKOUT_THRESHOLD, 5)
        self.assertEqual(policy.LOCKOUT_DURATION, timedelta(minutes=15))
        self.assertEqual(policy.INVITATION_TTL, timedelta(hours=48))
        self.assertEqual(policy.session_policy_for(None), admin, "unknown role: strictest")

    def test_session_expiry(self):
        p = policy.session_policy_for(roles.SUPER_ADMIN)
        fresh = dict(
            last_seen_at=self.now - timedelta(minutes=5),
            expires_at=self.now + timedelta(hours=1),
            now=self.now,
        )
        self.assertIsNone(policy.session_expiry_reason(p, **fresh))
        idle = dict(fresh, last_seen_at=self.now - timedelta(minutes=31))
        self.assertEqual(policy.session_expiry_reason(p, **idle), "expired")
        absolute = dict(fresh, expires_at=self.now)
        self.assertEqual(policy.session_expiry_reason(p, **absolute), "expired")

    def test_lock_state(self):
        self.assertFalse(policy.is_locked(None, self.now))
        self.assertTrue(policy.is_locked(self.now + timedelta(seconds=1), self.now))
        self.assertFalse(policy.is_locked(self.now, self.now))


class RoleTests(SimpleTestCase):
    @staticmethod
    def _user(*names):
        groups = [SimpleNamespace(name=n) for n in names]
        return SimpleNamespace(groups=SimpleNamespace(all=lambda: groups))

    def test_role_of(self):
        self.assertEqual(roles.role_of(self._user("agent")), roles.AGENT)
        self.assertEqual(roles.role_of(self._user("super_admin", "other")), roles.SUPER_ADMIN)
        self.assertIsNone(roles.role_of(self._user()))
        self.assertIsNone(roles.role_of(self._user("agent", "super_admin")), "ambiguous → none")

    def test_mfa_is_mandatory_only_for_super_admin(self):
        self.assertTrue(roles.requires_mfa(roles.SUPER_ADMIN))
        self.assertFalse(roles.requires_mfa(roles.AGENT))
        self.assertFalse(roles.requires_mfa(None))

    def test_seed_migration_matches_role_definitions(self):
        from importlib import import_module

        seed = import_module("apps.accounts.migrations.0003_seed_roles")
        seeded = {
            role: tuple(f"{app}.{code}" for app, code in perms)
            for role, perms in seed.ROLE_PERMISSIONS.items()
        }
        self.assertEqual(seeded, {k: tuple(v) for k, v in roles.ROLE_PERMISSIONS.items()})


class CryptoTests(SimpleTestCase):
    def test_round_trip_and_ciphertext_hides_secret(self):
        with override_settings(FTEC_MFA_ENCRYPTION_KEY=Fernet.generate_key().decode()):
            token = crypto.encrypt("JBSWY3DPEHPK3PXP")
            self.assertNotIn("JBSWY3DPEHPK3PXP", token)
            self.assertEqual(crypto.decrypt(token), "JBSWY3DPEHPK3PXP")

    def test_missing_or_wrong_key_fails_loudly(self):
        with (
            override_settings(FTEC_MFA_ENCRYPTION_KEY=None),
            self.assertRaises(ImproperlyConfigured),
        ):
            crypto.encrypt("x")
        with (
            override_settings(FTEC_MFA_ENCRYPTION_KEY="not-a-key"),
            self.assertRaises(ImproperlyConfigured),
        ):
            crypto.encrypt("x")
        with override_settings(FTEC_MFA_ENCRYPTION_KEY=Fernet.generate_key().decode()):
            token = crypto.encrypt("x")
        with (
            override_settings(FTEC_MFA_ENCRYPTION_KEY=Fernet.generate_key().decode()),
            self.assertRaises(ImproperlyConfigured),
        ):
            crypto.decrypt(token)


class RecoveryCodeTests(SimpleTestCase):
    def test_normalisation_and_hash(self):
        from apps.accounts.services import _hash_recovery_code

        self.assertEqual(_hash_recovery_code("abcd-efgh-jkmn"), _hash_recovery_code("ABCDEFGHJKMN"))
        self.assertEqual(len(_hash_recovery_code("ABCD")), 64)

    def test_new_codes_are_unique_and_formatted(self):
        from apps.accounts import services

        with mock.patch.object(services.MfaRecoveryCode, "objects") as manager:
            codes = services._new_recovery_codes(services.User(email="a@example.com"))
        self.assertEqual(len(codes), policy.RECOVERY_CODE_COUNT)
        self.assertEqual(len(set(codes)), len(codes))
        for code in codes:
            self.assertRegex(code, r"^[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}$")
        stored = manager.bulk_create.call_args.args[0]
        self.assertTrue(all(len(row.code_hash) == 64 for row in stored))
        self.assertFalse(any(code in {row.code_hash for row in stored} for code in codes))
