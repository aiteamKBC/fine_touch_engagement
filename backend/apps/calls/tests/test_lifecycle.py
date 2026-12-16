"""Call lifecycle, durations, phone numbers and the simulated provider (offline, no database)."""

from datetime import UTC, datetime, timedelta

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from apps.calls import lifecycle as lc
from apps.calls.phone import InvalidPhoneNumber, normalize_number
from apps.telephony import registry
from apps.telephony.ports import (
    HEALTH_NOT_CONFIGURED,
    HEALTH_SIMULATED,
    AgentEndpoint,
    ProviderError,
    ProviderNotConfigured,
)
from apps.telephony.simulated import SimulatedProvider
from apps.telephony.unconfigured import UnconfiguredProvider

T0 = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)


def act(action, direction=lc.INBOUND, status=lc.RINGING, on_hold=False, muted=False, leg=None):
    return lc.plan_agent_action(
        action,
        direction=direction,
        status=status,
        on_hold=on_hold,
        muted=muted,
        leg=leg or lc.LEG_CUSTOMER,
    )


class AgentActionTests(SimpleTestCase):
    def test_inbound_answer_and_decline(self):
        answered = act(lc.ANSWER)
        self.assertEqual((answered.status, answered.set_answered), (lc.IN_PROGRESS, True))
        # A declined customer call is not lost: it returns to the queue for another agent.
        declined = act(lc.DECLINE)
        self.assertEqual((declined.status, declined.requeue), (lc.QUEUED, True))
        self.assertFalse(declined.ends_call)

    def test_declined_consultation_ends_only_the_consultation(self):
        declined = act(lc.DECLINE, leg=lc.LEG_CONSULT)
        self.assertEqual((declined.status, declined.end_reason), (lc.DECLINED, lc.END_DECLINED))
        self.assertFalse(declined.requeue)

    def test_transferred_call_rings_and_can_be_answered(self):
        answered = act(lc.ANSWER, direction=lc.OUTBOUND, leg=lc.LEG_TRANSFER)
        self.assertEqual(answered.status, lc.IN_PROGRESS)

    def test_queued_call_has_no_agent_actions(self):
        for action in lc.AGENT_ACTIONS:
            with self.assertRaises(lc.InvalidCallTransition, msg=action):
                act(action, status=lc.QUEUED)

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
        # The caller is still waiting: an offered call returns to the queue.
        requeued = lc.plan_system_end(lc.CONNECTION_LOST, direction=lc.INBOUND, status=lc.RINGING)
        self.assertEqual((requeued.status, requeued.requeue), (lc.QUEUED, True))
        consult = lc.plan_system_end(
            lc.CONNECTION_LOST, direction=lc.OUTBOUND, status=lc.RINGING, leg=lc.LEG_CONSULT
        )
        self.assertEqual(consult.status, lc.CANCELLED)
        cancelled = lc.plan_system_end(lc.SIGN_OUT, direction=lc.OUTBOUND, status=lc.RINGING)
        self.assertEqual(cancelled.status, lc.CANCELLED)
        self.assertIsNone(
            lc.plan_system_end(lc.SIGN_OUT, direction=lc.INBOUND, status=lc.COMPLETED)
        )
        self.assertIsNone(lc.plan_system_end(lc.SIGN_OUT, direction=lc.INBOUND, status=lc.QUEUED))


class QueueAndOfferTests(SimpleTestCase):
    def test_unanswered_offer_returns_to_the_queue(self):
        plan = lc.plan_offer_expired(status=lc.RINGING, leg=lc.LEG_CUSTOMER)
        self.assertEqual((plan.status, plan.requeue), (lc.QUEUED, True))
        self.assertIsNone(lc.plan_offer_expired(status=lc.IN_PROGRESS, leg=lc.LEG_CUSTOMER))

    def test_unanswered_consultation_is_missed(self):
        plan = lc.plan_offer_expired(status=lc.RINGING, leg=lc.LEG_CONSULT)
        self.assertEqual(plan.status, lc.MISSED)

    def test_queue_timeout_is_a_missed_call(self):
        plan = lc.plan_queue_timeout(status=lc.QUEUED)
        self.assertEqual((plan.status, plan.end_reason), (lc.MISSED, lc.QUEUE_TIMEOUT))
        self.assertIn(lc.QUEUE_TIMEOUT, lc.MISSED_CUSTOMER_REASONS)
        self.assertIsNone(lc.plan_queue_timeout(status=lc.RINGING))

    def test_caller_hanging_up_in_the_queue_is_abandoned(self):
        plan = lc.plan_provider_event(lc.EV_ABANDONED, direction=lc.INBOUND, status=lc.QUEUED)
        self.assertEqual((plan.status, plan.end_reason), (lc.MISSED, lc.CALLER_ABANDONED))

    def test_busy_and_failure_on_outbound_calls(self):
        busy = lc.plan_provider_event(lc.EV_BUSY, direction=lc.OUTBOUND, status=lc.RINGING)
        self.assertEqual((busy.status, busy.end_reason), (lc.NO_ANSWER, lc.END_BUSY))
        failed = lc.plan_provider_event(lc.EV_FAILED, direction=lc.OUTBOUND, status=lc.IN_PROGRESS)
        self.assertEqual((failed.status, failed.end_reason), (lc.FAILED, lc.PROVIDER_FAILURE))

    def test_consultation_ignores_remote_party_events(self):
        self.assertIsNone(
            lc.plan_provider_event(
                lc.EV_HANGUP, direction=lc.OUTBOUND, status=lc.IN_PROGRESS, leg=lc.LEG_CONSULT
            )
        )


class DtmfTests(SimpleTestCase):
    def test_valid_digits_on_a_connected_call(self):
        self.assertEqual(lc.check_dtmf(" 12*# ", status=lc.IN_PROGRESS, on_hold=False), "12*#")

    def test_invalid_digits(self):
        for digits in ("", "12a", "1" * (lc.DTMF_MAX_DIGITS + 1), "1 2"):
            with self.subTest(digits=digits), self.assertRaises(lc.InvalidDigits):
                lc.check_dtmf(digits, status=lc.IN_PROGRESS, on_hold=False)

    def test_only_on_a_connected_customer_call_not_on_hold(self):
        for status, on_hold, leg in (
            (lc.RINGING, False, lc.LEG_CUSTOMER),
            (lc.IN_PROGRESS, True, lc.LEG_CUSTOMER),
            (lc.IN_PROGRESS, False, lc.LEG_CONSULT),
            (lc.COMPLETED, False, lc.LEG_CUSTOMER),
        ):
            with self.subTest(status=status, leg=leg), self.assertRaises(lc.InvalidCallTransition):
                lc.check_dtmf("1", status=status, on_hold=on_hold, leg=leg)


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
        endpoint = AgentEndpoint(agent_id="agent-1")
        self.assertIsNone(provider.originate("sim-call-1", "+201000000000", endpoint))
        self.assertIsNone(provider.connect_agent("sim-call-1", endpoint))
        self.assertIsNone(provider.send_dtmf("sim-call-1", "12#"))
        self.assertIsNone(provider.transfer("sim-call-1", endpoint, "blind"))
        for command in ("answer", "reject", "hangup", "hold", "resume", "mute", "unmute"):
            self.assertIsNone(getattr(provider, command)("sim-call-1"))

    def test_test_adapter_never_accepts_webhooks_or_returns_audio(self):
        provider = SimulatedProvider()
        self.assertFalse(provider.webhooks_enabled)
        self.assertEqual(provider.health().state, HEALTH_SIMULATED)
        with self.assertRaises(ProviderError):
            provider.fetch_recording("any")

    def test_unconfigured_provider_refuses_every_command(self):
        provider = UnconfiguredProvider()
        endpoint = AgentEndpoint(agent_id="agent-1")
        self.assertEqual(provider.health().state, HEALTH_NOT_CONFIGURED)
        self.assertFalse(provider.webhooks_enabled)
        with self.assertRaises(ProviderNotConfigured):
            provider.originate("x", "+201000000000", endpoint)
        with self.assertRaises(ProviderNotConfigured):
            provider.hangup("x")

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
