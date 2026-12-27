# Native sales — quotations, reservations, orders, payments, refunds and service cases

Part of the database documentation ([../database.md](../database.md)). Governing records: [B041](../../BRDs/B041-native-engagement-center-sales-quotations-orders-payments-and-service.md), [T029](../../TDR/T029-native-sales-documents-ledger-and-unified-integration.md). Last updated: 2026-12-27.

**Status:** 🟡 **prepared, not applied.** The migrations exist in the working tree only; they have not been executed against any database (there is no isolated test database). Apply them only through the guarded procedure ([../ENVIRONMENTS.md §4](../ENVIRONMENTS.md)), with owner authorisation, in this order:

| # | Migration | Effect |
|---|---|---|
| 1 | `crm.0009_native_sale_lifecycle_evidence` | `crm.record_channel_purchase` accepts `engagement_center:` evidence; contract 2.5.0. Lifecycle stays off (`CRM_CHANNEL_LIFECYCLE_ENABLED=False`) |
| 2 | `leads.0004_opportunity_pipeline` | `leads_opportunity` + `stage` (db default `new`), `estimated_value`, `lost_reason`, `close_note`, `outcome_reference`, `closed_by_id`; checks `leads_opp_stage_valid`, `leads_opp_lost_reason_consistent`, `leads_opp_estimated_value_not_negative` |
| 3 | `business.0007_customer_profile` | New table `business_customer_profile` |
| 4 | `orders.0001_initial` | New `orders_*` tables (below) |
| 5 | `orders.0002_integrity_and_seed` | Triggers, number sequences, `crm.channel_status_map` rows for `engagement_center`, role permissions |
| 6 | `unified.0005_native_sales` | `CREATE OR REPLACE` of `unified.sale`, `sale_line`, `payment`, `customer_360`, `sale_event` with a native branch |

All six are additive. No existing row is changed, apart from the five view definitions and the CHECK replaced in `crm.0009`. No website database, mirror table or synchronisation object is touched.

## 1. Tables (`orders.0001`)
All primary keys are UUIDv7, except the event and activity logs, which use bigint. Every foreign key is `PROTECT`. Money is `numeric(12,2)` in EGP.

| Table | Purpose | Key columns and rules |
|---|---|---|
| `orders_quotation` | Quotation | `number` unique (`QT-YYYY-NNNNNN`, revision `-R<n>`), `customer_id` → `crm.customer`, `opportunity_id`, `sales_channel`, `responsible_id`, `created_by_id`, `request_key`, `version`, `subtotal`/`discount_total`/`delivery_charge`/`total`, `status` (draft, sent, accepted, rejected, expired, superseded, converted, cancelled), `revision`, `revises_id` (one-to-one), `valid_until`, `sent_at`, `decided_at`, `decision_reason` |
| `orders_quotation_line` | Quotation line (price snapshot) | `position`, `product_key`, `variant_key`, `master_product_id`, `is_custom`, `title`/`title_en`, `sku`, `catalogue_unit_price`, `unit_price`, `quantity`, `discount_amount`, `line_total` (CHECK = quantity × unit_price − discount) |
| `orders_reservation` | Reservation (never holds website stock) | `number` (`RS-…`), `status` (inquiry, requested, confirmed, expired, converted, cancelled), `quotation_id`, `reserved_until` (required when confirmed; at most 90 days), `closed_at`, `close_reason` |
| `orders_reservation_line` | Reservation line | as quotation line |
| `orders_order` | Native order | `number` (`SO-…`), `status` (confirmed, preparing, ready_for_dispatch, shipped, delivery_failed, delivery_postponed, delivered, completed, cancelled), `quotation_id` and `reservation_id` (one-to-one: converted once), `delivery_address`, `scheduled_delivery_date`, `delivered_at`, `completed_at`, `cancelled_at`, `cancel_reason` (required when cancelled) |
| `orders_order_line` | Order line | as quotation line; editable only while the order is `confirmed` |
| `orders_order_event` | Order history (append-only) | `kind`, `from_status`, `to_status`, `reason`, `metadata`, `actor_id`, `occurred_at` |
| `orders_payment` | Collection ledger (append-only) | `amount` > 0, `method` (cash, card, bank_transfer, mobile_wallet, instapay, cheque, other), `received_at`, `reference`, `note`, `recorded_by_id`, `request_key` (unique per recorder), `replaces_id` (one-to-one), `verified_at`/`verified_by_id`/`verification_note` (CHECK verifier ≠ recorder), `voided_at`/`voided_by_id`/`void_reason` |
| `orders_refund` | Refund | `amount`, `method`, `reason`, `status` (requested, initiated, completed, cancelled), `reference`, requested/initiated/completed/cancelled by and at, `cancel_reason` |
| `orders_service_case` | Customer service case | `number` (`CS-…`), `customer_id`, `order_id` (optional), `sale_key` (optional website or historical sale, validated against the customer), `category`, `priority` (low, normal, high, urgent), `status` (open, in_progress, waiting_customer, resolved, closed, cancelled), `subject`, `description`, `resolution` (required when resolved or closed), `owner_id`, `due_at`, `version` |
| `orders_case_activity` | Case notes and history (append-only) | `kind`, `body`, `from_value`, `to_value`, `actor_id`, `occurred_at` |
| `business_customer_profile` | Acquisition source (`business.0007`) | `customer_id` (primary key → `crm.customer`), `acquisition_channel` (CHECK list), `acquisition_note`, `updated_by_id`, `updated_at` |

Every document table carries a `version` (optimistic lock), a `request_key` that is unique per creator (idempotent retries), and indexes on customer and creation time, responsible employee and status, and status and time.

## 2. Database rules (`orders.0002`)
| Function or trigger | Rule |
|---|---|
| `orders_forbid_delete` | DELETE is refused on every `orders_*` table (cancel instead) |
| `orders_append_only` | `orders_order_event` and `orders_case_activity` refuse UPDATE |
| `orders_line_guard` | Lines change only while the parent quotation is a draft, the reservation is open, or the order is confirmed |
| `orders_order_guard`, `orders_quotation_guard`, `orders_reservation_guard`, `orders_refund_guard` | Status changes follow the transition tables in `apps/orders/vocabulary.py` |
| `orders_payment_guard` | Core payment fields never change. Verification and void can each be set once, and never both |
| Sequences `orders_quotation_number`, `orders_reservation_number`, `orders_order_number`, `orders_case_number` | Concurrency-safe, unique document numbers (a sequence may skip values after a rolled-back transaction) |

## 3. Status mapping and unified views
`orders.0002` inserts `crm.channel_status_map` rows with `source_system = 'engagement_center'`:
- **Orders.** Delivered and completed map to `completed` (a confirmed sale). Cancelled maps to `cancelled`. Every other status maps to `open`.
- **Collections.** Recorded and verified map to `paid`. Voided maps to `failed`.
- **Order payment summaries.** paid → `paid`; partially_paid and unpaid → `unpaid`; refunded → `refunded`.
- **Refunds.** Requested and initiated map to `unpaid`. Completed maps to `paid`. Cancelled maps to `failed`.

`unified.0005` adds a native `UNION ALL` branch to the five views:
- the sale key is `engagement_center:<order uuid>`, `channel_code` is NULL, and every column is cast to the live view types (`numeric(14,2)`, `varchar`);
- `apps.business.finance` reports website order figures without `engagement_center` and adds `direct_orders`, `direct_order_value`, `direct_confirmed_sales` and `direct_confirmed_sales_value`;
- verified native collections join the staff-verified union (`basis = staff_verified`);
- the channel selector scope `direct` selects these rows.

## 4. Rollback
Each migration has a reverse:
- `unified.0005` restores the `0001`/`0004` view bodies;
- `orders.0002` drops its triggers, functions, sequences, status-map rows and permission grants;
- `orders.0001` drops the tables;
- `business.0007` drops the profile table;
- `leads.0004` drops the added columns;
- `crm.0009` restores the 0008 check.

Reverse in the opposite order, and only before any real native record exists. Once records exist, rollback destroys financial history and needs owner approval; prefer a forward fix.

## 5. Verification
- **Offline:** model, constraint and SQL-text tests in `apps/orders/tests/test_native_sales_offline.py` and the updated business tests pass.
- **Database-backed:** reconciliation scenarios in `test_native_sales_db.py` (tag `cloud`) are **BLOCKED**; no isolated database.
