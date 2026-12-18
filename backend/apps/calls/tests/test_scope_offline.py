"""Test telephony kept apart from real operations (O-01/O-02/O-03, 2026-12-18).

Offline: querysets are mocked; the filters are checked as arguments.
"""

from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, override_settings

from apps.calls import callbacks, dispatch, engine, scope
from apps.calls.models import Callback


class ScopeTests(SimpleTestCase):
    @override_settings(TELEPHONY_PROVIDER="none")
    def test_real_operation_never_works_test_records(self):
        self.assertFalse(scope.test_mode())
        self.assertEqual(scope.call_filter(), {"provider": "none"})
        self.assertEqual(scope.callback_filter(), {"is_test": False})

    @override_settings(TELEPHONY_PROVIDER="simulated")
    def test_authorised_testing_only_works_test_records(self):
        self.assertTrue(scope.test_mode())
        self.assertEqual(scope.callback_filter(), {"is_test": True})

    def test_development_no_longer_defaults_to_the_test_adapter(self):
        from pathlib import Path

        source = (Path(__file__).resolve().parents[3] / "config/settings/development.py").read_text(
            encoding="utf-8"
        )
        self.assertIn('TELEPHONY_PROVIDER = TELEPHONY_PROVIDER or "none"', source)

    @override_settings(TELEPHONY_PROVIDER="none")
    def test_queue_and_capacity_count_only_the_active_provider(self):
        with mock.patch.object(dispatch.Call, "objects") as calls:
            dispatch.queue_length()
            dispatch.lines_in_use()
        for call in calls.filter.call_args_list:
            self.assertEqual(call.kwargs["provider"], "none")

    @override_settings(TELEPHONY_PROVIDER="none")
    def test_agents_see_only_real_callbacks(self):
        with mock.patch.object(callbacks.Callback, "objects") as manager:
            callbacks.list_for_agent(SimpleNamespace(pk=1))
        self.assertEqual(manager.filter.call_args.kwargs, {"is_test": False})

    @override_settings(TELEPHONY_PROVIDER="none")
    def test_a_test_callback_cannot_be_reserved_in_real_operation(self):
        test_callback = SimpleNamespace(is_test=True, status=Callback.OPEN, reserved_by_id=None)
        with (
            mock.patch.object(callbacks, "_lock", return_value=test_callback),
            mock.patch.object(callbacks, "transaction"),
            self.assertRaises(callbacks.CallbackUnavailable),
        ):
            callbacks.reserve(SimpleNamespace(pk=1), "id")

    def test_missed_calls_count_on_callbacks_of_their_own_kind(self):
        call = SimpleNamespace(remote_number="+201000000000", is_test=True)
        existing = SimpleNamespace(missed_count=1, save=mock.Mock())
        with mock.patch.object(engine.Callback, "objects") as manager:
            manager.select_for_update.return_value.filter.return_value.first.return_value = existing
            engine.register_missed_call(call, now=None)
        kwargs = manager.select_for_update.return_value.filter.call_args.kwargs
        self.assertEqual(kwargs["is_test"], True)
        self.assertEqual(existing.missed_count, 2)
