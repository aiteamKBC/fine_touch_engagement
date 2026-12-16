# B039 — Central CRM database and historical customer and sales import

| Field | Value |
|---|---|
| **ID** | B039 |
| **Created** | 2026-12-15 |
| **Last updated** | 2026-12-15 |
| **Status** | **Approved** — historical import implemented, executed and verified 2026-12-15 (Phase 1 complete, see §14); target architecture direction recorded in §4a |
| **Priority** | P1 |
| **Approval basis** | Owner prompt "Fine Touch Engagement Center — Phase 1: Historical Data Import and Central CRM Database Foundation" (2026-12-15), and the owner's "Final Historical Data Source Confirmation" (same day): import into the existing Engagement Center Neon database, additive migrations, actual insertion of historical customers and sales authorised. |
| **Supersedes (in part)** | [B038](./B038-e-commerce-platform-as-customer-and-sales-system-of-record.md) §4–§5 for **historical** customers and sales only. Reinstates the scope of [B037](./B037-historical-customer-and-sales-records-migration.md) (which stays Superseded; its ID is not reused). |

## 1. Business context
B038 (2026-12-14) assigned historical customers and sales to the e-commerce team. The business decision changed: the Engagement Center database becomes the **central CRM database** and imports the historical Excel records itself.

## 2. Problem statement
Historical customers and sales exist only in spreadsheets. They cannot be searched, reported on or linked to calls and follow-ups.

## 3. Business objective
Make historical customers and sales available in our own database, with full provenance, as the foundation of a centralised operational and reporting CRM. Later phases add synchronised e-commerce and product-catalogue data.

## 4. Decision
1. The Engagement Center / central CRM database imports the historical customers and sales from the owner-supplied workbooks in `.local/historical-data/`. That folder is the authoritative source for this import.
2. Long-term architecture: three separate Neon PostgreSQL databases: the central CRM, the e-commerce database and the product-catalogue database. Centralising data does **not** by itself make the CRM the owner of every record: ownership per entity is decided in Phase 2 (§4a). The CRM keeps stable source identifiers, provenance and synchronisation boundaries.
3. Historical sales are owned by the CRM (source `historical_import`). Live website orders, payments, deliveries and products stay owned by their source systems and will be synchronised in later phases.
4. Only independently safe records are imported. Uncertain records stay in review with traceable reasons and are never silently discarded.
5. Implementing external synchronisation, writes to external systems, external triggers and CRM screens for this data are **not** part of this decision (direction: §4a).

## 4a. Target architecture direction (owner, 2026-12-15 — direction, not implementation)
1. **Consolidation.** The central CRM will consolidate historical data, e-commerce data and product-catalogue data.
2. **One business data model.** Historical and new customers and sales form a unified business data model, with unified search, filtering and reporting. Provenance (historical import, e-commerce, Engagement Center) stays visible on every record; it does not split the data into separate silos.
3. **Selective two-way synchronisation.** The architecture must support selective two-way synchronisation between the CRM and the external systems, particularly for customer creation and customer updates.
4. **Product administration stays in the source applications.** Products are administered only in the existing product-catalogue and e-commerce applications; the CRM reads and uses product data but does not become a product-administration tool.
5. **CRM-owned data stays read and write** in the CRM (historical sales, calls, leads, opportunities, notes, follow-ups, quality evaluations, lifecycle evidence).
6. **Decided in Phase 2, not now.** The exact synchronisation directions, permitted operations per entity, data ownership, conflict resolution and any database triggers will be determined in Phase 2, after a read-only investigation of all three databases. Nothing of this is implemented; Phase 2 needs separate owner authorisation.

## 5. Rules (owner prompt §6)
- Customer identity: one normalised Egyptian mobile number identifies one customer (B036). Egyptian numbers that lost their leading zero are restored (`EG` country policy); anything else is held.
- Never invented: customer identities, invoice numbers, dates, quantities, currencies, payment statuses or amounts. A missing amount stays empty, not zero. An unknown payment status is never treated as paid.
- Ambiguous identities (conflicting names for one number, several numbers in one record, missing or invalid numbers, names that are only channel tags) wait for staff review.
- Existing customers are reused unchanged; their profiles are never overwritten.
- Original source values are kept next to normalised values.

## 6. Out of scope
Writing to the e-commerce or product-catalogue databases; external triggers, event tables, replication or synchronisation services; bidirectional synchronisation; the CRM frontend; matching historical product text to catalogue products.

## 7. Owner-approved decision
Approved 2026-12-15 (owner prompt above). The `EG` phone policy and the payment-status reading of the monthly workbooks (ticked box = paid, unticked = not paid, text Paid / Not-Paid / Returns) are applied as documented interpretations. They remain open for owner confirmation (Engineering/schema/sales-history.md §13); the original cell values are stored, so a different reading can be re-applied.

## 8. Acceptance criteria
- Every source row is recorded with its outcome: imported, duplicate, review or excluded, with a reason.
- Imported money equals the source money minus held rows, per file and in total, with difference 0.
- Re-running the import for an unchanged manifest creates no duplicate customers or sales.
- No pre-existing record is modified or deleted.

## 9. Dependencies and related BRDs
B035, B036 (identity and lifecycle), B038 (revised), B037 (superseded scope reinstated), B027 (order system), B025 / B016 (retention, residency: open).

## 10. Related technical decisions
[T027](../TDR/T027-central-crm-historical-import-and-synchronisation-architecture.md) (implementation and future synchronisation design), T024 (superseded design reused), T022, T023, T025.

## 10a. Outstanding items (open after Phase 1)
| Item | Status | Where |
|---|---|---|
| Financial definitions: meaning of ledger column A (deduction: shipping borne by Fine Touch?), typed nets that differ from total − deduction (14 rows), negative nets on returns, January's "shipping or commission" flag | Applied as documented interpretations; **owner confirmation pending** | sales-history.md §3, §13 |
| Payment assumptions: ticked box = paid, unticked = not paid; January and the register = unknown (never paid); only paid sales with total > 0 count as purchases | Applied; **owner confirmation pending**; original cell values stored, so a different reading can be re-applied | sales-history.md §3, §7 |
| Currency: EGP assumed from context, not stated in any workbook; `currency` stored empty | **Owner confirmation pending** | sales-history.md §3 |
| Phone policy `EG` (restoring the lost leading 0) | Applied; **owner confirmation pending** | sales-history.md §3 |
| 179 held rows (invalid / missing / several phones, name conflicts, money without customer, missing names, stray text) | **Preserved** in `sales_history.source_row` (`needs_review`, original cells, delete and truncate guarded) for a future Super Admin review screen (not built); no other role has access | sales-history.md §11 |
| Recovery: Neon point-in-time restore | **Not verified** (no Neon console or API access); the reversal script is rehearsed and needs owner approval before use | sales-history.md §9 |
| Privacy: real personal and commercial data now in the CRM database | Retention period and legal basis **open** (B025, B016); access restricted (no grants, no endpoint); outputs aggregate-only; source files and review lists only in git-ignored `.local/`; one early terminal-only exposure of a few rows during inspection (no other copy) | B025, B016, T027 §8 |
| Database-backed tests (8 test files, tag `cloud`) | **BLOCKED**: no isolated test database (owner decision 2026-12-12); verification used rolled-back rehearsals and read-only checks instead | ENVIRONMENTS.md |

## 11. Risks
- Personal data of real customers is now stored in the CRM database. Retention and legal basis are still open (B025, B016).
- Interpretations still awaiting confirmation: phone policy, payment checkbox, January status, currency (EGP not stated in the source).

## 12. Impact on existing requirements
- **B038**: §4–§5 no longer apply to historical customers and sales; the rest of B038 (live orders, products and inventory owned by e-commerce; customer-directory boundary) stands.
- **B035/B036**: unchanged rules; the `crm` schema is the customer master of the central CRM for imported historical customers.

## 13. Decision and revision history
| Date | Change | Source |
|---|---|---|
| 2026-12-15 | Created and approved | Owner prompt "Phase 1: Historical Data Import and Central CRM Database Foundation"; "Final Historical Data Source Confirmation". |
| 2026-12-15 | Phase 1 closed; §4a target direction added (consolidation, unified data model, selective two-way synchronisation, products administered in source apps, details decided in Phase 2); §4.2 ownership wording aligned; §10a outstanding items | Owner prompt "Phase 1 — Final Closeout" (2026-12-15). Previous wording: each source system stays authoritative for its own records; synchronisation one-way only. |
| 2026-12-15 | Phase 2 read-only investigation completed; unified-CRM requirements continue in [B040](./B040-unified-central-crm-customers-sales-and-product-catalogue.md) (Draft) and the design in [T028](../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md) (Proposed) | No change to this BRD's decisions or to the imported records |

## 14. Implementation and verification status
Implemented 2026-12-15: `apps.sales_history` restored and extended (customer register layout), migrations `crm.0005`, `sales_history.0001`, `sales_history.0002` applied, import executed. Evidence and figures: [Engineering/schema/sales-history.md](../Engineering/schema/sales-history.md) §8a, §10. **Verified 2026-12-15:** 25/25 post-import checks (reconciliation difference 0, idempotent re-run, links, lifecycle, guards); pre-existing tables: 26 of 32 identical, the 4 previously empty CRM tables only gained rows, and in `django_migrations` / `django_content_type` the original rows are checksum-identical with only the 3 + 5 expected rows added. **Phase 1 is complete.** §4a is direction only (not implemented).
