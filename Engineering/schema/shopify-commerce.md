# Shopify commerce: store connections, local copy and unified views (B049 / T037)

**Status: 🟢 applied to the central CRM database on 2026-12-30** (owner prompt "B045–B049 — Approved Production Release"; tables empty, no store, every switch off; the former store's historical import not run). The migration files exist in `backend/apps/shopify/migrations/`, `backend/apps/crm/migrations/` and `backend/apps/unified/migrations/`.
- **Source:** owner prompt "B049 — Shopify Commerce Integration", 2026-12-30 ([B049](../../BRDs/B049-shopify-commerce-integration.md), [T037](../../TDR/T037-shopify-commerce-integration-architecture.md)).
- **Related:**
  - [central-crm-master-model.md](./central-crm-master-model.md) (source registry, status map, identity review);
  - [customer-identity-and-merge.md](./customer-identity-and-merge.md) (B042 identity rules, merged-customer read-through);
  - [native-sales.md](./native-sales.md) (unified views 0005);
  - [central-crm-financial-reporting.md](./central-crm-financial-reporting.md) (financial classes and verified collections).
- **Validated 2026-12-30 on a disposable isolated PostgreSQL 18.7 database** (owner-approved, synthetic data only; [validation report](../integration/shopify-validation-report.md)): forward from empty, rollback of each migration, re-apply, and `makemigrations --check` (no changes). The SQL has **not** run on the shared or production database. Applying it there needs owner authorisation and the guarded procedure (ENVIRONMENTS §4).
- **No live connection exists.** The tables are filled only by mocked Shopify payloads in local tests. No real store, person or order may be stored until the owner authorises activation (B049 §8b SH-1 to SH-3).

| # | Migration | Content | Depends on |
|---|---|---|---|
| 1 | `shopify.0001_initial` | Creates schema `src_shopify` (PUBLIC revoked) and the four `public.shopify_*` tables and twelve `src_shopify.*` tables below, with constraints and indexes, plus the unmanaged permission holder `ShopifyAccess` (`manage_stores`, `view_reports`). Reverse drops the tables and the schema | User model |
| 2 | `shopify.0002_integrity_and_seed` | `public.shopify_forbid_delete()` and a BEFORE DELETE trigger on all 16 tables (rows are never deleted; removals are tombstones). Permission seed: `super_admin` gets `manage_stores` and `view_reports` | `shopify.0001`, `accounts.0003` |
| 3 | `crm.0011_shopify_channel` | Registry row `crm.source_system('shopify', kind sales_channel, is_active false)`, inserted with `ON CONFLICT DO NOTHING`. 18 `crm.channel_status_map` rows (order and payment domains; only `delivered` counts as a confirmed sale). `crm.record_channel_purchase` accepts `shopify`. Contract 2.7.0. Reverse removes the status rows and sets the registry row inactive (registry rows are permanent; the delete trigger forbids removal) | `crm.0010` |
| 3b | `shopify.0003_identity_changes_and_background_runs` (finalisation 2026-12-30) | Tables `shopify_identity_baseline` and `shopify_identity_change` (SH-9, below); `shopify_sync_run` gains status `queued`, `current_resource` and `progressed_at` (manual runs in the background worker); the no-delete trigger covers the two new tables. Reverse drops the triggers, the tables and the fields | `shopify.0002`, `crm.0011` |
| 3c | `shopify.0004_history_import` (former store, 2026-12-30) | Store status `closed` (history only) added to the status check; tables `shopify_history_batch` and `shopify_history_record` (below) with BEFORE DELETE triggers; table `src_shopify.discount`; `src_shopify.order` gains `tags` (text), `discount_codes` (JSON list) and `shipping_method`. Reverse drops them; it is refused while a closed store exists | `shopify.0003` |
| 4 | `unified.0007_shopify` | Adds a Shopify branch to `unified.sale`, `payment`, `sale_line`, `sale_event`, `sale_contact`, `customer_360` (abandoned checkouts), `channel_product`, `channel_product_detail`, `channel_variant` and `product_media`. The 0006 merged-customer read-through and test-cleanup wrappers are kept. Reverse restores the 0006/0005 definitions | `unified.0006`, `crm.0011`, `shopify.0002` |
| 3d | `shopify.0005_history_recognition` (final release readiness, 2026-12-30) | Table `shopify_history_recognition` (below) with a BEFORE DELETE trigger; hold reason `probable_existing_sale` added to the `shopify_history_record.reason` check. Reverse drops the trigger and the table and restores the reason list | `shopify.0004` |
| 3e | `shopify.0006_history_payment_acceptance` (SH-17, 2027-01-01; **applied to the central CRM database on 2027-01-01**, after a verified backup; table empty until the owner-approved run) | Table `shopify_history_payment_acceptance` (below) with a BEFORE DELETE trigger (`public.shopify_forbid_delete()`). Reverse drops the trigger and the table. Until it is applied, `business.finance.acceptances_ready()` is false and every figure is as before | `shopify.0005` |
| 5 | `unified.0008_closed_shopify_store` (former store, 2026-12-30) | `unified.channel_product` and `channel_variant`: products of a closed store are `hidden`, not purchasable, unpriced and `not_tracked` (original status kept in `source_status`). `unified.payment.reference` is NULL for synthetic (negative) transaction IDs. Reverse restores the 0007 definitions | `unified.0007`, `shopify.0004` |

**Order and scope:**
- Apply after the B042/B043 migrations already in production, in the order above (Django resolves it).
- They are independent of the omnichannel migrations (`messaging.*`, `leads.0005`).
- They are additive. The only existing objects changed are the unified views (re-created with an extra `UNION ALL` branch; existing rows are unchanged), `crm.record_channel_purchase`, `crm.contract_version()`, and the seeded registry, status map and permission rows.
- No website mirror, `sync` table, website synchronisation setting or historical record is touched.

**Shared-code changes that go with the schema** (no migration):
- `channel_sync.identity` reads two Shopify identity queries only when asked for `shopify` by name (`EXPLICIT_ONLY`), so website cycles are unchanged. Shopify identities keep no `sync.identity_baseline` row, because baselines reference the website `sync.source` rows; Shopify keeps its own baselines and change records (`shopify.0003`), evaluated with the same rule functions (`live_identities`, `identity_hashes`, `changed_identity_fields`, `assess_changes`).
- `business.finance` adds gateway-verified Shopify collections when `src_shopify.transaction` exists.
- `business.collection_verification` treats `shopify` as a website channel for the cash-on-delivery verification (D-A, extended by the owner on 2026-12-30).

## Tables

### `public` (administration)
| Table | Purpose | Key columns and rules |
|---|---|---|
| `shopify_store` | One row per connected store | `ref` (unique, `^[a-z][a-z0-9_]{1,19}$`), `shop_domain` (unique, `*.myshopify.com`), `name_ar`, `name_en`, `currency`, `status` (`disabled`/`active`/`paused`/`uninstalled`, default `disabled`), `credential_ref` (environment-variable suffix only; **no secret is stored**), `webhooks_enabled` and `sync_enabled` (default false), `reconcile_cursor`, `last_import_at`, `last_reconcile_at`, `last_event_at`, `last_error` (code only), `health` and `health_checked_at`, `uninstalled_at`, `created_by` |
| `shopify_webhook_event` | Every verified delivery | Unique (`store`, `webhook_id`) gives exactly-once storage. Also `topic`, `api_version`, `triggered_at`, `shopify_event_id`, `payload` (JSON; blanked by the retention purge, `payload_purged_at`), `payload_sha256`, `status` (`received`/`processed`/`ignored`/`failed`), `attempts`, `next_attempt_at` (backoff 1, 5, 15, 60, 240 min; at most 6 attempts), `last_error` (exception class name only) |
| `shopify_sync_run` | Import and reconciliation runs | `kind` (`initial_import`/`reconcile`), `status` (`queued`/`running`/`completed`/`failed`; at most one queued or running run per store, enforced by the service under a store lock), `since`, `counts` (JSON counters, no data; `<resource>:withheld_fields` counts protected fields Shopify withheld), `error_code` (`worker_not_started`, `interrupted`, `queue_unavailable`, provider codes or an unavailability reason), `started_by`, `current_resource` and `progressed_at` (progress after every page; a run without progress for 2 hours, or queued for 30 minutes, is closed as failed) |
| `shopify_identity_baseline` | Last observed state of a linked Shopify identity (SH-9) | `store`, `reference_type` (`customer_account`/`order_contact`), `external_id` (`<store_ref>:<id>`; unique with the type), `customer`, `name_hash`, `phone_hash`, `email_hash` (HMAC-SHA256 with the server secret; never values; blanked by a privacy redaction), `observed_at` |
| `shopify_identity_change` | Later change of a linked Shopify identity, for staff review (SH-9) | `store`, `reference_type`, `external_id`, `customer`, `field_name` (`name`/`phone`/`email`/`*`), `rule` (`channel_name_changed`, `channel_phone_changed`, `channel_phone_on_other_customer`, `channel_email_changed`, `channel_email_on_other_customer`, `source_record_deleted`), `crm_value_hash`, `source_value_hash`, `status` (`open`/`reviewed`), `outcome` (empty while open; `crm_updated`/`no_change` once reviewed, CHECK), `reviewed_by`, `reviewed_at`, `detected_at`. Partial unique (`reference_type`, `external_id`, `field_name`, `source_value_hash`) where open: one open record per field and observed value. Never applied to the CRM |
| `shopify_history_batch` | One executed historical import (former store, 2026-12-30) | `store`, `status` (`completed`/`reverted`), `parser_version`, `plan_digest` (64 hex, CHECK), `manifest` (file names, sizes, SHA-256, row counts; no data), `statistics` and `reconciliation` (aggregates), `approval_reference` (required, CHECK), `actor_reference`, `created_at`, `reverted_at`/`reverted_by_reference` (both or neither, CHECK). Deletes refused |
| `shopify_history_record` | One planned decision of a batch | `batch`, `entity` (`customer`/`product`/`order`/`abandoned_checkout`/`discount`/`inventory_level`/`product_link`/`master_product`), `source_key`, `target_key`, `action` (`created`/`unchanged`/`updated`/`linked_existing`/`held_for_review`/`excluded`), `reason`, `matched_sale_keys` (JSON), `content_hash`, `payload` (normalised content, **only** for held records, CHECK), `resolution` (`import`/`duplicate`), `resolved_by_reference`, `resolved_at`. Unique (`batch`, `entity`, `source_key`). Deletes refused. Reasons: `possible_existing_sale`, `probable_existing_sale` (same customer and amount within 3 days: never proof on its own, 2026-12-30), `several_existing_sales`, `matches_held_register_row`, `missing_identifier`. A `linked_existing` or `duplicate` record keeps the Shopify association with the existing sale in `matched_sale_keys` |
| `shopify_history_recognition` | Owner-approved historical sale recognition of a closed store's order (SH-14, 2026-12-30) | `store`, `order_key`, `sale_key`, `basis` (fixed `shopify_historical_recognition`, CHECK), `net_amount` (at recognition), `approval_reference` (non-empty, CHECK), `recognised_by_reference`, `recognised_at`, `voided_at`/`void_reason`/`voided_by_reference` (void needs a reason, CHECK). Unique `order_key` while not voided. Read by `business.finance.facts_sql` (closed stores only): the sale is `financial_class = confirmed` with `is_historical_recognition`; `unified.sale` is unchanged. Deletes refused |
| `shopify_history_payment_acceptance` | Owner-approved acceptance of a successful payment recorded in a closed store's exports (SH-17, 2027-01-01; migration `shopify.0006`, **applied 2027-01-01**, empty) | `store`, `transaction_key`, `order_key`, `sale_key`, `payment_key`, `basis` (fixed `shopify_history_payment_acceptance`, CHECK), `amount` (> 0, CHECK), `currency`, `approval_reference` (non-empty, CHECK), `accepted_by_reference`, `accepted_at`, `voided_at`/`void_reason`/`voided_by_reference` (void needs a reason, CHECK). Unique `transaction_key` while not voided; indexes on `sale_key` and `payment_key`. Read by `business.finance` (closed stores only): evidence basis `historical_acceptance`; amounts, collections and receivables unchanged. Deletes refused |
| `shopify_privacy_request` | Mandatory privacy webhooks | `kind` (`customers_data_request`/`customers_redact`/`shop_redact`), `shopify_customer_id`, `orders_requested`, `status` (`open`/`completed`), `redacted_records`, `completed_by`, `event` (one-to-one) |

### `src_shopify` (local copy, read-only for staff)
Every row has `key` (primary key, `<store_ref>:<shopify id>`), `store_id`, `shopify_id`, `source_updated_at` (an older update is ignored), `removed_at` (tombstone) and `synced_at`. Unique (`store`, `shopify_id`) on customer, product and order. Stores never share rows.

| Table | Content |
|---|---|
| `customer` | Name, email, phone, state, email marketing state, tags, `redacted_at`, `merged_into_key` |
| `address` | `customer_key`, name, phone, address lines, city, province, country, zip, `is_default` |
| `product` | Title, handle, plain-text description, type, vendor, status, tags |
| `variant` | `product_key`, title, SKU, price, compare-at price, options, inventory item, tracked flag, quantity (sum of the inventory levels when they are known) |
| `media` | `product_key`, image URL (`src`), alt text, position (key `<product key>:img:<position>`) |
| `inventory_level` | Inventory item, location, available quantity |
| `order` | Totals in shop currency (`subtotal_price`, `total_line_items_price`, `total_discounts`, `total_shipping`, `total_tax`, `total_price`, `current_total_price`), `currency`, `presentment_currency`, `financial_status`, `fulfillment_status`, `payment_method` (`cod`, `manual` or the gateway), `gateway_names`, cancellation, `processed_at`, `test`, contact and shipping fields, landing and referring site, UTM source/medium/campaign, `redacted_at` |
| `order_line` | `order_key`, product and variant IDs, title, SKU, quantity, price, discount |
| `transaction` | `order_key`, `kind`, `status`, gateway, `payment_method`, `amount` (shop currency), `currency`, `processed_at`, `test`, `parent_id`, `manual_gateway` (from the GraphQL Admin API only; null until confirmed), `gateway_verified` |
| `refund` | `order_key`, note, restock |
| `fulfillment` | `order_key`, `status`, `shipment_status` (carrier status, e.g. `in_transit`, `delivered`), tracking company and number |
| `discount` | Historical discount codes of a former store (former store import only): code, value, value type, class, status, start and end, times used. Never used by any pricing |
| `abandoned_checkout` | `customer_key`, contact fields, currency, total, lines (JSON), recovery URL, `completed_at`, `redacted_at`, `opportunity_id`, `followed_up_at`, `followed_up_by` (set only by the manual Super Admin follow-up) |

## Derived rules in the unified views
- **Sale key** `shopify:<store_ref>:<order id>`; payment key `shopify:payment:<store_ref>:<transaction id>`.
- **Derived order status** (`source_order_status`): `cancelled` if `cancelled_at` is set, else `refunded` if the financial status is refunded, else `delivered` when the order is fulfilled and every successful fulfilment has carrier status `delivered`, else `fulfilled`, `partially_fulfilled` or `unfulfilled`. Through the status map: `delivered` gives completed (confirmed sale); `fulfilled`, `partially_fulfilled` and `unfulfilled` give open; `cancelled` gives cancelled; `refunded` gives returned.
- **Net amount** is `coalesce(current_total_price, total_price)` plus successful refund transactions, so refunds are counted once, as refund payments.
- **Payments:** transactions of kind `sale`, `capture` or `refund`. A transaction is **gateway-verified** only when it is a successful sale or capture, not a test, not cash on delivery or manual, and the GraphQL Admin API confirmed `manualPaymentGateway = false`. Cash on delivery stays "recorded, not verified" and can be verified by staff (D-A).
- **Customer:** through `crm.external_reference` (`shopify`, `customer_account` = customer key; or `order_contact` = order key for guest orders).
- **Customer 360:** `abandoned_checkout` entries (`abandoned`/`recovered`) for checkouts of linked Shopify accounts.
- **Products:** Shopify products appear as channel products and variants (not merged into the master catalogue automatically). Their images appear in `product_media`.

## ERD

```mermaid
erDiagram
  SHOPIFY_STORE ||--o{ SHOPIFY_WEBHOOK_EVENT : "receives [PREP T037]"
  SHOPIFY_STORE ||--o{ SHOPIFY_SYNC_RUN : "runs [PREP T037]"
  SHOPIFY_STORE ||--o{ SHOPIFY_PRIVACY_REQUEST : "privacy [PREP T037]"
  SHOPIFY_STORE ||--o{ SRC_CUSTOMER : "copy [PREP T037]"
  SRC_CUSTOMER ||--o{ SRC_ADDRESS : "addresses"
  SHOPIFY_STORE ||--o{ SRC_PRODUCT : "copy"
  SRC_PRODUCT ||--o{ SRC_VARIANT : "variants"
  SRC_PRODUCT ||--o{ SRC_MEDIA : "images"
  SHOPIFY_STORE ||--o{ SRC_ORDER : "copy"
  SRC_ORDER ||--o{ SRC_ORDER_LINE : "lines"
  SRC_ORDER ||--o{ SRC_TRANSACTION : "payments and refunds"
  SRC_ORDER ||--o{ SRC_REFUND : "refunds"
  SRC_ORDER ||--o{ SRC_FULFILLMENT : "fulfilments"
  SHOPIFY_STORE ||--o{ SRC_ABANDONED_CHECKOUT : "copy"
  CRM_EXTERNAL_REFERENCE }o--|| SRC_CUSTOMER : "customer_account link"
  CRM_EXTERNAL_REFERENCE }o--|| SRC_ORDER : "order_contact link"
```

## Retention and privacy
- Webhook payloads are blanked after `FTEC_SHOPIFY_PAYLOAD_RETENTION_DAYS` (unset means kept; the period is decided under B025, SH-3).
- `customers/redact` blanks the person's fields in the store's copy at once (amounts and statuses stay). `shop/redact` blanks every person of the store. `customers/data_request` is recorded for a Super Admin to complete.
- A redaction also blanks the identity baselines of the redacted records; open identity changes keep only keyed hashes.
- Nothing is ever deleted (trigger).
