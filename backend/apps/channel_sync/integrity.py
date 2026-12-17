"""Change-capture and schema verification of a channel database (hardening 2026-12-16, audit
findings C2/H5).

Runs inside the read-only source session before every cycle. It reads only the system catalogs
(`pg_trigger`, `pg_attribute`, readable by any login, including the column-restricted reader), so
it works with the dedicated reader and never needs table privileges.

- **Triggers:** every mirrored table must carry both enabled capture triggers
  (`crm_sync_capture`, `crm_sync_capture_truncate`). A missing or disabled trigger means changes
  to that table would not reach the change log: the channel must not run live.
- **Schema:** every allow-listed column must exist with a compatible type. A missing column makes
  the reader fail; an incompatible type (for example an amount becoming text or gaining more
  decimal places than the mirror keeps) would silently alter values.
New source columns that are not in the allow-list are reported (count only) and never copied.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from apps.channel_mirror import spec as s
from apps.channel_sync import vocabulary as v

ROW_TRIGGER = "crm_sync_capture"
TRUNCATE_TRIGGER = "crm_sync_capture_truncate"
# pg_trigger.tgenabled: O = enabled (origin), A = always, R = replica only, D = disabled.
ENABLED = ("O", "A")

_INTEGER = ("smallint", "integer", "bigint")
_TEXT = ("text", "character varying", "character")
_NUMERIC_RE = re.compile(r"^numeric(?:\((\d+),(\d+)\))?$")


@dataclass
class CaptureReport:
    status: str
    triggers_missing: list[str] = field(default_factory=list)  # "table:trigger"
    triggers_disabled: list[str] = field(default_factory=list)
    columns_missing: list[str] = field(default_factory=list)  # "table.column"
    columns_incompatible: list[str] = field(default_factory=list)
    new_source_columns: int = 0

    @property
    def ok(self) -> bool:
        return self.status == v.CAPTURE_VERIFIED

    def as_detail(self) -> dict:
        return {
            "triggers_missing": self.triggers_missing,
            "triggers_disabled": self.triggers_disabled,
            "columns_missing": self.columns_missing,
            "columns_incompatible": self.columns_incompatible,
            "new_source_columns": self.new_source_columns,
        }


def compatible(kind: str, type_text: str) -> bool:
    """Whether a source column type can be copied into the mirror kind without altering values."""
    t = type_text.strip().lower()
    base = re.sub(r"\(.*\)$", "", t).strip()
    if kind in (s.BIGINT, s.INT, s.SMALLINT):
        return base in _INTEGER
    if kind in (s.MONEY, s.DIM):
        if base in _INTEGER:
            return True
        match = _NUMERIC_RE.match(t)
        if not match:
            return False
        scale = int(match.group(2)) if match.group(2) is not None else None
        limit = 2 if kind == s.MONEY else 1
        # Unconstrained numeric could carry more decimals than the mirror keeps.
        return scale is not None and scale <= limit
    if kind in (s.TEXT, s.STRKEY):
        return base in _TEXT
    if kind == s.BOOL:
        return base == "boolean"
    if kind == s.TS:
        return base in ("timestamp with time zone", "timestamp without time zone", "date")
    if kind == s.JSON:
        return base in ("json", "jsonb")
    if kind == s.UUID:
        return base == "uuid"
    return False


def read_catalog(conn) -> tuple[dict, dict]:
    """(triggers {table: {name: tgenabled}}, columns {table: {column: type}}) of schema public."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT c.relname, t.tgname, t.tgenabled::text FROM pg_trigger t "
            "JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND NOT t.tgisinternal AND t.tgname = ANY(%s)",
            [[ROW_TRIGGER, TRUNCATE_TRIGGER]],
        )
        triggers: dict[str, dict[str, str]] = {}
        for table, name, enabled in cur.fetchall():
            triggers.setdefault(table, {})[name] = enabled
        cur.execute(
            "SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod) FROM pg_attribute a "
            "JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND a.attnum > 0 "
            "AND NOT a.attisdropped"
        )
        columns: dict[str, dict[str, str]] = {}
        for table, column, type_text in cur.fetchall():
            columns.setdefault(table, {})[column] = type_text
    return triggers, columns


def evaluate(
    channel: s.Channel, triggers: dict, columns: dict, *, capture_installed: bool
) -> CaptureReport:
    """Pure evaluation of the catalog against the mirror specification."""
    report = CaptureReport(status=v.CAPTURE_VERIFIED)
    for table in channel.tables:
        source_cols = columns.get(table.source, {})
        wanted = [("id", table.pk), *((c.source_name, c.kind) for c in table.columns)]
        for name, kind in wanted:
            if name not in source_cols:
                report.columns_missing.append(f"{table.source}.{name}")
            elif not compatible(kind, source_cols[name]):
                report.columns_incompatible.append(f"{table.source}.{name}")
        known = {n for n, _ in wanted} | set(table.excluded)
        report.new_source_columns += len(set(source_cols) - known)
        if capture_installed:
            present = triggers.get(table.source, {})
            for name in (ROW_TRIGGER, TRUNCATE_TRIGGER):
                if name not in present:
                    report.triggers_missing.append(f"{table.source}:{name}")
                elif present[name] not in ENABLED:
                    report.triggers_disabled.append(f"{table.source}:{name}")
    if report.columns_missing or report.columns_incompatible:
        report.status = "schema_incompatible"
    elif not capture_installed:
        report.status = "not_installed"
    elif report.triggers_missing or report.triggers_disabled:
        report.status = "triggers_missing"
    return report


def verify(conn, channel: s.Channel, *, capture_installed: bool) -> CaptureReport:
    triggers, columns = read_catalog(conn)
    return evaluate(channel, triggers, columns, capture_installed=capture_installed)
