# T022 — Shared CRM schema and database integration contract

| Field | Value |
|---|---|
| **ID** | T022 |
| **Created** | 2026-12-13 |
| **Last updated** | 2026-12-13 |
| **Status** | **Implemented** (database foundation; contract 1.0.0, revised to **2.0.0** by [T023](./T023-guest-checkout-resolution-customer-lifecycle-and-call-outcomes.md)) · e-commerce role and grants **Proposed** |
| **Approved by owner** | Yes (2026-12-13) for the architecture (B035) and the additive `crm` migrations; **No** for the external role and its privileges (§8) |
| **Supersedes / Superseded by** | — (scoped exceptions to T003/database.md §4 and to the "schema `public` only" convention of T006/database.md §5, see §7) |

## 1. Technical context
B035 makes the Engagement Center the owner of the single customer master, stored in schema `crm` of the existing Fine Touch Neon database (PostgreSQL 18.7) and used directly by the e-commerce backend. Until now every table lived in `public`, only Django connected to the database (database.md §4), and the only role is the owner role `neondb_owner` (database.md §27).

## 2. Problem being addressed
Two applications written by different teams must create and change the same customers without duplicates, with identical validation, safe retries and concurrency, an audit trail, and without the website being able to read anything else in the database.

## 3. Architectural constraints
Modular monolith and one Django migration history (T002, T006); layered access (T003); transactional rules (T020: short transactions, idempotency, unique constraints as final arbiter, no session state with transaction pooling); no new dependency or extension; synthetic data only; no role creation without owner approval.

## 4. Available alternatives
1. **Direct table grants** to the website (SELECT/INSERT/UPDATE): simplest, but the website could bypass normalisation, duplicate checks and audit, and could read or export the whole directory.
2. **Views + INSTEAD OF triggers**: hides tables but complex, and still lets the website enumerate customers.
3. **Controlled SQL operations (SECURITY DEFINER functions), no table privileges** (chosen): one implementation of every rule, used by both applications; least privilege; versioned contract.
4. **HTTP API** owned by the Engagement Center: good decoupling, but the server is not deployed (B016/B017) and the owner chose database connectivity.

## 5. Recommended solution
Option 3. The Engagement Center calls the same operations through `apps.crm.services`; its own directory screens may read the tables directly (Engagement Center only).

## 6. Reasoning and trade-offs
- Rules live once, in PostgreSQL, and are therefore identical for Django and for the website's technology (unknown to us).
- The website receives EXECUTE on 18 functions and nothing else: no table, view, sequence or schema-creation privilege.
- Trade-offs: business logic in PL/pgSQL (reviewed in migrations, tested offline for structure; behaviour tests need a database); SECURITY DEFINER functions run as the owner, so they must pin `search_path` and validate the caller.

## 7. Approved technical decision
**Schema and ownership**
- Schema `crm`, created and changed **only** by Django migrations of app `apps.crm` (label `crm`), applied through the guarded procedure (ENVIRONMENTS.md §4). The Engagement Center owns schema, migrations and contract. **[Implemented]**
- Django models use schema-qualified tables (`db_table = 'crm"."<name>'`); the database `search_path` is unchanged (`"$user", public`). **[Implemented]**
- Scoped exception to database.md §4 ("no DB access outside Django"): the **e-commerce backend** may connect, but only to execute the approved `crm` operations. All other integrations still use APIs or events. **[Approved B035]**
- Scoped exception to database.md §14: reviewed `RunSQL` in `crm` migrations may create the schema, PL/pgSQL functions and triggers (not only grants). **[Implemented]**
- Identifiers stay UUIDv7: Python `uuid.uuid7` for ORM instances, plus `DEFAULT uuidv7()` (PostgreSQL 18 built-in, no extension) so rows created by the SQL operations get the same kind of ID. **[Implemented]**

**Entities (implemented):** `customer`, `contact_point` (phone and e-mail), `address`, `external_reference`, `idempotency_record`, `customer_event` (append-only audit). Future entities (consent and preferences, notes, follow-ups, interactions, import staging, merge history) are documented in Engineering/schema/customers.md and not created.

**Integrity mechanisms (implemented):**
- CHECK constraints: vocabularies, E.164 and e-mail formats, trimmed text, name required by customer type, merge/archive/removal consistency, verification pairs.
- Partial UNIQUE: one active entry per (customer, kind, value); one primary phone and one primary e-mail per customer; one default address; one active link per external identity; one idempotency key per source system.
- ~~No global uniqueness on phone or e-mail (shared contacts allowed; B035 rule 1).~~ **Revised 2026-12-13 (T023/B036):** an active normalised phone number is globally unique (`crm_contact_phone_unique`); e-mail stays shareable.
- Triggers: `updated_at`/`version` maintenance; immutable `id`, `created_at`, `source_system` and parent `customer_id`; audit row per change naming the changed fields (never their values) with the DB login (`session_user`) and the caller's context; hard DELETE refused on all customer tables; audit history append-only.
- Concurrency: parent-first row locks (`SELECT … FOR UPDATE` on the customer); transaction-scoped advisory lock per external identity; unique indexes as final arbiter; idempotency keys claimed with `INSERT … ON CONFLICT DO NOTHING`; optimistic `version` on profile updates. Only transaction-scoped state is used (safe with Neon transaction pooling).

**Operations (contract 1.0.0, `crm.contract_version()`):** reads `get_customer`, `find_customer_by_external_reference`, `match_customers_by_contact` (candidate IDs only, at most 20); writes `register_customer` (idempotent), `update_customer` (optimistic), `add_contact_point`, `remove_contact_point`, `set_primary_contact_point`, `verify_contact_point`, `add_address` (optional idempotency key, duplicate-address prevention), `update_address`, `remove_address`, `set_default_address`, `link_external_reference`, `unlink_external_reference`; Engagement Center only `archive_customer`, `restore_customer`; helpers `normalize_phone`, `normalize_email`. Errors use SQLSTATE `CRM01`–`CRM07`.

**Security of the operations:** `SECURITY DEFINER` with `SET search_path = pg_catalog, pg_temp`; every object schema-qualified; no dynamic SQL; EXECUTE revoked from PUBLIC on every `crm` function; caller recognised by `session_user` (schema owner → Engagement Center; member of `crm_ecommerce` → e-commerce, whose writes are always recorded with source `ecommerce` and who may not use `agent_confirmed` verification or other systems' external identities; anyone else → `CRM07`).

**Versioning policy:** semantic version in `crm.contract_version()`. Additive changes (new optional parameters with defaults, new functions, new vocabulary values, new JSON keys) are minor versions; callers must use named-argument notation and ignore unknown JSON keys. Removing or renaming anything is a major version with a parallel period agreed with the website team.

## 8. Security implications
- Proposed (not applied): NOLOGIN group role `crm_ecommerce` with `USAGE` on schema `crm` and EXECUTE on ~~18 functions~~ **3 functions** (`contract_version`, `normalize_phone`, `resolve_customer_by_phone`; narrowed 2026-12-13 by T023); LOGIN role `ftec_ecommerce_app` inheriting it (SET FALSE), connection limit 10, statement/lock/idle timeouts, password set out of band. Exact SQL: [proposed-ecommerce-role.sql](../Engineering/integration/shared-crm/proposed-ecommerce-role.sql). **Requires owner approval.**
- Inspected 2026-12-13 (read-only): PUBLIC has `CONNECT` and `TEMPORARY` on the database and `USAGE` on schema `public`; no table grants exist; default privileges only for `cloud_admin` objects. A new role could therefore see object **names** in `public` but no data. Optional hardening (revoke PUBLIC `TEMPORARY` and `USAGE` on `public`) changes existing permissions and is listed separately for approval.
- Residual risk: the definer is `neondb_owner` (CREATEROLE/CREATEDB, BYPASSRLS). Before production, move CRM object ownership to a dedicated NOLOGIN owner role with no other privileges (needs owner approval).

## 9. Performance implications
Lookups are index-backed (`contact_point (kind, value)` partial, `external_reference` unique, primary keys). The staff directory uses keyset pagination by UUIDv7. No partitioning or trigram search (pg_trgm would need a TDR).

## 10. Maintainability and scalability implications
One migration history; contract tests (offline) keep the role SQL, vocabularies and function signatures consistent. Business logic in PL/pgSQL must be changed only by new migrations (never edited once applied).

## 11. Related BRDs
B035 (Approved), B027 (Open: orders and other systems), B015, B016, B025, B028, B029, B031, B034.

## 12. Related TDRs
T002, T003 (scoped exception), T005, T006 (schema convention extended), T014, T015, T020.

## 13. Impacted components
`backend/apps/crm/` (new), `config/settings/base.py` (INSTALLED_APPS), Engineering/database.md, schema/customers.md, schema/INDEX.md, SECURITY.md, ARCHITECTURE.md, integration package.

## 14. Risks and limitations
- The SQL operations' write paths have **not been executed** anywhere (no isolated test database; writing tests on the shared database are forbidden). Their validation paths were exercised read-only. They must be tested on an isolated database before the website connects.
- Website-side identity verification (OTP) is trusted as reported by the website.
- Erasure (privacy) and merge workflows are not implemented; deletes are refused by trigger until an approved procedure exists (B025).

## 15. Implementation and verification considerations
Implemented 2026-12-13: migrations `crm.0001_initial` and `crm.0002_integrity_and_operations` applied to the Fine Touch Neon database (procedure and evidence: database.md §28, `.local/phase4a/`). Verified read-only: 6 tables in `crm`, 0 in `public`; 43 functions, 17 SECURITY DEFINER, all with pinned `search_path`; 13 triggers; no function executable by PUBLIC; no role created; all existing tables unchanged (row counts and MD5). Offline tests: 35 CRM tests pass. Database tests (`apps/crm/tests/test_crm_db.py`, tag `cloud`): **BLOCKED**.

## 16. Decision and revision history
| Date | Change | Previous decision | New decision / status | Reason |
|---|---|---|---|---|
| 2026-12-13 | Created and accepted for the architecture; foundation implemented | Customer module proposal in `public` (schema/customers.md, B027 Open) | Shared schema `crm`, controlled SQL operations, contract 1.0.0; e-commerce role Proposed | Owner decision B035 ("Phase 4A — Shared CRM Database Foundation") |
| 2026-12-13 | Revised by T023 | Shared phone numbers; contract 1.0.0; website EXECUTE on 18 functions | One customer per active phone number; `resolve_customer_by_phone`, commercial lifecycle; `get_customer` Engagement Center only; contract 2.0.0; website EXECUTE on 3 functions (proposed) | Owner decision B036 (guest checkout) |
