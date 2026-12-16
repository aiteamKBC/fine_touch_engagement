# T023 — Guest-checkout resolution, customer lifecycle and call outcomes

| Field | Value |
|---|---|
| **ID** | T023 |
| **Created** | 2026-12-13 |
| **Last updated** | 2026-12-13 |
| **Status** | **Implemented** (database and backend foundation, shared CRM contract 2.0.0) · website role **Proposed** |
| **Approved by owner** | Yes (2026-12-13) for the additive migrations listed in §7 (owner authorisation §12 of the prompt); **No** for the external role |
| **Supersedes / Superseded by** | Revises [T022](./T022-shared-crm-schema-and-database-integration-contract.md) §7 "no global uniqueness on phone" and its operation list (contract 1.0.0 → 2.0.0) |

## 1. Technical context
T022 implemented the shared `crm` schema with shared phone numbers and account-based website linking. B036 changes the identity rule for guest checkout and adds lead management and call outcomes. Existing call lifecycle (T021) and presence must not change.

## 2. Problem being addressed
Resolve-or-create by phone must be atomic and duplicate-proof under concurrent checkouts, without disclosing or overwriting profiles; potential customers and their enquiries must be recorded without new identities; agents must classify calls without touching the call lifecycle.

## 3. Architectural constraints
T002/T003 (modules talk through services/selectors), T006 (one migration history), T020 (short transactions, unique constraints as final arbiter, transaction-scoped state only), T022 (controlled SECURITY DEFINER operations, no table grants), no new dependencies, synthetic data only, no backfill, previously applied migrations never edited.

## 4. Available alternatives
1. Lookup then insert without locking: races create duplicates (rejected).
2. `INSERT … ON CONFLICT` on the phone index alone: the customer row must be created first, so a conflict leaves an orphan customer (rejected).
3. **Transaction-scoped advisory lock per normalised number, then lookup, then create; partial UNIQUE index as final arbiter** (chosen).
For leads: (a) a lead table separate from customers (two identities: rejected); (b) **lifecycle stage on the customer + separate opportunity table** (chosen).
For outcomes: (a) new columns on `calls_call` (touches the lifecycle model: rejected); (b) **separate one-per-call table** (chosen).

## 5. Recommended solution
As chosen in §4.

## 6. Reasoning and trade-offs
- One resolution operation serves the website and lead capture, so neither can create a duplicate.
- Lifecycle on the shared customer keeps one identity; opportunities and outcomes are Engagement Center private data in `public`, out of the website's reach.
- Trade-off: a shared household or office number becomes one customer (accepted by the owner); a reassigned number needs staff correction (remove from the old customer, then resolve).

## 7. Approved technical decision
**Shared CRM (schema `crm`) — contract 2.0.0 [Implemented]**
- `crm_contact_phone_unique`: partial UNIQUE (`value`) WHERE `kind = 'phone' AND status = 'active'` (migration `crm.0003`). E-mail stays shareable (uniqueness per customer).
- `crm.resolve_customer_by_phone(p_phone, p_full_name = '', p_preferred_language = '', p_idempotency_key = NULL, p_source_reference = '', p_actor_reference = '', p_request_id = '') RETURNS TABLE (customer_id uuid, created boolean)` (migration `crm.0004`): normalises; optional idempotency key (a retry returns the original `created`); `pg_advisory_xact_lock` per normalised number; returns the owner (following a reviewed merge to the survivor; archived customers keep their ID) without any change; otherwise requires `p_full_name`, creates an individual customer (stage `lead`, provenance = caller) with the number as unverified primary phone. Returns no profile data.
- `crm._add_contact` replaced: phone numbers are locked and checked across customers; a number owned by another customer raises `CRM06 phone_belongs_to_another_customer` (owner ID only in DETAIL, and only for the Engagement Center). `register_customer` and `add_contact_point` inherit this.
- Lifecycle: `customer.lifecycle_stage` (`lead`, `prospect`, `customer`, `repeat_customer`; default `lead`) and `lifecycle_changed_at`; trigger `customer_lifecycle_guard` (forward only; purchase stages need transaction setting `crm.lifecycle_evidence`, which no operation sets yet); trigger `customer_lifecycle_history` writes `crm.lifecycle_transition` (append-only, values + reason + provenance). `crm.advance_lifecycle_stage` (Engagement Center only) allows `prospect` today; purchase stages raise `CRM07 order_confirmation_required`; an equal or earlier stage is a no-op.
- `crm.get_customer` replaced: adds the lifecycle and refuses the website (`CRM07`). `crm.contract_version()` = `2.0.0`.
- Website grants (proposed): `contract_version()`, `normalize_phone(text)`, `resolve_customer_by_phone(...)` only.

**Engagement Center (schema `public`) [Implemented]**
- `leads_opportunity` (app `apps.leads`): customer, kind (`product_interest`, `order_request`, `enquiry`), status (`open`; `won`/`lost` reserved, `won` only from a future order confirmation), source channel, free-text interest (no invented product IDs), responsible employee, creator, origin call (unique), requested follow-up time.
- `calls_calloutcome` (app `apps.calls`): one per call; outcome, customer (nullable), `customer_created`, note, recorder, time; CHECKs tie outcomes to customer presence. Rules in `apps/calls/dispositions.py`; use case `calls.services.record_call_outcome` (one transaction: call row lock → CRM resolution → lifecycle step → opportunity → outcome). The call row and its events are never changed. No backfill of existing calls.
- API (agent, `calls.handle_calls`, own calls only; another agent's call is 404): `GET agent/calls/<id>/customer/` (identification: name, type, stage, status, language only), `GET|POST agent/calls/<id>/outcome/`.

**Lock order:** call row → (CRM) customer row → phone advisory lock. Resolution itself takes only the phone lock before creating; no path takes the phone lock before a customer or call lock, so no cycle.

## 8. Security implications
- The website can only resolve IDs by phone; it cannot read profiles (also refused inside `get_customer`), match contacts, change data, see leads, outcomes, calls or employees. Existence is observable through `created`: the website backend must not show it to visitors (integration package §15).
- Caller identification shows minimal context; phone match ≠ identity.
- Residual risks of T022 remain (definer is `neondb_owner`; dedicated owner role recommended before production).

## 9. Performance implications
Resolution: one advisory lock + one index lookup on `crm_contact_phone_unique`. Caller identification: the same index. Opportunities indexed by customer and by owner (open only).

## 10. Maintainability and scalability implications
Rules for outcomes are pure functions; SQL changes only through new migrations (`crm.0004` replaces three functions with CREATE OR REPLACE; its reverse restores the `crm.0002` definitions).

## 11. Related BRDs
B036 (Approved), B035 (rule 1 revised), B027 (Open), B029, B028, B022, B025, B016, B031.

## 12. Related TDRs
T022 (revised), T021 (unchanged), T020, T003, T002, T006.

## 13. Impacted components
`backend/apps/crm/` (models, vocabulary, services, selectors, migrations 0003–0004, tests), `backend/apps/leads/` (new), `backend/apps/calls/` (dispositions, CallOutcome, services, selectors, API, migration 0003, tests), `config/settings/base.py`, integration package and proposed role SQL, schema docs, database.md, API_CONTRACTS.md, SECURITY.md, ARCHITECTURE.md, AGENTS.md §7.

## 14. Risks and limitations
- Write paths of `resolve_customer_by_phone`, `advance_lifecycle_stage`, the replaced `_add_contact`, the lifecycle triggers and `record_call_outcome` have **not been executed** against a database (no isolated test database). Their validation paths were exercised read-only.
- Resolution relies on READ COMMITTED (each statement sees the lock winner's commit); callers must not wrap it in REPEATABLE READ or SERIALIZABLE.
- Number reassignment and wrong attribution need a staff correction workflow (future).
- Purchase stages cannot be reached until the order integration exists.

## 15. Implementation and verification considerations
Implemented 2026-12-13: `crm.0003_identity_and_lifecycle`, `crm.0004_guest_checkout_and_lifecycle_operations`, `calls.0003_calloutcome`, `leads.0001_initial` applied to the Fine Touch Neon database through the guarded procedure (evidence `.local/phase4b/`). Pre-check: 0 shared active phone numbers (0 rows). Verified read-only: 7 tables in `crm`; 50 functions, 19 SECURITY DEFINER, all pinned; 16 triggers; no PUBLIC execute; no roles; no grants on new tables; all pre-existing tables unchanged (row counts and MD5). Offline tests pass; database tests BLOCKED.

## 16. Decision and revision history
| Date | Change | Previous decision | New decision / status | Reason |
|---|---|---|---|---|
| 2026-12-13 | Created, approved and implemented | T022: shared phone numbers; account linking; 18 website functions | One customer per phone number; guest-checkout resolution; lifecycle; opportunities; call outcomes; 3 website functions | Owner decision B036 |
