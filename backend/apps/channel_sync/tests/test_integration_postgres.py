# ruff: noqa: S608 (identifiers are constants from apps.channel_mirror.spec)
"""Synchronisation integration suite for ISOLATED PostgreSQL (tags `integration`, `cloud`).

Runs only in the isolated environment described in
Engineering/integration/central-crm-financial-readiness-checkpoint.md §6:
- CRM: FTEC_TEST_DATABASE_URL (Neon test branch; Django creates `test_<name>` there and applies
  every migration from zero, including channel_sync.0002_hardening);
- channels: FTEC_TEST_KENT_WNL_OWNER_URL / _SYNC_URL and FTEC_TEST_KENT_FINE_TOUCH_OWNER_URL /
  _SYNC_URL (one isolated Neon project per channel, database `neondb`); config.settings.test
  refuses any shared endpoint.

    python manage.py test apps.channel_sync.tests.test_integration_postgres \
        --settings=config.settings.test --tag=integration

Each test builds a synthetic channel database from apps.channel_mirror.spec and installs the
proposed capture SQL unchanged (channel_fixture). Offline runs (`--exclude-tag=cloud`) skip the
whole module; without the environment the run is BLOCKED, never simulated.

After every scenario the financial totals by order and payment status must equal the source,
and the reporting rules (apps.business.finance) applied to the synchronised rows must give the
same confirmed-sales value as the rules applied to the source rows.
"""

from __future__ import annotations

import os
import threading
import time
from datetime import timedelta
from decimal import Decimal
from unittest import mock, skipUnless

import psycopg
from django.conf import settings
from django.db import connection, connections
from django.db.models import F, Q
from django.test import TransactionTestCase, override_settings, tag
from django.utils import timezone

from apps.business import selectors
from apps.channel_sync import engine, identity
from apps.channel_sync import vocabulary as v
from apps.channel_sync.models import (
    Conflict,
    Discrepancy,
    InboundEvent,
    Run,
    Source,
    ValueHistory,
)
from apps.channel_sync.tests import channel_fixture as fx
from apps.crm.models import ExternalReference

WNL, KFT = "kent_wnl", "kent_fine_touch"
LOAD_TRANSACTIONS = int(os.environ.get("FTEC_IT_LOAD_TRANSACTIONS", "5000"))
LATENCY_P95_TARGET_MS = int(os.environ.get("FTEC_IT_LATENCY_P95_MS", "10000"))
READY = bool(
    getattr(settings, "FTEC_TEST_DATABASE_CONFIGURED", False)
    and getattr(settings, "FTEC_TEST_CHANNELS_CONFIGURED", False)
)


def wnl_order(conn, **values):
    defaults = {
        "reference": f"IT-{time.monotonic_ns()}",
        "currency": "EGP",
        "subtotal": Decimal("1000.00"),
        "shipping_fee": Decimal("50.00"),
        "total": Decimal("1050.00"),
        "payment_method": "COD",
        "payment_status": "PENDING",
        "fulfillment_status": "DELIVERED",
        "name": "Integration Person",
        "phone": "01001234567",
        "created_at": timezone.now(),
    }
    return fx.insert(conn, WNL, "order", **{**defaults, **values})


def kft_order(conn, **values):
    defaults = {
        "number": int(time.monotonic_ns() % 1_000_000_000),
        "status": "delivered",
        "payment_status": "unpaid",
        "payment_method": "cod",
        "currency": "EGP",
        "subtotal": Decimal("2000.00"),
        "shipping": Decimal("0.00"),
        "customization_total": Decimal("0.00"),
        "total": Decimal("2000.00"),
        "placed_at": timezone.now(),
    }
    return fx.insert(conn, KFT, "order", **{**defaults, **values})


def mirror_order_totals(code: str) -> dict[tuple, tuple]:
    status = "fulfillment_status" if code == WNL else "status"
    schema = fx.channel(code).schema
    with connection.cursor() as cur:
        cur.execute(
            f"SELECT coalesce({status}, ''), coalesce(payment_status, ''), count(*), sum(total)"
            f' FROM {schema}."order" WHERE sync_deleted_at IS NULL GROUP BY 1, 2'
        )
        return {(a, b): (n, total) for a, b, n, total in cur.fetchall()}


def expected_confirmed_value(code: str) -> Decimal:
    """Option A applied to the SOURCE rows with the CRM's own status map."""
    with connection.cursor() as cur:
        cur.execute(
            "SELECT source_value FROM crm.channel_status_map"
            " WHERE source_system = %s AND domain = 'order' AND counts_as_confirmed_sale",
            [code],
        )
        confirmed = {r[0] for r in cur.fetchall()}
    table = fx.channel(code).tables
    source = next(t for t in table if t.name == "order").source
    status = (
        "CASE WHEN refunded_at IS NOT NULL THEN 'refunded' WHEN cancelled_at IS NOT NULL"
        " THEN 'cancelled' ELSE fulfillment_status END"
        if code == WNL
        else "status"
    )
    with fx.owner(code) as conn:
        rows = conn.execute(f"SELECT lower({status}), total FROM public.{source}").fetchall()
    return sum((t for st, t in rows if st in confirmed and t is not None), Decimal("0"))


@tag("integration", "cloud")
@skipUnless(READY, "BLOCKED: isolated CRM and channel test databases are not configured")
class SyncIntegrationTests(TransactionTestCase):
    serialized_rollback = True  # keep the rows seeded by migrations (sources, status maps)

    def setUp(self):
        for code in (WNL, KFT):
            fx.drop_all(code)

    def tearDown(self):
        for code in (WNL, KFT):
            fx.drop_all(code)

    # --- helpers ---------------------------------------------------------------------------
    def go_live(self, code: str) -> Source:
        """Cut-over: capture installed and verified, full comparison through the reader."""
        fx.build(code)
        engine.reconcile(code)
        engine.set_enabled(code, True)
        source = Source.objects.get(pk=code)
        self.assertEqual(source.state, "live")
        self.assertIsNotNone(source.cursor_xid)
        self.assertEqual(source.capture_status, v.CAPTURE_VERIFIED)
        return source

    def drain(self, code: str, limit: int = 200) -> list[engine.ConsumeResult]:
        results = []
        for _ in range(limit):
            result = engine.consume(code)
            results.append(result)
            if result.status in ("idle", "skipped", "backoff", "busy"):
                break
        return results

    def allow_retry_now(self, code: str) -> None:
        Source.objects.filter(pk=code).update(last_failure_at=timezone.now() - timedelta(hours=1))

    def assert_financial_parity(self, code: str) -> None:
        self.assertEqual(fx.source_order_totals(code), mirror_order_totals(code))
        figures = selectors.totals(channel=code, source="all", date_from=None, date_to=None)
        self.assertEqual(Decimal(figures["confirmed_sales_value"]), expected_confirmed_value(code))

    def cursor(self, code: str) -> int:
        return Source.objects.values_list("cursor_xid", flat=True).get(pk=code)

    # --- 1. trigger correctness ------------------------------------------------------------
    def test_every_trigger_operation_is_captured_and_applied(self):
        self.go_live(WNL)
        with fx.owner(WNL) as conn:
            a = wnl_order(conn)
            b = wnl_order(conn)
            fx.update(conn, WNL, "order", a, total=Decimal("1100.00"))
            fx.update(conn, WNL, "order", a, total=Decimal("1100.00"))  # no-op update
            fx.delete(conn, WNL, "order", b)
            conn.execute("UPDATE public.orders_order SET id = id + 5000000 WHERE id = %s", [a])
            with conn.transaction():
                conn.execute("SET LOCAL crm_sync.origin = 'crm:it-origin'")
                wnl_order(conn, reference="ORIGIN")
        operations = [(e[1], e[2]) for e in fx.events(WNL)]
        self.assertIn(("orders_order", "insert"), operations)
        self.assertIn(("orders_order", "update"), operations)
        self.assertIn(("orders_order", "delete"), operations)
        self.assertIn("crm:it-origin", [e[4] for e in fx.events(WNL)])
        self.drain(WNL)
        with connection.cursor() as cur:
            cur.execute(
                'SELECT id, sync_deleted_at IS NOT NULL FROM src_kent_wnl."order" ORDER BY id'
            )
            state = dict(cur.fetchall())
        self.assertTrue(state[a])  # old key: tombstoned after the key change
        self.assertFalse(state[a + 5000000])
        self.assertTrue(state[b])
        self.assert_financial_parity(WNL)

    def test_truncate_triggers_a_full_table_reread(self):
        self.go_live(KFT)
        with fx.owner(KFT) as conn:
            for _ in range(3):
                kft_order(conn)
        self.drain(KFT)
        with fx.owner(KFT) as conn:
            conn.execute("TRUNCATE public.commerce_order")
            kft_order(conn)
        self.assertIn("truncate", [e[2] for e in fx.events(KFT)])
        self.drain(KFT)
        self.assert_financial_parity(KFT)

    # --- 2/3. concurrent and long-running transactions --------------------------------------
    def test_a_long_transaction_is_never_skipped(self):
        self.go_live(WNL)
        with fx.owner(WNL, autocommit=False) as long_tx:
            held = wnl_order(long_tx, reference="LONG")
            long_txid = long_tx.execute("SELECT pg_current_xact_id()::text::bigint").fetchone()[0]
            with fx.owner(WNL) as other:
                later = wnl_order(other, reference="SHORT")
            self.drain(WNL)
            self.assertLessEqual(self.cursor(WNL), long_txid)  # never passed the open one
            long_tx.commit()
        self.drain(WNL)
        with connection.cursor() as cur:
            cur.execute(
                'SELECT count(*) FROM src_kent_wnl."order" WHERE id IN (%s, %s)'
                " AND sync_deleted_at IS NULL",
                [held, later],
            )
            self.assertEqual(cur.fetchone()[0], 2)
        self.assert_financial_parity(WNL)

    def test_concurrent_writers_and_consumers_converge(self):
        self.go_live(KFT)
        stop = threading.Event()

        def writer(n):
            with fx.owner(KFT) as conn:
                for i in range(n):
                    oid = kft_order(conn)
                    if i % 3 == 0:
                        fx.update(conn, KFT, "order", oid, status="cancelled")

        def consumer():
            try:
                while not stop.is_set():
                    engine.consume(KFT)
            finally:
                connections.close_all()

        threads = [threading.Thread(target=writer, args=(40,)) for _ in range(4)]
        workers = [threading.Thread(target=consumer) for _ in range(2)]
        for t in threads + workers:
            t.start()
        for t in threads:
            t.join()
        stop.set()
        for t in workers:
            t.join()
        self.drain(KFT)
        self.assert_financial_parity(KFT)

    # --- 4. idempotency, ordering, bounded windows and cursor --------------------------------
    def test_redelivered_events_change_nothing_and_create_no_duplicates(self):
        self.go_live(WNL)
        with fx.owner(WNL) as conn:
            oid = wnl_order(conn)
            fx.update(conn, WNL, "order", oid, payment_status="PAID")
            fx.update(conn, WNL, "order", oid, payment_status="PENDING")  # last one wins
        start = self.cursor(WNL)
        self.drain(WNL)
        Source.objects.filter(pk=WNL).update(cursor_xid=start)  # replay the same window
        replay = self.drain(WNL)
        applied = [r for r in replay if r.status == "applied"]
        self.assertTrue(all(r.counts.inserted == 0 for r in applied))
        with connection.cursor() as cur:
            cur.execute(
                'SELECT count(*), max(payment_status) FROM src_kent_wnl."order" WHERE id = %s',
                [oid],
            )
            self.assertEqual(cur.fetchone(), (1, "PENDING"))
        self.assert_financial_parity(WNL)

    def test_many_transactions_use_bounded_windows_and_a_rising_cursor(self):
        self.go_live(WNL)
        with fx.owner(WNL) as conn:
            for _ in range(LOAD_TRANSACTIONS):
                wnl_order(conn)
        cursors = [self.cursor(WNL)]
        for _ in range(LOAD_TRANSACTIONS // engine.MAX_WINDOW_TRANSACTIONS + 5):
            if engine.consume(WNL).status == "idle":
                break
            cursors.append(self.cursor(WNL))
        self.assertEqual(cursors, sorted(cursors))
        windows = Run.objects.filter(source_id=WNL, kind=engine.KIND_INCREMENTAL)
        self.assertTrue(all(r.events_read <= engine.MAX_WINDOW_TRANSACTIONS for r in windows))
        self.assert_financial_parity(WNL)

    # --- 5. worker crashes, CRM and channel outages -----------------------------------------
    def test_a_crash_inside_a_window_rolls_back_and_the_retry_applies_everything(self):
        self.go_live(WNL)
        with fx.owner(WNL) as conn:
            wnl_order(conn)
            wnl_order(conn)
        before = self.cursor(WNL)
        with (
            mock.patch.object(engine, "apply_rows", side_effect=RuntimeError("killed")),
            self.assertRaises(RuntimeError),
        ):
            engine.consume(WNL)
        self.assertEqual(self.cursor(WNL), before)
        self.assertEqual(InboundEvent.objects.filter(source_id=WNL).count(), 0)
        self.assertEqual(Source.objects.get(pk=WNL).consecutive_failures, 1)
        self.allow_retry_now(WNL)
        self.drain(WNL)
        self.assertGreater(self.cursor(WNL), before)
        self.assert_financial_parity(WNL)

    def test_a_long_crm_outage_is_caught_up_from_the_change_log(self):
        self.go_live(KFT)
        with fx.owner(KFT) as conn:  # the CRM does not consume during the outage
            for _ in range(50):
                kft_order(conn)
        results = self.drain(KFT)
        self.assertIn("applied", [r.status for r in results])
        self.assert_financial_parity(KFT)

    def test_an_unreachable_channel_backs_off_pauses_and_resumes(self):
        self.go_live(WNL)
        with fx.owner(WNL) as conn:
            wnl_order(conn)
        broken = {**settings.FTEC_CHANNEL_SYNC_URLS, WNL: "postgresql://x:y@127.0.0.1:9/neondb"}
        with override_settings(FTEC_CHANNEL_SYNC_URLS=broken):
            for attempt in range(1, v.PAUSE_AFTER_FAILURES + 1):
                self.allow_retry_now(WNL)
                with self.assertRaises(psycopg.OperationalError):
                    engine.consume(WNL)
                source = Source.objects.get(pk=WNL)
                self.assertEqual(source.consecutive_failures, attempt)
                if source.state == "paused":
                    break
                # back-off: no new attempt before the retry delay has passed
                self.assertEqual(engine.consume(WNL).status, "backoff")
        source = Source.objects.get(pk=WNL)
        self.assertEqual(source.state, "paused")
        self.assertEqual(engine.consume(WNL).status, "skipped")
        engine.resume(WNL)
        self.drain(WNL)
        self.assert_financial_parity(WNL)

    # --- 6. retention gap --------------------------------------------------------------------
    def test_a_retention_gap_falls_back_to_a_recorded_full_comparison(self):
        self.go_live(WNL)
        with fx.owner(WNL) as conn:
            wnl_order(conn)
            wnl_order(conn, fulfillment_status="CANCELLED")
        fx.simulate_retention_gap(WNL)
        self.assertEqual(engine.consume(WNL).status, "reconciled")
        causes = set(Discrepancy.objects.filter(source_id=WNL).values_list("cause", flat=True))
        self.assertEqual(causes, {"retention_gap"})
        self.assert_financial_parity(WNL)

    # --- 7. missing triggers and schema changes ----------------------------------------------
    def test_a_dropped_or_disabled_trigger_or_incompatible_column_pauses_at_once(self):
        breakages = (
            (
                "DROP TRIGGER crm_sync_capture ON public.orders_order",
                "CREATE TRIGGER crm_sync_capture AFTER INSERT OR UPDATE OR DELETE"
                " ON public.orders_order FOR EACH ROW"
                " EXECUTE FUNCTION crm_sync.capture_row_change('id')",
            ),
            (
                "ALTER TABLE public.orders_order DISABLE TRIGGER crm_sync_capture",
                "ALTER TABLE public.orders_order ENABLE TRIGGER crm_sync_capture",
            ),
            (
                "ALTER TABLE public.orders_order ALTER COLUMN total TYPE numeric(14,4)",
                "ALTER TABLE public.orders_order ALTER COLUMN total TYPE numeric(14,2)",
            ),
        )
        self.go_live(WNL)
        for breaking, fixing in breakages:
            with self.subTest(breaking=breaking):
                with fx.owner(WNL) as conn:
                    conn.execute(breaking)
                    wnl_order(conn)  # a change the capture may have missed
                with self.assertRaises(engine.CaptureIntegrityError):
                    engine.consume(WNL)
                source = Source.objects.get(pk=WNL)
                self.assertEqual(source.state, "paused")
                self.assertNotEqual(source.capture_status, v.CAPTURE_VERIFIED)
                with fx.owner(WNL) as conn:
                    conn.execute(fixing)
                engine.resume(WNL)
                engine.reconcile(WNL)  # what the capture missed is recovered and recorded
                self.drain(WNL)
                self.assert_financial_parity(WNL)

    # --- 8. reconciliation races --------------------------------------------------------------
    def test_reconciliation_and_consumption_never_overlap_or_rewind(self):
        self.go_live(KFT)
        with fx.owner(KFT) as conn:
            for _ in range(200):
                kft_order(conn)
        cursors, outcomes = [], []

        def reconcile():
            try:
                engine.reconcile(KFT)
                outcomes.append("reconciled")
            except engine.SyncBusy:
                outcomes.append("busy")
            finally:
                connections.close_all()

        def consume():
            try:
                for _ in range(20):
                    outcomes.append(engine.consume(KFT).status)
                    cursors.append(self.cursor(KFT))
            finally:
                connections.close_all()

        threads = [threading.Thread(target=reconcile), threading.Thread(target=consume)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(cursors, sorted(cursors))
        self.drain(KFT)
        self.assertFalse(
            Discrepancy.objects.filter(source_id=KFT, cause="unexplained").exists(),
            "a pending change must never be recorded as an unexplained difference",
        )
        self.assert_financial_parity(KFT)

    def test_mass_deletion_is_refused_without_touching_the_mirror(self):
        self.go_live(KFT)
        with fx.owner(KFT) as conn:
            ids = [kft_order(conn) for _ in range(20)]
        self.drain(KFT)
        with fx.owner(KFT) as conn:
            conn.execute("ALTER TABLE public.commerce_order DISABLE TRIGGER crm_sync_capture")
            conn.execute("DELETE FROM public.commerce_order WHERE id = ANY(%s)", [ids[:15]])
            conn.execute("ALTER TABLE public.commerce_order ENABLE TRIGGER crm_sync_capture")
        before = mirror_order_totals(KFT)
        with self.assertRaises(engine.MassTombstoneRefused):
            engine.reconcile(KFT)
        self.assertEqual(mirror_order_totals(KFT), before)

    # --- 9. customer conflicts ----------------------------------------------------------------
    def test_linked_identity_changes_open_conflicts_and_deletion_unlinks(self):
        self.go_live(KFT)
        with fx.owner(KFT) as conn:
            account = fx.insert(
                conn,
                KFT,
                "customer",
                first_name="Integration",
                last_name="Person",
                phone="01009876543",
                email="person@example.org",
                created_at=timezone.now(),
            )
        self.drain(KFT)
        identity.resolve(KFT)
        self.assertEqual(identity.detect_changes(KFT)["baseline_recorded"], 1)
        with fx.owner(KFT) as conn:
            fx.update(conn, KFT, "customer", account, phone="01005550000")
        self.drain(KFT)
        self.assertEqual(identity.detect_changes(KFT)["conflict:phone"], 1)
        self.assertEqual(identity.detect_changes(KFT)["conflict:phone"], 0)  # one per value
        with fx.owner(KFT) as conn:
            fx.delete(conn, KFT, "customer", account)
        self.drain(KFT)
        self.assertEqual(identity.detect_changes(KFT)["source_account_deleted_recorded"], 1)
        self.assertEqual(identity.detect_changes(KFT)["source_account_deleted_link_kept"], 1)
        self.assertTrue(
            ExternalReference.objects.filter(
                system=KFT, external_id=str(account), status="active"
            ).exists()
        )
        rules = set(Conflict.objects.filter(source_id=KFT).values_list("rule", flat=True))
        self.assertIn("source_record_deleted", rules)

    # --- 10. value history (traceability) -----------------------------------------------------
    def test_amount_and_status_changes_keep_previous_values(self):
        self.go_live(KFT)
        with fx.owner(KFT) as conn:
            oid = kft_order(conn)
        self.drain(KFT)
        with fx.owner(KFT) as conn:
            fx.update(conn, KFT, "order", oid, total=Decimal("2500.00"), payment_status="paid")
        self.drain(KFT)
        change = ValueHistory.objects.filter(mirror_table="order", row_pk=str(oid)).latest("id")
        self.assertEqual(Decimal(str(change.previous_values["total"])), Decimal("2000.00"))
        self.assertEqual(Decimal(str(change.new_values["total"])), Decimal("2500.00"))
        self.assertEqual(change.new_values["payment_status"], "paid")
        self.assert_financial_parity(KFT)

    # --- 11. latency under load ---------------------------------------------------------------
    def test_latency_under_load_meets_the_proposed_target(self):
        self.go_live(WNL)
        stop = threading.Event()

        def consumer():  # the 10-second schedule, compressed
            try:
                while not stop.is_set():
                    engine.consume(WNL)
                    time.sleep(1)
            finally:
                connections.close_all()

        worker = threading.Thread(target=consumer)
        worker.start()
        with fx.owner(WNL) as conn:
            for _ in range(500):
                wnl_order(conn)
                time.sleep(0.02)
        time.sleep(5)
        stop.set()
        worker.join()
        self.drain(WNL)
        p95 = [
            r.latency_p95_ms
            for r in Run.objects.filter(source_id=WNL, kind=engine.KIND_INCREMENTAL)
            if r.latency_p95_ms is not None
        ]
        self.assertTrue(p95)
        print(f"latency p95 per window (ms): max {max(p95)}, windows {len(p95)}")  # evidence
        self.assertLessEqual(max(p95), LATENCY_P95_TARGET_MS)
        self.assert_financial_parity(WNL)

    # --- 12. snapshot-to-live cut-over --------------------------------------------------------
    def test_cutover_records_catch_up_and_continues_live(self):
        fx.build(WNL, capture=False)
        with fx.owner(WNL) as conn:
            first = wnl_order(conn)
        # One-time owner snapshot (no reader exists before the capture is installed): never live.
        with override_settings(FTEC_CHANNEL_SYNC_URLS={**settings.FTEC_CHANNEL_SYNC_URLS, WNL: ""}):
            engine.snapshot(WNL, allow_owner_once=True)
        self.assertNotEqual(Source.objects.get(pk=WNL).state, "live")
        with fx.owner(WNL) as conn:  # changes before the capture exists
            fx.update(conn, WNL, "order", first, payment_status="PAID")
            wnl_order(conn)
        fx.install_capture(WNL)
        engine.reconcile(WNL)
        source = Source.objects.get(pk=WNL)
        self.assertEqual(source.state, "live")
        causes = set(Discrepancy.objects.filter(source_id=WNL).values_list("cause", flat=True))
        self.assertEqual(causes, {"catch_up"})
        # Repaired after it was detected, never before (production finding 2026-12-16).
        self.assertFalse(
            Discrepancy.objects.filter(source_id=WNL)
            .filter(Q(repaired_at__isnull=True) | Q(repaired_at__lt=F("detected_at")))
            .exists()
        )
        engine.set_enabled(WNL, True)
        with fx.owner(WNL) as conn:
            wnl_order(conn)
        self.drain(WNL)
        self.assert_financial_parity(WNL)

    # --- 13. least privilege ------------------------------------------------------------------
    def test_the_reader_reads_only_the_allow_list_and_writes_nothing(self):
        fx.build(KFT)
        with fx.owner(KFT) as conn:
            conn.execute("ALTER TABLE public.commerce_customer ADD COLUMN password text")
        with psycopg.connect(fx.reader_url(KFT), autocommit=True) as reader:
            for statement in (
                "INSERT INTO public.commerce_order (id) VALUES (gen_random_uuid())",
                "UPDATE crm_sync.change_event SET origin = 'x'",
                "DELETE FROM crm_sync.change_event",
                "SELECT password FROM public.commerce_customer",
                "CREATE TABLE public.reader_table (id int)",
            ):
                with self.subTest(statement=statement), self.assertRaises(psycopg.Error):
                    reader.execute(statement)
            reader.execute("SELECT id, phone FROM public.commerce_customer").fetchall()
        with (
            self.assertRaises(engine.source_db.OwnerCredentialsRefused),
            override_settings(
                FTEC_CHANNEL_SYNC_URLS={**settings.FTEC_CHANNEL_SYNC_URLS, KFT: fx.owner_url(KFT)}
            ),
        ):
            engine.reconcile(KFT)

    # --- 14. financial accuracy across every change type ------------------------------------
    def test_financial_rules_hold_on_synchronised_rows(self):
        self.go_live(KFT)
        with fx.owner(KFT) as conn:
            delivered_unpaid = kft_order(conn)
            delivered_paid = kft_order(conn, payment_status="paid", total=Decimal("2500.00"))
            fx.insert(
                conn,
                KFT,
                "payment",
                order_id=delivered_paid,
                kind="payment",
                status="succeeded",
                method="cod",
                amount=Decimal("2500.00"),
            )
            kft_order(conn, status="cancelled")
            returned = kft_order(conn, status="returned", payment_status="paid")
            fx.insert(
                conn,
                KFT,
                "payment",
                order_id=returned,
                kind="payment",
                status="succeeded",
                method="cod",
                amount=Decimal("2000.00"),
            )
        self.drain(KFT)
        figures = selectors.totals(channel=KFT, source="all", date_from=None, date_to=None)
        self.assertEqual(figures["confirmed_sales"], 2)  # Option A: both delivered orders
        self.assertEqual(Decimal(figures["confirmed_sales_value"]), Decimal("4500.00"))
        self.assertEqual(Decimal(figures["receivables_value"]), Decimal("2000.00"))
        self.assertEqual(Decimal(figures["gross_collections_value"]), Decimal("4500.00"))
        self.assertEqual(figures["returned_without_refund_record"], 1)
        self.assertIn("net_collections_value", figures["incomplete"])
        with fx.owner(KFT) as conn:  # the unpaid order is paid later
            fx.update(conn, KFT, "order", delivered_unpaid, payment_status="paid")
            fx.insert(
                conn,
                KFT,
                "payment",
                order_id=delivered_unpaid,
                kind="payment",
                status="succeeded",
                method="cod",
                amount=Decimal("2000.00"),
            )
        self.drain(KFT)
        figures = selectors.totals(channel=KFT, source="all", date_from=None, date_to=None)
        self.assertEqual(Decimal(figures["receivables_value"]), Decimal("0"))
        self.assertEqual(Decimal(figures["confirmed_sales_value"]), Decimal("4500.00"))
        self.assert_financial_parity(KFT)

    def test_kent_wnl_collections_are_never_taken_from_the_order_total(self):
        self.go_live(WNL)
        with fx.owner(WNL) as conn:
            paid = wnl_order(conn, payment_status="PAID", payment_method="CARD")
            fx.insert(
                conn,
                WNL,
                "payment_attempt",
                order_id=paid,
                amount_cents=105000,
                currency="EGP",
                state="unverified_state",
            )
        self.drain(WNL)
        figures = selectors.totals(channel=WNL, source="all", date_from=None, date_to=None)
        self.assertEqual(Decimal(figures["gross_collections_value"]), Decimal("0"))
        self.assertEqual(figures["paid_without_verified_amount"], 1)
        self.assertIn("gross_collections_value", figures["incomplete"])
        self.assertEqual(Decimal(figures["receivables_value"]), Decimal("0"))  # paid: none due
        self.assert_financial_parity(WNL)
