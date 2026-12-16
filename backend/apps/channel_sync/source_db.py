"""Read-only access to a sales-channel database (B040 / T028; AGENTS §5).

Every connection is opened with `default_transaction_read_only=on`, every transaction is declared
READ ONLY, and the session is verified to be read-only before the first business query. Nothing
in this module can write to a channel database.

Two purposes:
- `PURPOSE_SYNC` (recurring worker): only the dedicated reader URL (FTEC_<CHANNEL>_SYNC_URL). A
  connection whose role owns the channel tables is refused: owner credentials are never used for
  recurring synchronisation.
- `PURPOSE_SNAPSHOT_ONCE` (initial copy): the dedicated reader when configured; otherwise the
  existing connection, only when the caller passes the explicit one-time confirmation.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass

import psycopg
from django.conf import settings

from apps.core.errors import DomainError

PURPOSE_SYNC = "sync"
PURPOSE_SNAPSHOT_ONCE = "snapshot_once"


class SourceNotConfigured(DomainError):
    def __init__(self, code: str = "channel_source_not_configured"):
        super().__init__(code=code)


class SourceNotReadOnly(DomainError):
    def __init__(self):
        super().__init__(code="channel_source_not_read_only")


class OwnerCredentialsRefused(DomainError):
    def __init__(self):
        super().__init__(code="channel_owner_credentials_refused")


@dataclass(frozen=True)
class SourceSession:
    conn: psycopg.Connection
    horizon_xid: int  # pg_snapshot_xmin of this transaction's snapshot
    capture_installed: bool
    max_purged_xid: int | None
    uses_owner_role: bool


def _url(code: str, purpose: str, allow_owner_once: bool) -> str:
    reader = settings.FTEC_CHANNEL_SYNC_URLS.get(code, "")
    if reader:
        return reader
    if purpose == PURPOSE_SNAPSHOT_ONCE and allow_owner_once:
        url = settings.FTEC_CHANNEL_SNAPSHOT_URLS.get(code, "")
        if url:
            return url
    raise SourceNotConfigured()


@contextmanager
def open_snapshot(code: str, *, purpose: str = PURPOSE_SYNC, allow_owner_once: bool = False):
    """One REPEATABLE READ, READ ONLY transaction on the channel database: every read inside it
    sees the same consistent snapshot. Yields a `SourceSession`; always rolled back."""
    url = _url(code, purpose, allow_owner_once)
    conn = psycopg.connect(
        url,
        options="-c default_transaction_read_only=on",  # the Neon pooler accepts only this
        connect_timeout=20,
        application_name="ftec-crm-sync",
    )
    try:
        conn.read_only = True
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        with conn.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout = '120s'")
            cur.execute(
                "SELECT current_setting('transaction_read_only'),"
                " pg_snapshot_xmin(pg_current_snapshot())::text::bigint,"
                " to_regclass('crm_sync.change_event') IS NOT NULL,"
                " EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = 'public'"
                "         AND tableowner = current_user)"
            )
            read_only, horizon, installed, owner = cur.fetchone()
            if read_only != "on":
                raise SourceNotReadOnly()
            if purpose == PURPOSE_SYNC and owner:
                raise OwnerCredentialsRefused()
            max_purged = None
            if installed:
                cur.execute(
                    "SELECT max_purged_txid::text::bigint FROM crm_sync.retention_state LIMIT 1"
                )
                row = cur.fetchone()
                max_purged = row[0] if row else None
        yield SourceSession(conn, horizon, installed, max_purged, owner)
    finally:
        try:
            conn.rollback()
        finally:
            conn.close()
