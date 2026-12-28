# Unified sales workspace (B043 / T031)

**Status: 🟡 prepared 2026-12-28, not applied.**
- Source: owner prompt "Next Phase — Unified Sales Workspace" ([B043](../../BRDs/B043-unified-sales-workspace.md), [T031](../../TDR/T031-unified-sales-workspace-architecture.md)).
- The SQL has not been executed anywhere, because there is no isolated database.
- Applying it needs owner authorisation and the guarded procedure (ENVIRONMENTS §4).

| # | Migration | Content | Depends on |
|---|---|---|---|
| 1 | `orders.0003_sales_interaction` | Tables `orders_sales_interaction` and `orders_sales_interaction_line`, their constraints and indexes; four triggers (no update, no delete) reusing `orders_append_only()` and `orders_forbid_delete()` from orders.0002 | `orders.0002`, `leads.0004`, `crm.0010`, `business.0009` |

**Order and scope:**
- Apply after the four B042 migrations (`crm.0010`, `business.0008`, `business.0009`, `unified.0006`).
- The migration is additive: no existing table, view, function or row changes, and nothing is written to `crm`, `unified`, a website, a mirror or synchronisation.

## 1. `orders_sales_interaction` (append-only)
One saved outcome of the sales workspace, linking the records it produced. It is a link record, never a copy of commercial data.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK (uuid7) | |
| `request_key` | uuid | One per conversation (idempotency) |
| `created_by_id` | FK `accounts_user` (PROTECT) | The employee |
| `customer_id` | uuid, FK `crm.customer` (PROTECT) | The customer at saving time (kept after a merge; read through `customer_group`) |
| `outcome` | varchar(20) | `lead`, `follow_up`, `quotation`, `reservation`, `order`, `no_sale` |
| `sales_channel` | varchar(20) | Native sales channel (`orders.vocabulary.SALES_CHANNELS`) |
| `direction` | varchar(10) | `inbound` (the customer contacted us) or `outbound` |
| `notes` | varchar(1000) | Requirements, preferences, questions, follow-up reason (also stored as the interaction summary) |
| `interaction_id` | FK `business_customer_interaction` (PROTECT), nullable | The conversation-history row written in the same transaction |
| `opportunity_id` | FK `leads_opportunity` (PROTECT), nullable | Created or continued opportunity; also the continued opportunity of a document outcome |
| `quotation_id`, `reservation_id`, `order_id` | FK `orders_*` (PROTECT), nullable | The document created or converted |
| `converted` | boolean | The order came from an existing quotation or reservation |
| `follow_up_due_at` | timestamptz, nullable | Follow-up time of a follow-up outcome |
| `lost_reason` | varchar(30) | Approved loss reason of a no-sale outcome, otherwise empty |
| `created_at` | timestamptz | |

**Constraints:**
- `orders_sint_outcome_valid`, `orders_sint_channel_valid`, `orders_sint_direction_valid`;
- `orders_sint_opportunity_outcome`: lead, follow-up and no sale carry an opportunity;
- `orders_sint_quotation_outcome`, `orders_sint_reservation_outcome`, `orders_sint_order_outcome`: a document outcome carries its document;
- `orders_sint_converted_is_order`, `orders_sint_follow_up_has_due`, `orders_sint_lost_reason_consistent`;
- `orders_sint_one_per_request`: unique `(created_by, request_key)`.

**Indexes:** `orders_sint_customer_idx` `(customer, -created_at)` and `orders_sint_opp_idx` `(opportunity, -created_at)`.

**Triggers:** `orders_sales_interaction_append_only` (BEFORE UPDATE) and `orders_sales_interaction_no_delete` (BEFORE DELETE).

## 2. `orders_sales_interaction_line` (append-only)
The products discussed in one conversation. Each line holds the catalogue snapshot and quantity only. Agreed prices, discounts and totals exist only on quotations, reservations and orders.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `interaction_id` | FK `orders_sales_interaction` (PROTECT) | |
| `position` | smallint | Unique per interaction |
| `product_key`, `variant_key` | varchar(220) | Catalogue product (empty for a custom item) |
| `master_product_id` | uuid, nullable | Snapshot |
| `is_custom` | boolean | Described item without a catalogue product |
| `title`, `title_en`, `sku`, `description` | varchar | Snapshot (title required) |
| `catalogue_unit_price` | numeric(12,2), nullable | Catalogue price at the time; null for price on request or custom items |
| `quantity` | integer | 1–10,000 |

**Constraints:** `orders_sintline_quantity_range`, `orders_sintline_product_or_custom`, `orders_sintline_title_present`, `orders_sintline_position_unique`.

**Triggers:** `orders_sales_interaction_line_append_only` and `orders_sales_interaction_line_no_delete`.

## 3. Rules enforced outside the schema (`apps.orders.workspace`)
- **Atomicity.** Each outcome runs in one transaction:
  1. the existing use case (opportunity, follow-up, lost, quotation, reservation, order, conversion);
  2. one `business_customer_interaction` row (`source_reference = "sales_workspace:<request key>"`);
  3. one `orders_sales_interaction` row with its lines;
  4. the audit event `orders.sales_interaction_recorded`.
- **Idempotency.** A repeated request key returns the first row. Documents use the same request key, so they are never created twice either.
- **What is never written.** No payment, verification, collection, delivery, stock or lifecycle change is written by the workspace.
- **UAT cleanup.** The B042 preview counts `sales_interactions` among the customer's engagement history. A cleanup never changes these rows.

## 4. Rollback
- `migrate orders 0002`: drops the four triggers and both tables.
- This is safe only before any production use. After use, rows are kept, because they are the conversation record behind opportunities and documents.
- No other object is affected.
