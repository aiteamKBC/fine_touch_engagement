# Integrated CRM implementation: progress checkpoint (2026-12-15)

Owner prompt: "Fine Touch Engagement Center — Integrated CRM Implementation". The owner asked for this checkpoint on 2026-12-15, after two automatic context compactions. It records the verified state so work can resume in a fresh context. **Status: COMPLETE for every unblocked item (2026-12-15, resumed by the owner prompt "Continue the implementation … from the saved checkpoint").** Remaining items are external dependencies (§5).

Governing: [B040](../../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md) (Approved, D1–D16), [T028](../../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md) (Accepted), B039/T027 (historical import, closed), AGENTS.md §5 and §7.

## 1. Authorised scope and restrictions (from the owner prompt)

| Authorised | Not authorised |
|---|---|
| A one-time initial snapshot from both channel databases using the existing connections, in enforced read-only transactions | Any write to an external database; installing triggers, functions, schemas or roles there |
| A synchronisation engine and worker built and prepared for Redis/Celery | Owner credentials for recurring synchronisation |
| Business APIs and services, a complete bilingual CRM frontend, and a local preview against the central CRM database | Repeating the historical Excel import; modifying imported historical records or the 179 held rows |
| Narrowly scoped CRM-side M7 roles and grants, where safe | Broad privileges; changing unrelated roles; new Neon projects or branches |
| Non-destructive tests, with defects fixed and the tests rerun | Destructive tests; artificial business records in the shared database |
| Updating docs (AGENTS.md §7, BRDs/TDRs/ERD/Engineering) | Approving open privacy, retention or business rules; VPS access; external repositories; commit, push, merge, rebase, reset, branch switches or deployment |

## 2. Completed and verified

**Database (central CRM only, guarded procedure, each change rehearsed in a rolled-back transaction):**
- Migrations `crm.0007` (channel provenance, the `suspected_test_record` review reason, contract 2.3.0), `unified.0002` (detail views `channel_product_detail`, `quote_request_detail`, `sale_contact`, `sale_event`), `business.0001` and `business.0002` (seven `business.*` permissions, granted to the agent and super_admin groups).
- `migrate --check` reports no pending migrations.

**Initial snapshot (one-time, existing connections, `default_transaction_read_only=on` and a verified read-only transaction):**

| Source | Run | Rows | Notes |
|---|---|---|---|
| Kent Fine Touch | 1 failed (connection option rejected by the pooler; nothing written), 2 succeeded | 2,739 | products 222, variants 259, images 2,183, accounts 3, addresses 1, orders 8, order items 8, payments 8, order events 46, contact messages 1 |
| Kent WNL | succeeded | 1,701 | products 335, types 7, collections 26, finishes 26, product finishes 335, set components 334, images 604, orders 1, order items 1, shipping zones 27, quotation requests 2, reviews 3 |

- **Integrity:** every table matched. Recomputing the hashes from the mirror values found 0 mismatches. Re-applying the snapshot changed nothing (0 inserted, 0 updated). There are no unmapped statuses.
- **Sales (`unified.sale`):**
  - Kent Fine Touch: 8 orders (1 completed/paid 2,500; 1 completed/unpaid 16,000; 1 returned/paid 16,500; 5 cancelled 66,044).
  - Kent WNL: 1 order (completed/unpaid 8,520).
  - Historical: 555 sales, 3,571,381.18, **unchanged**.
- **Payments:** Kent Fine Touch collected 19,000 (2 payments).
- **Media:** Kent Fine Touch images resolve to their absolute CDN addresses. Kent WNL media (604 images, 1 3D model, 3 PDFs) stay **unresolved** until its media base address is confirmed (E2); the screens show "image unavailable".
- **Identity resolution (D3):** 1 customer was created (source `kent_fine_touch`); a second account with the same phone was linked to it. 6 records went to review as suspected test records. CRM customers: 525. A rerun has nothing pending.
- **Product matching (D11):** 6 proposed master products with suggested links, all awaiting staff confirmation. Nothing was confirmed automatically.

**Preservation (read-only fingerprints, 2026-12-15, compared with the baseline taken before `crm.0007`):**
- `sales_history.import_batch`, `source_file`, `source_row` (857, including the 179 held rows) and `sale` (555) are byte-identical.
- The 524 pre-existing customers and their contact points, events and lifecycle transitions are identical.
- `leads_opportunity`, `calls_*` and `accounts_user` are identical.
- No external reference was attached to a historical customer.

**Backend code (offline tests: 453 passed before the business app was added):**
- `apps.channel_sync`:
  - read-only source sessions (owner role refused for recurring sync);
  - snapshot, reconcile and incremental consume (txid window, cursor, retention-gap and TRUNCATE handling, mass-tombstone guard);
  - identity resolution and product matcher;
  - transactional outbox for customer commands (stays pending while no channel API exists);
  - Celery tasks and beat entries;
  - the `channel_sync` management command.
- The capture SQL fix (`to_jsonb(NEW) = to_jsonb(OLD)`) was regenerated into the channel installation scripts. It is **prepared, not installed**.
- `apps.crm.review_services`: identity review, master catalogue and test-record decisions.
- `apps.business`: selectors, services and the `/api/v1/crm/` endpoints, with server-side channel filtering and permissions; agents receive no sales amounts.
- An API smoke test as the real Super Admin and agent, inside a rolled-back transaction, passed (statuses, 403s, `invalid_channel`, detail endpoints).

## 3. Work completed after resuming (2026-12-15)

- **Agent permissions verified against the real data** (`.local/phase4/agent_leak.py`, rolled back, counts only): every agent-accessible response scanned recursively for sales-amount fields; 10 Super Admin screens and 3 decision endpoints answer 403 to the agent. **Defect fixed:** `GET /crm/customers/{id}/sales/` returned order amounts to agents; amounts are now removed (orders and statuses stay visible, D13). The `customer_profile` fix is confirmed. 0 failures.
- **Backend tests added:** `apps/business/tests/test_api_offline.py` (21) and `apps/channel_sync/tests/test_engine_offline.py` (34).
- **Frontend:** `src/pages/Crm.test.tsx` (13 tests: role navigation, the channel selector, data display, channel-switch feedback); `plainText` tests in `src/lib/format.test.ts`.
- **Defects fixed:**
  - `SearchBox` set state inside an effect (lint);
  - zod intersections `figuresSchema.and(...)` threw "Unmergable intersection" for decimal-string amounts (now `.extend`);
  - "Data review" stays highlighted on every review tab and "Products" on the master catalogue (`NavItem section`, with `aria-current`);
  - payment methods grouped case-insensitively (`COD`/`cod`);
  - quotation details: translated labels, nested lists, never raw JSON;
  - Kent Fine Touch product descriptions contained HTML shown as raw tags: converted to plain text (`plainText`, never rendered as HTML);
  - while a new channel or filter loads, the previous figures stayed on screen under the new selection without any sign: the CRM frame now dims the content, sets `aria-busy` and shows "Updating…".
- **Live verification in a real browser** (headless Chrome over the DevTools protocol, `.local/phase4/browser_check.mjs`, through `.local/phase4/preview_harness.py`: the built app, with every API GET answered by the real views as the real Super Admin or agent inside a READ ONLY transaction that is rolled back; writes refused; no session, login or audit row created). Every CRM screen (18 for the Super Admin, 9 for the agent) in Arabic and English: no error alerts, no raw translation keys, no `NaN`/`undefined`, 0 console errors.
  - Dashboard figures reconcile with the database: All channels 564 orders, order value 3,680,945.18 (= 3,571,381.18 historical + 101,044 Kent Fine Touch + 8,520 Kent WNL), confirmed 3,599,978.52; Kent Fine Touch confirmed 18,500, returns 16,500, collected 19,000; Kent WNL 8,520.
  - Sales list per channel: 564 / 8 / 1; the choice persists across screens and visits.
  - Agent: no sales or payment amounts on any customer screen; Super Admin screens redirect to the agent workspace.
  - Kent Fine Touch images load from the CDN; Kent WNL media show "image unavailable" (E2).
  - Harness artefacts, not defects: the agent workspace shows an error in the harness only, because its presence heartbeat writes and the harness refuses writes.
- **Owner preview:** Django on `127.0.0.1:8000` and Vite on `localhost:5173` (proxying to Django) are running with the current code; sign in normally.
- **M7 roles: deferred** with reasons ([database.md §27](../database.md#27-database-access-and-least-privilege)).
- **Documentation updated:** AGENTS.md §7; B040 §14 and T028 §15 with revision history; BRDs/INDEX and TDR/INDEX; master ERD (M9–M11, M7); `database.md` (migration record, schema status, M7); API_CONTRACTS.md §6; synchronisation doc (§7, §9, §10, new §10a); capture README; ENVIRONMENTS.md and `.env.example` (variable names only).

## 4. Test results and open defects

- Backend offline suite: **508 passed**, 1 skipped; ruff check and format clean. Database tests: **BLOCKED** (no isolated test database; never run against the shared database).
- Frontend: **128 passed**; ESLint, Prettier, typecheck and production build pass (only the existing large-chunk advisory). Vitest must run from an upper-case `D:` path on this workstation (a lower-case `d:` loads Vitest twice; environment only).
- Links in the changed documents: 0 broken. Personal-data scan of the new code and docs: no real data.
- Open defects: none known.

## 5. External dependencies (blocking only the named feature)

| Item | Blocks |
|---|---|
| Channel-side capture installation and reader roles (E1, E7, E9; separate owner authorisation) | Live synchronisation. Both sources are `not_installed`, disabled, with no cursor. Recurring sync also needs the reader URLs `FTEC_KENT_*_SYNC_URL`. |
| Redis and a Celery worker host (T010; not on Windows) | Scheduled synchronisation and reconciliation |
| Kent WNL media base address (E2) | Kent WNL images, 3D models and PDFs |
| Channel customer APIs (E5, E6) | Outbound customer creation and updates (0 commands queued) |
| Quotation assignment rule | Assignment: requests stay visible to authorised reviewers |
| Retention and privacy policy (D9, B025, B016) | Retention of mirrored personal data |

## 6. Safety verification (final, 2026-12-15)

- **External databases:** after the authorised one-time snapshot, no session was opened on either channel database. No trigger, function, schema or role installed; both `sync.source` rows `not_installed`, disabled, no cursor; sync runs unchanged (Kent Fine Touch 1 failed + 1 succeeded snapshot, Kent WNL 1 succeeded); 0 outbound commands.
- **Historical and existing records:** a read-only fingerprint of 16 tables plus two distributions taken at the end is **identical** to the one taken at the pause (857 source rows: 555 imported, 179 needing review, 123 excluded; 555 sales; 525 customers). Nothing persisted during this continuation: every live check ran read-only or rolled back.
- **Tests:** no destructive or data-creating test against the shared database (the attempt to run the database-tagged tests was refused by the session guard, and none ran).
- **Roles:** non-system role count unchanged (2); M7 not applied.
- **Repository and infrastructure:** no commit, push, merge, rebase, reset or branch switch (HEAD `7d83693`, branch `ktisha`); no deployment, VPS access, Neon project or branch. `frontend/dist` and `.local/` are git-ignored.
