# Central CRM — financial data quality and synchronisation readiness checkpoint

> **Later on 2026-12-16:** M12 was applied and change capture installed on both channels ([production synchronisation checkpoint](./central-crm-production-sync-checkpoint.md)). This record is kept as it was at the time.

Owner prompt: "Central CRM — Production-Grade Financial Data Quality and Synchronization Readiness" (2026-12-16). It follows the [hardening checkpoint](./central-crm-sync-hardening-checkpoint.md). Governing: [B040](../../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md) (§15 added), [T028](../../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md), B039, AGENTS.md §5/§7. Definitions: [central-crm-financial-reporting.md](../schema/central-crm-financial-reporting.md).

**Status (2026-12-16): COMPLETE for every unblocked item.**
- Financial rules are implemented in code and verified read-only against the CRM and both channel databases.
- The isolated integration suite is written and has **not run**: no environment exists.
- Nothing was written to any shared database: the CRM fingerprint of 54 tables is identical to the audit's.
- No migration was applied. Nothing was activated.

## 1. Financial rules implemented
| Rule | Where | Evidence |
|---|---|---|
| Option A: delivered and not returned = confirmed sale, payment ignored | `finance.facts_sql` (cancelled/returned decided first) | Kent Fine Touch 2 (18,500), Kent WNL 1 (8,520) = source |
| B039: historical confirmed = paid and total > 0 | same | 337 / 3,219,893.52 = direct source query |
| Register rows are not orders or sales | same (`register_record`) | 160 rows reported apart; orders 555 → 395 |
| Unknown and unpaid historical sales are not sales | `payment_unknown`, `not_paid` | 40 / 349,765.00 and 3 / 3,300.00 shown separately, flagged |
| Cancelled and returned orders are never sales | class order | 5 / 66,044 cancelled, 16 returns |
| Gross collections, confirmed refunds and net collections are separate | `payment_figures_sql`, `annotate` | gross 3,238,893.52; confirmed refunds 0; net 3,238,893.52 (flagged) |
| Receivables only from evidence | `receivable_amount` | 24,520 = 16,000 (Kent Fine Touch, unpaid) + 8,520 (Kent WNL, pending); 0 unverifiable |
| No zero for missing values | counts + `incomplete` | 1 return without amount; 161 historical rows without amounts |
| No inferred payment amount (Kent WNL) | derived row `order_total_due`, never collected | see definitions §5 |
| No assumed currency | `currency` only when uniform; UI default `EGP` removed | 395 historical sales without currency → amounts shown without a symbol |
| Shipping consistent | confirmed value includes shipping (channels); `confirmed_shipping_value` separate | Kent WNL 120; Kent Fine Touch 0; historical shipping not recorded (337) |
| Suspected test records: shown, never auto-classified | `is_suspected_test`, `suspected_test_*` | 9 orders / 109,564; confirmed 3 / 27,020; receivables 24,520 (all of today's receivables) |
| Agents never see amounts | `SALE_AMOUNT_FIELDS`, `finance.without_values` | offline tests |
| Customer list | per-customer sums with the rules; display bug fixed (historical sales were counted twice) | 314 customers with confirmed purchases = 314 at lifecycle stage customer/repeat (B039) |

## 2. Before-and-after reconciliation (read-only, 2026-12-16)
Scripts (git-ignored): `.local/finance/snapshot_figures.py` (before.json / after.json) and `.local/finance/reconcile_after.py` (reconcile_after.json).

| Figure (all channels) | Before | After | Difference explained |
|---|---|---|---|
| Orders | 564 | 404 | −160 register rows (relationship records, not orders) |
| Order value | 3,680,945.18 | 3,680,945.18 | none (register rows carry no amount) |
| Confirmed sales | 543 | 340 | −203 = 160 register + 40 January (payment unknown) + 3 not paid |
| Confirmed sales value | 3,599,978.52 | 3,246,913.52 | −353,065.00 = 349,765.00 (January) + 3,300.00 (not paid) |
| Historical confirmed | 540 / 3,572,958.52 | 337 / 3,219,893.52 | now equal to B039 |
| Collected / gross collections | 3,238,893.52 (339) | 3,238,893.52 (339) | none today; the Kent WNL derived row is no longer able to count |
| Refunds | 1,577.34 (15) | confirmed 0 | the 15 ledger return entries were counted as refunds; they are now "historical returns" (−1,577.34, no refund evidence) |
| Receivables | — | 24,520.00 | new figure |
| Customers with a confirmed purchase | 351 / 3,572,958.52 | 314 / 3,219,893.52 | 37 customers had only unknown-status or not-paid sales |
| Channel figures (Kent Fine Touch, Kent WNL) | unchanged | unchanged | Option A was already the status-map rule |

**Source checks: 34 of 34 pass.** Every rule was recomputed from raw columns: `sales_history.sale`, plus the channel databases through enforced read-only transactions. The checks cover:
- confirmed count and value per source;
- register, unknown, not-paid and returns, including the amount still missing;
- Kent Fine Touch receivables, collections, cancellations, returns and the return without a refund record;
- Kent WNL confirmed value with shipping, receivable and zero collections (0 payment attempts).

**API = displayed figures.** The real API payloads (dashboard, report, payments, sales filter) were rendered by the DRF views:
- they equal the selector figures;
- they carry every key the frontend schema declares (0 missing);
- every Kent WNL derived payment row is `order_total_due` and none is collected.

Frontend tests confirm the screens display these fields unchanged.

## 3. Remaining business decisions
1. **January 2026 ledger (40 sales, 349,765.00):** paid or not? Until decided they are "payment status unknown" and confirmed sales are flagged incomplete (sales-history.md §3).
2. **The 3 historical "not paid" sales (3,300.00):** receivables or written off? They are shown as not confirmed; they are not receivables.
3. **Historical returns (15 entries, −1,577.34; 1 without amount):** were refunds paid? Shown apart, not as refunds.
4. **Kent Fine Touch returned order (16,500.00 collected, no refund record):** refunded or not? Net collections flagged.
5. **Kent WNL payment-attempt states** meaning "money received" (`KENT_WNL_COLLECTED_ATTEMPT_STATES`), and Kent WNL refund amounts (only the time is recorded).
6. **Suspected test records:** 6 open reviews cover all 9 channel orders and all of today's receivables. They need a Super Admin decision (never automatic).
7. **Currency of historical sales:** not recorded, so it is not assigned. Owner confirmation that the ledgers are in EGP would allow a documented display rule; the data would stay unchanged.
8. Latency targets, retention, M12 application and the quotation assignment rule (unchanged from the hardening checkpoint).

## 4. Data quality scorecard (2026-12-16, evidence-based)
| Dimension | Hardening | Now | Evidence |
|---|---|---|---|
| Accuracy | PARTIAL | PARTIAL | Snapshot exact; financial rules verified against the sources on current data (34/34); live path not verified |
| Completeness | PARTIAL | PARTIAL | Gaps now measured and flagged, not hidden: 161 historical rows without amounts, 40 unknown-status sales, 9/9 channel orders without a confirmed customer, 395 without currency |
| Consistency | PASS (current data) | PASS (current data) | One rule module for every API and screen; API = selector = source; 0 orphans |
| Uniqueness | PARTIAL | PARTIAL | Integration tests for duplicates and idempotency written, **not run** |
| Timeliness | NOT VERIFIED | NOT VERIFIED | Latency test written (target p95 ≤ 10 s, proposed); not run |
| Reliability | NOT VERIFIED | NOT VERIFIED | Suite covers crashes, outages, races and integrity pauses; **not run** (no environment) |
| Traceability | PARTIAL | PARTIAL | Original statuses always beside unified ones; value history and discrepancies pending M12 |
| Conflict resolution | PARTIAL | PARTIAL | Inbound conflict test written; outbound not built |
| Financial reconciliation | PARTIAL | PARTIAL (improved) | Owner rules implemented and reconciled; open items §3 flagged as incomplete |

No dimension is reported as production-ready on the basis of offline or simulated tests.

## 5. Regression tests
- **Backend (offline):** 574 passed, 1 skipped (was 552). The new `apps/business/tests/test_finance_offline.py` has 22 tests: classification order, B039, register exclusion, Option A, no inferred collections, receivable evidence, no assumed currency, suspected-test flags, the Kent WNL attempt hook, refunds, the derived-row basis, completeness flags, selector wiring, agent redaction and query validation.
- **Static checks:** ruff passes; `makemigrations --check` reports no changes (the existing `sales_history` W047 warning remains).
- **Frontend:** 138 passed (was 131).
  - New `src/features/crm/finance.test.tsx` (7 tests): separate figures, incomplete labels, no currency assumed, notes with suspected-test impact, payments summary.
  - `Crm.test.tsx` updated to the new API shape.
  - ESLint, Prettier, `tsc` and the production build pass. The build's chunk-size warning was already present.
- **Permissions unchanged.** The existing permission tests pass. Agents additionally lose `collected_amount`, `receivable_amount` and the value flags.
- **Database and integration tests:** BLOCKED. The run stops with the explicit BLOCKED message.

## 6. Isolated PostgreSQL integration testing plan
**Suite.** The suite is `backend/apps/channel_sync/tests/test_integration_postgres.py` (tags `integration`, `cloud`), with the fixture `channel_fixture.py`.
- Each test builds a synthetic channel database from the mirror specification and installs the **proposed capture SQL unchanged**.
- Django creates the CRM test database and applies **every migration from zero**, including M12. This also validates the migration chain on clean PostgreSQL.
- After every scenario:
  - the totals by order and payment status must equal the source;
  - the Option A confirmed value computed from the source rows must equal the reports.

| Scenario | Tests |
|---|---|
| Trigger correctness | insert, update, no-op update, delete, changed key, origin tag; truncate → full re-read |
| Concurrent and long-running transactions | open transaction across window cut-offs (cursor never passes it); 4 writers + 2 consumers |
| Worker crashes and outages | crash inside a window (rollback, retry applies all); CRM outage catch-up; unreachable channel → back-off → pause → resume |
| Idempotency, duplicates, ordering, cursor | replayed window changes nothing, no duplicate, last write wins; 5,000 transactions in bounded windows with a rising cursor |
| Snapshot-to-live cut-over | owner snapshot never live; capture installed; reconcile records `catch_up`; live consumption |
| Reconciliation races | reconcile ∥ consume: busy, no rewind, no false `unexplained` |
| Customer conflicts | linked phone change → one conflict per value; account deletion → unlink + conflict |
| Missing triggers and schema changes | dropped trigger, disabled trigger, incompatible type → immediate pause; resume and recovery |
| Change-log retention and recovery | purged log → `reconciled` with `retention_gap` evidence; mass deletion refused |
| Financial accuracy | Option A, receivables, collections, return without refund, later payment; Kent WNL never from order totals |
| Least privilege | reader cannot insert, update, delete, create or read non-allow-listed columns; owner credentials refused for recurring use |
| Latency under load | 500 orders with a 1 s consumer; p95 per window ≤ `FTEC_IT_LATENCY_P95_MS` (default 10,000) |

**Environment proposed.** It uses the existing architecture: Neon, the existing project and plan. **Not provisioned.**
1. **CRM test branch.** A child branch of the CRM project, on its own endpoint. Set `FTEC_TEST_DATABASE_URL` and `FTEC_TEST_DATABASE_NEON_*`; the settings already refuse the development branch.
2. **Two channel test databases, one per channel.** Each is a branch whose `neondb` database the test owner can use to create tables, triggers, schema `crm_sync` and the role `crm_sync_reader`. The role password comes from the reader URL.
   - Set `FTEC_TEST_KENT_WNL_OWNER_URL`, `FTEC_TEST_KENT_WNL_SYNC_URL`, `FTEC_TEST_KENT_FINE_TOUCH_OWNER_URL` and `FTEC_TEST_KENT_FINE_TOUCH_SYNC_URL`.
   - `config.settings.test` refuses any endpoint equal to a shared channel or CRM endpoint.
   - In tests, the channel URLs come only from these variables.
3. **Runner.** The current workstation or CI with Python 3.14 and the backend virtual environment. **No Redis, Celery worker or VPS is needed**: the engine is called directly.
4. **Command:**
   ```
   python manage.py test apps.channel_sync.tests.test_integration_postgres --settings=config.settings.test --tag=integration
   ```
   The run takes about 30–60 minutes, mostly the 5,000-transaction test (`FTEC_IT_LOAD_TRANSACTIONS`).
5. **Optional second stage**, with the channel owners' approval: install the capture SQL on copy-on-write branches of the **real** channel projects. This validates the triggers against the real schemas and data volume. The schemas are already verified compatible read-only.

**Additional cost.**
- No new subscription or service.
- Three Neon branches on the existing plan:
  - storage is copy-on-write, and an empty CRM test database plus synthetic channels stay in the megabytes;
  - compute is billed only while endpoints run (they auto-suspend), about 1–2 compute-hours per run.
- The exact charge depends on the account's current Neon plan and its branch and compute allowance. Check it in the Neon console before approval.
- Delete the branches after use.

## 7. Migrations and permissions
| Item | Where | State |
|---|---|---|
| Financial rules | none: read-only SQL in `apps/business/finance.py` | No migration needed. No API or screen reads the pre-rule sums still in `unified.customer_directory`. |
| M12 `channel_sync.0002_hardening` | central CRM | Prepared, **not applied**. Needed before any live run. |
| Capture SQL (schema `crm_sync`, triggers, functions, role `crm_sync_reader` with column-level SELECT) | each channel database | Generated, **not installed** (E1/E7/E9). Owner and channel-team authorisation required. |
| Reader URLs `FTEC_KENT_WNL_SYNC_URL`, `FTEC_KENT_FINE_TOUCH_SYNC_URL` | CRM worker environment | Not set |
| Test branches and URLs (§6) | Neon | Not provisioned. Needs separate authorisation. |
| CRM application roles (M7) | central CRM | Deferred (unchanged) |

## 8. Remaining production activation blockers
1. The isolated integration suite has not run (§6).
2. M12 is not applied.
3. Capture SQL and reader roles are not installed on either channel (E1, E7, E9).
4. No Redis/Celery worker runs the 10 s schedule (T010; infrastructure not authorised).
5. Business decisions §3, especially the suspected test records that make up all current channel orders.
6. Latency and retention targets, and the channel purge job (E9).
7. **Two-way only:** the outbound channel API (E3) and outbound conflict handling are not built.

## 9. Readiness decisions
- **Inbound synchronisation: NO-GO.**
  - Financial reporting is now correct and reconciled for the current data.
  - The live path has not been verified on PostgreSQL, M12 is not applied, and capture and reader roles are not installed.
  - Next gate: authorise §6, run the suite, then apply M12 and install capture under the guarded procedure.
- **Bidirectional synchronisation: NO-GO.** Everything above, plus outbound delivery (E3) and outbound conflict resolution, which are not built.

## 10. Changes in this phase and scope compliance
**Backend**
- New:
  - `apps/business/finance.py`;
  - `apps/business/tests/test_finance_offline.py`;
  - `apps/channel_sync/tests/channel_fixture.py`;
  - `apps/channel_sync/tests/test_integration_postgres.py`.
- Changed:
  - `apps/business/selectors.py`: every financial query uses the rules.
  - `apps/business/api/views.py`: amount redaction.
  - `apps/business/api/serializers.py`: `financial_class` filter.
  - `apps/channel_sync/monitoring.py`: same rules.
  - `config/settings/test.py`: isolated channel URLs and the shared-endpoint guard.

**Frontend**
- New: `src/features/crm/finance.tsx` and `finance.test.tsx`.
- Changed:
  - `src/features/crm/api.ts`: schemas.
  - `src/features/crm/components.tsx`: no default currency; suspected-test badge.
  - `src/lib/format.ts`: no default currency.
  - `src/pages/crm/DashboardPage.tsx`, `SalesPages.tsx` and `CustomersPages.tsx`.
  - `src/i18n/locales/{en,ar}/common.json`.
  - `src/pages/Crm.test.tsx`.

**Documentation**
- This checkpoint and [central-crm-financial-reporting.md](../schema/central-crm-financial-reporting.md).
- Updated: B040 (§13, §14, §15), T028 (§15, §16), API_CONTRACTS §6/§6.1, ENVIRONMENTS (test variables), the hardening checkpoint (decisions), and the BRD, TDR and Engineering indexes.

**Scope compliance**
- No writes to channel databases or the shared CRM: all queries ran in read-only transactions, and the fingerprint is identical.
- No historical record changed and no import repeated.
- No migration applied or created.
- No trigger, role, Neon project or branch created.
- No customer or product merge, and no test-record classification.
- No infrastructure or VPS change, and no activation.
- No commit, push, merge, reset, branch switch or deployment: the branch is still `ktisha` at `7d83693`.
- Unrelated functionality is unchanged, and the full offline suites pass.

## Log
- 2026-12-16: checkpoint created. Financial rules implemented and reconciled (34/34); integration suite and environment plan prepared; documentation updated.
