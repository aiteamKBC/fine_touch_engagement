# Schema — Shared customer master (schema `crm`) and lead management

Scope: the single authoritative customer identity shared by the Engagement Center and the Fine Touch e-commerce website (profiles, phone numbers and e-mail addresses, address book, links to identities in other systems, commercial lifecycle, idempotency and audit), plus the Engagement Center's private lead management (sales opportunities) and the call-to-customer relationship.

Governing: [B035](../../BRDs/B035-shared-customer-master-crm-for-engagement-center-and-e-commerce.md) (Approved 2026-12-13; rule 1 revised by B036), [B036](../../BRDs/B036-guest-checkout-identity-customer-lifecycle-and-lead-capture.md) (Approved 2026-12-13), [T022](../../TDR/T022-shared-crm-schema-and-database-integration-contract.md) and [T023](../../TDR/T023-guest-checkout-resolution-customer-lifecycle-and-call-outcomes.md) (Implemented, contract 2.0.0), [B027](../../BRDs/B027-customer-master-data-and-crm-order-system-integration.md) (Open for order-system integration), [B015](../../BRDs/B015-audit-log-scope-retention-and-access.md), [B025](../../BRDs/B025-data-retention-and-deletion-periods.md) and [B016](../../BRDs/B016-hosting-location-data-residency-and-regulatory-compliance.md) (Open), [T020](../../TDR/T020-transactional-integrity-idempotency-and-asynchronous-processing.md). Conventions: [database.md](../database.md). Website contract, column-level data dictionary and examples: [integration package](../integration/shared-crm/README.md). Call outcomes: [telephony-calls.md §6a](./telephony-calls.md#6a-calloutcome--calls_calloutcome---implemented-b036--t023).

Last updated: 2026-12-14 ([B038](../../BRDs/B038-e-commerce-platform-as-customer-and-sales-system-of-record.md): e-commerce platform is the customer master; customer-directory boundary, [T025](../../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md); migration `leads.0002_directory_reference_and_follow_ups` applied)

> **Ownership revised 2026-12-14 ([B038](../../BRDs/B038-e-commerce-platform-as-customer-and-sales-system-of-record.md)).** The e-commerce platform is authoritative for customers, sales, orders, products, inventory, invoices, payments and shipping. The `crm` schema below is **kept unchanged** as the interim local customer directory behind the customer-directory boundary (`apps.customer_directory`, adapter `local_crm`); it is no longer offered to the website, and the proposed website role is on hold. Calls and opportunities store a directory reference (`customer_reference`, today `crm:<uuid>`) so the future e-commerce adapter can replace the local directory without schema changes.

Status legend: 🟢 Implemented · 🔵 Approved requirement · 🟡 Proposed · 🔴 Blocked

> **Implemented 2026-12-13** — schema `crm`: migrations `crm.0001`–`crm.0004`; schema `public`: `leads.0001` (opportunities) and `calls.0003` (call outcomes). **No customer, lead, opportunity or outcome records exist**; no existing call was backfilled. Only synthetic data may be stored until B016/B025 are approved.

## 1. Owning modules and access
| Aspect | Rule |
|---|---|
| Shared identity | `apps.crm` (label `crm`), tables in PostgreSQL schema `crm` (`db_table = 'crm"."<name>'`). Writes only through the SQL operations (`crm.0002`, `crm.0004`), called by `apps.crm.services` and, after approval, by the website. |
| Private lead management | `apps.leads` (table `leads_opportunity` in `public`), written only by `leads.services`; never reachable by the website role. |
| Call-to-customer relationship | `apps.calls` (`calls_calloutcome` in `public`), written only by `calls.services.record_call_outcome`. |
| Reads (Engagement Center) | `apps.crm.selectors` (profile through `crm.get_customer`; caller identification and directory through the ORM), `apps.leads.selectors`, `apps.calls.selectors`. |
| Website (proposed, not created) | EXECUTE on `crm.contract_version`, `crm.normalize_phone`, `crm.resolve_customer_by_phone` only; no table privileges ([proposed role SQL](../integration/shared-crm/proposed-ecommerce-role.sql)). |
| FK direction | `crm` references only `crm`. Engagement Center tables point **to** `crm.customer` (opportunities, call outcomes; future WhatsApp, follow-ups); the website never depends on them. |

## 2. Customer identity rules (B036, database-enforced)
1. **One customer per phone number.** An active normalised (E.164) phone number belongs to exactly one customer: partial UNIQUE `crm_contact_phone_unique (value) WHERE kind = 'phone' AND status = 'active'`. A customer may have several numbers. A removed number keeps its history and may later belong to another customer.
2. **Resolve or create by phone** (`crm.resolve_customer_by_phone`): the owner of the number is returned unchanged (Customer ID, `created = false`); an unknown number creates an individual customer (stage `lead`, unverified primary phone, provenance of the caller). The same operation serves website guest checkout, deliberate lead capture by agents, future WhatsApp and historical imports.
3. **Equivalent formats** (`+20 100…`, `0020…`, Arabic-Indic digits) normalise to one value, so they resolve to one customer.
4. **No disclosure, no overwrite.** Resolution returns only the ID and `created`. An existing customer's name, language, addresses and contact verification are never changed by unverified checkout or call data. Order-specific contact and delivery data stay in the order system.
5. **Possession ≠ verification.** Numbers added by resolution are unverified; verification is recorded separately (`verify_contact_point`).
6. **No automatic merging** (B035 rule 2). A merged customer resolves to the surviving customer; an archived customer keeps its ID.
7. **E-mail** addresses may still be shared between customers (uniqueness per customer only).
8. The Customer ID (UUIDv7) is independent of every phone number. External references remain for future integrations; guest checkout needs none.
9. **Concurrency:** a transaction-scoped advisory lock per normalised number serialises resolution and every phone addition; the UNIQUE index is the final arbiter. Lock order: call row → customer row → phone lock.

## 3. Commercial lifecycle (B036)
| Stage | Meaning | How it is reached |
|---|---|---|
| `lead` | A potential customer whose contact was captured | Default on creation (checkout resolution, lead capture, registration) |
| `prospect` | Qualified purchase intent | Staff qualification: `crm.advance_lifecycle_stage` (Engagement Center only), e.g. call outcome "Customer wants to order" |
| `customer` | At least one confirmed purchase | 🔴 Only from a confirmed order of the authoritative order system (integration not approved; order contract unknown) |
| `repeat_customer` | Two or more confirmed purchases | 🔴 As above |

- **Separate from the record state** (`status`: active / archived / merged): archiving does not change the stage, and the stage never changes the record state.
- **Forward only** (trigger `customer_lifecycle_guard`): a downgrade is refused (`CRM05 lifecycle_downgrade_not_allowed`); `advance_lifecycle_stage` with an equal or earlier stage is a no-op, so an existing customer is never treated as a lead again.
- **Evidence-gated purchase stages:** the guard refuses `customer`/`repeat_customer` unless the transaction carries order-system evidence (`crm.lifecycle_evidence`), which no operation sets yet; `advance_lifecycle_stage` refuses them with `CRM07 order_confirmation_required`. A checkout lookup or order attempt never marks a purchase.
- **Conversion history:** `crm.lifecycle_transition` (trigger-written, append-only): from, to, reason code, evidence reference, provenance.

## 4. ERD — shared schema `crm` (implemented)
```mermaid
erDiagram
  CUSTOMER ||--o{ CONTACT_POINT : "phones, e-mail"
  CUSTOMER ||--o{ ADDRESS : "address book"
  CUSTOMER ||--o{ EXTERNAL_REFERENCE : "identity links"
  CUSTOMER ||--o{ CUSTOMER_EVENT : "audit (trigger)"
  CUSTOMER ||--o{ LIFECYCLE_TRANSITION : "conversion history (trigger)"
  CUSTOMER |o--o{ IDEMPOTENCY_RECORD : "result of"
  CUSTOMER |o--o{ CUSTOMER : "merged_into (reserved)"
  CUSTOMER {
    uuid id PK "uuidv7"
    varchar customer_type "individual|business"
    varchar full_name
    varchar organization_name
    varchar preferred_language "''|ar|en"
    varchar status "active|archived|merged"
    varchar lifecycle_stage "lead|prospect|customer|repeat_customer"
    timestamptz lifecycle_changed_at
    uuid merged_into_id FK
    varchar source_system
    varchar source_reference
    int version
  }
  CONTACT_POINT {
    uuid id PK
    uuid customer_id FK
    varchar kind "phone|email"
    varchar value "E.164 unique when active phone"
    bool is_primary
    timestamptz verified_at
    varchar verification_method
    varchar status "active|removed"
  }
  ADDRESS {
    uuid id PK
    uuid customer_id FK
    varchar country_code
    varchar city
    varchar street_line1
    bool is_default
    varchar status "active|removed"
  }
  EXTERNAL_REFERENCE {
    uuid id PK
    uuid customer_id FK
    varchar system
    varchar reference_type
    varchar external_id
    varchar status "active|unlinked"
  }
  IDEMPOTENCY_RECORD {
    uuid id PK
    varchar source_system
    varchar idempotency_key
    varchar operation
    char request_hash
    uuid customer_id FK
    uuid result_id
  }
  CUSTOMER_EVENT {
    bigint id PK
    uuid customer_id FK
    varchar entity
    varchar action "created|updated"
    jsonb changed_fields
    varchar db_role
  }
  LIFECYCLE_TRANSITION {
    bigint id PK
    uuid customer_id FK
    varchar from_stage
    varchar to_stage
    varchar reason
    varchar evidence_reference
    varchar db_role
  }
```

## 5. ERD — Engagement Center private CRM data (schema `public`, implemented)
```mermaid
erDiagram
  CRM_CUSTOMER ||--o{ LEADS_OPPORTUNITY : "enquiries, interests"
  CRM_CUSTOMER |o--o{ CALLS_CALLOUTCOME : "call-to-customer"
  CALLS_CALL ||--o| CALLS_CALLOUTCOME : "business outcome"
  CALLS_CALL |o--o| LEADS_OPPORTUNITY : "origin call"
  ACCOUNTS_USER ||--o{ LEADS_OPPORTUNITY : "responsible employee"
  ACCOUNTS_USER ||--o{ CALLS_CALLOUTCOME : "recorded by"
  LEADS_OPPORTUNITY {
    uuid id PK
    uuid customer_id FK "crm.customer"
    varchar kind "product_interest|order_request|enquiry"
    varchar status "open|won|lost"
    varchar source_channel
    varchar interest_summary
    uuid owner_id FK
    uuid origin_call_id FK "unique"
    timestamptz follow_up_due_at
  }
  CALLS_CALLOUTCOME {
    uuid id PK
    uuid call_id FK "unique"
    varchar outcome
    uuid customer_id FK "crm.customer, nullable"
    bool customer_created
    varchar note
    uuid recorded_by_id FK
  }
```

## 6. Entities — shared schema `crm`
### 6.1 Customer — `crm.customer` · 🟢 Implemented
| Attribute | Value |
|---|---|
| Business purpose | The one identity of a person or business across website, phone, WhatsApp and historical records, whatever its lifecycle stage. |
| Record state | `active → archived → active` (Engagement Center only). `merged` reserved for a future reviewed merge. No hard delete (trigger). |
| Lifecycle | §3. |
| Sensitive information | Names (personal data, Egypt PDPL; legal review pending B016). |
| Retention / deletion | Pending B025; erasure needs an approved procedure (anonymise in place). |
| Concurrency | Row lock `FOR UPDATE` before any child change; optimistic `version` for profile edits. |

Constraints: CHECK `crm_customer_type_valid`, `_status_valid`, `_language_valid`, `_source_valid`, `_text_trimmed`, `_name_required`, `_merge_consistent`, `_not_merged_into_self`, `_archive_consistent`, `_version_pos`, `crm_customer_lifecycle_valid`; FK `merged_into_id → crm.customer`. Triggers: touch, audit, no-delete, `customer_lifecycle_guard`, `customer_lifecycle_history`. Indexes: PK; `crm_cust_name_idx`, `crm_cust_org_idx`; FK index.

### 6.2 ContactPoint — `crm.contact_point` · 🟢 Implemented
| Attribute | Value |
|---|---|
| Lifecycle | `active → removed` (soft; kept for history). |
| Rules | Active phone numbers globally unique (§2); e-mail unique per customer. Normalised by the database. Verification method and time recorded together. |
| Concurrency | Customer row lock, then phone advisory lock; partial UNIQUE indexes as final arbiter. |

Constraints: CHECK `crm_contact_kind_valid`, `_value_format`, `_label_valid`, `_verif_method_valid`, `_verification_pair`, `_status_valid`, `_removed_consistent`, `_source_valid`; partial UNIQUE `crm_contact_unique_active (customer_id, kind, value)`, `crm_contact_one_primary (customer_id, kind)`, **`crm_contact_phone_unique (value) WHERE phone AND active`**. Indexes: `crm_contact_lookup_idx (kind, value) WHERE active`; FK index.

### 6.3 Address — `crm.address` · 🟢 Implemented
Address book; edited in place; orders keep their own delivery snapshots. Constraints: CHECK `crm_address_country_format`, `_required_parts`, `_recipient_phone`, `_status_valid`, `_removed_consistent`, `_source_valid`; partial UNIQUE `crm_address_one_default`.

### 6.4 ExternalReference — `crm.external_reference` · 🟢 Implemented
Links to identities in other systems, kept for future integrations (guest checkout does not use it). Advisory lock per identity + partial UNIQUE `crm_extref_unique_active`.

### 6.5 IdempotencyRecord — `crm.idempotency_record` · 🟢 Implemented
Keyed requests (`register_customer`, `add_address`, `resolve_customer_by_phone`). For resolution, `result_id` is the customer ID when the request created it and NULL when it reused one, so a retry returns the original `created`. Purge period pending B025 (proposal 30 days).

### 6.6 CustomerEvent — `crm.customer_event` · 🟢 Implemented
Append-only audit (changed field **names**, never values; `db_role` = `session_user`; caller's actor and request references).

### 6.7 LifecycleTransition — `crm.lifecycle_transition` · 🟢 Implemented
| Column | Type | Notes |
|---|---|---|
| `id` | bigint identity | PK |
| `customer_id` | uuid | FK → `crm.customer` (PROTECT) |
| `from_stage` | varchar(20) | `''` on creation, else a stage |
| `to_stage` | varchar(20) | a stage; CHECK `from_stage <> to_stage` |
| `reason` | varchar(30) | lower-case code (`created`, `call_wants_to_order`, …) |
| `evidence_reference` | varchar(200) | opaque order-system reference for purchase stages (future) |
| `source_system`, `db_role`, `actor_reference`, `request_id` | varchar | provenance, as in the audit trail |
| `occurred_at` | timestamptz | default now |

Written only by trigger; UPDATE and DELETE refused (`lifecycle_transition_append_only`). Index `crm_lifecycle_cust_occ_idx (customer_id, occurred_at)`.

## 7. Entities — Engagement Center private data (`public`)
### 7.1 Opportunity — `leads_opportunity` · 🟢 Implemented (foundation)
| Column | Type | Notes |
|---|---|---|
| `id` | uuid (v7) | PK |
| `customer_id` | uuid | FK → `crm.customer` (PROTECT) |
| `kind` | varchar(30) | `product_interest`, `order_request`, `enquiry` |
| `status` | varchar(20) | `open` (set today); `won` / `lost` reserved — `won` only from a confirmed order (future) |
| `source_channel` | varchar(30) | lead source: `inbound_call`, `outbound_call`; `website` (channel quotation requests); `other` (follow-up scheduled from the customer profile without a call, 2026-12-18, T025 §7.7); `whatsapp`, `walk_in`, `historical_import` reserved |
| `interest_summary` | varchar(500) | product interest as free text (no product IDs until a catalogue contract exists) |
| `owner_id` | uuid | FK → `accounts_user`: responsible employee |
| `created_by_id` | uuid | FK → `accounts_user` |
| `origin_call_id` | uuid null | FK → `calls_call`; partial UNIQUE `leads_opp_one_per_call` (retry safety) |
| `follow_up_due_at` | timestamptz null | requested follow-up time (tasks are future, B029). Since 2026-12-18 a new or moved time must not be in the past and at most 366 days ahead (service rule, T025 §7.7; no constraint, existing rows unaffected) |
| `closed_at`, `created_at`, `updated_at` | timestamptz | CHECK `leads_opp_closed_consistent`, `leads_opp_close_after_create` |

**Revision 2026-12-14 ([T025](../../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md); migration `leads.0002_directory_reference_and_follow_ups`, applied; existing rows back-filled — there were none):**
- `customer_id` is now **nullable**: a lead is kept even when the directory is unavailable or the call is a test call.
- New columns: `customer_reference` varchar (directory reference, `''` when not registered); `registration` varchar (`registered`, `pending`, `not_registered_test`; CHECK `leads_opp_registration_valid`); `contact_e164` varchar (CHECK `leads_opp_contact_e164`) and `contact_name` varchar (the caller's details kept with the lead); `is_test` boolean; `follow_up_done_at` timestamptz null (CHECK `leads_opp_follow_up_done_has_due`).
- CHECK `leads_opp_local_customer_registered`: a local `customer_id` implies `registered`.
- Index `leads_opp_follow_up_idx` (owner, follow-up due) for the agent's follow-up list.
- `calls_calloutcome` gained `customer_reference` and `registration` and its constraints were re-created (`_v2`); `customer_id` stays for local-directory references.

Indexes: `leads_opp_cust_created_idx (customer_id, created_at)`, `leads_opp_owner_open_idx (owner_id, status) WHERE open`, FK indexes. An existing customer can have any number of opportunities; opening one never changes the customer's lifecycle stage.

### 7.2 CallOutcome — `calls_calloutcome` · 🟢 Implemented
The call-to-customer relationship and the agent's business outcome: [telephony-calls.md §6a](./telephony-calls.md#6a-calloutcome--calls_calloutcome---implemented-b036--t023).

## 8. Lead management requirements (B036)
| Requirement | Foundation today | Future |
|---|---|---|
| One identity from lead to repeat customer | Lifecycle on `crm.customer` (§3) | Purchase stages from order confirmation |
| Opportunities / enquiries separate from lifecycle | `leads_opportunity` | Closing (won/lost), pipeline views |
| Product interest | `interest_summary` (free text) | Product references once the catalogue contract exists |
| Lead source | `source_channel`; `crm.customer.source_system` + `source_reference` | Website and WhatsApp channels |
| Responsible employee | `owner_id` | Reassignment, supervisor views (B030) |
| Customer notes | Call outcome `note` (per call) | Customer-level notes (§10) |
| Follow-up requirements | `follow_up_due_at`, outcome `follow_up_required` | Follow-up tasks and reminders (B029) |
| Conversion history | `crm.lifecycle_transition` | Order-evidence references |
| Related calls and interactions | `calls_calloutcome.customer_id`, `leads_opportunity.origin_call_id` | WhatsApp conversations, recordings, AI (B028, B024, B026) |

## 9. Database operations
Contract 2.0.0 (`crm.contract_version()`), full reference in the [integration package](../integration/shared-crm/README.md): 19 `SECURITY DEFINER` operations (17 from `crm.0002`, plus `resolve_customer_by_phone` and `advance_lifecycle_stage` from `crm.0004`; `get_customer` is Engagement Center only since `crm.0004`), 3 caller helpers, 23 internal helpers, 5 trigger functions; all pin `search_path = pg_catalog, pg_temp`; EXECUTE revoked from PUBLIC.

## 10. Future entities (documented, not created)
| Entity | Purpose | Blocked on | Notes |
|---|---|---|---|
| ContactPreference / Consent | Channel opt-in/opt-out with source and time | B028, B029, B032, B016 | Append-only consent history. |
| CustomerNote | Customer-level private staff notes | B029, B030 | Engagement Center only; never granted to the website. |
| FollowUpTask | Staff follow-ups | B029 | [followups-notifications-reporting.md](./followups-notifications-reporting.md); FK → `crm.customer`, optionally → `leads_opportunity`. |
| Interaction links | WhatsApp conversations, recordings, transcripts, AI analyses | B028, B024, B026 | FKs from Engagement Center tables to `crm.customer`. |
| Order confirmation link | Order-system evidence that moves the lifecycle and wins opportunities | B027 (order contract unknown) | Sets `crm.lifecycle_evidence`; orders stay in the e-commerce system. |
| Merge history / number reassignment | Reviewed merges; moving a number to its new owner | Owner decision (duplicate review policy) | Re-parents children; adapts the immutability trigger. |
| Erasure log | Privacy erasure | B025, B016 | Anonymise in place. |
| ImportBatch / ImportRow | Historical staging (§11) | B027 sales-data ownership, owner approval | Engagement Center only. |

## 11. Historical paper records
> **2026-12-15 (B039/T027): implemented and executed** — 524 customers created from historical records (provenance `historical_import`), 555 historical sales; see [sales-history.md](./sales-history.md) §8a, §10.
>
> **2026-12-13 (B037/T024):** built as schema `sales_history` and the `import_sales_history` command — see [sales-history.md](./sales-history.md). Migrations not applied and nothing imported yet (blocked on an isolated test database). The design below is what was implemented; the staging tables are `sales_history.source_file` / `source_row` rather than `crm.import_*` (historical data stays outside the shared schema).

Paper rows contain: row number (not an ID), name, phone, address, order date, invoice number, shipping method, payment method, transfer/receipt reference, totals, shipping or commission, net amount, notes.

1. **Staging** (future `crm.import_batch`, `crm.import_row`): one batch per digitised source; raw transcription plus normalised values and validation messages. Batch + row = provenance, never a customer ID.
2. **Validation**: phone normalisation (local numbers need an explicit country decision per batch), name presence, address parts; failing rows stay in staging with reasons.
3. **Identity by phone (B036)**: rows with the same normalised number belong to one customer. Before commit, staff review each number group: conflicting identities (clearly different names or addresses for one number) are flagged and **never merged automatically**; the reviewer decides (one customer, or correct the row).
4. **Idempotency and provenance**: each approved group is resolved with `crm.resolve_customer_by_phone` (key `import:<batch>:<row>`, `p_source_reference => '<batch>:<row>'`, provenance `historical_import` once the import role path is approved), so re-runs never duplicate customers.
5. **Approval and reconciliation**: a batch commits only after review; counts (rows, created, reused, rejected) are reconciled and recorded.
6. **Sales fields** belong to the order/financial system of record (B027, open), imported there as already-settled history referencing the CRM `customer_id`. Lifecycle stages `customer`/`repeat_customer` follow from those confirmed orders through the future evidence path. Financial definitions (gross/net, commission) are not defined and must not be invented.

## 12. Future agent experience (documented; not built in this phase)
- **During a call**: the workspace calls `GET agent/calls/<id>/customer/` and shows either the identified customer (name, type, lifecycle stage, language) or "Unidentified caller". A number match is not proof of identity: no contact details, addresses, orders or payment data are shown on its strength, and staff verify the caller before discussing anything sensitive.
- **Clearly labelled business actions** (Arabic and English, BRAND.md §4a): Save as lead · Follow-up required · Customer wants to order · General enquiry · Not interested · Close without saving customer. Saving asks for the name only when the caller is unknown, plus product interest, follow-up time and a note.
- **Close without saving** records the outcome only; no customer is created; the call stays in history.
- **Future assisted order creation** hands the Customer ID to the order system (contract unknown, B027).
- **Keyboard shortcuts** may come later but must never capture keys while the dial pad, DTMF controls or any text field has focus.

## 13. Open questions
- Number reassignment and wrong-attribution correction workflow (owner decision).
- Linking policy for future external identities (website accounts are not used today).
- Retention, anonymisation and idempotency-key purge periods (B025); legal basis for real data (B016).
- Whether CRM edits also appear in the Engagement Center audit log (B015).
- Dedicated NOLOGIN owner role for CRM objects before production (T022 §8).
- Country handling for local (non-E.164) numbers at checkout and in imports.
