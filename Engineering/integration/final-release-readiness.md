# Final release readiness — Omnichannel, Shopify and historical data (B045–B049)

| Field | Value |
|---|---|
| **Date** | 2026-12-30 |
| **Approval basis** | Owner prompt "Final Omnichannel, Shopify & Historical Data Release Readiness — B045–B049", 2026-12-30 (SH-14 approved, AGENTS.md updates approved, one-off disposable local database approved) |
| **Governing** | B041–B049, T029–T037; B039/B040 financial and catalogue rules; B044/T032 (navigation) |
| **Status** | **Implemented and validated locally on synthetic data. Not committed, not deployed, no production access.** Every external integration switch is off |

This is the release document for the owner-run deployment. Detailed evidence: §6, and the earlier reports ([omnichannel](omnichannel-validation-report.md), [Shopify](shopify-validation-report.md)). Aggregate figures only; raw customer exports stay in `.local/`.

## 1. Why the Shopify and social media sections were not visible

**Cause:** every menu item and route is gated by a **permission**, never by an integration switch (`frontend/src/app/AppLayout.tsx`, `routes.tsx`). The permissions `messaging.*` and `shopify.*` are created and granted to the roles by the migrations `messaging.0002_integrity_and_seed` and `shopify.0002_integrity_and_seed`. A local run against the shared database, where those migrations are deliberately not applied, therefore has no such permission: the menu hides the sections, and their tables do not exist either.

**Resolution:** nothing in the application hid the modules because integrations are disabled; no gate was changed. Once the migrations are applied (deployment step §5.1), a Super Admin sees every section, and the pages show their connection status and empty states. For local demonstration and testing, the harness in `.local/final_validate/e2e/` creates a disposable database with every migration and synthetic data (§6). In addition, navigation was regrouped so the sections are easy to find (§2).

## 2. Screens and navigation paths

Navigation groups (B044, revised 2026-12-30): **My work · Customers · Sales · Conversations and social media · Online stores · Finance · Products · Management and reports · Administration**. Super Admin view; agents see the subset their permissions allow.

| Group | Screen | Path | Who |
|---|---|---|---|
| My work | My work | `/work` | all employees |
| My work | Sales workspace | `/crm/workspace` | employees handling customers |
| My work | Agent desk, My calls | `/agent`, `/agent/calls` | when telephony is configured / call handlers |
| Customers | Customers, Customer 360 | `/crm/customers`, `/crm/customers/<id>` | business.view_customers |
| Customers | Service cases | `/crm/cases` | service desk |
| Sales | Orders, Quotations, Reservations | `/crm/orders`, `/crm/quotations`, `/crm/reservations` | sales desk |
| Sales | Opportunities, Quotation requests | `/crm/opportunities`, `/crm/quotes` | business.view_quotes |
| **Conversations and social media** | Unified inbox (Messenger, Facebook comments, Instagram, WhatsApp, Lead Ads conversations; assignment, handover, response tracking) | `/inbox`, `/inbox/<conversation>` | conversation handlers (assigned), supervisors (all) |
| Conversations and social media | Social media dashboard (employee and channel performance) | `/crm/social-dashboard` | messaging.view_all_conversations |
| Conversations and social media | Marketing and Lead Ads (campaigns, ad spend, attribution, lead forms) | `/crm/marketing` | messaging.view_marketing |
| Conversations and social media | Messaging channels (connection status, templates, health, deletion requests) | `/operations/messaging` | messaging.manage_channels |
| **Online stores** | Shopify stores (stores, connection status, updates, privacy requests, former store "Closed (history only)") | `/commerce/stores` | shopify.manage_stores |
| Online stores | Shopify report (store-level figures) | `/commerce/report` | shopify.view_reports |
| Sales operations (moved 2027-01-01) | Abandoned checkouts (details; optional follow-up by a Super Admin, never automatic) | `/commerce/checkouts` | shopify.manage_stores |
| Finance | Payments to verify, Sales, Payments | `/finance/verify`, `/crm/sales`, `/crm/payments` | finance / business.view_sales |
| Products | Product catalogue | `/crm/products` | business.view_catalogue |
| Management and reports | Business dashboard, Reports, Team workload, Call operations | `/crm`, `/crm/reports`, `/management/team`, `/operations` | reports / supervisors |
| Administration | Data review, Users, Audit log, System status | `/crm/review/identities`, `/admin/users`, `/admin/audit`, `/status` | Super Admins |

The Global Channel Selector (sales, dashboard, reports) offers: All sources · All online stores · Kent WNL · Kent Fine Touch · **Shopify – Historical** (once the former store's history is imported) · Direct sales · Historical sales.

## 3. Former Kent Shopify store

Runbook, rules and projections: [shopify-history-import.md](shopify-history-import.md). Summary:
- Closed store, history only; never activated or synchronised. B049 stays ready for future stores, all switches off.
- Source label **"Shopify – Historical"**, distinct from the generic historical sales.
- Duplicates: only an order-number identifier links an order to an existing sale; phone, amount and date proximity only **hold** it for review. Customers without a phone go to the identity review queue.
- **SH-14:** eligible fulfilled orders count as owner-approved historical sales (separate audited table), with their payment evidence unchanged.

| Real exports (offline) | Orders | EGP |
|---|---|---|
| All orders | 169 | 1,154,996.68 |
| Eligible for recognition | 110 | 743,097.00 |
| — paid in Shopify (recorded, not verified) | 102 | 680,699.00 |
| — pending (receivables) | 8 | 62,398.00 |
| Projected recognised range (after duplicate review) | 105–110 | 688,497.00–743,097.00 |

**Pending production comparison (SH-11):** the read-only database-checked dry run against the central CRM has not run (production access forbidden). Until it runs, the number of existing customers, held orders, catalogue matches, the exact recognised figures and the plan digest are unknown.

## 4. Migrations

Applied to the central CRM database on 2026-12-30 (§9); prepared and validated together:

| App | Migrations |
|---|---|
| messaging | `0001_initial`, `0002_integrity_and_seed`, `0003_privacy_erasure` |
| leads | `0005_social_channels` |
| crm | `0011_shopify_channel` |
| shopify | `0001_initial`, `0002_integrity_and_seed`, `0003_identity_changes_and_background_runs`, `0004_history_import`, `0005_history_recognition` |
| unified | `0007_shopify`, `0008_closed_shopify_store` |

Order: Django resolves the dependencies; production must already have the B041–B044 migrations (owner confirmation 2026-12-28). All are additive except `leads.0005`, which replaces one CHECK constraint with a superset.

## 5. Procedures (each step needs the owner's approval)

### 5.1 Deployment (everything off)
1. Approve the commit, PR and deployment. Take a Neon snapshot or branch (resource action, owner approval).
2. Deploy as usual (pull, install, build the SPA, restart Daphne, worker and beat). No new dependency.
3. `python manage.py verify_database_target`; `python manage.py migrate --plan` must list exactly the 12 migrations of §4.
4. `FTEC_DATABASE_ACCESS=migration python manage.py migrate`; `python manage.py migrate --check`.
5. Restart the processes. No `FTEC_MESSAGING_*`, `FTEC_META_*` or `FTEC_SHOPIFY_*` variable is set.
6. Verify read-only: `manage.py check` clean; the menu shows the two new groups to a Super Admin; Messaging channels shows provider "not connected"; Shopify stores shows "no store"; `GET /api/v1/messaging/webhooks/meta/` and `POST /api/v1/shopify/webhooks/` answer 404; no outbound connection in the logs.

### 5.2 Rollback
- **Code:** redeploy the previous release; the unused tables are harmless.
- **Schema, before any real conversation, store or history exists:** `migrate unified 0006`, `migrate shopify zero`, `migrate crm 0010`, `migrate messaging zero`, `migrate leads 0004` (validated, §6). Refused by design once a closed store, a social opportunity or messaging data exists: then switch off and redeploy code only.

### 5.3 Historical import of the former store
[shopify-history-import.md §8](shopify-history-import.md): copy the exports to the server's `.local/shopify_data/` → read-only comparison (SH-11) → owner approves the digest (SH-12) → execute → held orders and identity reviews (SH-13) → recognition preview and apply (SH-14) → spot checks → delete the exports. Recovery: `--void-recognition`, `--revert <batch>`.

### 5.4 Meta activation
[omnichannel-release-runbook.md Part 2](omnichannel-release-runbook.md) and [omnichannel-meta-setup.md](omnichannel-meta-setup.md): verified business portfolio; a **separate** Business-type CRM app (the existing n8n WhatsApp chatbot and Meta Comment Bot untouched); system-user tokens per asset; permissions `pages_messaging`, `pages_manage_metadata`, `pages_read_engagement`, `business_management`, `pages_read_user_content`, `pages_manage_engagement`, `instagram_basic`, `instagram_manage_messages`, `instagram_manage_comments`, `pages_show_list` (or the Instagram Login variants), `whatsapp_business_messaging`, `whatsapp_business_management`, `leads_retrieval`, `ads_read`, the Human Agent feature; webhook `https://<host>/api/v1/messaging/webhooks/meta/` with the listed fields; secrets `FTEC_META_APP_SECRET`, `FTEC_META_WEBHOOK_VERIFY_TOKEN`, `FTEC_META_TOKEN_<REF>`; privacy, terms and data-deletion URLs; then the switch order G4–G8 with `FTEC_MESSAGING_LIVE_SENDING` last. Nine Meta points remain to confirm with date and source (setup §11).

### 5.5 Future Shopify stores
[shopify-setup.md](shopify-setup.md): per store a Dev Dashboard app in the Fine Touch organisation (SH-10); read-only scopes including `read_customer_merge` and `read_all_orders` (SH-4); Level 2 protected customer data, all four fields (Grow plan or higher, SH-2); webhook subscriptions in the app configuration to `https://<host>/api/v1/shopify/webhooks/` plus the three mandatory privacy topics; secrets `FTEC_SHOPIFY_CLIENT_ID_<REF>` / `FTEC_SHOPIFY_CLIENT_SECRET_<REF>`; `FTEC_SHOPIFY_ACTIVATION_APPROVAL`, `FTEC_SHOPIFY_PROVIDER=graphql`, a running worker, then sync and webhook switches (SH-1). The former store can never be activated.

## 6. Validation evidence (disposable local database, synthetic data)

All results below come from a disposable PostgreSQL 18 container on `127.0.0.1` (tmpfs, synthetic data only, network guard, `.env` never loaded), created for this validation and removed afterwards. **This is synthetic local validation. It is not acceptance against real Meta accounts, real Shopify stores or production data**, none of which was accessed.

### 6.1 Migrations
- Fresh database: every migration applied (exit 0).
- Recovery: the 12 pending migrations (§4) rolled back to the production state, re-applied, and `makemigrations --check` reported no changes.

### 6.2 Automated tests
| Suite | Result |
|---|---|
| Backend, normal project mode (`config.settings.test --exclude-tag=cloud`) | **1,369 tests OK** (1 skipped) |
| Backend, full suite on the disposable database | 1,759 tests; 54 distinct failing names in the run, of which one was new (export labels lacked the historical-recognition label) and was fixed and re-tested (`apps.shopify` and the export tests: 132 OK). **53 pre-existing failures remain** (§6.3) |
| `apps.shopify` including the history import and SH-14 recognition | OK; new tests cover the order-number link, the probable-duplicate hold, recognition preview and apply, void and revert, and refusal for an open store |
| Frontend (vitest) | **476/476** |
| Typecheck, ESLint, Prettier, production build | All pass |
| Backend Ruff check and format, `manage.py check` | Clean |

### 6.3 The pre-existing backend failures
The earlier reports gave 54. One of them, the merge reversal, was a real product defect (G6 below) and is fixed, which leaves 53. All of them already appeared in runs before B049. None blocks this release. 51 of the 54 carry the `cloud` tag and are excluded in normal mode. The other 3 pass in normal mode.

| Group | Tests | Cause | Impact |
|---|---|---|---|
| G1 | 25 | The sign-in throttle (10 per minute per address) carries over between tests; later logins get 429 | None on the product; the throttle works as designed |
| G2 | 13 | Django's test flush cannot truncate tables with schema-qualified names (`src_shopify.refund`, `sales_history.sale_correction`), so rows leak into later tests | Tests only; production never flushes |
| G3 | 12 | Stale expectations: the product changed on purpose (contract version pin, new tables, lockout policy, duplicate-copy exclusion, workspace outcomes need an agent, one renamed audit field) | None |
| G4 | 2 | A module-level "table exists" cache leaks from database tests into offline tests | None (pass in normal mode) |
| G5 | 1 | A settings assertion expects a Neon host | None (passes in normal mode) |
| G6 | 1 | **Product defect: merge reversal returned HTTP 500** (raw-cursor `jsonb` returned as text) | **Fixed** (`apps.business.merge`); the test now passes. The defect is in deployed B042 code, so the fix must ship before any production merge reversal |

Recommendation: fix the test harness (G1, G2, G4, G5) and the stale tests (G3) in a separate change.

### 6.4 Browser end-to-end (real application on the disposable database)
The Django server and the Vite dev server ran against the disposable database and were driven by headless Chrome. There were **145 PASS assertions, 0 FAIL, 0 step errors**, and **373 screenshots** (Arabic and English, desktop and mobile) in `.local/final_validate/e2e/screens/` (git-ignored).
- **Omnichannel journeys (19 steps):** inbox, Messenger, Facebook comments, Instagram, WhatsApp, the 24-hour window and templates, assignment and handover, identification and linking, lead capture, workspace handoff to quotation, reservation, order and service case, Customer 360 communication history, the social dashboard, marketing and Lead Ads, privacy, and isolation between agents. On isolation: an agent who opens another agent's conversation gets 404. An agent who requests the unassigned or all views gets 403 from the server, and the screen falls back to their own conversations.
- **Navigation sweep:** 116 screen checks across Super Admin and Agent in both languages. Every menu entry opened without a crash. The Super Admin menu shows all nine groups, including "Conversations and social media" and "Online stores". The Agent sees their permitted subset (inbox, workspace, customers, cases, orders, quotations, reservations, products) and is redirected away from administration screens.
- **Former store (H1–H15):**
  - **Source and listing:** the source is labelled "Shopify – Historical" (Arabic "Shopify – السجل التاريخي"); 166 imported orders are listed under it; they are not folded into the generic historical sales.
  - **Recognition:** 103 recognised sales are confirmed sales (EGP 478,350), flagged on the sales list and counted on the dashboard; cancelled orders are never recognised.
  - **Held orders:** the three possible or probable duplicates are held for review.
  - **Filters:** the date filter applies to the source.
  - **Customers:** a recognised purchase sets the purchase stage; Customer 360 shows the purchase.
  - **Stores:** the stores page shows the closed store and a not-connected future store.
  - **Abandoned checkouts:** listed, with no automatic follow-up.
  - **Permissions:** an Agent gets 403 on store administration.
- **Disconnected state (D):** every provider was set to `disabled` and the application restarted. The inbox, messaging channels, social dashboard, marketing and Shopify stores pages all remain reachable in both languages and show connection status and empty states, never invented figures.
- **Notes (no defect):**
  - The Lead Ads question name `which_product_are_you_interested_in` appears inside a synthetic lead's notes. It is the form-field name as Meta sends it: lead data, not interface text.
  - The System status page shows technical codes by design. It is restricted to MFA-verified Super Admins (AGENTS.md §9).

### 6.5 Historical importer (synthetic export set at the real store's size)
- Dry run: 166 orders to import (EGP 768,100), 0 linked, 3 held (2 probable and 1 possible existing sale, EGP 3,500). The reconciliation balances.
- Idempotency, revert (records tombstoned, recognitions voided) and recovery are covered by the database tests in `apps.shopify` (this run) and by the earlier run at the same scale ([Shopify report §10](shopify-validation-report.md)).
- SH-14 preview, then apply: 103 eligible orders (EGP 478,350); confirmed sales went from 0 to 103, collected EGP 478,350, receivable 0, 65 buyers. The lifecycle advanced 53 customers to *Customer* and 11 to *Repeat customer*. Nothing was recognised for an open store.

### 6.6 Defects found and fixed in this pass
1. The menu could not show the omnichannel and Shopify sections without their permission migrations. This is not a code defect: the sections were regrouped for findability and the cause was documented (§1).
2. The merge reversal returned 500 (G6).
3. The export labels lacked the historical-recognition label (found by the regression suite).
Also added: a "Confirmed sale (approved historical)" badge on the sales list and sale detail, in both languages.

### 6.7 Temporary resources
The disposable container `ftec-final-validate` and the servers started for this validation were removed. The developer's own Vite process was left untouched. Harness files stay in the git-ignored `.local/`.

## 7. Remaining owner decisions and blockers

| Area | Open | Blocks |
|---|---|---|
| Deployment | Approval of commit, deployment and the 12 migrations | Everything below |
| Former store | SH-11 (read-only comparison), SH-12 (execution and recognition), SH-13 (who reviews held orders), SH-15 (former domain, optional) | Historical data in production |
| Shopify (future stores) | SH-1, SH-2, SH-3, SH-4, SH-5, SH-6, SH-7, SH-8, SH-10 | Any live store |
| Meta | OC-1 to OC-17 (assets, bot coexistence, PDPL/B016, retention B025, media storage, budget, consent, linking, service targets, conversion events, AI scope, App Review, notifications, governance drift, attribution, refusal rules, activation switches) | Any live social channel |
| Engineering | 53 pre-existing test failures from the test harness and outdated expectations (§6); no product defect among them after the merge-reversal fix | Nothing (recommend fixing the harness in a separate change) |

## 8. Recommendation

**Release with every integration switched off: READY, subject to owner approval.** Commit B041–B049 together with the merge-reversal fix and the lifecycle-refresh fix, deploy them, and apply the 12 migrations in the order in §4 through the guarded procedure (§5.1). After that, every omnichannel and Shopify screen is visible to Super Admins and shows a disconnected status and empty states. No external system is contacted.

**Former store historical import: NOT YET.** It needs the read-only production comparison (SH-11), then execution and recognition approval (SH-12), and a named reviewer for held orders (SH-13). The projection from the real exports is 105 to 110 recognised orders, EGP 688,497.00 to 743,097.00 (§3).

**Live Meta channels and future Shopify stores: BLOCKED.** They need the owner decisions in §7 and the external prerequisites in §5.4 and §5.5. Nothing in this release activates them.

## 9. Production release record (2026-12-30)
Owner prompt "B045–B049 — Approved Production Release" (2026-12-30): deployment and the 12 migrations approved.

| Step | Result |
|---|---|
| Pre-checks (read-only) | `check` clean (only the local `core.W001`, no Redis on the workstation); `makemigrations --check`: no changes; `verify_database_target`: pinned Neon project, branch and endpoint; `migrate --plan`: exactly the 12 migrations of §4 |
| Backup | Logical backup with `pg_dump` 18.7 (custom format) of the whole database through the direct endpoint, 15:03 UTC: `.local/backups/pre-b045-b049-20261230T150346Z.dump` (git-ignored; contains production personal data), SHA-256 `d8d0a091…80b8c5`. Verified: archive fully readable (1,155 catalogue entries), all 111 tables present, row counts equal to the live database for every table (12,204 rows). Neon point-in-time restore point: 2026-12-30T15:05:28Z. No Neon branch was created (no Neon API access in the session) |
| Migrations | Guarded procedure (ENVIRONMENTS §4), 15:05–15:07 UTC: all 12 `OK`; `migrate --check` clean |
| Data and figures | Before/after fingerprint (row count and content hash) of the 18 `unified` views: 17 byte-identical (sales, payments, sale lines, events, Customer 360, customers, catalogue, products, quotation requests); `unified.channel` gained the inactive `shopify` row (expected). Dashboard figures identical for all time and for 2026 (393 orders, confirmed sales EGP 3,599,978.52, receivables EGP 24,520.00); the only visible difference is a third, switched-off "Shopify" row in the Super Admin data-sources panel. Customers and opportunities unchanged |
| Permissions | `messaging.handle_conversations`: Agent and Super Admin; the other four `messaging.*` and both `shopify.*`: Super Admin only. All 4 active Super Admins hold them |
| Integrations | No channel account, conversation, message, store, Shopify order or history batch exists; `crm.source_system` `shopify` inactive; every `FTEC_MESSAGING_*`, `FTEC_META_*` and `FTEC_SHOPIFY_*` switch off |
| Code deployment | Owner-run (commit, PR, merge, VPS deployment) |

Rollback: §5.2 while the new tables are empty (they are); otherwise restore the backup above or the Neon restore point.
