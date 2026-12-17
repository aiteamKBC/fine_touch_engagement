"""Presence state model and connection rules (offline, no database)."""

from datetime import UTC, datetime, timedelta

from django.test import SimpleTestCase

from apps.presence import lifecycle as lc

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)


class ManualChangeTests(SimpleTestCase):
    def test_agent_moves_between_manual_states(self):
        for current in lc.MANUAL_STATES:
            for target in lc.MANUAL_STATES:
                self.assertEqual(lc.check_manual_change(current, target), current != target)

    def test_on_call_is_never_chosen_manually(self):
        with self.assertRaises(lc.InvalidPresenceState):
            lc.check_manual_change(lc.AVAILABLE, lc.ON_CALL)
        with self.assertRaises(lc.InvalidPresenceState):
            lc.check_manual_change(lc.AVAILABLE, "away")

    def test_no_manual_change_during_a_call(self):
        for target in lc.MANUAL_STATES:
            with self.assertRaises(lc.PresenceOnCall, msg=target):
                lc.check_manual_change(lc.ON_CALL, target)


class CallReadinessTests(SimpleTestCase):
    def test_placing_calls(self):
        for state in (lc.AVAILABLE, lc.BUSY):
            lc.check_can_place_call(state)
        for state in (lc.OFFLINE, lc.BREAK, lc.ON_CALL):
            with self.assertRaises(lc.CannotPlaceCall, msg=state):
                lc.check_can_place_call(state)

    def test_receiving_calls_requires_available(self):
        lc.check_can_receive_call(lc.AVAILABLE)
        for state in (lc.OFFLINE, lc.BUSY, lc.BREAK, lc.ON_CALL):
            with self.assertRaises(lc.AgentUnavailable, msg=state):
                lc.check_can_receive_call(state)


class ConnectionTests(SimpleTestCase):
    def test_recent_heartbeat_keeps_the_state(self):
        recent = NOW - timedelta(seconds=30)
        self.assertEqual(lc.effective_state(lc.AVAILABLE, recent, NOW), lc.AVAILABLE)
        self.assertTrue(lc.is_connected(lc.ON_CALL, recent, NOW))

    def test_a_silent_browser_is_never_available(self):
        stale = NOW - lc.HEARTBEAT_TIMEOUT - timedelta(seconds=1)
        for state in (lc.AVAILABLE, lc.BUSY, lc.BREAK, lc.ON_CALL):
            self.assertEqual(lc.effective_state(state, stale, NOW), lc.OFFLINE, state)
            self.assertEqual(lc.effective_state(state, None, NOW), lc.OFFLINE, state)

    def test_offline_is_always_consistent(self):
        self.assertTrue(lc.is_connected(lc.OFFLINE, None, NOW))
        self.assertEqual(lc.effective_state(lc.OFFLINE, None, NOW), lc.OFFLINE)

    def test_timeout_boundary(self):
        edge = NOW - lc.HEARTBEAT_TIMEOUT
        self.assertTrue(lc.is_connected(lc.AVAILABLE, edge, NOW))
        self.assertGreater(lc.HEARTBEAT_TIMEOUT, lc.HEARTBEAT_WRITE_INTERVAL * 3)
