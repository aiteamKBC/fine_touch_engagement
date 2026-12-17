# Central CRM — controlled production synchronisation checkpoint

Owner prompt: "Central CRM — Controlled Production Synchronization Implementation" (2026-12-16). It authorises work directly on the production databases, without separate test databases. The owner confirmed the channel owners' authorisation for both channel databases the same day. It follows the [financial readiness checkpoint](./central-crm-financial-readiness-checkpoint.md) and the [hardening checkpoint](./central-crm-sync-hardening-checkpoint.md). Governing: [B040](../../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md), [T028](../../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md), B039, T010, AGENTS.md §5.

**Status (2026-12-16): COMPLETE for every safely executable item.**
- M12 is applied. Change capture and the read-only reader are installed on both channels.
- Starting positions are set, and both channels are `live` with verified capture.
- The incremental path ran end to end in production on labelled log events.
- Business data is unchanged in the CRM and in both channels.
- **No continuous worker runs** (no cloud Redis or Linux Celery host), so both channels are left **disabled** until one is authorised.

## 1. Production changes made
| # | Change | Where | Procedure | Result |
|---|---|---|---|---|
| 1 | M12 `channel_sync.0002_hardening` | central CRM | Guarded `migrate` (Neon identity re-verified, direct endpoint) | Applied; `migrate --check` clean |
| 2 | Schema `crm_sync`, change log, 2 trigger functions, purge function, 34 triggers on 17 tables | Kent WNL | Reviewed file, byte-compared, one transaction, `lock_timeout 3s`, checks before COMMIT | Installed |
| 3 | Same, 20 triggers on 10 tables | Kent Fine Touch | Same | Installed |
| 4 | Role `crm_sync_reader` (login, read-only default, column-level SELECT) | both channels | Same transactions | Created |
| 5 | `FTEC_KENT_WNL_SYNC_URL`, `FTEC_KENT_FINE_TOUCH_SYNC_URL` | git-ignored `.env` | Random 256-bit password; never printed | Set |
| 6 | Starting positions (full reconciliation through the reader) | central CRM `sync` | `channel_sync reconcile` | Kent WNL cursor 50198, Kent Fine Touch 39961 → now 50229 / 39988 |
| 7 | 3 labelled events (`origin = validation:2026-12-16`) | channel `crm_sync.change_event` only | Committed; point at unchanged catalogue rows | Applied as `unchanged` |
| 8 | Engine fix: discrepancy repair time | code (`engine.full_table`) | Offline-tested | See §6 |

**First installation attempt (Kent WNL) rolled back completely.** The Neon control plane accepts only plaintext role passwords and refused the client-side SCRAM verifier at COMMIT. A read-only check confirmed no schema, role or trigger remained. The retry sent the random password over TLS.

**Recovery, if ever needed:**
- Per channel: `DROP SCHEMA crm_sync CASCADE`, then revoke the reader's grants and `DROP ROLE crm_sync_reader`. The websites keep working unchanged.
- M12 is additive (its tables are empty or synchronisation metadata only) and can be reversed with `migrate channel_sync 0001`.

## 2. Verification of migration, triggers and permissions
**Before M12:**
- It was the only pending migration.
- `sqlmigrate`: no drop, delete, update or rename.
- Existing rows satisfy every new constraint: 0 paused sources without a reason, 0 duplicate open conflicts.
- 0 waiting locks.

**Channel preflight (read-only, before installation):**
- Only `plpgsql` is installed: no `dblink`, `http` or `pg_net`, so the database cannot make outbound calls.
- 0 existing user triggers, event triggers, rules or row-level security policies; 0 publications.
- Write activity is very low.

**Inside each installation transaction, before COMMIT:**
- Trigger counts are exact (34 and 20) and all are enabled.
- The reader has no INSERT, UPDATE, DELETE or TRUNCATE on any business table or on the log.
- The reader can read the log.
- The reader has no superuser, role-creation, database-creation, replication or RLS-bypass attribute.
- PUBLIC has no access to `crm_sync`.

**After COMMIT:** the CRM's own per-cycle integrity check (`channel_sync verify`) reports `verified` on both channels, with no missing or disabled triggers and no missing or incompatible columns.

**Trigger behaviour, tested in transactions that were always rolled back** (one leaf table per channel; the original row re-inserted with its own id, so no sequence was used):

| Check | Kent WNL | Kent Fine Touch |
|---|---|---|
| A no-op update creates no event | ✅ | ✅ |
| An update, a delete and a re-insert each create one event with the right table, key and origin | ✅ | ✅ |
| Events after rollback | 0 | 0 |
| Row byte-identical after rollback | ✅ | ✅ |

**Reader least privilege (production):**
- Refused with `42501` (insufficient privilege): business writes, inserts into the log, `CREATE TABLE`, `purge_events`, and every non-mirrored table.
- Refused every non-allow-listed column: 23 of 23 on Kent WNL, 10 of 10 on Kent Fine Touch.
- Allowed: 242 of 265 and 112 of 122 columns on the mirrored tables.
- Log access is limited to the owner and the reader.

## 3. Before-and-after business data integrity
| Database | Before | After (final) | Result |
|---|---|---|---|
| Kent WNL, all 49 public tables (2,894 rows), full-content hash | `channels_before.json` | `channels_final.json` | **identical** |
| Kent Fine Touch, all 34 public tables (2,993 rows) | same | same | **identical** |
| Central CRM business schemas (`crm`, `sales_history`, `business`, leads, accounts) | `prodsync_before.json` | `prodsync_final.json` | **identical** |

The CRM changes are limited to the following:
- the M12 migration record;
- the `sync` metadata (runs, sources, table states, inbound events, one discrepancy);
- one mirror row in `src_kent_fine_touch.contact_message`: a website contact message marked as read after the 2026-12-15 snapshot. It is recorded as discrepancy `changed / catch_up`, with field `read`.

Fingerprints and scripts are in `.local/production_sync/` and `.local/audit_20261216/` (git-ignored).

## 4. Synchronisation and financial reconciliation
| Check | Kent WNL | Kent Fine Touch |
|---|---|---|
| Full reconciliation through the reader | 17 tables matched, 1,701 rows, 0 differences | 10 tables matched, 2,739 rows, 1 `catch_up` |
| State after the reconciliation | `live`, capture `verified` | same |
| 19-minute observation (`run --interval 10`) | 64 cycles idle, 0 failures | 64 idle, 0 failures |
| End-to-end incremental cycle (labelled event on an unchanged row) | applied: read 1, unchanged 1; event recorded `applied`; cursor raised; rows unchanged | same |
| Organic website changes since installation | 0 (the log holds only the validation events) | 0 |
| Monitoring panel | healthy, live, verified | healthy, live, verified; catch-up shown |

**Financial reconciliation:**
- The read-only script was rerun after the cut-over: 34 of 34 source checks pass.
- The API carries every key the frontend schema declares.
- Every figure is identical to the pre-cut-over result.
- Option A and the B039 rules are unchanged.

## 5. Data quality scorecard (2026-12-16, production evidence)
| Dimension | Before | Now | Evidence |
|---|---|---|---|
| Accuracy | PARTIAL | **PASS (current data)** | Full source-to-mirror comparison through the reader: 27 of 27 tables hash-equal; financial checks 34/34; the incremental apply re-read rows exactly. Not yet exercised on an organic change. |
| Completeness | PARTIAL | PARTIAL | Capture covers 27 of 27 mirrored tables, verified each cycle. Business gaps unchanged and flagged (§3 of the financial checkpoint). |
| Consistency | PASS | PASS | One rule module; API = selector = source; unchanged after the cut-over |
| Uniqueness | PARTIAL | PARTIAL | 0 duplicates after the reconciliation. Replay and idempotency not testable in production (§7). |
| Timeliness | NOT VERIFIED | **NOT VERIFIED** | From the workstation an applied cycle took 30–39 s. The cause is the network path (1.1–1.3 s per round trip, 5.6–7.1 s per connection), not processing. Must be measured where the worker will run. |
| Reliability | NOT VERIFIED | NOT VERIFIED (partial evidence) | 128 consecutive cycles plus 3 applied cycles without failure. Crash, outage, back-off and pause recovery not verified (§7). |
| Traceability | PARTIAL | **PASS (going forward)** | Events with origin and key; inbound events, runs, discrepancies with cause and fields; financial value history in place; repair-time defect fixed (§6) |
| Conflict resolution | PARTIAL | PARTIAL | Inbound conflict recording in place, not exercised (no linked identity change occurred); outbound not built |
| Financial reconciliation | PARTIAL (improved) | PARTIAL | Reconciled 34/34 after the cut-over; open business decisions still flagged as incomplete |

No failure-recovery scenario is reported as successful without having been tested.

## 6. Defect found and fixed
**The discrepancy repair time was wrong.**
- Before the fix, `full_table` stamped `repaired_at` with the run's start time, from the Python clock. `detected_at` used the database's statement time.
- As a result, the production record showed repair 17 s *before* detection.
- After the fix, detection is stamped on the same clock during the comparison, and `repaired_at` is set by `mark_repaired` only after the repair, in the same transaction.
- Tests: the offline test asserts the order (evidence → repair → stamp), and the integration suite asserts `repaired_at ≥ detected_at`.
- The one record written before the fix is kept unchanged as evidence; it is a timestamp of synchronisation metadata, not business data.

## 7. Tests that could not safely be performed in production (NOT VERIFIED)
| Test | Why not in production |
|---|---|
| End-to-end on a real business change (order, payment, customer) | Would need committed test business records with website side effects; none occurred organically |
| TRUNCATE capture and full re-read | TRUNCATE takes an exclusive lock and removes business data |
| Primary-key change events | Would cascade into related business rows |
| NOTIFY wake-up delivery | Only delivered on a committed business change; the reader uses the pooled endpoint (polling) |
| Worker crash inside a window, CRM outage catch-up | Failure injection is prohibited |
| Channel unreachable → back-off → pause → resume | Outage simulation is prohibited |
| Dropped or disabled trigger → immediate pause | Would break capture for real website writes |
| Retention gap → recorded full comparison | Requires purging the live log |
| Mass deletion refused | Requires mass deletion |
| Concurrent writers, load and latency under load | Requires synthetic business write load |
| Replay and idempotency of a business change | Requires committed business changes |
| Isolated integration suite (`test_integration_postgres`, covers all of the above) | BLOCKED: no isolated databases (the owner chose not to provision them) |

## 8. Evidence that the websites were preserved
- Every business table in both channels is byte-identical, before and after.
- No existing trigger, rule, extension, policy or publication was touched; none existed besides `plpgsql`.
- The capture functions write only to `crm_sync.change_event` and send a NOTIFY hint. They make no external call (no network extension is installed).
- Real update, delete and insert statements on production rows ran through the new triggers without error. They were rolled back, which proves website writes execute successfully with capture installed.
- Installation held locks only within a 3-second limit. 0 waiting locks were observed.
- No test order, payment, notification or customer was created. The only committed rows are 3 labelled events in the CRM's own log table.

## 9. Remaining blockers and exact next actions
1. **Continuous worker (blocks unattended inbound).** Cloud Redis plus a Linux Celery worker and beat (T010), placed in or near the Neon region. Needs infrastructure authorisation. Then:
   - set the two reader URLs in the server's secret store;
   - run `channel_sync enable --channel kent_wnl` and the same for `kent_fine_touch`.
   - Changes made in the meantime are kept in the channel logs and applied in order.
2. **Measure timeliness on that host:** p95 per window against the proposed 10 s target. Recommended engine optimisation if needed: keep one reader connection per channel instead of reconnecting every cycle.
3. **Channel teams:**
   - schedule `SELECT crm_sync.purge_events();` daily (E9);
   - record `crm_sync` and `crm_sync_reader` in their schema documentation;
   - tell the CRM team before renaming or dropping mirrored columns.
4. **Failure-recovery verification:** run the isolated integration suite, or accept the residual risk explicitly.
5. **Open business decisions:** unchanged from the financial checkpoint §3, including the suspected test records that make up all current channel orders.
6. **Two-way only:** the Kent Fine Touch customer API with the origin tag (E3), and outbound conflict handling.
7. **AGENTS.md §7** still describes capture as not installed. Updating it needs owner approval.

## 10. Readiness decisions
- **Inbound synchronisation: GO for operator-run cycles; NO-GO for unattended operation.**
  - Capture, permissions, starting positions, integrity checks and the incremental path are verified in production.
  - Running continuously needs the worker (§9.1).
  - Timeliness and failure recovery are not verified.
- **Two-way synchronisation: NO-GO.** The outbound channel API (E3) and outbound conflict handling are not built.

## 11. Changes in this phase and scope compliance
**Code:**
- `backend/apps/channel_sync/engine.py`: repair-time fix and `mark_repaired`.
- `backend/apps/channel_sync/capture_sql.py`: docstring only; the generated SQL is unchanged.
- Tests: `apps/channel_sync/tests/test_hardening_offline.py` and `test_integration_postgres.py`.

**Documentation:**
- This checkpoint.
- The capture README.
- ENVIRONMENTS (`*_SYNC_URL` set; synchronisation state).
- database.md (M12 applied).
- central-crm-master-model.md (M12 row and history).
- central-crm-synchronization.md (production state and history).
- B040 and T028 (status and history).
- The BRD, TDR and Engineering indexes.
- A pointer note at the top of the two earlier checkpoints.

**Scope:**
- Production changes were limited to the synchronisation migration, the capture infrastructure, the reader role and controlled synchronisation operations.
- No other schema or application change was made.
- No business or historical record was modified, and no import was repeated.
- No merge, and no test-record classification.
- No outbound write.
- No Neon project or branch was created, and no VPS or infrastructure change was made.
- No commit, push, merge, reset, branch switch or deployment.

## Log
- 2026-12-16: M12 applied. Kent WNL installation attempt 1 rolled back (Neon plaintext password requirement) and was verified clean.
- Kent WNL and Kent Fine Touch then installed and verified. Rolled-back trigger tests and reader privilege tests passed.
- Starting positions were set and a 19-minute observation run.
- The end-to-end incremental cycle was verified with labelled events. The repair-time defect was fixed.
- Channels were left `live` and disabled.
