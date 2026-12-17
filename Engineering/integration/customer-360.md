# Customer 360 side drawer

| | |
|---|---|
| **Status** | 🟢 Implemented 2026-12-17 (owner prompt "Implement Customer 360° Side Drawer") |
| **Governing documents** | [B040](../../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md) (§15 Option A, §15b dashboard rules, §15c payment workflow), [T028](../../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md), [B039](../../BRDs/B039-central-crm-database-and-historical-customer-and-sales-import.md) |
| **API** | [API_CONTRACTS.md §6.4](../API_CONTRACTS.md) |
| **Migrations** | None. No model, view or database change. |

## 1. What it is

On the Customers page, clicking a customer opens the Customer 360 profile in the existing side drawer, over the list. Nothing navigates: the list keeps its search, filters, sorting, page and scroll position, and the selected sales channel.

The same profile serves three places:
- the Customers page drawer;
- the dashboard drawer;
- the customer's page (`/crm/customers/{id}`), which stays for direct and shared links.

**How the drawer behaves:**
- **Customer names:** a name in the list stays a real link. A plain click opens the drawer; a modified click (new tab) opens the page.
- **Closing:** the close button, Escape, or a click outside. Unsaved input (a contact being typed) asks for confirmation first.
- **Layers:** orders and quotation requests open on top of the customer. "Back" returns to the customer as it was left (open tab, list page, scroll position): on the Customers page the drawer keeps lower layers mounted (`DrillProvider keepLayers`). The dashboard drawer is unchanged.
- **Language and screen size:** Arabic opens from the left (RTL) and English from the right (LTR). On small screens the drawer is full width and the tab strip scrolls.

## 2. Sections

Tabs are loaded when first opened and kept while the profile is open.

| Tab | Shown to | Content | Source |
|---|---|---|---|
| Overview | everyone with `view_customers` | Name, type, stage, registration source, sales channels, registration date, preferred language, first and latest purchase, suspected-test and lifecycle warnings. Orders count; with `view_sales`: completed sales, collected from completed sales (split by evidence basis), verified collection, outstanding, returned orders, confirmed refunds, net collections | `GET customers/{id}/?channel=` |
| Orders | `view_customers` (amounts only with `view_sales`) | Every order linked to the customer, historical and website, with reference, date, source, amount, status, payment status and method, recorded paid with evidence basis, outstanding. Test records are listed and marked | `GET customers/{id}/sales/?channel=` |
| Payments and refunds | `view_sales` | The customer's payment and refund records with evidence basis; gross collections, confirmed refunds, net collections, payments to verify | `GET payments/?customer=&channel=` |
| Contact details | `view_customers` | Phones and e-mails with primary, verified and source; addresses with default and source; sales-channel accounts (type and link date, no external IDs); adding a contact detail (existing action, `manage_customers`) | `GET customers/{id}/`, `POST customers/{id}/contacts/` |
| Quotations and opportunities | `view_quotes` | Quotation requests (test records marked) and opportunities with status and follow-up | `GET quotes/?customer=&include_test=true`, `GET opportunities/?customer=` |
| Calls and follow-ups | everyone with `view_customers`; follow-ups need `view_quotes` | Calls with a recorded outcome linked to the customer (all channels; calls have no channel); follow-ups (opportunities with a due date, pending or completed) | `GET customers/{id}/timeline/?entry_type=call_outcome`, `GET opportunities/?customer=` |
| Activity | `view_customers` (amounts with `view_sales`) | Chronological orders, quotation requests, opportunities and call outcomes, with source and time | `GET customers/{id}/timeline/?channel=` |

## 3. Data rules

- **Linking:** records are linked only through `customer_id`, as identity resolution and staff review set it. There is no name matching, merging or classification. Payment records reach a customer only through their order (`sale_key` → `unified.sale.customer_id`).
- **Same figures as the dashboard:**
  - The overview uses `finance.figures_sql` plus the payment figures (`payment_figures(customer_id=…)`).
  - Test records are excluded, as on the dashboard, and suspected-test orders stay included and marked.
  - Order, payment and refund statuses stay independent.
  - Collections carry their evidence basis (gateway verified, historical record, not verified).
  - Returns are not refunds.
  - Summed over all customers, the figures equal the dashboard figures of customer-linked records (§5).
- **Channel scope:**
  - Every figure and list follows the Global Channel Selector, and the drawer states its scope.
  - "All channels" covers both channels and historical sales.
  - Calls are not tied to a channel, so the calls list always covers every call. With a channel selected, the activity list says that calls and records without a channel are not listed.
- **Missing vs zero:** a missing amount shows "—". A figure with missing or unverified parts carries the existing "Incomplete" reasons. Zero shows as 0.
- **Permissions:**
  - The existing permissions decide everything, and a `customer` filter never widens access.
  - Agents see orders and statuses without amounts, contacts, calls and activity. They do not see the payments or quotations tabs, and no money figure.
  - `collection_rate` is now removed with the other money figures for users without `view_sales`. Before this change it was still returned on the customer orders summary.
- **No external access:** nothing reads the website databases. Everything comes from the central CRM views.

## 4. Available and not available

| Area | State |
|---|---|
| Orders, payments, refunds, contacts, addresses, quotation requests, opportunities, follow-ups, calls with an outcome, activity | Available |
| Adding a contact detail | Available (existing action, unchanged) |
| Order payment actions inside the drawer | Shown as in the order view; unavailable until the website financial APIs exist ([payment-collection-workflow.md](./payment-collection-workflow.md)) |
| Call recordings and transcripts | Not available: the recording and transcription foundation is switched off (T026). Nothing is shown and nothing is claimed |
| Callbacks for missed calls | Not shown: a callback holds only a phone number, not a customer link; matching by number would be an inference |
| Calls without a saved outcome | Not shown: a call is linked to a customer only by its outcome |
| Editing customer details, merging, stage changes | Not added (out of scope) |

## 5. Verification (2026-12-17)

- **Backend:** `apps/business/tests/test_customer360_offline.py`:
  - SQL scope of the customer filters;
  - channel scope of the profile;
  - masking;
  - API parameters and permissions.
  - Full backend suite: 661 tests OK (1 skipped).
- **Frontend:** `src/pages/CustomerDrawer.test.tsx`:
  - drawer open and close, with the list state preserved;
  - channel figures;
  - historical and multi-channel orders;
  - nested order and back;
  - payments;
  - calls and follow-ups;
  - empty states;
  - agent permissions;
  - Arabic RTL;
  - the direct URL.
  - Full frontend suite: 175 tests.
- **Read-only reconciliation:** `.local/customer360/reconcile.py`, against the central CRM with the session forced read-only. **474 of 474** checks passed:
  - For each sampled customer and channel (all, Kent Fine Touch, Kent WNL), the profile figures equal the customer's own order and payment lists.
  - Every listed order, payment, quotation request and opportunity belongs to the customer, with no duplicates.
  - Net collections = gross − refunds.
  - Summed over all customers, the figures equal the dashboard figures of customer-linked records.
  - Data limit: today only historical sales are linked to customers (555 sales, 524 customers). The 8 Kent Fine Touch orders, the Kent WNL order, the 2 quotation requests and all call outcomes are not linked to any customer yet. Multi-channel and website-order profiles are therefore verified with synthetic fixtures (frontend tests), not live records.
- **Browser:** `.local/customer360/c360_browser.mjs`, through the read-only preview harness, in English (Super Admin), Arabic (Super Admin) and as an agent. All passed:
  - the drawer opens on the right (LTR) or left (RTL), and the URL does not change;
  - every tab loads, with no raw keys or console errors;
  - an order opens on top and Back returns to the Orders tab;
  - Escape, an outside click and the close button all close the drawer, and the list page, sorting and scroll position are kept;
  - the Kent Fine Touch scope is stated;
  - the direct URL opens the full page;
  - on a 390 px mobile screen the drawer is full width, the tabs scroll and the page has no overflow;
  - agents see no payments or quotations tab and no order links.
- **Database integration tests:** BLOCKED / NOT VERIFIED (there is no isolated test database).
