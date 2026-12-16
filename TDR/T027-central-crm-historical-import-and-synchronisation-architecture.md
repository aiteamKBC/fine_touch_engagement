# T027 — Central CRM: historical import and future synchronisation architecture

| Field | Value |
|---|---|
| **ID** | T027 |
| **Created** | 2026-12-15 |
| **Last updated** | 2026-12-15 |
| **Status** | **Accepted** (historical import implemented and verified; synchronisation: **direction only**, details decided in Phase 2) |
| **Approval basis** | Owner prompt "Phase 1: Historical Data Import and Central CRM Database Foundation" (2026-12-15) §7–§15 |
| **Related BRDs** | [B039](../BRDs/B039-central-crm-database-and-historical-customer-and-sales-import.md), B038 (revised), B037 (superseded), B035, B036, B027 |
| **Reuses** | [T024](./T024-historical-sales-schema-and-import.md) (Superseded; its design is adopted here with the changes in §7.2) |

## 1. Technical context
The Excel import designed in T024 (schema `sales_history`, CRM extension `crm.0005`) was parked unapplied on 2026-12-14 (B038). B039 restores it into the existing Engagement Center Neon database, which becomes the central CRM, and adds a new source workbook with a different layout.

## 2. Problem being addressed
Import 13 workbooks with two layout families into the live database safely, without competing customer masters, and leave room for later e-commerce and catalogue synchronisation without rebuilding.

## 3. Architectural constraints
Modular monolith; no new dependencies (stdlib .xlsx reader); additive migrations only; customer identity only in `crm.customer`; the `crm` schema accepts writes only through its SQL operations; no external database is touched.

## 4. Alternatives considered
| Option | Verdict |
|---|---|
| A. Restore `sales_history` + `crm.0005`, extend for the new layout | **Chosen**: reviewed design, provenance and reconciliation already built and tested offline |
| B. Put historical sales into a new generic "orders" schema shaped like the future e-commerce model | Rejected: the e-commerce schema has not been inspected; designing it now would be speculative (owner §7) |
| C. Import customers only, keep sales in files | Rejected: loses the reporting objective |

## 5. Recommended solution
Option A, with the changes in §7.2.

## 6. Reasoning and trade-offs
The historical schema is separate from future synchronised data, so a later e-commerce order never overwrites history. Overlap is handled by explicit links (§7.3), not by merging tables.

## 7. Approved technical decision
### 7.1 Restored as designed in T024
Schema `sales_history` (`import_batch`, `source_file`, `source_row`, `sale`, `reconciliation_line`); every worksheet row stored with its exact cell texts; content fingerprint (`dedup_key`, unique on `sale`) against duplicate sales; customers resolved only through `crm.resolve_historical_customer` (phone-based, never overwrites) and lifecycle through `crm.record_historical_purchase` (paid sales only, forward only); delete guards on `sale` and `source_row`; plan digest required to execute.

### 7.2 Changes (2026-12-15)
- **Customer register layout** (`customer_register`): yearly sheets (2019–2023) with name, phone text, address, corrected date, order description and paper reference; no money columns. Amounts stay NULL, payment status `unknown`, invoice empty.
- **Phone text with several numbers** → review (`multiple_phone_numbers`); bracketed annotations are removed before normalising (original kept).
- **Names**: channel tags ("واتس" = WhatsApp) and bracketed reference numbers are ignored when names are compared and when a customer is named; the recorded text is kept in the sale snapshot and source row.
- **Discovery**: recursive under the source folder; lock/hidden files, non-.xlsx files and byte-identical copies are excluded and listed.
- **Sale**: `source_layout`, `source_page_reference`, `date_text` widened to 100; `linked_source_system` + `linked_source_reference` (unique when set) for future cross-source links.
- Parser version 2, plan version 2 (a new digest is required; old digests are refused).

### 7.3 Future compatibility (implemented hooks only)
- **Identity**: `crm.customer.id` (UUID) is the stable internal ID; external IDs go to the existing `crm.external_reference` (per source system). Phone resolution is shared by all sources.
- **No double counting**: when a historical sale later arrives from e-commerce, the sync links it through `sale.linked_source_system/reference`; reports count a linked pair once. Invoice numbers are never treated as globally unique.
- **Products**: historical `items_description` is free text and is never auto-matched to catalogue products.

### 7.4 Recovery
Additive schema; the CRM was empty before the import. The reversal SQL (`Engineering/integration/historical-import/reverse_historical_import.sql`) removes exactly the imported rows; then `migrate sales_history zero` and `migrate crm 0004`. Both were rehearsed on the live database inside a rolled-back transaction. A Neon point-in-time restore was not verifiable from this workstation (no Neon console or API access).

### 7.5 Future synchronisation (direction only — nothing built)
Owner direction (2026-12-15, B039 §4a): the CRM consolidates historical, e-commerce and catalogue data into **one business data model** with unified search, filtering and reporting; synchronisation is **selective two-way** (notably customer creation and updates); products stay administered in their source applications; CRM-owned data stays read and write. The exact directions, permitted operations per entity, ownership, conflict resolution and triggers are **Phase 2 decisions**, after a read-only investigation of the three databases.

Technical consequences for Phase 2 (constraints, not decisions):
- **Unified model:** historical sales (`sales_history.sale`) and synchronised orders must be reachable through one customer identity (`crm.customer`) and one sales reporting model (e.g. a unified sales view or table with a `source_system` column); the linked-pair rule in §7.3 prevents double counting.
- **Two-way without loops:** every change carries its origin (`source_system`) and a version; an inbound change is never echoed back, and an outbound change is never re-applied when it returns.
- **Outbound writes** (e.g. creating a customer in the e-commerce system) go through an owner-approved interface of the target system (API or agreed function), behind a port/adapter (T003), never as ad-hoc cross-database writes.
- **Capture options to evaluate:** transactional outbox (triggers in the same transaction), logical replication, or the source application's API/events; chosen per database in Phase 2.
See [Engineering/integration/central-crm-synchronization.md](../Engineering/integration/central-crm-synchronization.md) (candidate design, revised 2026-12-15).

## 8. Security implications
Real personal and commercial data is now in the CRM database: schema `sales_history` has no grants to other roles; terminal output and reports are aggregate-only; source files and review lists stay in git-ignored `.local/`. Retention and legal basis remain open (B025, B016).

## 9. Performance implications
About 900 source rows; import is network-bound (one short transaction per customer).

## 10. Maintainability and scalability
Layouts are detected from headers; a new layout is a parser addition plus a new parser version.

## 11. Related BRDs
B039, B038, B037, B036, B035, B027, B025, B016.

## 12. Related TDRs
T024 (superseded, reused), T022 (CRM contract → 2.1.0), T023, T025, T006.

## 13. Impacted components
`apps.sales_history`, `apps.crm` (migration 0005, two service wrappers, contract 2.1.0), settings `INSTALLED_APPS`.

## 14. Risks and limitations
Interpretations awaiting owner confirmation (sales-history.md §13, B039 §10a). The 179 held rows are preserved for a future Super Admin review screen (not built). Neon point-in-time restore not verified. Database-backed tests BLOCKED (no isolated test database).

## 15. Implementation and verification considerations
Offline tests (parser, planner, register, discovery, migrations); full rehearsal in a rolled-back transaction on the live database; actual execution with plan digest; post-import verification and rolled-back re-run for idempotency.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-15 | Created and accepted (owner prompt "Phase 1: Historical Data Import and Central CRM Database Foundation") | Accepted |
| 2026-12-15 | §7.5 revised: selective two-way synchronisation direction, unified data model, products administered in source apps; directions, operations, ownership, conflicts and triggers deferred to Phase 2. Previous decision: one-way (source → CRM) outbox design. Import verified (B039 §14) | Accepted (Owner prompt "Phase 1 — Final Closeout" (2026-12-15)) |
| 2026-12-15 | Phase 2 investigation: the §7.5 direction is refined by [T028](./T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md) (Proposed); the placeholder synchronisation design was rewritten from the actual database structures | Accepted (unchanged) | Accepted; synchronisation design proposed in T028 | Owner prompt "Phase 2 — Central CRM Database Investigation, Unified Data Model & Master ERD" |
