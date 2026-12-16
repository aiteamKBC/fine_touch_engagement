# T024 — Historical sales schema and import mechanism

| Field | Value |
|---|---|
| **ID** | T024 |
| **Created** | 2026-12-13 |
| **Last updated** | 2026-12-14 |
| **Status** | **Superseded** by B038 and T025 (2026-12-14). Parked in `backend/parked/historical_sales/`: migrations never applied, import never executed |
| **Approved by owner** | Yes (2026-12-13) for the additive structures, the import mechanism and, after the required tests, the import |
| **Supersedes / Superseded by** | — (implements the historical-import design of customers.md §11 / B036) |

> **2026-12-15:** this design was adopted and extended by [T027](./T027-central-crm-historical-import-and-synchronisation-architecture.md) (customer register layout, migration `sales_history.0002`) and the code was restored to `backend/apps/sales_history/`. This TDR stays Superseded; its ID is not reused.

## 1. Technical context
12 Excel workbooks (one sheet each, 565 rows). No Excel library is a project dependency. The CRM (T022/T023) provides phone-based identity and the lifecycle guard; no isolated test database exists (owner decision 2026-12-12).

## 2. Problem being addressed
Turn heterogeneous spreadsheets (two layouts, formulas, footers, swapped dates, numeric phones without leading zeros) into normalised historical sales linked to CRM customers, without data loss, duplicates or invention, repeatably and auditably.

## 3. Architectural constraints
T002/T003 (module boundaries), T006 (one migration history; schemas per bounded owner), T020 (short transactions, idempotency, unique constraints as final arbiter), T022/T023 (CRM writes only through controlled operations; no website access), no new dependency, synthetic data only in tests, no tests writing to the shared database.

## 4. Available alternatives
1. **openpyxl/pandas:** convenient but a new dependency (TDR + approval) — rejected; a ~200-line standard-library reader is enough (values, cached formula results, date styles).
2. **Import straight into sales without staging:** loses unresolved rows and provenance — rejected.
3. **Staging every row + digest-bound plan + per-customer transactions** — chosen.
4. **Separate order/invoice/payment/shipment tables:** the data has exactly one invoice, payment and shipment per row and no item quantities — a 1:1 split would add tables without information; rejected for now (columns grouped on `sale`; split later if multiple payments per sale appear).

## 5. Recommended solution
Option 3 with a single `sale` entity, schema `sales_history`, and two Engagement Center-only CRM operations.

## 6. Reasoning and trade-offs
Staging keeps every source row (exact cell texts) so nothing is silently dropped and every decision is auditable; the digest guarantees the executed plan equals the reviewed dry run; phone-group transactions keep CRM resolution, sales and lifecycle consistent. Trade-off: interpretations (§3 of sales-history.md) need owner confirmation; they are stored next to the original values so they can be revisited.

## 7. Approved technical decision
- **Schema `sales_history`** (migration `sales_history.0001`): `import_batch`, `source_file` (unique sha256), `source_row` (unique file/sheet/row; raw cells, parsed values, issues, resolution), `sale` (unique source row and content key; `origin = historical_import`; FK `crm.customer`), `reconciliation_line`. CHECK constraints on vocabularies, formats and corrected dates; DELETE/TRUNCATE refused by trigger on `sale` and `source_row`. PUBLIC access to the schema revoked; nothing granted. **[Built]**
- **CRM operations** (migration `crm.0005`, contract 2.1.0, Engagement Center only, SECURITY DEFINER, pinned search_path, EXECUTE revoked from PUBLIC): `crm.resolve_historical_customer(p_phone, p_full_name, p_customer_type, p_source_reference, …)` (B036 resolution with provenance `historical_import`, business customers allowed, never overwrites) and `crm.record_historical_purchase(p_customer_id, p_paid_purchases, p_evidence_reference, …)` (sets `crm.lifecycle_evidence` for one forward move to `customer`/`repeat_customer`; evidence must reference `sales_history:`). **[Built]**
- **Import** (`apps.sales_history`): `xlsx.py` (stdlib reader: DTD/entities refused, parts size-capped), `parsing.py`, `planning.py` (pure), `services.py` (`prepare`, `execute`), command `import_sales_history` (dry run default; execution needs the plan digest, a label, the confirmed database name, `verify_database_target` and applied migrations). **[Built]**
- **Rules:** EG phone policy only when chosen for the batch; date swap correction only with workbook-month evidence; money noise rounding only below 0.000001; currency empty unless stated; one sale per transaction row; review for invalid/missing phones, conflicting names, money without customer and stray text. **[Built]**

## 8. Security implications
Historical personal and financial data stays in an Engagement Center-only schema; no endpoint, no website grant. Terminal output, batch statistics and review files are aggregate or location-only. Source files and evidence stay in git-ignored `.local/`. The XML reader refuses DTDs and entities (entity-expansion attacks) and caps part sizes (zip bombs).

## 9. Performance implications
565 rows, 366 customer groups: one short transaction per group; bulk staging per file. Indexes on sale (customer, date), (date), invoice; source row (resolution), (dedup key).

## 10. Maintainability and scalability implications
Pure parser and planner are unit-tested with synthetic workbooks; layout detection is header- and formula-driven, so a new monthly layout is either recognised or reported. Later imports reuse the same command; unique keys make overlaps harmless.

## 11. Related BRDs
B037 (Approved), B036, B035, B027, B025, B016, B015, B031.

## 12. Related TDRs
T022, T023, T020, T006, T003, T002.

## 13. Impacted components
`backend/apps/sales_history/` (new), `backend/apps/crm/` (migration 0005, services, vocabulary, tests), `config/settings/base.py`, integration package (contract 2.1.0 note), Engineering/schema/sales-history.md (new), schema/INDEX.md, customers.md, database.md, ARCHITECTURE.md, SECURITY.md, API_CONTRACTS.md, BRD/TDR indexes.

## 14. Risks and limitations
- **Blocker:** database write behaviour (new CRM operations, staging, sales, lifecycle evidence, guards, idempotency) has not been executed anywhere; the owner requires it to be verified in an authorised isolated environment before the migrations are applied and the import runs. No such environment exists; creating a Neon branch needs separate approval.
- Interpretations awaiting confirmation (phone policy, payment checkbox, January status, deduction meaning, currency).
- 70 rows need staff review; no review screen exists.
- CRM customers created by an import cannot be deleted by a partial rollback (CRM delete guard); full rollback relies on Neon point-in-time restore.

## 15. Implementation and verification considerations
Built and verified 2026-12-13: offline tests (37 import tests, plus the CRM suite) pass; `makemigrations --check` clean; `migrate --plan` lists only `crm.0005` and `sales_history.0001`; `sqlmigrate` reviewed (5 tables in `sales_history`, 2 functions in `crm`; no DROP/DELETE/TRUNCATE/GRANT/role statement, no change to existing tables); dry run over the 12 workbooks reconciles to the workbooks' own SUM cells. Database snapshot unchanged (identical to the post-B036 snapshot). Source files unchanged (sha256).

## 16. Decision and revision history
| Date | Change | Previous decision | New decision / status | Reason |
|---|---|---|---|---|
| 2026-12-13 | Created and built | Historical import design only (customers.md §11) | `sales_history` schema, import mechanism, CRM 2.1.0 operations; execution blocked | Owner decision B037 |
| 2026-12-14 | Superseded | Built, not applied (blocked) | Superseded; parked outside the application and the migration graph | Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §3–§4 (B038). |
