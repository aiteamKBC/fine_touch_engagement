# T031 — Unified sales workspace: outcome orchestration and append-only interaction records

| Field | Value |
|---|---|
| **ID** | T031 |
| **Created** | 2026-12-28 |
| **Last updated** | 2026-12-28 |
| **Status** | Accepted; **implemented locally, not committed, not deployed**. Migration `orders.0003_sales_interaction` prepared, not applied; database tests BLOCKED |
| **Approval basis** | Owner prompt "Next Phase — Unified Sales Workspace", 2026-12-28 (implementation within the approved B043 scope; release of the migration by the owner) |
| **Related BRDs** | B043, B041, B042 |
| **Related TDRs** | T029, T030, T023, T025, T003, T002 |

## 1. Context
B043 asks for one screen that handles a whole conversation and ends in one of six outcomes. Every outcome already has a use case:
- opportunity, follow-up and lost reason in `leads.services`;
- quotation, reservation, order and conversion in `orders.services`;
- customer registration in `business.services` / `crm`;
- interaction history in `business.interactions` (B042).

The workspace must reuse these and add no rule.

## 2. Decision
### 2.1 One orchestration endpoint, one transaction
`POST /api/v1/crm/sales-workspace/outcomes/` → `apps.orders.workspace.save_outcome`. Inside one database transaction it:
1. Checks the outcome against the employee's permissions:
   - opportunity outcomes need `calls.handle_calls`;
   - document outcomes need `orders.manage_orders`.

   It also checks the outcome's required fields: follow-up time, approved lost reason, conversion only for an order.
2. Optionally records the acquisition source, only when none exists (`business.manage_customers`, audited as on the profile).
3. Runs the outcome's existing use case:
   - **lead, follow-up or no sale:** `leads.services.workspace_opportunity`, a new function composed of existing rules: `_pipeline_open`, `_lock_follow_ups`, the call-outcome supersede rule and `close_lost`;
   - **quotation, reservation or order:** `services.create_quotation`, `create_reservation` or `create_order`, with the workspace request key;
   - **conversion:** `services.convert_quotation` or `convert_reservation`, after `transition_quotation(accepted)` when the customer accepts a sent quotation in the conversation.
4. Writes one conversation-history row with `business.interactions.record`:
   - `source_reference = "sales_workspace:<request key>"`;
   - the channel mapped from the sales channel.
5. Writes one append-only `orders_sales_interaction` row, with lines in `orders_sales_interaction_line`, linking customer, outcome, opportunity, document and interaction.
6. Audits `orders.sales_interaction_recorded`. Each reused use case keeps its own audit.

If any step fails, nothing is kept. The screen therefore never leaves a document without its conversation, or the reverse.

### 2.2 Idempotency
- `orders_sales_interaction` is unique on `(created_by, request_key)`. A repeated request returns the first outcome (HTTP 200), and a different customer or outcome with the same key is refused (`idempotency_conflict`).
- The documents are created with the same request key, so their own `(created_by, request_key)` constraints prevent a second document even under concurrent requests.
- A concurrent duplicate fails on the unique index and re-reads the winner.

### 2.3 Products discussed
- `orders_sales_interaction_line` keeps the catalogue snapshot (title, SKU, master product, catalogue price) and the quantity of each product discussed, or a described custom item.
- It holds no agreed price, discount or total. Price authority and the discount ceiling apply only on quotations, reservations and orders (`pricing.price_lines`, unchanged).
- The opportunity's free-text `interest_summary` receives "quantity × title; … — notes", cut to 500 characters, so existing screens show the interest without change.
- The products of an enquiry's latest conversation are offered for reuse.

### 2.4 Reading
- `GET sales-workspace/customers/{id}/` returns:
  - the surviving customer (merge read-through);
  - phones and e-mails;
  - the acquisition source;
  - open opportunities of the customer group, visible to their owner, supervisors (`orders.supervise_work`) and `business.view_quotes`, with `can_continue` for the owner or supervisors;
  - native documents through the existing `orders.selectors.customer_documents`, with its own scoping, and only for employees who may read sales documents;
  - the last 10 interactions and last 10 workspace outcomes (own outcomes unless the employee sees all documents);
  - the outcomes allowed to the employee.
- `GET sales-workspace/identify/?phone=` returns the number's current owner through `crm.selectors.customer_id_for_phone`. It follows merges and never creates anything.

### 2.5 Integrity
- Both new tables are append-only. Triggers reuse `orders_append_only` and `orders_forbid_delete` from orders.0002.
- Foreign keys are `PROTECT`. CHECK constraints tie each outcome to its record:
  - an opportunity for lead, follow-up and no sale;
  - the document for quotation, reservation and order;
  - the time for follow-up;
  - the reason for no sale;
  - `converted` only for an order.
- Workspace rows keep their original customer. Readers use `customer_group`, as every B042 per-customer read does.
- The UAT cleanup preview lists `sales_interactions` among the engagement history it reports. Nothing is changed by a cleanup.
- No path records, verifies or confirms a payment, collection or delivery.

### 2.6 Frontend
- `SalesWorkspace.tsx` composes the existing pieces: `CustomerPicker`, `LinesEditor` (catalogue search, variants, stock information, permission-based price and discount inputs), `TotalsBox` with `previewTotals`, `useConfirm` and the label helpers.
- The draft is a single state object, so changing the outcome keeps everything.
- `useBlocker` and `beforeunload` protect unsaved work.
- There is one request key per conversation, renewed only after a successful save or a deliberate new conversation.
- **Product thumbnails:** `LinesEditor` and its catalogue search take an opt-in `showImages`, which only the workspace sets. They show the `image_url` the product list and product detail already return, through the existing `ProductImage` component. Products reused from an earlier conversation get `image_url` from `business.selectors.primary_image_urls`, the same primary-image query as the product list, only for employees with `business.view_catalogue` (otherwise null). Images are never stored on workspace lines.
- **Draft recovery (`workspaceDraft.ts`):**
  - the draft and its request key are kept in the tab's `sessionStorage` under the signed-in employee's key (they survive a refresh and the browser's session restore, and are gone when the tab closes);
  - drafts of other accounts found in the tab are removed when read, drafts older than 12 hours are discarded, and signing out removes every draft;
  - only conversations with content beyond an opened customer are kept, and nothing is written while the recover-or-discard choice is open;
  - recovery restores the request key, so a save that already reached the server returns that record (idempotency) instead of creating a second one;
  - the draft is cleared after a successful save or a confirmed discard.
  `localStorage` was rejected because customer details would outlive the tab on shared office computers; a server-side draft was rejected for the reason in §3.
- **Responsible employee:** the default is the signed-in employee, shown on screen. For new documents, an employee with `orders.supervise_work` gets the document form's `StaffSelect` with the same staff list, and the workspace passes `responsible_id` to the existing create services, which apply `orders.common.responsible_for` unchanged. Conversions keep the source document's responsible employee; opportunities keep the existing owner rules.

### 2.7 Lifecycle compatibility (B042)
- `apps.orders.workspace` and `leads.services.workspace_opportunity` never write `crm.customer.lifecycle_stage` and never call the lifecycle evaluation.
- A workspace order is created through `orders.services.create_order`, which does not evaluate the lifecycle. Its later delivery, completion or cancellation goes through `change_order_status`, which calls the existing `business.lifecycle.qualify_safely` after commit: the B042 single purchase rule, recomputed from the records, forward only, and writing nothing until the lifecycle is activated.
- Offline tests check these points statically and with mocks (`LifecycleCompatibilityTests`). The database journeys stay BLOCKED.

## 3. Alternatives rejected
- **Screen-side orchestration over the existing endpoints:** not atomic, no cross-step idempotency, products discussed without a document lost.
- **A draft "sales session" table:** a second source of truth for commercial data.
- **Storing interest lines on `leads_opportunity`:** it would make the opportunity's interest editable history-less. The append-only per-conversation lines keep every conversation.

## 4. Migration
`orders.0003_sales_interaction`:
- creates the two tables, their constraints and indexes, and four triggers;
- changes no existing table, view or row;
- depends on `business.0009`, `crm.0010`, `leads.0004` and `orders.0002`, so it is applied after the B042 migrations.

Reverse drops the triggers and tables, and is safe only before any production use.

## 5. Consequences
- One more write path into `business_customer_interaction`, which the B042 design reserved for staff screens and adapters.
- `leads.services` gains `workspace_opportunity`. `orders.vocabulary` gains the outcome vocabulary and channel mappings. `business.uat_cleanup` gains one engagement-history count. `business.selectors` gains `primary_image_urls`.
- The shared `LinesEditor` gains an opt-in `showImages`. Screens that do not set it are unchanged.
- The existing pages and endpoints are unchanged.

## 6. Revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-28 | Created and accepted; implemented locally | Owner prompt "Next Phase — Unified Sales Workspace" |
| 2026-12-28 | Added product thumbnails, draft recovery in `sessionStorage`, the responsible-employee choice and the lifecycle compatibility section (§2.6, §2.7) | Owner prompt "Complete the following targeted B043 improvements before release", 2026-12-28. The first version kept the draft only in the open page and had no responsible-employee choice. No migration and no schema change |
