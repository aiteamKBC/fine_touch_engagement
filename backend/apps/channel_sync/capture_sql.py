"""PROPOSED installation SQL for change capture on a sales-channel database (B040 / T028 rev.
2026-12-15, D4). Generates text only: nothing here connects to any database.

The output is committed as Engineering/integration/channel-change-capture/<channel>.sql.
Installing it on a channel database needs separate owner authorisation and the channel team (it
creates a schema, triggers, functions and a role there). Installed on both channels on 2026-12-16
from those files, byte-for-byte (owner prompt "Central CRM — Controlled Production
Synchronization Implementation"). The generated header text is kept unchanged so the files stay
identical to what was installed.

What it installs on the channel database:
- schema `crm_sync` with `change_event` (durable change log, written in the same transaction as
  the business change, so a committed change always has its event and a rolled-back change never
  does) and `retention_state` (the highest transaction id purged, for gap detection);
- `crm_sync.capture_row_change()` / `capture_truncate()` trigger functions: they write one local
  row and send a NOTIFY wake-up hint. They never connect to another database or the network;
- AFTER INSERT/UPDATE/DELETE row triggers and AFTER TRUNCATE statement triggers on every table
  the CRM mirrors (apps.channel_mirror.spec);
- `crm_sync.purge_events(interval)` for the channel's daily retention job;
- role `crm_sync_reader` (read-only, column-level SELECT on exactly the mirrored columns, so the
  database itself enforces the allow-list; the password is set out of band, never in Git).
"""

from apps.channel_mirror import spec as s

ROLE = "crm_sync_reader"
RETENTION_DEFAULT = "14 days"

_HEADER = """\
-- =============================================================================================
-- Central CRM change capture for the {name} database ({code})
-- Status: PROPOSED, NOT APPLIED. Generated from apps.channel_mirror.spec by
-- apps.channel_sync.capture_sql (B040 / T028 rev. 2026-12-15, decision D4). Installing it needs
-- separate owner authorisation and the {name} team. Do not edit by hand: regenerate.
--
-- Run as the database owner on the direct (non-pooled) endpoint, in one transaction.
-- The triggers write only to the local table crm_sync.change_event and send a NOTIFY hint;
-- they never connect to another database or make network requests.
-- Set the reader password out of band (ALTER ROLE {role} PASSWORD ...); never commit it.
-- =============================================================================================
BEGIN;

CREATE SCHEMA crm_sync;
REVOKE ALL ON SCHEMA crm_sync FROM PUBLIC;
COMMENT ON SCHEMA crm_sync IS 'Change log read by the Fine Touch central CRM (read-only consumer).';

CREATE TABLE crm_sync.change_event (
  event_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  txid        xid8 NOT NULL DEFAULT pg_current_xact_id(),
  table_name  text NOT NULL,
  operation   text NOT NULL CHECK (operation IN ('insert', 'update', 'delete', 'truncate')),
  row_pk      text,
  origin      text NOT NULL DEFAULT '',
  captured_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((operation = 'truncate') = (row_pk IS NULL))
);
CREATE INDEX change_event_txid_idx ON crm_sync.change_event (txid);
CREATE INDEX change_event_captured_idx ON crm_sync.change_event (captured_at);

CREATE TABLE crm_sync.retention_state (
  id              boolean PRIMARY KEY DEFAULT true CHECK (id),
  max_purged_txid xid8,
  purged_at       timestamptz
);
INSERT INTO crm_sync.retention_state (id) VALUES (true);

-- Row changes: the key of the changed row (old key on DELETE; both keys if an UPDATE changes it).
-- `origin` is set by an application that applies a CRM command (SET LOCAL crm_sync.origin =
-- 'crm:<command id>'), so the CRM recognises its own changes (loop prevention).
CREATE FUNCTION crm_sync.capture_row_change()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  v_origin text := coalesce(current_setting('crm_sync.origin', true), '');
  v_new_pk text;
  v_old_pk text;
BEGIN
  -- jsonb comparison works for every column type (a row comparison fails on types without an
  -- equality operator, such as json, which would break the channel's own writes).
  IF TG_OP = 'UPDATE' AND to_jsonb(NEW) = to_jsonb(OLD) THEN
    RETURN NULL;
  END IF;
  IF TG_OP <> 'INSERT' THEN
    v_old_pk := to_jsonb(OLD) ->> TG_ARGV[0];
  END IF;
  IF TG_OP <> 'DELETE' THEN
    v_new_pk := to_jsonb(NEW) ->> TG_ARGV[0];
  END IF;
  IF TG_OP = 'UPDATE' AND v_old_pk IS DISTINCT FROM v_new_pk THEN
    INSERT INTO crm_sync.change_event (table_name, operation, row_pk, origin)
    VALUES (TG_TABLE_NAME, 'delete', v_old_pk, v_origin);
  END IF;
  INSERT INTO crm_sync.change_event (table_name, operation, row_pk, origin)
  VALUES (TG_TABLE_NAME, lower(TG_OP), coalesce(v_new_pk, v_old_pk), v_origin);
  PERFORM pg_notify('crm_sync', TG_TABLE_NAME);  -- wake-up hint only, delivered at commit
  RETURN NULL;
END
$$;

CREATE FUNCTION crm_sync.capture_truncate()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO crm_sync.change_event (table_name, operation, row_pk, origin)
  VALUES (TG_TABLE_NAME, 'truncate', NULL, coalesce(current_setting('crm_sync.origin', true), ''));
  PERFORM pg_notify('crm_sync', TG_TABLE_NAME);
  RETURN NULL;
END
$$;

-- Daily retention job of the channel (e.g. SELECT crm_sync.purge_events('{retention}')).
-- Records the highest purged transaction id: if the CRM was offline longer than the retention,
-- it detects the gap and runs a full reconciliation instead of trusting the log.
CREATE FUNCTION crm_sync.purge_events(p_keep interval DEFAULT '{retention}')
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  v_max xid8;
  v_count bigint;
BEGIN
  -- Never shorter than 3 days: a short retention would turn an ordinary CRM outage into a
  -- retention gap (full reconciliation instead of the change log).
  IF p_keep IS NULL OR p_keep < interval '3 days' THEN
    RAISE EXCEPTION 'crm_sync retention must be at least 3 days';
  END IF;
  WITH gone AS (
    DELETE FROM crm_sync.change_event WHERE captured_at < now() - p_keep RETURNING txid)
  SELECT max(txid), count(*) INTO v_max, v_count FROM gone;
  IF v_count > 0 THEN
    UPDATE crm_sync.retention_state
       SET max_purged_txid = greatest(coalesce(max_purged_txid, v_max), v_max), purged_at = now();
  END IF;
  RETURN v_count;
END
$$;

REVOKE ALL ON FUNCTION crm_sync.capture_row_change() FROM PUBLIC;
REVOKE ALL ON FUNCTION crm_sync.capture_truncate() FROM PUBLIC;
REVOKE ALL ON FUNCTION crm_sync.purge_events(interval) FROM PUBLIC;
"""

_FOOTER = """\
-- Read-only consumer role for the central CRM (column-level SELECT = the CRM allow-list).
CREATE ROLE {role} LOGIN NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION;
ALTER ROLE {role} SET default_transaction_read_only = on;
ALTER ROLE {role} SET statement_timeout = '60s';
GRANT CONNECT ON DATABASE neondb TO {role};
GRANT USAGE ON SCHEMA crm_sync, public TO {role};
GRANT SELECT ON crm_sync.change_event, crm_sync.retention_state TO {role};
{grants}

COMMIT;

-- Verification after installation (read-only):
-- SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'crm_sync_capture%'; -- {trigger_count}
-- SELECT has_table_privilege('{role}', 'crm_sync.change_event', 'INSERT');  -- f
"""


def _trigger_sql(table: s.Table) -> str:
    rel = f"public.{table.source}"
    return (
        f"CREATE TRIGGER crm_sync_capture AFTER INSERT OR UPDATE OR DELETE ON {rel}\n"
        f"  FOR EACH ROW EXECUTE FUNCTION crm_sync.capture_row_change('id');\n"
        f"CREATE TRIGGER crm_sync_capture_truncate AFTER TRUNCATE ON {rel}\n"
        f"  FOR EACH STATEMENT EXECUTE FUNCTION crm_sync.capture_truncate();"
    )


def _grant_sql(table: s.Table) -> str:
    columns = ["id", *(c.source_name for c in table.columns)]
    quoted = ", ".join(f'"{c}"' for c in columns)  # some names are SQL keywords (order, type…)
    return f"GRANT SELECT ({quoted}) ON public.{table.source} TO {ROLE};"


def install_sql(channel_code: str) -> str:
    channel = next(ch for ch in s.CHANNELS if ch.code == channel_code)
    name = {"kent_wnl": "Kent WNL", "kent_fine_touch": "Kent Fine Touch"}[channel.code]
    parts = [
        _HEADER.format(name=name, code=channel.code, role=ROLE, retention=RETENTION_DEFAULT),
        "-- Capture triggers on every mirrored table.",
        *(_trigger_sql(t) for t in channel.tables),
        "",
        _FOOTER.format(
            role=ROLE,
            grants="\n".join(_grant_sql(t) for t in channel.tables),
            trigger_count=2 * len(channel.tables),
        ),
    ]
    return "\n".join(parts)
