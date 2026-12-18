# Schema — Historical sales records (schema `sales_history`) and their import

Scope: the digitised history of Fine Touch sales made before the e-commerce website, from the owner-supplied Excel workbooks, linked to the shared customer master, with full source provenance, reconciliation and a repeatable import.

Governing: [B039](../../BRDs/B039-central-crm-database-and-historical-customer-and-sales-import.md) (Approved 2026-12-15), [T027](../../TDR/T027-central-crm-historical-import-and-synchronisation-architecture.md) (Accepted 2026-12-15); history: [B037](../../BRDs/B037-historical-customer-and-sales-records-migration.md) and [T024](../../TDR/T024-historical-sales-schema-and-import.md) (Superseded, design reused), B036/T023 (identity, lifecycle), B035/T022 (shared CRM), B027 (order system, Open), B025/B016 (retention, legal basis, Open). Conventions: [database.md](../database.md).

Last updated: 2026-12-15 — **Implemented and executed (B039 / T027).**

> **Implemented and executed (2026-12-15, B039 / T027).** The owner made the Engagement Center database the central CRM and authorised the import (prompt "Phase 1: Historical Data Import and Central CRM Database Foundation" and "Final Historical Data Source Confirmation", 2026-12-15). The module was restored to `backend/apps/sales_history/`, extended with the customer-register layout (parser and plan version 2, migration `sales_history.0002`), rehearsed in full inside a rolled-back transaction, then applied (`crm.0005`, `sales_history.0001`, `sales_history.0002`) and executed on the Fine Touch Neon database. Results: §10; the run record: §8a. The two notes below are kept as history.

> **History: superseded and parked (2026-12-14), reinstated 2026-12-15 by B039.** The owner and the e-commerce team agreed that historical customers and sales belong to the e-commerce platform ([B038](../../BRDs/B038-e-commerce-platform-as-customer-and-sales-system-of-record.md)). B037 and T024 are **Superseded**. The code, the two unapplied migrations (`crm.0005`, `sales_history.0001`) and the analysis were moved to `backend/parked/historical_sales/`, outside the installed applications and the migration graph, so a routine `migrate` cannot apply them. Nothing was ever applied or imported, and no table described below exists. This document is kept as the record of the analysis; do not apply or execute anything it describes.

> **History: status on 2026-12-13.** Code, migrations (`crm.0005`, `sales_history.0001`), the import command and its dry run are **built and verified offline**. The migrations are **not applied** and **no historical record has been imported**: the owner made both conditional on database write tests in an authorised isolated environment, which does not exist (creating a Neon branch needs separate approval; tests may not write to the shared database). The dry run over all 12 workbooks has run (reads files only).

## 1. Ownership boundary
| Aspect | Rule |
|---|---|
| Owner | The Engagement Center (`apps.sales_history`, schema `sales_history`). |
| Nature | **Historical, already-settled records.** Not an order-management system: no stock, no shipments, no payment requests, no messages, no live workflow. The module imports no telephony, notification, messaging or task code (enforced by test). |
| Live orders | Stay authoritative in the e-commerce system (B027). Historical sales carry `origin = 'historical_import'` and live in their own schema, so a future unified purchase-history view can combine both without confusion. |
| Customer identity | Only in `crm.customer`. `sales_history.sale.customer_id → crm.customer` (PROTECT). `crm` never references `sales_history`. |
| Access | Engagement Center only. Nothing is granted to the website role (its proposed grants stay the 3 guest-checkout functions). No HTTP endpoint exposes historical data. |
| Personal data | Names, phones, addresses and free text in `source_row.raw_cells/parsed_values` and in the sale snapshots. Retention and legal basis pending B025/B016. |

## 2. Source data (13 workbooks: 12 monthly ledgers 2026-01 … 2026-12 and one customer register)
Authoritative folder: `.local/historical-data/` (git-ignored, read only, never modified). Discovery is recursive; temporary (`~$…`) and hidden files, non-`.xlsx` files and byte-identical duplicate copies (same SHA-256) are excluded with a reason. On 2026-12-15: 13 workbooks found, 0 excluded. The import batch stores the manifest (file name, SHA-256, size, sheets).

### 2.1 Monthly sales ledgers (12 workbooks)
One visible worksheet each (`SALES`, `sales` or `Sheet1`; no hidden sheets; one Excel table object in September). Header in row 1; data rows; then a footer of column totals and a per-payment-method summary block. 565 worksheet rows in total.

| Column (Arabic header) | Meaning | Notes |
|---|---|---|
| A (blank, "رسوم الشحن", "م.الشحن") | Shipping charge deducted | Proven by the workbooks' own formula `net = D − A` |
| B "الصافي" | Net | Formula `=D−A` in 314 imported rows; typed in 81 |
| C "حالة السداد" | Payment status | Checkbox (TRUE/FALSE) or text: Paid, Not-Paid, مرتجع / Returns (returned) |
| D "الاجمالي" | Total (gross) | |
| E "رقم البوليصه" | Waybill / tracking number | Kept as text (leading zeros and letters preserved) |
| F "طريقه الدفع" | Payment method | Cash, QNB, B.Misr, Orange, one other value |
| G "طريقه الشحن" | Shipping method | Private courier (شحن خاص), J&T, Jet Express, office pick-up, Easy Box, Amazon, special case |
| H "اسم العميل" | Customer name | Arabic and English, honorifics common |
| I "رقم الفاتوره" | Invoice number | 0–513, plus placeholders `**`/`***` |
| J "التاريخ" | Date | Excel dates; 30 typed as text `d/m/yyyy` |
| K "رقم التليفون" | Phone | Stored as numbers: the leading 0 is lost |
| L "العنوان" | Address | Free text, one line |
| M "ملاحظات/الاوردر" | Items / notes | Free-text product description; no quantities |
| N/O "Cost", "NO." | Cost (2 values in total), running number | |

**January layout differs:** A = net (typed), B = checkbox "شحن او عموله" (shipping or commission; TRUE in all 47 rows), C = total, D = "تفاصيل التحصيل أو رقم البوليصه" (collection details or waybill); **no payment-status column**.

### 2.2 Customer register by year (`_كشف_العملاء_حسب_السنة-v4.xlsx`, layout `customer_register`)
Six sheets: a general summary ("ملخص عام", layout `register_summary`, counts only, excluded) and one sheet per year: 2019 (216 data rows), 2020 (31), 2022 (11), 2023 (8) and "year unclear" (3). Title in row 1, header in row 2, a COUNTA footer. 292 worksheet rows, 269 customer rows.

| Column | Meaning | Rule |
|---|---|---|
| "م" Serial | Running number | Kept with the source row |
| "السنة" Year | Register year of the sheet | Checks the date (`date_outside_register_year`) |
| Customer name | Name, sometimes with channel tags (WhatsApp) or a reference number in brackets | Tags removed for matching and creation (`customer_name_tags_removed`); the original stays in the snapshot |
| Phone | One or several numbers, sometimes annotated | One valid number → imported; several numbers → review (`multiple_phone_numbers`): the customer's number cannot be chosen safely |
| Address | Free text | Snapshot |
| "التاريخ المضبوط" Date | Free text: ISO date, year, or descriptive | Date only when the text states it (`date_from_register_text`); otherwise empty (`date_unclear`); never guessed |
| "تفاصيل الأوردر / ملاحظات" Order details / notes | Free text | `items_description` (no quantities or prices derived) |
| "المرجع / الصفحة" Reference / page | Original ledger page | `source_page_reference` |

**No money, invoice, quantity or payment columns:** register sales are stored with amounts **NULL** (not zero), `payment_status = unknown`, `invoice_number = ''` (`no_financial_values_in_source`, `invoice_number_not_in_source`). They prove a past relationship, not a confirmed paid purchase, so they never move a customer beyond `lead`.

## 3. Interpretations (evidence and confirmation status)
| Topic | Rule applied | Evidence | Owner confirmation |
|---|---|---|---|
| Net and deduction | net = total − column A | The sheets' own formula `D{n}−A{n}` | Meaning of column A (shipping cost borne by Fine Touch?) to confirm |
| Payment checkbox | TRUE = paid, FALSE = not paid | Header "payment status"; later months use "Paid"/"Not-Paid" text | **Confirm** |
| January | Status unknown; checkbox kept as `shipping_or_commission_flag` | No status column | **Confirm** whether January sales were paid |
| Phone numbers | Country policy `EG`: `0?1[0125]XXXXXXXX` → `+201…`; anything else → review | 417 ten-digit numbers starting 10/11/12/15; Egyptian banks, couriers and addresses | **Confirm** policy `EG` (B036 requires a per-batch country decision) |
| Date swap | An Excel date outside the workbook's month whose day/month swap falls inside it is corrected (19 rows); the stored date is kept in `date_as_recorded` | Feb rows 2–19 stored as 2 Jan … 2 Dec in sheet order, followed by text dates 14/2…; same in January | Review the 19 corrections |
| Text dates | `d/m/yyyy`; the reading inside the workbook month wins; ambiguity → empty, never guessed | 30 text dates, all day ≥ 13 or matching the month | — |
| Money | Excel binary-double noise (< 0.000001) rounded to cents; finer values kept and flagged (none found) | Raw values such as `2349.4500000000007` | — |
| Currency | Not stated anywhere: `currency` left empty | Egyptian context only | **Confirm** EGP |
| Returns | Total 0 with the shipping deduction kept: negative net (e.g. −169.73) | 15 imported rows | — |
| Customer type | Names containing شركة/مؤسسة/مصنع/company → business customer | 11 customers | Review list |
| Orders vs invoices | One row = one invoiced sale; no separate orders, items or payments invented | One invoice number, payment and shipment per row; no quantities | — |
| Register rows | One row = one historical customer relationship, stored as a sale with layout `customer_register`, no money, unknown status | No financial columns in the workbook | Confirm whether the register should later be linked to ledger entries |
| Several phones in one cell | Held for review; never split into several customers or one chosen arbitrarily | 41 register rows | Staff review |

## 4. ERD (implemented; applied 2026-12-15)
```mermaid
erDiagram
  CRM_CUSTOMER ||--o{ SALE : "historical purchases"
  IMPORT_BATCH ||--o{ SOURCE_FILE : "first seen in"
  SOURCE_FILE ||--o{ SOURCE_ROW : "every worksheet row"
  SOURCE_ROW ||--o| SALE : "provenance (1:1)"
  SOURCE_ROW |o--o{ SOURCE_ROW : "duplicate_of"
  CRM_CUSTOMER |o--o{ SOURCE_ROW : "resolved customer"
  IMPORT_BATCH ||--o{ SALE : "imported by"
  IMPORT_BATCH ||--o{ RECONCILIATION_LINE : "totals"
  SOURCE_FILE |o--o{ RECONCILIATION_LINE : "per file"
  IMPORT_BATCH {
    uuid id PK
    varchar label
    varchar status "planned|running|completed|failed"
    varchar country_policy
    char plan_digest
    jsonb manifest "file names, hashes"
    jsonb statistics "aggregates only"
  }
  SOURCE_FILE {
    uuid id PK
    char sha256 UK
    varchar file_name
    smallint period_year
    smallint period_month
  }
  SOURCE_ROW {
    bigint id PK
    uuid source_file_id FK
    varchar sheet_name
    int row_number "UK with file, sheet"
    varchar row_kind
    jsonb raw_cells "exact cell texts"
    jsonb parsed_values
    jsonb issues
    char dedup_key
    varchar resolution "imported|duplicate|needs_review|excluded|pending"
    varchar resolution_reason
  }
  SALE {
    uuid id PK
    uuid customer_id FK "crm.customer"
    bigint source_row_id FK "UK"
    char dedup_key UK
    varchar invoice_number
    date sale_date
    date date_as_recorded
    numeric total_amount
    numeric deduction_amount
    numeric net_amount
    varchar payment_status
    varchar shipping_method_code
    varchar waybill_number
    varchar source_layout "standard|net_first|customer_register"
    varchar source_page_reference
    varchar linked_source_system "future e-commerce link"
    varchar linked_source_reference
  }
  RECONCILIATION_LINE {
    bigint id PK
    uuid batch_id FK
    uuid source_file_id FK
    varchar metric
    numeric source_value
    numeric imported_value
    numeric needs_review_value
    numeric difference
  }
```

## 5. Data dictionary
### 5.1 `sales_history.import_batch`
`id` uuid v7 · `label` · `status` (planned, running, completed, failed) · `country_policy` (none, EG) · `parser_version`, `plan_version` · `plan_digest` (sha256 of the reviewed plan) · `manifest` jsonb (file names, hashes, sizes) · `statistics` jsonb (aggregates only) · `actor_reference` · `error_code` · `created_at`, `started_at`, `finished_at`. CHECKs on status, policy, digest format.

### 5.2 `sales_history.source_file`
`id` · `sha256` (UNIQUE: a renamed copy is the same file) · `file_name` · `size_bytes` · `sheet_names` jsonb · `period_year`, `period_month` (from the file name) · `first_batch_id` · `created_at`.

### 5.3 `sales_history.source_row` — every worksheet row (staging and permanent provenance)
| Column | Notes |
|---|---|
| `source_file_id`, `sheet_name`, `row_number` | UNIQUE together (`hist_row_unique`): re-runs never duplicate rows |
| `layout`, `row_kind` | standard / net_first; header, transaction, blank_invoice_slot, amount_without_customer, text_fragment, summary, empty |
| `raw_cells` | column letter → `{kind, raw, formula}` exactly as stored in the file |
| `parsed_values`, `issues` | Parsed business values (strings for dates and amounts) and every issue found |
| `dedup_key` | sha256 of invoice, date, phone, name, total, net, items (file- and row-independent) |
| `resolution`, `resolution_reason` | imported · duplicate (with `duplicate_of_id`) · needs_review (reason) · excluded (reason) · pending |
| `customer_id` | Resolved CRM customer (required when imported) |
| `last_batch_id`, timestamps | |

DELETE and TRUNCATE refused by trigger (`source_row_no_delete`, `source_row_no_truncate`).

### 5.4 `sales_history.sale` — one historical invoiced sale
| Group | Columns |
|---|---|
| Identity and provenance | `id` uuid v7, `origin` = `historical_import`, `customer_id` → `crm.customer`, `source_row_id` (UNIQUE), `batch_id`, `dedup_key` (UNIQUE) |
| Invoice and dates | `invoice_number` (as shown, '' if none), `sale_date`, `date_as_recorded` (stored Excel date before a correction), `date_text` (typed text date), `date_interpretation` (CHECK: a corrected date must be explained) |
| Snapshots | `customer_name_snapshot`, `phone_original` (as stored), `phone_e164`, `address_snapshot`, `items_description` |
| Money (numeric 14,2) | `currency` ('' = not stated), `total_amount` (≥ 0), `deduction_amount` (≥ 0), `net_amount` (may be negative for returns), `net_entry` (formula / typed), `cost_amount` |
| Payment | `payment_method_original`, `payment_method_code`, `payment_status_original`, `payment_status` (paid, not_paid, returned, unknown), `collection_details` (January) |
| Shipment | `shipping_method_original`, `shipping_method_code`, `waybill_number`, `shipping_or_commission_flag` (January), `sequence_label` |
| Quality | `issues` jsonb (copied from the source row) |
| Layout and future links (migration 0002) | `source_layout` (CHECK: standard, net_first, customer_register), `source_page_reference`, `linked_source_system` + `linked_source_reference` (both or neither, `hist_sale_link_complete`; unique when set, `hist_sale_link_unique`) — reserved for matching a historical sale to an e-commerce order later (T027 §8), empty today |

Indexes: `(customer_id, sale_date)`, `(sale_date)`, `invoice_number` (partial). DELETE and TRUNCATE refused by trigger. Missing values stay NULL/empty: nothing is defaulted to zero or invented.

### 5.5 `sales_history.reconciliation_line`
Per batch and per file (and a batch total with `source_file_id` NULL), per metric (`total_amount`, `deduction_amount`, `net_amount`): `source_value`, `imported_value` (summed from the database), `needs_review_value`, `duplicate_value`, `difference`, `control_value`/`control_formula` (the workbook's own SUM cells), `explanation` (required when the difference is not zero).

## 6. Import architecture
```
.local/historical-data/*.xlsx  (git-ignored, never modified)
   │  apps/sales_history/xlsx.py      stdlib reader: exact decimals, cached formula values,
   │                                   date formats; DTD/entities refused; part size capped
   ▼
parsing.py   every row → SourceRecord (raw cells, layout, kind, parsed values, issues)
   ▼
planning.py  decision per row + customer groups by phone + name-conflict check +
             paid-purchase evidence + plan digest            (pure; no database)
   ▼
manage.py import_sales_history  --dry-run (default) | --execute --plan-digest … --label … --confirm-database …
   ▼
services.execute  batch → source files → staging (all rows, idempotent) →
                  per phone group, one transaction: crm.resolve_historical_customer →
                  sales (unique dedup key) → crm.record_historical_purchase → reconciliation
```
- **Identity:** `crm.resolve_historical_customer` (migration `crm.0005`, Engagement Center only) applies the B036 rule: the owner of the number is reused unchanged; otherwise a customer is created with provenance `historical_import` and `source_reference = sales_history:<file hash prefix>:<sheet>:<row>` of the earliest sale.
- **No arbitrary identities:** rows without a valid number, and number groups whose names are incompatible, wait in `source_row` (needs_review) and are never imported automatically.
- **Idempotency:** unique `(file, sheet, row)` staging; unique sale `dedup_key` and `source_row_id`; customers by phone. Re-running the same files imports nothing new; an overlapping or re-exported workbook only adds `duplicate` rows.
- **Transactions:** one short transaction per customer group; a business-rule refusal puts that group in review and the run continues; an unexpected error marks the batch `failed` (re-run completes it).
- **Progress:** printed every 50 customer groups; statistics stored on the batch (aggregates only).
- **No live side effects:** no signals, no `on_commit`, no messaging, telephony, notification or task imports (test-enforced).

## 7. Customer lifecycle integration
- Confirmed purchase = a sale with `payment_status = paid` and `total_amount > 0`. Returned, not paid, unknown status (all of January) and zero-value rows are not purchases.
- After a group's sales are stored, the number of the customer's confirmed paid historical sales is passed to `crm.record_historical_purchase` with the evidence reference `sales_history:batch:<id>:paid_sales:<n>`: 1 → `customer`, 2+ → `repeat_customer`. It is the only operation that sets `crm.lifecycle_evidence`, which the lifecycle guard requires for purchase stages; it moves forward only (an existing prospect becomes a customer; a customer is never downgraded), and the transition is recorded in `crm.lifecycle_transition` with reason `historical_purchase`.
- Executed 2026-12-15: 314 customers reached a purchase stage (296 `customer`, 18 `repeat_customer`); 210 stay `lead` (no confirmed paid sale: January-only customers and all register customers).

## 8. Runbook
**Dry run (safe; reads files only):**
```
cd backend
python manage.py import_sales_history --source ../.local/historical-data --country-policy EG \
       --check-existing --review-file ../.local/<folder>/review.csv
```
Prints the source manifest, excluded files, aggregates and the plan digest; `--check-existing` runs a read-only query; the review file lists row locations and reasons only.

**Execution (as performed on 2026-12-15):**
1. `verify_database_target` passes; `migrate --plan` lists only `crm.0005`, `sales_history.0001`, `sales_history.0002`.
2. Fingerprint (row count and content checksum) of every table in `public` and `crm`.
3. `FTEC_DATABASE_ACCESS=migration python manage.py migrate crm 0005_historical_import_operations`, then `... migrate sales_history 0002_register_layout_and_source_links`.
4. `python manage.py import_sales_history --source ../.local/historical-data --country-policy EG --execute --plan-digest <digest> --label <label> --confirm-database neondb`
5. Verification (§10): read-only checks, an idempotent re-run inside a rolled-back transaction, and the before/after fingerprint comparison.

### 8a. Execution record (2026-12-15)
| Item | Value |
|---|---|
| Target | Fine Touch Neon project, expected branch and endpoint (verified), database `neondb`, PostgreSQL 18.7 |
| Rehearsal | Full migrate → import → verify → re-run → recovery SQL → reverse migrations, inside one rolled-back transaction (3 runs; the import checks passed every time, the first two runs stopped in the rehearsal harness's recovery step), then a recovery-only rehearsal on one workbook: 7/7 checks passed |
| Migrations | `crm.0005_historical_import_operations`, `sales_history.0001_initial`, `sales_history.0002_register_layout_and_source_links` (additive; no other migration pending) |
| Batch | `01a2792b-d448-7363-bcd8-a0acbeb5df7b`, label `historical-import-2026-12-15`, status `completed`, plan digest `c63e6c13…ece120` |
| Result | 857 source rows staged; 555 sales; 524 customers created (0 reused: the CRM held no customer before); 0 duplicates; 0 groups sent to review during execution; 296 `customer` + 18 `repeat_customer` |
| Verification | 25/25 checks: reconciliation difference 0, links, lifecycle, guards, idempotent re-run (rolled back: 0 new customers or sales). Pre-existing tables: 26 of 32 identical; the 4 empty CRM tables only gained rows; `django_migrations` (+3) and `django_content_type` (+5 `sales_history`) original rows checksum-identical |
| Duration | About 11 minutes (≈ 115 ms per database round trip from the workstation; the import issues one round trip per row operation) |

## 9. Recovery and rollback
- **Neon point-in-time restore:** not verified in this task (no console or API access from the workstation). Do not rely on it until the owner confirms the project's restore window.
- **Rehearsed reversal script:** [reverse_historical_import.sql](../integration/historical-import/reverse_historical_import.sql) (owner approval required before use). In one transaction it removes all `sales_history` content and the CRM customers created by the import (`source_system = 'historical_import'`, `source_reference LIKE 'sales_history:%'`) with their contact points, lifecycle transitions, events and idempotency records; guard triggers are disabled only inside that transaction. It stops with a foreign-key error, changing nothing, if an imported customer has since been used by a call outcome or opportunity. Rehearsed 2026-12-15: every imported row removed, all 20 guard triggers re-enabled, every pre-existing table identical after rollback.
- **Schema removal (after the reversal only):** `migrate sales_history zero`, then `migrate crm 0004` (rehearsed: reverses cleanly).
- Before-import fingerprint and inventory: `.local/phase1-import/fp_before.json`, `db_inventory_before.json` (counts and checksums only).

## 10. Reconciliation (executed import, 2026-12-15)
| Workbook | Rows | Sale/customer rows | Imported | Review | Excluded | Total (source) | Total imported | Total in review |
|---|---|---|---|---|---|---|---|---|
| JAN | 50 | 47 | 40 | 7 | 3 | 469,635.00 | 349,765.00 | 119,870.00 |
| FEB | 69 | 41 | 37 | 5 | 27 | 490,307.00 | 440,147.00 | 50,160.00 |
| MAR | 45 | 43 | 37 | 6 | 2 | 328,895.00 | 280,895.00 | 48,000.00 |
| APR | 34 | 32 | 30 | 2 | 2 | 278,550.00 | 259,350.00 | 19,200.00 |
| MAY | 39 | 37 | 32 | 5 | 2 | 356,020.00 | 280,260.00 | 75,760.00 |
| JUN | 44 | 36 | 32 | 4 | 8 | 382,193.00 | 304,605.00 | 77,588.00 |
| JUL | 49 | 43 | 41 | 2 | 6 | 496,108.00 | 484,308.00 | 11,800.00 |
| AUG | 45 | 37 | 36 | 2 | 7 | 317,370.00 | 307,070.00 | 10,300.00 |
| SEP | 67 | 56 | 48 | 10 | 9 | 482,950.00 | 418,450.00 | 64,500.00 |
| OCT | 31 | 22 | 19 | 6 | 6 | 232,880.00 | 207,500.00 | 25,380.00 |
| NOV | 61 | 42 | 37 | 15 | 9 | 346,750.00 | 263,450.00 | 83,300.00 |
| DEC | 31 | 11 | 6 | 6 | 19 | 78,199.00 | 36,199.00 | 42,000.00 |
| Register (6 sheets) | 292 | 269 | 160 | 109 | 23 | — (no money) | — | — |
| **Total** | **857** | **716** | **555** | **179** | **123** | **4,259,857.00** | **3,631,999.00** | **627,858.00** |

Monthly ledger controls (the workbooks' own SUM cells) match as in the 2026-12-13 analysis. Deductions: 69,219.85 source = 63,648.59 imported + 5,571.26 in review. Net: 4,193,938.21 = 3,571,381.18 + 622,557.03. `sales_history.reconciliation_line`: difference 0 on every line. Register sales carry no amounts (NULL) and status `unknown`.

## 11. Data-quality findings (aggregates)
- Row kinds (857): 24 headers, 716 sale or customer rows, 17 money rows without customer, 24 unused pre-numbered invoice lines, 1 stray text row, 47 footer/summary rows, 28 empty rows.
- Review (179 rows), by reason: invalid phone 44, phone missing 40, several phone numbers in one cell 41, name conflict for one phone 30, money without customer 17, customer name missing 6, stray text 1. Monthly ledgers 70, register 109.
- Imported-set issues (kept on each sale): 16 date swaps corrected, 26 text dates, 142 register dates read from text, 18 register dates unclear (left empty), 200 unknown payment status (January and the register), 14 typed nets differing from total − deduction, 10 negative nets (returns), 2 missing totals, 24 names with channel tags removed for matching.
- Payment status of imported sales: paid 337, returned 15, not paid 3, unknown 200.
- Customers: 524 created (12 business); 0 already in the CRM; no customer appears in both the register and the monthly ledgers; 25 customers with several sales.

## 12. Future e-commerce integration
- A customer created from history is an ordinary CRM customer: the website's `resolve_customer_by_phone` returns the same Customer ID when that person orders online, without exposing any history.
- `sale.linked_source_system` / `linked_source_reference` are reserved for linking a historical sale to an e-commerce order; synchronisation is **design only**: [central-crm-synchronization.md](../integration/central-crm-synchronization.md) (T027).
- No historical financial data is granted to the website.

## 13. Open decisions
1. Owner confirmation of the interpretations in §3 (EG phone policy, payment checkbox meaning, January status, column A, currency EGP); the import used them as documented.
2. The 179 held rows: **preserved** in `sales_history.source_row` (resolution `needs_review`, reason, original cells; delete and truncate refused by trigger; no grants to other roles) for a future **Super Admin review** screen (not built). Row locations and reasons only: `.local/phase1-import/review_rows.csv`. Do not modify or delete them outside that approved workflow.
3. The 16 date corrections and the 12 business classifications.
4. Neon point-in-time restore window (not verified).
5. Privacy: retention period and legal basis for historical personal data (B025, B016); access stays restricted to the Engagement Center (no endpoint, no grants); reports aggregate-only; source files only in git-ignored `.local/`.
6. Database-backed tests (`apps/sales_history/tests/test_import_db.py` and the other `cloud`-tagged files) are **BLOCKED**: no isolated test database. The import was verified instead by rolled-back rehearsals and read-only checks (§8a).
7. Unified sales model and synchronisation: direction recorded (B039 §4a); design and decisions in Phase 2.

## 14. Corrections of historical sales (prepared 2026-12-18, NOT applied)
Owner prompt "Master Implementation, Remediation & Operational Readiness", 2026-12-18, section 7. Migrations `sales_history.0003_sale_correction` and `business.0004_correct_history_permission` are **prepared, not applied**; until they are, every correction is refused and no form is shown. API: [API_CONTRACTS §6.6](../API_CONTRACTS.md).

| Column of `sales_history.sale_correction` | Meaning |
|---|---|
| `id` (UUIDv7), `created_at` | identity and time |
| `correction_group` | the fields changed by one request share it |
| `sale_id` → `sales_history.sale` (PROTECT) | the corrected sale |
| `field` | one of the correctable fields (CHECK) |
| `previous_value`, `new_value` | text as stored; NULL = unknown, distinct from "" and from 0 |
| `reason` (required, CHECK non-empty), `evidence_reference` | why, and the supporting document |
| `actor_id` → `accounts_user` (PROTECT), `actor_reference` (CHECK non-empty), `request_id` | who and which request |

Rules:
- Correctable fields: `invoice_number`, `sale_date`, `currency`, `total_amount`, `deduction_amount`, `net_amount`, `payment_status`, `payment_method_code`, `collection_details`, `items_description`. Identity, provenance, original cells and the 179 held rows are never edited; customer details are corrected on the CRM customer.
- Append-only: trigger `sales_history.tg_correction_append_only` refuses UPDATE, DELETE and TRUNCATE. The value as imported is the first `previous_value` of each field.
- Validation: at most two decimals, finite, at most 999,999,999,999.99; total and deduction not negative; deduction not above total; a returned entry's net not positive, any other net not negative; currency three letters; date between 2000-01-01 and today; status and method from the vocabulary.
- A date change sets `date_interpretation = manual_correction`, which keeps the existing date-correction constraint satisfied and explained.
- Optimistic concurrency: the request carries the value seen for each changed field; a different stored value is a conflict and nothing is written.
- One transaction: the sale row, the correction rows and the audit event `business.historical_correction`; the customer's lifecycle is then re-evaluated by the existing rule.
- Nothing is corrected automatically, and nothing is re-imported.
