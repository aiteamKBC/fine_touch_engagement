# Source databases — Phase 2 read-only investigation (ACTUAL STRUCTURES)

Governing: [B040](../../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md) (Approved 2026-12-15), [T028](../../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md) (Accepted 2026-12-15; CRM database implemented, see [schema/central-crm-master-model.md](../schema/central-crm-master-model.md)), [B039](../../BRDs/B039-central-crm-database-and-historical-customer-and-sales-import.md), [T027](../../TDR/T027-central-crm-historical-import-and-synchronisation-architecture.md).
Investigated 2026-12-15 (owner prompt "Phase 2 — Central CRM Database Investigation, Unified Data Model & Master ERD"); business addendum (§7) from the owner prompt "Phase 2 — Additional Read-Only Business Investigation" the same day.

> **Official channel names (owner, 2026-12-15):** the "e-commerce" database is **Kent WNL** (3D website, `FTEC_ECOMMERCE_DATABASE_URL`, channel code `kent_wnl`); the "products" database is **Kent Fine Touch** (2D website, `FTEC_PRODUCTS_DATABASE_URL`, channel code `kent_fine_touch`). Both are permanent sales channels. Sections 1–6 keep the database names used during the investigation; read them with this mapping.

> Everything in this document is **observed fact** from the three databases, read through sessions opened with `default_transaction_read_only=on` and `READ ONLY` transactions. Nothing was written, created or changed in any database. Only structure and aggregate counts were collected: no customer names, phones, emails, addresses or notes appear here. Evidence files (git-ignored): `.local/phase2/schema_{crm,ecommerce,products}.json`, `.local/phase2/profile.json`; scripts `introspect.py`, `profile_data.py`, `manifest_probe.py` (Stage 1 feasibility: one read-only manifest query per source, ≈0.5 s).

## 1. Environment facts (all three)
| Fact | Central CRM (`FTEC_DATABASE_URL`) | E-commerce (`FTEC_ECOMMERCE_DATABASE_URL`) | Products (`FTEC_PRODUCTS_DATABASE_URL`) |
|---|---|---|---|
| Hosting | Neon, own endpoint | Neon, **different** endpoint | Neon, **different** endpoint |
| Database / version | `neondb`, PostgreSQL 18.7 | `neondb`, PostgreSQL 18.7 | `neondb`, PostgreSQL 18.7 |
| Connection in `.env` | pooled endpoint | pooled endpoint | pooled endpoint |
| Role used by `.env` | `neondb_owner` (owner; CREATEROLE, REPLICATION, BYPASSRLS) | `neondb_owner` (same attributes) | `neondb_owner` (same attributes) |
| `wal_level` | `replica` | `replica` | `replica` |
| Publications / logical slots | none / none (only Neon's physical `wal_proposer_slot`, `wal_retention_slot`) | none / none | none / none |
| Extensions | `plpgsql` | `plpgsql` | `plpgsql` |
| Schemas | `public`, `crm`, `sales_history` | `public` | `public` |
| Tables | 37 | 49 | 34 |
| Triggers / user functions | 20 guard triggers / 52 (`crm`) | **0 / 0** | **0 / 0** |
| Application | This Django project | A Django storefront (apps `catalog`, `orders`, `leads`, `reviews`, `tryon`, `core`, `django_q`, `axes`) | A Django storefront and back office (apps `catalog`, `commerce`, `accounts`) whose catalogue was imported from Shopify |

**Consequences.** (1) Logical replication is **not available** today on any of the three: it needs `wal_level=logical`, a Neon project setting owned by each source team. (2) The pooled endpoints do not support session features (`LISTEN/NOTIFY`, replication). (3) The `.env` credentials for the two external databases are **owner** credentials: far more privilege than read-only synchronisation needs (see [central-crm-synchronization.md](./central-crm-synchronization.md) §8).

## 2. Key finding: the database names do not match their content
| | E-commerce database | Products database |
|---|---|---|
| Product catalogue | **Yes**: 335 products (29 full sets, 306 pieces), 26 collections, 26 finishes, 7 product types, 334 set components, 604 images | **Yes**: 222 products, 259 variants, 2,183 images |
| Customers | **No customer table.** Contact details are stored on each order, quote, review and contact message (guest model) | **Yes**: `commerce_customer` accounts (3) with login (password, Google sign-in, email verification), addresses (1), saved bags (3) |
| Orders and payments | 1 order, 1 order item, 0 payment attempts (Paymob fields) | 8 orders, 8 items, 8 payments, 46 order events (Paymob checkout table, 0 rows) |
| Other | 2 quote requests, 0 contact messages, 3 reviews, virtual try-on (0), website CMS pages | 1 contact message, catalogue audit log (51 entries), staff accounts (1 Super Admin) |

Both databases are **complete, independent storefronts**, each with its own catalogue and its own orders. They share **no identifiers**:
- **Product handle and slug:** 0 matches (222 handles, 335 slugs).
- **SKU and product code:** 0 matches (6 distinct SKUs; product codes all empty).
- **English titles:** 0 exact matches.

~~Which storefront is live is an owner decision (B040 D1).~~ **Answered 2026-12-15:** both are permanent sales channels, Kent WNL ("e-commerce") and Kent Fine Touch ("products"); the design codes them `kent_wnl` and `kent_fine_touch` (earlier drafts: `ecommerce`/`products`).

## 3. Data profile (aggregates only)
**Products database:**
- **Customers:**
  - 3 accounts, all `source='store'`, all active, none email-verified, none using Google sign-in;
  - created 2026-12-08 to 2026-12-13;
  - all 3 phones are normalisable Egyptian mobiles.
- **Deletions:** the audit log shows 2 customer deletions, so customers are **hard-deleted**.
- **Orders:**
  - 8 orders, placed 2026-12-07 to 2026-12-12;
  - status: cancelled 5, delivered 2, returned 1;
  - payment: unpaid 6, paid 2; all cash on delivery; all EGP; total 101,044.00;
  - 2 of the 8 are guest orders with no `customer_id`;
  - every order stores `contact` (name, phone, email) and `shipping_address` (name, phone, line1, line2, city, governorate, country) as JSON snapshots.
- **Order items:** 8, carrying title, SKU, unit-price and line-total **snapshots**. 2 items have no variant; 1 item points at a soft-deleted product.
- **Order events:**
  - kinds: status 18, placed 8, staff archived/deleted/restored 5 each, customer hidden 2, payment 2, delivery edited 1;
  - actor role: Super Admin 34, system 12.
- **Products:**
  - 222 in total: Active 49, Hidden 173;
  - category: review 81, accessories 64, office-sets 62, crystal 15;
  - 9 soft-deleted (`deleted_at`), 4 of them still marked Active; 213 carry Shopify-import provenance (`source.importedAt`);
  - IDs: `prd_…` (20 hex characters);
  - Arabic and English titles, but translation status is "missing" for all.
- **Variants:**
  - 259 in total, 242 with an empty SKU; price 0 to 16,500; stock policy "deny" everywhere;
  - inventory tracker: shopify 245, local 11, none 3;
  - **5 variant IDs start with `qa-`**, which indicates test data.
- **Images:** 2,183, of which 2,178 are absolute URLs on **cdn.shopify.com**, 3 are on the company's own domain and 2 are relative.

**E-commerce database:**
- **Products:**
  - 335 in total, 334 active;
  - 2 purchasable, 3 with a visible price, **332 without a price** (a quote-led catalogue);
  - 42 personalisable; product codes all empty; stock not tracked;
  - by type: accessories 136, boxes 54, pen holders 36, full sets 29, trays and files 29, desk pads 26, nameplates 25.
- **Furniture sets:** 29 full sets built from 306 pieces through `catalog_setcomponent` (334 rows, quantity 334).
- **Images:** 604. All are **relative storage paths** (`products/…`) with an empty `image_url`, so the binaries live in that application's media storage, which the database does not reveal.
- **Order:** 1 order (payment pending, delivered, cash on delivery, EGP, 2026-12-02), stored with inline name, phone, email, city, address and governorate (FK to shipping zones, 27).
- **Order item:** 1. It references the product by FK and has **no title snapshot**.
- **Quotes:** 2 (status new, 2026-12-05).
- **Reviews:** 2 order reviews and 1 site review.
- **Background tasks:** 250 `django_q` tasks, all image-rendition jobs. There are no synchronisation jobs.

**Overlap with the central CRM (counts of normalised Egyptian E.164 phones and lower-cased emails):**

| Source contacts | Distinct | In CRM customers (524) | In historical sales | In held rows (179) |
|---|---|---|---|---|
| products: customers | 1 | 0 | 0 | 0 |
| products: addresses | 1 | 0 | 0 | 0 |
| products: order contacts | 2 | 0 | 0 | 0 |
| products: contact messages | 1 | 0 | 0 | 0 |
| ecommerce: order | 1 | 0 | 0 | 0 |
| ecommerce: quotes | 1 | 0 | 0 | 0 |
| ecommerce: reviews | 0 | 0 | 0 | 0 |

There are no email matches with the CRM (the CRM has no email contact points) and no phone or email matches between the two storefronts. **Today there are no duplicate identities to resolve.** The rules in the master model must still handle overlap, because real customers will reach the CRM by phone and through both storefronts.

## 4. Actual ERD — Kent WNL database ("e-commerce"; business tables only)
Framework, session, rate-limit (`axes_*`), task-queue (`django_q_*`) and CMS tables (`core_*`: home page, pages, media slots, catalogue pages, site settings, trust stats, reference counter) exist but are not CRM-relevant. They are listed in `schema_ecommerce.json`.
```mermaid
erDiagram
  catalog_collection ||--o{ catalog_product : "collection_id"
  catalog_producttype ||--o{ catalog_product : "product_type_id"
  catalog_finish ||--o{ catalog_product : "default_finish_id (null)"
  catalog_product ||--o{ catalog_product_finishes : "product_id"
  catalog_finish ||--o{ catalog_product_finishes : "finish_id"
  catalog_product ||--o{ catalog_productimage : "product_id"
  catalog_finish ||--o{ catalog_productimage : "finish_id (null)"
  catalog_product ||--o{ catalog_setcomponent : "set_id (full set)"
  catalog_product ||--o{ catalog_setcomponent : "piece_id"
  catalog_finish ||--o{ catalog_setcomponent : "finish_id (null)"
  catalog_product ||--o{ catalog_product_tags : ""
  catalog_tag ||--o{ catalog_product_tags : ""
  catalog_product ||--o{ catalog_product_related_products : "from/to"
  catalog_product ||--o{ catalog_producthotspot : ""
  orders_shippingzone ||--o{ orders_order : "governorate_id"
  orders_order ||--o{ orders_orderitem : "order_id"
  catalog_product ||--o{ orders_orderitem : "product_id"
  catalog_finish ||--o{ orders_orderitem : "finish_id (null)"
  orders_order ||--o{ orders_paymentattempt : "order_id"
  catalog_product ||--o{ leads_quoterequest : "product_id (null)"
  catalog_collection ||--o{ leads_quoterequest : "collection_id (null)"
  leads_quoterequest ||--o{ leads_quoteattachment : ""
  orders_order ||--o{ reviews_review : "order_id (null)"
  catalog_product ||--o{ reviews_review : "product_id (null)"
  auth_user ||--o{ orders_order : "assigned_to_id (null)"
  catalog_product {
    bigint id PK
    varchar slug UK
    varchar code "empty in all rows"
    varchar name "plus name_ar, name_en"
    numeric price_egp "null in 332 of 335"
    bool is_full_set
    smallint piece_count
    bool is_active
    bool is_purchasable
    bool show_price
    bool is_personalizable
    int stock_quantity
    bool track_stock
    numeric width_cm "plus length, height, diameter"
    timestamptz updated_at
  }
  catalog_setcomponent {
    bigint id PK
    bigint set_id FK
    bigint piece_id FK
    bigint finish_id FK
    smallint quantity
    int order
  }
  catalog_productimage {
    bigint id PK
    bigint product_id FK
    varchar image "relative storage path"
    varchar image_url "empty"
    bool is_primary
  }
  orders_order {
    bigint id PK
    varchar reference UK
    varchar name "inline contact"
    varchar phone
    varchar email
    varchar city
    varchar address_line1
    numeric subtotal
    numeric shipping_fee
    numeric total
    varchar currency
    varchar payment_method
    varchar payment_status
    varchar fulfillment_status
    timestamptz paid_at
    timestamptz cancelled_at
    timestamptz refunded_at
    numeric cancel_fee
    timestamptz updated_at
  }
  orders_orderitem {
    bigint id PK
    bigint order_id FK
    bigint product_id FK
    bigint finish_id FK
    smallint qty
    numeric unit_price
    jsonb personalization
  }
  leads_quoterequest {
    bigint id PK
    varchar reference UK
    varchar status
    varchar request_kind
    varchar name
    varchar phone
    varchar email
    varchar organization
    int quantity
    jsonb request_details
    timestamptz updated_at
  }
```
Characteristics relevant to sync:
- Every business table has `updated_at`, except the link tables (`catalog_product_finishes`, `catalog_setcomponent`, `catalog_product_tags`, `catalog_product_related_products`).
- There is no soft-delete column, so deletions are physical.
- All FKs are `DEFERRABLE INITIALLY DEFERRED` (the Django default), and all IDs are `bigint` identity values.

## 5. Actual ERD — Kent Fine Touch database ("products"; business tables only)
Framework tables (`auth_*`, `django_*`) and storefront settings singletons (`catalog_homevideo`, `catalog_whatsappsettings`, `catalog_sociallinks`, `catalog_reviewsettings`, `catalog_customerservicesettings`, `catalog_collectionorder`, `catalog_customerreview`) are omitted.
```mermaid
erDiagram
  catalog_product ||--o{ catalog_variant : "product_id"
  catalog_product ||--o{ catalog_productimage : "product_id"
  commerce_customer ||--o{ commerce_address : "customer_id"
  commerce_customer ||--o{ commerce_order : "customer_id (null = guest)"
  commerce_customer ||--o| commerce_savedbag : "customer_id"
  commerce_customer ||--o{ commerce_emailcode : "customer_id"
  commerce_order ||--o{ commerce_orderitem : "order_id"
  catalog_product ||--o{ commerce_orderitem : "product_id (null)"
  catalog_variant ||--o{ commerce_orderitem : "variant_id (null)"
  commerce_order ||--o{ commerce_payment : "order_id"
  commerce_order ||--o{ commerce_orderevent : "order_id"
  commerce_order ||--o| commerce_paymobcheckout : "order_id"
  auth_user ||--o| accounts_staffprofile : "user_id"
  catalog_product {
    varchar id PK "prd_ + 20 hex"
    varchar handle UK
    text title_ar
    text title_en
    varchar status "Active / Hidden"
    varchar category "review, accessories, office-sets, crystal"
    varchar type
    jsonb attributes
    jsonb tags
    jsonb customization
    jsonb source "Shopify import provenance"
    timestamptz deleted_at "soft delete"
    timestamptz updated_at
  }
  catalog_variant {
    varchar id PK "var_ / local_ / qa-"
    varchar product_id FK
    varchar sku "empty in 242 of 259"
    numeric price
    int inventory
    varchar tracker
    varchar policy
    jsonb options
    varchar image "absolute URL"
  }
  catalog_productimage {
    bigint id PK
    varchar product_id FK
    varchar url "cdn.shopify.com in 2,178 of 2,183"
    int position
    varchar kind
  }
  commerce_customer {
    uuid id PK
    varchar email UK "nullable"
    varchar first_name
    varchar last_name
    varchar phone
    varchar source
    varchar source_id
    bool accepts_marketing
    varchar password "never mirrored"
    varchar google_sub UK "never mirrored"
    timestamptz updated_at
  }
  commerce_order {
    uuid id PK
    int number UK
    varchar status
    varchar payment_status
    varchar payment_method
    varchar currency
    numeric subtotal
    numeric shipping
    numeric customization_total
    numeric total
    jsonb contact "name, phone, email"
    jsonb shipping_address
    uuid customer_id FK
    timestamptz placed_at
    timestamptz updated_at
  }
  commerce_orderitem {
    bigint id PK
    uuid order_id FK
    varchar product_id FK
    varchar variant_id FK
    text title_ar "snapshot"
    text title_en "snapshot"
    varchar sku "snapshot"
    int quantity
    numeric unit_price
    numeric customization_charge
    numeric line_total
  }
  commerce_payment {
    bigint id PK
    uuid order_id FK
    varchar kind
    varchar status
    varchar method
    numeric amount
    varchar reference
  }
  commerce_orderevent {
    bigint id PK
    uuid order_id FK
    varchar kind
    varchar before
    varchar after
    varchar actor
    varchar role
    timestamptz created_at
  }
```
Characteristics relevant to sync:
- **Timestamps:** `commerce_orderitem`, `commerce_payment`, `catalog_variant` and `catalog_productimage` have **no `updated_at`**.
- **Deletion:** products are soft-deleted (`deleted_at`), customers are hard-deleted, and orders record staff archive/delete/restore as events.
- **Keys:** text and UUID keys are generated by the application.
- **Audit:** `catalog_auditentry` (entity, entity_id, action, role, actor, payload, timestamp) records catalogue and staff changes. It is useful as evidence but is **not** a complete change log: it does not cover orders, payments or addresses.

## 6. Actual ERD — Central CRM database (existing)
This is the existing structure; the full documentation is in [schema/customers.md](../schema/customers.md), [schema/sales-history.md](../schema/sales-history.md) and [database.md](../database.md). The CRM-relevant core follows.
```mermaid
erDiagram
  crm_customer ||--o{ crm_contact_point : "524 (phone)"
  crm_customer ||--o{ crm_address : "0"
  crm_customer ||--o{ crm_external_reference : "0"
  crm_customer ||--o{ crm_customer_event : "1,362"
  crm_customer ||--o{ crm_lifecycle_transition : "838"
  crm_customer ||--o{ crm_idempotency_record : "0"
  crm_customer ||--o{ sales_history_sale : "555"
  crm_customer ||--o{ sales_history_source_row : "imported rows"
  sales_history_import_batch ||--o{ sales_history_sale : ""
  sales_history_source_file ||--o{ sales_history_source_row : "857"
  sales_history_source_row ||--o| sales_history_sale : "source_row_id"
  sales_history_import_batch ||--o{ sales_history_reconciliation_line : "42"
  crm_customer ||--o{ leads_opportunity : "0"
  crm_customer ||--o{ calls_calloutcome : "0"
  accounts_user ||--o{ leads_opportunity : "owner / created_by"
  accounts_user ||--o{ calls_call : "agent"
  calls_call ||--o{ calls_calloutcome : ""
  calls_call ||--o{ leads_opportunity : "origin_call"
  calls_callback ||--o{ calls_call : ""
  crm_customer {
    uuid id PK
    varchar customer_type "individual 512 / business 12"
    varchar full_name
    varchar organization_name
    varchar status "active / archived / merged"
    uuid merged_into_id FK
    varchar lifecycle_stage
    varchar source_system "engagement_center / ecommerce / historical_import"
    varchar source_reference
    int version
  }
  crm_external_reference {
    uuid id PK
    uuid customer_id FK
    varchar system
    varchar reference_type
    varchar external_id
    varchar status "active / unlinked"
  }
  sales_history_sale {
    uuid id PK
    uuid customer_id FK
    date sale_date
    numeric total_amount
    numeric deduction_amount
    numeric net_amount
    varchar payment_status
    varchar currency
    varchar items_description "free text"
    varchar linked_source_system "empty: future link"
    varchar linked_source_reference
  }
```
Reusable as is:
- `crm.customer` (merge support, version, lifecycle);
- `crm.contact_point` (several phones and emails per customer, with labels and primary flag; the current maximum is 1 per customer);
- `crm.address`;
- `crm.external_reference` (cross-system identity; empty);
- `crm.idempotency_record`;
- `crm.customer_event` (append-only audit);
- `sales_history.*` (with the `linked_source_*` columns already present);
- `leads_opportunity`, `calls_*` and `accounts_user`.

`crm.*` enforces `source_system IN ('engagement_center','ecommerce','historical_import')`, so the channel codes need a contract change: the master model proposes a `crm.source_system` registry replacing these CHECK lists (migration M1).

## 7. Business addendum (aggregates only, 2026-12-15)
Evidence (git-ignored): `.local/phase2/business_probe.py`/`.json`, `match_probe.py`, `match_probe2.py`. Facts from the data only; application behaviour was not verified (no application code or documentation for either website is in this workspace).

| Topic | Kent WNL | Kent Fine Touch |
|---|---|---|
| Inventory | `track_stock=false` on all 335 products; `stock_quantity` 0 on 334 (3 on 1); one order with `stock_reserved=true`; no warehouse/reservation tables | All 259 variants policy `deny`; tracker `shopify` 245 / `local` 11 / empty 3; all 50 active variants have positive stock (sum 1,357); 3 negative |
| Manufacturing / production tracking | none | none (order status `preparing` only); product `preparation` text empty on all 222 |
| Pricing | 3 priced products (all sets, EGP 7,500–25,000); 2 purchasable; 330 without visible price; 2 quote requests; cancellation fee 10% after 48 h; shipping EGP 120–180 (27 zones) | 128 of 259 variants priced (EGP 500–16,500); all active variants priced; personalisation enabled on 4 products (charge 50 on 3) |
| Order-line vs catalogue price | the single order line differs from the catalogue price | 6 of 8 lines equal the variant price |
| Sets | 29 sets / 306 pieces via `catalog_setcomponent`; piece count matches components on 27 | sets are single products; 3 products with piece-count variant option (33 variants) |
| Media | 604 2D images (relative `products/…`), 1 `.glb` model, 237 `wood` material refs, 3 PDFs, 0 hotspots, 0 try-ons, 0 Supabase references | 2,183 2D images (2,178 cdn.shopify.com), 1 dimensions image, no 3D |
| Customers | no customer table | 3 password accounts (none verified, none Google) |
| Order flow | 1 order (COD, delivered, payment pending); order counter 23 | 8 orders (COD): pending → confirmed → preparing → shipped → delivered/returned; cancelled; staff archive/restore events |

**Product identity (Kent Fine Touch side, 222 products):** 0 confirmed (no shared code, SKU, slug or distinctive image file), 8 probable (sets: same collection, colour and piece count, single candidate), 151 ambiguous, 63 unmatched (tissue organisers, name tags, crystal clocks, sweets boxes and others absent from Kent WNL). Kent WNL side: 19 of 29 sets and 93 of 306 pieces have at least one candidate. Only 8 Kent Fine Touch products have English titles; 13 handles are "copy" listings.
