# Shopify commerce (B049 / T037): validation report

**Date:** 2026-12-30.
**Scope:** local implementation of [B049](../../BRDs/B049-shopify-commerce-integration.md) and [T037](../../TDR/T037-shopify-commerce-integration-architecture.md), validated with mocked Shopify payloads and synthetic data only.
**Verdict (updated after the finalisation run, §9):** **ready to deploy with Shopify switched off** (once the owner authorises the commit, the deployment and the five migrations; seven with the former store's historical import, §10); **not ready for activation** until SH-1 to SH-3 and SH-10 are decided and the setup prerequisites exist ([shopify-setup.md](./shopify-setup.md)). The B042 lifecycle refresh fix (§9.1) is independent of Shopify and should be deployed with this release.

## 1. Environment
- **Database:** disposable container `ftec-shopify-validate` (`postgres:18.7`, `127.0.0.1:55434`, data in tmpfs, synthetic data), approved by the owner on 2026-12-30 as a one-off exception to cloud-first (ENVIRONMENTS §5). Removed at the end of the validation.
- **Process isolation:**
  - runs used a mirror of `backend/` under `.local/shopify_validate/current/`, with a loopback-only socket guard;
  - `.env` was never loaded, and every `FTEC_SHOPIFY_*` variable was stripped from the environment;
  - no shared or production database, real Shopify store, Meta, n8n or external service was contacted.
- **Browser:**
  - runserver on `127.0.0.1:8766`, Vite on `localhost:5176`, headless Chrome on `9334`;
  - a separate `ftec_e2e` database in the same container;
  - the simulated Shopify provider, and throwaway client secrets generated for the run.

## 2. Migrations
| Check | Result |
|---|---|
| Forward from empty (all apps, including `shopify.0001`, `shopify.0002`, `crm.0011`, `unified.0007`) | ✅ |
| Rollback: `unified` to 0006, `shopify` to zero, `crm` to 0010 | ✅ (after fix D1) |
| Re-apply forward | ✅ |
| Final state | Registry row `shopify` / `sales_channel` / inactive; 18 status-map rows; contract 2.7.0; 12 `src_shopify` tables; 16 no-delete triggers |
| `makemigrations --check --dry-run` | No changes detected |
| `manage.py check` | No issues |
| Repeated after the final formatting pass, on a fresh database | ✅ |

## 3. Tests
| Suite | Result |
|---|---|
| `apps.shopify` (offline 25 + database 32) | **57 / 57 OK** |
| Full backend regression (1,697 tests, isolated database) | **No new failure.** The remaining failures are the existing set from the omnichannel baseline (same test names). Five concurrency tests that failed at baseline passed in this run (flaky) |
| `business.tests.test_business_actions_offline` | OK (after fix D3) |
| `business.tests.test_exports_offline` | OK, once the frontend `crm.source.shopify` label existed |
| Frontend Vitest (PowerShell) | **41 files, 464 / 464** (Shopify: 17) |
| Frontend typecheck, lint, format, build | All pass (only the existing chunk-size warning) |
| Backend `ruff check .` and `ruff format --check .` | All pass |

**Database scenarios covered by `test_shopify_db.py`:**
- **Webhooks:**
  - 404 while off (switch or approval);
  - 401 for a bad signature, another store's secret (store isolation), an unknown store, or a store switched off or disabled;
  - the previous secret accepted during a rotation;
  - 413 and 400;
  - exactly-once storage per store (the same webhook ID from another store is separate);
  - retry and backoff, reprocess, and ignored topics.
- **Orders and finance:**
  - one sale per order across repeated topics;
  - stale updates ignored;
  - shipped orders stay open, and only carrier delivery is a confirmed sale;
  - cancellation, full refund (returned), and a refund counted once;
  - cash on delivery recorded, not verified, and eligible for D-A staff verification;
  - a gateway payment verified only after the GraphQL Admin API confirms the gateway is not manual, and the confirmation kept on later webhooks;
  - a deleted order kept and marked removed;
  - rows cannot be deleted.
- **Identity:**
  - one CRM customer per phone across two stores;
  - a guest order linked by phone, with the sale showing the customer;
  - an email conflict goes to review;
  - website cycles never resolve Shopify identities;
  - lifecycle with the switch on: only a carrier-delivered order makes the customer a customer.
- **Reporting:** the store report keeps stores apart.
- **Synchronisation:**
  - an idempotent import;
  - reconciliation uses the cursor;
  - a failing provider records a failed run and keeps the cursor;
  - synchronisation is refused while off.
- **Privacy:** redaction blanks personal fields, keeps amounts, and survives later updates; app uninstall switches the store off.
- **Abandoned checkouts:**
  - no automatic follow-up;
  - the manual follow-up needs both permissions and is idempotent;
  - the checkout appears in Customer 360;
  - agents receive no checkout amounts.
- **Administration:**
  - activation is refused without the approval outside `test`, and switching off never needs it;
  - activating a store shows the channel;
  - endpoint permissions;
  - no secret in responses;
  - duplicate stores refused;
  - the payload purge.

## 4. Browser checks (synthetic seed: 2 active stores, 1 disabled, 5 orders, 2 checkouts, 1 failed event, 1 privacy request)
| # | Check | Result |
|---|---|---|
| S1 | Stores page in English and Arabic: three stores with status, health and translated reasons; no codes or IDs in Arabic | PASS |
| S2 | Received updates tab shows the failed event with "process again" | PASS |
| S3 | Privacy requests tab shows the open data request | PASS |
| S4 | Abandoned checkouts list, manual follow-up created, "Followed up" badge | PASS |
| S5 | Store report (en/ar). Alpha: 3 orders, 1 confirmed sale of EGP 1,500 (carrier-delivered), 1 cancelled, EGP 2,400 gateway-verified. Beta: 2 orders, both open, 0 confirmed (shipped only). Campaigns `winter_beds` and `new_year` | PASS, figures exactly as seeded |
| S6 | Customer 360: one customer with the orders of both stores; correct order and payment statuses (cash on delivery unpaid and outstanding; gateway payment verified); abandoned checkouts section. An agent receives no amounts | PASS |
| S7 | Shopify in the channel selector; sales list filtered to Shopify; dashboard with the Shopify filter | PASS |
| S8 | Agent: no Shopify navigation, stores page refused | PASS |
| — | Overflow at desktop and mobile widths; browser console errors | None |

Screenshots (desktop and mobile, 26 files): `.local/shopify_validate/e2e/screens/` (git-ignored). Harness: `.local/shopify_validate/e2e/` (`prepare.ps1`, `run_e2e.ps1`, `e2e_seed.py`, `steps/shopify.mjs`).

## 5. Defects found and fixed during validation
| # | Defect | Fix |
|---|---|---|
| D1 | The `crm.0011` reverse tried to delete the registry row, which the delete trigger forbids | The reverse now sets the row inactive (registry rows are permanent) |
| D2 | Linking a Shopify identity wrote a `sync.identity_baseline` row that references the website `sync.source` registry, which has no Shopify row. Every Shopify link would have failed at commit | `channel_sync.identity.save_baseline` skips explicit-only sources; website behaviour unchanged. Identity-change detection for Shopify is open (SH-9) |
| D3 | The Shopify gateway flag added an alias to the payment query and broke an existing SQL-shape test | The query uses the unaliased table name; existing SQL text unchanged |
| D4 | `customers/{id}/checkouts/` sent checkout amounts to agents (found by the frontend review) | The backend strips amounts and line prices without `business.view_sales`, and a test was added |
| D5 | The follow-up serializer took an integer owner ID; user IDs are UUIDs | UUID field |

## 6. Findings not changed (for the owner)
- **Pre-existing production defect, outside B049 (fixed in the finalisation run, §9.1).** `channel_sync.identity._live_identities` still expects five columns, but B042 (commit `7eb540d`) removed the `local_origin` column from the identity queries. `detect_changes` therefore raises on any linked identity. The website cycle catches the error, so the lifecycle qualification that follows each website synchronisation cycle is skipped in production. A separate owner-approved fix is recommended.
- **Existing tests behind the code:**
  - `crm.vocabulary.CONTRACT_VERSION` is still "2.4.0", while the database contract is 2.6.0 in production and 2.7.0 with B049;
  - the `crm.0010` reverse has the same delete-trigger issue as D1.
- **"All websites" includes Shopify** (resolved in the finalisation run: relabelled "All online stores"). The existing scope means "every sales channel", so Shopify sales are included under "All websites" in the channel selector. Decide whether the label or the scope should change.
- **Manual runs are synchronous** (resolved in the finalisation run: queued to the worker). "Import now" and "Reconcile now" run inside the request; the hourly background reconciliation is the normal path (T037 §14).
- **Label inconsistency** (resolved in the finalisation run: "Shopify" in both languages). The channel selector shows the registry's Arabic name "شوبيفاي", while source badges show "Shopify" in both languages (as the export test requires). A naming decision is needed.
- **Missing Customer 360 labels.** The `quotation`, `reservation` and `service_case` activity entries have no labels (existing gap, found by the frontend review).

## 7. Changed files (B049)
**Backend, new:**
- `backend/apps/shopify/`: the whole module, including adapters, api, tests and migrations `0001`/`0002`;
- `backend/apps/crm/migrations/0011_shopify_channel.py`;
- `backend/apps/unified/migrations/0007_shopify.py`.

**Backend, modified:**
- `config/settings/base.py`, `config/urls.py`;
- `apps/channel_sync/identity.py`;
- `apps/business/finance.py`, `collection_verification.py`, `financial_actions.py`, `selectors.py`, `export_labels.py`;
- `apps/crm/vocabulary.py`;
- `apps/leads/services.py`.

**Frontend, new:**
- `src/features/shopify/api.ts`, `components.tsx`;
- `src/pages/shopify/ShopifyStoresPage.tsx`, `AbandonedCheckoutsPage.tsx`, `ShopifyReportPage.tsx`;
- `src/pages/Shopify.test.tsx`.

**Frontend, modified:**
- `src/app/routes.tsx`, `AppLayout.tsx`;
- `src/pages/crm/Customer360.tsx`, `CustomersPages.tsx`;
- `src/i18n/locales/en/common.json`, `ar/common.json`.

**Documentation:**
- **New:** B049, T037, `schema/shopify-commerce.md`, `integration/shopify-setup.md`, this report.
- **Updated:** AGENTS.md §7, the BRD, TDR and Engineering indexes, `schema/INDEX.md`, `database.md`, `API_CONTRACTS.md` §13, `ENVIRONMENTS.md`, `SECURITY.md` §6d, `ARCHITECTURE.md` §7c, `DEPENDENCIES.md`, `DECISION_QUEUE.md` (SH-1 to SH-9), and B040 (D-A extension note).

## 8. Open decisions and external dependencies
- **SH-1 to SH-9** ([DECISION_QUEUE](../../BRDs/DECISION_QUEUE.md)).
- **Owner authorisation:** to commit, deploy and apply the four migrations (guarded procedure, ENVIRONMENTS §4).
- **External:**
  - each store's plan (Level 2 protected customer data);
  - a Dev Dashboard app per store;
  - `read_all_orders` approval;
  - the public HTTPS webhook address;
  - the eight unconfirmed Shopify documentation points ([shopify-setup.md §7](./shopify-setup.md)).

## 9. Finalisation run (2026-12-30, owner prompt "Finalize B049 before release")
Same disposable container (`ftec-shopify-validate`, 127.0.0.1:55434, tmpfs, synthetic data), started for this run and removed afterwards; same isolation (mirror copy, loopback guard, no `.env`). Nothing real was contacted.

### 9.1 B042 lifecycle refresh after website synchronisation
- **Cause:** B042 removed the test-sign column from the identity queries, but `channel_sync.identity._live_identities` still unpacked five columns. `detect_changes` raised `ValueError` on every website cycle with a linked identity, and `tasks._after_changes` stopped before `lifecycle.qualify_safely`, so stages were not refreshed after website cycles (the pending marker made each later cycle retry the same failing step).
- **Fix:** read the four columns (no rule changed).
- **Evidence:** `test_lifecycle_refresh_offline.py` (4 tests) and `test_lifecycle_refresh_db.py` (2 tests, isolated database, real mirror rows) pass with the fix; with the former line restored in the validation copy, 5 of them fail with `not enough values to unpack (expected 5, got 4)`, the production error. The existing `test_integration_postgres` scenario that covers this path is skipped without the channel test databases, which is why the defect was not caught.
- **After deployment:** the first cycle per channel records the identity baselines and evaluates the lifecycle; missed stages are recomputed from the mirror.

### 9.2 SH-9: later Shopify identity changes
Implemented with `shopify.0003` (baselines and changes) and the shared rule functions. Database tests (`test_shopify_finalisation_db.py`): first observation records a baseline; a phone change opens one change and re-delivery does not duplicate it; a phone belonging to another customer is the genuine conflict and nothing is re-linked or merged; name and email rules; deleted customer recorded once with the link kept; redaction never a change and baseline blanked; historical sales keep their customer; review API (permissions, 400/409, audit, store count, values never returned).

### 9.3 Manual runs in the background
`POST stores/{id}/sync/` answers 202 with a queued run; tests: run executed by the worker after commit with counts, records and progress; second request refused while active (409 `shopify_sync_busy`); duplicate worker delivery runs once; broker refusal → `queue_unavailable`; switched off while queued → failed with the reason; stale queued (30 min) and stalled (2 h) runs closed, a late finish changes nothing, the store can run again.

### 9.4 Documentation check and adapter changes
Official Shopify documentation read on 2026-12-30 ([setup §8](./shopify-setup.md)). Code changes that followed: the token request is form-encoded; field-level errors (withheld protected fields) no longer fail a run and are counted; query-level errors still fail it. Offline tests: `GraphqlAdapterTests` (3).

### 9.5 Results
| Check | Result |
|---|---|
| Migrations | Forward from empty (including `shopify.0003`), rollback `shopify.0003` → `unified.0006` → `shopify zero` → `crm.0010`, re-apply: all OK; 18 no-delete triggers; run status constraint includes `queued`; registry row "Shopify"/"Shopify", inactive; `makemigrations --check`: no changes |
| Shopify and lifecycle tests (isolated database) | `apps.shopify` and the lifecycle tests: all pass (75 in the first run, then the adapter tests added; included in the full run below) |
| Full backend regression (isolated database) | 1,721 tests; failures 27, errors 35, skipped 24; the 54 failing test names are **identical** to the pre-B049 baseline: **no new failure, none fixed** (§9.6) |
| Backend lint | `ruff check .` passed; `ruff format --check .` 405 files formatted; `manage.py check`: existing W047 only |
| Frontend | vitest 41 files, 474/474; typecheck, lint, format check and production build exit 0 |
| Browser (seeded `ftec_e2e`, desktop and mobile, English and Arabic) | 36 checks, **all passed**, no overflow, no console errors: S1–S8 re-run unchanged; S9 run in progress (step, records, buttons disabled, 409 while active, Arabic); S10 Import now from the screen (outcome with records; in the test environment the worker task runs at commit, so the outcome is shown directly); S11 customer changes (two open — ordinary and genuine conflict — no phone numbers in API or screen, CRM customer keeps the original phone, store count, review from the screen, Arabic without codes, agent refused 403); S12 selector "All online stores" / "جميع المتاجر الإلكترونية" and "Shopify" in both languages |

Screenshots: `.local/shopify_validate/e2e/screens/` (S9–S12 added, 16 files).

### 9.6 Pre-existing test failures (unchanged, not caused by B049)
The same 54 test names fail before and after B049 on the isolated database, in `calls` (26 entries), `crm` (11), `business` (7), `core` (6), `orders` (5), `sales_history` (1), `accounts` (1). Causes seen in the log:
- `TransactionTestCase` teardown cannot flush the database (`cannot truncate a table referenced in a foreign key constraint`, 13) and the following tests then meet leftover rows (duplicate user e-mail, `phone_belongs_to_another_customer`);
- the realtime WebSocket tests need a channel layer and network that the loopback guard blocks (`network down`);
- stale expectations in existing tests (database contract version, an audit field renamed `event_type` → `action`, response shapes, permission expectations `403 != 201`).
They need a separate test-maintenance task; none touches Shopify, identity changes or the lifecycle fix.

### 9.7 Harness finding (for production awareness)
The first browser run reported every linked Shopify identity as changed because the seed and the server processes used different throwaway secret keys: identity hashes are keyed with `SECRET_KEY`. The same applies to the website baselines in production: rotating `DJANGO_SECRET_KEY` would report every linked identity as changed on the next cycle. Recorded in SECURITY §6d; re-baseline deliberately after a rotation.

### 9.8 Changed files in the finalisation
- **Backend, modified:** `apps/channel_sync/identity.py` (fix; `live_identities`, `assess_changes`), `apps/shopify/identity.py`, `sync.py`, `tasks.py`, `services.py`, `selectors.py`, `models.py`, `vocabulary.py`, `ingest.py`, `adapters/base.py`, `adapters/graphql.py`, `api/views.py`, `api/serializers.py`, `api/urls.py`, `apps/crm/migrations/0011_shopify_channel.py` (Arabic name "Shopify"), `apps/business/exports.py` (scope label), `apps/shopify/tests/test_offline.py`.
- **Backend, new:** `apps/shopify/migrations/0003_identity_changes_and_background_runs.py`, `apps/shopify/tests/test_shopify_finalisation_db.py`, `apps/channel_sync/tests/test_lifecycle_refresh_offline.py`, `test_lifecycle_refresh_db.py`.
- **Frontend, modified:** `src/features/shopify/api.ts`, `components.tsx`, `src/pages/shopify/ShopifyStoresPage.tsx`, `src/pages/Shopify.test.tsx`, `src/features/crm/channel.tsx` (comment), `src/pages/Crm.test.tsx`, `src/i18n/locales/en/common.json`, `ar/common.json`.
- **Documentation:** B049 (§4.1–§4.3, §8a, §8b with recommendations, §9, §13, §14), T037 (§5.2, §5.5, §5.6, §13, §14, §16), B042 §14, T030 §16, `shopify-setup.md` (rewritten §2–§8), `schema/shopify-commerce.md`, `database.md`, `API_CONTRACTS.md` §13, `SECURITY.md`, `ENVIRONMENTS.md`, `DECISION_QUEUE.md`, BRD and TDR indexes, AGENTS.md §7 (factual: five migrations, finalisation, SH-10), this report.

## 10. Former Kent Shopify store: historical import (2026-12-30)
Owner prompt on the former Kent Shopify store, 2026-12-30 ([B049 §4.9](../../BRDs/B049-shopify-commerce-integration.md), [T037 §7a](../../TDR/T037-shopify-commerce-integration-architecture.md); procedure and aggregate figures: [shopify-history-import.md](shopify-history-import.md)). Same disposable container and settings as above; **synthetic data only**. The real exports were parsed **offline** (files-only dry run, no database) and never loaded into any database.

### 10.1 Results
| Check | Result |
|---|---|
| Migrations `shopify.0004`, `unified.0008` on an empty database: forward, rollback of the seven Shopify-related migrations (`unified.0008` → `0007`, `shopify.0004` → zero, `crm.0011`), re-apply | OK; `makemigrations --check`: no changes |
| Rollback of `shopify.0004` while a closed store exists | Refused by the status check (transaction rolled back, nothing changed). Expected: documented in T037 §14 |
| History tests (`apps.shopify.tests.test_history_offline` 15, `test_history_import_db` 20) | Pass |
| `apps.shopify`, `apps.unified`, `apps.sales_history`, `apps.channel_sync` | 319 tests: OK in the main run. A later re-run had one failure in `sales_history` (`test_overlapping_workbook_adds_nothing`), which is one of the 54 pre-existing failing tests (§9.6) and passes or fails depending on leftover rows |
| Full backend regression | 1,755 tests; failures 27, errors 35, skipped 24. **The same 54 failing test names as before B049 (§9.6); no new failure** |
| Backend `ruff check`, `ruff format --check`, `manage.py check`, `makemigrations --check` | Clean (the one `check` warning is the existing `sales_history` `nulls_distinct` warning under the test settings) |
| Frontend (vitest 475/475, typecheck, lint, Prettier, build) | Pass; new test: a closed store shows "Closed (history only)" with no activation, switch or synchronisation controls |
| Browser check | Not run for this change (the closed-store screen is covered by the component test above) |

### 10.2 Scale test (synthetic exports at the real store's size)
Generator `.local/shopify_validate/gen_scale.py`: 220 customers, 213 products (250 variants, 1,102 images), 169 orders, 301 transactions, 14 abandoned checkouts and 12 discounts. Three orders were planted on the synthetic register customers.
- **Dry run with the database:**
  - 166 orders to import (768,100.00);
  - **2 linked** to existing register sales (1,500.00);
  - **1 held** as a possible existing sale (2,000.00);
  - every other record created;
  - the paid orders reconcile with their successful transactions.
- **Execution** (about 30 s, one transaction) reconciled exactly:
  - 220 customers, 213 products, 250 inventory levels, 12 discounts, 14 checkouts;
  - 166 unified sales (768,100.00);
  - 269 unified payments.
- **In the unified views:**
  - Shopify sales 166, **0 confirmed** (no carrier delivery evidence);
  - fulfilled orders shown as open, cancelled orders as cancelled;
  - payment references empty for synthetic transaction IDs;
  - all 213 products hidden, not purchasable, unpriced, `not_tracked`;
  - the 4 non-Shopify synthetic sales unchanged.
- **Identity:**
  - 174 customers created and 2 linked (one with a different name);
  - 57 sent to identity review (no phone);
  - baselines recorded for 176.
- **Re-runs:**
  - executing the same digest again is refused (`shopify_history_already_imported`);
  - a new dry run plans every record `unchanged`, with the same 2 linked and 1 held.
- **Review:** the held order resolved as `import` was written and audited.
- **Revert:**
  - tombstoned 220 customers, 213 products, 250 levels, 12 discounts, 14 checkouts and 167 orders (including the order imported after review);
  - Shopify sales back to 0, other sales unchanged;
  - a second revert is refused (`shopify_history_batch_not_completed`).

### 10.3 Defects found and fixed
1. **Repeat refused with the wrong reason.** Re-executing an already executed digest reported "plan mismatch" (after the import the files plan as `unchanged`, giving another digest). It now recognises the executed digest first and reports "already imported". Test added.
2. **Reconciliation ignored held orders imported later.** `--reconcile` reported a difference after a held order was resolved as `import`. Resolving now adds the order to the batch's expected figures, reconciles again (rolling the decision back on any difference) and counts `resolved_imports`. Test added.
3. Earlier during development (before the main run): order matching ignored register sales because their channel code is empty; revert tried to delete CRM product links and masters (forbidden), so it now rejects and retires them; and a fixture date and an expected sale-key prefix were wrong.

### 10.4 Not validated here
- The database-checked dry run against the central CRM database (SH-11), so the real overlap figures are offline estimates only.
- Execution with the real exports (SH-12).
