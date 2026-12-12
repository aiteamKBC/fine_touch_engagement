# Schema — Customers

Scope: the customer profile agents see during calls, the phone numbers used for caller identification, and links to external business systems.

Governing: [B027](../../BRDs/B027-customer-master-data-and-crm-order-system-integration.md) (Open — system of record undecided), [B009](../../BRDs/B009-default-ui-language-locale-and-numeral-style.md), [B025](../../BRDs/B025-data-retention-and-deletion-periods.md) (Open), [B016](../../BRDs/B016-hosting-location-data-residency-and-regulatory-compliance.md) (Open), [T002](../../TDR/T002-modular-monolith-architecture.md), [T006](../../TDR/T006-database-architecture-postgresql.md). Conventions: [database.md](../database.md).

Last updated: 2026-12-12

Status legend: 🟢 Implemented · 🔵 Approved requirement · 🟡 Proposed · 🔴 Blocked

> **Design proposal.** No table in this document exists or may be created until approved (Batch 2 / later batches). Customer data in the Neon development branch must be **synthetic only** until B016/B025 are approved.

## ERD

```mermaid
erDiagram
  CUSTOMER ||--o{ CUSTOMER_PHONE : "has [PROP B027]"
  CUSTOMER ||--o{ EXTERNAL_REFERENCE : "linked to [BLOCKED B027]"
  USER ||--o{ CUSTOMER : "created_by [PROP]"
  USER {
    uuid id PK "accounts_user [IMPL]"
  }
  CUSTOMER {
    uuid id PK
    string display_name
    string customer_type "person|organization (proposed)"
    string organization_name
    string preferred_language "ar|en"
    text notes
    bool is_active
    int version "optimistic lock"
    uuid created_by_id FK
  }
  CUSTOMER_PHONE {
    uuid id PK
    uuid customer_id FK
    string e164
    string label
    bool is_primary
  }
  EXTERNAL_REFERENCE {
    uuid id PK
    uuid customer_id FK
    string system
    string external_id
  }
```

Calls reference customers (`calls_call.customer_id`, see [telephony-calls.md](./telephony-calls.md)); the FK points `calls → customers` (database.md §4).

### 1. Customer — `customers_customer` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `customers` |
| Business purpose | A lightweight customer profile shown during calls (B027 option A or C). It is either a mirror of an external master or the native profile. |
| BRDs / TDRs | B027 (Open), B009, B016/B025 (Open); T002, T006, T007 |
| Data ownership & authorization | Written only by `customers.services` (agents create/edit during or after calls; Super Admin can deactivate). Read by `calls`, `messaging` and `followups` via `customers.selectors`. All authenticated staff may read (B002); finer rules await T005/B030. |
| Lifecycle / state transitions | `active → inactive → active` (reactivation). Never hard-deleted while calls reference it. At end of retention, personal fields are anonymised (B025). |
| Sensitive information | Personal data (names, notes). Egypt PDPL applies; legal review pending (B016). |
| Retention / deletion | Pending **B025**. Proposed: anonymise after the retention period following the last interaction. |
| Transaction boundaries | Create a customer together with its first phone in one transaction (plus an audit event if B015 includes customer edits). |
| Concurrency concerns | Two agents editing the same profile: an optimistic `version` column (UPDATE … WHERE version = n, which fails on a stale form) (database.md §18). |
| Outstanding decisions / blockers | B027: system of record; B2B company vs. contact person model (`customer_type` is proposed); required fields; whether customer edits are audited (B015). |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| display_name | varchar(200) | no | — | | CHECK non-blank |
| customer_type | varchar(20) | no | `'person'` | | proposed; CHECK IN ('person','organization') — B027 open question |
| organization_name | varchar(200) | no | `''` | | proposed (B2B furniture buyers) |
| preferred_language | varchar(5) | no | `'ar'` | | CHECK IN ('ar','en') (B009) |
| notes | text | no | `''` | | free text; sensitive |
| is_active | boolean | no | true | | deactivate, never delete |
| version | integer | no | 1 | | optimistic concurrency |
| created_at | timestamptz | no | now | | |
| updated_at | timestamptz | no | auto | | |
| created_by_id | uuid | yes | NULL | FK | → `accounts_user` (NULL for imports) |

**Constraints**
- PK `id`.
- FK `created_by_id → accounts_user` ON DELETE PROTECT.
- CHECK `customers_customer_language_valid`.
- CHECK `customers_customer_type_valid`.
- CHECK `customers_customer_name_not_blank` (`btrim(display_name) <> ''`).

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| `cust_name_idx` | display_name | Alphabetical list / prefix search. Fuzzy (trigram) search needs `pg_trgm` and a TDR (database.md §16). |
| `cust_active_idx` | is_active (partial `WHERE is_active`) | Default customer list |

**Relationships and cardinality**
- Customer 1 — 0..N CustomerPhone.
- Customer 1 — 0..N ExternalReference.
- Customer 0..1 — 0..N Call (`calls_call.customer_id`, nullable for unknown callers).

### 2. CustomerPhone — `customers_customerphone` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `customers` |
| Business purpose | The customer's numbers, used to identify the caller on inbound calls and to dial outbound calls. |
| BRDs / TDRs | B027, B005, B021; T006 |
| Data ownership & authorization | Written by `customers.services`. Read by `calls` through `customers.selectors.find_by_e164(e164)` during inbound call handling. |
| Lifecycle / state transitions | Added → (primary flag moved) → removed (soft: `is_active=false`, so historic calls still show the number). |
| Sensitive information | Personal data (phone number). |
| Retention / deletion | Follows Customer (B025). |
| Transaction boundaries | "Make primary" clears the old primary and sets the new one in **one** transaction (partial UNIQUE enforces it). |
| Concurrency concerns | Concurrent "make primary" calls: lock the customer row (`select_for_update`) first, then update phones. The partial UNIQUE is the final arbiter. |
| Outstanding decisions / blockers | B027: can one number belong to several customers (shared office switchboard)? This proposal allows it (no global UNIQUE on `e164`); caller identification then shows a choice. |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| customer_id | uuid | no | — | FK | → `customers_customer` |
| e164 | varchar(16) | no | — | | CHECK E.164 `^\+[1-9][0-9]{6,14}$`; normalised in the service |
| label | varchar(30) | no | `'mobile'` | | CHECK IN ('mobile','work','home','other') |
| is_primary | boolean | no | false | | |
| is_active | boolean | no | true | | |
| created_at | timestamptz | no | now | | |
| updated_at | timestamptz | no | auto | | |

**Constraints**
- PK `id`.
- FK `customer_id → customers_customer` ON DELETE PROTECT (customers are never deleted).
- CHECK `customers_customerphone_e164_format`.
- CHECK `customers_customerphone_label_valid`.
- UNIQUE `customers_customerphone_unique_number` (`customer_id, e164`).
- Partial UNIQUE `customers_customerphone_one_primary` (`customer_id`) `WHERE is_primary AND is_active`.

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| `custphone_e164_idx` | e164 (partial `WHERE is_active`) | **Caller identification** on every inbound call (hot path) |
| FK index | customer_id | Phones of one customer |

**Relationships and cardinality**
- Customer 1 — 0..N CustomerPhone.
- A number may appear for more than one customer (open question B027).

### 3. ExternalReference — `customers_externalreference` · 🔴 Blocked
| Attribute | Value |
|---|---|
| Owning module | `customers` (written only by an integration adapter behind a port, T003) |
| Business purpose | Links a customer to the record in an existing ERP/CRM/order system (B027 option A). |
| BRDs / TDRs | B027 (Open — which systems exist), B029; T003 (ports/adapters) |
| Data ownership & authorization | Created/updated by the integration adapter via `customers.services`. Read by agents (deep link) and by sync jobs. |
| Lifecycle / state transitions | Linked → relinked/unlinked. Sync status per link if a sync is approved. |
| Sensitive information | External identifiers (low), but the link exposes the business relationship. |
| Retention / deletion | Follows Customer (B025). |
| Transaction boundaries | The external system is called **outside** any DB transaction. The resulting link is stored in a short transaction (database.md §17). |
| Concurrency concerns | UNIQUE (system, external_id) prevents duplicate links from concurrent syncs (idempotent upsert). |
| Outstanding decisions / blockers | **Blocked on B027**: which systems, which direction of sync, who is master. |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| customer_id | uuid | no | — | FK | → `customers_customer` |
| system | varchar(50) | no | — | | opaque system code (e.g. `erp`); vocabulary pending B027 |
| external_id | varchar(100) | no | — | | |
| url | varchar(500) | no | `''` | | optional deep link |
| last_synced_at | timestamptz | yes | NULL | | proposed, only if sync is approved |
| created_at | timestamptz | no | now | | |

**Constraints**
- PK `id`.
- FK `customer_id` ON DELETE PROTECT.
- UNIQUE `customers_externalreference_unique` (`system, external_id`).

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| (unique) | system, external_id | Upsert from sync jobs; lookup by external id |
| FK index | customer_id | Links of one customer |

**Relationships and cardinality**
- Customer 1 — 0..N ExternalReference.

## Open questions
- **B027:** system of record, existing systems, person vs organization model, shared phone numbers, required fields.
- **B025:** retention and anonymisation period for customer data.
- **B016:** legal basis, data residency (affects whether real customer data may ever enter Neon).
- **B015:** are customer edits audited?
- **T005 / B030:** do agents see all customers or only their own?
- **TDR needed:** fuzzy name search (`pg_trgm` extension).
