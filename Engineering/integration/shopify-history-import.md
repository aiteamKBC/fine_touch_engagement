# Former Shopify store — one-time historical import

| Field | Value |
|---|---|
| **Created** | 2026-12-30 |
| **Governing** | [B049](../../BRDs/B049-shopify-commerce-integration.md) §4.9 (revision 2026-12-30), [T037](../../TDR/T037-shopify-commerce-integration-architecture.md) §7a; B039/B042 identity and purchase rules; B040 D11 (product links suggested, never auto-confirmed) |
| **Approval basis** | Owner prompt "former Kent Shopify store … safe, one-time historical import", 2026-12-30; owner prompt "Final Omnichannel, Shopify & Historical Data Release Readiness — B045–B049", 2026-12-30 (SH-14 approved, "Shopify – Historical" label, duplicate rule) |
| **Status** | **Executed in production on 2027-01-01** (SH-11 comparison, SH-12 import, SH-14 recognition; owner approvals 2027-01-01; §11). Before that: **not run against the production database.** Migrations `shopify.0004_history_import`, `shopify.0005_history_recognition` and `unified.0008_closed_shopify_store` **applied to the central CRM database on 2026-12-30** (the store copy there is still empty). The real exports were imported into an **isolated local database** on 2027-01-01 to validate the importer and the historical dashboard (§10). |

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
- Cash-on-delivery and manual payments are **recorded, not verified**. Super Admins can verify them through the existing D-A action (manual payments under SH-16, 2027-01-01, on their own basis; never classed as cash on delivery).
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

1. Migrations: done (applied 2026-12-30). Deploy the release containing the historical dashboard and the Digital Channels navigation (§10; no migration). Every Shopify switch stays off.
2. On the server, with the exports copied into the deployment's `.local/shopify_data/`, run the read-only comparison (SH-11):
   `manage.py import_shopify_history --source .local/shopify_data --check-database --confirm-database <db> --review-file .local/shopify_history_review.json`
3. Owner reviews the aggregate output and the review file, and approves the plan digest (SH-12).
4. Execute:
   `manage.py import_shopify_history --source .local/shopify_data --execute --plan-digest <digest> --approval "<owner approval reference>" --actor "<operator>" --confirm-database <db>`
   The command prints the reconciliation; anything other than `reconciliation_ok: true` has already been rolled back.
5. A Super Admin works through the held orders (`--resolve`, SH-13), and through the identity review queue in the CRM.
6. Recognition (SH-14): `manage.py import_shopify_history --recognise --confirm-database <db>` (preview), then `--recognise --apply --approval "SH-14 owner decision 2026-12-30" --actor "<operator>" --confirm-database <db>`. Repeat after held orders are imported (idempotent).
7. Spot checks in the application: **Digital channels → Shopify — Historical data** (overview figures equal to the recognition and reconciliation output; every tab), Customer 360 of a few linked customers, the sales list with source **Shopify – Historical**, the main dashboard, and abandoned checkouts.
8. If anything is wrong: `--void-recognition` and/or `--revert <batch> --approval "<reference>"` (owner approval), then fix and repeat from step 2.
9. Delete the exports from the server after acceptance (B025).

## 9. Validation (2026-12-30)

Disposable isolated database, synthetic data only; the real exports were parsed offline and never loaded into any database. Details: [shopify-validation-report.md §10](shopify-validation-report.md).

## 10. Local import of the real exports and the historical dashboard (2027-01-01)

Owner prompt "Complete Digital Channels and Shopify Historical Data Implementation", 2027-01-01: import the **real** exports into an isolated local database with the existing importer and show them through the CRM. Nothing was sent to production; the exports and all per-record output stay in `.local/`.

**Environment:** disposable PostgreSQL container on `127.0.0.1` only, separate volume, own database and role; settings that never read the workstation `.env` and refuse outbound connections; every integration switch off. It starts empty: **no CRM, website or register data**, so it cannot show the overlap with production (§7).

**Procedure actually run** (same commands as §8, against the isolated database): migrations (all applied) → `--check-database` dry run → `--execute` with the plan digest → `--recognise` preview → `--recognise --apply` → repeat runs.

| Check | Result |
|---|---|
| Dry run | All 7 files recognised; every count identical to §2 and the totals identical to §3 (169 orders, EGP 1,154,996.68) |
| Execute | One batch, `reconciliation_ok: true`; store copy, unified sales (169, EGP 1,154,996.68) and unified payments (229 records) equal to the files |
| Identity (B042 rules) | 133 CRM customers created; 110 Shopify accounts without a phone number and 2 with conflicting evidence sent to identity review; no duplicates |
| Orders linked or held | 0 and 0 (no existing sales locally; production will differ) |
| Products | 213 imported; 0 linked to the catalogue (no Kent Fine Touch catalogue locally; links stay suggestions, D11) |
| Recognition (SH-14) | 110 orders, EGP 743,097.00 (collected 680,699.00, receivable 62,398.00), 78 buyers; lifecycle: 75 to Customer, 3 to Repeat customer. Second run: 0 new |
| Repeat execution | Refused (`shopify_history_already_imported`); a new dry run shows every record unchanged |

The figures equal the offline projection (§4a) at its upper bound: locally nothing is held as a possible duplicate. In production, held orders are excluded until a Super Admin resolves them, so the recognised count and value may be lower.

**Historical dashboard** (Digital channels → Shopify — Historical data, `shopify.view_reports`, read-only API §13.4 of [API_CONTRACTS](../API_CONTRACTS.md)). Tabs: overview, orders (with detail and links to the CRM sale and customer), customers, products, payments, abandoned checkouts and discounts. It reads the store copy and the shared financial facts, so its figures equal the main dashboard's. It shows only closed stores, works with every live switch off, and shows no connection, approval or configuration controls; store administration stays under System administration. Local figures for the whole period: 169 orders (EGP 1,154,996.68), 110 recognised sales (EGP 743,097.00), 19 cancelled, 8 orders with a receivable of EGP 62,398.00, collected EGP 723,699.00 (includes 4 cancelled orders that were paid), discounts EGP 24,959.00 on 31 orders, 14 abandoned checkouts, 12 discounts (9 used codes not in the export).

No migration was needed for the dashboard or the navigation.

## 11. Production execution (2027-01-01)

Owner approvals 2027-01-01: SH-11 (read-only comparison), then SH-12 (plan digest `e031e62fe27ba72b27efb195c21b1f3535fe1da3b67a1fe1f642871965f1f832`) and the SH-14 recognition. Run from the workstation against the central CRM database (`neondb`) with the deployed importer (identical to production `8c06652`); no migration, no deployment, every Shopify switch off.

| Step | Result |
|---|---|
| SH-11 comparison (read-only transaction) | 155 orders to import (EGP 1,012,946.68); 14 held as possible (6) or probable (8) duplicates of imported register sales (EGP 142,050.00); 0 linked by order number; 19 customers with a CRM phone number; 200 products with a Kent Fine Touch handle |
| Backup | `pg_dump` 18.7, custom format, direct endpoint: `.local/backups/pre-shopify-history-20270101T101410Z.dump` (git-ignored; production personal data), SHA-256 `c00e1ce4…397e5`. Verified: archive readable (1,709 catalogue entries), 170 of 170 tables, 17,516 rows equal to the live database |
| Plan re-check | Digest unchanged |
| Execute | Batch `01a2d0c0-66a5-7105-8426-6c5d12b07e68`, `reconciliation_ok: true`: 220 customers, 213 products, 250 variants, 1,334 images, 245 inventory levels, 155 orders, 192 lines, 229 transactions, 114 fulfilments, 14 abandoned checkouts, 12 discounts; unified sales 155 (EGP 1,012,946.68), unified payments 213 (EGP 1,436,140.68) |
| Identity (B042) | 19 existing customers linked (1 with a different name), 114 created, 112 sent to identity review (110 without phone, 2 conflicting); CRM customers 529 → 643 |
| Products | 200 suggestions (6 to an existing master product, 194 to a new one), 13 without a single handle match; none confirmed |
| Recognition (SH-14) | Preview = approved figures; applied: 108 sales, EGP 719,097.00 (collected 656,699.00, receivable 62,398.00), 76 buyers |
| Lifecycle | The workstation has the lifecycle switch off, so the recognition only evaluated the stages. The same evaluation was then applied with production's setting, limited to the 76 recognised buyers: 72 to Customer, 3 to Repeat customer, 1 unchanged; re-evaluation shows nothing pending. Forward only, no payment state changed |
| Figures after | Shopify: 108 confirmed (approved historical), 28 open (EGP 207,200.00), 19 cancelled (EGP 86,649.68); source shown as "Shopify – Historical"; store `closed`, webhooks and synchronisation off |

**Open for a Super Admin:** the 14 held orders (`--resolve`, SH-13), 112 identity reviews, 200 product suggestions. Nothing was resolved automatically. Rollback, if ever needed: `--void-recognition` and `--revert 01a2d0c0-…` (owner approval), or restore the backup above.

## 12. Historical payment acceptance (SH-17, decided 2027-01-01) — guarded production plan

**Decision:** option (b) ([B049 §4.9 item 4c](../../BRDs/B049-shopify-commerce-integration.md), [T037 §7a item 11](../../TDR/T037-shopify-commerce-integration-architecture.md)). Successful payments recorded in the former store's exports are accepted on the separate, audited basis `shopify_history_payment_acceptance`; never gateway- or staff-verified. **Implemented locally, not committed or deployed. Migration `shopify.0006` applied in production on 2027-01-01 (§12a); no payment accepted yet.**

**Effect:** only the evidence basis and the verification queue change. Confirmed sales, net amounts, collected amounts, receivables, purchases and lifecycle stages stay exactly as they are, because a successful Shopify payment was already counted as collected. Original records are untouched.

**Eligible:** successful sale or capture, amount > 0, not a test, not gateway-verified, order present, not cancelled, `paid` or `partially_paid`, no successful refund, not held (unresolved) or linked to an existing sale, no active staff verification. Everything else is excluded and listed by reason in the preview.

**Expected impact.** Local, isolated preview database holding the same real exports (read-only preview, 2027-01-01): **108 payments on 108 orders, EGP 723,699.00**, all EGP; verification queue of the store 108 → 0; confirmed sales (110, EGP 743,097.00), collected (EGP 680,699.00) and receivables (EGP 62,398.00) unchanged before and after. The production figures may differ (held orders, production-only state) and are read by step 3 below; the owner approves **the digest printed by the production preview**, not the local one.

**Procedure (each step needs the owner's approval):**
1. Deploy the release that contains SH-17 (code reads the table only once it exists; before that nothing changes).
2. Fresh verified backup (as in §11), then apply `shopify.0006_history_payment_acceptance` through the guarded migration procedure (ENVIRONMENTS.md §4). It creates an empty table; figures unchanged.
3. Read-only preview (read-only transaction): `manage.py import_shopify_history --accept-payments --confirm-database <name>`. Prints the payments to accept, amount, currencies, exclusions by reason, the figures now and after, and the plan digest. Check: amounts, collections and receivables identical before and after; queue drop = accepted count.
4. Owner approves the count, amount and digest.
5. Apply: `manage.py import_shopify_history --accept-payments --apply --plan-digest <digest> --approval "<reference>" --confirm-database <name>`. One transaction under the store lock; refused if the eligible set changed; audited (`shopify.history_payments_accepted`).
6. Reconcile: re-run step 3 (`to_accept` 0, `already_accepted` = approved count); check the dashboard "Recorded payments to verify" and the Online stores queue, and that totals equal the pre-run figures.

**Recovery:** `manage.py import_shopify_history --void-acceptance --reason "<text>" --approval "<reference>" --confirm-database <name>` withdraws every active acceptance (rows kept, audited); the payments return to "Not verified" and the queue. No database restore needed. Reversing the migration is possible only while no acceptance row exists.

**Tests (isolated database, synthetic exports):** `apps.shopify.tests.test_history_acceptance_db` 8/8 — eligibility and exclusions (pending, test, gateway-verified, refunded, cancelled, held, linked, trading store), digest guard and idempotency, unique and no-delete guards, unchanged totals and imported records, queue and basis, void, staff verification precedence, transaction flags.

### 12a. Production record (2027-01-01)

Owner prompt of 2027-01-01 approving `shopify.0006_history_payment_acceptance` and `crm.0012_platform_display_names` for production. The owner approved applying the migrations **before** deploying the code (step 1 deferred): safe because the deployed release `8c06652` never reads the new table, the table starts empty, and `crm.0012` changes three display labels only.

- **Target:** `verify_database_target` matched the pinned Neon project, branch and endpoint (PostgreSQL 18.7). `migrate --plan` listed exactly `crm.0012_platform_display_names` and `shopify.0006_history_payment_acceptance`.
- **Backup:** `.local/backups/pre-sh17-platform-names-20270101T155616Z.dump` (2,455,437 bytes, sha256 `91d3c593424c10d5d4cfe39eecf0574f45b9c5d2d311660362aa1380ada51276`, git-ignored). Verified with `pg_restore --list` (1,709 entries) and a data read-back: all 170 live tables present; the only count difference was `sync.run` (+2, live website synchronisation during the dump).
- **Applied** through the guarded procedure (ENVIRONMENTS.md §4): `crm.0012` then `shopify.0006`, both OK; `migrate --check` clean.
- **Unchanged (read-only fingerprints before and after):** the figures computed with both the deployed `8c06652` rules and the new rules are identical: confirmed sales 491 (EGP 4,319,075.52), collected EGP 4,291,657.52, receivables EGP 86,918.00, payments to verify 108 (EGP 718,699.00), per source and per payment basis. Row contents of customers, external references, identity reviews, status map, staff verifications, historical settlements, recognitions, history records, stores, Shopify orders and transactions and permissions unchanged. The only differences: the three registry labels, 1 content type, 2 migration rows, the new empty table (no-delete trigger and checks present, no new permission) and live synchronisation runs. The production application answered HTTP 200 after the migration.
- **Read-only preview (step 3), production:** **106 payments on 106 orders, EGP 699,699.00**, all EGP, exclusions none, already accepted 0. Plan digest `960673f1d42416172551df9799bdbc13a02610aee55b0b59b3aa33f1f5f79888`. Figures of the store now and after: confirmed sales 108 (EGP 719,097.00), collected EGP 656,699.00 and receivables EGP 62,398.00 unchanged; verification queue 106 (EGP 699,699.00) → 0. Not eligible because never successful (not in the exclusion list, which covers successful transactions only): 61 pending payments on paid orders (EGP 430,290.00), 30 pending on unpaid orders (EGP 226,598.00), 16 pending on cancelled orders (EGP 79,553.68) and 16 void records (EGP 0.00). The 14 unresolved held orders have no imported payments. The 2 other queue items (Kent Fine Touch, EGP 19,000.00) are outside SH-17 and stay in the queue. The local figure above (108, EGP 723,699.00) came from the separate local import; the production figures govern.
- **Pending:** owner approval of the digest (step 4) and the apply (step 5). Applying is possible from the local release code before deployment, but the deployed `8c06652` screens keep showing these payments as not verified until the SH-17 release is deployed; recommended order: deploy, then apply, then reconcile (step 6).
