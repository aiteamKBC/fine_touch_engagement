"""Call lifecycle, durations, phone numbers and the simulated provider (offline, no database)."""

from datetime import UTC, datetime, timedelta

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from apps.calls import lifecycle as lc
from apps.calls.phone import InvalidPhoneNumber, normalize_number
from apps.telephony import registry
from apps.telephony.simulated import SimulatedProvider

T0 = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)


def act(action, direction=lc.INBOUND, status=lc.RINGING, on_hold=False, muted=False):
    return lc.plan_agent_action(
        action, direction=direction, status=status, on_hold=on_hold, muted=muted
    )


class AgentActionTests(SimpleTestCase):
    def test_inbound_answer_and_decline(self):
        answered = act(lc.ANSWER)
        self.assertEqual((answered.status, answered.set_answered), (lc.IN_PROGRESS, True))
        declined = act(lc.DECLINE)
        self.assertEqual((declined.status, declined.end_reason), (lc.DECLINED, lc.END_DECLINED))
        self.assertTrue(declined.ends_call)

    def test_outbound_cannot_be_answered_or_declined_by_the_agent(self):
        for action in (lc.ANSWER, lc.DECLINE):
            with self.assertRaises(lc.InvalidCallTransition, msg=action):
                act(action, direction=lc.OUTBOUND)

    def test_hangup_while_ringing(self):
        cancelled = act(lc.HANGUP, direction=lc.OUTBOUND)
        self.assertEqual((cancelled.status, cancelled.end_reason), (lc.CANCELLED, lc.END_CANCELLED))
        with self.assertRaises(lc.InvalidCallTransition):
            act(lc.HANGUP, direction=lc.INBOUND)  # an incoming call is declined, not hung up

    def test_controls_require_a_connected_call(self):
        for action in (lc.HOLD, lc.RESUME, lc.MUTE, lc.UNMUTE):
            with self.assertRaises(lc.InvalidCallTransition, msg=action):
                act(action, status=lc.RINGING)

    def test_hold_resume_mute_unmute(self):
        held = act(lc.HOLD, status=lc.IN_PROGRESS)
        self.assertEqual((held.on_hold, held.muted, held.noop), (True, False, False))
        resumed = act(lc.RESUME, status=lc.IN_PROGRESS, on_hold=True, muted=True)
        self.assertEqual((resumed.on_hold, resumed.muted), (False, True), "mute survives resume")
        muted = act(lc.MUTE, status=lc.IN_PROGRESS, on_hold=True)
        self.assertEqual((muted.on_hold, muted.muted), (True, True))
        unmuted = act(lc.UNMUTE, status=lc.IN_PROGRESS, muted=True)
        self.assertFalse(unmuted.muted)

    def test_repeated_actions_are_idempotent(self):
        self.assertTrue(act(lc.ANSWER, status=lc.IN_PROGRESS).noop)
        self.assertTrue(act(lc.HOLD, status=lc.IN_PROGRESS, on_hold=True).noop)
        self.assertTrue(act(lc.RESUME, status=lc.IN_PROGRESS).noop)
        self.assertTrue(act(lc.MUTE, status=lc.IN_PROGRESS, muted=True).noop)
        self.assertTrue(act(lc.UNMUTE, status=lc.IN_PROGRESS).noop)
        self.assertTrue(act(lc.DECLINE, status=lc.DECLINED).noop)
        for final in lc.FINAL_STATUSES:
            self.assertTrue(act(lc.HANGUP, status=final).noop, final)

    def test_no_transition_leaves_a_final_status(self):
        for final in lc.FINAL_STATUSES:
            for action in (lc.ANSWER, lc.HOLD, lc.RESUME, lc.MUTE, lc.UNMUTE):
                with self.assertRaises(lc.CallAlreadyEnded, msg=(final, action)):
                    act(action, status=final)

    def test_hangup_of_connected_call_completes_it_and_clears_controls(self):
        plan = act(lc.HANGUP, status=lc.IN_PROGRESS, on_hold=True, muted=True)
        self.assertEqual((plan.status, plan.end_reason), (lc.COMPLETED, lc.AGENT_HANGUP))
        self.assertTrue(plan.ends_call)


class ProviderEventTests(SimpleTestCase):
    def plan(self, event, direction, status):
        return lc.plan_provider_event(event, direction=direction, status=status)

    def test_outbound_answer_and_no_answer(self):
        self.assertEqual(self.plan(lc.EV_ANSWERED, lc.OUTBOUND, lc.RINGING).status, lc.IN_PROGRESS)
        self.assertEqual(self.plan(lc.EV_NO_ANSWER, lc.OUTBOUND, lc.RINGING).status, lc.NO_ANSWER)

    def test_inbound_abandoned_is_missed(self):
        plan = self.plan(lc.EV_ABANDONED, lc.INBOUND, lc.RINGING)
        self.assertEqual((plan.status, plan.end_reason), (lc.MISSED, lc.CALLER_ABANDONED))

    def test_remote_hangup(self):
        self.assertEqual(self.plan(lc.EV_HANGUP, lc.INBOUND, lc.IN_PROGRESS).status, lc.COMPLETED)
        self.assertEqual(self.plan(lc.EV_HANGUP, lc.INBOUND, lc.RINGING).status, lc.MISSED)
        self.assertEqual(self.plan(lc.EV_HANGUP, lc.OUTBOUND, lc.RINGING).status, lc.NO_ANSWER)

    def test_late_and_out_of_order_events_do_not_change_the_call(self):
        self.assertIsNone(self.plan(lc.EV_RINGING, lc.INBOUND, lc.IN_PROGRESS))
        self.assertIsNone(self.plan(lc.EV_ANSWERED, lc.OUTBOUND, lc.IN_PROGRESS))
        self.assertIsNone(
            self.plan(lc.EV_ANSWERED, lc.INBOUND, lc.RINGING)
        )  # agent answers inbound
        self.assertIsNone(self.plan(lc.EV_NO_ANSWER, lc.OUTBOUND, lc.IN_PROGRESS))
        for final in lc.FINAL_STATUSES:
            for event in (lc.EV_ANSWERED, lc.EV_HANGUP, lc.EV_ABANDONED, lc.EV_NO_ANSWER):
                self.assertIsNone(self.plan(event, lc.OUTBOUND, final), (final, event))


class SystemEndTests(SimpleTestCase):
    def test_sign_out_and_lost_connection(self):
        failed = lc.plan_system_end(lc.SIGN_OUT, direction=lc.OUTBOUND, status=lc.IN_PROGRESS)
        self.assertEqual((failed.status, failed.end_reason), (lc.FAILED, lc.AGENT_SIGNED_OUT))
        missed = lc.plan_system_end(lc.CONNECTION_LOST, direction=lc.INBOUND, status=lc.RINGING)
        self.assertEqual((missed.status, missed.end_reason), (lc.MISSED, lc.AGENT_DISCONNECTED))
        cancelled = lc.plan_system_end(lc.SIGN_OUT, direction=lc.OUTBOUND, status=lc.RINGING)
        self.assertEqual(cancelled.status, lc.CANCELLED)
        self.assertIsNone(
            lc.plan_system_end(lc.SIGN_OUT, direction=lc.INBOUND, status=lc.COMPLETED)
        )


class DurationTests(SimpleTestCase):
    def test_completed_call(self):
        total, talk = lc.durations(
            started_at=T0,
            answered_at=T0 + timedelta(seconds=12),
            ended_at=T0 + timedelta(seconds=192),
            now=T0 + timedelta(hours=1),
        )
        self.assertEqual((total, talk), (192, 180))

    def test_unanswered_call_has_no_talk_time(self):
        total, talk = lc.durations(
            started_at=T0, answered_at=None, ended_at=T0 + timedelta(seconds=30), now=T0
        )
        self.assertEqual((total, talk), (30, None))

    def test_open_call_counts_until_now(self):
        total, talk = lc.durations(
            started_at=T0,
            answered_at=T0 + timedelta(seconds=5),
            ended_at=None,
            now=T0 + timedelta(seconds=65),
        )
        self.assertEqual((total, talk), (65, 60))

    def test_clock_skew_never_gives_negative_durations(self):
        total, talk = lc.durations(
            started_at=T0, answered_at=T0, ended_at=None, now=T0 - timedelta(seconds=3)
        )
        self.assertEqual((total, talk), (0, 0))


class PhoneNumberTests(SimpleTestCase):
    def test_international_formats_are_normalised(self):
        self.assertEqual(normalize_number("+20 10 0000 0000"), "+201000000000")
        self.assertEqual(normalize_number("0020-10-0000-0000"), "+201000000000")
        self.assertEqual(normalize_number("(+44) 20.7946.0000"), "+442079460000")

    def test_invalid_numbers_are_refused(self):
        for raw in ("", "01000000000", "+0123456789", "+12", "+1234567890123456", "+20abc", "*#"):
            with self.assertRaises(InvalidPhoneNumber, msg=raw):
                normalize_number(raw)


class SimulatedProviderTests(SimpleTestCase):
    def test_identifiers_are_marked_as_simulated(self):
        provider = SimulatedProvider()
        self.assertTrue(provider.is_simulated)
        self.assertEqual(provider.code, "simulated")
        self.assertTrue(provider.new_call_id("abc").startswith("sim-"))
        event = provider.incoming_call(from_e164="+201000000000", request_key="k1")
        self.assertEqual(event.provider, "simulated")
        self.assertTrue(event.provider_call_id.startswith("sim-in-"))

    def test_same_request_gives_the_same_inbound_call_and_event(self):
        provider = SimulatedProvider()
        first = provider.incoming_call(from_e164="+201000000000", request_key="k1")
        again = provider.incoming_call(from_e164="+201000000000", request_key="k1")
        self.assertEqual(first.provider_call_id, again.provider_call_id)
        self.assertEqual(first.provider_event_id, again.provider_event_id)
        other = provider.remote_event(first.provider_call_id, lc.EV_HANGUP)
        self.assertNotEqual(other.provider_event_id, first.provider_event_id)

    def test_commands_never_do_anything(self):
        provider = SimulatedProvider()
        for command in ("originate", "answer", "reject", "hangup", "hold", "resume", "mute"):
            args = ("sim-call-1", "+201000000000") if command == "originate" else ("sim-call-1",)
            self.assertIsNone(getattr(provider, command)(*args))

    def test_no_other_provider_can_be_configured(self):
        registry.get_provider.cache_clear()
        try:
            with (
                override_settings(TELEPHONY_PROVIDER="orange"),
                self.assertRaises(ImproperlyConfigured),
            ):
                registry.get_provider()
        finally:
            registry.get_provider.cache_clear()
        self.assertTrue(registry.simulation_enabled())
