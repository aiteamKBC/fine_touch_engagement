"""Synchronisation findings Y-01 to Y-04 (owner prompt "Master Implementation, Remediation &
Operational Readiness", 2026-12-18).

Offline: the channel session, the engine and the cache-backed marker are mocked or in-memory;
no channel database and no central CRM table is touched.
"""

from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase
from django.utils import timezone

from apps.channel_sync import engine, monitoring, tasks


class SnapshotExplanationTests(SimpleTestCase):
    """Y-01: a full comparison is explained by every change visible in its snapshot."""

    def cursor(self):
        cur = mock.MagicMock()
        cur.fetchall.return_value = []
        session = SimpleNamespace(conn=mock.MagicMock())
        session.conn.cursor.return_value.__enter__.return_value = cur
        return session, cur

    def test_without_upper_bound_every_visible_change_is_read(self):
        session, cur = self.cursor()
        engine.read_events(session, 100, None)
        sql, params = cur.execute.call_args.args
        self.assertNotIn("txid <", sql)
        self.assertEqual(params, ["100"])

    def test_incremental_windows_keep_their_bound(self):
        session, cur = self.cursor()
        engine.read_events(session, 100, 200)
        sql, params = cur.execute.call_args.args
        self.assertIn("txid < %s::text::xid8", sql)
        self.assertEqual(params, ["100", "200"])

    def test_the_snapshot_reads_events_without_the_horizon_bound(self):
        import inspect

        source = inspect.getsource(engine._snapshot_in_session)
        self.assertIn("read_events(session, source.cursor_xid, None)", source)


class DriftTests(SimpleTestCase):
    """Y-02: repaired discrepancies do not keep a channel in drift for 30 days."""

    def facts(self, **extra):
        now = timezone.now()
        base = {
            "state": "live",
            "enabled": True,
            "cursor": True,
            "capture_status": "verified",
            "consecutive_failures": 0,
            "last_success_at": now,
            "last_reconciled_at": now - timedelta(minutes=10),
            "tables_drift": False,
            "unexplained_discrepancies": 0,
        }
        base.update(extra)
        return base, now

    def test_healthy_without_unrepaired_differences(self):
        facts, now = self.facts()
        self.assertEqual(monitoring.channel_issues(facts, now), [])

    def test_unrepaired_unexplained_differences_are_drift(self):
        facts, now = self.facts(unexplained_discrepancies=1)
        self.assertIn("drift", monitoring.channel_issues(facts, now))

    def test_monitor_counts_only_unrepaired_unexplained_discrepancies(self):
        import inspect

        source = inspect.getsource(monitoring)
        expected = 'sum(r["unrepaired"] for r in summary if r["cause"] == "unexplained")'
        self.assertIn(expected, source)


class FollowUpTests(SimpleTestCase):
    """Y-03: the identity follow-up is retried until it succeeds; outbound is independent."""

    def setUp(self):
        cache.clear()

    def run_cycle(self, status, *, resolve_error=None, deliver_error=None):
        with (
            mock.patch.object(tasks.engine, "consume", return_value=SimpleNamespace(status=status)),
            mock.patch.object(tasks.identity, "resolve", side_effect=resolve_error) as resolve,
            mock.patch.object(tasks.identity, "detect_changes"),
            mock.patch("apps.business.lifecycle.qualify_safely"),
            mock.patch.object(tasks.outbound, "deliver_due", side_effect=deliver_error) as deliver,
        ):
            try:
                result = tasks.run_cycle("kent_wnl")
            except Exception as exc:  # noqa: BLE001
                result = exc
        return result, resolve, deliver

    def test_a_failed_follow_up_is_retried_by_the_next_idle_cycle(self):
        result, _resolve, deliver = self.run_cycle("applied", resolve_error=RuntimeError("down"))
        self.assertIsInstance(result, RuntimeError)
        deliver.assert_called_once()  # outbound still delivered
        self.assertTrue(tasks.follow_up_pending("kent_wnl"))
        result, resolve, _deliver = self.run_cycle("idle")
        self.assertEqual(result[0], "idle")
        resolve.assert_called_once()
        self.assertFalse(tasks.follow_up_pending("kent_wnl"))

    def test_idle_cycles_skip_the_follow_up_when_nothing_is_pending(self):
        _result, resolve, _deliver = self.run_cycle("idle")
        resolve.assert_not_called()

    def test_outbound_failure_does_not_skip_the_follow_up(self):
        result, resolve, _deliver = self.run_cycle("applied", deliver_error=RuntimeError("x"))
        self.assertIsInstance(result, RuntimeError)
        resolve.assert_called_once()
        self.assertFalse(tasks.follow_up_pending("kent_wnl"))


class EventIdentityTests(SimpleTestCase):
    """Y-04: events of a reinstalled change log (ids restarting) are kept, and status updates
    stay within the window's transactions."""

    def test_status_updates_are_limited_to_the_window(self):
        events = [
            engine.SourceEvent(1, 5000, "orders", "UPDATE", "7", "", timezone.now()),
            engine.SourceEvent(2, 5001, "orders", "UPDATE", "8", "", timezone.now()),
        ]
        with mock.patch.object(engine, "InboundEvent") as model:
            engine._store_events(SimpleNamespace(), SimpleNamespace(), events, [2], timezone.now())
        manager = model.objects
        self.assertTrue(manager.bulk_create.call_args.kwargs["ignore_conflicts"])
        for call in manager.filter.call_args_list:
            self.assertEqual(call.kwargs["source_xid__in"], {5000, 5001})
