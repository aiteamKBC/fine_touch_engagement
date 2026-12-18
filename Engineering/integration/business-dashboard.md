# Business dashboard and drill-downs

Status: 🟢 Implemented 2026-12-16. The lifecycle rule is **inactive**: `crm.0008` is recorded as applied on 2026-12-17 (see database.md, status correction 2026-12-18), but `FTEC_CRM_CHANNEL_LIFECYCLE_ENABLED` is off and no `channel_purchase` transition exists.
Governing documents: [B040 §15 and §15b](../../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md), [T028](../../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md), B039. API: [API_CONTRACTS.md §6.1–6.2](../API_CONTRACTS.md). Authorising prompt: "Business Dashboard — Approved Implementation".

## 1. Metric definitions (B040 §15b)
| Figure | Definition | Date range | Clickable (permission) |
|---|---|---|---|
| Confirmed sales | §15 F1/F3 (Option A; B039 for historical sales); count and value; suspected-test share shown | yes | `view_sales` → sales with `financial_classes=confirmed` |
| Gross collections / net collections / confirmed refunds | §15 F2; payment records only | yes | `view_sales` → payments, `basis` = collected / net / refund_confirmed |
| Outstanding receivables | confirmed and unpaid, from reliable evidence | yes | `view_sales` → sales, `receivable=due_or_unverified` |
| Order value | all orders except register rows | yes | `view_sales` → sales, `orders_only` |
| Website orders / historical sales | the two sources, never mixed (historical sales only under All channels) | yes | `view_sales` → sales, `source` + `orders_only` |
| CRM contacts | all-time, active, every stage | **no** (all time) | `view_customers` → customers list |
| Buyers | distinct customers with ≥1 qualifying purchase in the channel and period | yes | `view_customers` + `view_reports` → buyers, `min_purchases=1` |
| Repeat buyers | buyers with ≥2 qualifying purchases | yes | same, `min_purchases=2` |
| Orders by status | count, value and share for each status; website rows grouped by order status and financial class, historical rows by financial class | yes | `view_sales` → sales for that status |
| Confirmed sales by month | months between the first and last month (or the selected range); months without data are zero; undated sales are listed under the chart | yes | `view_sales` → that month intersected with the range |
| Top products | qualifying confirmed sales with product lines only; shipping excluded; coverage stated | yes | `view_sales` → product order lines |
| Waiting for action | current open items (cumulative, not dated) | **no** | quotes `view_quotes`; identity / product reviews `review_data` |
| Data currency | last update, automatic updates, last failure; pending changes **not measured** (never 0) | — | not clickable |

**Qualifying purchase:** `financial_class = confirmed`, a resolved customer, and not a suspected test record. The partition is exact: confirmed sales = qualifying purchases + suspected-test confirmed sales + confirmed sales without an identified customer. The screen states this under the customer figures.

## 2. Drill-down drawer
- **Components:**
  - `frontend/src/components/SideDrawer.tsx`: a reusable drawer built on the installed Radix Dialog; no new dependency.
  - `frontend/src/pages/crm/DashboardDrill.tsx`: the drawer contents and the stack of nested records.
  - `frontend/src/features/crm/drill.tsx`: `RecordLink`, which opens a record inside the drawer, or navigates normally outside the dashboard.
- **Layout and behaviour:**
  - About half the width on desktop and full screen on mobile, over a dimmed overlay.
  - It opens from the inline-end side: right in English, left in Arabic.
  - It closes with Escape, the overlay or the close button. A back button returns to the list.
  - The dashboard route, filters and channel are kept.
  - Unsaved edits or a running action trigger an in-drawer confirmation.
  - Every list shows loading, empty, error and permission-denied states.
- **Exactness:** the count and total at the top of each list come from the backend summary of every matching record (`summary` / `list_totals`), never from the visible page.
- **Record views** reuse the page components (`SaleDetailView`, `CustomerDetailView`, `ProductDetailView`, `QuoteDetailView`, `IdentityReviewItem`, `SuggestionItem`). Actions taken inside the drawer invalidate the dashboard queries.

## 3. Channel-purchase lifecycle (G3)
- **Code:**
  - The rule is in `backend/apps/business/lifecycle.py`.
  - It is called after each synchronisation batch (`channel_sync` task and command) and after each identity link or create decision.
  - `manage.py channel_lifecycle` evaluates read-only by default; `--apply` refuses while the rule is inactive.
- **Activation needs both:**
  1. Migration `crm.0008_channel_purchase_lifecycle` (`crm.record_channel_purchase`, contract 2.4.0) applied through the guarded procedure. Recorded as applied on 2026-12-17 (authorisation not recorded in the repository).
  2. `FTEC_CRM_CHANNEL_LIFECYCLE_ENABLED=true`. It is off.

  Until then the rule writes nothing and the customer profile shows the pending stage (`lifecycle_check`).
- **Guarantees:** forward-only, idempotent, history kept through the existing lifecycle-transition trigger, no downgrade. No production backfill was run.

## 4. Read-only reconciliation (2026-12-16)
`.local/dashboard_impl/reconcile.py` (git-ignored) forced a read-only session and compared every figure with its drill-down, for All channels, Kent WNL and Kent Fine Touch. Result: **243 of 243 checks passed**. It printed counts and amounts only.

| Scope | Result |
|---|---|
| All channels: orders | 404 / 3,680,945.18 |
| All channels: website / historical | 9 / 109,564; 395 / 3,571,381.18 |
| All channels: confirmed sales | 340 / 3,246,913.52 = 337 qualifying + 3 suspected test + 0 without customer |
| All channels: collections | gross and net 3,238,893.52 |
| All channels: receivables | 2 / 24,520 |
| Customers | CRM contacts 525; buyers 314; repeat buyers 18 |
| Kent Fine Touch website statuses | Delivered 2 / 18,500 / 25%; Cancelled 5 / 66,044 / 62.5%; Returned 1 / 16,500 / 12.5% (matches the approved baseline) |
| Kent WNL website statuses | Delivered 1 / 8,520 / 100% (matches the approved baseline) |
| Suspected-test related customers | 1 (C1, through a phone number shared with two open reviews) |
| Lifecycle | inactive; operation not installed; nothing written |

## 5. Tests
- Backend: `apps/business/tests/test_dashboard_offline.py` covers the partition, breakdown, buyers, filters, payment bases, lifecycle rules, activation and idempotency, hooks, migration text and API permissions. The full offline suite passed: 612 tests, 1 skipped.
- Frontend: `src/pages/CrmDashboard.test.tsx` and `src/components/SideDrawer.test.tsx`; the full suite passed (156 tests).
- Database integration tests: **NOT VERIFIED**, because there is no isolated test database (owner decision 2026-12-12).

## 6. Limitations and open items
- The lifecycle rule is inactive until `crm.0008` is applied and the setting is on; both need owner authorisation.
- The 6 open identity reviews (including those involving customer C1) are not decided; suspected test records stay in the totals by decision G1.
- Pending source changes cannot be measured outside an update cycle, and automatic updates are off.
- Historical sales have no product lines, so top products cover only 3 of 340 confirmed sales.

## 7. Revised layout (2026-12-17)
The dashboard was reorganised into sections A–E (Sales and collections, Order overview, Financial summary, Customers, Action required), with recorded and verified collections shown separately, by the owner prompt "Implement Payment & Collection Workflow and Business Dashboard Improvements". The customer metrics, status breakdown and drill-down rules above are unchanged. Definitions, new drill-downs and verification: [payment-collection-workflow.md](./payment-collection-workflow.md).

## Final remediation (2026-12-18, owner prompt "Final Remediation and Deployment Readiness")
- **C-02 (owner decision):** historical ledger return entries are not purchase orders. Every order count and order value, the status breakdown, the monthly chart and the per-customer sale counts use purchase orders only (`is_order`); the 15 entries (−1,577.34, signed as recorded) stay visible in every sales list, labelled "Historical return entry", and in their own overview row. Effect on the live figures (read-only, 2026-12-18): All sources 404 → 389 orders, order value 3,680,945.18 → 3,682,522.52 (+1,577.34); Historical 395 → 380 orders, 3,571,381.18 → 3,572,958.52. Confirmed sales, collections, rates and receivables are unchanged (the entries were never confirmed sales).
- **F-01:** the Outstanding card shows the verified count and, apart, the records whose amount due cannot be verified; its work item and the by-source cell count `receivable_records`, exactly the drill-down's records.
- **F-06:** "Records without a sale date" (work item and report note) counts them for the scope regardless of the date range, says when a range excludes them, and opens `sales/?undated=true`. Today: 18 historical register rows, none with an amount.
- **KPI ↔ drill-down check (read-only, all five scopes):** orders, confirmed sales, outstanding records, verified due, completed collected, website returns, historical return entries, cancelled, qualifying purchases and suspected-test orders each equal their drill-down count; no mismatch.

