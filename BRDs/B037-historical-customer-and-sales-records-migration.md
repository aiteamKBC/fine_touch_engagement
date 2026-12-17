# B037 — Historical customer and sales records: database and migration

| Field | Value |
|---|---|
| **ID** | B037 |
| **Created** | 2026-12-13 |
| **Last updated** | 2026-12-14 |
| **Status** | **Superseded** by [B038](./B038-e-commerce-platform-as-customer-and-sales-system-of-record.md) (2026-12-14). Parked in `backend/parked/historical_sales/`: the migrations were never applied and no record was imported |
| **Priority** | P1 |
| **Approval basis** | Owner prompt "Phase 4B — Historical Customer and Sales Database Implementation and Data Migration", 2026-12-13 (§13 authorisation; §12 and §14 make execution conditional on database tests in an authorised isolated environment) |

> **2026-12-15:** the scope of this BRD was reinstated by [B039](./B039-central-crm-database-and-historical-customer-and-sales-import.md), which governs the executed import. This BRD stays Superseded; its ID is not reused.

## 1. Business context
Fine Touch's sales before the e-commerce website are recorded in 12 monthly Excel workbooks (January–December 2026): customers, phones, addresses, invoices, payment and shipping details, totals, shipping deductions and nets.

## 2. Problem statement
Excel is the only record of these customers and sales; it cannot be linked to calls, leads, the website or reporting, and nothing protects it against duplicates, overwrites or loss.

## 3. Business objective
Move every meaningful historical record into the Fine Touch database, linked to the single CRM customer identity, without inventing data, with full provenance and reconciliation, so Excel stops being an operational source.

## 4. Open question requiring a decision
Where do historical sales live, how are they linked to customers, and how is the import made safe and repeatable?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Historical sales schema owned by the Engagement Center, linked to `crm.customer`, with staged provenance | One customer identity; complete audit trail; no competition with the website's live orders | Unified purchase history needs a later view over two sources |
| B. Import into a live order system | One order list | No order system or contract exists (B027); would create a competing platform |
| C. Keep Excel, link by reference only | No migration work | Excel stays operational; no integrity |

## 6. Agent recommendation
Option A, with dry run, digest-bound execution, staging of every row and review for anything ambiguous.

## 7. Reasoning
Historical sales are settled facts, not live orders; keeping them separate avoids side effects and ownership conflicts while giving customers one identity across history, calls and the website.

## 8. Final owner-approved decision
Approved 2026-12-13: additive historical sales and import structures in the existing Fine Touch Neon database; the import mechanism; and the import of the actual records **after successful preflight validation and required safety checks**, including database write tests in an authorised isolated environment. Not permitted: destructive changes, deleting or merging existing records, editing applied migrations, fabricated test records in the shared database, new Neon projects/branches/databases without separate approval.

Rules: customer identity stays in `crm` (B036: one customer per normalised phone number; resolve before create; never overwrite; no automatic merge); records without a valid phone or with conflicting names wait for review; nothing is invented (invoice numbers, dates, quantities, amounts, currency); historical records never trigger live workflows; source files stay outside Git and unmodified; outputs carry no personal data.

## 9. Acceptance criteria
- [x] Every workbook and worksheet inspected programmatically; structure, quality and reconciliation documented ([sales-history.md](../Engineering/schema/sales-history.md)).
- [x] Historical sales schema and import mechanism built: staging with provenance, dry run, digest-bound execution, idempotency, reconciliation, review states (`sales_history`, `crm.0005`).
- [x] Dry run over all 12 workbooks: 565 rows accounted for (395 to import, 70 for review, 100 excluded with reasons); totals reconcile with the workbooks' own SUM cells.
- [ ] Owner decisions: phone country policy, payment-status reading, January status, currency (sales-history.md §13).
- [ ] Isolated test database; CRM, outcome and import database tests pass; recovery rehearsed.
- [ ] Migrations `crm.0005`, `sales_history.0001` applied; import executed; post-import reconciliation and repeat-run verified.
- [ ] Review of the 70 held rows.

## 10. Dependencies and related BRDs
B035, B036 (identity, lifecycle), B027 (order system, Open), B025 and B016 (retention, legal basis for real personal data, Open), B015 (audit), B031 (reporting), B034.

## 11. Related technical decisions
[T024](../TDR/T024-historical-sales-schema-and-import.md), T022, T023, T020, T006, T003.

## 12. Impact on existing requirements
- Contract `crm.contract_version()` 2.1.0 once `crm.0005` is applied (two Engagement Center-only operations; the website contract is unchanged).
- B036 import design (customers.md §11) is implemented by this decision.
- Real personal data enters the database once executed: B016/B025 remain open (risk accepted by the owner's authorisation; to be closed before production).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-13 | Created and approved | Owner prompt "Phase 4B — Historical Customer and Sales Database Implementation and Data Migration". |
| 2026-12-13 | Built; execution blocked | Migrations generated and reviewed, not applied; dry run executed over the 12 workbooks; no database write. |
| 2026-12-14 | Superseded by B038 | Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §3–§4: historical customers and sales belong to the e-commerce platform. Code parked, not deleted. |

## 14. Implementation and verification status
Built 2026-12-13 (T024 §15). Offline tests pass. Database tests BLOCKED (no isolated test database). **Not executed**: the owner's precondition (write tests in an authorised isolated environment, recovery verification) cannot be met with the currently authorised resources; creating a Neon branch needs separate approval.
