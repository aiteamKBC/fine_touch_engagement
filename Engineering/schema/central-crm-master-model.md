# Central CRM — multi-channel data model and Master ERD

Governing: [B040](../../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md) (**Approved** 2026-12-15), [T028](../../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md) (**Accepted** 2026-12-15); builds on [B039](../../BRDs/B039-central-crm-database-and-historical-customer-and-sales-import.md) / [T027](../../TDR/T027-central-crm-historical-import-and-synchronisation-architecture.md).
Created 2026-12-15 (Phase 2 investigation); revised for the multi-channel alignment; **implemented 2026-12-15** (owner prompt "Phase 3 — Central CRM Database Implementation"). Evidence: [integration/source-databases.md](../integration/source-databases.md). Synchronisation: [integration/central-crm-synchronization.md](../integration/central-crm-synchronization.md).

> **Status: database IMPLEMENTED (M1–M6 applied 2026-12-15; M9–M11 applied 2026-12-15, Integrated CRM Implementation).** Legend: 🟢 exists in the central CRM database · 🟡 designed, not built (channel-side capture, M7 roles) · 🔵 later business module with its own BRD/TDR. The mirrors hold the **one-time initial snapshot** (Kent Fine Touch 2,739 rows, Kent WNL 1,701, read in enforced read-only sessions); live synchronisation has **not started** because channel-side capture is not installed (both `sync.source` rows `not_installed`, disabled). The synchronisation engine (`apps.channel_sync`) and the business API and screens (`apps.business`, `/crm/*`) are implemented.

## 0. Sales channels (owner-confirmed names, 2026-12-15)
| Channel code | Business name | Source database (`.env`) | Nature (verified 2026-12-15) |
|---|---|---|---|
| `kent_wnl` | **Kent WNL** | `FTEC_ECOMMERCE_DATABASE_URL` | 3D-capable storefront; quote-led catalogue (335 products, 29 furniture sets with explicit components); no customer accounts (contacts inline on orders/quotes/reviews); quotation requests |
| `kent_fine_touch` | **Kent Fine Touch** | `FTEC_PRODUCTS_DATABASE_URL` | 2D storefront; Shopify-imported catalogue (222 products, 259 priced variants); customer accounts; orders, payments, order events |

Both channels are **permanent**. Their catalogues partially overlap; identical catalogues are **not** a requirement.

## 1. Architecture: one CRM, channel registry, per-channel mirrors, canonical identity, unified views
| Option | Verdict |
|---|---|
| A. Copy every channel's orders and products into single CRM tables | Rejected: loses channel fidelity, makes reconciliation against each source hard, stores data twice. |
| B. Query the channel databases live (`postgres_fdw`/`dblink`) | Rejected: not available on Neon (only `plpgsql`), couples every CRM screen to external availability, puts source credentials in the CRM database. |
| C. **Chosen:** (1) a **source-system registry** in `crm`; (2) one **mirror schema per channel**; (3) **canonical identity and catalogue** in `crm`; (4) **unified views** that add `channel_code` to every row. | Each channel is stored locally once; consolidation happens in views; imported history is untouched. **Adding a channel** = one registry row + one mirror spec (generates its migration, capture SQL and reader grants) + one adapter. |

## 2. Master ERD (as implemented)
```mermaid
erDiagram
  %% ---------- registry (crm) ----------
  CRM_SOURCE_SYSTEM ||--o{ CRM_CUSTOMER : "🟢 FK source_system (was CHECK)"
  CRM_SOURCE_SYSTEM ||--o{ CRM_CONTACT_POINT : "🟢 FK"
  CRM_SOURCE_SYSTEM ||--o{ CRM_ADDRESS : "🟢 FK"
  CRM_SOURCE_SYSTEM ||--o{ CRM_EXTERNAL_REFERENCE : "🟢 FK"
  CRM_SOURCE_SYSTEM ||--o{ CRM_IDEMPOTENCY_RECORD : "🟢 FK"
  CRM_SOURCE_SYSTEM ||--o| SYNC_SOURCE : "🟢 1:1 per sales channel"
  CRM_SOURCE_SYSTEM ||--o{ CRM_CHANNEL_STATUS_MAP : "🟢 D6/D12"
  CRM_SOURCE_SYSTEM ||--o{ CRM_CONFIRMED_TEST_RECORD : "🟢 D7"
  CRM_SOURCE_SYSTEM ||--o{ CRM_IDENTITY_REVIEW : "🟢 D3"
  CRM_SOURCE_SYSTEM ||--o{ CRM_CHANNEL_PRODUCT_LINK : "🟢 channel"
  CRM_SOURCE_SYSTEM ||--o{ LEADS_OPPORTUNITY : "🟢 channel_code (nullable)"
  %% ---------- canonical identity ----------
  CRM_CUSTOMER ||--o{ CRM_CONTACT_POINT : "🟢"
  CRM_CUSTOMER ||--o{ CRM_ADDRESS : "🟢"
  CRM_CUSTOMER ||--o{ CRM_EXTERNAL_REFERENCE : "🟢 one per channel identity"
  CRM_CUSTOMER ||--o{ CRM_CUSTOMER_EVENT : "🟢 audit"
  CRM_CUSTOMER ||--o{ CRM_LIFECYCLE_TRANSITION : "🟢"
  CRM_CUSTOMER |o--o{ CRM_IDENTITY_REVIEW : "🟢 resolved customer"
  %% ---------- historical ----------
  CRM_CUSTOMER ||--o{ SH_SALE : "🟢 555, no channel (D14)"
  SH_SOURCE_ROW ||--o| SH_SALE : "🟢 provenance; 179 held rows"
  %% ---------- master catalogue ----------
  CRM_MASTER_PRODUCT ||--o{ CRM_CHANNEL_PRODUCT_LINK : "🟢 suggested/confirmed/rejected"
  CRM_CHANNEL_PRODUCT_LINK }o..o| WNL_PRODUCT : "key: channel + source_product_pk"
  CRM_CHANNEL_PRODUCT_LINK }o..o| KFT_PRODUCT : "+ source_variant_pk"
  %% ---------- Kent WNL mirror (src_kent_wnl, 17 tables) ----------
  CRM_EXTERNAL_REFERENCE }o..o| WNL_ORDER : "order_contact"
  CRM_EXTERNAL_REFERENCE }o..o| WNL_QUOTE_REQUEST : "quote_contact"
  WNL_ORDER ||--o{ WNL_ORDER_ITEM : "🟢"
  WNL_ORDER ||--o{ WNL_PAYMENT_ATTEMPT : "🟢"
  WNL_PRODUCT ||--o{ WNL_SET_COMPONENT : "🟢 set to pieces"
  WNL_PRODUCT ||--o{ WNL_PRODUCT_IMAGE : "🟢 2D"
  WNL_PRODUCT ||--o{ WNL_PRODUCT_HOTSPOT : "🟢 3D annotations"
  WNL_PRODUCT ||--o{ WNL_PRODUCT_FINISH : "🟢 variants"
  WNL_PRODUCT ||--o{ WNL_PRODUCT_TAG : "🟢"
  WNL_PRODUCT }o--|| WNL_COLLECTION : "🟢"
  WNL_PRODUCT }o--|| WNL_PRODUCT_TYPE : "🟢"
  WNL_FINISH ||--o{ WNL_PRODUCT_FINISH : "🟢"
  WNL_QUOTE_REQUEST ||--o| LEADS_OPPORTUNITY : "channel_reference (unique)"
  %% ---------- Kent Fine Touch mirror (src_kent_fine_touch, 10 tables) ----------
  CRM_EXTERNAL_REFERENCE }o..o| KFT_CUSTOMER : "customer_account"
  CRM_EXTERNAL_REFERENCE }o..o| KFT_ORDER : "order_contact (guest)"
  KFT_CUSTOMER ||--o{ KFT_ADDRESS : "🟢"
  KFT_CUSTOMER ||--o{ KFT_ORDER : "🟢"
  KFT_ORDER ||--o{ KFT_ORDER_ITEM : "🟢"
  KFT_ORDER ||--o{ KFT_PAYMENT : "🟢"
  KFT_ORDER ||--o{ KFT_ORDER_EVENT : "🟢"
  KFT_PRODUCT ||--o{ KFT_VARIANT : "🟢 price, inventory"
  KFT_PRODUCT ||--o{ KFT_PRODUCT_IMAGE : "🟢"
  %% ---------- sync ----------
  SYNC_SOURCE ||--o{ SYNC_TABLE_STATE : "🟢"
  SYNC_SOURCE ||--o{ SYNC_RUN : "🟢"
  SYNC_SOURCE ||--o{ SYNC_INBOUND_EVENT : "🟢 idempotent inbox"
  SYNC_RUN |o--o{ SYNC_INBOUND_EVENT : "🟢"
  SYNC_SOURCE ||--o{ SYNC_CONFLICT : "🟢"
  SYNC_SOURCE ||--o{ SYNC_OUTBOUND_COMMAND : "🟢 CRM to channel"
  CRM_CUSTOMER ||--o{ SYNC_OUTBOUND_COMMAND : "🟢"
  CRM_CUSTOMER |o--o{ SYNC_CONFLICT : "🟢"
  %% ---------- CRM-owned operations ----------
  CRM_CUSTOMER ||--o{ LEADS_OPPORTUNITY : "🟢"
  CRM_CUSTOMER ||--o{ CALLS_CALLOUTCOME : "🟢"
  CRM_CUSTOMER ||--o{ QUOTATION : "🔵"
  CRM_CUSTOMER ||--o{ SERVICE_CASE : "🔵"
```
Dotted lines are logical keys (no foreign keys into mirrors: mirror rows arrive in any order and are tombstoned, never deleted).

### 2.1 Unified read views (🟢 schema `unified`, 14 views; no data of their own)
| View | Built from | Channel Selector column |
|---|---|---|
| `unified.channel` | `crm.source_system` where `kind='sales_channel'` | `channel_code` (the selector's values) |
| `unified.sale` | `sales_history.sale` ∪ `src_kent_fine_touch.order` ∪ `src_kent_wnl.order` + status map + test marks | `channel_code` (NULL for historical) |
| `unified.sale_line` | historical item description ∪ both channels' order items (+ confirmed master product) | `channel_code` |
| `unified.payment` | historical payment status ∪ Kent Fine Touch payments ∪ Kent WNL order payment and refund | `channel_code` |
| `unified.quote_request` | `src_kent_wnl.quote_request` (+ customer link, opportunity) | `channel_code` |
| `unified.customer_channel` | channel sales, quote requests and active channel identities per customer | `channel_code` |
| `unified.customer_directory` | `crm.customer` + primary phone + channel list + sales aggregates | `channel_codes` (array) |
| `unified.customer_360` | sales, quote requests, opportunities, call outcomes | `channel_code` (NULL = company-wide, D16) |
| `unified.channel_product` | both product mirrors with price range, availability, specifications | `channel_code` |
| `unified.channel_variant` | Kent Fine Touch variants; Kent WNL finishes | `channel_code` |
| `unified.master_catalogue` | active master products + every listing without a confirmed link | `channel_codes` (array) |
| `unified.set_component` | Kent WNL set components | `channel_code` |
| `unified.product_media` | 2D images, variant images, card images, 3D models (+ material preset), PDFs | `channel_code` |
| `unified.unmapped_status` | channel statuses with no mapping row (D6 maintenance) | `source_system` |

Keys: `customer_id` (CRM UUID, the only cross-channel customer key); `sale_key` = `'<source_system>:<source pk>'`; `product_key` = `'<channel>:<pk>'`; `variant_key` = `'kent_fine_touch:<variant id>'` or `'kent_wnl:finish:<finish id>'`.
Verified on 2026-12-15: `unified.sale` = 555 historical rows, net total equal to `sales_history.sale`; `unified.customer_directory` = 524; `unified.unmapped_status` = 0.

## 3. Structures (🟢 implemented)
### 3.1 `crm` additions (contract 2.2.0, migration `crm.0006`)
| Table | Key columns and rules |
|---|---|
| `crm.source_system` | `code` PK (code format), `kind` (`internal`, `import`, `sales_channel`, `integration`), `name_ar`, `name_en`, `is_active`, `sort_order`. Seeded: `kent_wnl`, `kent_fine_touch` (sales channels), `engagement_center`, `historical_import`, `ecommerce` (legacy B035 website-caller code, kind `integration`). The five `source_system` CHECK lists (customer, contact_point, address, external_reference, idempotency_record) were replaced by FKs `crm_*_source_fk` (RESTRICT). No delete. Arabic names are editable data. |
| `crm.identity_review` | `source_system` FK, `reference_type` (`customer_account`, `order_contact`, `quote_contact`, `review_contact`, `contact_message`), `external_id`, `reason`, `candidates` (CRM UUIDs), `evidence` (signal names only), `status` (`open`/`linked`/`created`/`dismissed`), `customer` (resolved), `resolved_by_reference`, `resolved_at`. One open review per channel identity. No delete. |
| `crm.master_product` | UUID, `kind` (`item`/`set`), `name_ar`/`name_en` (one required), `product_code` (optional, unique, D15), `status` (`proposed`/`active`/`retired`), `notes`, `created_by_reference`. No delete. |
| `crm.channel_product_link` | `master_product` FK, `channel_code` FK, `source_product_pk`, `source_variant_pk` (`''` = whole product), `link_status` (`suggested`/`confirmed`/`rejected`), `configuration_note`, `match_score` 0–1, `match_evidence`, `decided_by_reference`, `decided_at` (set iff decided). One confirmed link per listing; no duplicate live pair. No delete. |
| `crm.channel_status_map` | (`source_system`, `domain` order/payment, `source_value` lower-case) unique → `unified_value`; `counts_as_confirmed_sale` (order domain; NULL = not decided). 24 seed rows from observed values (migration `STATUS_MAP`). |
| `crm.confirmed_test_record` | (`channel_code`, `entity` order/quote_request/customer_account/payment, `source_pk`), `status` active/withdrawn, `reason`, `marked_by_reference`. One active mark per record. No delete. |
| `leads_opportunity` (schema `public`, migration `leads.0003`) | `channel_code` FK (nullable), `channel_reference` (unique per channel when set), kind `quote_request` added. |

Staff attribution in `crm` uses opaque `*_reference` values (never FKs to Engagement Center tables; T022). New `crm` tables have `updated_at` maintained by trigger `crm.tg_set_updated_at()`.

### 3.2 `sync` schema (migration `channel_sync.0001`)
| Table | Purpose / key columns |
|---|---|
| `sync.source` | `code` PK = FK `crm.source_system`; `enabled` (false), `capture_mode` (`trigger_outbox` default, `snapshot_only`), `state` (`not_installed` → `snapshot_pending` → `snapshot_running` → `live`/`paused`/`failed`; `live` requires `cursor_xid` and `snapshot_completed_at`), `mirror_schema`, `media_base_url`, `cursor_xid`, `snapshot_xmin`, timestamps, `paused_reason`. Seeded for both channels: disabled, `not_installed`. |
| `sync.table_state` | (`source`, `source_table`) unique; row counts and hashes of source and mirror; `reconcile_status`; last snapshot and reconciliation times. |
| `sync.inbound_event` | (`source`, `source_event_id`) unique (M18 prepared: (`source`, `source_event_id`, `source_xid`)); `source_xid`, `source_table`, `operation`, `row_pk`, `origin`, `captured_at`, `status` (pending/applied/skipped/failed), `attempts`, `error_code`, `run`. Partial index on open events (recovery queue). |
| `sync.run` | `kind` (snapshot/incremental/reconcile/outbound), `status`, window xids, counts, `error_code`. No personal data. |
| `sync.conflict` | `source`, `entity`, `source_pk`, `customer`, `field_name`, `rule`, value hashes, `status`, resolution. No delete. |
| `sync.outbound_command` | UUID (idempotency key), `target`, `operation` (`customer.create`/`customer.update`/`customer.invite`), `customer`, `payload`, `base_row_hash`, `status`, `attempts`, `next_attempt_at`, `response_reference`, `created_by_reference`. No delete. |

### 3.3 Mirror schemas (migrations `channel_mirror.0001` and `0002`)
Generated from `backend/apps/channel_mirror/spec.py`, which is also the synchronisation allow-list and the source of the channel reader grants. Every mirror table: `id` = source primary key (bigint, uuid or text as at the source); business columns nullable; no foreign keys; `sync_row_hash` (SHA-256 hex), `sync_source_xid`, `sync_first_seen_at`, `sync_updated_at`, `sync_deleted_at` (tombstone; never physically deleted). Column `order` is renamed `sort_order`.

| Mirror schema | Tables (mirror ← source) |
|---|---|
| `src_kent_wnl` (17) | `product` ← `catalog_product` (names, subtitles, descriptions, materials, dimensions, care in three languages; code; collection and type; price and display flags; set flag and piece count; length/width/height/diameter, shape; stock and tracking; card image; `model_3d`, `model_material`, `pdf`; active/featured), `product_type`, `collection`, `finish`, `product_finish`, `set_component`, `product_image`, `product_hotspot`, `tag`, `product_tag`, `order` ← `orders_order`, `order_item`, `payment_attempt`, `shipping_zone`, `quote_request` ← `leads_quoterequest`, `review`, `contact_message` |
| `src_kent_fine_touch` (10) | `product` ← `catalog_product`, `variant`, `product_image`, `customer` ← `commerce_customer` (identity fields only), `address`, `order`, `order_item`, `payment`, `order_event`, `contact_message` |

**Never mirrored** (spec `excluded` / `FORBIDDEN_COLUMNS`): passwords, `google_sub`, login counters and locks, `access_key`, `idempotency_key`, Paymob intention ids and checkout URLs, channel staff notes (`internal_notes`, order-event `note`/`actor`), staff assignments, SEO texts, the raw Shopify import payload.

### 3.4 Product catalogue consolidation rules
1. **Import first, match later.** Mirrors are complete regardless of matching; matching writes `suggested` links only and can never block import or synchronisation.
2. **Channel-exclusive products are first-class.** An unlinked listing appears in `unified.master_catalogue` as its own entry.
3. **Verified linking only.** A master product becomes `active` when staff confirm. Evidence on 2026-12-15: 0 confirmed, 8 probable (sets), 151 ambiguous, 63 unmatched of 222 Kent Fine Touch products; no shared code, SKU or slug.
4. **Channel-specific values stay per channel:** price (Kent WNL `price_egp`, shown only when `show_price`; Kent Fine Touch per variant), availability, status, media and **set configuration** (Kent WNL components; Kent Fine Touch piece-count variant options). A confirmed link may carry `configuration_note`; it never harmonises values.
5. **Reporting price** is the **order-line price**, never a catalogue price.
6. **Availability is information only**: `not_tracked` / `in_stock` / `out_of_stock` plus quantity where tracked. No reservation, warehouse or manufacturing model.

### 3.5 Media references
- References only, never binaries. `unified.product_media`: `media_kind` (`image_2d`, `model_3d`, `document_pdf`, `video`), `media_role` (gallery/primary/card/variant/model/document), `url`, `source_path`, `storage_provider`, `material_preset` (3D material name, e.g. `wood`).
- `unified.resolve_media_url(path, base)`: absolute URLs kept; relative paths prefixed with `sync.source.media_base_url` (Kent WNL base URL to be supplied, E2; until then `url` is NULL and `storage_provider='unresolved'`).
- `unified.media_storage_provider`: `shopify_cdn`, `supabase` (`*.supabase.co`), `channel_storage` (resolved relative path), `other`. Future Supabase-hosted 3D assets need no model change.

## 4. Source → target mapping
### 4.1 Customers (identity, not a copy)
| Source | Source field(s) | Target | Rule |
|---|---|---|---|
| Kent Fine Touch `commerce_customer` | `id` | `crm.external_reference(system='kent_fine_touch', reference_type='customer_account')` | Stable link; created once. |
| | `first_name` + `last_name` | `crm.customer.full_name` (only when the CRM creates the customer) | An existing CRM name is never overwritten (conflict instead, D2). |
| | `phone` | `crm.contact_point(kind='phone')` | E.164; automatic link only if valid, unique and without conflicting evidence (D3); else `identity_review`. |
| | `email` | `crm.contact_point(kind='email')` | Lower-cased. |
| | `accepts_marketing` | mirror only | Consent use per B016/B025. |
| | `is_active`, deletion | mirror, `sync_deleted_at` | A channel deletion never archives the CRM customer; it unlinks the reference. |
| Kent Fine Touch `commerce_address` | name, phone, lines, city, governorate, country, default | `crm.address(source_system='kent_fine_touch')` | Linked customers only; deduplicated. |
| Kent Fine Touch `commerce_order.contact` (guest) | name, phone, email | `external_reference(reference_type='order_contact')` | B036 guest resolution. |
| Kent WNL `orders_order` | name, phone, email | same, `system='kent_wnl'` | Kent WNL has no customer table. |
| Kent WNL `leads_quoterequest` | name, phone, email, organization | resolve customer; `leads_opportunity` (kind `quote_request`, `channel_code='kent_wnl'`, `channel_reference`=request id) | A quote is a lead/opportunity, **never a sale**. Business customer from `organization` only with Super Admin confirmation. |
| Kent WNL `reviews_review` / both `contact_message` | author or name, phone, email | mirror; link only on exact phone/email match | Never creates a customer. |

### 4.2 Sales (`unified.sale`)
| Unified column | historical (`sales_history.sale`) | Kent Fine Touch (`order`) | Kent WNL (`order`) |
|---|---|---|---|
| `sale_key` | `'historical_import:'‖id` | `'kent_fine_touch:'‖id` | `'kent_wnl:'‖id` |
| `channel_code` / `source_system` | NULL / `historical_import` | `kent_fine_touch` | `kent_wnl` |
| `source_reference` | `invoice_number` | `number` | `reference` |
| `customer_id` | `customer_id` | account link, else order-contact link | order-contact link |
| `sale_at` / `sale_date` (Africa/Cairo) | — / `sale_date` | `placed_at` | `created_at` |
| `gross_amount` | `total_amount` | `subtotal + customization_total` | `subtotal` |
| `discount_amount` | `deduction_amount` | NULL (not recorded) | NULL |
| `shipping_amount` | NULL | `shipping` | `shipping_fee` |
| `net_amount` (order value) | `net_amount` | `total` | `total` |
| `cancellation_fee` | NULL | NULL | `cancel_fee` |
| `source_order_status` → `order_status` | `invoiced`/`returned` → completed/returned | `status` → map | `refunded`/`cancelled` from timestamps, else `fulfillment_status` → map |
| `source_payment_status` → `payment_status` | `payment_status` → map | `payment_status` → map | `payment_status` → map |
| `is_confirmed_sale`, `confirmation_decided` | status map (`invoiced` = true) | status map (`delivered` = true; open statuses not decided) | status map (`delivered` = true) |
| `is_test` | false | `crm.confirmed_test_record` | same |
| `removed_at_source`, `synced_at` | — | mirror tombstone / sync time | same |
| `linked_sale_key` | `linked_source_*` | — | — |

Historical sales on 2026-12-15: 540 completed (337 paid, 3 unpaid, 200 unknown payment), 15 returned/refunded; all 540 invoiced sales count as confirmed sales; collected payments are the 337 paid.

### 4.3 Sale lines and payments
| Unified column | historical | Kent Fine Touch `order_item` | Kent WNL `order_item` |
|---|---|---|---|
| `product_key` / `variant_key` | NULL | `'kent_fine_touch:'‖product_id` / `‖variant_id` | `'kent_wnl:'‖product_id` / `'kent_wnl:finish:'‖finish_id` |
| `master_product_id` | NULL | confirmed link (variant-specific first) | same |
| `title_ar` / `title_en` | `items_description` | order-line titles | current mirrored product name (no title on the source line) |
| `quantity`, `unit_price`, `line_total` | —, —, `net_amount` | `quantity`, `unit_price`, `line_total` | `qty`, `unit_price`, `qty × unit_price` |
| `customization` | — | `customization` | `personalization` |

`unified.payment`: `kind` (`payment`/`refund`), `source_status` → `payment_status` (map), `is_collected` (kind payment and unified `paid`), `amount` (Kent WNL refunds have no recorded amount: NULL, not invented).

### 4.4 Channel products (`unified.channel_product`)
| Unified column | Kent Fine Touch `product` (+ `variant`) | Kent WNL `product` |
|---|---|---|
| `product_key`, `handle` | `'kent_fine_touch:'‖id`, `handle` | `'kent_wnl:'‖id`, `slug` |
| `name_ar` / `name_en` | `title_ar` / `title_en` | `name_ar` (else `name`) / `name_en` |
| `category`, `product_type`, `collection` | `category`, `type`, — | product type slug, collection slug |
| `is_set`, `piece_count` | NULL (set size is a variant option) | `is_full_set`, `piece_count` |
| `product_code` | — (SKUs on variants) | `code` |
| `specifications` | `attributes` | dimensions, shape, materials, care |
| `status` | active / hidden / deleted | active / hidden |
| `price_min`/`price_max`, `price_on_request` | min/max variant price > 0, false | `price_egp` when shown, `price_egp IS NULL OR NOT show_price` |
| `availability_state`, `available_qty` | tracked variants' inventory | `not_tracked` unless `track_stock` |
| `master_product_id` | confirmed product-level link | same |

## 5. Global Channel Selector (technical contract)
- **Values:** `all` (default) or a `unified.channel.channel_code`. Validated server-side; unknown values rejected.
- **Transport:** one optional `channel` parameter on every list, search, dashboard and report endpoint; the last choice stored as a user preference (future screens). Selectors apply `channel_code = :channel` (`:channel = ANY(channel_codes)` for the master catalogue and directory); services never re-implement the filter.
- **Semantics per module:**

| Module | `all` | one channel |
|---|---|---|
| Sales, sale lines, payments | everything incl. historical | rows with that `channel_code` |
| Historical sales (D14) | included; filter `source_system='historical_import'` | excluded |
| Customers / Customer 360 | every customer | customers with activity or an account in that channel (`unified.customer_channel`); the profile still shows every entry labelled by channel |
| Quotations / opportunities | all | `channel_code` match |
| Products | master catalogue incl. exclusives | that channel's listings |
| Calls, callbacks, follow-ups (D16) | all | company-wide records shown without a channel; opportunities with a matching `channel_code` |

- **Reporting defaults:** exclude `is_test` (D7) and `removed_at_source`; report order value, confirmed sales, collected payments, refunds and returns separately (D12).
- **Access (D13):** the selector narrows data; it never widens it.

## 6. Identity rules (T028; resolver built with the synchronisation worker)
1. **Stable keys.** CRM `customer.id` is the only cross-channel key; channel keys live in `crm.external_reference`.
2. **Egyptian phone normalisation** (Phase 1 normaliser); anything uncertain → `identity_review` (`phone_invalid`).
3. **Several phones per customer**; one active customer per phone (`crm_contact_phone_unique`, B036).
4. **Resolution order** (one CRM transaction): active `external_reference` → use it; valid normalised phone owned by exactly one customer and no conflicting evidence → link (D3); conflicting name or several candidates → review; no match → create a CRM customer (`source_system` = channel) and link. Merges only by a Super Admin.
5. **The same person across both channels** is one CRM customer with one `external_reference` per channel identity.
6. **Historical sales reappearing** in a channel: same customer, date, net amount and invoice reference; a Super Admin confirms; `linked_source_*` set; counted once.
7. **Products** are never merged; equivalence is a confirmed `channel_product_link`.

## 7. Migrations
| # | Migration | Content | State |
|---|---|---|---|
| M1 | `crm.0006_multichannel_registry_and_catalogue` | registry + CHECK→FK on 5 tables; identity_review; master_product; channel_product_link; channel_status_map (24 seed rows); confirmed_test_record; triggers; contract 2.2.0 | **Applied 2026-12-15** |
| M2 | `channel_sync.0001_initial` | schema `sync`: source (2 seed rows, disabled), table_state, run, inbound_event, conflict, outbound_command; no-delete guards | **Applied** |
| M3 | `channel_mirror.0001_kent_fine_touch` | schema `src_kent_fine_touch`, 10 tables | **Applied** (empty) |
| M4 | `channel_mirror.0002_kent_wnl` | schema `src_kent_wnl`, 17 tables | **Applied** (empty) |
| M5 | `leads.0003_opportunity_channel` | `channel_code`, `channel_reference`, kind `quote_request` | **Applied** |
| M6 | `unified.0001_views` | schema `unified`, 14 views, 2 media functions | **Applied** |
| M7 | roles and grants | CRM sync role; application `SELECT` on `unified` | **Deferred** (2026-12-15): authorised "where safe" but no consumer exists yet; reasons and proposed design in [database.md §27](../database.md#27-database-access-and-least-privilege) |
| M9 | `crm.0007_channel_provenance_and_test_review` | `crm._resolve_source` accepts a registered sales channel as provenance (§6 rule 4); identity-review reason `suspected_test_record` (D7); contract 2.3.0 | **Applied 2026-12-15** |
| M10 | `unified.0002_detail_views` | `channel_product_detail`, `quote_request_detail`, `sale_contact`, `sale_event` (detail screens) | **Applied 2026-12-15** |
| M11 | `business.0001_initial`, `business.0002_seed_permissions` | permission holder (no table); `business.view_customers`, `manage_customers`, `view_catalogue` (agent and Super Admin), `view_sales`, `view_quotes`, `view_reports`, `review_data` (Super Admin) — D13 | **Applied 2026-12-15** |

| M12 | `channel_sync.0002_hardening` | additive: failure/pause and capture-verification columns on `sync.source`; per-table evidence, discrepancy count and latency on `sync.run`; tables `sync.discrepancy`, `sync.value_history`, `sync.identity_baseline`; unique open conflict per observed value | **Applied 2026-12-16** (owner prompt "Central CRM — Controlled Production Synchronization Implementation") |
| M13 | `crm.0008_channel_purchase_lifecycle` | function `crm.record_channel_purchase` (SECURITY DEFINER, forward-only: lead/prospect → customer on one qualifying purchase, → repeat customer on two or more; never downgrades; evidence must start with `kent_wnl:` or `kent_fine_touch:`; the lifecycle transition is written by the existing trigger with reason `channel_purchase`); `crm.contract_version()` → 2.4.0; EXECUTE revoked from PUBLIC; no table change (B040 §15b G3) | Prepared 2026-12-16 (owner prompt "Business Dashboard — Approved Implementation"); **recorded as applied 2026-12-17** (django_migrations; authorisation not recorded in the repository; live contract 2.4.0). The rule stays inactive while `FTEC_CRM_CHANNEL_LIFECYCLE_ENABLED` is off. No production backfill. |
| M14 | `business.0003_confirm_payments_permission` | grants `business.confirm_payments` to the `super_admin` group (no table, no data change) — B040 §15c | Prepared 2026-12-17 (owner prompt "Implement Payment & Collection Workflow and Business Dashboard Improvements"); **recorded as applied 2026-12-17** (django_migrations; authorisation not recorded in the repository) |
| M15 | `business.0004_correct_history_permission` | grants `business.correct_history` to the `super_admin` group (no table, no data change) | **Applied 2026-12-18 11:46 UTC** (status corrected the same day; previously documented as prepared, not applied) (owner prompt "Master Implementation, Remediation & Operational Readiness", 2026-12-18) |
| M16 | `sales_history.0003_sale_correction` | append-only table `sales_history.sale_correction` and trigger function `sales_history.tg_correction_append_only` ([sales-history.md §14](./sales-history.md)) | **Applied 2026-12-18 11:46 UTC** (status corrected the same day; previously documented as prepared, not applied) (owner prompt "Master Implementation, Remediation & Operational Readiness", 2026-12-18) |
| M17 | `calls.0005_callback_unique_per_kind` | callback uniqueness per (`number_e164`, `is_test`) | **Applied 2026-12-18 11:46 UTC** (status corrected the same day; previously documented as prepared, not applied) (owner prompt "Master Implementation, Remediation & Operational Readiness", 2026-12-18) |
| M18 | `channel_sync.0003_event_identity_with_xid` | `sync.inbound_event` unique on (`source`, `source_event_id`, `source_xid`) | **Applied 2026-12-18 11:46 UTC** (status corrected the same day; previously documented as prepared, not applied) (owner prompt "Master Implementation, Remediation & Operational Readiness", 2026-12-18) |

**M8 resolved:** the earlier list carried "M8 (later): business modules (quotations, support cases, staff profiles)". These are not part of this data model; each will get its own BRD/TDR and migrations. M8 is removed from this sequence (the label is not reused). The M1–M7 vs M1–M8 discrepancy came from that placeholder.

**Safety evidence (2026-12-15):** SQL reviewed (`sqlmigrate`): the only drops are the five CHECK lists replaced by FKs in the same migration, the leads kind CHECK replaced by a superset, and Django's standard default clean-up. All six migrations were first applied in **one transaction and rolled back**, with 14 constraint-rejection checks; then applied with the guarded procedure. Read-only verification: 16 existing tables identical by count and content hash (524 customers, 524 contact points, 1,362 audit events, 838 lifecycle transitions, 857 source rows incl. 179 held, 555 sales); FKs validated; no unvalidated constraints; no PUBLIC privileges on new schemas or functions. Django also registered content types for the new models (standard `migrate` behaviour). No Neon branch or snapshot was taken (not authorised); the reverse migrations restore the previous state.

## 8. Revision history
| Date | Change | Previous content |
|---|---|---|
| 2026-12-15 | Created from the Phase 2 investigation | — |
| 2026-12-15 | Multi-channel alignment: official channel names; registry; mirrors `src_kent_wnl`/`src_kent_fine_touch`; `channel_code` on every view; selector contract; master product + channel product links; media kinds; quote requests as opportunities; migrations M1–M8 | Two sources `ecommerce`/`products` (13/10 tables); optional `crm.product_link`; 7 views; M1–M7 |
| 2026-12-15 | **Implemented** (Phase 3): ERD updated to the applied structure; status map and confirmed test records added (D6, D7, D12); sync schema revised for trigger capture (`inbound_event`, cursor/snapshot horizon, `capture_mode='trigger_outbox'`); mirror metadata renamed `sync_*`; master product statuses proposed/active/retired; 14 views (added `channel`, `channel_variant`, `unmapped_status`); opportunity `channel_reference` and kind `quote_request`; M7 deferred; M8 removed | Proposed ERD; `_row_hash`/`_source_deleted_at` columns; `sync.source.capture_mode` poll/outbox with `watermark_ts`; 11 views; hard-coded status CASE mapping; `is_test` from channel flags only; M1–M8 not authorised |
| 2026-12-16 | Synchronisation hardening: M12 `channel_sync.0002_hardening` prepared (not applied) | — |
| 2026-12-16 | M12 applied (controlled production synchronisation) | M12 "prepared, not applied" |
| 2026-12-15 | Integrated CRM Implementation: M9–M11 added and applied; one-time snapshot loaded; M7 deferred with reasons; status line updated | Status: "M1–M6 applied; mirrors empty; worker not built" |
| 2026-12-16 | M13 `crm.0008_channel_purchase_lifecycle` prepared (not applied) for B040 §15b G3 | — |
| 2026-12-17 | M14 `business.0003_confirm_payments_permission` prepared (not applied) for B040 §15c | — |
| 2026-12-18 | Status correction: M15–M18, `unified.0003` and `unified.0004` are applied in production (read-only check of `django_migrations` on 2026-12-18 at the owner's request (prompt "Proceed with the remaining approved improvements, including G-2")) | each "prepared, NOT applied" |

**`unified.0003_catalogue_currency_unknown` (prepared 2026-12-18; applied 2026-12-18 11:46 UTC, status corrected the same day; F-07):** `unified.channel_product.price_currency` becomes NULL for Kent Fine Touch (no currency recorded for variant prices); Kent WNL keeps `EGP` (`price_egp`). View redefinition only ([database.md](../database.md)).

**`unified.0004_sale_event_retention` (prepared 2026-12-18; applied 2026-12-18 12:48 UTC, status corrected the same day; retention policy):** `unified.sale_event` keeps the events of orders removed at the source (Kent Fine Touch `order_event` rows and Kent WNL order dates). Retention rule for the business layer: rows removed at the source (`removed_at_source`) stay in every financial figure, list and lifecycle count (`apps/business/finance.py`); catalogue rows and quotation requests removed at the source keep their earlier handling.

