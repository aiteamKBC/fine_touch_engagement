# ruff: noqa: S608 (identifiers are constants from apps.channel_mirror.spec)
"""Synthetic sales-channel database for the synchronisation integration suite.

Built inside an ISOLATED channel test database only (config.settings.test refuses shared
endpoints): the channel tables are created from apps.channel_mirror.spec, the same allow-list the
engine reads, and the change capture is installed with the very SQL proposed for production
(apps.channel_sync.capture_sql). The real channel schemas are checked separately, read-only, by
the schema verifier (integrity.verify), so every test here is deterministic and never depends on
production data.

Nothing in this module runs in the offline suite: it is imported by tests tagged
`integration` + `cloud`, which are BLOCKED until the isolated environment exists.
"""

from __future__ import annotations

import itertools
import uuid
from contextlib import contextmanager

import psycopg
from django.conf import settings
from psycopg import sql

from apps.channel_mirror import spec as s
from apps.channel_sync import capture_sql

TYPES = {
    s.BIGINT: "bigint",
    s.INT: "integer",
    s.SMALLINT: "smallint",
    s.TEXT: "text",
    s.STRKEY: "text",
    s.BOOL: "boolean",
    s.TS: "timestamptz",
    s.JSON: "jsonb",
    s.UUID: "uuid",
    s.MONEY: "numeric(14,2)",
    s.DIM: "numeric(8,1)",
}
PK_TYPES = {s.BIGINT: "bigint", s.UUID: "uuid", s.STRKEY: "text"}
_ids = itertools.count(1_000_001)


def channel(code: str) -> s.Channel:
    return next(ch for ch in s.CHANNELS if ch.code == code)


def owner_url(code: str) -> str:
    return settings.FTEC_CHANNEL_SNAPSHOT_URLS[code]


def reader_url(code: str) -> str:
    return settings.FTEC_CHANNEL_SYNC_URLS[code]


@contextmanager
def owner(code: str, *, autocommit: bool = True):
    conn = psycopg.connect(owner_url(code), autocommit=autocommit, connect_timeout=20)
    try:
        yield conn
    finally:
        conn.close()


def create_tables_sql(code: str) -> str:
    parts = []
    for table in channel(code).tables:
        cols = [f"id {PK_TYPES[table.pk]} PRIMARY KEY"]
        cols += [f'"{c.source_name}" {TYPES[c.kind]}' for c in table.columns]
        parts.append(f"CREATE TABLE public.{table.source} ({', '.join(cols)});")
    return "\n".join(parts)


def drop_all(code: str) -> None:
    """Remove the synthetic channel completely (tables, capture schema, reader role)."""
    with owner(code) as conn:
        conn.execute("DROP SCHEMA IF EXISTS crm_sync CASCADE")
        for table in channel(code).tables:
            conn.execute(f"DROP TABLE IF EXISTS public.{table.source} CASCADE")
        exists = conn.execute(
            "SELECT 1 FROM pg_roles WHERE rolname = %s", [capture_sql.ROLE]
        ).fetchone()
        if exists:
            conn.execute(f"DROP OWNED BY {capture_sql.ROLE}")
            conn.execute(f"DROP ROLE {capture_sql.ROLE}")


def create_tables(code: str) -> None:
    with owner(code) as conn:
        conn.execute(create_tables_sql(code))


def install_capture(code: str) -> None:
    """The proposed production SQL, unchanged, plus the reader password of the test URL."""
    password = psycopg.conninfo.conninfo_to_dict(reader_url(code)).get("password") or ""
    with owner(code) as conn:
        conn.execute(capture_sql.install_sql(code))
        conn.execute(
            sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                sql.Identifier(capture_sql.ROLE), sql.Literal(password)
            )
        )


def build(code: str, *, capture: bool = True) -> None:
    drop_all(code)
    create_tables(code)
    if capture:
        install_capture(code)


def next_id(table: s.Table):
    n = next(_ids)
    if table.pk == s.UUID:
        return uuid.uuid4()
    if table.pk == s.STRKEY:
        return f"it-{n}"
    return n


def insert(conn, code: str, table_name: str, **values):
    """Insert one source row; `values` use mirror column names. Returns the primary key."""
    table = s.table(code, table_name)
    names = {c.name: c.source_name for c in table.columns}
    row_id = values.pop("id", None) or next_id(table)
    columns = ["id", *(names[k] for k in values)]
    query = sql.SQL("INSERT INTO public.{} ({}) VALUES ({})").format(
        sql.Identifier(table.source),
        sql.SQL(", ").join(map(sql.Identifier, columns)),
        sql.SQL(", ").join(sql.Placeholder() * len(columns)),
    )
    conn.execute(query, [row_id, *(_adapt(v) for v in values.values())])
    return row_id


def update(conn, code: str, table_name: str, row_id, **values) -> None:
    table = s.table(code, table_name)
    names = {c.name: c.source_name for c in table.columns}
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = {}").format(sql.Identifier(names[k]), sql.Placeholder()) for k in values
    )
    conn.execute(
        sql.SQL("UPDATE public.{} SET {} WHERE id = %s").format(
            sql.Identifier(table.source), assignments
        ),
        [*(_adapt(v) for v in values.values()), row_id],
    )


def delete(conn, code: str, table_name: str, row_id) -> None:
    table = s.table(code, table_name)
    conn.execute(
        sql.SQL("DELETE FROM public.{} WHERE id = %s").format(sql.Identifier(table.source)),
        [row_id],
    )


def _adapt(value):
    if isinstance(value, (dict, list)):
        return psycopg.types.json.Jsonb(value)
    return value


def events(code: str) -> list[tuple]:
    with owner(code) as conn:
        return conn.execute(
            "SELECT txid::text::bigint, table_name, operation, row_pk, origin"
            " FROM crm_sync.change_event ORDER BY event_id"
        ).fetchall()


def simulate_retention_gap(code: str) -> None:
    """What the daily purge leaves after a long CRM outage: events gone, gap recorded."""
    with owner(code) as conn:
        conn.execute(
            "WITH gone AS (DELETE FROM crm_sync.change_event RETURNING txid)"
            " UPDATE crm_sync.retention_state"
            "    SET max_purged_txid = (SELECT max(txid) FROM gone), purged_at = now()"
        )


def source_order_totals(code: str) -> dict[tuple, tuple]:
    """(order status, payment status) → (orders, sum of totals), read from the channel."""
    status = "fulfillment_status" if code == "kent_wnl" else "status"
    table = s.table(code, "order").source
    with owner(code) as conn:
        rows = conn.execute(
            f"SELECT coalesce({status}, ''), coalesce(payment_status, ''), count(*), sum(total)"
            f" FROM public.{table} GROUP BY 1, 2"
        ).fetchall()
    return {(a, b): (n, total) for a, b, n, total in rows}
