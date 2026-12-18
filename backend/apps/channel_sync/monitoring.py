"""Data quality and synchronisation monitoring for Super Admins (hardening 2026-12-16, audit
finding C2). Read-only selectors over the CRM database: it never connects to a channel database.

Principle: **nothing is reported healthy unless it is proven healthy.** A channel is `healthy`
only when it is live, its capture and schema were verified, its last successful cycle is fresh,
its last full comparison is recent and clean, and it has no failures. Everything else gets a
specific status and the list of every issue found.

Works before the hardening migration is applied (`schema_ready = false`): fields that need it
are then reported as unavailable, never as zero.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from django.utils import timezone

from apps.audit.selectors import audit_events
from apps.business import finance
from apps.channel_sync import quotes

HARDENING_MIGRATION = ("channel_sync", "0002_hardening")
FRESH_LIMIT = timedelta(seconds=60)  # near-real-time: older than this is stale
RECONCILE_LIMIT = timedelta(hours=2)  # hourly comparison, one missed run tolerated
WINDOW = timedelta(days=30)

# Ordered from most to least severe; the channel status is the most severe issue.
SEVERITY = (
    "not_synchronising",
    "paused",
    "integrity_failure",
    "failing",
    "stale",
    "drift",
    "reconciliation_overdue",
    "attention",
)


_SOURCES_BASIC = (
    "SELECT s.code, c.name_en, c.name_ar, s.state, s.enabled, s.capture_mode, s.cursor_xid,"
    " s.snapshot_completed_at, s.last_success_at, s.last_event_at, s.last_reconciled_at,"
    " s.paused_reason"
    " FROM sync.source s JOIN crm.source_system c ON c.code = s.code ORDER BY c.sort_order"
)
_SOURCES_READY = (
    "SELECT s.code, c.name_en, c.name_ar, s.state, s.enabled, s.capture_mode, s.cursor_xid,"
    " s.snapshot_completed_at, s.last_success_at, s.last_event_at, s.last_reconciled_at,"
    " s.paused_reason, s.consecutive_failures, s.last_failure_at, s.last_error_code,"
    " s.paused_at, s.capture_status, s.capture_verified_at, s.capture_detail"
    " FROM sync.source s JOIN crm.source_system c ON c.code = s.code ORDER BY c.sort_order"
)


def schema_ready() -> bool:
    return HARDENING_MIGRATION in MigrationRecorder(connection).applied_migrations()


def _rows(sql: str, params=None) -> list[dict]:
    with connection.cursor() as cur:
        cur.execute(sql, params or [])
        names = [c.name for c in cur.description]
        return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]


def _one(sql: str, params=None) -> dict:
    rows = _rows(sql, params)
    return rows[0] if rows else {}


def _json(value):
    """jsonb arrives as text on Django's raw cursors."""
    return json.loads(value) if isinstance(value, str) else value


def _age(moment: datetime | None, now: datetime) -> int | None:
    return None if moment is None else max(int((now - moment).total_seconds()), 0)


def channel_issues(facts: dict, now: datetime) -> list[str]:
    """Pure: every issue of one channel, most severe first (empty only when proven healthy)."""
    issues: set[str] = set()
    if facts.get("state") == "paused":
        issues.add("paused")
    elif facts.get("state") != "live" or not facts.get("enabled") or not facts.get("cursor"):
        issues.add("not_synchronising")
    capture = facts.get("capture_status")
    if capture is None or capture != "verified":
        issues.add("integrity_failure")
    if facts.get("consecutive_failures"):
        issues.add("failing")
    last_success = facts.get("last_success_at")
    if last_success is None or now - last_success > FRESH_LIMIT:
        issues.add("stale")
    if facts.get("tables_drift") or facts.get("unexplained_discrepancies"):
        issues.add("drift")
    last_reconciled = facts.get("last_reconciled_at")
    if last_reconciled is None or now - last_reconciled > RECONCILE_LIMIT:
        issues.add("reconciliation_overdue")
    if facts.get("open_conflicts") or facts.get("failed_events") or facts.get("failed_outbound"):
        issues.add("attention")
    return [code for code in SEVERITY if code in issues]


def channel_status(issues: list[str]) -> str:
    return issues[0] if issues else "healthy"


def _financial(code: str) -> dict:
    sale = _one(
        "SELECT count(*) AS orders,"  # noqa: S608 (constant SQL)
        " count(*) FILTER (WHERE NOT confirmation_decided OR order_status = 'unknown')"
        "   AS unmapped_status,"
        " count(*) FILTER (WHERE net_amount IS NULL) AS missing_amount,"
        " count(*) FILTER (WHERE currency IS NULL OR currency = '') AS missing_currency,"
        " count(*) FILTER (WHERE is_confirmed_sale AND payment_status <> 'paid')"
        "   AS confirmed_not_paid,"
        " coalesce(sum(net_amount) FILTER (WHERE is_confirmed_sale AND payment_status <> 'paid'),"
        "   0) AS confirmed_not_paid_value,"
        " count(*) FILTER (WHERE customer_id IS NULL) AS without_customer,"
        " coalesce(sum(receivable_amount) FILTER (WHERE financial_class = 'confirmed'), 0)"
        "   AS receivables_value,"
        " count(*) FILTER (WHERE financial_class = 'confirmed' AND receivable_amount IS NULL)"
        "   AS receivables_unverified,"
        " count(*) FILTER (WHERE payment_status = 'paid' AND collected_amount IS NULL)"
        "   AS paid_without_verified_amount"
        f" FROM {finance.facts_sql()} f"
        " WHERE channel_code = %s AND NOT is_test AND removed_at_source IS NULL",
        [code],
    )
    if code == "kent_fine_touch":
        suspected = _one(
            "SELECT count(*) AS orders, coalesce(sum(o.total), 0) AS value"
            ' FROM src_kent_fine_touch."order" o WHERE o.sync_deleted_at IS NULL AND EXISTS ('
            "  SELECT 1 FROM crm.identity_review r WHERE r.status = 'open'"
            "   AND r.reason = 'suspected_test_record' AND r.source_system = 'kent_fine_touch'"
            "   AND ((r.reference_type = 'customer_account'"
            "         AND r.external_id = o.customer_id::text)"
            "     OR (r.reference_type = 'order_contact' AND r.external_id = o.id::text)))"
        )
        # Same definition as the dashboard (finance: collected money of a returned order with no
        # refund record that has not failed; F-02, 2026-12-18), so both report one number.
        refunds = _one(
            "SELECT count(*) AS returned_without_refund_record"  # noqa: S608 - constant SQL
            f" FROM {finance.facts_sql()} f"
            " WHERE f.channel_code = 'kent_fine_touch' AND NOT f.is_test"
            " AND f.removed_at_source IS NULL AND f.financial_class = 'returned'"
            " AND f.collected_amount > 0 AND NOT f.has_refund_record"
        )
        derived = 0
    else:
        suspected = _one(
            "SELECT count(*) AS orders, coalesce(sum(o.total), 0) AS value"
            ' FROM src_kent_wnl."order" o WHERE o.sync_deleted_at IS NULL AND EXISTS ('
            "  SELECT 1 FROM crm.identity_review r WHERE r.status = 'open'"
            "   AND r.reason = 'suspected_test_record' AND r.source_system = 'kent_wnl'"
            "   AND r.reference_type = 'order_contact' AND r.external_id = o.id::text)"
        )
        refunds = _one(
            "SELECT count(*) AS refund_amount_unknown FROM unified.payment"
            " WHERE channel_code = 'kent_wnl' AND kind = 'refund' AND amount IS NULL"
            " AND removed_at_source IS NULL"
        )
        derived = _one(
            "SELECT count(*) AS n FROM unified.payment WHERE channel_code = 'kent_wnl'"
            " AND kind = 'payment' AND removed_at_source IS NULL"
        ).get("n", 0)
    return {
        **sale,
        "suspected_test_orders": suspected.get("orders", 0),
        "suspected_test_value": suspected.get("value", 0),
        "payments_derived_from_order_total": derived,
        **refunds,
    }


def historical_quality() -> dict:
    # `confirmed_in_reports` is what every business report counts (apps.business.finance);
    # `confirmed_by_import_rule` recomputes the B039 rule (paid, total above zero) directly from
    # the source columns. They must be equal; a difference means a reporting regression.
    return _one(
        "SELECT count(*) AS sales,"  # noqa: S608 (constant SQL)
        " count(*) FILTER (WHERE is_register_record) AS register_records,"
        " count(*) FILTER (WHERE net_amount IS NULL AND gross_amount IS NULL) AS without_amount,"
        " count(*) FILTER (WHERE financial_class = 'confirmed' AND net_amount IS NULL)"
        "   AS confirmed_without_amount,"
        " count(*) FILTER (WHERE currency IS NULL OR currency = '') AS missing_currency,"
        " count(*) FILTER (WHERE net_amount < 0) AS negative_amount,"
        " count(*) FILTER (WHERE source_payment_status = 'unknown') AS payment_status_unknown,"
        " count(*) FILTER (WHERE financial_class = 'confirmed') AS confirmed_in_reports,"
        " coalesce(sum(net_amount) FILTER (WHERE financial_class = 'confirmed'), 0)"
        "   AS confirmed_in_reports_value,"
        " count(*) FILTER (WHERE source_payment_status = 'paid' AND gross_amount > 0)"
        "   AS confirmed_by_import_rule,"
        " coalesce(sum(net_amount) FILTER (WHERE source_payment_status = 'paid'"
        "   AND gross_amount > 0), 0) AS confirmed_by_import_rule_value"
        f" FROM {finance.facts_sql()} f WHERE source_system = 'historical_import'"
    )


def _channel(row: dict, ready: bool, now: datetime) -> dict:
    code = row["code"]
    tables = _rows(
        "SELECT mirror_table AS table, rows_source, rows_mirror, reconcile_status AS status,"
        " last_reconciled_at FROM sync.table_state WHERE source_id = %s ORDER BY mirror_table",
        [code],
    )
    events = {
        r["status"]: r["n"]
        for r in _rows(
            "SELECT status, count(*) AS n FROM sync.inbound_event WHERE source_id = %s"
            " GROUP BY status",
            [code],
        )
    }
    latency = _one(
        "SELECT count(*) AS events,"
        " percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM applied_at - captured_at)"
        "   * 1000) AS p50_ms,"
        " percentile_cont(0.95) WITHIN GROUP (ORDER BY extract(epoch FROM applied_at - captured_at)"
        "   * 1000) AS p95_ms,"
        " max(extract(epoch FROM applied_at - captured_at) * 1000)::float8 AS max_ms"
        " FROM sync.inbound_event WHERE source_id = %s AND status = 'applied'"
        " AND applied_at >= %s",
        [code, now - timedelta(hours=24)],
    )
    conflicts = _rows(
        "SELECT rule, count(*) AS n FROM sync.conflict WHERE source_id = %s AND status = 'open'"
        " GROUP BY rule ORDER BY rule",
        [code],
    )
    outbound = _rows(
        "SELECT status, count(*) AS n, min(created_at) AS oldest FROM sync.outbound_command"
        " WHERE target_id = %s GROUP BY status ORDER BY status",
        [code],
    )
    reviews = _one(
        "SELECT count(*) AS n FROM crm.identity_review"
        " WHERE source_system = %s AND status = 'open'",
        [code],
    ).get("n", 0)
    run_columns = "kind, status, started_at, finished_at, events_read, rows_inserted," + (
        " rows_updated, rows_tombstoned, error_code"
    )
    if ready:
        run_columns += ", discrepancies, latency_p95_ms"
    runs = _rows(
        f"SELECT {run_columns} FROM sync.run WHERE source_id = %s"  # noqa: S608 (constant)
        " ORDER BY started_at DESC, id DESC LIMIT 20",
        [code],
    )
    discrepancies = None
    unexplained = 0
    value_history = None
    if ready:
        summary = _rows(
            "SELECT mirror_table AS table, kind, cause, count(*) AS n,"
            " count(*) FILTER (WHERE repaired_at IS NULL) AS unrepaired"
            " FROM sync.discrepancy WHERE source_id = %s AND detected_at >= %s"
            " GROUP BY 1, 2, 3 ORDER BY 1, 2, 3",
            [code, now - WINDOW],
        )
        recent = _rows(
            "SELECT mirror_table AS table, kind, cause, field_names, detected_at, repaired_at"
            " FROM sync.discrepancy WHERE source_id = %s ORDER BY detected_at DESC, id DESC"
            " LIMIT 50",
            [code],
        )
        for item in recent:
            item["field_names"] = _json(item["field_names"])
        # Drift = unexplained differences not yet repaired; repaired ones stay in the 30-day
        # history and the table keeps "drift" until its next clean comparison (Y-02).
        unexplained = sum(r["unrepaired"] for r in summary if r["cause"] == "unexplained")
        discrepancies = {"summary": summary, "recent": recent}
        value_history = _one(
            "SELECT count(*) AS changes FROM sync.value_history WHERE source_id = %s"
            " AND recorded_at >= %s",
            [code, now - WINDOW],
        ).get("changes", 0)
    facts = {
        "state": row["state"],
        "enabled": row["enabled"],
        "cursor": row["cursor_xid"] is not None,
        "capture_status": row.get("capture_status"),
        "consecutive_failures": row.get("consecutive_failures") or 0,
        "last_success_at": row["last_success_at"],
        "last_reconciled_at": row["last_reconciled_at"],
        "tables_drift": any(t["status"] in ("drift", "failed") for t in tables),
        "unexplained_discrepancies": unexplained,
        "open_conflicts": sum(c["n"] for c in conflicts),
        "failed_events": events.get("failed", 0),
        "failed_outbound": sum(o["n"] for o in outbound if o["status"] == "failed"),
    }
    issues = channel_issues(facts, now)
    result = {
        "code": code,
        "name_en": row["name_en"],
        "name_ar": row["name_ar"],
        "status": channel_status(issues),
        "issues": issues,
        "state": row["state"],
        "enabled": row["enabled"],
        "capture_mode": row["capture_mode"],
        "capture_status": row.get("capture_status"),
        "capture_verified_at": row.get("capture_verified_at"),
        "capture_detail": _json(row.get("capture_detail")),
        "cursor_present": row["cursor_xid"] is not None,
        "snapshot_completed_at": row["snapshot_completed_at"],
        "last_success_at": row["last_success_at"],
        "freshness_seconds": _age(row["last_success_at"], now),
        "last_event_at": row["last_event_at"],
        "last_reconciled_at": row["last_reconciled_at"],
        "consecutive_failures": row.get("consecutive_failures"),
        "last_failure_at": row.get("last_failure_at"),
        "last_error_code": row.get("last_error_code"),
        "paused_reason": row["paused_reason"],
        "paused_at": row.get("paused_at"),
        "latency": latency,
        "events": events,
        "tables": tables,
        "discrepancies": discrepancies,
        "conflicts": {"open": facts["open_conflicts"], "by_rule": conflicts},
        "identity_reviews_open": reviews,
        "outbound": outbound,
        "value_history_changes_30d": value_history,
        "runs": runs,
        "financial": _financial(code),
    }
    if code == quotes.CHANNEL:
        result["quotes"] = quotes.pending_count()
    return result


def sync_report() -> dict:
    """The complete monitoring report (counts, codes and timestamps; no personal data)."""
    now = timezone.now()
    ready = schema_ready()
    sources = _rows(_SOURCES_READY if ready else _SOURCES_BASIC)
    audit = [
        {
            "occurred_at": e.occurred_at,
            "action": e.action,
            "outcome": e.outcome,
            "channel": e.target_id,
            "actor_type": e.actor_type,
        }
        for e in audit_events(action_prefix="channel_sync.").order_by("-occurred_at")[:50]
    ]
    return {
        "generated_at": now,
        "schema_ready": ready,
        "fresh_limit_seconds": int(FRESH_LIMIT.total_seconds()),
        "reconcile_limit_seconds": int(RECONCILE_LIMIT.total_seconds()),
        "channels": [_channel(row, ready, now) for row in sources],
        "historical": historical_quality(),
        "audit": audit,
    }
