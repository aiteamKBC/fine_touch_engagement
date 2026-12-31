"""Concurrent web and mobile sessions (B013 revision 2026-12-31), offline.

The database-backed journeys (two devices, third sign-in refused, per-session sign-out and
expiry, MFA, account-wide revocation) are in `test_phase2_db.py` (tag `cloud`).
"""

import importlib
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase
from django.utils import timezone

from apps.accounts import policy, services
from apps.accounts.models import RevokedReason, UserSession
from apps.accounts.roles import AGENT


def _session(key, slot, *, seen_ago=timedelta(minutes=1), expires_in=timedelta(hours=4)):
    now = timezone.now()
    return SimpleNamespace(
        pk=f"pk-{key}",
        session_key=key,
        slot=slot,
        last_seen_at=now - seen_ago,
        expires_at=now + expires_in,
    )


class FreeSlotTests(SimpleTestCase):
    def run_free_slot(self, active, *, live, current=None):
        sessions = mock.MagicMock()
        sessions.select_for_update.return_value.filter.return_value = active
        django_sessions = mock.MagicMock()
        django_sessions.filter.return_value.values_list.return_value = live
        request = SimpleNamespace(session=SimpleNamespace(session_key=current))
        with (
            mock.patch.object(services.UserSession, "objects", sessions),
            mock.patch.object(services.Session, "objects", django_sessions),
            mock.patch.object(services, "role_of", return_value=AGENT),
            mock.patch.object(services, "record") as record,
        ):
            slot = services._free_session_slot(request, SimpleNamespace(pk=1), now=timezone.now())
        revoked = [
            c.kwargs["revoked_reason"] for c in sessions.filter.return_value.update.call_args_list
        ]
        return slot, revoked, record

    def test_first_session_takes_slot_one(self):
        slot, revoked, _record = self.run_free_slot([], live=[])
        self.assertEqual((slot, revoked), (1, []))

    def test_second_device_takes_the_other_slot_and_keeps_the_first(self):
        slot, revoked, _record = self.run_free_slot([_session("web", 1)], live=["web"])
        self.assertEqual((slot, revoked), (2, []))

    def test_limit_reached_ends_nothing(self):
        active = [_session("web", 1), _session("mobile", 2)]
        slot, revoked, _record = self.run_free_slot(active, live=["web", "mobile"])
        self.assertIsNone(slot)
        self.assertEqual(revoked, [], "a live session on another device is never ended")

    def test_same_device_sign_in_replaces_its_own_session(self):
        active = [_session("web", 1), _session("mobile", 2)]
        slot, revoked, _record = self.run_free_slot(active, live=["web", "mobile"], current="web")
        self.assertEqual((slot, revoked), (1, [RevokedReason.SUPERSEDED]))

    def test_idle_session_frees_its_slot_and_is_audited(self):
        active = [_session("web", 1, seen_ago=timedelta(hours=9)), _session("mobile", 2)]
        slot, revoked, record = self.run_free_slot(active, live=["web", "mobile"])
        self.assertEqual((slot, revoked), (1, [RevokedReason.EXPIRED]))
        self.assertEqual(record.call_args.args[0], "auth.session_expired")

    def test_session_without_its_django_session_frees_its_slot(self):
        active = [_session("web", 1), _session("mobile", 2)]
        slot, revoked, _record = self.run_free_slot(active, live=["mobile"])
        self.assertEqual((slot, revoked), (1, [RevokedReason.EXPIRED]))


class LimitRefusalTests(SimpleTestCase):
    def test_refusal_is_audited_and_ends_the_pending_sign_in(self):
        session = {services.PENDING_LOGIN_KEY: {"user_id": "1"}}
        request = SimpleNamespace(session=mock.MagicMock())
        request.session.pop.side_effect = session.pop
        with (
            mock.patch.object(services, "_free_session_slot", return_value=None),
            mock.patch.object(services, "record") as record,
        ):
            self.assertTrue(services._session_limit_reached(request, SimpleNamespace(), None))
        self.assertEqual(record.call_args.args[0], "auth.login_failed")
        self.assertEqual(record.call_args.kwargs["metadata"]["reason"], "session_limit")
        self.assertNotIn(services.PENDING_LOGIN_KEY, session)

    def test_free_slot_is_not_a_refusal(self):
        with (
            mock.patch.object(services, "_free_session_slot", return_value=2),
            mock.patch.object(services, "record") as record,
        ):
            self.assertFalse(services._session_limit_reached(SimpleNamespace(), None, None))
        record.assert_not_called()

    def test_error_is_a_clear_conflict(self):
        error = services.SessionLimitReached()
        self.assertEqual((error.status_code, error.code), (409, "session_limit_reached"))
        self.assertIn("two devices", str(error.message))

    def test_start_session_never_ends_another_device(self):
        # The safeguard refuses instead of revoking when no slot is free.
        request = SimpleNamespace(session=mock.MagicMock())
        with (
            mock.patch.object(services, "_free_session_slot", return_value=None),
            mock.patch.object(services, "_revoke_sessions") as revoke,
            mock.patch.object(services, "role_of", return_value=AGENT),
            mock.patch.object(services, "django_login") as login,
            self.assertRaises(services.SessionLimitReached),
        ):
            services._start_session(
                request, SimpleNamespace(pk=1), mfa_verified=False, context=None
            )
        revoke.assert_not_called()
        login.assert_not_called()


class SessionsEndedSignalTests(SimpleTestCase):
    def check(self, *, another_session_left):
        sessions = mock.MagicMock()
        sessions.filter.return_value.exists.return_value = another_session_left
        with (
            mock.patch.object(services.UserSession, "objects", sessions),
            mock.patch.object(services.sessions_ended, "send") as send,
        ):
            services._signal_if_no_session_left(SimpleNamespace(pk=1), RevokedReason.LOGOUT)
        return send

    def test_signing_out_one_device_keeps_presence_while_another_is_signed_in(self):
        self.check(another_session_left=True).assert_not_called()

    def test_last_session_ending_ends_activity(self):
        self.check(another_session_left=False).assert_called_once()


class SchemaTests(SimpleTestCase):
    def test_policy_limit_matches_the_database_constraint(self):
        constraints = {c.name: c for c in UserSession._meta.constraints}
        check = constraints["accounts_usersession_slot_valid"]
        self.assertEqual(
            dict(check.condition.children),
            {"slot__gte": 1, "slot__lte": policy.MAX_ACTIVE_SESSIONS},
        )
        self.assertEqual(policy.MAX_ACTIVE_SESSIONS, 2)
        unique = constraints["accounts_usersession_one_active_per_slot"]
        self.assertEqual(tuple(unique.fields), ("user", "slot"))
        self.assertNotIn("accounts_usersession_one_active_per_user", constraints)

    def test_migration_adds_the_new_constraints_before_removing_the_old_one(self):
        module = importlib.import_module("apps.accounts.migrations.0004_concurrent_sessions")
        names = [type(op).__name__ for op in module.Migration.operations]
        self.assertEqual(names, ["AddField", "AddConstraint", "AddConstraint", "RemoveConstraint"])
