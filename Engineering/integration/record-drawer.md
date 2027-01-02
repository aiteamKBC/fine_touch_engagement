# Unified record drawer

| | |
|---|---|
| **Status** | 🟢 Implemented 2026-12-17 (owner prompt "Unified Engagement Center — Complete Application Experience & Business Integration"), local acceptance only. **Deployed** with production commit `3d50801` (owner confirmation 2026-12-18; previously documented as not deployed). **Extended 2027-01-01** to the whole CRM (§1b), implemented locally, not committed or deployed |
| **Governing documents** | [B040](../../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md) (§15 Option A, §15b dashboard rules, §15c payment workflow), [T028](../../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md), [B039](../../BRDs/B039-central-crm-database-and-historical-customer-and-sales-import.md); calls: [T021](../../TDR/T021-simulated-telephony-presence-and-call-operations.md), [T025](../../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md), [T026](../../TDR/T026-recording-processing-and-quality-evaluation-foundation.md) (all unchanged) |
| **API** | [API_CONTRACTS.md §6.5](../API_CONTRACTS.md) |
| **Migrations** | None. No model, view, permission or database change. |
| **Builds on** | [customer-360.md](./customer-360.md) and [business-dashboard.md](./business-dashboard.md) (same drawer, same rules) |

## 1. Interaction standard

Every business record that the application lists opens in **one shared side drawer** (`DrillProvider` in `frontend/src/pages/crm/DashboardDrill.tsx`, mounted once in `AppLayout` around every signed-in page, with the global channel). The same drawer is used by the dashboard, Customer 360 and every page below.

| Rule | How it works |
|---|---|
| Open | A record link (`RecordLink`, `frontend/src/features/crm/drill.tsx`) opens the drawer over the page. On a page it is a real link: a plain click opens the drawer, and Ctrl/⌘-click, middle-click or "open in new tab" opens the full page. |
| Navigate | Inside the drawer, a related record opens on top of the current one (a stack). **Back** returns to the previous record with its tab and scroll position; the title always names the record shown. |
| Context | The page underneath is not touched: URL, search, filters, sorting, page, scroll position, channel and dates are kept. Lower records stay mounted (hidden), so their tab and inputs are kept. |
| Close | Escape, a click outside, or the close button. Leaving the page closes the drawer; it does not reopen on Back. |
| Unsaved changes | A form with unsaved input (call evaluation, employee role choice, customer edit) asks before the drawer closes or goes back. |
| States | Each record shows its own loading, empty, error, "not found" and "not permitted" state. |
| Direct URLs | Records that have a page keep it (customer, product, order, quotation request, call, employee; since 2027-01-01 also direct orders, quotations, reservations, service cases and Shopify historical orders); the drawer and the page show the same view. Payments, opportunities, abandoned checkouts and audit events have no page: they open in the drawer only. |
| Full-page workflows | Creating a customer, an employee or a sales document (order, quotation, reservation, case), account settings, sign-in, MFA, live call handling, the sales workspace, the inbox and the review queues stay full pages. |
| Language and size | The drawer opens on the reading side (right in English, left in Arabic) and takes the full width on phones. |
| Permissions | Every record is read through its own endpoint with its own permission. A link is only shown when the user may open the target; a nested drawer never shows more than the user's pages. |

### 1a. Browser history and new tabs (2026-12-18)

- Every drawer layer is a browser history entry on the same page (`history.state.drill` = depth): the browser's Back and Forward, and the drawer's own back button, move between layers; Back from the first layer closes the drawer instead of leaving the page; layers hidden by Back stay available for Forward until another record is opened.
- Closing the drawer unwinds its history entries, so Back afterwards goes to the previous page.
- Unsaved changes: when Back would leave a layer with unsaved input, the history position is restored and the drawer asks first (keep editing / discard).
- Record links inside the drawer are real links to the record's page (a plain click stacks it in the drawer; Ctrl/⌘, Shift or middle click opens a new tab or window). The drawer header has **Open in a new tab** for the current record when it has a page.
- Source: owner prompt "Proceed with the following explicitly approved remaining improvements" (2026-12-18). No backend change.

### 1b. CRM-wide side panel and in-context actions (2027-01-01)

Source: owner prompt "Fine Touch CRM — Global Side Panel and In-Context Actions Standard" (2027-01-01). Frontend only: no endpoint, permission, business rule or migration changed; the full pages and deep links stay.

- New record kinds in the same drawer: `order`, `quotation`, `reservation`, `case` (sales desk documents) and `shopifyOrder` (an imported order of a closed Shopify store). Each page's content is one view (`OrderDetailView`, `QuotationDetailView`, `ReservationDetailView`, `CaseDetailView`, `ShopifyHistoryOrderView`) rendered by both the page and the drawer (`layout="drawer"`: one column, the record number heads the content; `RecordFrame` in `pages/crm/SalesDeskShared.tsx`). `useInDrawer()` selects the single-column layout.
- Every action of those pages works in the drawer with the same server rules, confirmations and audit: status changes, editing, reassignment, payments (record, verify, void), refunds, quotation revision and conversion, reservation confirmation and conversion, case updates. A record produced by an action (a revision, the order created from a quotation or reservation) opens on top of the current one (`useOpenRecord()`; Back returns); on the full page it still goes to the new record's page.
- After an action the drawer's record, the lists behind it and the work counters are refreshed (`orders`, `work`, `crm sales/payments/dashboard/drill`, `shopify`) without reloading the page; the list keeps its address (filters, search, sorting, page), scroll position and tab.
- Links to customers, orders, quotations, reservations, cases and sales throughout the application are `RecordLink`s (finance queue, follow-up supervision, agent follow-ups and outcome, sales workspace, conversation side panel, Customer 360 sales desk, opportunity documents, Shopify store identity changes, the new-customer phone-owner check).
- Shopify historical orders: Historical dashboard → filtered orders list → order in the drawer → confirm collection. The drawer shows the order **as recorded by the store** (imported payment and fulfilment statuses, products, store payment records; never changed) and, separately, the sale's **payment and collection** section (`OrderFinancial` with the existing staff verification, SH-16 and D-A, its records, corrections and outstanding amount) for users with `business.view_sales`. No new verification logic.

| Module | Before | Now (side panel) | Actions in the panel | Full-page exception |
|---|---|---|---|---|
| Dashboard, Reports | figures open record lists in the drawer | unchanged | as the record | — |
| Customers, Customer 360 | drawer | unchanged; sales desk documents on the profile now open on top | profile edit, notes, follow-ups, archive (existing) | new customer form; merge review |
| Direct orders | list → order page | order in the drawer | status, edit, reassign, payments (record, verify, void), refunds, linked cases | new order form (`/crm/orders/new`) and "new case" from an order |
| Sales records, Payments | drawer | unchanged; a native sale opens its order in the drawer | collection verification, website hand-offs (existing rules) | — |
| Quotations | list → quotation page | drawer | accept, send, reject, cancel, revise, convert to order, reassign, edit | new quotation form; "create reservation" form |
| Reservations | list → reservation page | drawer | confirm, cancel, convert to order, reassign | new reservation form |
| Opportunities, website quote requests | drawer | unchanged; their documents now open in the drawer | pipeline, assignment (existing) | "create quotation/order" forms |
| Abandoned checkouts | drawer | unchanged | follow-up and reassignment, customer notes | — |
| Follow-ups and team supervision | customer link → customer page | customer in the drawer | supervision actions stay on the list (existing) | — |
| Service cases | list → case page | drawer | status, priority, owner, due date, activities | new case form |
| Payments to verify, refunds | order link → order page | order or sale in the drawer | verification and refunds on the order | — |
| Products and catalogue | drawer | unchanged | — (read-only) | a master product opens its listings list |
| Shopify historical data | order page; "open the sale" → sale page | order in the drawer with the collection section | collection confirmation (existing rules) | — |
| Digital channels, inbox | inbox workspace | customer, documents and cases from the conversation panel open in the drawer | — | the inbox and channel administration are workspaces |
| Administration, data review | drawer (employees, audit, review items) | unchanged; Shopify identity changes open the customer in the drawer | existing | review queues and cleanup screens |
| Sales workspace, agent workspace | — | customer and order links open in the drawer over the unsaved workspace | — | the workspaces themselves |

## 2. Pages and the records they open

| Page | Opens | Related records reachable in the drawer |
|---|---|---|
| Dashboard | every figure (unchanged) | orders, customers, products, payments |
| Customers / Customer 360 | customer profile (unchanged) | orders, payments, quotation requests, opportunities, calls |
| Products | Product 360 | completed orders, buyers, orders by unidentified purchasers, all orders, quotation requests |
| Sales | order (financial summary, lines, events, payments) | customer, payments |
| Payments | payment record | its order, the order's other payment records, customer |
| Quotation requests | request | customer, product, opportunity |
| Sales opportunities | opportunity | customer, quotation requests, the call it came from |
| Reports | every series cell and every by-source, by-status and by-method row | the matching orders, then each order |
| Data review | test-record orders | the order |
| Workspace overview | agent (today's calls), call | call, customer, opportunity |
| Call history (own and all) | call | customer, opportunity |
| Performance | agent's calls for the selected range | call |
| Quality, Recordings | call | customer, opportunity |
| Employees | employee (profile, role, recent activity; agents: this month's calls) | audit event, calls |
| Audit log | audit event (read-only) | the employee, call, order, opportunity or customer it concerns |
| My account | — (stays a page) | — |

## 3. Metric definitions

Every figure in a drawer is read with the same rules as the list it opens, and the list's count and totals come from the backend over every matching record, never from the visible page.

**Product 360** (Super Admins; agents see the catalogue without sales):
- *Completed orders, units, value*: live lines of this product in confirmed (completed, Option A) orders, test records excluded. Units with no quantity and lines with no amount are counted separately and never as zero. The value is shown only when every line is in one currency.
- *Buyers*: distinct customers with a qualifying purchase (confirmed, identified customer, not a suspected test) of this product.
- *Orders by unidentified purchasers*: completed orders with this product and no resolved customer. They are counted in orders, units and value but never as buyers.
- *All orders*: every order containing the product, whatever its status.
- *Quotation requests*: live requests for the product.
- *First and last sale*: dates of the completed orders above.
- Historical sales carry no catalogue product (their 555 lines are not linked to any product) and are therefore not included; nothing is matched by name.

**Payments:** *recorded* is what the website records as paid; *verified* is backed by a payment record with an amount (`verification`). A payment needing verification, a record removed at the source and a returned order without a refund record are flagged. The drawer offers no collection or refund action of its own (those go through the order's financial workflow, §6.3, which needs the website API).

**Opportunities:** status, owner, follow-up, closing and the linked quotation requests and call, exactly as recorded. No probability, forecast or expected revenue is derived.

**Reports:** a period cell opens the orders of that period, limited to the report's own dates and channel. Orders and order value open every order (`orders_only`), completed sales the confirmed orders, receivables the due or unverified orders, and so on. The drawer's total equals the cell. A payment-method row opens the orders with that method (`unknown` = none recorded).

## 4. Available and not available

| | |
|---|---|
| Implemented and verified on the real data (read-only) | every drawer above, Product 360 figures, payment detail, report drill-downs, call and audit drawers |
| Verified with synthetic data only | opportunity detail, opportunity ↔ quotation request ↔ call links, call → customer links (no opportunity exists, no call outcome is linked to a customer and no quotation request has an opportunity in the database today); multi-channel customers |
| Prepared, waiting for an external integration | collection and refund confirmation (website financial API), automatic synchronisation (reader roles), calls and recordings (telephony provider, recording and transcription switched off) |
| Not available (no data) | links from website orders, quotation requests or calls to customers where the source did not identify one (not manufactured); historical sales by product; probability or forecast for opportunities; held historical rows have no record to open |

## 5. Verification (2026-12-17)

- Backend: `apps/business/tests/test_record_drawer_offline.py` (19 tests: filter SQL, Product 360 SQL, detail SQL, permissions, validation, call-outcome link). Full offline suite: 679 tests, OK (1 skipped). Database tests: **BLOCKED** (no isolated test database).
- Frontend: `src/pages/RecordDrawer.test.tsx` (11 tests); full suite 186 tests passing; type check, lint, format and build clean.
- Read-only reconciliation against the central CRM database (`.local/app360/reconcile.py`, read-only session): 1,514 checks, 0 failures. It covers Product 360 figures against the order lines for every product with lines or quotes, 40 payment details against the payment list, and 985 report cells against their drill-down totals.
- Browser (headless Chrome over a read-only preview that answers GET only, inside rolled-back read-only transactions; English and Arabic Super Admin, English agent; desktop 1440 px and phone 390 px). Sales, payments → order → Back, Product 360 (each figure against its drawer: same count and value; from the list and from the direct page), quotation requests, reports → orders → order → Back, all calls, own calls, performance → calls, employees → audit event → Back, audit → target → Back. In every case the drawer opened on the reading side (right in English, left in Arabic) without errors, raw keys or console errors. The page URL and list were unchanged. Escape, the close button and leaving the page closed it, and Back did not reopen it. On a phone it fills the width without overflow. The agent was refused on sales, payments, quotation requests, opportunities, reports, all calls, performance, employees and audit, saw the catalogue without Product 360 sales figures, and opened their own calls. The opportunities list is empty in the database, so the opportunity drawer is verified with synthetic fixtures only.
- Known limitation: lower records stay mounted while a record is stacked above them, so unsaved input in a lower record (for example a call evaluation) asks for confirmation when going Back past it.
