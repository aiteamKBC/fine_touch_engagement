# Central CRM — multi-channel synchronisation architecture

Governing: [B040](../../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md) (**Approved** 2026-12-15), [T028](../../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md) (**Accepted** 2026-12-15), [B039](../../BRDs/B039-central-crm-database-and-historical-customer-and-sales-import.md) §4a, [T027](../../TDR/T027-central-crm-historical-import-and-synchronisation-architecture.md) §7.5.
Created 2026-12-15; rewritten after the Phase 2 investigation ([source-databases.md](./source-databases.md)); revised for the multi-channel alignment; **revised 2026-12-15 for the owner's Phase 3 decisions (D4 trigger-based change capture, D5 near-real-time)**. Data model: [schema/central-crm-master-model.md](../schema/central-crm-master-model.md). Channel installation package: [channel-change-capture/](./channel-change-capture/README.md).

> **Implementation state (2026-12-15, Integrated CRM Implementation).** Implemented on the CRM side: schema `sync`, both mirror schemas and the `unified` views (M1–M6, M9–M10); the synchronisation engine `apps.channel_sync` (read-only source sessions, snapshot, reconcile, incremental consume with transaction-id windows, cursor, retention-gap and TRUNCATE handling, mass-tombstone guard, D3 identity resolution, D11 product-link suggestions, transactional outbox, Celery tasks and beat entries, the `channel_sync` command); the business API and screens with the Global Channel Selector. **Executed once:** the authorised initial snapshot through the existing connections in enforced read-only transactions (Kent Fine Touch 2,739 rows, Kent WNL 1,701; integrity re-verified, re-run changed nothing). **Not installed or started:** change capture on either channel database (proposed SQL only), the reader roles (E1), recurring synchronisation (both sources `not_installed`, disabled, no cursor), outbound delivery (no channel API, E3; 0 commands). Status record: [central-crm-integrated-implementation-checkpoint.md](./central-crm-integrated-implementation-checkpoint.md).

> **Production state (2026-12-16, owner prompt "Central CRM — Controlled Production Synchronization Implementation").** M12 applied; change capture and the `crm_sync_reader` role installed on both channel databases; starting positions set by a full reconciliation through the reader (Kent WNL 0 differences, Kent Fine Touch 1 recorded as `catch_up`); both channels `live`, capture `verified`, enabled. **No continuous worker** (cloud Redis and a Linux Celery host missing, T010): consumption runs only when an operator starts it. Inbound and two-way readiness: see the [production synchronisation checkpoint](./central-crm-production-sync-checkpoint.md).

> **Hardening (2026-12-16, owner prompt "Synchronization and Data Quality Hardening").** Implemented in code after the read-only pre-activation audit; migration `channel_sync.0002_hardening` prepared, then **applied 2026-12-16** (owner prompt "Central CRM — Controlled Production Synchronization Implementation"; [checkpoint](./central-crm-production-sync-checkpoint.md)). Changes to the algorithms below:
> - **One writer per channel:** every operation takes a per-channel advisory lock in the CRM transaction *before* opening its channel snapshot, so a reconciliation can never apply a snapshot older than what was already applied; the cursor is only ever raised; a busy channel is skipped (not a failure); beat entries expire.
> - **Bounded windows** of at most 1,000 channel transactions (the cursor advances per batch).
> - **Integrity before every cycle:** both capture triggers enabled on every mirrored table and every allow-listed column present with a compatible type (`apps.channel_sync.integrity`, catalog reads only); otherwise the channel pauses at once.
> - **Failures:** counted per channel, back-off 10 s → 5 min, paused after 5 consecutive failures (immediately for integrity, mass-tombstone or owner-credential errors); `channel_sync resume` is an explicit, audited operator action.
> - **No silent repair:** a full comparison first processes the captured events of its window, then records every remaining difference in `sync.discrepancy` (kind, cause `unexplained` / `catch_up` / `retention_gap`, field names) before applying the source; a live table with unexplained differences stays `drift` until a clean comparison.
> - **Value history** of orders, order lines and payments; **per-table evidence** and **latency** (p50/p95/max) per run.
> - **Linked identities (§2 conflict rule):** keyed hashes of name, phone and e-mail are kept per link; a later channel change opens a `sync.conflict` per field and value and is **never applied automatically** (stricter than the earlier text, which allowed adding a new channel phone/e-mail automatically). A deleted channel customer account is unlinked (the CRM customer stays) and recorded.
> - **Quotation → opportunity:** idempotent service, one opportunity per request; it runs only when a person names the owner (no assignment rule exists); synchronisation never creates opportunities.
> - **Retention:** `crm_sync.purge_events` refuses a retention below 3 days (prepared SQL regenerated).
> - **Monitoring:** System status → synchronisation panel ([API_CONTRACTS.md §7](../API_CONTRACTS.md)).
> Record: [hardening checkpoint](./central-crm-sync-hardening-checkpoint.md).

## 0. Owner direction and decisions (2026-12-15)
- **Two permanent sales channels:** **Kent WNL** (3D storefront, `FTEC_ECOMMERCE_DATABASE_URL`) and **Kent Fine Touch** (2D storefront, `FTEC_PRODUCTS_DATABASE_URL`).
- **One central CRM** with a Global Channel Selector; historical sales in consolidated reporting and filterable (D14).
- **D2:** customer creation and approved contact updates from the CRM; selective two-way synchronisation where supported.
- **D3:** automatic link only on a valid, unique normalised phone with no conflicting evidence; otherwise review.
- **D4:** database **triggers with a durable change log** are the primary mechanism (not fingerprint polling). Triggers never connect to remote databases or make network requests.
- **D5:** **near-real-time** (target: seconds) plus periodic reconciliation.
- **D6/D7/D12:** unified statuses with originals kept; confirmed test records excluded from reporting; order values, confirmed sales, collected payments, refunds and returns kept separate.

## 1. Evidence that shapes the design (verified read-only, 2026-12-15)
| Fact | Consequence |
|---|---|
| Neither channel database has triggers or functions; both are Django apps owning their schemas | Capture objects are installed by the channel teams (or with their agreement) after owner authorisation; proposed SQL is ready. |
| `wal_level=replica`, no publications, pooled endpoints | Logical replication unavailable without project changes; not needed. |
| 4 tables per channel lack `updated_at`; Kent WNL deletes orders physically; Kent Fine Touch hard-deleted 2 customers | Row triggers capture deletes and tables without timestamps; reconciliation by hash catches anything else. |
| ≈4,440 rows in the mirrored tables | Full reconciliation is cheap; one local event insert per changed row is negligible. |
| PostgreSQL 18 (`xid8`, `pg_current_xact_id()`, `pg_snapshot_xmin`) on all three databases | Events carry 64-bit transaction ids; the worker reads closed transaction windows (§5.2). |
| Kent WNL has **no customer entity**; Kent Fine Touch has **password accounts** | No outbound target on Kent WNL; Kent Fine Touch outbound only through a team API, never with passwords. |

## 2. Ownership and direction matrix
Legend: **→CRM** inbound mirror · **CRM→** outbound command · **CRM only** · **never**.

| Entity / field group | Authoritative | Kent WNL | Kent Fine Touch | Conflict rule |
|---|---|---|---|---|
| Customer identity in the CRM (create, edit, merge, lifecycle, type, notes, review decisions) | **CRM** | CRM only | CRM only | CRM wins; channels never overwrite it |
| Channel customer account: name, phone, email | Channel (self-service) and CRM (approved updates, D2) | n/a (no accounts) | →CRM; **CRM→ approved contact updates** | New channel phone/email → added to the CRM customer if D3 allows, else review. A channel name change on a linked customer never overwrites the CRM name: `sync.conflict`. A CRM update is sent with the base row hash; a channel change since then → rejected → `sync.conflict` |
| CRM-created customer → channel account | CRM (D2) | not possible (E6) | **CRM→ create/invitation, no password** | Idempotent on the command UUID |
| Credentials, verification, Google sign-in, login counters | Channel | never | never | — |
| Marketing consent | Channel | — | →CRM (read-only) | Source wins; use per B016/B025 |
| Channel addresses, guest contacts on orders/quotes/reviews/messages | Channel | →CRM (mirror) | →CRM (mirror) | Source wins |
| Orders, items, payments, payment attempts, fulfilment, order events | Channel | →CRM | →CRM | Source wins; never edited in the CRM |
| Quote requests | Channel (request) / CRM (opportunity) | →CRM → lead/opportunity (one per request) | n/a | Separate records |
| Catalogue: products, variants, sets, components, collections, finishes, categories, tags, specifications, prices, availability, media | Channel application | →CRM | →CRM | Source wins; never edited in the CRM |
| Master products, product links, status map, test-record marks | **CRM** | CRM only | CRM only | Staff-confirmed only |
| Historical customers, sales, held rows | **CRM** (B039) | CRM only | CRM only | — |
| Calls, callbacks, opportunities, follow-ups, QA, employees | **CRM** | CRM only | CRM only | — |

## 3. Capture mechanisms
| Mechanism | Assessment | Verdict |
|---|---|---|
| **Trigger-written durable change log on the channel** (`crm_sync.change_event`, same transaction as the change), read by the CRM worker | A committed change always has its event; a rolled-back change never does; captures deletes and tables without timestamps; seconds of latency; survives CRM downtime (events wait in the log). Needs installation on each channel and a retention purge. | **Primary (owner D4).** |
| `NOTIFY` from the same trigger | Delivered only at commit; lost while nobody listens. | **Wake-up hint only**; correctness never depends on it (fallback poll). |
| Periodic hash reconciliation (full row-hash comparison per table) | Catches anything a log cannot (manual restores, truncates, retention gaps, bugs). | **Additional integrity mechanism** (nightly and on demand). |
| Fingerprint/hash polling as the main mechanism | Earlier proposal; minutes of latency, wakes compute per poll. | Replaced by D4 (kept as reconciliation). |
| Triggers that push into the CRM (`dblink`, HTTP) | Network call inside a channel transaction; couples checkout to CRM availability. | **Rejected** (forbidden by D4). |
| Logical replication / decoding slots | Project-level changes, replication roles, WAL retention risk. | Rejected. |
| External CDC / ETL platform | New infrastructure and dependency. | Rejected. |
| Channel API / webhooks | Needs the teams. | **Outbound path** (§6). |

## 4. Architecture
```mermaid
flowchart LR
  subgraph WNL["Kent WNL DB (channel team)"]
    WT[(orders, quotes, reviews,<br/>catalogue, sets, finishes, 3D refs)]
    WL[["crm_sync.change_event 🟡 proposed<br/>(row triggers, same transaction)"]]
    WT -- "AFTER INSERT/UPDATE/DELETE/TRUNCATE" --> WL
  end
  subgraph KFT["Kent Fine Touch DB (channel team)"]
    KT[(customers, addresses, orders, payments,<br/>catalogue, variants, inventory)]
    KL[["crm_sync.change_event 🟡 proposed"]]
    KT -- "triggers" --> KL
    API{{"customer create/update API (E3)<br/>tags origin = crm:&lt;command id&gt;"}}
  end
  subgraph CRMDB["Central CRM DB (Neon) — implemented 🟢"]
    SRC[(sync.source: cursor_xid, state)]
    EVT[(sync.inbound_event: idempotent inbox)]
    MIR[(src_kent_wnl.* / src_kent_fine_touch.*)]
    CRM[(crm.customer, external_reference,<br/>identity_review, master_product, links)]
    OUT[(sync.outbound_command: outbox)]
    UNI[[unified.* views: channel_code on every row]]
  end
  W{{"CRM sync worker 🟡 not built<br/>(server, one adapter per channel)"}}
  WL -- "LISTEN hint + read window [cursor, xmin)" --> W
  KL -- "read-only crm_sync_reader" --> W
  WT -- "re-read current rows by key" --> W
  KT -- "re-read current rows by key" --> W
  W -- "one CRM transaction per batch" --> EVT
  W --> MIR
  W --> CRM
  W --> SRC
  CRM -- "staff action (same tx)" --> OUT
  OUT -- "idempotency key + base hash" --> W
  W -- "HTTPS" --> API
  API --> KT
  MIR --> UNI
  CRM --> UNI
```
A new channel needs: one `crm.source_system` row, its mirror spec (generates the mirror migration, the capture SQL and the reader grants), and one adapter. Engine, resolver, views pattern and selector are unchanged.

## 5. Algorithms
### 5.1 Channel side (proposed installation; [channel-change-capture](./channel-change-capture/README.md))
- `crm_sync.change_event(event_id identity, txid xid8 DEFAULT pg_current_xact_id(), table_name, operation, row_pk, origin, captured_at)`.
- Row trigger `AFTER INSERT OR UPDATE OR DELETE` on every mirrored table: one row per change with the key only (no data, no personal values); no-op updates skipped; a key change records `delete` (old key) + `update` (new key); `origin` from `current_setting('crm_sync.origin', true)`.
- Statement trigger `AFTER TRUNCATE`: one `truncate` row → full reconciliation of that table.
- `pg_notify('crm_sync', table)` as a hint. Nothing else: no remote connection, no network.
- `crm_sync.purge_events(interval)` run daily by the channel (default retention 14 days) records `retention_state.max_purged_txid`.
- Verified on 2026-12-15 by compiling the functions and exercising the triggers on a temporary table inside a rolled-back transaction on the CRM database (insert, no-op update, origin tag, key change, delete, truncate).

### 5.2 Incremental cycle (near real time, per channel)
1. Wake on `NOTIFY crm_sync` (direct connection) or after a short fallback interval (target 2–5 s).
2. On the channel, `REPEATABLE READ READ ONLY`: `h := pg_snapshot_xmin(pg_current_snapshot())`; read events with `txid >= cursor AND txid < h` ordered by `event_id`. Every transaction below `h` has finished, so the window is final: no committed event can appear in it later (this avoids the sequence-gap problem of id-based cursors).
3. Deduplicate keys per table; in the **same snapshot** re-read the current allow-listed columns for those keys. A missing row = deleted.
4. On the CRM, **one transaction**: insert events into `sync.inbound_event` (`ON CONFLICT (source, source_event_id, source_xid) DO NOTHING` once `channel_sync.0003` is applied; prepared 2026-12-18); upsert mirror rows whose canonical hash changed (`sync_row_hash`, `sync_source_xid`), tombstone missing rows (`sync_deleted_at`); identity resolution (D3) and identity reviews; quote request → opportunity (`channel_reference` unique); product-link suggestions (non-blocking); confirm outbound commands whose `origin` matches; mark events applied; `sync.source.cursor_xid := h`; `sync.run` counts. Commit.
5. Failure anywhere → rollback; the cursor did not move, so the same window is retried (idempotent). Repeated failure → `state='paused'` with a reason on System status.

Long-running channel transactions hold `h` back: delay, never loss. Ordering between events is irrelevant because step 3 always applies the current state.

### 5.3 Initial snapshot (no missed concurrent changes)
1. Capture installed first (events accumulate from that moment).
2. One `REPEATABLE READ READ ONLY` transaction on the channel: `h0 := pg_snapshot_xmin(pg_current_snapshot())`, copy every allow-listed table.
3. CRM transaction: load mirrors, `snapshot_xmin = cursor_xid = h0`, `snapshot_completed_at`, `state='live'` (the database refuses `live` without a cursor and completed snapshot).
4. Incremental cycles start at `h0`. Changes committed by transactions `< h0` are in the snapshot; transactions `≥ h0` (including those running during the copy) are in the log. Overlaps are harmless (step 5.2.3 re-reads current rows).
5. Before the first live load a **dry run** (writes nothing) reports identity-resolution and review counts and product-link suggestions to the owner.

### 5.4 Reconciliation and recovery
| Situation | Handling |
|---|---|
| CRM or worker down for a while | Events wait in the channel log; the next cycle resumes from `cursor_xid`. |
| Down longer than the channel's retention | `retention_state.max_purged_txid ≥ cursor_xid` → automatic full reconciliation, then a new cursor (as in 5.3). |
| `truncate` event, restore at the source, suspected drift | Full reconciliation of the table(s). |
| Nightly | Row-hash comparison of every table (counts and hashes stored in `sync.table_state`, shown on System status). |
| Crash between steps | Single CRM transaction per batch; `inbound_event` uniqueness; nothing half-applied. |

### 5.5 Conflicts, idempotency and loop prevention
- **Idempotency:** `sync.inbound_event (source, source_event_id, source_xid)` unique (`channel_sync.0003`, prepared 2026-12-18; before: `(source, source_event_id)`, which would drop an event id reused after a channel log reset); mirror upserts keyed by source PK and skipped when the hash is unchanged; opportunities unique per channel record; outbound command UUID sent as the idempotency key.
- **Conflicts:** §2 rules; `sync.conflict` holds field names and value hashes only; resolution by a Super Admin.
- **Loop prevention:** (1) inbound processing never creates outbound commands, only staff actions do; (2) the channel API applying a CRM command tags its transaction `crm_sync.origin = 'crm:<command id>'`, so the resulting events confirm that command and are not treated as new channel edits; (3) the mirror records the result like any other change, so the CRM view stays exact.

| Concern | Handling |
|---|---|
| INSERT / UPDATE / DELETE | Row events; deletes → tombstones; reappearing keys clear the tombstone. |
| Deletions | A deleted channel customer unlinks the reference but never deletes the CRM customer; a deleted order shows "removed at source" and leaves reporting; order lines keep their values. |
| Product matching | Runs after the merge, writes suggestions only; never blocks a cycle. |
| Neon compute cost | Near-real-time keeps both channel computes and the CRM compute active while the worker runs (D5 accepted; B017). |

## 6. Outbound path (CRM → channel, D2)
| Channel | Customer create | Contact update | Prerequisite |
|---|---|---|---|
| Kent WNL | **Not possible today**: no customer entity. CRM customers are recognised when they order or request a quote. | Not possible | Accounts on Kent WNL (E6). |
| Kent Fine Touch | Account creation as an **invitation** (the CRM never sets a password) | Approved contact fields (name, phone, email) | Team API (E3). |

The staff action writes `sync.outbound_command` in the same CRM transaction (transactional outbox). **Implemented 2026-12-18** (owner prompt "Final Remediation and Deployment Readiness"): Customer 360 → Contacts → "Website accounts" (`apps/business/channel_accounts.py`, API_CONTRACTS §6.6): request a Kent Fine Touch account invitation, send the changed contact fields of a linked account, cancel an undelivered request; Kent WNL refuses (no accounts). Requests stay `pending` until E3 exists and synchronisation is enabled; nothing is pretended. The worker calls the channel API with the command UUID (idempotency key) and the base row hash (optimistic concurrency); a mismatch → `sync.conflict`. The CRM **never writes into channel tables**. CRM customer creation itself needs none of this.

## 7. Work split
**Within the CRM**
1. ✅ Database foundation (M1–M6, 2026-12-15): registry, identity review, master catalogue, status map, test records, sync state, mirrors, unified views.
2. ✅ Synchronisation engine (adapters, windowed reader, applier, identity resolver, quote → opportunity, product-link suggester) with offline tests (2026-12-15). *Running it continuously needs Redis and a Linux worker host (T010) and the channel reader roles (E1).*
3. ✅ Channel-aware selectors/APIs and screens with the Global Channel Selector (2026-12-15). System status sync panel: not built.
4. ✅ Outbound outbox and delivery loop (dormant until E3: commands stay pending without consuming attempts).
5. M7: CRM roles and grants — deferred 2026-12-15 with reasons ([database.md §27](../database.md#27-database-access-and-least-privilege)).

**Requires the channel teams (external dependencies)**
| # | Kent WNL | Kent Fine Touch |
|---|---|---|
| E1 | Read-only `crm_sync_reader` (column grants = allow-list; in the installation SQL); direct endpoint access for `LISTEN` | same |
| E2 | Media base URL for relative paths; Supabase URL format when 3D assets move | Confirm Shopify CDN continuity (R4) |
| E3 | — | Customer create/invitation and contact-update API; must set `crm_sync.origin` |
| E4 | Recommended: keep orders (soft delete); deletions are captured once E7 is installed | Confirm customer deletion policy |
| E5 | Test-record flag (D7); full status vocabularies (D6) | same |
| E6 | Optional: customer accounts | — |
| **E7** | **Install change capture** ([kent-wnl.sql](./channel-change-capture/kent-wnl.sql)) in the team's migrations | **Install** ([kent-fine-touch.sql](./channel-change-capture/kent-fine-touch.sql)) |
| E8 | Adopt the Fine Touch product code when defined (D15) | same |
| E9 | Daily `crm_sync.purge_events()` job | same |

## 8. Security and permissions
| Item | Design |
|---|---|
| **Finding** | Both channel `.env` URLs use the database **owner role** (`neondb_owner`: CREATEROLE, REPLICATION, BYPASSRLS). Used only read-only so far. Must not be used by synchronisation; replace with `crm_sync_reader` (E1) and rotate. |
| Channel reader | `crm_sync_reader`: `LOGIN`, `default_transaction_read_only = on`, `statement_timeout`, `SELECT` on `crm_sync.*` and **column-level `SELECT` on exactly the mirrored columns** (no passwords, tokens, secrets, staff notes). No DML, DDL, replication or RLS bypass. Password set out of band. |
| Capture functions | `SECURITY DEFINER`, `search_path = pg_catalog, pg_temp`, EXECUTE revoked from PUBLIC; write only `crm_sync.change_event`. |
| Outbound credential | Kent Fine Touch API token scoped to customer create/update; server secret store; never in Git. |
| CRM side | New schemas grant nothing to PUBLIC (verified). M7 (proposed): sync role with DML on `sync` and `src_*` and EXECUTE on `crm` operations; application `SELECT` on `unified`. Deferred 2026-12-15 (no consumer yet); until then the CRM uses its existing account. |
| Data minimisation (D9) | Mirror allow-list; views expose CRM keys, not channel contact data; retention of mirrored personal data per B025 (open). |
| Application access (D13) | Comprehensive views Super Admin only; the channel selector narrows, never widens, role scope. |

## 9. Authorised versus not authorised (2026-12-15)
| Capability | State |
|---|---|
| CRM database migrations M1–M6 | **Implemented** (owner prompt "Phase 3 — Central CRM Database Implementation") |
| Change capture, roles or any change on a channel database | **Not authorised**; proposed SQL ready (E1, E7, E9) |
| Synchronisation engine; one-time initial snapshot through the existing connections (read-only) | **Implemented / executed** 2026-12-15 (owner prompt "Integrated CRM Implementation") |
| Recurring synchronisation with owner credentials | **Refused by the code** (`OwnerCredentialsRefused`); needs the reader roles (E1) |
| Outbound delivery | Not authorised; needs E3. Staff requests are queued (2026-12-18) and stay pending |
| CRM roles and grants (M7) | Authorised "where safe"; **deferred** (no consumer yet) |

## 10. Implementation sequence (each step needs separate approval)
1. ✅ CRM database foundation (M1–M6).
2. Replace channel owner credentials: `crm_sync_reader` per channel (E1) and installation of change capture (E7, E9) by or with the channel teams.
3. ✅ Synchronisation engine with offline tests (server deployment, T010, still open).
4. ✅ Initial snapshot per channel (§5.3) executed 2026-12-15; Super Admin identity review available (6 open reviews).
5. Near-real-time incremental cycles and nightly reconciliation; System status.
6. ✅ Channel-aware selectors/APIs and the Global Channel Selector.
7. ✅ Product linking workflow (6 suggestions awaiting staff confirmation).
8. Outbound customer creation/updates to Kent Fine Touch (E3).
9. CRM business modules and interface under their own BRDs/TDRs.

## 10a. Operating the engine (`manage.py channel_sync`)
| Action | Effect |
|---|---|
| `status` | Source state, cursors, last runs and table reconciliation (no channel connection). |
| `snapshot --channel C` | Full read of one channel in one REPEATABLE READ, READ ONLY transaction; upserts changed rows into the mirror (unchanged rows untouched), tombstones missing rows (refused when most rows vanish unless `--allow-mass-tombstone`), records per-table fingerprints. Uses the reader URL; `--one-time-existing-connection --confirm` uses the owner connection once (authorised 2026-12-15 only). |
| `identities [--channel C]` | D3 identity resolution: link, create or queue for review. |
| `suggest-products` | D11 product-link suggestions (never confirmed automatically). |
| `run --once` / `run --interval N` | Incremental consumption of the channel change log (needs installed capture, E7). |
| `reconcile [--channel C]` | Compares source and mirror fingerprints. |
| `enable` / `disable --channel C` | Allows or stops recurring synchronisation for a channel; an enabled source runs only once it is live (capture installed and a snapshot horizon recorded). Audited. |
| `approve-deletions --channel C --confirm` | Authorised review of a change window refused as a mass deletion (channel paused with `mass_tombstone_refused`): applies the window (rows marked removed at the source, never deleted), resumes the channel and records `channel_sync.mass_deletion_approved` in the audit log. Refused unless the channel is enabled and paused for that reason. |
| `resume --channel C` | Returns a paused channel to live after the cause was fixed; the next cycle re-verifies capture and schema. Audited. |
| `verify [--channel C]` | Capture-trigger and schema verification through the reader (catalog reads only). |
| `detect-changes [--channel C]` | Linked-identity change detection → `sync.conflict` (never applied). |

Settings: `FTEC_KENT_WNL_SYNC_URL`, `FTEC_KENT_FINE_TOUCH_SYNC_URL` (reader logins, E1; empty until provided). Celery beat: `channel_sync.consume_all` every 10 s and `channel_sync.reconcile_all` hourly; both skip disabled sources. Tests: `apps/channel_sync/tests/`.

## 11. Revision history
| Date | Change | Previous content |
|---|---|---|
| 2026-12-15 | Created as a placeholder design (T027 §7.5) | — |
| 2026-12-15 | Owner direction recorded: selective two-way synchronisation | Earlier draft: one-way inbound, owner-side outbox triggers |
| 2026-12-15 | Rewritten from the Phase 2 investigation | Placeholder sections whose assumptions the investigation contradicted |
| 2026-12-15 | Multi-channel alignment (official names, per-channel matrix, registry, E1–E8) | Two sources `ecommerce`/`products`; single outbound target |
| 2026-12-15 | **Owner decisions D2–D16 (Phase 3):** trigger-written durable change log as primary capture; NOTIFY hint; transaction-id windows; near-real-time worker; initial snapshot at `xmin`; reconciliation and retention-gap recovery; loop prevention by origin tag; E7 now required and E9 added; CRM foundation implemented | Stage 1 hash-diff polling (manifest `(table, pk, md5)` per cycle, ≈0.5 s), Stage 2 optional outbox `crm_sync_outbox` read by `seq > checkpoint AND txid < xmin` with 30-day pruning; cadence 15 min/hourly; `LISTEN/NOTIFY` rejected; E4 required; nothing implemented |
| 2026-12-16 | Controlled production synchronisation: M12 applied, capture installed on both channels, starting positions set, discrepancy repair time fixed | Capture not installed; M12 not applied |
| 2026-12-16 | Hardening after the pre-activation audit (see the note at the top); migration `channel_sync.0002_hardening` prepared, not applied | Reconcile and consume not serialised; unbounded windows; capture "installed" = change-log table exists; failures only logged; silent repair; no value history; linked identities never re-checked; new channel contacts could be added automatically |
| 2026-12-15 | Integrated CRM Implementation: engine, initial snapshot, APIs and screens implemented; §7, §9, §10 states updated; §10a added; M7 deferred | Implementation state: "worker, initial load and outbound delivery not implemented" |

## Source state and activation readiness (read-only check 2026-12-18, owner prompt "Final Remediation and Deployment Readiness")
Both sources: change capture verified 2026-12-16, `state = live`, `enabled = false`, last successful update 2026-12-16; 0 open conflicts; 0 outbound commands. Source rows were counted through the dedicated read-only reader (REPEATABLE READ, READ ONLY, rolled back) and compared with live mirror rows:
- **Kent WNL:** every mirrored table equal (e.g. 335 products, 1 order, 2 quotation requests); 0 change events after the CRM cursor.
- **Kent Fine Touch:** catalogue equal (222 products, 259 variants, 2,183 images), but the website **deleted** its 3 customers, 8 orders, 8 order lines, 8 payments, 49 order events, 1 address and 1 contact message between 2026-12-16 14:21 and 2026-12-17 09:16 (209 change events in 24 transactions after the cursor, none from the CRM; no row-level security involved). The CRM still shows those records until the events are consumed. The first live cycle will mark them removed at source (soft delete, nothing erased in the CRM): Kent Fine Touch will then report 0 orders, the dashboard's website figures fall to Kent WNL's, and the 2 CRM customers linked to deleted Kent Fine Touch accounts keep their CRM identity but their link points to a removed account. This must be expected and accepted before activation.

## Source deletion and customer retention (owner prompt "CRM Customer Retention and Source Deletion Protection", 2026-12-18)
- **Customers are never deleted or downgraded by a website.** A Kent Fine Touch customer account deleted at the source keeps its CRM link (`crm.external_reference` stays active: it is the evidence that the customer placed those orders) and is recorded once as a `source_record_deleted` notice for staff. This replaces the earlier rule that unlinked the account, which would have detached the customer's website orders (`unified.sale` joins active links only) and lowered their purchase count. Order and quotation contact links were already kept.
- **Financial history is kept.** Orders, order lines, payments and order events removed at the source stay in the mirror as tombstones and in every figure with their last recorded values (`apps/business/finance.py`, `unified.0004` for the order timeline). Removal is recorded (`sync_deleted_at`, value history `delete`, "Removed from website" in the interface) and is never a cancellation, return, refund or payment reversal; the lifecycle stage is never lowered.
- **Order lines edited at the website (2026-12-18, final targeted correction).** Lines deleted together with their order (same synchronisation transaction, hence the same tombstone time, or later) keep counting. A line removed while its order still exists is kept in the order's history (sale detail, labelled "Removed from the order") but no longer counts in product-sales figures, which follow the current order (`selectors.current_line`). When the evidence does not add up the order is flagged for review instead of producing a financial outcome (`selectors.source_review_sql`): `payment_removed` (payment record removed while the order still exists; the payment stays in collections) and `lines_mismatch` (remaining lines differ from the order's gross amount). Read-only check 2026-12-18: on all 9 mirrored website orders the current lines add up exactly to the gross amount, and no line or payment has been removed from a live order. The pending Kent Fine Touch window deletes its 8 order lines together with their 8 orders, so they keep counting after an approved review.
- **Re-registration.** A new website account is a new source identity resolved by the usual D3 rules (same phone → the same CRM customer, otherwise review); no duplicate customer is created by the deletion and re-registration.
- **Mass deletions need an authorised review.** The mass-tombstone guard now also runs on every incremental change window, before anything is written: a window that would mark most of a table (≥ 10 rows and > 50 %) or every remaining row of it (≥ 2 rows) as removed is refused, the channel pauses at once (`mass_tombstone_refused`, counts only on the failed run) and stays paused until `channel_sync approve-deletions --channel C --confirm`. A TRUNCATE at the source is no longer applied without that review. Single deletions (for example one account of three) are applied normally. Replays are idempotent: a tombstone is set only on a live row.
- **The 209 pending Kent Fine Touch events (read-only dry run, 2026-12-18).** One window of 24 transactions: catalogue changes (16 product updates, 50 images and 2 variants replaced) plus the deletion of 3 customers, 8 orders, 8 order lines, 8 payments, 46 mirrored order events (49 events), 1 address and 1 contact message. With this code the window is **refused** (customer 3/3, order 8/8, order line 8/8, payment 8/8, order event 46/46) and Kent Fine Touch pauses until reviewed; nothing is written. If the owner approves it, the rows are marked removed and every figure stays as it is today (Kent Fine Touch: 8 orders, 101,044.00; 2 confirmed sales, 18,500.00; 16,000.00 outstanding); the one CRM customer linked to the 2 deleted accounts keeps both links and stays at its current stage (lead; none of the 8 orders is linked to a CRM customer).
