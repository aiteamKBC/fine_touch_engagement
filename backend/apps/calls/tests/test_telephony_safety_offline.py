"""Production telephony safety and connection-state reporting (owner decision 2026-12-14).

Offline (no database): the environment rules of the provider registry and its start-up check,
the availability state, refusals of call operations while the telephone service is unavailable,
and the correction of the call record when a provider command fails.
"""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest import mock

from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from apps.calls import engine, services, transfers
from apps.calls import lifecycle as lc
from apps.telephony import checks, registry
from apps.telephony import status as telephony_status
from apps.telephony.ports import (
    HEALTH_HEALTHY,
    HEALTH_NOT_CONFIGURED,
    HEALTH_SIMULATED,
    HEALTH_UNREACHABLE,
    ProviderHealth,
)

NOW = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


class FakeRealProvider:
    """A stand-in for a future real adapter (no network): health is scripted per test."""

    code = "fake_real"
    is_simulated = False
    webhooks_enabled = False

    def __init__(self, health=None, error=None):
        self._health = health or ProviderHealth(HEALTH_HEALTHY, "", NOW)
        self._error = error
        self.health_calls = 0

    def health(self):
        self.health_calls += 1
        if self._error:
            raise self._error
        return self._health


def _with_provider(test, provider):
    patcher = mock.patch.object(registry, "get_provider", return_value=provider)
    test.addCleanup(patcher.stop)
    patcher.start()
    for target in (telephony_status, services, engine):
        if hasattr(target, "get_provider"):
            p = mock.patch.object(target, "get_provider", return_value=provider)
            test.addCleanup(p.stop)
            p.start()


class RegistryEnvironmentRulesTests(SimpleTestCase):
    def test_development_and_test_may_use_the_test_adapter_and_none(self):
        for environment in ("development", "test"):
            self.assertIsNone(registry.configuration_error("simulated", environment))
            self.assertIsNone(registry.configuration_error("none", environment))

    def test_production_refuses_the_test_adapter_even_when_selected_explicitly(self):
        problem = registry.configuration_error("simulated", "production")
        self.assertIn("never uses the test adapter", problem)

    def test_production_may_run_without_a_provider(self):
        # Owner revision 2026-12-14: production starts with telephony "not configured".
        self.assertIsNone(registry.configuration_error("none", "production"))

    def test_unset_provider_is_refused_where_no_default_exists(self):
        self.assertIn("not set", registry.configuration_error("", "production"))

    def test_unknown_provider_is_refused_everywhere(self):
        for environment in ("development", "production"):
            self.assertIn("no adapter", registry.configuration_error("acme", environment))

    def test_production_accepts_a_registered_real_adapter(self):
        with mock.patch.dict(registry.ADAPTERS, {"fake_real": FakeRealProvider}):
            self.assertIsNone(registry.configuration_error("fake_real", "production"))

    def test_get_provider_raises_instead_of_falling_back(self):
        registry.get_provider.cache_clear()
        self.addCleanup(registry.get_provider.cache_clear)
        with (
            override_settings(FTEC_ENVIRONMENT="production", TELEPHONY_PROVIDER="simulated"),
            self.assertRaises(ImproperlyConfigured),
        ):
            registry.get_provider()

    def test_test_settings_default_to_the_test_adapter(self):
        registry.get_provider.cache_clear()
        self.addCleanup(registry.get_provider.cache_clear)
        self.assertTrue(registry.get_provider().is_simulated)

    def test_production_without_provider_starts_and_reports_not_configured(self):
        registry.get_provider.cache_clear()
        self.addCleanup(registry.get_provider.cache_clear)
        with override_settings(FTEC_ENVIRONMENT="production", TELEPHONY_PROVIDER="none"):
            self.assertEqual(checks.telephony_provider_check(None), [])
            registry.get_provider.cache_clear()
            provider = registry.get_provider()
            self.assertFalse(provider.is_simulated)
            summary = telephony_status.summary()
            with self.assertRaises(services.TelephonyNotConfigured):
                services.place_call(SimpleNamespace(pk=1), "+201000000000")
        self.assertEqual(
            summary,
            {
                "configured": False,
                "test_mode": False,
                "state": HEALTH_NOT_CONFIGURED,
                "available": False,
            },
        )

    def test_production_settings_default_to_not_configured(self):
        source = (registry.settings.BASE_DIR / "config/settings/production.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('TELEPHONY_PROVIDER = TELEPHONY_PROVIDER or "none"', source)
        self.assertIn('FTEC_ENVIRONMENT = "production"', source)

    def test_startup_check_reports_production_misconfiguration(self):
        with override_settings(FTEC_ENVIRONMENT="production", TELEPHONY_PROVIDER="simulated"):
            errors = checks.telephony_provider_check(None)
        self.assertEqual([e.id for e in errors], ["telephony.E001"])
        with override_settings(FTEC_ENVIRONMENT="test", TELEPHONY_PROVIDER="simulated"):
            self.assertEqual(checks.telephony_provider_check(None), [])


@override_settings(CACHES=LOCMEM)
class TelephonyStatusTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_test_adapter_is_available_and_reported_as_test_mode(self):
        registry.get_provider.cache_clear()
        self.addCleanup(registry.get_provider.cache_clear)
        summary = telephony_status.summary()
        self.assertEqual(
            summary,
            {"configured": True, "test_mode": True, "state": HEALTH_SIMULATED, "available": True},
        )

    def test_not_configured_is_unavailable(self):
        registry.get_provider.cache_clear()
        self.addCleanup(registry.get_provider.cache_clear)
        with override_settings(TELEPHONY_PROVIDER="none"):
            registry.get_provider.cache_clear()
            summary = telephony_status.summary()
        self.assertEqual(summary["state"], HEALTH_NOT_CONFIGURED)
        self.assertFalse(summary["configured"])
        self.assertFalse(summary["available"])

    def test_real_adapter_health_is_cached_between_checks(self):
        provider = FakeRealProvider()
        _with_provider(self, provider)
        self.assertTrue(telephony_status.is_available(telephony_status.current()))
        telephony_status.current()
        self.assertEqual(provider.health_calls, 1)

    def test_failing_health_check_reports_unreachable(self):
        _with_provider(self, FakeRealProvider(error=OSError("network down")))
        health = telephony_status.current()
        self.assertEqual((health.state, health.detail), (HEALTH_UNREACHABLE, "health_check_failed"))
        self.assertFalse(telephony_status.is_available(health))

    def test_connectivity_failure_marks_unreachable_until_rechecked(self):
        provider = FakeRealProvider()
        _with_provider(self, provider)
        telephony_status.current()
        telephony_status.mark_unreachable("timeout")
        self.assertEqual(telephony_status.current().state, HEALTH_UNREACHABLE)
        self.assertEqual(telephony_status.refresh_if_due().state, HEALTH_HEALTHY)
        self.assertTrue(telephony_status.summary()["available"])

    def test_non_connectivity_errors_do_not_mark_unreachable(self):
        _with_provider(self, FakeRealProvider())
        telephony_status.current()
        telephony_status.mark_unreachable("invalid_number")
        self.assertEqual(telephony_status.current().state, HEALTH_HEALTHY)


@override_settings(CACHES=LOCMEM)
class RefusalTests(SimpleTestCase):
    """No call operation is accepted (and later shown as done) while the service is down."""

    def setUp(self):
        cache.clear()
        _with_provider(
            self, FakeRealProvider(health=ProviderHealth(HEALTH_UNREACHABLE, "timeout", NOW))
        )
        self.agent = SimpleNamespace(pk="agent-1")
        own = mock.patch.object(services, "_own", return_value=None)
        self.addCleanup(own.stop)
        own.start()
        self.locked = mock.patch.object(engine, "run_locked", return_value="call")
        self.addCleanup(self.locked.stop)
        self.run_locked = self.locked.start()

    def test_place_call_is_refused(self):
        with self.assertRaises(services.TelephonyUnavailable) as ctx:
            services.place_call(self.agent, "+201001234567")
        self.assertEqual(
            (ctx.exception.status_code, ctx.exception.code), (503, "telephony_unavailable")
        )

    def test_actions_needing_the_provider_are_refused(self):
        for action in (lc.ANSWER, lc.HOLD, lc.RESUME, lc.MUTE, lc.UNMUTE):
            with self.subTest(action=action), self.assertRaises(services.TelephonyUnavailable):
                services.agent_action(self.agent, "c-1", action)
        with self.assertRaises(services.TelephonyUnavailable):
            services.send_dtmf(self.agent, "c-1", "12")
        with self.assertRaises(services.TelephonyUnavailable):
            transfers.start_transfer(self.agent, "c-1", target_agent_id="a-2", mode="blind")
        self.run_locked.assert_not_called()

    def test_decline_and_hang_up_stay_possible_so_no_agent_is_stuck(self):
        for action in (lc.DECLINE, lc.HANGUP):
            self.assertEqual(services.agent_action(self.agent, "c-1", action), "call")


@override_settings(CACHES=LOCMEM)
class FailedCommandCorrectionTests(SimpleTestCase):
    """After a failed command the call record must not claim what the provider did not do."""

    def setUp(self):
        cache.clear()
        self.events = []
        add = mock.patch.object(
            engine, "add_event", side_effect=lambda call, ev, *a, **k: self.events.append(ev)
        )
        self.addCleanup(add.stop)
        add.start()
        self.applied = []
        apply = mock.patch.object(
            engine,
            "apply_plan",
            side_effect=lambda call, presence, plan, now: self.applied.append(plan),
        )
        self.addCleanup(apply.stop)
        apply.start()

    def _fail(self, command, call):
        call.save = mock.Mock()
        with mock.patch.object(
            engine, "run_locked", side_effect=lambda cid, work: work(None, call)
        ):
            engine.record_provider_error("c-1", command, "rejected")
        return call

    @staticmethod
    def _call(**kw):
        values = {
            "status": lc.IN_PROGRESS,
            "direction": lc.INBOUND,
            "leg": lc.LEG_CUSTOMER,
            "on_hold": False,
            "muted": False,
        }
        values.update(kw)
        return SimpleNamespace(**values)

    def test_failed_hold_is_undone(self):
        call = self._fail("hold", self._call(on_hold=True))
        self.assertFalse(call.on_hold)
        self.assertEqual(self.events, [lc.EV_PROVIDER_ERROR, lc.EV_RESUMED])
        call.save.assert_called_once()

    def test_failed_unmute_is_undone(self):
        call = self._fail("unmute", self._call(muted=False))
        self.assertTrue(call.muted)
        self.assertEqual(self.events, [lc.EV_PROVIDER_ERROR, lc.EV_MUTED])

    def test_failed_answer_fails_the_call(self):
        self._fail("answer", self._call())
        self.assertEqual(self.events, [lc.EV_PROVIDER_ERROR, lc.EV_FAILED])
        self.assertEqual(self.applied[0].end_reason, lc.PROVIDER_FAILURE)

    def test_failed_originate_fails_the_ringing_call(self):
        self._fail("originate", self._call(status=lc.RINGING, direction=lc.OUTBOUND))
        self.assertEqual(self.applied[0].status, lc.FAILED)

    def test_failed_dtmf_is_recorded_without_changing_the_call(self):
        call = self._fail("send_dtmf", self._call())
        self.assertEqual(self.events, [lc.EV_PROVIDER_ERROR])
        call.save.assert_not_called()

    def test_connectivity_failure_marks_the_service_unreachable(self):
        with mock.patch.object(telephony_status, "mark_unreachable") as mark:
            self._fail("hold", self._call(on_hold=True))
        mark.assert_called_once_with("rejected")
