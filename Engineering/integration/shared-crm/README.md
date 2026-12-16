# Fine Touch Shared CRM — Integration Package for the E-commerce Backend

**Audience:** the Fine Touch e-commerce backend developers. **Contract version:** 2.0.0 (`SELECT crm.contract_version()`). **Owner of schema, migrations and contract:** the Engagement Center project. **Last updated:** 2026-12-14.

> **Direction changed on 2026-12-14 ([B038](../../../BRDs/B038-e-commerce-platform-as-customer-and-sales-system-of-record.md)).** The e-commerce platform becomes the system of record for customers, historical and new sales, orders, invoices, payments and shipping. The Engagement Center will **consume** that platform through an integration contract the e-commerce team will provide; it will not offer this shared CRM to the website. This package is therefore **on hold**: nothing in it is to be implemented by the e-commerce team, and the proposed database role stays unapplied. The `crm` schema stays in place (nothing is deleted) as the Engagement Center's interim customer directory behind the `customer_directory` boundary ([T025](../../../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md)).

Governing decisions: B035 (shared customer master), **B036** (guest-checkout identity, approved 2026-12-13), T022 and **T023** (schema and integration contract). All names, numbers and addresses in this document are **fictional**.

> **Status.** The CRM schema and its operations exist in the Fine Touch Neon database. The e-commerce database role and its connection string do **not exist yet**: they are created only after the owner approves the proposed security configuration ([proposed-ecommerce-role.sql](./proposed-ecommerce-role.sql)). Until then nothing in this package can be called from the website. No customer records exist yet.
>
> **What changed in 2.0.0 (breaking, before any consumer existed):** the website uses **guest checkout**, so (1) a normalised phone number now belongs to **one** customer, (2) the website uses **one** operation, `crm.resolve_customer_by_phone`, instead of the 1.0.0 account-linking and profile operations, and (3) the proposed website privileges were narrowed from 18 functions to 3. Profile reads, updates, contacts, addresses and identity links are Engagement Center only.
>
> **2.1.0 withdrawn (2026-12-14):** a 2.1.0 extension for importing historical sales (B037) was built but never applied. B038 moved historical sales to the e-commerce platform, so the extension was parked (`backend/parked/historical_sales/`) and the contract remains **2.0.0**.

## Contents
1. [Shared CRM architecture](#1-shared-crm-architecture)
2. [Database schema and table definitions](#2-database-schema-and-table-definitions)
3. [ERD](#3-erd)
4. [Data dictionary](#4-data-dictionary)
5. [Required and optional fields](#5-required-and-optional-fields)
6. [Customer identity rules](#6-customer-identity-rules)
7. [Guest-checkout operation contract](#7-guest-checkout-operation-contract)
8. [Phone-number normalisation](#8-phone-number-normalisation)
9. [Duplicate and concurrency handling](#9-duplicate-and-concurrency-handling)
10. [Authorised database operations](#10-authorised-database-operations)
11. [Proposed database role and permission matrix](#11-proposed-database-role-and-permission-matrix)
12. [SQL examples (fictional data)](#12-sql-examples-fictional-data)
13. [Connection configuration](#13-connection-configuration)
14. [Transactions and idempotency](#14-transactions-and-idempotency)
15. [Errors, retries and privacy](#15-errors-retries-and-privacy)
16. [Checkout, order and lead-continuity guidance](#16-checkout-order-and-lead-continuity-guidance)
17. [Schema ownership and migration policy](#17-schema-ownership-and-migration-policy)
18. [Compatibility and versioning policy](#18-compatibility-and-versioning-policy)
19. [Outstanding website-side requirements](#19-outstanding-website-side-requirements)

---

## 1. Shared CRM architecture
- **One customer master.** Every Fine Touch customer has exactly one record in schema `crm`, identified by a stable UUID (`customer_id`, UUIDv7). Website orders, employee-assisted orders, calls, WhatsApp conversations and digitised paper records all reference this ID.
- **Guest checkout.** The website has no customer accounts. Every order carries a mandatory phone number; the website asks the CRM for the customer who owns that number, or a new one, and stores the returned `customer_id` on the order.
- **Ownership.** The CRM holds the customer identity and the Engagement Center's current profile. The e-commerce application keeps owning products, prices, inventory, carts, orders, order items, payments, invoices, shipping and fulfilment, and **each order's own snapshot** of the name, phone and delivery details used at purchase. The CRM never rewrites order history, and checkout data never rewrites the CRM profile.
- **Access path.** The website backend connects with its own role and calls controlled SQL operations in schema `crm`. It has **no table access** and no access to the Engagement Center's private data (leads, opportunities, calls, employees, recordings, AI, notes).

```mermaid
flowchart LR
  subgraph EC["Engagement Center (Django)"]
    ECS["apps.crm services/selectors"]
    ECP["Leads, call outcomes, employees, calls,<br/>presence, audit (schema public — never accessible to the website)"]
  end
  subgraph WEB["E-commerce backend"]
    WO["Products, orders (with customer_id + snapshot),<br/>payments, shipping (own DB)"]
    WC["CRM client code"]
  end
  subgraph NEON["Fine Touch Neon database"]
    OPS["crm.* operations<br/>SECURITY DEFINER, contract 2.0.0"]
    T[("crm tables")]
    PUB[("public: Engagement Center tables")]
  end
  ECS -- "owner role (Django)" --> OPS
  WC -- "ftec_ecommerce_app (proposed)<br/>EXECUTE on 3 functions only" --> OPS
  OPS --> T
  ECP --> PUB
  WC -. "customer_id" .-> WO
```

## 2. Database schema and table definitions
Schema: **`crm`**. The website never reads these tables; they are documented so the identity model is understood.

| Table | Purpose |
|---|---|
| `crm.customer` | One person or business: the authoritative identity, current profile and commercial lifecycle stage. |
| `crm.contact_point` | Phone numbers and e-mail addresses. **An active phone number belongs to one customer.** |
| `crm.address` | The Engagement Center's address book (orders keep their own delivery snapshots). |
| `crm.external_reference` | Links to identities in other systems (kept for future integrations; guest checkout does not use it). |
| `crm.idempotency_record` | Remembers keyed requests so retries return the original result. |
| `crm.customer_event` | Append-only audit trail (which fields changed, never their values). |
| `crm.lifecycle_transition` | Append-only conversion history (lead → prospect → customer → repeat customer). |

Nothing is ever hard-deleted.

## 3. ERD
```mermaid
erDiagram
  CUSTOMER ||--o{ CONTACT_POINT : has
  CUSTOMER ||--o{ ADDRESS : has
  CUSTOMER ||--o{ EXTERNAL_REFERENCE : "linked to"
  CUSTOMER ||--o{ CUSTOMER_EVENT : "audited by"
  CUSTOMER ||--o{ LIFECYCLE_TRANSITION : "conversion history"
  CUSTOMER |o--o{ IDEMPOTENCY_RECORD : "result of"
  CUSTOMER {
    uuid id PK
    varchar customer_type "individual | business"
    varchar full_name
    varchar preferred_language "'' | ar | en"
    varchar status "active | archived | merged"
    varchar lifecycle_stage "lead | prospect | customer | repeat_customer"
    varchar source_system
    varchar source_reference
  }
  CONTACT_POINT {
    uuid id PK
    uuid customer_id FK
    varchar kind "phone | email"
    varchar value "E.164; unique per active phone"
    bool is_primary
    timestamptz verified_at
    varchar status "active | removed"
  }
  LIFECYCLE_TRANSITION {
    bigint id PK
    uuid customer_id FK
    varchar from_stage
    varchar to_stage
    varchar reason
  }
```

## 4. Data dictionary
What the website needs to know (full column lists: Engineering/schema/customers.md §6). All timestamps are `timestamptz` (UTC).

| Item | Type | Meaning / rules |
|---|---|---|
| `customer_id` | uuid | **The customer ID.** Stable, never reused, independent of any phone number. Store it on every order. |
| Phone value | varchar(16) | E.164 (`+201000000000`). One active owner per number. |
| `created` | boolean | `true`: this request created the customer; `false`: an existing customer owns the number. **Internal to your backend; never show it to the visitor** (§15). |
| `source_system` | varchar(30) | `ecommerce` for customers the website creates (enforced by the database). |
| `source_reference` | varchar(200) | Your opaque reference for a customer you create (e.g. an order number). Never personal data. |
| `lifecycle_stage` | varchar(20) | Engagement Center data; not returned to the website. A new customer starts as `lead`; a checkout **never** marks a purchase (purchase stages need a future order-confirmation integration). |

## 5. Required and optional fields
| `crm.resolve_customer_by_phone` parameter | Required | Notes |
|---|---|---|
| `p_phone` | **yes** | Any format with a country code (§8). |
| `p_full_name` | yes **when the number is new** | Used only to create a customer; ignored when the number already has an owner. Send the checkout name every time. ≤ 200 characters. |
| `p_preferred_language` | no | `''`, `ar` or `en`; used only when creating. |
| `p_idempotency_key` | recommended | 8–100 characters `A–Z a–z 0–9 . _ : -`, e.g. `checkout:<order-number>`. |
| `p_source_reference` | no | ≤ 200 characters, e.g. the order number; stored only when creating. |
| `p_actor_reference`, `p_request_id` | no | Audit attribution and correlation (no names, e-mails or phone numbers). |

## 6. Customer identity rules
1. The **customer ID** is the only identifier of a customer.
2. **Each normalised phone number belongs to one customer** (database-enforced). A customer may have several numbers.
3. Orders with the same normalised number reference the same customer, in whatever format the number was typed.
4. Resolution **never changes** an existing customer: names, language, addresses and verified contacts stay as they are; checkout data belongs on the order.
5. A number supplied at checkout is stored **unverified**; phone possession is not treated as proof of identity.
6. Customers are never merged automatically. If staff later merge a customer, resolution returns the surviving customer's ID.
7. The same rules apply to Engagement Center lead capture, future WhatsApp and historical imports, so a caller saved as a lead and the same person ordering online share one ID.

## 7. Guest-checkout operation contract
```
crm.resolve_customer_by_phone(
  p_phone              text,
  p_full_name          text DEFAULT '',
  p_preferred_language text DEFAULT '',
  p_idempotency_key    text DEFAULT NULL,
  p_source_reference   text DEFAULT '',
  p_actor_reference    text DEFAULT '',
  p_request_id         text DEFAULT '')
RETURNS TABLE (customer_id uuid, created boolean)
```
Behaviour, in one transaction:
1. Validate and normalise the number (`CRM01 invalid_phone` if it has no country code).
2. With an idempotency key: the same key and the same request return the **original** answer (including the original `created`); the same key with a different request fails `CRM02`.
3. Serialise on the normalised number (other requests for the same number wait a few milliseconds).
4. If an active customer owns the number → return `(customer_id, false)`. Nothing is changed.
5. Otherwise, `p_full_name` is required (`CRM01 required full_name`); create an individual customer (stage `lead`, source `ecommerce`) with the number as its unverified primary phone → return `(customer_id, true)`.

Always call with named-argument notation (`p_phone => …`): new optional parameters may be added in minor versions.

## 8. Phone-number normalisation
The database normalises every value; `crm.normalize_phone(text)` lets the website validate identically before submitting.

International E.164 only (`^\+[1-9][0-9]{6,14}$`). Spaces, dashes, dots and brackets are ignored; a leading `00` becomes `+`; Arabic-Indic (٠–٩) and Eastern Arabic-Indic (۰–۹) digits are converted. The country is **never guessed**: collect the country code (e.g. a country selector) and send `+20…`.

| Input | Result |
|---|---|
| `+20 100 000 0000` | `+201000000000` |
| `00201000000000` | `+201000000000` |
| `(+20) 100.000.0000` | `+201000000000` |
| `+٢٠١٠٠٠٠٠٠٠٠٠` | `+201000000000` |
| `۰۰۹۶۶۵۰۰۰۰۰۰۰۰` | `+966500000000` |
| `01000000000` | error `CRM01 invalid_phone` (no country code) |

## 9. Duplicate and concurrency handling
| Situation | Database behaviour |
|---|---|
| Same order submitted twice (same key) | The first answer is returned; one customer. |
| Two different orders, same number, at the same moment (different keys) | Serialised per number: one customer is created, the other request gets `created = false` with the same ID. |
| Same number typed differently (`+20…`, `0020…`, Arabic digits) | One normalised value, one customer. |
| Number belongs to a lead saved by an Engagement Center agent | That customer's ID is returned (`created = false`); the lead's data is not changed. |
| Different name typed for a known number | The existing customer is returned unchanged; keep the typed name on your order snapshot. |
| Number was removed from a customer by staff | Treated as a new number. |

## 10. Authorised database operations
| Operation | Website (proposed) | Engagement Center |
|---|---|---|
| `contract_version()` | ✅ | ✅ |
| `normalize_phone(text)` | ✅ | ✅ |
| `resolve_customer_by_phone(...)` | ✅ (source forced to `ecommerce`) | ✅ (lead capture) |
| `get_customer` (profile) | ❌ (refused even if granted) | ✅ |
| `match_customers_by_contact`, `find_customer_by_external_reference`, `normalize_email` | ❌ | ✅ |
| `register_customer`, `update_customer`, contact, address and identity-link operations | ❌ (separate approved requirement needed) | ✅ |
| `advance_lifecycle_stage`, `archive_customer`, `restore_customer` | ❌ | ✅ |
| Leads, opportunities, call outcomes, calls, employees, recordings, AI, notes | ❌ | ✅ (schema `public`) |
| Any table, view or sequence | ❌ | Engagement Center only |

## 11. Proposed database role and permission matrix
**Proposed, not created.** Exact SQL: [proposed-ecommerce-role.sql](./proposed-ecommerce-role.sql).

| Privilege | `crm_ecommerce` (group) / `ftec_ecommerce_app` (login) |
|---|---|
| Connect to the database | ✅ (PUBLIC default) |
| `USAGE` on schema `crm` | ✅ |
| `EXECUTE` on `contract_version()`, `normalize_phone(text)`, `resolve_customer_by_phone(text, text, text, text, text, text, text)` | ✅ |
| `EXECUTE` on any other `crm` function | ❌ |
| Table, view or sequence privileges (any schema) | ❌ none |
| `DELETE` / `TRUNCATE` / `CREATE` / DDL / migrations | ❌ |
| Ownership, `SUPERUSER`, `CREATEROLE`, `CREATEDB`, `BYPASSRLS`, `REPLICATION` | ❌ |
| Engagement Center tables (employees, MFA, sessions, calls, call outcomes, opportunities, presence, audit) | ❌ |
| Session limits | connection limit 10; `statement_timeout` 5 s; `lock_timeout` 3 s; `idle_in_transaction_session_timeout` 30 s |

## 12. SQL examples (fictional data)
```sql
-- Contract check at application start-up (refuse to start on a different major version).
SELECT crm.contract_version();                                   -- '2.0.0' (major 2)

-- Validate the phone field before submitting the order (optional).
SELECT crm.normalize_phone('0020 100 000 0001');                 -- '+201000000001'

-- Guest checkout: resolve or create the customer for this order (retry-safe).
SELECT customer_id, created
  FROM crm.resolve_customer_by_phone(
         p_phone              => '+20 100 000 0001',
         p_full_name          => 'Sample Customer',
         p_preferred_language => 'ar',
         p_idempotency_key    => 'checkout:order-90001',
         p_source_reference   => 'order-90001',
         p_actor_reference    => 'website-checkout',
         p_request_id         => 'req-5b1e9d');
-- First order for this number:   0193b2c4-…-0001 | true
-- Retry of the same submission:  0193b2c4-…-0001 | true   (original answer)
-- Next order, same number:       0193b2c4-…-0001 | false  (key 'checkout:order-90002')
```
Then store `customer_id` on order `90001`, together with the order's own snapshot of the typed name, phone and delivery address.

## 13. Connection configuration
| Variable (suggested) | Example value (placeholders) | Notes |
|---|---|---|
| `FINETOUCH_CRM_DATABASE_URL` | `postgresql://ftec_ecommerce_app:<secret>@<pooled-host>/neondb?sslmode=verify-full&channel_binding=require` | Neon **pooled** endpoint; value delivered through your secret store, **never committed**. |
| `FINETOUCH_CRM_CONTRACT_VERSION` | `2` | Major version your code supports. |
| `FINETOUCH_CRM_STATEMENT_TIMEOUT_MS` | `5000` | Aligned with the role's `statement_timeout`. |

- TLS is mandatory (`verify-full`, `require` at minimum) with SCRAM channel binding.
- Transaction pooling: do not rely on session state across transactions; the CRM operations use only transaction-scoped state. Follow your driver's PgBouncer guidance for prepared statements.
- Use the default **READ COMMITTED** isolation level for CRM calls (the per-number serialisation depends on it; do not use REPEATABLE READ or SERIALIZABLE).
- Keep a small pool (≤ 10 connections in total).

## 14. Transactions and idempotency
- The operation is atomic on its own; call it in autocommit mode or a short transaction. Do not hold a CRM transaction open while calling payment, shipping or other services.
- Never wrap the CRM call and your own order writes in one transaction (different databases). Pattern: (1) resolve the customer with key `checkout:<order-number>`; (2) store `customer_id` on the order; (3) if step 2 fails, repeat step 1 with the **same key** — it returns the same answer.
- Without a key the operation is still duplicate-proof (the phone number decides), but a retry reports `created = false` for a customer the first attempt created.
- Keys are kept at least 30 days (purge policy pending B025).

## 15. Errors, retries and privacy
| SQLSTATE | Meaning | Messages | Retry? |
|---|---|---|---|
| `CRM01` | Validation failed | `invalid_phone`, `required` (hint `full_name`), `too_long`, `invalid_choice`, `invalid_idempotency_key` | No — fix the input. |
| `CRM02` | Idempotency key reused for a different request | `idempotency_conflict` | No — a new order needs a new key. |
| `CRM07` | Not permitted for this caller | `caller_not_permitted`, `operation_not_permitted` | No — configuration problem. |
| `40001`, `40P01`, `57014`, `55P03`, `08xxx` | Serialisation, deadlock, timeout, connection | — | Yes, with backoff (0.2 s, 0.5 s, 1 s, 2 s; ≤ 4 attempts), **same key**. |
| `42501` | Permission denied | — | No — contact the Engagement Center team. |

The message is a stable machine code; the hint names the field; the detail is a human explanation.

**Privacy (B036).** The checkout visitor is not authenticated, and owning a phone number is not proof of identity:
- Never show, pre-fill or confirm anything about an existing customer (name, addresses, previous orders, "welcome back") because a number matched.
- Never reveal `created` to the visitor or behave visibly differently on it.
- Show the visitor only what they typed for this order.

## 16. Checkout, order and lead-continuity guidance
1. **Every order** stores the CRM `customer_id` **and** its own snapshot of name, phone and delivery address.
2. **Repeat orders** with the same number get the same `customer_id` automatically.
3. **Leads from calls:** an agent may have saved a caller as a lead. When that person orders online with the same number, `resolve_customer_by_phone` returns the lead's existing ID; previous calls and enquiries stay on that customer.
4. **Purchase status:** placing or attempting an order never makes anyone a "customer" in the CRM. Purchase and repeat-purchase stages will be set only from **confirmed** orders through a future, approved order-confirmation integration (the order contract is not defined yet).
5. **Employee-assisted orders** (future): agents resolve the customer the same way and pass the `customer_id` to the order process; that interface is not designed yet.
6. **Accounts:** none today. External references remain available if accounts are introduced later; that needs a new approved requirement.

## 17. Schema ownership and migration policy
- Schema `crm` is created and changed **only** by Engagement Center migrations through its guarded procedure. The website never runs DDL.
- Every change is announced with the new contract version before it is applied. Applied migrations are never edited.
- Backups and point-in-time recovery are Neon's; production recovery objectives are not decided yet.

## 18. Compatibility and versioning policy
- `crm.contract_version()` returns `MAJOR.MINOR.PATCH`. **PATCH:** internal fixes. **MINOR:** additive (new optional parameters, new functions, new vocabulary values). **MAJOR:** removals, renames, changed meaning or stricter validation.
- 2.0.0 was a MAJOR change made before any consumer existed (guest-checkout identity rule); no parallel period was needed. Future MAJOR changes run old and new operations in parallel for an agreed period.
- Client rules: named arguments; check the major version at start-up.

## 19. Outstanding website-side requirements
To be supplied or decided before the website connects:
1. **Owner approval** of the proposed role, then role creation and secure delivery of the connection string.
2. **Isolated test database** to execute the CRM's behaviour tests and the website's integration tests (testing against the shared database is not allowed).
3. **Country input** for phone numbers at checkout (no local formats are accepted).
4. Where the website stores `customer_id` and its **order snapshot** fields.
5. The **order-confirmation event** (what "confirmed" means, which system emits it, how it identifies the order and the customer) for purchase-stage updates — part of the order contract (B027).
6. Future interfaces for employee-assisted orders, product/price/stock lookup, order and payment status — owned by the e-commerce application; not designed, not assumed.
7. **Sales attribution** (channel, employee, call/WhatsApp interaction) on orders — to be designed with the order system.
8. **Privacy:** retention and erasure periods (B025) and the legal basis for real customer data (B016) before real customers are stored.
