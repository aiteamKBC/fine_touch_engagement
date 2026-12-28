# T028 — Central CRM multi-channel data model and selective two-way synchronisation

| Field | Value |
|---|---|
| **ID** | T028 |
| **Created** | 2026-12-15 |
| **Last updated** | 2026-12-15 |
| **Status** | **Accepted** 2026-12-15, revised the same day for trigger-based change capture (owner decisions D4, D5). Database foundation **implemented** (§15). |
| **Approved by owner** | Yes: 2026-12-15, owner prompt "Phase 3 — Central CRM Database Implementation" |
| **Supersedes / Superseded by** | — (refines T027 §7.5, which stays the direction record) |

## 1. Technical context
- **Three Neon databases** (PostgreSQL 18.7, separate endpoints, `wal_level=replica`, no publications, pooled connections): the central CRM, **Kent WNL** (3D storefront, `FTEC_ECOMMERCE_DATABASE_URL`) and **Kent Fine Touch** (2D storefront, `FTEC_PRODUCTS_DATABASE_URL`). Investigated read-only on 2026-12-15: [source-databases.md](../Engineering/integration/source-databases.md).
- Both channels are permanent (owner, 2026-12-15); their catalogues partially overlap and share no identifiers.
- Neither channel database has triggers or functions today; both are Django applications owning their schemas. Kent WNL has no customer entity; Kent Fine Touch has password accounts. Kent WNL deletes orders physically.
- Small volumes: ≈4,440 rows in the tables to be mirrored.
- Before contract 2.2.0 the CRM's `source_system` values were hard-coded CHECK lists (`engagement_center`, `ecommerce`, `historical_import`).

## 2. Problem being addressed
B040 requires one CRM for several sales channels: one Customer Directory, Customer 360 and Sales History; a locally stored catalogue of every channel with a Master Product Catalogue built by verified linking; a Global Channel Selector applied consistently; selective two-way customer synchronisation in near real time; and new channels without redesign, without modifying imported history or owning product administration.

## 3. Architectural constraints
- Modular monolith and layers (T002, T003); external systems only through adapters behind ports.
- Channel databases change only with separate owner authorisation and the channel team; **triggers never connect to remote databases or make network requests** (owner, D4).
- No new infrastructure or dependency without approval (AGENTS §2); cloud-first (B034).
- History is immutable (B039/T027); one customer per phone (B036/T023).

## 4. Alternatives
| Area | Alternatives | Chosen |
|---|---|---|
| Multi-channel structure | separate CRM per channel · channel column only · **source-system registry + per-channel mirrors + `channel_code` in unified views** | Registry + mirrors + views |
| Data model | unified physical tables · federated views (`postgres_fdw`) · **mirrors + canonical identity + unified views** | Mirrors + identity + views |
| Product consolidation | auto-merge by name · no consolidation · **master product + suggested/confirmed channel links** | Master + verified links (non-blocking) |
| Inbound capture | **trigger-written durable change log on the channel, read by the CRM** · hash-diff polling only · trigger push to the CRM · logical replication · `LISTEN/NOTIFY` only · `updated_at` watermark · external CDC | Trigger change log (D4) + NOTIFY as a wake-up hint + periodic hash reconciliation |
| Outbound | **channel API** · team-owned `SECURITY DEFINER` function · direct table writes | Channel API; direct writes rejected |
| Media | **references with kind/provider** · copy binaries | References |

## 5. Solution
1. **`crm.source_system` registry** (`kind` = internal / import / sales_channel / integration) replaces the five hard-coded CHECK lists with FKs; rows `kent_wnl`, `kent_fine_touch`, `engagement_center`, `historical_import`, legacy `ecommerce`. A new channel is a data row. *(Implemented, contract 2.2.0.)*
2. **Per-channel mirror schemas** `src_kent_wnl` (17 tables) and `src_kent_fine_touch` (10 tables), generated from one spec that is also the column allow-list: full catalogue and commerce tables keyed by source PK, `sync_row_hash`, `sync_source_xid`, tombstones (`sync_deleted_at`); credentials, secrets and channel staff notes never mirrored. *(Implemented, empty.)*
3. **Canonical identity and catalogue in `crm`:** `external_reference`, `identity_review` (D3), `master_product` (proposed/active/retired; optional unique product code, D15), `channel_product_link` (suggested/confirmed/rejected), `channel_status_map` (D6, D12), `confirmed_test_record` (D7); `leads_opportunity.channel_code` + `channel_reference` (one opportunity per quotation request). *(Implemented.)*
4. **`unified` views** (14) with `channel_code` on every row (`channel_codes` on the master catalogue and directory); the **Global Channel Selector** is one validated `channel` parameter applied in selectors ([master model](../Engineering/schema/central-crm-master-model.md) §5). *(Implemented.)*
5. **Change capture on each channel (D4):** schema `crm_sync` with `change_event (event_id, txid xid8, table_name, operation, row_pk, origin, captured_at)` written by AFTER INSERT/UPDATE/DELETE row triggers and AFTER TRUNCATE statement triggers in the same transaction as the change; `pg_notify` as a wake-up hint; retention purge with a recorded horizon; read-only role with column-level SELECT = the allow-list. *(Proposed installation SQL generated, not applied: [channel-change-capture](../Engineering/integration/channel-change-capture/README.md).)*
6. **Near-real-time worker (D5):** per channel, wakes on NOTIFY (fallback poll every few seconds); reads events in **transaction-id windows** `[cursor, pg_snapshot_xmin)` so no committed change is skipped; records them idempotently in `sync.inbound_event`; re-reads the **current** source rows by key in one snapshot and applies them to the mirror (tombstone if gone), then identity resolution, quote → opportunity, link suggestions, and advances `sync.source.cursor_xid`, all in one CRM transaction. *(Not implemented.)*
7. **Initial snapshot without gaps:** install capture first; copy every allow-listed table in one `REPEATABLE READ READ ONLY` snapshot; set the cursor to that snapshot's `xmin`; replay events from there (re-reading current rows makes overlaps harmless). **Reconciliation:** nightly hash comparison per table, and after any gap (retention horizon passed the cursor, TRUNCATE, or restore). *(Not implemented.)*
8. **Outbound (D2)** via `sync.outbound_command` written in the same CRM transaction as the staff action (UUID = idempotency key, base row hash for optimistic concurrency): Kent Fine Touch account invitation/creation and contact updates through a team API that tags its transaction `crm_sync.origin = 'crm:<id>'`; no outbound target on Kent WNL. Inbound processing never creates outbound commands, and tagged events confirm commands instead of echoing (loop prevention). *(Table implemented; delivery not implemented.)*
9. **Field ownership and conflicts** per the matrix in [central-crm-synchronization.md](../Engineering/integration/central-crm-synchronization.md) §2; disagreements on CRM-owned fields → `sync.conflict` (hashes only).

## 6. Reasoning and trade-offs
- **Triggers + durable log (D4):** a committed change always has its event (same transaction), deletions and tables without timestamps are captured, latency is seconds; costs one local insert per changed row and channel-team installation. Trigger push to the CRM was rejected: a network call inside a channel transaction would couple checkout to CRM availability (and is forbidden by D4).
- **Transaction-id windows + re-read current row:** avoids the classic outbox gap (an earlier sequence number committing after a later one) and makes processing order-insensitive and idempotent.
- **Registry over hard-coded lists:** channels become data.
- **Mirrors + views** store each channel once and keep provenance; views can become materialised if reporting needs it.
- **Verified product linking** avoids wrong merges given 0 shared identifiers; a shared product code (D15) makes it exact later.

## 7. Approved technical decision
**Accepted 2026-12-15** (owner prompt "Phase 3 — Central CRM Database Implementation"): §5 items 1–9, with trigger-based durable change capture as the primary mechanism (D4) and near-real-time synchronisation with periodic reconciliation (D5). Channel-side installation (item 5), the worker (6–7) and outbound delivery (8) need separate authorisation before they are built or installed.

## 8. Security implications
- Channel `.env` URLs use owner-level roles; they must be replaced by the read-only `crm_sync_reader` role (column grants = allow-list) before any synchronisation (E1).
- Capture functions are `SECURITY DEFINER` with `search_path = pg_catalog, pg_temp`, EXECUTE revoked from PUBLIC; the reader cannot write `crm_sync`.
- Credentials, tokens and payment secrets are never mirrored; the CRM never sets channel passwords.
- New CRM schemas `sync`, `unified`, `src_*` grant nothing to PUBLIC; comprehensive views are Super Admin only (D13); the channel selector never widens role scope.

## 9. Performance implications
- One extra local insert per changed channel row; negligible at current volumes.
- Near-real-time keeps each channel's Neon compute active while the worker listens or polls (B017 cost, D5); reconciliation reads ≈4,440 rows.

## 10. Maintainability and scalability implications
- New channel = registry row + mirror spec + generated mirror migration + generated capture SQL + adapter; engine, resolver, views pattern and selector unchanged.
- The mirror spec is the single allow-list for mirror columns, reader grants and the worker.
- Channel schema changes: a dropped or renamed column fails the reader's column grant loudly; new columns are ignored until added to the spec.

## 11. Related BRDs
B040, B039, B038, B036, B035, B027, B031, B016, B025, B017.

## 12. Related TDRs
T027 (direction; historical import), T022/T023 (crm contract, identity; `ecommerce` caller code), T020 (idempotency, transactions), T010 (Celery), T005 (authorisation), T006 (database).

## 13. Impacted components
- **New:** `apps/channel_mirror` (spec + generated mirror models), `apps/channel_sync` (sync state models, capture-SQL generator), `apps/unified` (views). Future: worker, channel adapters, identity resolver, product-link suggester, channel-aware selectors.
- **Extended:** `apps/crm` (contract 2.2.0), `apps/leads` (`channel`, `channel_reference`, kind `quote_request`).

## 14. Risks and limitations
- **R1:** status vocabularies inferred from observed values (D6, E5); unmapped values report as `unknown`.
- **R2:** no reader roles or capture objects exist on the channels yet (E1, E7).
- **R3:** Kent WNL orders deleted before capture is installed cannot be recovered; afterwards deletions are captured as tombstones (E4 now recommended rather than blocking).
- **R4:** Kent Fine Touch images depend on the Shopify CDN.
- **R5:** database-backed tests BLOCKED (no isolated test database); verification by offline tests, rolled-back rehearsal and read-only checks.
- **R6:** long-running channel transactions delay the `xmin` horizon (latency, never loss).
- **R7:** product linking is manual review work until a shared product code exists (D15).
- **R8:** an outage longer than the channel's event retention needs a full reconciliation (automatic, detected from `retention_state`).

## 15. Implementation and verification status
- **Implemented 2026-12-15** (central CRM database only, guarded procedure): M1 `crm.0006`, M2 `channel_sync.0001`, M3 `channel_mirror.0001`, M4 `channel_mirror.0002`, M5 `leads.0003`, M6 `unified.0001`. M7 (roles and grants): see the next item. The earlier "M8 (business modules)" is not a migration of this design and was removed from the sequence (master model §7).
- **Implemented 2026-12-15 (owner prompt "Integrated CRM Implementation"):** M9 `crm.0007`, M10 `unified.0002`, M11 `business.0001`/`0002` (guarded procedure, rehearsed in rolled-back transactions); the engine `apps.channel_sync` (read-only source sessions that refuse owner credentials for recurring use, snapshot, reconcile, incremental consumption, mass-tombstone guard, identity resolution, product suggestions, transactional outbox, Celery tasks); the one-time initial snapshot (read-only; Kent Fine Touch 2,739 rows, Kent WNL 1,701); the business API and screens. The committed capture SQL was regenerated with the `to_jsonb(NEW) = to_jsonb(OLD)` no-op check. M7 roles: **deferred** (authorised "where safe"; no consumer yet; [database.md §27](../Engineering/database.md#27-database-access-and-least-privilege)).
- **Verified:** rehearsals and read-only preservation fingerprints; offline tests (backend 508 passed, frontend 128 passed); live read-only API and real-browser checks. Database tests BLOCKED.
- **Not installed or started:** change capture and reader roles on the channel databases (E1, E7, E9), recurring synchronisation (both sources `not_installed`, disabled), outbound delivery (E3). Record: [implementation checkpoint](../Engineering/integration/central-crm-integrated-implementation-checkpoint.md).

- **Hardening 2026-12-16** (owner prompt "Synchronization and Data Quality Hardening", after the read-only pre-activation audit): engine serialisation, bounded windows, per-cycle capture/schema verification, failure back-off and pause, discrepancy evidence before repair, value history, latency, linked-identity conflicts, deleted-account unlinking, quotation → opportunity service (owner must be named), retention guard and the Super Admin monitoring panel. Migration M12 `channel_sync.0002_hardening` **prepared, not applied**. Offline tests: backend 551 passed (1 skipped), frontend 131 passed. Real-database reliability **not verified** (needs the isolated integration environment). Inbound and two-way synchronisation remain **not activated**. Record: [hardening checkpoint](../Engineering/integration/central-crm-sync-hardening-checkpoint.md).

- **Financial data quality and readiness 2026-12-16** (owner prompt "Central CRM — Production-Grade Financial Data Quality and Synchronization Readiness"):
  - The B040 §15 rules are implemented as one read-only rule module, `apps/business/finance.py` (per-sale `financial_class`, verified collected and receivable amounts, suspected-test flags, completeness flags). It is used by every business selector and by the synchronisation monitor.
  - No migration is needed; `unified` views are unchanged.
  - The Kent WNL payment amount is resolved: the order-derived payment row is the amount due (`amount_basis = order_total_due`), never collected. Collections need payment attempts in an owner-verified state (none verified).
  - The isolated PostgreSQL integration suite (`test_integration_postgres`, tags `integration`/`cloud`) is written and BLOCKED until the environment is authorised.
  - Record: [financial readiness checkpoint](../Engineering/integration/central-crm-financial-readiness-checkpoint.md).

- **Controlled production synchronisation 2026-12-16** (owner prompt "Central CRM — Controlled Production Synchronization Implementation"):
  - M12 applied (guarded procedure). Capture SQL installed on both channel databases from the reviewed files; `crm_sync_reader` created (Neon requires plaintext role passwords: sent over TLS, stored only in `.env`).
  - Engine fix: a discrepancy is now stamped repaired after the repair, on the same clock as its detection (it was stamped with the run's start time).
  - Not changed: the architecture. A continuous worker still needs cloud Redis and a Linux Celery host (T010).
  - Record: [production synchronisation checkpoint](../Engineering/integration/central-crm-production-sync-checkpoint.md).

- **Business dashboard 2026-12-16** (owner prompt "Business Dashboard — Approved Implementation"; B040 §15b):
  - Reporting selectors add the qualifying-purchase partition, the order-status breakdown, buyers and repeat buyers, and drill-down lists whose totals cover every matching record.
  - The channel-purchase lifecycle rule (`apps/business/lifecycle.py`) is called after each synchronisation batch and identity decision. It writes nothing unless M13 `crm.0008_channel_purchase_lifecycle` (**prepared, NOT applied**) is installed **and** `FTEC_CRM_CHANNEL_LIFECYCLE_ENABLED` is on.
  - Architecture unchanged; no new dependency.
  - Offline tests: backend 612 passed (1 skipped), frontend 156 passed. Read-only reconciliation: 243 of 243. Database integration: **NOT VERIFIED**.
  - Record: [business-dashboard.md](../Engineering/integration/business-dashboard.md).

- **Payment and collection workflow 2026-12-17** (owner prompt "Implement Payment & Collection Workflow and Business Dashboard Improvements"; B040 §15c):
  - Kent WNL attempts in state `PAID` count as gateway-verified collections (`KENT_WNL_COLLECTED_ATTEMPT_STATES`; previously none); every collection carries an evidence basis.
  - Staff financial actions go through a `FinancialChannelPort` adapter boundary (`apps/business/financial_actions.py`). No adapter exists, so actions answer 503 and nothing is written. A website adapter needs a TDR entry and owner approval.
  - M14 `business.0003_confirm_payments_permission` prepared; **recorded as applied 2026-12-17** (documented as not applied until 2026-12-18; authorisation not recorded in the repository). No new dependency; architecture unchanged.
- **Remediation 2026-12-18** (owner prompt "Master Implementation, Remediation & Operational Readiness", 2026-12-18): M15–M18 prepared, **not applied** (`business.0004`, `sales_history.0003`, `calls.0005`, `channel_sync.0003`; [central-crm-master-model.md §7](../Engineering/schema/central-crm-master-model.md)). Engine: the snapshot reads events without an upper transaction bound (Y-01); drift counts unrepaired differences only (Y-02); the follow-up and outbound steps of a cycle are isolated, and a pending follow-up is retried on the next cycle (Y-03); event status updates are limited to the transaction ids just stored (Y-04). No new dependency; architecture unchanged; synchronisation not activated.
  - Offline tests: backend 646 passed (1 skipped), frontend 166 passed. Read-only checks: acceptance example matched, drill-downs 54/54, synthetic 45/45. Database integration: **NOT VERIFIED**.
  - Record: [payment-collection-workflow.md](../Engineering/integration/payment-collection-workflow.md).

- **Customer 360 side drawer 2026-12-17** (owner prompt "Implement Customer 360° Side Drawer"):
  - Read-only additions to the business API: channel-scoped customer summary, `customer` filter on payments, quotation requests and opportunities, `entry_type` on the customer timeline (API_CONTRACTS §6.4). Everything is read from the central CRM views; no website database is queried.
  - Architecture unchanged; no migration, model or dependency.
  - Offline tests: backend 661 passed (1 skipped), frontend 175 passed. Read-only reconciliation: 474 of 474. Database integration: **NOT VERIFIED**.
  - Record: [customer-360.md](../Engineering/integration/customer-360.md).
- **Unified record drawer 2026-12-17** (owner prompt "Unified Engagement Center — Complete Application Experience & Business Integration"):
  - Read-only additions to the business API: `GET payments/{key}/`, `GET opportunities/{id}/`, `product`, `identified` and `payment_method` filters, the Product 360 summary on the product detail, `customer_id` on call outcomes (API_CONTRACTS §6.5). Everything is read from the central CRM views; no website database is queried.
  - Architecture unchanged; no migration, model or dependency. The shared drawer and channel provider now wrap every signed-in page (frontend only).
  - Offline tests: backend 679 passed (1 skipped), frontend 186 passed. Read-only reconciliation: 1,514 of 1,514. Database integration: **NOT VERIFIED**.
  - Record: [record-drawer.md](../Engineering/integration/record-drawer.md).

## 16. Decision and revision history
| Date | Change | Previous decision | New decision / status | Reason |
|---|---|---|---|---|
| 2026-12-15 | Created from the Phase 2 read-only investigation | — | Proposed | Owner prompt "Phase 2 — Central CRM Database Investigation, Unified Data Model & Master ERD" |
| 2026-12-15 | Multi-channel alignment | Two sources `ecommerce`/`products` added as CHECK values; mirrors `src_ecommerce`/`src_products` (13/10 tables); optional `crm.product_link`; 7 views without channel dimension; outbound to "the storefront with accounts" | Channel registry; `src_kent_wnl`/`src_kent_fine_touch` (17/10 tables, full catalogue); `master_product` + `channel_product_link`; 11 views with `channel_code`; Global Channel Selector; per-channel outbound feasibility; trigger push evaluated and rejected — still Proposed | Owner prompt "Phase 2 — Final Architecture Alignment" |
| 2026-12-15 | **Accepted and revised** | Stage 1 hash-diff polling through a read-only role (manifest query, ≈0.5 s per channel), Stage 2 trigger outbox optional and team-built; cadence 15 min/hourly; 11 views; migrations M1–M8 | Trigger-written durable change log as the primary mechanism, NOTIFY wake-up, transaction-id windows, near-real-time worker, nightly reconciliation; status map and test-record tables; 14 views; M1–M6 implemented, M7 deferred, M8 removed | Owner prompt "Phase 3 — Central CRM Database Implementation" (decisions D2–D16) |
| 2026-12-15 | Implementation status updated | Engine, initial snapshot, API and screens listed as not implemented | Implemented and verified; M9–M11 applied; M7 deferred | Owner prompt "Integrated CRM Implementation"; decision unchanged |
| 2026-12-16 | Implementation hardened | Audit findings C1–C3, H1–H7 open | Fixes implemented in code; M12 prepared, not applied; linked-identity changes are always recorded as conflicts, never applied automatically | Owner prompt "Synchronization and Data Quality Hardening"; decision otherwise unchanged |
| 2026-12-16 | Production capture installed | Capture prepared, not installed; M12 not applied | M12 applied; capture and reader installed on both channels; channels live; no continuous worker | Owner prompt "Central CRM — Controlled Production Synchronization Implementation" |
| 2026-12-16 | Financial reporting rules implemented | Reports took confirmed sales from the status map for historical sales too (540), counted ledger return entries as refunds, could count a Kent WNL order total as a collected payment, and assumed EGP in the UI | One rule module: Option A (channels), B039 (historical), separate collections/refunds/receivables, completeness flags, no inferred amounts or currencies; integration suite prepared (not run) | Owner prompt "Central CRM — Production-Grade Financial Data Quality and Synchronization Readiness" |
| 2026-12-16 | Dashboard reporting and channel-purchase lifecycle | Channel purchases never advanced the lifecycle stage; the dashboard had no status breakdown or drill-down | Lifecycle rule implemented behind M13 (prepared, not applied) and a setting (off); reporting extended (§15) | Owner prompt "Business Dashboard — Approved Implementation"; decision otherwise unchanged |
| 2026-12-17 | Payment and collection workflow | No Kent WNL attempt state verified (no Kent WNL collection possible); no staff financial action | `PAID` = gateway-verified collection; evidence basis on collections; staff actions through a website port (none connected: unavailable); M14 prepared, not applied | Owner prompt "Implement Payment & Collection Workflow and Business Dashboard Improvements"; decision otherwise unchanged |
| 2026-12-17 | Unified record drawer | Record details were reachable from some pages only, without product, payment or opportunity detail endpoints | Read-only detail endpoints and filters (API §6.5); one shared drawer across the application; no schema change | Owner prompt "Unified Engagement Center — Complete Application Experience & Business Integration"; decision otherwise unchanged |
| 2026-12-18 | Implementation status: final remediation | Historical return entries counted as orders; catalogue currency asserted as EGP for Kent Fine Touch; no staff action queued CRM → website commands | Purchase orders exclude return entries (C-02); `unified.0003` prepared, not applied (F-07); website-account requests queued through the existing outbox (D2), delivery still needs E3. Read-only source check: Kent Fine Touch deleted its orders and customers at source (209 events pending) | Owner prompt "Final Remediation and Deployment Readiness" |
| 2026-12-18 | **Retention policy approved and implemented** (owner prompt "CRM Customer Retention and Source Deletion Protection", 2026-12-18) | A website account deleted at the source was unlinked (detaching the customer's website orders); records removed at the source were left out of financial figures and the lifecycle count; the mass-tombstone guard applied to full comparisons only | Links kept and the deletion recorded once; removed records stay in every figure with their last values; guard on every change window with an audited `approve-deletions` review; `unified.0004` prepared, not applied ([sync design](../Engineering/integration/central-crm-synchronization.md#source-deletion-and-customer-retention-owner-prompt-crm-customer-retention-and-source-deletion-protection-2026-12-18)) |
| 2026-12-18 | Business exports and customer management | No export of reports or lists; contacts could only be added; archive and restore existed in the CRM operations without an endpoint or screen; no customer notes; the record history was not shown | XLSX/CSV exports of the report, sales, payments and customer lists from the same selectors, in one read-only snapshot, with a reconciliation sheet, formula-injection protection, permissions (customer export: report access) and audit (`business.export`); contact removal (never the last) and primary choice through the existing CRM operations; archive/restore with version and required reason (Super Admin); append-only internal notes in the Engagement Center table `business_customer_note` (migration `business.0005`, **prepared, not applied**; never in the shared `crm` schema or sent to a website); record history from `crm.customer_event`, `crm.lifecycle_transition` and the audit trail. Design: [customer-management-and-exports.md](../Engineering/integration/customer-management-and-exports.md) | Owner prompt "Proceed with the following explicitly approved remaining improvements" (2026-12-18) |
| 2026-12-18 | Identity review dismissal (D-05) | A review could be dismissed (or its record confirmed as a test record) without a reason, and nothing recorded the decision | A reason is required (≤ 500 characters) and the dismissal is audited (`business.identity_review_dismissed`, with the reason, the test-record confirmation, the channel and the record type) in the same transaction; a confirmed test record carries the reason. No migration (the reason lives in the audit trail; the review row is unchanged) | Owner prompt "Proceed with the remaining approved improvements, including G-2" (2026-12-18) |
| 2026-12-18 | **Order-line rule** (owner prompt "final targeted correction", 2026-12-18) | Every recorded line, including one removed while its order still exists, counted in product-sales figures (possible overcount) | Lines removed with their order keep counting; a line removed from a current order stays in history only; payments removed from a current order and line totals that no longer match the order are flagged for review (`source_review`), never turned into refunds or adjustments; no migration ([sync design](../Engineering/integration/central-crm-synchronization.md#source-deletion-and-customer-retention-owner-prompt-crm-customer-retention-and-source-deletion-protection-2026-12-18)) |
| 2026-12-27 | Business actions D-A, D-C, D-D (B040 §15c P7–P9) | No CRM record of collected cash; `collection_basis` ∈ gateway_verified/historical_ledger/recorded_unverified; quotation opportunities opened only when a person named the owner, without an assignment screen | Append-only `business_collection_verification` (M19 = `business.0006`, prepared, not applied; guard trigger blocks deletes and core-field changes); new basis `staff_verified` and per-order `verification_status`; the staff part is capped at the order amount less gateway evidence, so gateway evidence never double counts; the reporting SQL checks for the table at query time and is unchanged without it. Quotation assignment through the existing `open_quote_opportunity` and lead services, audited as `business.quote_assigned`/`quote_reassigned` | Owner prompt "Approved Business Actions — Final Implementation Scope"; synchronisation and channel databases unchanged |
| 2026-12-27 | Native source added (**T029**) | `unified` views covered website channels and historical sales only | Views gain an `engagement_center` branch (`unified.0005`, prepared, not applied); scope `direct` in the channel selector | Owner prompt "Complete Business Capability Implementation" |
| 2026-12-28 | Identity capture, purchase column and merge read-through (**T030**) | `decide()` sent test signs to review before capture; the lifecycle rule used `is_qualifying_purchase` and website purchases only; views returned the original `customer_id` | Capture first, flag after (`resolve` + `_test_flag`); `is_purchase` column for the lifecycle and buyers; historical evidence accepted (`crm.0010`); `unified.sale` and `unified.customer_360` read through merged customers (`unified.0006`); all prepared, not applied | B042 |
| 2026-12-28 | Identity resolution revised by the final B042 corrections (**T030**) | Capture first, flag after (`_test_flag`); a phone under a different name opened `name_conflict_for_phone`; orders removed at the source were skipped | No test classification (flag logic removed); a single active phone owner links (evidence `name_differs` when names differ); open reviews with retired reasons are reprocessed and closed; unlinked orders removed at the source are included; prepared, not applied | B042 |
