# Former Shopify store — one-time historical import

| Field | Value |
|---|---|
| **Created** | 2026-12-30 |
| **Governing** | [B049](../../BRDs/B049-shopify-commerce-integration.md) §4.9 (revision 2026-12-30), [T037](../../TDR/T037-shopify-commerce-integration-architecture.md) §7a; B039/B042 identity and purchase rules; B040 D11 (product links suggested, never auto-confirmed) |
| **Approval basis** | Owner prompt "former Kent Shopify store … safe, one-time historical import", 2026-12-30; owner prompt "Final Omnichannel, Shopify & Historical Data Release Readiness — B045–B049", 2026-12-30 (SH-14 approved, "Shopify – Historical" label, duplicate rule) |
| **Status** | **Prepared and validated locally (synthetic data, disposable database). Not run against any shared or production database.** Migrations `shopify.0004_history_import`, `shopify.0005_history_recognition` and `unified.0008_closed_shopify_store` prepared, not applied |

This document holds **aggregate figures only**. The raw exports (`.local/shopify_data/`), the review file and any per-record output stay in `.local/` (git-ignored) and are never committed.

## 1. What was decided

- The former Kent Shopify store has ceased trading. It gets **no live connection**. Its history is preserved through the B049 Shopify model, as a store with the new status **`closed`**. A closed store:
  - can never be activated, switched on or synchronised (`shopify_store_closed`);
  - shows "Closed (history only)" / "مغلق (السجل فقط)" on the stores screen, with no activation, switch or synchronisation controls.
- The CSV exports go through the same ingestion code as live Shopify data, into schema `src_shopify`. The unified views then present them, so Customer 360, sales, leads (abandoned checkouts), dashboards and the source/date filters show them with source **Shopify** and the store name.
- The execution makes the Shopify source visible in the source filters and the channel selector, labelled **"Shopify – Historical"** / "Shopify – السجل التاريخي" while the former store is the only Shopify store: a distinct, identifiable source, never folded into the generic "Historical sales" (B039 registers). The store itself is named the same by default (SH-15). When a future live store is activated, the source is renamed "Shopify" and the former store stays identifiable by its store name and in the store report. No store is activated, and no live switch or setting changes.
- **SH-14 (approved 2026-12-30):** eligible fulfilled orders of the former store count as **owner-approved historical sales** on a separate, audited basis (§4a). Only this closed store; future Shopify stores and every other channel keep their rules.
- B049 stays in place for future stores: live integration code, switches and settings are unchanged, and everything stays off.

## 2. File completeness (real exports, offline dry run, 2026-12-30)

All seven exports were present and recognised by their headers; no file was skipped.

| Export | Rows | Records |
|---|---|---|
| Orders | 210 | 169 orders, 210 lines; 2023-04-11 to 2026-12-28; all EGP |
| Transactions | 245 | sale 229, void 16 (cash on delivery 242, manual 3) |
| Customers | 220 | 92 with email, 135 with phone |
| Products | 1,334 image rows | 213 products (active 47, draft 162, unlisted 2, archived 2), 250 variants, 1,334 images |
| Inventory | 245 | 245 levels at one location, all matched to a variant (on hand 1,357, available 1,325) |
| Abandoned checkouts | 14 | 2026-10-02 to 2026-12-15, all linked to an exported customer |
| Discounts | 12 | all expired fixed-amount codes, 8 uses |

**Findings:**
- 4 orders have no transactions (reported, imported without payments).
- 9 of the 10 discount codes used on orders are not in the discounts export. They are kept on the order (`discount_codes`) only.
- 121 of the 210 order lines could not be matched to a product by name. They are kept with their name, quantity and price, without a product link.

## 3. Financial reconciliation of the files

| Measure | Amount (EGP) |
|---|---|
| Orders total | 1,154,996.68 |
| paid (112 orders) | 730,995.00 |
| pending (42) | 344,648.00 |
| voided (15) | 79,353.68 |
| Subtotal / discounts / shipping | 1,138,417.00 / 24,959.00 / 11,300.00 |
| Tax (included in prices) | 34,446.35 |
| Outstanding | 431,297.68 |
| Refunded | 0.00 |
| Successful sale transactions | 723,699.00 |

- **Paid orders reconcile:** 730,995.00 = 723,699.00 successful transactions + 7,296.00 still outstanding on paid orders.
- **Customer totals reconcile:** the customers export's "Total Spent" (1,068,347.00) = paid + pending − 7,296.00. Its "Total Orders" (169) equals the order count.
- Cancelled orders: 19 (15 voided, 4 paid). Fulfilment: fulfilled 116, partial 6, unfulfilled 47.

**Rules applied, unchanged:**
- No payment or delivery confirmation is invented.
- Cash-on-delivery and manual payments are **recorded, not verified**. Staff can verify them through the existing D-A action.
- The exports carry **no carrier delivery evidence**, and none is invented: fulfilled orders keep their fulfilment status, never "delivered". Under the B049 rule alone no imported order would be a confirmed sale; the owner-approved recognition (SH-14, §4a) is a separate basis on top of it.
- Lifecycle stages follow the existing B042 purchase rule: a recognised sale is a qualifying purchase, so its customer can move to Customer or Repeat Customer (forward only, through the existing lifecycle evaluation).

## 4. Overlap with existing data and duplicate prevention

**Offline evidence (2026-12-30, local copies only):**
- **Kent Fine Touch catalogue:** 213 of its 222 products carry Shopify provenance, and the on-hand total is identical (1,357). The import does not create a second catalogue: each former-store product is **suggested** (never confirmed, B040 D11) to the master product of the Kent Fine Touch listing with the same handle.
- **Kent Fine Touch customers and orders:** the local mirror evidence holds 3 customers and 8 orders from December 2026, not from Shopify. No order overlap is expected there.
- **B039 historical registers:** 19 customer phones from the Shopify exports appear in the registers. For orders of those customers:

| Evidence | Orders | Planned decision |
|---|---|---|
| Same amount, within 3 days | 8 (7 pending, 1 paid) | held for review as a **probable** duplicate (never linked on proximity alone) |
| Same amount within 31 days, or any amount within 7 days | 6 | held for review as a possible duplicate |
| Phone only, no matching sale | 5 | imported (the customer is linked, not duplicated) |

**Duplicate rules:**

| Kind | Rule |
|---|---|
| Customers | Through the existing B042 identity rules (`identity.after_changes`): one CRM customer per phone; conflicts and customers without a phone go to the identity review queue. The import never merges or edits CRM customers. |
| Orders | Matched against every non-Shopify sale of the same CRM customers (Cairo dates, gross, net, total and total-without-shipping amounts). **Only an identifier is proof:** an existing sale of the same customer that records this Shopify order number (its source reference) is the same sale, and the order is linked to it without a second record. Phone, amount and date proximity are never proof on their own (owner prompt 2026-12-30): the same amount within 3 days is held as a *probable* duplicate; several matches, a near match, or a match with a register row still under review are held as *possible* duplicates. Held orders are not imported, not counted and not recognised until a Super Admin decides. "Duplicate" keeps the Shopify association with the existing sale (the history record names the sale) without a second financial record; "import" writes the order then. Offline evidence: no register invoice number equals a Shopify order number (468 register invoices checked), so no automatic link is expected. |
| Payments | Imported only with their order: a linked or held order brings no payments. Records without a Shopify ID get a stable negative synthetic ID (never confused with a real Shopify ID) and no payment reference. |
| Products | One Shopify copy per handle. The master link is only suggested; when no Kent Fine Touch listing has the same handle, a proposed master product is created with suggested links. |
| Re-runs | Records whose content is unchanged are skipped; the same reviewed plan can be executed only once. |

**The real decisions depend on the central CRM database.** The files-only dry run cannot see existing customers, sales or catalogue links, so it plans every record as new. The figures above are offline estimates (§7).

## 4a. Owner-approved historical recognition (SH-14)

| Item | Rule |
|---|---|
| Eligible | An order of a **closed** Shopify store that is fulfilled, not cancelled, not refunded, partly refunded or voided, still present, and without a successful refund record. Held and linked orders are not in the store's copy, so they are never recognised. |
| Record | One row per order in `shopify_history_recognition` (basis `shopify_historical_recognition`, owner approval reference, operator, amount at recognition). Unique while active; never deleted (trigger); voiding needs a reason. |
| Effect | The order is a **confirmed sale** in the financial facts (`financial_class = confirmed`, `is_historical_recognition`), so it counts in dashboards, financial reports, purchase history, the Shopify report, source and date filters, and the B042 lifecycle (Customer / Repeat Customer). The sales screens label it "Confirmed sale (approved historical)" / "بيع مؤكد (تاريخي معتمد)". |
| Unchanged | The order's own status (`is_confirmed_sale` stays false: no delivery is invented), its payments (cash on delivery stays recorded, not verified; collections and receivables follow the payment records), and every rule of future Shopify stores and other channels. |
| Steps | `--recognise` previews read-only (eligible orders, figures without and with the recognition); `--recognise --apply --approval` records it and re-evaluates the lifecycle of the customers concerned; it is idempotent. `--void-recognition --reason --approval` withdraws it (stages are never downgraded automatically, B042). A batch reversal voids the recognition of the orders it removes. |

**Projected impact on the real exports (offline, files only; the database comparison is still pending):**

| Measure | Orders | Amount (EGP) |
|---|---|---|
| Fulfilled orders | 116 | |
| — cancelled although fulfilled (excluded) | 6 | |
| **Eligible for recognition** | **110** | **743,097.00** |
| — paid in Shopify (recorded, not verified: cash on delivery) | 102 | 680,699.00 |
| — payment pending (shown as receivables, not collected) | 8 | 62,398.00 |
| — of a customer also in the B039 registers (may be held as duplicates) | 5 | 54,600.00 |
| **Projected range** | **105–110** | **688,497.00–743,097.00** |

About 86 distinct buyers are concerned, 4 of them with two or more eligible orders (Repeat Customer candidates before counting their other purchases). The exact figures come from `--recognise` (preview) after the production comparison and the execution.

## 5. Historical and operational data stay separate

- **Products:** hidden, not purchasable, no current price and no stock in the unified catalogue (`not_tracked`). The original status, prices and inventory stay in the store's own copy only (`src_shopify`).
- **Discounts:** a separate history table (`src_shopify.discount`); no discount setting of the CRM or a website is touched.
- **Abandoned checkouts:** imported as historical lead evidence. No automatic follow-up; a Super Admin may create one manually (B049 decision).

## 6. Safeguards of the importer (`manage.py import_shopify_history`)

| Safeguard | Behaviour |
|---|---|
| Source location | The exports must sit inside `.local/`. |
| Dry run first | Without `--execute`, nothing is written. `--check-database` compares read-only (read-only transaction) and prints the **plan digest**. |
| Exact plan | `--execute --plan-digest <digest>` re-plans inside the transaction and refuses if the files or the database changed (`shopify_history_plan_mismatch`). |
| Approval | `--approval` (owner approval reference) and `--actor` are required and recorded. |
| Database name | `--confirm-database <name>` must equal the configured database. |
| Closed store only | Import into a store that is not closed is refused. |
| All or nothing | One transaction under an advisory lock. |
| Reconciliation | Record counts, order total, unified sales and payments are compared with the plan after writing. Any difference rolls everything back (`shopify_history_reconciliation_failed`). |
| Once only | The executed digest cannot run again (`shopify_history_already_imported`). |
| Audit | `shopify.history_imported`, `shopify.history_record_resolved`, `shopify.history_reverted`. |
| Kept forever | The batch and record tables refuse deletes (database triggers). |
| Review | `--resolve <record> --as import|duplicate` (Super Admin decision on a held order). An import is reconciled again and audited. |
| Recovery | `--revert <batch>` removes what the batch created from every view, without deleting anything: rows are tombstoned, pending product suggestions withdrawn, proposed masters retired. CRM customers created by the identity rules are kept. |
| Re-check | `--reconcile <batch>` repeats the reconciliation at any time. |
| Recognition (SH-14) | `--recognise` (read-only preview) / `--recognise --apply --approval` / `--void-recognition --reason --approval`; closed stores only (`shopify_recognition_store_not_closed`), audited (`shopify.history_recognised`, `shopify.history_recognition_voided`). |

## 7. Pending production comparison

**Not done; needs separate owner approval.** The owner prompt forbade any production access, even read-only. Until the database-checked dry run runs against the central CRM database, these remain **unknown**:
- how many of the 220 customers already exist (and how many go to identity review);
- how many of the 169 orders are linked (identifier) or held (probable or possible duplicates);
- how many fulfilled orders the recognition covers and its exact amounts (projection in §4a);
- how many products match a Kent Fine Touch listing by handle;
- the plan digest that the execution must repeat.

## 8. Proposed procedure (each step needs the owner's approval)

1. Approve and apply the five B049 migrations plus `shopify.0004`, `shopify.0005` and `unified.0008` through the guarded migration procedure ([ENVIRONMENTS §4](../ENVIRONMENTS.md)). Every Shopify switch stays off.
2. On the server, with the exports copied into the deployment's `.local/shopify_data/`, run the read-only comparison (SH-11):
   `manage.py import_shopify_history --source .local/shopify_data --check-database --confirm-database <db> --review-file .local/shopify_history_review.json`
3. Owner reviews the aggregate output and the review file, and approves the plan digest (SH-12).
4. Execute:
   `manage.py import_shopify_history --source .local/shopify_data --execute --plan-digest <digest> --approval "<owner approval reference>" --actor "<operator>" --confirm-database <db>`
   The command prints the reconciliation; anything other than `reconciliation_ok: true` has already been rolled back.
5. A Super Admin works through the held orders (`--resolve`, SH-13), and through the identity review queue in the CRM.
6. Recognition (SH-14): `manage.py import_shopify_history --recognise --confirm-database <db>` (preview), then `--recognise --apply --approval "SH-14 owner decision 2026-12-30" --actor "<operator>" --confirm-database <db>`. Repeat after held orders are imported (idempotent).
7. Spot checks in the application: Customer 360 of a few linked customers, the sales list with source **Shopify – Historical**, the dashboard, and abandoned checkouts.
8. If anything is wrong: `--void-recognition` and/or `--revert <batch> --approval "<reference>"` (owner approval), then fix and repeat from step 2.
9. Delete the exports from the server after acceptance (B025).

## 9. Validation (2026-12-30)

Disposable isolated database, synthetic data only; the real exports were parsed offline and never loaded into any database. Details: [shopify-validation-report.md §10](shopify-validation-report.md).
