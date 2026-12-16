# Central CRM — synchronisation hardening checkpoint

> **Later on 2026-12-16:** M12 was applied and change capture installed on both channels ([production synchronisation checkpoint](./central-crm-production-sync-checkpoint.md)). This record is kept as it was at the time.

Owner prompt: "Central CRM — Synchronization and Data Quality Hardening" (2026-12-16), following the read-only pre-activation audit of the same day. Governing: [B040](../../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md) (Approved), [T028](../../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md) (Accepted), AGENTS.md §5/§7.

**Status (2026-12-16): COMPLETE for every unblocked item.** Code, tests and documentation done. Migration `channel_sync.0002_hardening` **prepared, not applied**. Nothing activated; no database written (CRM fingerprint of 54 tables identical before and after).

## 1. Audit findings
| # | Finding | Resolution | State |
|---|---|---|---|
| C1 | Linked identities never re-checked; no conflicts | `identity.detect_changes`: keyed-hash baselines per link; channel change → one `sync.conflict` per field and value; never applied to the CRM customer | Fixed in code (needs M12) |
| C2 | No monitoring; no pause; silent repair | Failure counters, back-off, auto-pause, audited resume; discrepancies recorded before repair; Super Admin monitoring panel (System status) | Fixed in code (full data after M12) |
| C3 | Live path unverified | Integration test plan §5 | Open: isolated environment needed |
| H1 | Reconcile/consume race, cursor regression | Per-channel advisory lock before the channel snapshot; `raise_cursor`; busy = skipped | Fixed |
| H2 | Financial definitions | Exposed in monitoring; decisions §4 | Open: owner decisions |
| H3 | Possible test data in channel figures | Exposed (8 + 1 orders, 109,564 EGP) | Open: Super Admin classification |
| H4 | Quote → opportunity missing | `quotes.open_quote_opportunity` (idempotent; owner must be named); counts in monitoring | Service done; use blocked by the assignment rule |
| H5 | Capture "installed" = table exists | `integrity.verify` every cycle (triggers enabled per table, allow-listed column types); immediate pause | Fixed |
| H6 | Owner credentials only | — | Open: E1 reader roles |
| H7 | Two-way sync not built | — | Open: needs E3 API; out of scope |
| M | No value history | `sync.value_history` (orders, lines, payments; previous/new) | Fixed (needs M12) |
| M | No latency measurement | p50/p95/max per run and over 24 h | Fixed |
| M | Unbounded windows | ≤ 1,000 channel transactions per window | Fixed |
| M | Overlapping runs | Lock + beat `expires` | Fixed |
| M | Deleted channel customer stays linked | Unlinked + recorded; CRM customer kept | Fixed |
| M | Change-log growth | Purge refuses < 3 days; retention-gap fallback unchanged | Partly: purge job is E9 |
| L | Per-table run evidence | `sync.run.table_counts` | Fixed |
| L | Identity resolution after the window | Unchanged (idempotent, recomputed each cycle) | Accepted |

Audit correction: Kent WNL payment attempts do carry an amount (`amount_cents`; 0 rows today); the audit said otherwise.

## 2. Migration prepared (not applied)
M12 `channel_sync.0002_hardening`. Additive only (reviewed with `sqlmigrate`: 0 drop/delete/update):
- new columns on `sync.source` and `sync.run`;
- new tables `sync.discrepancy`, `sync.value_history` and `sync.identity_baseline`;
- new unique index `sync_conflict_one_open`.

Until it is applied:
- the engine must not run against the shared database;
- the monitoring panel shows `schema_ready = false` and marks those measures unavailable;
- staff review actions skip the baseline write.

SQL: `.local/hardening/0002_hardening.sql`.

## 3. Data quality scorecard (2026-12-16)
| Dimension | Before | Now | Why |
|---|---|---|---|
| Accuracy | PARTIAL | PARTIAL | Snapshot exact (audit); type-safety verification added; live path not verified |
| Completeness | PARTIAL | PARTIAL | Opportunity service added but blocked by the assignment rule; 9 of 9 channel orders unattributed; 161 historical sales without amount |
| Consistency | PASS | PASS (current data) | 0 orphans |
| Uniqueness | PARTIAL | PARTIAL | Serialised writers; one open conflict per value; not verified on a real database |
| Timeliness | FAIL | NOT VERIFIED | Latency measured per run; nothing live; target to be confirmed |
| Reliability | NOT VERIFIED | NOT VERIFIED | Lock, bounded windows, pause and verification in code; integration tests pending |
| Traceability | PARTIAL | PARTIAL | Value history, discrepancies, per-table evidence and audit implemented, pending M12 |
| Conflict resolution | FAIL | PARTIAL | Inbound conflicts recorded, never applied (pending M12); outbound conflict handling not built |
| Financial reconciliation | PARTIAL | PARTIAL | All open classifications exposed; decisions §4 |

## 4. Decisions required (financial and business)
> 2026-12-16: items 1–4 are settled by the owner's financial rules (Option A, B039). See the [financial readiness checkpoint](./central-crm-financial-readiness-checkpoint.md) for the rules and the decisions still open.

1. **Historical confirmed sales.**
   - Reports (status map) count 540 historical sales as confirmed, 3,572,958.52.
   - The approved import rule (B039; `schema/sales-history.md`: paid and total > 0) gives 337, 3,219,893.52.
   - The difference is 3 unpaid sales (3,300) and 200 with unknown payment status. Those 200 are 160 customer-register rows with no amount and 40 January rows (349,765).
   - The 160 register rows were imported as relationship evidence only, per the import rules. Counting them as confirmed sales contradicts B039.
2. Channel orders that are delivered but unpaid are counted as sales: Kent Fine Touch 16,000; Kent WNL 8,520, payment pending.
3. A returned Kent Fine Touch order is counted as 16,500 collected, with no refund record at the source.
4. Kent WNL refunds have no amount, and Kent WNL payment rows are taken from the order total.
5. The 6 suspected test records (all 9 channel orders) need Super Admin classification.
6. The quotation assignment rule (2 requests waiting).
7. Latency targets (proposed: p95 ≤ 10 s, p99 ≤ 30 s), retention (D9/B025), and M12 application.

## 5. Isolated integration tests required (next phase)
**Environment.** Neon branches (or separate test projects) of both channel databases and of the CRM, with:
- the capture SQL installed;
- a `crm_sync_reader` login;
- a Linux worker with Redis.

Owner approval is needed for the branches and projects.

**Tests:**
1. Each trigger operation: insert, update, no-op update, delete, emptied table, changed key, origin tag.
2. A long transaction open across a window cut-off: no missed event.
3. Concurrent writers.
4. 5,000 transactions: bounded windows and cursor progression.
5. Worker killed partway through a window; CRM unavailable for 1 h; channel unavailable.
6. Retention gap → reconciliation with `retention_gap` evidence.
7. Trigger dropped or disabled, and an incompatible column change → immediate pause; resume after the fix.
8. Reconciliation running at the same time as the 10 s cycle: no stale overwrite, cursor never decreases.
9. Mass deletion refused.
10. A linked identity change → conflict; account deletion → unlink.
11. Value history for amount and status changes.
12. Latency p50/p95 under load.
13. Activation cut-over: capture installed, reconcile through the reader, `catch_up` evidence, then live.
14. The reader cannot write.
15. Financial totals by status equal the source after every scenario.

## 6. Verification
- Backend: 552 passed, 1 skipped (offline); ruff clean; `makemigrations --check` clean.
- Frontend: 131 passed; ESLint, Prettier, `tsc` and build pass.
- Database tests: BLOCKED.
- Read-only checks:
  - The monitoring report ran against the real CRM in a rolled-back read-only transaction.
  - The schema verifier ran against both channel catalogs (read-only): schemas compatible; triggers absent (34 and 20).
  - The CRM fingerprint (54 tables) is identical to the audit's.
- Scripts: `.local/hardening/`, `.local/audit_20261216/` (git-ignored).

## Log
- 2026-12-16: checkpoint created; findings resolved as above; documentation updated (API_CONTRACTS §7, database.md, master model M12, sync design, capture README, B040 §14, T028 §15, indexes).
- 2026-12-16: financial rules approved and implemented; decisions 1–4 superseded; next phase recorded in the [financial readiness checkpoint](./central-crm-financial-readiness-checkpoint.md).
