# T032 — Work views, navigation and presentation architecture

| Field | Value |
|---|---|
| **ID** | T032 |
| **Created** | 2026-12-28 |
| **Status** | Accepted (2026-12-28, owner prompt "B044 — Complete Business Workflow Optimization & UI/UX Redesign"); **implemented locally, not committed or deployed**; no migration |
| **Governs** | [B044](../BRDs/B044-business-workflow-optimisation-and-interface-redesign.md) |
| **Related** | T029, T030, T031, T025, T003, T002 |

## 1. Context
B044 asks for:
- work lists (My work, payments to verify, team workload) built from existing records;
- accurate financial presentation of direct sales;
- telephony-aware screens;
- handoffs into the sales workspace;
- a regrouped navigation.

All of it must leave approved rules, roles and the database unchanged.

## 2. Decision

### 2.1 Work views are read-only selectors over existing records
- **Location:** a new module `apps/orders/work.py` holds aggregation selectors only, with no writes and no new tables.
- **Functions:**
  - `my_work(user)`: one section per permission; a section is `null` when not applicable.
  - `team_workload()`: grouped counts per active employee holding sales, case or call permissions.
  - `payment_queue(user, …)`: recorded native payments; verifiers see all, others only their own.
  - `refund_queue(user, …)`: open native refunds; only refund managers get transitions.
  - `opportunity_documents(user, id)`: the native documents of an opportunity.
- **Reused code:** existing scopes, the B042 merge read-through, `reports.operations()`, `business.selectors.work_counts()` and `finance.payment_facts_sql()` (for website payments that need verification).
- **Counts versus lists:** a count and its target list use the same filter. Two filters were added for this:
  - quotation and reservation `validity`;
  - order `payment_state`, `delivery` and `sort=delivery`.

  Case `priority` now accepts a comma-separated list, so "high,urgent" matches the urgent-case counts.
- **Actions:** every action still goes through the existing audited endpoints (verify, void, refunds, transfers).

### 2.2 Financial presentation (B044 D2)
- **No change to calculations:**
  - the `unified` views, the status map and the `finance` facts are unchanged;
  - the findings are recorded in B044 §4.1.
- **Order summary fields (read-only, computed from non-voided payments):**
  - `payment_state`: `unpaid`, `partly_paid`, `paid`, or null for a cancelled order without money;
  - `awaiting_verification`: recorded money not yet verified;
  - `delivery_address`.
- **Payment rows** carry `recorded_by_me`, `can_verify` and `can_void`, computed by the server from the permission, the payment state and segregation of duties. The frontend shows Verify only when `can_verify`; the service and the database check still enforce it.
- **Frontend:**
  - `features/crm/OrderFinancial.tsx` provides shared badges that show native order, payment and verification status separately, plus a "Recorded – awaiting verification" label for native payment records;
  - export labels (`business/export_labels.py`) are kept identical to the screen translations, as before (parity test).

### 2.3 Telephony state (B044 D6)
- **Endpoint:** `GET /api/v1/agent/telephony/` returns `{configured, test_mode, state, available}`, the same object the workspace and overview already embed.
- **Callback guard:** `apps.calls.callbacks.reserve()` refuses with 503 `telephony_not_configured` while the provider is the unconfigured adapter. `preview.next_preview` reserves through it, so it is covered too. This prevents reserved work that cannot be completed.
- **Screens:** the agent page and the operations pages collapse to the usable parts. The navigation hides the agent workspace when `configured === false` and keeps call history.

### 2.4 Navigation
- **Layout:** `app/AppLayout.tsx` defines the groups (work, customers, sales, social, commerce, finance, products, management, administration; `social` and `commerce` added 2026-12-30 for the omnichannel and Shopify screens, routes and permissions unchanged). Every item is gated by the permission of its route.
- **Folding:** groups fold only when the menu has more than 14 items. The fold state is kept in `localStorage` (`ftec.nav.collapsed`), and the active group is always open.
- **Breadcrumb:** application › group › page.
- **Call operations:** the pages share `app/OperationsTabs.tsx`.
- **Landing page:** `homePathFor` sends any employee with operational permissions to `/work`.
- **New routes:**
  - `/work`;
  - `/finance/verify` (verify payments, manage refunds or record payments);
  - `/management/team` (supervise work or view operations; each tab keeps its old permission);
  - `/crm/review/cleanup` (`business.uat_cleanup`).
- **Kept routes:** `/operations/follow-ups` redirects to `/management/team?tab=follow-ups`. Every other route is unchanged.
- **Channel selector:** `CrmLayout` shows it only on channel-scoped screens (`isChannelScoped`).

### 2.5 Workspace handoff (B044 D4)
- **Parameters:** the sales workspace reads `customer`, `opportunity`, `channel`, `direction` and `quotation` / `reservation` as starting values only.
- **Opportunity:** used only when it is open and continuable for that customer.
- **Document:** preselected for an order only under the existing conversion rule (sent or accepted quotation, confirmed reservation).
- **Server:** validates everything as before (T031).

### 2.6 Acceptance-test cleanup screen (B044 D5)
- The frontend uses the existing B042 endpoints (`crm/uat-cleanup/`, `preview/`, `restore/`) and confirmation token.
- No backend change and no automatic selection.

### 2.7 Other API additions
- Opportunities list `status` (open / won / lost; anything else is refused).
- Case summaries carry `order_number`, so the cases list does not read each order.
- **Final completion (owner prompt "B044 — Final Completion Before Release", 2026-12-28):**
  - `crm/products/?master=<uuid>` lists exactly the channel listings linked to one master product;
  - `crm/quotes/` accepts `q` (reference, customer, product) and `date_from` / `date_to` (Cairo calendar days of `requested_at`); `open_only` keeps the dashboard's `QUOTE_OPEN` rule;
  - the caller identification payload carries `customer.customer_id` only for a single, active local customer resolved through the customer-directory port (`CallerIdentity.local_customer_id`); every other case returns null. No other customer data is disclosed.

### 2.8 Presentation layer (final completion)
- **Shared density:** the density changes live in the shared primitives (`index.css` component classes, `components/ui`, `features/crm/components`), so every page inherits one rhythm.
- **Page-level layout:** page helpers in `features/orders/components.tsx` (`Fact` grid, `ActionBar` with destructive actions last, `FormActions`, `CollapsibleCard`) give detail pages one layout. They add no logic.
- **Phone-owner check:** `usePhoneOwnerCheck` (exported from `CustomersPages.tsx`) is the single frontend entry to the B042 phone-owner check, used by both the sales workspace and the standalone registration form; the backend registration stays authoritative.
- **Customer 360 purchases:** they read only `customers/<id>/sales/` (the unified sale facts), so direct orders are never fetched or counted twice.

## 3. Alternatives rejected
- **A task table for My work:** rejected, because it would duplicate state and could drift from the records.
- **Hiding Verify only in the browser:** rejected, because the server already decides `can_verify` and enforces it.
- **Changing the shared status map:** rejected, because it would change approved purchase and reporting rules. Presentation was fixed instead.
- **New roles:** excluded by D1.

## 4. Migration
None. `makemigrations --check` reports no changes.

## 5. Consequences
- **Landing page:** Agents and Super Admins now land on `/work` instead of `/agent` or `/operations`.
- **Callbacks:** callback reservation is impossible without a telephone provider, which is the intended safeguard.
- **Releases:** B042 and B043 are deployed and activated (production `9fa1a49…`, 2026-12-28), and B044 is now a separate release. It needs no migration and no configuration change (release steps in B044 §11).

## 6. Verification (2026-12-28)
- **Backend:**
  - ruff check and format pass;
  - `manage.py check` reports only the existing W047 warning;
  - `makemigrations --check` reports no changes;
  - full offline suite: see the B044 report;
  - new `apps/orders/tests/test_work_offline.py` (31 tests).
- **Frontend:**
  - tsc, eslint, prettier and `npm run build` pass;
  - vitest: 35 files, 390 tests pass, including the new `WorkViews.test.tsx`, `SalesDeskWorkflow.test.tsx`, `SalesPresentation.test.tsx`, `ReviewPages.test.tsx`, `UatCleanup.test.tsx` and `AuditPage.test.tsx`.
- **Final completion (2026-12-28):**
  - backend offline suite 1182 OK (1 skipped), including `test_b044_filters_offline.py` and the caller link test;
  - frontend 38 files, 410 tests, including `B044Filters.test.tsx`, `CallerPanel.test.tsx` and `Customer360Complete.test.tsx`;
  - tsc, eslint, prettier, ruff, `makemigrations --check` and the build pass.
- **Not verified:**
  - database-backed tests are **BLOCKED**;
  - no browser session against a live backend was run; screenshots come from a mocked harness only.

## 7. Revision history
| Date | Change | Source |
|---|---|---|
| 2026-12-28 | Created and accepted; implemented locally | Owner prompt "B044 — Complete Business Workflow Optimization & UI/UX Redesign" |
| 2026-12-28 | Final completion: filter, caller and presentation additions (§2.7, §2.8); separate release | Owner prompt "B044 — Final Completion Before Release" |
| 2027-01-01 | Shared presentation control `components/SearchableSelect` (ARIA button + combobox search + list box, keyboard, logical positioning for RTL/LTR); the channel selector uses it. Reports reuses the Shopify report endpoint for the Shopify source (`ShopifyReportSection`, compact); no new endpoint or dependency | Owner prompt "Fine Touch CRM — Unified Reports and Global Data Source Selector", 2027-01-01 |
| 2027-01-01 | Finance queue: the online store tab (formerly *Website payments*) reuses `SearchableSelect` as a source filter (`source` address parameter: one active channel code, default *All online stores*; same `GET crm/payments/?basis=to_verify` request). `orders.work._website_to_verify` uses `business.selectors.sale_filter` for the *All online stores* scope, so My work, the queue and the dashboard count the same records. The order payment panel hides website hand-off actions for Shopify sale keys (inbound only, B049). No API change. | Owner prompt 2027-01-01 |
| 2027-01-01 | Translation-only navigation renames (`nav.groups.sales`, `orders.nav.orders`, `crm.nav.sales`, `crm.sales.subtitle`); routes and permission gates unchanged. The staff verification section (`features/crm/CollectionVerification`) selects its wording from the backend's `collection_verification.basis` (`crm.verification.manual.*` for `closed_store_manual_payment`, SH-16); the online store queue marks a manual payment of a closed store (from `GET /api/v1/shopify/history/stores/`, Super Admins with `shopify.view_reports`) as verifiable on the order. | Owner approval |
| 2027-01-01 | Record drawer kinds `order`, `quotation`, `reservation`, `case` and `shopifyOrder` (`features/crm/drill.tsx`); each page body is one view rendered by the page and the drawer (`layout="drawer"`, `RecordFrame`, `useInDrawer`); `useOpenRecord()` stacks a record produced by an action in the drawer and keeps page navigation on pages; `CustomerName` and record links across the application are `RecordLink`s; the Shopify historical order view embeds the sale's `OrderFinancial` section (existing verification). Verification and order actions also refresh `shopify` and `work` queries. No endpoint, dependency or migration ([record-drawer.md §1b](../Engineering/integration/record-drawer.md)) | Owner prompt "Fine Touch CRM — Global Side Panel and In-Context Actions Standard", 2027-01-01 |
| 2027-01-01 | NAV-2: the Data review item and its breadcrumb section (`/crm/review`) move from the `administration` group to `management` in `app/AppLayout.tsx`; gate `business.review_data` unchanged. Platform names in English in the Arabic translation (translation-only). SH-17 evidence basis `historical_acceptance` added to the basis tones, dashboard groups (historical collections) and customer basis lines; Shopify history transactions show an "accepted" badge | Owner decision |
