"""Offline tests for the CRM retention policy on the synchronisation side (owner prompt "CRM
Customer Retention and Source Deletion Protection", 2026-12-18).

Synthetic data only; every database and source call is mocked. The expected handling of the real
pending Kent Fine Touch window was established read-only (counts only) and is reproduced here
as `PENDING_PROFILE`: the guard must refuse it before any write.
"""

from __future__ import annotations

from datetime import UTC, datetime
from io import StringIO
from types import SimpleNamespace
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import SimpleTestCase

from apps.channel_mirror import spec as s
from apps.channel_sync import engine, identity
from apps.core.errors import DomainError

KFT = next(c for c in s.CHANNELS if c.code == "kent_fine_touch")
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

# Read-only observation of the 209 pending Kent Fine Touch events (2026-12-18): table → (live
# mirror rows, live rows absent at the source). Catalogue churn and single rows are allowed.
PENDING_PROFILE = {
    "product_image": (2183, 50),
    "customer": (3, 3),
    "address": (1, 1),
    "order": (8, 8),
    "order_item": (8, 8),
    "payment": (8, 8),
    "order_event": (46, 46),
    "contact_message": (1, 1),
}
REFUSED = {"customer", "order", "order_item", "payment", "order_event"}


class MassDeletionRuleTests(SimpleTestCase):
    def test_existing_ratio_rule_is_kept(self):
        self.assertTrue(engine.is_mass_tombstone(live=100, missing=60))
        self.assertFalse(engine.is_mass_tombstone(live=100, missing=3))
        self.assertFalse(engine.is_mass_tombstone(live=100, missing=50))

    def test_every_remaining_row_of_a_table_is_refused(self):
        self.assertTrue(engine.is_mass_tombstone(live=3, missing=3))
        self.assertTrue(engine.is_mass_tombstone(live=2, missing=2))

    def test_single_deletions_are_not_suspicious(self):
        self.assertFalse(engine.is_mass_tombstone(live=1, missing=1))  # the only row
        self.assertFalse(engine.is_mass_tombstone(live=3, missing=1))  # one account of three
        self.assertFalse(engine.is_mass_tombstone(live=6, missing=5))  # below the minimum
        self.assertFalse(engine.is_mass_tombstone(live=0, missing=0))

    def test_the_pending_window_profile_is_refused_on_the_commerce_tables(self):
        refused = {
            t for t, (live, gone) in PENDING_PROFILE.items() if engine.is_mass_tombstone(live, gone)
        }
        self.assertEqual(refused, REFUSED)

    def test_refusal_carries_counts_only_for_the_reviewer(self):
        with self.assertRaises(engine.MassTombstoneRefused) as ctx:
            engine.check_mass_tombstone(KFT.tables[0], 3, 3, allow_mass=False)
        self.assertEqual(ctx.exception.code, "mass_tombstone_refused")
        self.assertEqual(
            ctx.exception.table_counts, {KFT.tables[0].name: {"live": 3, "removed_at_source": 3}}
        )
        engine.check_mass_tombstone(KFT.tables[0], 3, 3, allow_mass=True)  # authorised


class WindowGuardTests(SimpleTestCase):
    """The guard runs on incremental windows, before anything is written."""

    def _apply(self, keys, live_counts, *, allow_mass=False):
        source = SimpleNamespace(pk="kent_fine_touch", save=mock.Mock())
        run = SimpleNamespace(pk=1)
        events = [SimpleNamespace(captured_at=NOW)]
        with (
            mock.patch.object(engine, "_capture_fields", return_value=[]),
            mock.patch.object(engine, "_reset_failures", return_value=[]),
            mock.patch.object(engine.Run.objects, "create", return_value=run),
            mock.patch.object(engine, "plan_window", return_value=(keys, set(), [], set())),
            mock.patch.object(engine, "read_keys", return_value=[]) as read,
            mock.patch.object(
                engine, "_live_counts", side_effect=lambda ch, t, k: live_counts[t.name]
            ),
            mock.patch.object(engine, "_store_events") as store,
            mock.patch.object(engine, "apply_rows", return_value=engine.Counts()) as apply,
            mock.patch.object(
                engine, "tombstone_keys", side_effect=lambda ch, t, k, history: len(k)
            ) as tomb,
            mock.patch.object(engine, "_confirm_origins"),
            mock.patch.object(engine, "latency_ms", return_value=None),
            mock.patch.object(engine, "_finish"),
            mock.patch.object(engine.timezone, "now", return_value=NOW),
        ):
            try:
                result = engine._apply_window(
                    None, KFT, source, 10, 20, events, None, allow_mass=allow_mass
                )
            except engine.MassTombstoneRefused as exc:
                return exc, read, store, apply, tomb
            return result, read, store, apply, tomb

    def _pending_keys(self):
        return {t: {f"{t}-{i}": 9 for i in range(gone)} for t, (_, gone) in PENDING_PROFILE.items()}

    def test_the_pending_window_is_refused_before_any_write(self):
        outcome, read, store, apply, tomb = self._apply(self._pending_keys(), PENDING_PROFILE)
        self.assertIsInstance(outcome, engine.MassTombstoneRefused)
        self.assertTrue(read.called)  # the window is read (source, read-only) ...
        store.assert_not_called()  # ... but nothing is stored, applied or tombstoned
        apply.assert_not_called()
        tomb.assert_not_called()

    def test_a_single_account_deletion_is_applied_as_a_tombstone(self):
        keys = {"customer": {"acc-1": 9}}
        result, _, store, _, tomb = self._apply(keys, {"customer": (3, 1)})
        self.assertEqual(result.status, "applied")
        self.assertEqual(result.counts.tombstoned, 1)
        store.assert_called_once()
        self.assertEqual(tomb.call_args.args[2], ["acc-1"])

    def test_an_authorised_review_applies_the_refused_window(self):
        result, _, _, _, tomb = self._apply(self._pending_keys(), PENDING_PROFILE, allow_mass=True)
        self.assertEqual(result.status, "applied")
        self.assertEqual(result.counts.tombstoned, sum(g for _, g in PENDING_PROFILE.values()))
        self.assertEqual(tomb.call_count, len(PENDING_PROFILE))

    def test_tombstoning_is_idempotent_and_never_deletes(self):
        cursor = mock.MagicMock()
        cursor.rowcount = 0
        conn = mock.MagicMock()
        conn.cursor.return_value.__enter__.return_value = cursor
        with (
            mock.patch.object(engine, "connection", conn),
            mock.patch.object(engine, "_record_history"),
        ):
            self.assertEqual(engine.tombstone_keys(KFT, KFT.tables[0], ["x"]), 0)
        sql = cursor.execute.call_args.args[0]
        self.assertTrue(sql.startswith("UPDATE "))  # a replayed delete changes nothing
        self.assertIn("WHERE sync_deleted_at IS NULL", sql)
        self.assertNotIn("DELETE", sql.upper().replace("SYNC_DELETED_AT", ""))


class DeletionReviewTests(SimpleTestCase):
    def test_approval_is_refused_unless_the_channel_awaits_a_deletion_review(self):
        for state, reason in (("live", ""), ("paused", "capture_triggers_missing")):
            source = SimpleNamespace(enabled=True, state=state, paused_reason=reason, cursor_xid=1)
            with (
                self.subTest(state=state),
                mock.patch.object(engine.Source.objects, "get", return_value=source),
                self.assertRaises(DomainError) as ctx,
            ):
                engine.consume("kent_fine_touch", approve_deletions=True)
            self.assertEqual(ctx.exception.code, "no_deletions_awaiting_review")

    def test_a_paused_channel_is_never_consumed_by_the_scheduler(self):
        source = SimpleNamespace(
            enabled=True, state="paused", paused_reason="mass_tombstone_refused", cursor_xid=1
        )
        with mock.patch.object(engine.Source.objects, "get", return_value=source):
            self.assertEqual(engine.consume("kent_fine_touch").status, "skipped")

    def test_a_refused_window_pauses_the_channel_at_once(self):
        self.assertTrue(engine.should_pause("live", 1, "mass_tombstone_refused"))

    def test_approval_resumes_the_channel_and_is_audited(self):
        source = SimpleNamespace(
            state="paused", paused_reason="mass_tombstone_refused", paused_at=NOW, save=mock.Mock()
        )
        manager = mock.MagicMock()
        manager.select_for_update.return_value.get.return_value = source
        counts = engine.Counts(tombstoned=3, tables={"customer": {"tombstoned": 3}})
        with (
            mock.patch.object(engine.Source, "objects", manager),
            mock.patch.object(engine, "audit_record") as audit,
        ):
            engine._approve_review(
                "kent_fine_touch", engine.ConsumeResult("applied", 5, counts), None
            )
        self.assertEqual((source.state, source.paused_reason), ("live", ""))
        self.assertEqual(audit.call_args.args[0], "channel_sync.mass_deletion_approved")
        meta = audit.call_args.kwargs["metadata"]
        self.assertEqual((meta["tombstoned"], meta["tables"]), (3, {"customer": 3}))

    def test_the_command_needs_a_channel_and_confirmation(self):
        with mock.patch.object(engine, "consume") as consume:
            with self.assertRaises(CommandError):
                call_command("channel_sync", "approve-deletions", channel="kent_fine_touch")
            consume.assert_not_called()
            consume.return_value = engine.ConsumeResult("applied", 1, engine.Counts())
            call_command(
                "channel_sync",
                "approve-deletions",
                channel="kent_fine_touch",
                confirm=True,
                stdout=StringIO(),
            )
        consume.assert_called_once_with("kent_fine_touch", approve_deletions=True)


class AccountDeletionTests(SimpleTestCase):
    """Website account deletion never unlinks, deletes or downgrades the CRM customer."""

    def _detect(self, links, *, recorded=False, state="deleted"):
        manager = mock.MagicMock()
        manager.values_list.return_value = links
        with (
            mock.patch.object(identity, "_live_identities", return_value={}),
            mock.patch.object(identity.ExternalReference.objects, "filter", return_value=manager),
            mock.patch.object(identity.IdentityBaseline.objects, "filter", return_value=[]),
            mock.patch.object(identity, "_mirror_row_state", return_value=state),
            mock.patch.object(identity, "_deletion_recorded", return_value=recorded),
            mock.patch.object(identity, "_open_conflict", return_value=True) as notice,
            mock.patch.object(identity, "crm_services") as crm,
        ):
            outcome = identity.detect_changes("kent_fine_touch")
        return outcome, notice, crm

    def test_several_deleted_accounts_are_each_recorded_and_all_links_kept(self):
        links = [
            ("L1", "kent_fine_touch", "customer_account", "A", "C1"),
            ("L2", "kent_fine_touch", "customer_account", "B", "C1"),  # same customer, 2nd account
            ("L3", "kent_fine_touch", "customer_account", "C", "C2"),
        ]
        outcome, notice, crm = self._detect(links)
        self.assertEqual(outcome["source_account_deleted_recorded"], 3)
        self.assertEqual(notice.call_count, 3)
        self.assertEqual(crm.method_calls, [])  # no unlink, no customer change

    def test_repeated_cycles_record_a_deletion_only_once(self):
        links = [("L1", "kent_fine_touch", "customer_account", "A", "C1")]
        outcome, notice, crm = self._detect(links, recorded=True)
        self.assertEqual(outcome["source_account_deleted_link_kept"], 1)
        notice.assert_not_called()
        self.assertEqual(crm.method_calls, [])

    def test_a_removed_order_contact_keeps_its_link(self):
        links = [("L1", "kent_fine_touch", "order_contact", "O1", "C1")]
        outcome, notice, crm = self._detect(links)
        self.assertEqual(outcome["source_record_removed_link_kept"], 1)
        notice.assert_not_called()
        self.assertEqual(crm.method_calls, [])

    def test_a_new_registration_links_to_the_existing_customer(self):
        """Re-registration: a new source account with the same phone resolves to the existing
        customer by the usual D3 rule (no duplicate)."""
        new_account = identity.Identity(
            "kent_fine_touch",
            "customer_account",
            "NEW",
            "customer_account",
            "Sara Ali",
            "01012345678",
            "",
        )
        phones = mock.MagicMock()
        phones.values_list.return_value = ["C1"]
        customers = mock.MagicMock()
        customers.only.return_value.first.return_value = SimpleNamespace(
            status="active", full_name="Sara Ali", organization_name=""
        )
        with (
            mock.patch.object(identity.ContactPoint.objects, "filter", return_value=phones),
            mock.patch.object(identity.Customer.objects, "filter", return_value=customers),
            mock.patch.object(identity, "_email_owners", return_value=set()),
        ):
            decision = identity.decide(new_account)
        self.assertEqual((decision.action, decision.customer_id), ("link", "C1"))

    def test_deletion_notice_lookup_ignores_the_notice_status(self):
        with mock.patch.object(identity.Conflict.objects, "filter") as conflicts:
            identity._deletion_recorded("kent_fine_touch", "customer_account", "A")
        kwargs = conflicts.call_args.kwargs
        self.assertEqual(kwargs["rule"], "source_record_deleted")
        self.assertNotIn("status", kwargs)
