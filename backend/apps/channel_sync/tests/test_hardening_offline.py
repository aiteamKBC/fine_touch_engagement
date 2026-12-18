"""Regression tests for the synchronisation hardening (owner prompt "Synchronization and Data
Quality Hardening", 2026-12-16; one class per audit finding).

Offline: the database, the channel connections and the ORM are mocked. These tests prove the
logic only; they do not prove real-database reliability (that needs the isolated integration
environment described in Engineering/integration/central-crm-sync-hardening-checkpoint.md).
"""

from contextlib import contextmanager, nullcontext
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase

from apps.channel_mirror import spec as s
from apps.channel_sync import engine, identity, integrity, monitoring, quotes, source_db, tasks
from apps.channel_sync import vocabulary as v
from apps.channel_sync.api import views as api_views
from apps.core.errors import DomainError

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
TABLE = s.Table(
    name="sample",
    source="sample",
    pk=s.BIGINT,
    columns=(s.Column("title", s.TEXT), s.Column("price", s.MONEY), s.Column("meta", s.JSON)),
)
CHANNEL = s.Channel(code="kent_wnl", schema="src_kent_wnl", model_prefix="Wnl", tables=(TABLE,))
FAKE_TX = SimpleNamespace(atomic=lambda: nullcontext())


def _catalog(table=TABLE, types=None, triggers=("O", "O")):
    cols = {"id": "bigint", "title": "text", "price": "numeric(14,2)", "meta": "jsonb"}
    cols.update(types or {})
    trig = {}
    if triggers[0]:
        trig[integrity.ROW_TRIGGER] = triggers[0]
    if triggers[1]:
        trig[integrity.TRUNCATE_TRIGGER] = triggers[1]
    return {table.source: trig}, {table.source: cols}


# --- H5: trigger coverage and schema compatibility -------------------------------------------
class CaptureIntegrityTests(SimpleTestCase):
    def test_all_triggers_enabled_and_schema_compatible_is_verified(self):
        report = integrity.evaluate(CHANNEL, *_catalog(), capture_installed=True)
        self.assertEqual(report.status, v.CAPTURE_VERIFIED)
        self.assertTrue(report.ok)

    def test_a_missing_trigger_is_reported_per_table(self):
        report = integrity.evaluate(
            CHANNEL, *_catalog(triggers=("O", None)), capture_installed=True
        )
        self.assertEqual(report.status, "triggers_missing")
        self.assertEqual(report.triggers_missing, ["sample:crm_sync_capture_truncate"])

    def test_disabled_or_replica_only_triggers_do_not_count(self):
        for state in ("D", "R"):
            report = integrity.evaluate(
                CHANNEL, *_catalog(triggers=(state, "O")), capture_installed=True
            )
            self.assertEqual(report.status, "triggers_missing")
            self.assertEqual(report.triggers_disabled, ["sample:crm_sync_capture"])

    def test_missing_or_incompatible_columns_block_everything(self):
        triggers, columns = _catalog()
        del columns["sample"]["title"]
        self.assertEqual(
            integrity.evaluate(CHANNEL, triggers, columns, capture_installed=True).columns_missing,
            ["sample.title"],
        )
        report = integrity.evaluate(
            CHANNEL, *_catalog(types={"price": "numeric(12,3)"}), capture_installed=True
        )
        self.assertEqual(report.status, "schema_incompatible")
        self.assertEqual(report.columns_incompatible, ["sample.price"])

    def test_type_rules(self):
        self.assertTrue(integrity.compatible(s.MONEY, "numeric(14,2)"))
        self.assertTrue(integrity.compatible(s.MONEY, "integer"))
        self.assertFalse(integrity.compatible(s.MONEY, "numeric"))  # unbounded decimals
        self.assertFalse(integrity.compatible(s.MONEY, "double precision"))
        self.assertFalse(integrity.compatible(s.MONEY, "text"))
        self.assertTrue(integrity.compatible(s.DIM, "numeric(8,1)"))
        self.assertFalse(integrity.compatible(s.DIM, "numeric(8,2)"))
        self.assertTrue(integrity.compatible(s.TEXT, "character varying(200)"))
        self.assertTrue(integrity.compatible(s.TS, "timestamp with time zone"))
        self.assertTrue(integrity.compatible(s.JSON, "jsonb"))
        self.assertFalse(integrity.compatible(s.UUID, "text"))

    def test_new_source_columns_are_counted_never_copied(self):
        report = integrity.evaluate(
            CHANNEL, *_catalog(types={"password": "text"}), capture_installed=True
        )
        self.assertTrue(report.ok)
        self.assertEqual(report.new_source_columns, 1)

    def test_without_change_log_the_status_is_not_installed(self):
        report = integrity.evaluate(
            CHANNEL, *_catalog(triggers=(None, None)), capture_installed=False
        )
        self.assertEqual(report.status, "not_installed")
        self.assertFalse(report.ok)


# --- H1: one writer per channel, lock before snapshot, cursor never rewinds -------------------
@contextmanager
def _session(calls, **kw):
    calls.append("open_snapshot")
    yield SimpleNamespace(
        conn=None,
        horizon_xid=kw.get("horizon", 100),
        capture_installed=kw.get("installed", True),
        max_purged_xid=kw.get("purged"),
        uses_owner_role=False,
    )


class SerialisationTests(SimpleTestCase):
    def test_the_lock_is_taken_before_the_channel_snapshot_is_opened(self):
        calls = []
        ok = integrity.CaptureReport(status=v.CAPTURE_VERIFIED)
        with (
            mock.patch.object(engine, "transaction", FAKE_TX),
            mock.patch.object(engine, "_lock", side_effect=lambda code: calls.append("lock")),
            mock.patch.object(source_db, "open_snapshot", lambda *a, **k: _session(calls)),
            mock.patch.object(engine, "_verify", return_value=ok),
            mock.patch.object(engine, "_snapshot_in_session", return_value=("run", "counts")),
        ):
            engine.reconcile("kent_wnl")
        self.assertEqual(calls, ["lock", "open_snapshot"])

    def test_a_busy_channel_is_skipped_not_failed(self):
        with (
            mock.patch.object(engine, "transaction", FAKE_TX),
            mock.patch.object(engine, "_lock", side_effect=engine.SyncBusy()),
            mock.patch.object(engine, "_record_failure") as failure,
            mock.patch.object(source_db, "open_snapshot") as opened,
            self.assertRaises(engine.SyncBusy),
        ):
            engine.reconcile("kent_wnl")
        failure.assert_not_called()
        opened.assert_not_called()

    def _live(self, **kw):
        return SimpleNamespace(
            enabled=True,
            state="live",
            cursor_xid=50,
            consecutive_failures=kw.get("failures", 0),
            last_failure_at=kw.get("failed_at"),
        )

    def test_consume_reports_busy_without_recording_a_failure(self):
        with (
            mock.patch.object(engine.Source.objects, "get", return_value=self._live()),
            mock.patch.object(engine, "transaction", FAKE_TX),
            mock.patch.object(engine, "_lock", side_effect=engine.SyncBusy()),
            mock.patch.object(engine, "_record_failure") as failure,
        ):
            self.assertEqual(engine.consume("kent_wnl").status, "busy")
        failure.assert_not_called()

    def test_the_cursor_only_moves_forward(self):
        self.assertEqual(engine.raise_cursor(None, 40), 40)
        self.assertEqual(engine.raise_cursor(50, 40), 50)  # an older horizon never rewinds it
        self.assertEqual(engine.raise_cursor(50, 60), 60)


# --- Batching ----------------------------------------------------------------------------------
class WindowBatchingTests(SimpleTestCase):
    def test_a_window_below_the_limit_reaches_the_horizon(self):
        self.assertEqual(engine.window_upper([], 100, 3), 100)
        self.assertEqual(engine.window_upper([5, 6], 100, 3), 100)

    def test_a_full_batch_stops_after_its_last_transaction(self):
        self.assertEqual(engine.window_upper([5, 6, 7], 100, 3), 8)
        self.assertEqual(engine.window_upper([97, 98, 99], 100, 3), 100)


# --- Failure detection, retry and pause --------------------------------------------------------
class FailureHandlingTests(SimpleTestCase):
    def test_backoff_grows_and_is_capped(self):
        self.assertEqual(engine.retry_delay(1), timedelta(seconds=10))
        self.assertEqual(engine.retry_delay(3), timedelta(seconds=40))
        self.assertEqual(engine.retry_delay(30), engine.RETRY_CAP)

    def test_a_failing_channel_waits_for_its_backoff(self):
        source = SimpleNamespace(consecutive_failures=2, last_failure_at=NOW)
        self.assertFalse(engine.is_due(source, NOW + timedelta(seconds=10)))
        self.assertTrue(engine.is_due(source, NOW + timedelta(seconds=20)))
        self.assertTrue(engine.is_due(SimpleNamespace(consecutive_failures=0), NOW))

    def test_consume_during_backoff_does_not_touch_the_channel(self):
        live = SimpleNamespace(
            enabled=True,
            state="live",
            cursor_xid=1,
            consecutive_failures=3,
            last_failure_at=datetime.now(UTC),
        )
        with (
            mock.patch.object(engine.Source.objects, "get", return_value=live),
            mock.patch.object(source_db, "open_snapshot") as opened,
        ):
            self.assertEqual(engine.consume("kent_wnl").status, "backoff")
        opened.assert_not_called()

    def test_pause_after_repeated_failures_or_at_once_for_integrity(self):
        self.assertFalse(engine.should_pause("live", 4, "OperationalError"))
        self.assertTrue(engine.should_pause("live", v.PAUSE_AFTER_FAILURES, "OperationalError"))
        self.assertTrue(engine.should_pause("live", 1, "capture_triggers_missing"))
        self.assertTrue(engine.should_pause("live", 1, "mass_tombstone_refused"))
        self.assertFalse(engine.should_pause("not_installed", 9, "capture_triggers_missing"))

    def test_an_integrity_failure_is_recorded_with_its_report(self):
        live = SimpleNamespace(
            enabled=True, state="live", cursor_xid=1, consecutive_failures=0, last_failure_at=None
        )
        bad = integrity.CaptureReport(status="triggers_missing", triggers_missing=["t:x"])
        with (
            mock.patch.object(engine.Source.objects, "get", return_value=live),
            mock.patch.object(engine, "transaction", FAKE_TX),
            mock.patch.object(engine, "_lock"),
            mock.patch.object(source_db, "open_snapshot", lambda *a, **k: _session([])),
            mock.patch.object(engine, "_verify", return_value=bad),
            mock.patch.object(engine, "_record_failure") as failure,
            self.assertRaises(engine.CaptureIntegrityError),
        ):
            engine.consume("kent_wnl")
        exc = failure.call_args.args[2]
        self.assertEqual(exc.code, "capture_triggers_missing")
        self.assertIs(exc.report, bad)
        self.assertIn(exc.code, v.IMMEDIATE_PAUSE_ERRORS)


# --- C2: discrepancies recorded before repair -------------------------------------------------
class ComparisonPlanTests(SimpleTestCase):
    def test_every_difference_is_classified(self):
        plan = engine.plan_table(
            {"1": "a", "2": "b", "3": "c", "4": "d"},
            {"1": ("a", False), "2": ("x", False), "3": ("c", True), "9": ("z", False)},
        )
        self.assertEqual(plan.missing, ["4"])
        self.assertEqual(plan.changed, ["2"])
        self.assertEqual(plan.removed_but_present, ["3"])
        self.assertEqual(plan.extra, ["9"])
        self.assertEqual(plan.unchanged, 1)
        self.assertEqual(sorted(plan.to_apply), ["2", "3", "4"])

    def test_changed_fields_names_only_and_json_text_is_decoded(self):
        names = engine.changed_fields(
            TABLE, (1, "A", Decimal("10.00"), {"k": 1}), (1, "A", Decimal("12.00"), '{"k": 1}')
        )
        self.assertEqual(names, ["price"])

    def test_cause_of_differences(self):
        cause = engine.discrepancy_cause
        self.assertIsNone(
            cause(kind="snapshot", state="not_installed", gap=False, mirror_empty=True)
        )
        self.assertEqual(
            cause(kind="reconcile", state="not_installed", gap=False, mirror_empty=False),
            "catch_up",
        )
        self.assertEqual(
            cause(kind="reconcile", state="live", gap=False, mirror_empty=False), "unexplained"
        )
        self.assertEqual(
            cause(kind="reconcile", state="live", gap=True, mirror_empty=False), "retention_gap"
        )

    def _full_table(self, explained=frozenset()):
        rows = [(1, "A", Decimal("10.00"), None), (2, "B", Decimal("5.00"), None)]
        hashes = {str(r[0]): engine.row_hash(TABLE, r) for r in rows}
        state = {"1": (hashes["1"], False), "2": ("old", False), "7": ("h", False)}
        events = []

        def evidence(entries, **_):
            events.append(("evidence", [(e.kind, e.row_pk, e.field_names) for e in entries]))

        with (
            mock.patch.object(engine, "read_table", return_value=rows),
            mock.patch.object(engine, "_mirror_state", return_value=state),
            mock.patch.object(
                engine, "_mirror_rows", return_value={"2": (2, "B", Decimal("4.00"), None)}
            ),
            mock.patch.object(engine.Discrepancy.objects, "bulk_create", side_effect=evidence),
            mock.patch.object(
                engine,
                "apply_rows",
                side_effect=lambda *a, **k: (
                    events.append(("apply", [r[0] for r in a[2]]))
                    or engine.Counts(updated=len(a[2]))
                ),
            ),
            mock.patch.object(
                engine,
                "tombstone_keys",
                side_effect=lambda *a, **k: events.append(("tombstone", a[2])) or len(a[2]),
            ),
            mock.patch.object(
                engine,
                "mark_repaired",
                side_effect=lambda entries: events.append(
                    ("repaired", [e.row_pk for e in entries], [e.detected_at for e in entries])
                ),
            ),
            mock.patch.object(engine, "_mirror_fingerprint", return_value=(2, "fp")),
            mock.patch.object(engine.TableState.objects, "update_or_create") as state_saved,
        ):
            counts = engine.full_table(
                SimpleNamespace(conn=None),
                CHANNEL,
                engine.Source(source_system_id="kent_wnl"),
                TABLE,
                run=engine.Run(source_id="kent_wnl"),
                allow_mass=False,
                now=NOW,
                cause="unexplained",
                explained=explained,
            )
        return counts, events, state_saved.call_args.kwargs["defaults"]

    def test_evidence_is_written_before_the_repair_and_the_table_shows_drift(self):
        counts, events, saved = self._full_table()
        self.assertEqual(
            events[0],
            ("evidence", [("changed", "2", ["price"]), ("extra_in_mirror", "7", [])]),
        )
        self.assertEqual(events[1], ("apply", [2]))
        self.assertEqual(events[2], ("tombstone", ["7"]))
        # Stamped repaired only after the repair, and detected during the comparison (not at
        # the run's start, which was the production finding of 2026-12-16).
        self.assertEqual(events[3][0:2], ("repaired", ["2", "7"]))
        self.assertTrue(all(d is not None and d > NOW for d in events[3][2]))
        self.assertEqual(counts.discrepancies, 2)
        self.assertEqual(saved["reconcile_status"], "failed")  # fingerprints mocked unequal

    def test_keys_with_captured_events_are_pending_changes_not_discrepancies(self):
        counts, events, _ = self._full_table(explained={"2"})
        self.assertEqual(events[0], ("evidence", [("extra_in_mirror", "7", [])]))
        self.assertEqual(counts.discrepancies, 1)


# --- Value history -----------------------------------------------------------------------------
class ValueHistoryTests(SimpleTestCase):
    def test_changes_are_recorded_with_previous_and_new_values(self):
        changes = engine.history_changes(
            ("total",),
            {"1": {"total": "10.00"}, "2": {"total": "5.00"}, "3": {"total": "1.00"}},
            {"1": {"total": "12.00"}, "2": {"total": "5.00"}, "4": {"total": "7.00"}},
            ["3"],
        )
        self.assertEqual(
            changes,
            [
                ("1", "update", {"total": "10.00"}, {"total": "12.00"}),
                ("4", "insert", None, {"total": "7.00"}),
                ("3", "delete", {"total": "1.00"}, None),
            ],
        )

    def test_tracked_columns_exist_in_the_mirror_spec_and_hold_no_contact_data(self):
        tables = {(ch.code, t.name): t for ch in s.CHANNELS for t in ch.tables}
        for key, columns in engine.FINANCIAL_COLUMNS.items():
            names = {c.name for c in tables[key].columns}
            self.assertTrue(set(columns) <= names, key)
            self.assertFalse({"name", "phone", "email", "contact"} & set(columns))

    def test_amounts_are_stored_as_exact_strings(self):
        self.assertEqual(engine._jsonable(Decimal("10.50")), "10.50")
        self.assertEqual(engine._jsonable(NOW), NOW.isoformat())


# --- Latency -----------------------------------------------------------------------------------
class LatencyTests(SimpleTestCase):
    def test_percentiles_from_capture_to_application(self):
        events = [
            SimpleNamespace(captured_at=NOW - timedelta(seconds=sec)) for sec in (1, 2, 3, 4, 20)
        ]
        self.assertEqual(engine.latency_ms(events, NOW), (3000, 20000, 20000))
        self.assertIsNone(engine.latency_ms([], NOW))


# --- C1: linked identity changes ---------------------------------------------------------------
class IdentityChangeDetectionTests(SimpleTestCase):
    def _identity(self, phone="01012345678", name="Sara Ali"):
        return identity.Identity(
            "kent_fine_touch", "customer_account", "A", "customer_account", name, phone, ""
        )

    def _baseline(self, ident, customer="C1"):
        h = identity.identity_hashes(ident)
        return SimpleNamespace(
            source_id="kent_fine_touch",
            reference_type="customer_account",
            external_id="A",
            customer_id=customer,
            name_hash=h["name"],
            phone_hash=h["phone"],
            email_hash=h["email"],
        )

    def _run(self, live, baseline, row_state="live"):
        links = mock.MagicMock()
        links.values_list.return_value = [("L1", "kent_fine_touch", "customer_account", "A", "C1")]
        with (
            mock.patch.object(identity, "_live_identities", return_value=live),
            mock.patch.object(identity.ExternalReference.objects, "filter", return_value=links),
            mock.patch.object(
                identity.IdentityBaseline.objects,
                "filter",
                return_value=[baseline] if baseline else [],
            ),
            mock.patch.object(identity, "transaction", FAKE_TX),
            mock.patch.object(
                identity, "_crm_hashes", return_value={"name": "", "phone": "", "email": ""}
            ),
            mock.patch.object(identity, "_owned_by_other", return_value=False),
            mock.patch.object(identity, "_open_conflict", return_value=True) as conflict,
            mock.patch.object(identity, "save_baseline") as saved,
            mock.patch.object(identity, "_mirror_row_state", return_value=row_state),
            mock.patch.object(identity, "crm_services") as crm,
        ):
            outcome = identity.detect_changes("kent_fine_touch")
        return outcome, conflict, saved, crm

    def test_hashes_are_keyed_and_never_contain_the_value(self):
        hashes = identity.identity_hashes(self._identity())
        self.assertNotIn("1012345678", "".join(hashes.values()))
        self.assertEqual(len(hashes["phone"]), 64)
        self.assertEqual(identity.keyed_hash(""), "")
        with self.settings(SECRET_KEY=settings.SECRET_KEY + "x"):
            self.assertNotEqual(
                identity.identity_hashes(self._identity())["phone"], hashes["phone"]
            )

    def test_first_observation_records_a_baseline_without_conflict(self):
        key = ("kent_fine_touch", "customer_account", "A")
        outcome, conflict, saved, _ = self._run({key: self._identity()}, None)
        self.assertEqual(outcome["baseline_recorded"], 1)
        conflict.assert_not_called()
        saved.assert_called_once()

    def test_unchanged_identity_does_nothing(self):
        key = ("kent_fine_touch", "customer_account", "A")
        ident = self._identity()
        outcome, conflict, saved, crm = self._run({key: ident}, self._baseline(ident))
        self.assertEqual(outcome["unchanged"], 1)
        conflict.assert_not_called()
        saved.assert_not_called()

    def test_a_changed_phone_opens_a_conflict_and_never_updates_the_customer(self):
        key = ("kent_fine_touch", "customer_account", "A")
        old = self._identity()
        new = self._identity(phone="01198765432")
        outcome, conflict, saved, crm = self._run({key: new}, self._baseline(old))
        self.assertEqual(outcome["conflict:phone"], 1)
        kwargs = conflict.call_args.kwargs
        self.assertEqual((kwargs["field_name"], kwargs["rule"]), ("phone", "channel_phone_changed"))
        self.assertEqual(kwargs["src_hash"], identity.identity_hashes(new)["phone"])
        saved.assert_called_once()  # the new value becomes the baseline: one conflict per change
        self.assertEqual(crm.method_calls, [])  # nothing written to the CRM customer

    def test_a_deleted_channel_account_keeps_its_link_and_is_recorded_once(self):
        # Retention policy 2026-12-18: the link (evidence of the customer's orders) is kept.
        with mock.patch.object(identity, "_deletion_recorded", return_value=False):
            outcome, conflict, _, crm = self._run({}, None, row_state="deleted")
        self.assertEqual(outcome["source_account_deleted_recorded"], 1)
        crm.unlink_external_reference.assert_not_called()
        self.assertEqual(crm.method_calls, [])  # the CRM customer is never changed
        self.assertEqual(conflict.call_args.kwargs["rule"], "source_record_deleted")
        with mock.patch.object(identity, "_deletion_recorded", return_value=True):
            outcome, conflict, _, crm = self._run({}, None, row_state="deleted")
        self.assertEqual(outcome["source_account_deleted_link_kept"], 1)
        conflict.assert_not_called()  # recorded once, even after staff closed the notice
        crm.unlink_external_reference.assert_not_called()

    def test_an_account_without_a_mirror_row_keeps_its_link_without_a_notice(self):
        outcome, conflict, _, crm = self._run({}, None, row_state="absent")
        self.assertEqual(outcome["source_account_deleted_link_kept"], 1)
        conflict.assert_not_called()
        crm.unlink_external_reference.assert_not_called()

    def test_staff_review_actions_work_before_the_migration_is_applied(self):
        with (
            mock.patch.object(identity, "baselines_installed", return_value=False),
            mock.patch.object(identity.IdentityBaseline.objects, "update_or_create") as write,
        ):
            identity.save_baseline(self._identity(), "C1")
        write.assert_not_called()

    def test_rules(self):
        self.assertEqual(identity.change_rule("name", True), "channel_name_changed")
        self.assertEqual(identity.change_rule("phone", True), "channel_phone_on_other_customer")
        self.assertEqual(identity.change_rule("email", False), "channel_email_changed")
        for rule in ("channel_phone_on_other_customer", "channel_email_changed"):
            self.assertIn(rule, v.CONFLICT_RULES)


# --- H4: quotation → opportunity -------------------------------------------------------------
class QuoteOpportunityTests(SimpleTestCase):
    def test_an_owner_must_be_named_explicitly(self):
        from apps.leads import services as leads

        with self.assertRaises(DomainError) as ctx:
            leads.open_channel_opportunity(
                channel_code="kent_wnl", channel_reference="9", owner=None, created_by=None
            )
        self.assertEqual(ctx.exception.code, "owner_required")

    def test_one_opportunity_per_quotation_request(self):
        from apps.leads import services as leads

        existing = object()
        found = mock.MagicMock()
        found.first.return_value = existing
        with mock.patch.object(leads.Opportunity.objects, "filter", return_value=found):
            result = leads.open_channel_opportunity(
                channel_code="kent_wnl", channel_reference="9", owner="o", created_by="o"
            )
        self.assertEqual(result, (existing, False))

    def test_synchronisation_never_creates_opportunities(self):
        import inspect

        for module in (engine, tasks, identity):
            self.assertNotIn("open_quote_opportunity", inspect.getsource(module))
        self.assertEqual(quotes.CHANNEL, "kent_wnl")


# --- C2: monitoring never reports unproven health ----------------------------------------------
class MonitoringTests(SimpleTestCase):
    HEALTHY = {
        "state": "live",
        "enabled": True,
        "cursor": True,
        "capture_status": "verified",
        "consecutive_failures": 0,
        "last_success_at": NOW - timedelta(seconds=5),
        "last_reconciled_at": NOW - timedelta(minutes=30),
        "tables_drift": False,
        "unexplained_discrepancies": 0,
        "open_conflicts": 0,
        "failed_events": 0,
        "failed_outbound": 0,
    }

    def test_healthy_only_when_every_condition_is_proven(self):
        self.assertEqual(monitoring.channel_issues(self.HEALTHY, NOW), [])
        self.assertEqual(monitoring.channel_status([]), "healthy")

    def test_each_condition_produces_its_issue(self):
        cases = {
            "not_synchronising": {"state": "not_installed"},
            "paused": {"state": "paused"},
            "integrity_failure": {"capture_status": None},
            "failing": {"consecutive_failures": 2},
            "stale": {"last_success_at": NOW - timedelta(minutes=5)},
            "drift": {"unexplained_discrepancies": 3},
            "reconciliation_overdue": {"last_reconciled_at": None},
            "attention": {"open_conflicts": 1},
        }
        for issue, change in cases.items():
            with self.subTest(issue=issue):
                issues = monitoring.channel_issues({**self.HEALTHY, **change}, NOW)
                self.assertIn(issue, issues)
                self.assertNotEqual(monitoring.channel_status(issues), "healthy")

    def test_the_most_severe_issue_is_the_status(self):
        issues = monitoring.channel_issues(
            {**self.HEALTHY, "state": "not_installed", "last_success_at": None}, NOW
        )
        self.assertEqual(monitoring.channel_status(issues), "not_synchronising")
        self.assertIn("stale", issues)

    def test_api_is_for_mfa_verified_super_admins_and_amounts_stay_exact(self):
        from apps.accounts.permissions import IsMfaVerifiedSuperAdmin

        self.assertEqual(api_views.SyncMonitorView.permission_classes, [IsMfaVerifiedSuperAdmin])
        self.assertEqual(
            api_views._plain({"a": [Decimal("3599978.52")], "b": 1.234}),
            {"a": ["3599978.52"], "b": 1.2},
        )


# --- Scheduling and retention ------------------------------------------------------------------
class SchedulingTests(SimpleTestCase):
    def test_beat_entries_expire_before_the_next_run(self):
        for name in ("channel-sync", "channel-reconcile"):
            entry = settings.CELERY_BEAT_SCHEDULE[name]
            self.assertLess(entry["options"]["expires"], entry["schedule"])

    def test_identity_work_follows_applied_changes(self):
        with (
            mock.patch.object(tasks, "_live_codes", return_value=["kent_wnl"]),
            mock.patch.object(
                tasks.engine, "consume", return_value=SimpleNamespace(status="applied")
            ),
            mock.patch.object(tasks.identity, "resolve") as resolve,
            mock.patch.object(tasks.identity, "detect_changes") as detect,
            mock.patch("apps.business.lifecycle.qualify_safely") as qualify,
            mock.patch.object(tasks.outbound, "deliver_due"),
        ):
            self.assertEqual(tasks.consume_all(), {"kent_wnl": "applied"})
        resolve.assert_called_once_with("kent_wnl")
        detect.assert_called_once_with("kent_wnl")
        qualify.assert_called_once_with(channel="kent_wnl")

    def test_a_busy_reconciliation_is_not_a_failure(self):
        with (
            mock.patch.object(tasks, "_live_codes", return_value=["kent_wnl"]),
            mock.patch.object(tasks.engine, "reconcile", side_effect=engine.SyncBusy()),
        ):
            self.assertEqual(tasks.reconcile_all(), {"kent_wnl": "busy"})

    def test_channel_retention_cannot_be_set_below_three_days(self):
        from apps.channel_sync.capture_sql import install_sql

        for code in ("kent_wnl", "kent_fine_touch"):
            self.assertIn("retention must be at least 3 days", install_sql(code))
