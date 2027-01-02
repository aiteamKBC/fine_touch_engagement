# B044 — Business workflow optimisation and interface redesign

| Field | Value |
|---|---|
| **ID** | B044 |
| **Created** | 2026-12-28 |
| **Last updated** | 2026-12-28 |
| **Status** | Approved; **implemented locally (including the final completion of 2026-12-28), not committed, not deployed**. No migration. Released on its own (B042 and B043 are already in production) |
| **Priority** | P1 |
| **Approval basis** | Owner prompt "B044 — Complete Business Workflow Optimization & UI/UX Redesign", 2026-12-28. It approves decisions D1–D6 of the Phase A assessment and authorises full local implementation. Completion and approval of the three filter decisions: owner prompt "B044 — Final Completion Before Release", 2026-12-28, which also makes B044 a separate release after B042 and B043 |

## 1. Business context
- B041 (native sales) is deployed. **B042 and B043 are deployed and activated** (owner confirmation in the prompt "B044 — Final Completion Before Release", 2026-12-28):
  - production HEAD `9fa1a495214cea278c15fb301a3e879e3fa6de5b`, with all five B042/B043 migrations applied;
  - identity reconciliation executed: 10 identities linked, 4 customers created and 8 reviews closed; **1 email ownership conflict is left for manual review**;
  - 40 lifecycle classifications corrected, and lifecycle activation is permanently on;
  - historical settlement completed for 43 sales (353,065.00).

  Production baseline at that date:
  - 529 customers (176 leads, 329 customers, 24 repeat customers);
  - 380 historical confirmed sales, with 3,572,958.52 collected;
  - no remaining eligible settlement.

  B044 does not repeat, reverse or modify any of these operations.
- The Phase A assessment (2026-12-28) found that the capabilities exist but are hard to use:
  - the work an employee must do is spread across many pages;
  - payment verification had no queue;
  - some statuses of direct sales read as something they are not ("Paid" for money not yet verified, "Unpaid" for partly paid, "Completed" for delivered);
  - call screens showed controls that could not work without a telephone service;
  - creation paths competed with the sales workspace.

## 2. Objective
Make the existing capabilities accurate, safe and quick to use, without changing approved business rules. The priorities, in order, are:
1. data accuracy and financial integrity;
2. workflow correctness;
3. ease of use;
4. efficiency;
5. visual quality.

## 3. Approved decisions (owner, 2026-12-28)
| ID | Decision |
|---|---|
| D1 | Keep only the Agent and Super Admin roles. Organise the interface by work area so that future Supervisor, Finance, Operations or Administrator roles fit without redesign. No new role or permission |
| D2 | Investigate how direct-sale statuses map to the shared statuses. Fix presentation everywhere, and fix defects against approved rules with regression evidence. A change to an approved financial rule is documented for the owner, never applied silently |
| D3 | The unified sales workspace is the primary entry point for new sales work. Standalone forms remain for editing and back-office use; no capability is removed |
| D4 | Calls, follow-ups and customer identification hand over to the workspace with the customer and context already selected. No call-outcome rule changes and no telephony integration |
| D5 | A Super Admin (MFA) screen for acceptance-test cleanup, using the existing B042 services: manual selection, impact preview, reason, confirmation, history and restore. Nothing is classified automatically |
| D6 | When no telephone service is connected, call features are hidden or collapsed. Historical records stay visible. The interfaces return automatically once a service is connected |

## 4. Requirements and what was implemented

### 4.1 Financial accuracy (D2, P0)
- **Findings** (read from code; figures were not recomputed against the database):
  - The shared mapping (`orders.0002` / `PAYMENT_STATUS_MAP`) maps a recorded or verified direct payment to `paid` and a partly paid order to `unpaid`; `ORDER_STATUS_MAP` maps `delivered` to `completed` (purchase).
  - The aggregates follow the approved rules:
    - collected money is split into `recorded_unverified` and `staff_verified`, and verified collections are a separate figure (owner rule of 2026-12-17);
    - the receivable of a partly paid order is net minus collected, so the outstanding amount is correct;
    - delivered counts as a confirmed sale (Option A, approved);
    - purchase status does not depend on payment.
  - **Conclusion:** no approved financial rule needed to change. The defects were in presentation only.
- **Fixes (presentation only; no calculation, filter value or figure changed):**
  - Direct sales show their own order status (for example "Delivered"), payment status ("Paid", "Partly paid", "Unpaid", "Refunded") and a separate verification status ("Not verified", "Partly verified", "Verified").
  - A direct payment reads "Recorded – awaiting verification", "Verified" or "Voided", never "Paid".
  - The shared `unpaid` filter reads "Unpaid or partly paid".
  - Collection figures are labelled "recorded" and are marked "Includes amounts awaiting verification" where that applies.
  - Export labels match the screens.
- **Order payment state:** each direct order carries `payment_state` (unpaid / partly_paid / paid) and an `awaiting_verification` amount computed from its non-voided payments. These are read-only presentation fields.
- **Segregation of duties:** Verify is offered only when the server says `can_verify`, which excludes a payment the employee recorded themselves. The service and the database check (`verified_by ≠ recorded_by`) still enforce this.

### 4.2 Sensitive actions (P0)
- Order transitions are named as actions. Delivery, completion, cancellation, failed delivery and postponement each state their consequence before confirmation, and reasons remain required.
- Payment verification and voiding, identity decisions, product matching, withdrawal of earlier test marks, quotation revision, reservation cancellation and expiry, and every cleanup and restore ask for confirmation.
- Outdated test-classification wording was removed (B042: no automatic test classification).

### 4.3 My work (landing page)
- `/work` is the landing page for every employee with operational permissions.
- It shows, by permission:
  - overdue, today's and upcoming follow-ups;
  - callbacks (only when telephony is connected);
  - quotations past validity, expiring within 3 days, and accepted;
  - reservations past their hold date, ending within 48 hours, and active;
  - deliveries overdue, due today and with problems, and orders awaiting fulfilment;
  - the employee's own payments awaiting verification;
  - overdue, urgent and unresolved cases.
- Super Admins also see:
  - payments to verify (excluding their own);
  - website payments awaiting verification and refunds in progress;
  - identity reviews, product suggestions and open website quote requests;
  - team-wide exceptions.
- Every count links to the matching filtered list. The counts come from existing records; there is no separate task store.

### 4.4 Payments to verify
`/finance/verify` has three tabs:
- **Direct sales payments:** the native recorded payments, oldest first, with search, method, employee and date filters. Totals are shown per currency and never combined. Verification is individual only, with an optional note. Employees without the verify permission see only their own recorded payments.
- **Website payments:** website money recorded without verification evidence. Cash on delivery is verified from the order (existing B040 P7). Online payments are verified only by the payment provider.
- **Refunds:** native refunds requested or in progress, processed on the order. Only verified cash can be refunded (existing rule).

### 4.5 Team workload
`/management/team` brings together:
- the open work per employee (enquiries, follow-ups, quotations, reservations, orders to fulfil, cases, payments awaiting verification), each number linking to the list filtered by that employee;
- follow-up and callback supervision (moved from `/operations/follow-ups`, which still redirects);
- work handover.

Each tab keeps the permission of the screen it replaces. Transferable categories are unchanged.

### 4.6 Journeys (D3, D4)
- **Sales workspace parameters.** The workspace accepts:
  - `customer`;
  - `opportunity` (continues it when it is open and continuable);
  - `channel` and `direction`;
  - `quotation` or `reservation` (preselected for an order only when the existing conversion rule allows it).

  The workspace is linked from My work, customer profiles, recorded call outcomes, follow-ups, opportunities and website quote requests. Outcome labels are clearer; the values and semantics are unchanged.
- **Quotations:** validity badge and filters (expiring / past), revision confirmation, "Create reservation" from an accepted quotation, and a native quotation prepared from a website quote request (the website request is not changed).
- **Opportunities:** status filter, a sales-documents card, and the "Next follow-up" wording kept distinct from follow-up tasks.
- **Orders:** payment-state, delivery and fulfilment filters, delivery address and date, and action verbs.
- **Cases:** unresolved by default, an order selector limited to the chosen customer, consistent owner wording, the linked order number, and a "High or urgent" priority filter that matches the urgent-case counts.

### 4.7 Customer 360
- The header shows the customer type, lifecycle stage and channels, with "Start a conversation" (workspace) and "New service case" for active customers.
- Merge wording is consistent ("Merge customers" / "Undo merge"); merge history and reversal stay in Activity.

### 4.8 Navigation (D1)
- **Groups:** My work, Customers, Sales, Finance, Products, Management and reports, Administration. Every item is permission-aware. **Revision 2026-12-30 (final release readiness, B045–B049):** two groups added after Sales, so the omnichannel and Shopify screens are found where a business user looks for them: **Conversations and social media** (Unified inbox, Social media dashboard, Marketing and Lead Ads, Messaging channels) and **Online stores** (Shopify stores, Shopify report, Abandoned checkouts). The destinations, routes and permissions are unchanged; the inbox moved from My work, the others from Sales and Management.
- **Collapsing:** groups fold only when the menu is long; the active group always stays open.
- **Account and layout:**
  - the account link is in the user card;
  - the breadcrumb reads application › group › page;
  - call operations pages share one tab strip.
- **Routes:** existing routes and bookmarks keep working.
- **Channel selector:** shown only on screens it actually filters.

### 4.9 Telephony absent (D6)
- **Callbacks:** the server refuses to reserve one (503 `telephony_not_configured`), so no reserved work can be stranded.
- **Agent page:** shows only follow-ups (with customer and workspace links), recent calls and evaluations. The call controls, availability, audio, preview dialling and callbacks are hidden.
- **Navigation:** the agent workspace link is hidden; "My calls" history stays.
- **Other screens:** the operations overview, recordings and quality pages show one notice instead of empty controls.

### 4.10 Acceptance-test cleanup (D5)
- `/crm/review/cleanup` is for Super Admins (`business.uat_cleanup`).
- **Selection:** records are searched and added manually. Nothing is preselected and historical sales are ineligible.
- **Check impact:** shows every protection and warning in plain language, with counts and per-currency amounts.
- **Apply:** needs a reason of 10–500 characters and a confirmation, and uses the B042 confirmation token.
- **History and restore:** each batch is listed, and restore requires a reason.
- Nothing is deleted. Production cleanup is not authorised by this BRD.

### 4.11 Products and dashboard
- **Products:** one destination with "Channel listings" and "Master catalogue" tabs; category labels are translated.
- **Dashboard:**
  - "Needs attention" comes first, with clickable tiles;
  - views are kept in the address (sales, customers, sources, operations, data freshness);
  - a missing figure reads "Not available", never a misleading zero;
  - no calculation changed.

### 4.12 Final completion (owner prompt "B044 — Final Completion Before Release", 2026-12-28)
- **Visual and usability pass:**
  - **Shared density:** cards, page headers, tables, buttons, fields, filters, pagination and alerts are tighter, and page headers put their actions on their own row on small screens.
  - **Navigation:** labels wrap instead of being clipped; group headings are compact; the active item is marked at the inline start; the mobile menu scrolls on its own.
  - **My work:** dense tiles with the count first, and overdue sections first.
  - **Team workload:** overdue rows are highlighted.
  - **Payments to verify:** columns are aligned by date, amount, method and recorder.
  - **Dashboards:** equal-height attention tiles.
  - **Review and cleanup:** the primary action is at the end and the destructive one is set apart.
  - **Detail pages (orders, quotations, reservations, opportunities, cases, website quote requests, products, sales):** a dense key-facts grid, one action row (primary first, destructive last) and collapsible history.
  - **Lists:** date first and amounts aligned to the end.
  - **Forms:** grouped fields, Cancel then Submit at the end.
  - **Sales workspace:** compact outcome tiles and a single footer.
  - **Constraints:** branding tokens are unchanged, and only logical (RTL-safe) utilities are used.
- **Customer 360:**
  - **Purchases tab:** one tab for website orders, direct orders and historical sales, from the single unified sales source.
    - Direct orders are part of `unified.sale` (`engagement_center:` keys), and a merged customer's records are read through by `unified.0006`, so nothing is listed or counted twice.
    - Order, payment and verification are shown separately.
    - A historical settlement reads "Settled (historical balance)", with the original payment status and "No new payment was received".
    - Each amount carries its own currency, or "Currency not recorded".
  - **More actions:** Archive and Merge are in a "More actions" menu with their permissions, reasons and confirmations unchanged; "Merge history" opens the Activity section.
- **Standalone customer registration:** runs the same phone-owner check as the sales workspace (one shared hook `usePhoneOwnerCheck`, the same read-only `sales-workspace/identify/` API). An existing owner is shown with a link and nothing is created; the backend remains authoritative.
- **Caller to customer:** the caller identification returns `customer_id` only when the number resolved to one active local customer (one active owner per number, following merges). The caller panel then offers the profile in the side panel and the sales workspace in a new tab, so the live call is not left. Otherwise nothing is linked and the saved call outcome remains the handoff.
- **Approved filters** (formerly open decisions 1–3):
  - exact master-product filter (`products/?master=`), linked from the master catalogue;
  - open-only, text and date filters on website quotation requests; the dashboard and My work open counts lead to `?open_only=true`, which uses the same rule as the count;
  - the same text and date filters in the cleanup search.

### 4.13 Financial presentation verification (2026-12-28)
Method: code inspection of `apps/business/finance.py` (facts and figures), the selectors and exports, and the screens, plus isolated test fixtures. No database was queried.
- **The production figures are consistent with the rules:**
  - confirmed net 3,599,978.52 − recorded collections 3,575,458.52 = outstanding 24,520.00;
  - recorded collections − historical collections 3,572,958.52 = 2,500.00, which is the recorded-but-unverified amount;
  - the 19,000.00 recorded but unverified across all financial classes is the payments-to-verify figure (it includes orders that are not confirmed sales).
- **Collection evidence is exclusive.** Each collected sale has exactly one basis: gateway verified, staff verified, historical ledger, historical settlement or recorded unverified.
  - The dashboard groups these as verified collections, historical records (ledger and settlement listed apart) and awaiting verification.
  - A partly verified order is classed as awaiting verification for its unverified part.
- **Historical settlements:** they create no payment record, receipt, verification or payment date. They never appear in the payments list or in payment totals, are labelled "owner-approved" on the dashboard, sale detail, Customer 360 and exports, and are never grouped with verified money.
- **Currency:** figures carry a currency only when every record has the same recorded one; otherwise there is none and an "incomplete: currency missing" flag. Lists and Customer 360 show each record's own currency or "Currency not recorded".
- **Status separation:** delivery, completion, payment, partial payment, verification, refunds and returns stay separate (§4.1).
- **Result:** no calculation defect was found and no approved rule was changed.
- **Evidence:**
  - `CrmPayments.test.tsx` "keeps the production baseline's evidence apart" (production figures as fixture values, no currency);
  - `Customer360Complete.test.tsx`;
  - `SalesPresentation.test.tsx`;
  - the backend export-label parity tests.

## 5. Acceptance criteria
1. A direct payment that is recorded but not verified is never labelled Paid or Verified on any screen or export.
2. A partly paid direct order is shown as Partly paid, never Unpaid.
3. Delivered, completed, paid and verified are shown as separate facts.
4. No employee is offered Verify on a payment they recorded. The server still refuses it.
5. Every My work count opens a list whose filter matches the count.
6. Multi-currency totals are never added together.
7. With no telephone service connected, no call control is offered and no callback can be reserved. Call history remains visible.
8. The workspace opened from a call outcome, follow-up, profile or document has the customer (and, where given, the enquiry, channel and document) already selected.
9. The cleanup screen never selects records automatically, shows protected records with reasons, requires a reason and confirmation, and offers restore.
10. Every new or changed text exists in matching Arabic and English, with no internal identifiers.
11. Customer 360 lists each purchase once, with separate order, payment and verification statuses, and a historical settlement never reads as cash received.
12. The standalone registration form never creates a customer for a phone number that already has an owner.
13. The caller panel links only a reliably identified active customer.
14. The dashboard and My work counts of open website quote requests match their destination list.

## 6. Out of scope
- Social media, WhatsApp or Meta integration, and telephony integration.
- Website changes, website decommissioning and synchronisation configuration.
- New roles or permissions.
- Executing pending B042 or B043 production operations, historical settlement, lifecycle activation or identity reconciliation.
- Any production write, migration or cleanup.

## 7. Open decisions for the owner
Decisions 1–3 of the first report were **approved** on 2026-12-28 and are implemented (§4.12):
1. exact master-product filter;
2. open-only quote request filter;
3. cleanup quote search filters.

None remains open.

Housekeeping note: `crm.review.markTest` and `crm.review.markTestReason` remain unused in the locale files.

## 8. Related decisions
[T032](../TDR/T032-work-views-navigation-and-presentation-architecture.md), T029, T030, T031, B041, B042, B043, B040 (§15, §15c).

## 9. Revision history
| Date | Change | Source |
|---|---|---|
| 2026-12-28 | Created and approved; D1–D6 recorded; implemented locally | Owner prompt "B044 — Complete Business Workflow Optimization & UI/UX Redesign" |
| 2026-12-28 | Final completion: visual pass, Customer 360, standalone phone check, caller-to-customer link, the three approved filters, financial verification. B044 becomes a separate release because B042/B043 are deployed | Owner prompt "B044 — Final Completion Before Release" |
| 2026-12-30 | Navigation: groups "Conversations and social media" and "Online stores" added (§4); routes and permissions unchanged. Previous groups: My work (with the inbox), Customers, Sales (with abandoned checkouts), Finance, Products, Management and reports (with the social, marketing, messaging-channel and Shopify screens), Administration | Owner prompt "Final Omnichannel, Shopify & Historical Data Release Readiness — B045–B049" |
| 2027-01-01 | Navigation: the groups "Conversations and social media" and "Online stores" become one group **Digital channels** / القنوات الرقمية (channel overview, unified inbox, WhatsApp, Facebook, Instagram, advertising and leads, Shopify — Historical data). Technical settings (messaging channels, online stores, abandoned checkouts) move to Administration and the store report to Management and reports. Routes, permissions and security unchanged; new pages are read-only | Owner prompt "Fine Touch CRM — Complete Digital Channels and Shopify Historical Data Implementation", 2027-01-01 |
| 2027-01-01 | The global data source selector becomes one compact, searchable dropdown (shared `SearchableSelect`) on every screen that had the horizontal button bar; same options, order, filter semantics and remembered choice, default All sources. Reports absorbs the Shopify report: the separate sidebar entry is removed (kept only for a viewer with the Shopify report permission but without the business reports), `/commerce/report` opens Reports with the Shopify source and its dates; the Reports "Source" filter is removed because it filtered the same dimension as the selector (old `?source=` links are applied to the selector). No API, permission, migration or calculation change | Owner prompt "Fine Touch CRM — Unified Reports and Global Data Source Selector", 2027-01-01 |
| 2027-01-01 | Sales navigation naming (owner approval of the recommendation of the "Historical Payment Verification and Sales Navigation Review"): the group *Sales* becomes **Sales operations** / عمليات المبيعات, *Orders* becomes **Direct orders** / الطلبات المباشرة (the team's own orders; also on its page, back links and Customer 360), and Finance → *Sales* becomes **Sales records** / سجل المبيعات, whose subtitle now names every source (Kent WNL, Kent Fine Touch, Shopify stores including the former store's history, direct sales, the historical register). Labels only: routes, permissions, pages and APIs unchanged; written in the interface's sentence case. | Owner approval |
| 2027-01-01 | **Abandoned checkouts** / عمليات الشراء غير المكتملة moves from Administration to **Sales operations** (same page `/commerce/checkouts`, route and permission); rows open the checkout in the record drawer. The Shopify historical dashboard's tab label in Arabic is aligned to the same name | Owner prompt "Fine Touch CRM — Unified Abandoned Checkouts", 2027-01-01 |
| 2027-01-01 | **Side panel standard:** records open in the shared side panel (record drawer) from every list, figure and link, with their existing actions inside it, and closing it returns to the unchanged page (address, filters, page, scroll, tab). Added: direct orders, quotations, reservations, service cases and Shopify historical orders; a historical order shows what the store recorded apart from the CRM payment and collection section, where the existing verification is done (Historical dashboard → filtered orders → order panel → confirm collection). Full pages and deep links stay; creation forms and workspaces remain full pages. No business rule, permission or API change | Owner prompt "Fine Touch CRM — Global Side Panel and In-Context Actions Standard", 2027-01-01 |
| 2027-01-01 | **UI cleanup** (owner prompt "Fine Touch CRM — Final UI/UX Cleanup and Sidebar Usability Review"; presentation only, no migration, endpoint, permission or calculation change): the payment and collection card shows each fact once (verification status beside the verified amount, "recorded only" badge and "No refund" line omitted when they repeat, order facts omitted under the historical store record); the verification explanation appears with its form; one short note for a payment recorded but not confirmed, which never implies paying again; zero discounts and shipping hidden on historical orders; the "Incomplete" warning of net collections lists only reasons not already shown on gross collections; unconnected channel pages say "not connected" once; the sales desk lists have one employee filter with "Everyone", "Mine" and each employee (`mine=1` links unchanged); shorter page and hint texts. Label corrections: *Agent workspace* → **Call workspace** / مساحة عمل المكالمات; *Administration* → **System administration** (English, matching the Arabic). Moves and removals are recommendations NAV-1 to NAV-4 ([DECISION_QUEUE](./DECISION_QUEUE.md)); guide: [crm-navigation-guide.md](../Engineering/guides/crm-navigation-guide.md). Previous: the repeated texts and the separate "Mine" select |
| 2027-01-01 | **Navigation decisions NAV-1 to NAV-4** (owner prompt "Proceed with the following final decisions"): WhatsApp, Facebook and Instagram stay visible while disconnected with concise statuses (NAV-1, unchanged); **Data review moves from System administration to Management and reports** (NAV-2; route `/crm/review` and permission `business.review_data` unchanged); abandoned checkouts stay Super Admin only (NAV-3, unchanged); Call workspace unchanged (NAV-4). **Platform names:** WhatsApp, Facebook, Instagram and Shopify are written in English in both languages (31 Arabic interface strings changed; the three seeded source-registry names in the database keep their Arabic names until a data migration is approved). No migration, endpoint or permission change | Owner decision |
| 2027-01-01 | **Platform display names in the database:** the owner approved the data migration `crm.0012_platform_display_names`: the Arabic labels of the three registry rows WhatsApp, Facebook and Instagram become English; display labels only (codes, relationships, permissions and API unchanged; reversible). Applied to the central CRM database on 2027-01-01 after a verified backup | Owner approval 2027-01-01 |

## 10. Implementation and verification status
- **Status:** implemented locally, uncommitted and not deployed. No migration and no configuration change.
- **Tests (2026-12-28, final):**
  - backend offline suite: 1182 tests OK (1 skipped);
  - frontend: 38 files, 410 tests pass;
  - tsc, eslint, prettier, build, ruff and `makemigrations --check` pass;
  - database-backed tests are **BLOCKED** (no isolated test database);
  - no browser end-to-end test was run against a live backend; screenshots come only from a mocked harness.

## 11. Release instructions (B044 only)
B042 and B043 are already deployed and activated.
- Do **not** repeat or reverse historical settlement, lifecycle correction, lifecycle activation or identity reconciliation.
- Keep the production lifecycle configuration exactly as it is.

Steps:
1. **Owner review:** the owner reviews the uncommitted working tree on `ktisha`, then commits and merges.
2. **Deploy the frontend build and backend code.**
   - No migration (`makemigrations --check`: no changes).
   - No new environment variable, setting, dependency, Celery task or schedule.
3. **Restart the backend web service** so the changed API code loads. B044 changes no Celery task.
4. **Deployment check:** `GET /api/v1/auth/session/` returns 200 and `/work` loads after sign-in. This completes the deployment; it is not functional acceptance.
5. **Functional acceptance** (separate, owner/UAT), in English and Arabic, on desktop and mobile:
   - `/work`, `/finance/verify`, `/management/team` and `/crm/review/cleanup`;
   - a Customer 360 purchases tab;
   - the standalone new-customer form;
   - the website quote request filters;
   - the master catalogue link;
   - the agent page with telephony not connected;
   - dashboard figures against the validated production baseline.
6. **Still outstanding, unchanged by this release:**
   - the one email ownership conflict waiting for manual identity review;
   - the deferred UAT items (website end-to-end tests, any production UAT cleanup), which need separate owner approval;
   - database-backed tests, which remain BLOCKED.
