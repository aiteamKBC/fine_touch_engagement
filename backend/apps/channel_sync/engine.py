"""Channel → CRM mirror engine (B040 / T028 rev. 2026-12-15, D4/D5; design:
Engineering/integration/central-crm-synchronization.md; hardened 2026-12-16 after the
pre-activation audit).

Three operations, all idempotent, all reading the channel only through `source_db` (READ ONLY):

- `snapshot`   full copy of every allow-listed table in one consistent channel snapshot; applied
               to the mirrors in one CRM transaction. The initial copy and the periodic
               reconciliation (`reconcile`) are the same code path (`kind`).
- `consume`    near-real-time: reads the channel's durable change log (`crm_sync.change_event`,
               written by the channel's triggers) in a transaction-id window
               [cursor, upper) with upper <= snapshot xmin. Every transaction below the xmin has
               finished, so no concurrent transaction can be skipped; the worker re-reads the
               *current* row for each changed key, so event order and replays do not matter. The
               cursor advances in the same CRM transaction that applies the window.
- recovery     after downtime the cursor is unchanged, so the next window covers everything
               missed. If the channel purged events beyond the cursor (retention gap), `consume`
               falls back to a full reconciliation in the same snapshot.

Hardening (2026-12-16):
- **One writer per channel.** Every operation takes a per-channel advisory lock in the CRM
  transaction *before* it opens its channel snapshot. Operations are therefore serialised and
  each one reads a channel snapshot newer than everything already applied: a reconciliation can
  no longer overwrite newer rows with an older snapshot, and the cursor never moves backwards
  (it is also only ever raised). A busy channel is skipped, not counted as a failure.
- **Bounded windows.** A window holds at most `MAX_WINDOW_TRANSACTIONS` channel transactions;
  the cursor advances to the end of the batch, so a long outage is caught up in bounded steps.
- **Integrity before every cycle.** Capture triggers and the allow-listed schema are verified
  (`integrity`); a live channel with a missing/disabled trigger or an incompatible column is
  paused at once.
- **Failure detection.** Failed cycles are counted; the channel backs off and is paused after
  `PAUSE_AFTER_FAILURES` (state `paused`, reason recorded) until an explicit `resume`.
- **No silent repair.** A full comparison classifies every difference (missing, extra, changed,
  removed-but-present; field names only) and records it in `sync.discrepancy` before applying
  the source state. Keys with captured events in the comparison's window are pending changes,
  not discrepancies. On a live channel any remaining difference is `unexplained` (captured
  changes were lost) and the table is marked `drift` until a clean comparison.
- **Value history** of orders, order lines and payments (`sync.value_history`).
- **Per-table evidence** (`sync.run.table_counts`) and **latency** of incremental windows.

Never writes to a channel database. Mirror rows are never physically deleted (tombstones).
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone
from psycopg.types.json import Jsonb

from apps.audit.services import record as audit_record
from apps.channel_mirror import spec as s
from apps.channel_sync import integrity, source_db
from apps.channel_sync import vocabulary as v
from apps.channel_sync.models import (
    Discrepancy,
    InboundEvent,
    OutboundCommand,
    Run,
    Source,
    TableState,
    ValueHistory,
)
from apps.core.errors import DomainError

logger = logging.getLogger(__name__)

BATCH = 500
# A reconciliation never tombstones more than half of a table's live rows (minimum 10) unless
# explicitly allowed: protects against an empty or wrong source answering a full read.
MASS_TOMBSTONE_RATIO = 0.5
MASS_TOMBSTONE_MIN = 10
# Retention policy (owner prompt "CRM Customer Retention and Source Deletion Protection",
# 2026-12-18): a comparison or change window that would mark every remaining row of a table as
# removed at the source (at least this many rows) is also refused. The same guard applies to
# incremental change windows, not only to full comparisons: the channel pauses
# (`mass_tombstone_refused`) until an authorised operator approves the window
# (`channel_sync approve-deletions`). Removed rows are never physically deleted.
MASS_TOMBSTONE_ALL_MIN = 2
# At most this many channel transactions per incremental window (bounded CRM transactions).
MAX_WINDOW_TRANSACTIONS = 1000
# Retry back-off after a failed cycle: 10 s, 20 s, 40 s … capped at 5 minutes.
RETRY_BASE = timedelta(seconds=10)
RETRY_CAP = timedelta(minutes=5)
PK_ARRAY = {s.BIGINT: "bigint[]", s.UUID: "uuid[]", s.STRKEY: "text[]"}

KIND_SNAPSHOT = "snapshot"
KIND_RECONCILE = "reconcile"
KIND_INCREMENTAL = "incremental"

# Financially relevant columns whose previous values are kept in `sync.value_history`
# (amounts, statuses, currency, timestamps of payment/cancellation/refund; never contact data).
FINANCIAL_COLUMNS: dict[tuple[str, str], tuple[str, ...]] = {
    ("kent_fine_touch", "order"): (
        "status",
        "payment_status",
        "payment_method",
        "currency",
        "subtotal",
        "shipping",
        "customization_total",
        "total",
    ),
    ("kent_fine_touch", "order_item"): (
        "order_id",
        "quantity",
        "unit_price",
        "customization_charge",
        "line_total",
    ),
    ("kent_fine_touch", "payment"): ("order_id", "kind", "status", "method", "amount"),
    ("kent_wnl", "order"): (
        "fulfillment_status",
        "payment_status",
        "payment_method",
        "currency",
        "subtotal",
        "shipping_fee",
        "total",
        "cancel_fee",
        "paid_at",
        "cancelled_at",
        "refunded_at",
    ),
    ("kent_wnl", "order_item"): ("order_id", "qty", "unit_price"),
    ("kent_wnl", "payment_attempt"): ("order_id", "amount_cents", "currency", "state"),
}


class MassTombstoneRefused(DomainError):
    def __init__(self, table: str, *, live: int | None = None, missing: int | None = None):
        super().__init__(code="mass_tombstone_refused", fields={"table": [table]})
        # Counts only (no record data): stored on the failed run for the reviewer.
        self.table_counts = (
            {table: {"live": live, "removed_at_source": missing}} if live is not None else {}
        )


class CaptureNotInstalled(DomainError):
    def __init__(self):
        super().__init__(code="channel_capture_not_installed")


class CaptureIntegrityError(DomainError):
    """Capture triggers or the allow-listed schema failed verification."""

    def __init__(self, report: integrity.CaptureReport):
        code = (
            "capture_schema_incompatible"
            if report.status == "schema_incompatible"
            else "capture_triggers_missing"
        )
        super().__init__(code=code)
        self.report = report


class SyncBusy(DomainError):
    """Another worker holds this channel; the cycle is skipped (not a failure)."""

    def __init__(self):
        super().__init__(code="sync_busy")


@dataclass
class Counts:
    read: int = 0
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    tombstoned: int = 0
    discrepancies: int = 0
    tables: dict = field(default_factory=dict)

    def add(self, other: Counts, table: str | None = None) -> None:
        self.read += other.read
        self.inserted += other.inserted
        self.updated += other.updated
        self.unchanged += other.unchanged
        self.tombstoned += other.tombstoned
        self.discrepancies += other.discrepancies
        if table:
            self.tables[table] = {
                "read": other.read,
                "inserted": other.inserted,
                "updated": other.updated,
                "unchanged": other.unchanged,
                "tombstoned": other.tombstoned,
                "discrepancies": other.discrepancies,
            }


# --- canonical row hash ------------------------------------------------------------------------
def _canonical(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, UUID):
        return str(value)
    raise TypeError(f"Unsupported value type {type(value).__name__}")


def row_hash(table: s.Table, row: tuple) -> str:
    """SHA-256 of the allow-listed source row in a canonical form (column order of the spec)."""
    names = ["id", *(c.name for c in table.columns)]
    payload = json.dumps(
        list(zip(names, row, strict=True)),
        default=_canonical,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def table_hash(pairs) -> str:
    """Order-independent fingerprint of a table: sorted `id:row_hash` lines."""
    digest = hashlib.sha256()
    for key, value in sorted((str(k), h) for k, h in pairs):
        digest.update(f"{key}:{value}\n".encode())
    return digest.hexdigest()


def _jsonable(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return _canonical(value)


# --- SQL builders (identifiers come from the spec only, never from input) ---------------------
def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def channel_spec(code: str) -> s.Channel:
    for ch in s.CHANNELS:
        if ch.code == code:
            return ch
    raise DomainError(code="unknown_channel")


def source_select(table: s.Table) -> str:
    cols = ", ".join(_q(c) for c in ["id", *(c.source_name for c in table.columns)])
    return f"SELECT {cols} FROM public.{_q(table.source)}"  # noqa: S608 (spec identifiers)


def _mirror(channel: s.Channel, table: s.Table) -> str:
    return f"{_q(channel.schema)}.{_q(table.name)}"


def _upsert_sql(channel: s.Channel, table: s.Table, rows: int) -> str:
    names = ["id", *(c.name for c in table.columns), "sync_row_hash", "sync_source_xid"]
    width = len(names)
    values = ", ".join(["(" + ", ".join(["%s"] * width) + ")"] * rows)
    updates = ", ".join(f"{_q(n)} = EXCLUDED.{_q(n)}" for n in names[1:])
    return (
        f"INSERT INTO {_mirror(channel, table)} AS m ({', '.join(_q(n) for n in names)}) "  # noqa: S608
        f"VALUES {values} ON CONFLICT (id) DO UPDATE SET {updates}, "
        "sync_updated_at = now(), sync_deleted_at = NULL "
        "WHERE m.sync_row_hash IS DISTINCT FROM EXCLUDED.sync_row_hash "
        "OR m.sync_deleted_at IS NOT NULL RETURNING (xmax = 0)"
    )


def _adapt(table: s.Table, row: tuple) -> list:
    kinds = [table.pk, *(c.kind for c in table.columns)]
    return [
        Jsonb(val) if kind == s.JSON and val is not None else val
        for kind, val in zip(kinds, row, strict=True)
    ]


def _column_index(table: s.Table) -> dict[str, int]:
    return {name: i for i, name in enumerate(["id", *(c.name for c in table.columns)])}


# --- value history -----------------------------------------------------------------------------
@dataclass
class HistoryContext:
    source_id: str
    run: Run


def _tracked(channel: s.Channel, table: s.Table) -> tuple[str, ...]:
    return FINANCIAL_COLUMNS.get((channel.code, table.name), ())


def _mirror_tracked_values(channel, table, columns, keys) -> dict[str, dict]:
    if not keys:
        return {}
    cols = ", ".join(f"{_q(c)}" for c in columns)
    with connection.cursor() as cur:
        cur.execute(
            f"SELECT id::text, sync_deleted_at IS NOT NULL, {cols} FROM {_mirror(channel, table)} "  # noqa: S608
            f"WHERE id = ANY(%s::{PK_ARRAY[table.pk]})",
            [list(keys)],
        )
        return {
            row[0]: None if row[1] else dict(zip(columns, map(_jsonable, row[2:]), strict=True))
            for row in cur.fetchall()
        }


def history_changes(columns, previous: dict, rows_by_key: dict, deleted_keys) -> list[tuple]:
    """Pure: (row_pk, change, previous_values, new_values) for every tracked difference.
    `previous` maps key → values (None when absent or tombstoned); `rows_by_key` maps key →
    new values (dict) for live source rows; `deleted_keys` are being tombstoned."""
    changes = []
    for key, new in rows_by_key.items():
        old = previous.get(key)
        if old is None:
            changes.append((key, "insert", None, new))
        elif old != new:
            changes.append((key, "update", old, new))
    for key in deleted_keys:
        old = previous.get(key)
        if old is not None:
            changes.append((key, "delete", old, None))
    return changes


def _record_history(channel, table, history, rows, deleted_keys, xids) -> None:
    columns = _tracked(channel, table)
    if history is None or not columns:
        return
    index = _column_index(table)
    rows_by_key = {str(r[0]): {c: _jsonable(r[index[c]]) for c in columns} for r in rows}
    previous = _mirror_tracked_values(channel, table, columns, [*rows_by_key, *deleted_keys])
    entries = [
        ValueHistory(
            source_id=history.source_id,
            run=history.run,
            mirror_table=table.name,
            row_pk=key[:200],
            change=change,
            previous_values=old,
            new_values=new,
            source_xid=(xids or {}).get(key),
        )
        for key, change, old, new in history_changes(columns, previous, rows_by_key, deleted_keys)
    ]
    ValueHistory.objects.bulk_create(entries, batch_size=BATCH)


# --- applying rows to a mirror -----------------------------------------------------------------
def apply_rows(
    channel: s.Channel,
    table: s.Table,
    rows: list[tuple],
    xids: dict | None = None,
    history: HistoryContext | None = None,
) -> Counts:
    """Upsert source rows into the mirror; unchanged rows (same hash, live) are not touched."""
    counts = Counts(read=len(rows))
    _record_history(channel, table, history, rows, [], xids)
    with connection.cursor() as cur:
        for start in range(0, len(rows), BATCH):
            chunk = rows[start : start + BATCH]
            params: list = []
            for row in chunk:
                xid = (xids or {}).get(str(row[0]))
                params.extend([*_adapt(table, row), row_hash(table, row), xid])
            cur.execute(_upsert_sql(channel, table, len(chunk)), params)
            results = cur.fetchall()
            counts.inserted += sum(1 for (ins,) in results if ins)
            counts.updated += sum(1 for (ins,) in results if not ins)
            counts.unchanged += len(chunk) - len(results)
    return counts


def tombstone_keys(
    channel: s.Channel, table: s.Table, keys: list[str], history: HistoryContext | None = None
) -> int:
    if not keys:
        return 0
    _record_history(channel, table, history, [], keys, None)
    with connection.cursor() as cur:
        cur.execute(
            f"UPDATE {_mirror(channel, table)} SET sync_deleted_at = now(), "  # noqa: S608
            f"sync_updated_at = now() WHERE sync_deleted_at IS NULL "
            f"AND id = ANY(%s::{PK_ARRAY[table.pk]})",
            [keys],
        )
        return cur.rowcount


def is_mass_tombstone(live: int, missing: int) -> bool:
    """Most of a table (at least MASS_TOMBSTONE_MIN rows), or every remaining row of it (at least
    MASS_TOMBSTONE_ALL_MIN rows)."""
    if missing >= MASS_TOMBSTONE_MIN and missing > live * MASS_TOMBSTONE_RATIO:
        return True
    return missing >= MASS_TOMBSTONE_ALL_MIN and missing >= live > 0


def check_mass_tombstone(table: s.Table, live: int, missing: int, *, allow_mass: bool) -> None:
    """Refuse a comparison or change window that would tombstone most or all of a table (empty
    or wrong source, or a suspicious mass deletion at the source) unless authorised."""
    if not allow_mass and is_mass_tombstone(live, missing):
        raise MassTombstoneRefused(table.name, live=live, missing=missing)


def _live_counts(channel: s.Channel, table: s.Table, keys: list[str]) -> tuple[int, int]:
    """Live mirror rows of the table, and how many of `keys` are among them."""
    with connection.cursor() as cur:
        cur.execute(
            f"SELECT count(*) FILTER (WHERE sync_deleted_at IS NULL), "  # noqa: S608
            "count(*) FILTER (WHERE sync_deleted_at IS NULL "
            f"AND id = ANY(%s::{PK_ARRAY[table.pk]})) "
            f"FROM {_mirror(channel, table)}",
            [keys],
        )
        live, missing = cur.fetchone()
    return int(live), int(missing)


# --- comparison plan (pure) -------------------------------------------------------------------
@dataclass
class TablePlan:
    """Differences between a channel table and its mirror, computed before any write."""

    missing: list[str] = field(default_factory=list)  # at source, absent from mirror
    removed_but_present: list[str] = field(default_factory=list)  # tombstoned, at source
    changed: list[str] = field(default_factory=list)  # live, hash differs
    extra: list[str] = field(default_factory=list)  # live in mirror, absent at source
    unchanged: int = 0
    live: int = 0

    @property
    def to_apply(self) -> list[str]:
        return [*self.missing, *self.removed_but_present, *self.changed]


def plan_table(
    source_hashes: dict[str, str], mirror_state: dict[str, tuple[str, bool]]
) -> TablePlan:
    """`source_hashes` key → row hash; `mirror_state` key → (row hash, tombstoned)."""
    plan = TablePlan()
    for key, digest in source_hashes.items():
        state = mirror_state.get(key)
        if state is None:
            plan.missing.append(key)
        elif state[1]:
            plan.removed_but_present.append(key)
        elif state[0] != digest:
            plan.changed.append(key)
        else:
            plan.unchanged += 1
    for key, (_, tombstoned) in mirror_state.items():
        if not tombstoned:
            plan.live += 1
            if key not in source_hashes:
                plan.extra.append(key)
    return plan


def changed_fields(table: s.Table, source_row: tuple, mirror_row: tuple) -> list[str]:
    """Names of the allow-listed columns whose values differ (never the values)."""
    names = ["id", *(c.name for c in table.columns)]
    kinds = [table.pk, *(c.kind for c in table.columns)]
    result = []
    for name, kind, a, b in zip(names, kinds, source_row, mirror_row, strict=True):
        if kind == s.JSON and isinstance(b, str):
            b = json.loads(b)
        if a != b:
            result.append(name)
    return result


def _mirror_state(channel, table) -> dict[str, tuple[str, bool]]:
    with connection.cursor() as cur:
        cur.execute(
            f"SELECT id::text, sync_row_hash, sync_deleted_at IS NOT NULL "  # noqa: S608
            f"FROM {_mirror(channel, table)}"
        )
        return {key: (digest, dead) for key, digest, dead in cur.fetchall()}


def _mirror_rows(channel, table, keys) -> dict[str, tuple]:
    if not keys:
        return {}
    cols = ", ".join(_q(c) for c in ["id", *(c.name for c in table.columns)])
    with connection.cursor() as cur:
        cur.execute(
            f"SELECT {cols} FROM {_mirror(channel, table)} "  # noqa: S608
            f"WHERE id = ANY(%s::{PK_ARRAY[table.pk]})",
            [list(keys)],
        )
        return {str(r[0]): tuple(r) for r in cur.fetchall()}


def _mirror_fingerprint(channel: s.Channel, table: s.Table) -> tuple[int, str]:
    with connection.cursor() as cur:
        cur.execute(
            f"SELECT id::text, sync_row_hash FROM {_mirror(channel, table)} "  # noqa: S608
            "WHERE sync_deleted_at IS NULL"
        )
        pairs = cur.fetchall()
    return len(pairs), table_hash(pairs)


def read_table(session: source_db.SourceSession, table: s.Table) -> list[tuple]:
    rows: list[tuple] = []
    with session.conn.cursor(name=f"ftec_read_{table.name}") as cur:
        cur.itersize = 2000
        cur.execute(source_select(table) + " ORDER BY 1")
        for row in cur:
            rows.append(tuple(row))
    return rows


def read_keys(session: source_db.SourceSession, table: s.Table, keys: list[str]) -> list[tuple]:
    if not keys:
        return []
    with session.conn.cursor() as cur:
        cur.execute(source_select(table) + f' WHERE "id" = ANY(%s::{PK_ARRAY[table.pk]})', [keys])
        return [tuple(r) for r in cur.fetchall()]


def mark_repaired(entries: list[Discrepancy]) -> None:
    """Stamp recorded differences as repaired, after the repair (same transaction)."""
    Discrepancy.objects.filter(pk__in=[e.pk for e in entries]).update(repaired_at=timezone.now())


def full_table(
    session: source_db.SourceSession,
    channel: s.Channel,
    source: Source,
    table: s.Table,
    *,
    run: Run,
    allow_mass: bool,
    now,
    cause: str | None,
    explained: set[str] | frozenset = frozenset(),
    history: HistoryContext | None = None,
) -> Counts:
    """Compare one table completely, record the differences (when `cause` is given) and only
    then apply the source state. `explained` keys have captured events in this window: they are
    ordinary pending changes, not discrepancies."""
    rows = read_table(session, table)
    by_key = {str(r[0]): r for r in rows}
    source_hashes = {key: row_hash(table, r) for key, r in by_key.items()}
    plan = plan_table(source_hashes, _mirror_state(channel, table))
    check_mass_tombstone(table, plan.live, len(plan.extra), allow_mass=allow_mass)

    counts = Counts(read=len(rows))
    entries: list[Discrepancy] = []
    if cause is not None:
        changed_rows = _mirror_rows(channel, table, [k for k in plan.changed if k not in explained])
        # One clock for both timestamps: detected now, repaired only after the repair below
        # (production finding 2026-12-16: the run's start time was recorded as the repair time,
        # before the comparison had even read the table).
        detected = timezone.now()
        for kind, keys in (
            ("missing_in_mirror", plan.missing),
            ("removed_but_present", plan.removed_but_present),
            ("changed", plan.changed),
            ("extra_in_mirror", plan.extra),
        ):
            for key in keys:
                if key in explained:
                    continue
                names = (
                    changed_fields(table, by_key[key], changed_rows[key])
                    if kind == "changed" and key in changed_rows
                    else []
                )
                entries.append(
                    Discrepancy(
                        source=source,
                        run=run,
                        mirror_table=table.name,
                        row_pk=key[:200],
                        kind=kind,
                        cause=cause,
                        field_names=names,
                        detected_at=detected,
                    )
                )
        Discrepancy.objects.bulk_create(entries, batch_size=BATCH)
        counts.discrepancies = len(entries)

    applied = apply_rows(channel, table, [by_key[k] for k in plan.to_apply], history=history)
    counts.inserted, counts.updated = applied.inserted, applied.updated
    counts.unchanged = plan.unchanged + applied.unchanged
    counts.tombstoned = tombstone_keys(channel, table, plan.extra, history=history)
    if entries:
        mark_repaired(entries)

    source_fp = table_hash(source_hashes.items())
    mirror_rows, mirror_fp = _mirror_fingerprint(channel, table)
    if source_fp != mirror_fp:
        status = "failed"
    elif counts.discrepancies and cause == "unexplained":
        status = "drift"  # lost changes were repaired: stays visible until a clean comparison
    else:
        status = "matched"
    TableState.objects.update_or_create(
        source=source,
        source_table=table.source,
        defaults={
            "mirror_table": table.name,
            "rows_source": len(rows),
            "rows_mirror": mirror_rows,
            "hash_source": source_fp,
            "hash_mirror": mirror_fp,
            "reconcile_status": status,
            "last_snapshot_at": now,
            "last_reconciled_at": now,
            "updated_at": now,
        },
    )
    return counts


# --- locking, verification, failures ----------------------------------------------------------
def _lock(code: str) -> None:
    """Per-channel advisory lock held until the CRM transaction ends; never waits."""
    with connection.cursor() as cur:
        cur.execute(
            "SELECT pg_try_advisory_xact_lock(hashtextextended(%s, 0))", [f"ftec.sync:{code}"]
        )
        if not cur.fetchone()[0]:
            raise SyncBusy()


def _verify(ses: source_db.SourceSession, channel: s.Channel) -> integrity.CaptureReport:
    report = integrity.verify(ses.conn, channel, capture_installed=ses.capture_installed)
    if report.status == "schema_incompatible":
        raise CaptureIntegrityError(report)
    return report


def _capture_fields(source: Source, report: integrity.CaptureReport, now) -> list[str]:
    source.capture_status = report.status
    source.capture_detail = report.as_detail()
    source.capture_verified_at = now
    return ["capture_status", "capture_detail", "capture_verified_at"]


def _reset_failures(source: Source) -> list[str]:
    source.consecutive_failures = 0
    source.last_error_code = ""
    return ["consecutive_failures", "last_error_code"]


def raise_cursor(current: int | None, candidate: int) -> int:
    """The cursor only ever moves forward: a window or comparison can never rewind it."""
    return candidate if current is None else max(current, candidate)


def retry_delay(failures: int) -> timedelta:
    return min(RETRY_BASE * (2 ** max(failures - 1, 0)), RETRY_CAP)


def is_due(source: Source, now) -> bool:
    """A channel with recent failures waits for its back-off before the next attempt."""
    if not source.consecutive_failures or source.last_failure_at is None:
        return True
    return source.last_failure_at + retry_delay(source.consecutive_failures) <= now


def should_pause(state: str, failures: int, error: str) -> bool:
    return state == "live" and (
        error in v.IMMEDIATE_PAUSE_ERRORS or failures >= v.PAUSE_AFTER_FAILURES
    )


def _record_failure(code: str, kind: str, exc: Exception) -> None:
    error = str(getattr(exc, "code", None) or type(exc).__name__)[:60]
    now = timezone.now()
    try:
        with transaction.atomic():
            Run.objects.create(
                source_id=code,
                kind=kind,
                status="failed",
                finished_at=now,
                error_code=error,
                table_counts=getattr(exc, "table_counts", {}) or {},
            )
            source = Source.objects.select_for_update().filter(pk=code).first()
            if source is None:
                return
            source.consecutive_failures = F("consecutive_failures") + 1
            source.last_failure_at = now
            source.last_error_code = error
            fields = ["consecutive_failures", "last_failure_at", "last_error_code", "updated_at"]
            report = getattr(exc, "report", None)
            if report is not None:
                fields += _capture_fields(source, report, now)
            source.updated_at = now
            source.save(update_fields=fields)
            source.refresh_from_db(fields=["consecutive_failures", "state"])
            if should_pause(source.state, source.consecutive_failures, error):
                source.state = "paused"
                source.paused_reason = error
                source.paused_at = now
                source.save(update_fields=["state", "paused_reason", "paused_at"])
                audit_record(
                    "channel_sync.paused",
                    system=True,
                    target_type="sync.source",
                    target_id=code,
                    metadata={"error": error, "failures": source.consecutive_failures},
                )
                logger.error("Channel %s paused after failure %s", code, error)
    except Exception:  # pragma: no cover - never mask the original error
        logger.exception("Could not record the failed %s run of %s", kind, code)


def resume(code: str, *, actor=None) -> Source:
    """Explicit operator action after the cause of a pause was fixed. The next cycle verifies
    capture and schema again and pauses at once if they are still wrong. Audited."""
    with transaction.atomic():
        source = Source.objects.select_for_update().get(pk=code)
        if source.state != "paused":
            raise DomainError(code="sync_not_paused")
        reason = source.paused_reason
        source.state = "live"
        source.paused_reason = ""
        source.paused_at = None
        source.consecutive_failures = 0
        source.last_error_code = ""
        source.updated_at = timezone.now()
        source.save()
        audit_record(
            "channel_sync.resumed",
            actor=actor,
            system=actor is None,
            target_type="sync.source",
            target_id=code,
            metadata={"paused_reason": reason},
        )
    return source


def set_enabled(code: str, enabled: bool, *, actor=None) -> None:
    """Allow or stop recurring synchronisation of a channel (operator action, audited)."""
    with transaction.atomic():
        updated = Source.objects.filter(pk=code).update(enabled=enabled, updated_at=timezone.now())
        if not updated:
            raise DomainError(code="unknown_channel")
        audit_record(
            "channel_sync.enabled" if enabled else "channel_sync.disabled",
            actor=actor,
            system=actor is None,
            target_type="sync.source",
            target_id=code,
        )


def _finish(run: Run, counts: Counts, status: str = "succeeded") -> None:
    run.status = status
    run.finished_at = timezone.now()
    run.rows_inserted = counts.inserted
    run.rows_updated = counts.updated
    run.rows_unchanged = counts.unchanged
    run.rows_tombstoned = counts.tombstoned
    run.discrepancies = counts.discrepancies
    run.table_counts = counts.tables
    run.save()


# --- change log -------------------------------------------------------------------------------
@dataclass(frozen=True)
class SourceEvent:
    event_id: int
    xid: int
    table_name: str
    operation: str
    row_pk: str
    origin: str
    captured_at: datetime


def read_events(
    session: source_db.SourceSession, from_xid: int, to_xid: int | None
) -> list[SourceEvent]:
    """Captured changes from `from_xid` (inclusive) to `to_xid` (exclusive). `to_xid` None: every
    change visible in this snapshot, i.e. committed before it was taken (Y-01, used to explain
    full comparisons; the cursor never moves past the horizon)."""
    with session.conn.cursor() as cur:
        if to_xid is None:
            cur.execute(
                "SELECT event_id, txid::text::bigint, table_name, operation, coalesce(row_pk, ''), "
                "origin, captured_at FROM crm_sync.change_event "
                "WHERE txid >= %s::text::xid8 ORDER BY txid, event_id",
                [str(from_xid)],
            )
        else:
            cur.execute(
                "SELECT event_id, txid::text::bigint, table_name, operation, coalesce(row_pk, ''), "
                "origin, captured_at FROM crm_sync.change_event "
                "WHERE txid >= %s::text::xid8 AND txid < %s::text::xid8 ORDER BY txid, event_id",
                [str(from_xid), str(to_xid)],
            )
        return [SourceEvent(*row) for row in cur.fetchall()]


def window_upper(txids: list[int], horizon: int, limit: int) -> int:
    """Exclusive upper bound of a bounded window: the horizon when the window holds fewer than
    `limit` transactions, otherwise just after the last transaction of the batch. Every
    transaction below the horizon has finished, so any bound up to it is final."""
    if len(txids) < limit:
        return horizon
    return min(txids[-1] + 1, horizon)


def read_window(
    session: source_db.SourceSession, cursor: int, limit: int = MAX_WINDOW_TRANSACTIONS
) -> tuple[int, list[SourceEvent]]:
    horizon = session.horizon_xid
    with session.conn.cursor() as cur:
        cur.execute(
            "SELECT txid::text::bigint FROM crm_sync.change_event "
            "WHERE txid >= %s::text::xid8 AND txid < %s::text::xid8 "
            "GROUP BY txid ORDER BY txid LIMIT %s",
            [str(cursor), str(horizon), limit],
        )
        txids = [row[0] for row in cur.fetchall()]
    upper = window_upper(txids, horizon, limit)
    return upper, (read_events(session, cursor, upper) if txids else [])


def plan_window(events: list[SourceEvent], channel: s.Channel):
    """Group a window's events into work: keys per table (latest txid per key), tables to
    re-read completely (TRUNCATE), unknown tables (skipped) and CRM-origin command ids."""
    known = {t.source: t for t in channel.tables}
    keys: dict[str, dict[str, int]] = defaultdict(dict)
    truncated: set[str] = set()
    skipped: list[int] = []
    origins: set[str] = set()
    for event in events:
        table = known.get(event.table_name)
        if table is None:
            skipped.append(event.event_id)
            continue
        if event.origin.startswith(v.ORIGIN_CRM_PREFIX):
            origins.add(event.origin[len(v.ORIGIN_CRM_PREFIX) :])
        if event.operation == "truncate":
            truncated.add(table.name)
        else:
            current = keys[table.name].get(event.row_pk, 0)
            keys[table.name][event.row_pk] = max(current, event.xid)
    return keys, truncated, skipped, origins


def latency_ms(events: list[SourceEvent], applied_at: datetime) -> tuple[int, int, int] | None:
    """(p50, p95, max) milliseconds from channel capture to CRM application."""
    if not events:
        return None
    values = sorted(
        max(int((applied_at - e.captured_at).total_seconds() * 1000), 0) for e in events
    )

    def pick(q: float) -> int:
        return values[min(int(q * len(values)), len(values) - 1)]

    return pick(0.5), pick(0.95), values[-1]


def _valid_uuids(values) -> list[UUID]:
    result = []
    for value in values:
        try:
            result.append(UUID(value))
        except ValueError:
            continue
    return result


def _store_events(source: Source, run: Run, events: list[SourceEvent], skipped, now) -> None:
    InboundEvent.objects.bulk_create(
        [
            InboundEvent(
                source=source,
                source_event_id=e.event_id,
                source_xid=e.xid,
                source_table=e.table_name[:63],
                operation=e.operation,
                row_pk=e.row_pk[:200],
                origin=e.origin[:60],
                captured_at=e.captured_at,
            )
            for e in events
        ],
        ignore_conflicts=True,
        batch_size=BATCH,
    )
    ids = [e.event_id for e in events]
    # Event ids restart when the channel change log is reinstalled; transaction ids never do, so
    # an event is identified by both (Y-04, 2026-12-18) and updates stay within this window.
    xids = {e.xid for e in events}
    InboundEvent.objects.filter(
        source=source, source_event_id__in=skipped, source_xid__in=xids
    ).update(status="skipped", applied_at=now, run=run)
    InboundEvent.objects.filter(
        source=source, source_event_id__in=ids, source_xid__in=xids, status=v.EVENT_PENDING
    ).update(status="applied", applied_at=now, run=run)


def _confirm_origins(source: Source, origins, now) -> None:
    # Loop prevention: a change that carries a CRM command id confirms that command; it is
    # applied to the mirror like any other change and never produces a new command.
    if origins:
        OutboundCommand.objects.filter(
            id__in=_valid_uuids(origins), target=source, status__in=("sending", "sent")
        ).update(status="confirmed", confirmed_at=now, updated_at=now)


# --- snapshot / reconcile ---------------------------------------------------------------------
def discrepancy_cause(*, kind: str, state: str, gap: bool, mirror_empty: bool) -> str | None:
    """Why differences found by a full comparison existed (None: initial load, not recorded)."""
    if kind == KIND_SNAPSHOT and mirror_empty:
        return None
    if state != "live":
        return "catch_up"
    return "retention_gap" if gap else "unexplained"


def _snapshot_in_session(
    session: source_db.SourceSession,
    code: str,
    kind: str,
    *,
    allow_mass: bool,
    report: integrity.CaptureReport,
) -> tuple[Run, Counts]:
    channel = channel_spec(code)
    now = timezone.now()
    with transaction.atomic():
        source = Source.objects.select_for_update().get(pk=code)
        live = source.state == "live" and source.cursor_xid is not None
        gap = bool(
            live
            and session.max_purged_xid is not None
            and session.max_purged_xid >= source.cursor_xid
        )
        run = Run.objects.create(
            source=source,
            kind=kind,
            window_from_xid=source.cursor_xid if live else None,
            window_to_xid=max(session.horizon_xid, source.cursor_xid or 0),
        )
        history = HistoryContext(code, run) if kind != KIND_SNAPSHOT or live else None

        # Changes captured since the cursor are pending, not discrepancies: record them. Every
        # change visible in this snapshot is read, including transactions at or above the
        # horizon (the snapshot xmin) that committed before the snapshot: their rows are in the
        # comparison, so they must explain it too (Y-01, 2026-12-18).
        explained: dict[str, set[str]] = defaultdict(set)
        origins: set[str] = set()
        if live and session.capture_installed and not gap:
            events = read_events(session, source.cursor_xid, None)
            keys, truncated, skipped, origins = plan_window(events, channel)
            for table_name, wanted in keys.items():
                explained[table_name].update(wanted)
            for table_name in truncated:
                explained[table_name].add("*")
            _store_events(source, run, events, skipped, now)
            run.events_read = len(events)

        totals = Counts()
        for table in channel.tables:
            mirror_empty = not TableState.objects.filter(
                source=source, source_table=table.source, rows_mirror__gt=0
            ).exists()
            cause = discrepancy_cause(
                kind=kind, state=source.state, gap=gap, mirror_empty=mirror_empty
            )
            table_explained = explained.get(table.name, set())
            if "*" in table_explained:
                cause = None  # truncated in this window: a full re-read is the expected path
            totals.add(
                full_table(
                    session,
                    channel,
                    source,
                    table,
                    run=run,
                    allow_mass=allow_mass,
                    now=now,
                    cause=cause,
                    explained=table_explained,
                    history=history,
                ),
                table.name,
            )
        _confirm_origins(source, origins, now)
        fields = _capture_fields(source, report, now)
        source.snapshot_xmin = session.horizon_xid
        if source.snapshot_started_at is None or kind == KIND_SNAPSHOT:
            source.snapshot_started_at = now
        source.snapshot_completed_at = timezone.now()
        source.last_success_at = source.snapshot_completed_at
        source.last_reconciled_at = source.snapshot_completed_at
        if session.capture_installed and not session.uses_owner_role and report.ok:
            # Safe cutover: the capture triggers existed and were verified before this snapshot
            # began, so every transaction from the snapshot's xmin on is in the log. The cursor
            # is only ever raised.
            source.cursor_xid = raise_cursor(source.cursor_xid, session.horizon_xid)
            if source.state not in ("live", "paused"):
                source.state = "live"
            source.capture_mode = v.CAPTURE_TRIGGER_OUTBOX
        fields += _reset_failures(source)
        source.updated_at = timezone.now()
        source.save()
        _finish(run, totals)
    return run, totals


def snapshot(
    code: str,
    *,
    kind: str = KIND_SNAPSHOT,
    allow_owner_once: bool = False,
    allow_mass_tombstone: bool = False,
) -> tuple[Run, Counts]:
    """Full copy (initial snapshot) or full comparison (reconciliation) of one channel."""
    channel = channel_spec(code)
    purpose = source_db.PURPOSE_SNAPSHOT_ONCE if kind == KIND_SNAPSHOT else source_db.PURPOSE_SYNC
    try:
        with transaction.atomic():
            _lock(code)  # before the channel snapshot: never older than what was applied
            with source_db.open_snapshot(
                code, purpose=purpose, allow_owner_once=allow_owner_once
            ) as ses:
                report = _verify(ses, channel)
                return _snapshot_in_session(
                    ses, code, kind, allow_mass=allow_mass_tombstone, report=report
                )
    except SyncBusy:
        raise
    except Exception as exc:
        _record_failure(code, kind, exc)
        raise


def reconcile(code: str, *, allow_mass_tombstone: bool = False) -> tuple[Run, Counts]:
    """Periodic full comparison through the dedicated reader (never owner credentials)."""
    return snapshot(code, kind=KIND_RECONCILE, allow_mass_tombstone=allow_mass_tombstone)


# --- incremental ------------------------------------------------------------------------------
@dataclass
class ConsumeResult:
    status: str  # skipped | busy | backoff | idle | applied | reconciled
    events: int = 0
    counts: Counts = field(default_factory=Counts)


def awaiting_deletion_review(source: Source) -> bool:
    return source.state == "paused" and source.paused_reason == "mass_tombstone_refused"


def consume(code: str, *, approve_deletions: bool = False, actor=None) -> ConsumeResult:
    """Apply one bounded change window of a live channel. Serialised per channel (advisory
    lock), idempotent, and verified (capture triggers and schema) before every window.

    `approve_deletions`: the authorised review of a window refused as a mass deletion. Allowed
    only while the channel is paused for that reason; applies the window (rows are marked
    removed at the source, never deleted), resumes the channel and is audited."""
    channel = channel_spec(code)
    source = Source.objects.get(pk=code)
    if approve_deletions:
        if not source.enabled or not awaiting_deletion_review(source):
            raise DomainError(code="no_deletions_awaiting_review")
    elif not source.enabled or source.state != "live" or source.cursor_xid is None:
        return ConsumeResult("skipped")
    elif not is_due(source, timezone.now()):
        return ConsumeResult("backoff")
    try:
        with transaction.atomic():
            _lock(code)
            with source_db.open_snapshot(code, purpose=source_db.PURPOSE_SYNC) as ses:
                if not ses.capture_installed:
                    raise CaptureNotInstalled()
                report = _verify(ses, channel)
                if not report.ok:
                    raise CaptureIntegrityError(report)
                source = Source.objects.select_for_update().get(pk=code)
                if source.cursor_xid is None:
                    return ConsumeResult("skipped")
                if approve_deletions:
                    if not awaiting_deletion_review(source):
                        raise DomainError(code="no_deletions_awaiting_review")
                elif source.state != "live":
                    return ConsumeResult("skipped")
                cursor = source.cursor_xid
                if ses.max_purged_xid is not None and ses.max_purged_xid >= cursor:
                    # Retention gap: events the CRM never read were purged. Full comparison.
                    _, counts = _snapshot_in_session(
                        ses, code, KIND_RECONCILE, allow_mass=approve_deletions, report=report
                    )
                    result = ConsumeResult("reconciled", counts=counts)
                else:
                    upper, events = read_window(ses, cursor)
                    result = _apply_window(
                        ses,
                        channel,
                        source,
                        cursor,
                        upper,
                        events,
                        report,
                        allow_mass=approve_deletions,
                    )
                if approve_deletions:
                    _approve_review(code, result, actor)
                return result
    except SyncBusy:
        return ConsumeResult("busy")
    except Exception as exc:
        _record_failure(code, KIND_INCREMENTAL, exc)
        raise


def _approve_review(code: str, result: ConsumeResult, actor) -> None:
    """Resume the channel after an authorised deletion review (same transaction as the window)."""
    source = Source.objects.select_for_update().get(pk=code)
    reason = source.paused_reason
    source.state = "live"
    source.paused_reason = ""
    source.paused_at = None
    source.consecutive_failures = 0
    source.last_error_code = ""
    source.updated_at = timezone.now()
    source.save()
    audit_record(
        "channel_sync.mass_deletion_approved",
        actor=actor,
        system=actor is None,
        target_type="sync.source",
        target_id=code,
        metadata={
            "previous_reason": reason,
            "result": result.status,
            "events": result.events,
            "tombstoned": result.counts.tombstoned,
            "tables": {t: c.get("tombstoned", 0) for t, c in result.counts.tables.items()},
        },
    )


def check_window_deletions(channel: s.Channel, removed: dict, *, allow_mass: bool) -> None:
    """Refuse a change window whose deletions would mark most or all of a table as removed at
    the source (`removed`: table name → keys absent at the source). Checked before any write."""
    if allow_mass:
        return
    tables = {t.name: t for t in channel.tables}
    for name, keys in removed.items():
        if not keys:
            continue
        live, missing = _live_counts(channel, tables[name], keys)
        check_mass_tombstone(tables[name], live, missing, allow_mass=False)


def _apply_window(
    ses,
    channel: s.Channel,
    source: Source,
    cursor: int,
    upper: int,
    events,
    report,
    *,
    allow_mass: bool = False,
) -> ConsumeResult:
    now = timezone.now()
    fields = _capture_fields(source, report, now) + _reset_failures(source)
    if not events:
        source.cursor_xid = raise_cursor(cursor, upper)
        source.last_success_at = now
        source.updated_at = now
        source.save(update_fields=[*fields, "cursor_xid", "last_success_at", "updated_at"])
        return ConsumeResult("idle")
    run = Run.objects.create(
        source=source,
        kind=KIND_INCREMENTAL,
        window_from_xid=cursor,
        window_to_xid=upper,
        events_read=len(events),
    )
    history = HistoryContext(source.pk, run)
    keys, truncated, skipped, origins = plan_window(events, channel)
    # Read the whole window first, then check its deletions before any write (retention policy).
    reads: dict[str, tuple[list, list[str]]] = {}
    for table in channel.tables:
        wanted = keys.get(table.name)
        if table.name in truncated or not wanted:
            continue
        rows = read_keys(ses, table, list(wanted))
        found = {str(r[0]) for r in rows}
        reads[table.name] = (rows, [k for k in wanted if k not in found])
    check_window_deletions(
        channel, {name: removed for name, (_, removed) in reads.items()}, allow_mass=allow_mass
    )
    _store_events(source, run, events, skipped, now)
    totals = Counts()
    for table in channel.tables:
        if table.name in truncated:
            totals.add(
                full_table(
                    ses,
                    channel,
                    source,
                    table,
                    run=run,
                    allow_mass=allow_mass,
                    now=now,
                    cause=None,
                    history=history,
                ),
                table.name,
            )
            continue
        if table.name not in reads:
            continue
        rows, removed = reads[table.name]
        counts = apply_rows(channel, table, rows, xids=keys[table.name], history=history)
        counts.tombstoned = tombstone_keys(channel, table, removed, history=history)
        totals.add(counts, table.name)
    _confirm_origins(source, origins, now)
    source.cursor_xid = raise_cursor(cursor, upper)
    source.last_event_at = max(e.captured_at for e in events)
    source.last_success_at = timezone.now()
    source.updated_at = source.last_success_at
    source.save()
    lat = latency_ms(events, source.last_success_at)
    if lat:
        run.latency_p50_ms, run.latency_p95_ms, run.latency_max_ms = lat
    _finish(run, totals)
    return ConsumeResult("applied", events=len(events), counts=totals)
