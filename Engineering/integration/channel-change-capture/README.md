# Channel change capture: installation requirements (INSTALLED 2026-12-16 on both channels)

**Audience:** the Kent WNL and Kent Fine Touch development teams, and the project owner who authorises installation.
**Status:** proposed on 2026-12-15 under [T028](../../../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md) (Accepted) and [B040](../../../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md) decision D4. **Nothing has been installed on either channel database.** Installing it needs separate owner authorisation and the channel team's agreement.
**Update 2026-12-15 (Integrated CRM Implementation):** the CRM-side synchronisation engine that reads this change log is implemented, and the CRM mirrors were filled once by a read-only snapshot. The files were regenerated with one fix: an `UPDATE` that changes nothing is skipped by comparing `to_jsonb(NEW) = to_jsonb(OLD)` (a row comparison fails on column types without an equality operator, such as `json`, which would have broken the channel's own writes). **Still not installed on either channel database.**

## What it is
The central CRM keeps a local copy of each sales channel's catalogue and commerce data. To keep that copy current within seconds (D5) without changing how the websites work, each channel database records **which rows changed** in a small local table. The CRM reads that table with a read-only account.

| File | Channel | Tables captured |
|---|---|---|
| [kent-wnl.sql](./kent-wnl.sql) | Kent WNL | 17 |
| [kent-fine-touch.sql](./kent-fine-touch.sql) | Kent Fine Touch | 10 |

Both files are generated from the CRM's mirror specification (`backend/apps/channel_sync/capture_sql.py`, `backend/apps/channel_mirror/spec.py`) and checked by the CRM's offline tests. Do not edit them by hand; ask for a regenerated version.

## What gets installed (per channel database)
| Object | Purpose |
|---|---|
| Schema `crm_sync` (no PUBLIC access) | Keeps the objects separate from the application's tables. |
| Table `crm_sync.change_event` | One row per changed business row: table name, operation, **row key only** (no data, no personal values), transaction id, origin tag, time. |
| Table `crm_sync.retention_state` | Highest purged transaction id, so the CRM can tell when it must fully reconcile. |
| Functions `capture_row_change()`, `capture_truncate()` | Write one local row and send a `NOTIFY crm_sync` hint. **They never connect to another database or make network requests.** |
| Triggers `crm_sync_capture`, `crm_sync_capture_truncate` on each mirrored table | `AFTER INSERT OR UPDATE OR DELETE` (row) and `AFTER TRUNCATE` (statement). |
| Function `crm_sync.purge_events(interval)` | Retention clean-up, run daily by the channel (default: keep 14 days). |
| Role `crm_sync_reader` | Read-only login for the CRM: `SELECT` on `crm_sync` and **column-level `SELECT` on exactly the columns the CRM mirrors**; `default_transaction_read_only = on`. |

## Requirements for the channel teams
1. **Install through your own migrations** (recommended: a Django migration with `RunSQL` containing the file), so your schema history stays authoritative. Run on the direct (non-pooled) endpoint, in one transaction.
2. **Set the reader password out of band** (`ALTER ROLE crm_sync_reader PASSWORD …`) and give it to the owner through a secure channel. Never put it in Git.
3. **Allow a direct (non-pooled) connection** for the reader, so the CRM can `LISTEN` for wake-up hints. Without it the CRM falls back to polling every few seconds.
4. **Schedule `SELECT crm_sync.purge_events();` daily.**
5. **Tell the CRM team before** renaming or dropping a mirrored column or table (the reader's column grants will fail loudly otherwise). New columns are ignored until the CRM adds them.
6. **Kent Fine Touch only (E3):** the customer create/update API used by the CRM must run its database work with `SET LOCAL crm_sync.origin = 'crm:<command id>'`, using the command id the CRM sends as its idempotency key. This lets the CRM recognise its own changes and prevents synchronisation loops.
7. Optional but recommended: keep orders instead of hard-deleting them (E4), flag test records (E5), and share the full list of order and payment statuses (E5).

## Impact on the websites
- One small extra insert per changed row inside the same transaction; no locks on other tables; no external calls. A failure to write the event fails the business change (that is what makes the log durable), so install and test in a staging copy first.
- No change to application code is required, except the origin tag in the Kent Fine Touch customer API (item 6).

## Verification after installation (read-only)
```sql
SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'crm_sync_capture%';           -- 2 × tables
SELECT has_table_privilege('crm_sync_reader', 'crm_sync.change_event', 'INSERT'); -- f
SELECT operation, count(*) FROM crm_sync.change_event GROUP BY 1;                -- after some activity
```

## Removal
`DROP SCHEMA crm_sync CASCADE` removes the table, functions and triggers; then `DROP ROLE crm_sync_reader` (after revoking its grants). The websites keep working unchanged.

**Update 2026-12-16 (hardening):** `crm_sync.purge_events` refuses a retention below 3 days; both SQL files regenerated. The CRM now verifies before every cycle that both triggers exist and are enabled on every mirrored table (`pg_trigger`) and that the allow-listed columns are compatible (`pg_attribute`); a read-only check on 2026-12-16 found the current channel schemas compatible and, as expected, no triggers installed (Kent WNL 34 missing, Kent Fine Touch 20). Still **not installed**.

**Update 2026-12-16 (installed, owner prompt "Central CRM — Controlled Production Synchronization Implementation"; the owner confirmed the channel owners' authorisation for both databases the same day):**
- Installed on **Kent WNL** (17 tables, 34 triggers) and **Kent Fine Touch** (10 tables, 20 triggers) from these exact files (byte-compared before running), as the database owner on the direct endpoint, one transaction per channel with `lock_timeout = 3s`. Triggers, reader attributes and privileges were verified inside the transaction before COMMIT.
- Not installed through the channels' own migrations: **the channel teams should record the `crm_sync` schema and role in their schema documentation** so a future migration or restore does not drop them unnoticed.
- **Neon accepts only plaintext role passwords:** a client-side SCRAM verifier was refused by the Neon control plane at COMMIT (the whole first attempt rolled back; verified nothing remained). The reader password is random (256 bits), sent over TLS, stored only in the CRM's git-ignored `.env`, never printed.
- Verified in production: the CRM's per-cycle integrity check passes on both channels; trigger behaviour checked inside rolled-back transactions (no-op update → no event; update, delete and re-insert → one event each with the right key and origin; nothing persisted); the reader is refused every write, DDL, the purge function, every non-mirrored table and every non-allow-listed column (Kent WNL 23, Kent Fine Touch 10).
- **Still open for the channel teams:** schedule `SELECT crm_sync.purge_events();` daily (E9); Kent Fine Touch origin tag in the customer API (E3, two-way only). The reader uses the pooled endpoint, so the CRM polls (no `LISTEN`).
- Record: [production synchronisation checkpoint](../central-crm-production-sync-checkpoint.md).
