# B042 — Customer identity capture, consistent lifecycle, historical reconciliation and customer merge

| Field | Value |
|---|---|
| **ID** | B042 |
| **Created** | 2026-12-28 |
| **Last updated** | 2026-12-28 (final targeted corrections) |
| **Status** | Approved (scope and final corrections); **implemented locally, not committed, not deployed**. Migrations `crm.0010`, `business.0008`, `business.0009` and `unified.0006` prepared, not applied |
| **Priority** | P1 |
| **Approval basis** | Owner prompt "Implement Customer Identity, Lifecycle, Historical Reconciliation and Customer Merge", 2026-12-28 ("IMPLEMENT THE CHANGES LOCALLY. PRESERVE FINANCIAL TRUTH, CUSTOMER HISTORY AND AUDIT INTEGRITY. NO PRODUCTION WRITES."), following the read-only investigation "Focused Investigation — Unified Customer Acquisition, Identity and Lifecycle" of the same day; **final corrections:** owner prompt "Complete the final targeted corrections to B042 according to the following owner-approved business decisions", 2026-12-28 |

## 1. Business context
The read-only investigation of 2026-12-28 found three problems:
- **Website customers were held back.** A Kent WNL guest order (KO-2026-000014) never produced a customer because its e-mail contained "demo" at an example domain. The former D7/D3 rule sent every record with a "test sign" to staff review *instead of* capturing it, so its sales were invisible to the customer record and to the customer's stage.
- **Stages did not follow the same rule everywhere.** Website purchases advanced the stage only through the channel rule (inactive). Historical customers kept the stage given at import, where only a *paid* sale counted. A completed historical sale with unknown payment therefore left its customer a *Lead*.
- **Duplicates could not be combined.** Customer merge (B041 BD-13) was deferred because it seemed to need rewriting historical records.

## 2. Problem statement
- Test suspicion blocked customer capture and order linking.
- Purchase classification (did the customer buy?) was tied to payment verification (was the money collected and verified?).
- A person recorded twice could not be combined without losing history.
- People who reach the business only through Facebook, Instagram, WhatsApp or telephony could not be recorded without a phone or e-mail.

## 3. Business objective
Every genuine customer is captured, every customer's stage follows the same purchase rule whatever the source, duplicates can be combined safely (and separated again if combined by mistake), and financial truth, customer history and audit integrity are preserved.

## 4. Requirements and approved rules
### §1 Identity capture (revised by the final corrections)
1. **No automatic test-data classification.** A record is never classified, flagged, rejected or excluded because of its name, e-mail, domain, words such as demo, test or example, or any test-like source indicator. The automatic "possible test record" flag and the "confirm as test record" decision are retired (`test_classification_retired`).
2. Every identifiable website order (guest checkout included), account and quotation request is captured under the normal rules. Website orders that are still unlinked are included, also those whose order or account was later removed at the source (history is kept).
3. **The normalised phone number drives matching.** When exactly one active customer holds the phone, the record links to that customer **even if the name is spelled differently** (the difference is kept as evidence `name_differs`; no duplicate customer is created). When no customer holds the phone, a new customer is created.
4. Only genuine conflicts go to Super Admin review and are never decided automatically: several customers match, the phone belongs to an archived customer, the e-mail belongs to another customer, or the phone is missing or invalid.
5. Open reviews with a retired reason (`suspected_test_record`, `name_conflict_for_phone`) are re-processed under these rules and closed when the record is linked or created. A record already captured and linked cannot be linked or created again from the review screen (`record_already_linked`).

### §2 Consistent lifecycle
1. **Purchase:** a completed and confirmed sale with an identified customer, from any source (website, historical or direct). Not a purchase: enquiries, quotation requests, open, cancelled or returned orders, customer-register rows (no purchase evidence) and zero-value rows. Acceptance-test records follow the same rules as any other record.
2. A historical sale is a purchase when it is a confirmed, non-returned sale with a positive amount, **whatever its payment evidence** (paid, unpaid or unknown).
3. One purchase makes a **Customer**, two or more a **Repeat Customer**. Stages only move forward (no downgrade; B040 G3 unchanged), except the audited merge reversal of §5.
4. **Purchase classification is separate from payment verification.**

### §3 Historical reconciliation
1. The reconciliation is computed read-only (`channel_lifecycle --report`) and applied only by the lifecycle operation. The **38 stage moves are approved**, subject to the final reconciliation run after the identity reconciliation of §1.
2. No historical record is modified.
3. The before and after reports (production, read-only, 2026-12-28) are in §14.

### §4 Payments
1. **Unchanged for every current and future transaction:** online payment is verified only from gateway evidence (`PAID` payment attempts); cash on delivery stays receivable until a collection is recorded and verified; recorder and verifier are different employees; native orders get the same protections (B041, T029); creating or delivering an order never confirms payment.
2. **Historical settlement (owner decision 2026-12-28).** Imported historical sales whose payment status is outstanding (`not_paid`) or unknown are treated as **paid for the historical baseline** through an auditable, owner-approved settlement:
   - eligible: imported historical sales that are confirmed, not register rows, not returned, with a positive amount and a payment status other than paid. Never website orders, native orders or future transactions;
   - each settlement row records the sale, the original payment status, the amount, the owner approval reference, the reason, who applied it and when. Rows are append-only; a batch can only be withdrawn (voided) with a reason;
   - the original status and evidence are kept unchanged. No gateway transaction, receipt, verification or payment date is created;
   - the collection basis is **Historical settlement (owner approved)**, distinct from gateway-verified payments, staff-verified collections and the historical ledger;
   - double counting is prevented: one active settlement per sale, paid sales are never eligible, and the settled amount replaces (never adds to) the sale's collected amount;
   - the exact before and after impact is shown before the settlement is applied (§14). The settlement is prepared locally and applied only by the owner-run command after deployment.

### §5 Customer merge
1. Super Admin only (permission `business.merge_customers`, granted to the Super Admin role only).
2. A mandatory reason (10–500 characters) and a preview of both customers before confirmation. The preview shows name, phone, e-mail, stage and the counts of every affected relationship: contacts, addresses, website links, website, historical and direct sales, payments, quotations, reservations, service cases, opportunities, open follow-ups, call outcomes, notes, interactions and open matching decisions. It also shows the resulting stage, blockers and warnings.
3. The merged customer is **kept** (status *merged*, pointing to the surviving customer), never deleted.
4. Contact points, addresses and website links are copied to the surviving customer and retired on the merged one. A contact already on the survivor is not duplicated, and a phone number stays unique among active customers.
5. Financial and historical records keep their original customer and are never deleted or rewritten. Every per-customer view (Customer 360, lists, reports, dashboards, lifecycle) shows them under the surviving customer, counted once.
6. An immutable, append-only merge record holds both customer IDs, the reason, snapshots of both customers (identifiers, stages, counts; no contact values), what moved (including the pairs of original and copied rows) and who merged them. An audit event records the same.
7. The surviving customer's stage moves forward to the later of the two stages, never backwards.
8. Stale data is refused: the versions shown in the preview must still be current.
9. **Recovery of an incorrect merge (final corrections).** A Super Admin can reverse a merge from the customer's history, without a database restore: a preview shows what returns and what blocks it; a reason (10–500 characters) and current versions are required. The reversal restores the merged customer as active, retires the copies on the survivor and recreates the contacts, addresses and website links on the restored customer (no duplicate contacts; refused if a phone now belongs to another active customer), returns the survivor's stage only if the merge's stage change is still its latest one, and records an append-only reversal record and an audit event. The original merge record is never changed. Records linked to the survivor after the merge stay with the survivor.

### §6 Social and telephony readiness (no integration)
1. A person known only by a platform identity (WhatsApp, Facebook, Instagram, website chat or telephony) can be a customer with no phone or e-mail. The identity is kept as a website link of type *platform user*.
2. Interactions (conversations and calls on any channel) are recorded per customer or per platform identity, append-only and idempotent per source reference.
3. Four dimensions stay separate: acquisition source, communication channel, sales channel and lifecycle stage.
4. No adapter or integration is built (unchanged AGENTS.md restriction).

### §7 UAT test data (revised by the final corrections)
1. UAT records are ordinary records: they appear in dashboards, reports and customer stages when they meet the normal conditions. Earlier test marks no longer exclude any record.
2. A **controlled Super Admin cleanup** (permission `business.uat_cleanup`) removes explicitly selected UAT records (website sales, quotation requests, customers) from the business figures: dependency checks (historical records, merged customers, customers with historical sales or unselected records are refused), an impact preview with a confirmation token, a mandatory reason, audit evidence, and restore. Selected customers are archived; nothing is ever deleted.
3. Nothing is cleaned automatically, and no cleanup is performed in production by this change. Strategy: [uat-test-data-strategy.md](../Engineering/integration/uat-test-data-strategy.md).

## 5. Options and trade-offs
| Option | Effect | Trade-off |
|---|---|---|
| A. Rewrite `customer_id` on merge | Simple reads | Rewrites historical and financial records (forbidden); triggers forbid it on notes and native orders |
| **B. Copy-and-retire plus read-through** (chosen) | No financial or historical row changes; reversible | Every per-customer read must include merged customers (one view join and one helper) |
| C. Classify purchases only when paid | Financial and customer views agree | 37 customers who bought stay *Lead* (contradicts §2) |
| D. Settle by updating imported payment statuses | Simple figures | Rewrites historical evidence (forbidden); not distinguishable from genuine payments |
| **E. Separate append-only settlement records** (chosen) | Originals kept; own collection basis; voidable | One more join in the financial classification |

## 6. Agent recommendation
Option B for merge with the mirror reversal; the purchase rule of §2; option E for the historical settlement.

## 7. Reasoning
The owner's constraints ("preserve financial truth, customer history and audit integrity") exclude any rewrite of historical or financial records. Read-through, separate settlement rows and the cleanup register keep the originals intact while giving one customer view and auditable figures.

## 8. Final owner-approved decision
Approved in scope by the owner prompt of 2026-12-28 (§§1–8) and revised by the owner's final corrections of the same day: no automatic test classification and a controlled UAT cleanup (§1, §7); register entries are not purchases and the 38 transitions are approved subject to the final reconciliation (§2, §3); the historical settlement (§4.2); phone-driven matching (§1); merge kept with a controlled reversal (§5.9). The B042 governing paragraph in AGENTS.md §7 is approved.

### 8b. Decisions still open
- **Execution (owner-run, after deployment):** applying the migrations, the identity reconciliation (performed by the live synchronisation once deployed), `channel_lifecycle --apply` with `FTEC_CRM_CHANNEL_LIFECYCLE_ENABLED`, and the historical settlement (`historical_settlement --apply`), each with owner authorisation.
- **Currency of the settled sales:** none of the 43 eligible sales records a currency; the business treats them as EGP.

## 9. Acceptance criteria
- No record is flagged, excluded or refused because of names, e-mails, domains or test words (offline tests). Confirming a test record is refused (`test_classification_retired`).
- A website order whose phone belongs to one active customer links to that customer even when the name differs; conflicts go to review; no duplicate customer is created.
- A historical confirmed sale with unknown payment makes a Customer; two make a Repeat Customer. Register rows never count.
- The settlement preview shows 43 sales, EGP 353,065.00, with every check true; applying it needs the approval reference, the reason, the expected count and total, and creates no payment, receipt or verification.
- A merge needs `business.merge_customers`, a reason and current versions; it keeps both customers and every financial record. A reversal restores the merged customer with its contacts and records and writes its own record and audit event.
- The UAT cleanup refuses historical records and unselected dependencies, requires the preview token and a reason, and deletes nothing.

## 10. Dependencies and related BRDs
B040 (D3, D7, G2, G3), B041 (BD-13), B039 (historical rules), B038.

## 11. Related technical decisions
[T030](../TDR/T030-customer-identity-lifecycle-and-merge-architecture.md) (this change), T028, T029, T023.

## 12. Impact on existing requirements
- **B040 D3 / D7:** automatic test classification is removed (final corrections; the earlier revision of the same day had made it a post-capture flag). Confirmed test marks no longer exclude records.
- **B040 G2:** financial figures no longer exclude suspected or confirmed test records; only records removed by the explicit UAT cleanup are excluded. Settled historical sales count as confirmed and collected under their own basis.
- **B040 G3 / lifecycle rule:** every source counts, historical sales included; the merge reversal is the only audited stage return.
- **B039:** imported records and their payment statuses are unchanged; the settlement is a separate record.
- **B041 BD-13:** customer merge is approved and implemented, with reversal.
- CRM contract 2.5.0 → **2.6.0** (`crm.0010`).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-28 | Created, approved in scope and implemented locally | Owner prompt "Implement Customer Identity, Lifecycle, Historical Reconciliation and Customer Merge". Previous rules: test signs (including e-mail words) sent records to review before capture (B040 D3/D7); historical stages reflected paid sales only; customer merge deferred (B041 BD-13) |
| 2026-12-28 | Final targeted corrections | Owner prompt "Complete the final targeted corrections to B042…". Previous rules of this BRD: test-like names or local-origin records were flagged after capture and kept out of purchases while flagged; a phone under a different name went to review; payments of historical sales were never settled; merge was not reversible (recovery by database restore). Revised: §1, §2, §4.2, §5.9, §7, §8, §8b, §9, §12, §14 |

## 14. Implementation and verification status
**Defect fix (2026-12-30, owner prompt "Final Omnichannel, Shopify & Historical Data Release Readiness"; implemented locally, not deployed):** the merge reversal preview and the reversal (`apps.business.merge._merge_record`) read the jsonb column `crm.customer_merge.moved` through a raw cursor, which returns it as text, then used it as a mapping: both returned HTTP 500 for any merge with a recorded move. The value is now decoded. Merging itself was not affected. Found by the baseline-failure investigation (test `test_identity_lifecycle_merge_db` merge/reversal, failing before the fix, passing after). It reaches production only with a separate owner-run deployment; no production merge was reversed.

**Defect fix (2026-12-30, owner prompt "Finalize B049 before release"; implemented locally, not deployed):** the B042 removal of the test-sign column left `channel_sync.identity._live_identities` unpacking five columns from the four-column identity queries. Every change detection after a website synchronisation cycle therefore failed, and the cycle follow-up stopped before the lifecycle evaluation (`lifecycle.qualify_safely`), so website purchase stages were not refreshed after each cycle in production (the hourly reconciliation retried the same failing step). Fixed by reading four columns; the rules are unchanged. Regression tests: `channel_sync/tests/test_lifecycle_refresh_offline.py` and `test_lifecycle_refresh_db.py` (both fail with the former code and pass with the fix, isolated database, 2026-12-30). After deployment, the first cycle per channel records the identity baselines and evaluates the lifecycle; any purchase stage missed meanwhile is recomputed then, because the evaluation recomputes from the mirror.

- **Implemented locally (2026-12-28), not committed and not deployed:** identity capture (`apps.channel_sync.identity`, `apps.crm.review_services`), the purchase column and lifecycle rule (`apps.business.finance`, `apps.business.lifecycle`), customer merge and reversal (`crm.merge_customers`, `crm.unmerge_customers`, `apps.business.merge`, API and screen), the read-through (`unified.0006`, `apps.crm.selectors.customer_group`), the historical settlement (`apps.business.historical_settlement`, command `historical_settlement`), the UAT cleanup (`apps.business.uat_cleanup`, API only), platform customers and interactions. All screens are in Arabic and English.
- **Identity reconciliation (production, read-only, 2026-12-28, final rules).** No active test marks; 0 sales excluded by marks. The former suspected-test rule touched 12 sales (3 confirmed, EGP 27,020; none had a linked customer). Open reviews with retired reasons: 9 suspected-test, 0 name-conflict. Unlinked website orders: Kent Fine Touch 11 (8 removed at the source), Kent WNL 1. Preview under the final rules: Kent Fine Touch orders — link to the phone owner 8 (7 with a differing name), create 3; Kent WNL order — create 1 (KO-2026-000014); Kent WNL quotation contacts — create 2. Eight of these close an open review; the review of one deleted Kent Fine Touch account stays open. No duplicate is created.
- **Historical lifecycle reconciliation (read-only).** Active customers by stage:

  | Source | Stage | Before | After |
  |---|---|---|---|
  | Historical import | Customer | 296 | 328 |
  | Historical import | Lead | 210 | 173 |
  | Historical import | Repeat customer | 18 | 23 |
  | Kent Fine Touch | Lead | 1 | 1 |

  Moves: Lead → Customer 33, Lead → Repeat customer 4, Customer → Repeat customer 1 (38). 351 customers have purchases; no stage is unbacked. 158 leads have only register rows and 15 only a returned sale, so they stay *Lead*. Re-run `--report` after the identity reconciliation: newly linked orders can add moves.
- **Historical settlement impact (read-only, simulated; nothing applied).** Eligible: 43 sales, EGP 353,065.00 (unknown 40 / EGP 349,765.00; not paid 3 / EGP 3,300.00); currency not recorded.

  | Figure | Before | After |
  |---|---|---|
  | Confirmed records | 340 | 383 |
  | Confirmed net (EGP) | 3,246,913.52 | 3,599,978.52 |
  | Collected, confirmed (EGP) | 3,222,393.52 | 3,575,458.52 |
  | Receivable (EGP) | 24,520.00 | 24,520.00 |
  | Payment unknown | 40 / 349,765.00 | 0 |
  | Not paid | 3 / 3,300.00 | 0 |
  | Collection basis: historical ledger | 337 / 3,219,893.52 | unchanged |
  | Collection basis: historical settlement | 0 | 43 / 353,065.00 |

  Unchanged: cancelled 7 / 70,844.00; open 1 / 16,000.00; returned 16 / 14,922.66; register records 160 / 0; purchases 380. Checks: purchases unchanged, settled equals eligible, no paid sale eligible.
- **Verification (2026-12-28, final corrections):** backend offline suite 1,103 tests passed (1 skipped); ruff, format, `manage.py check` (existing W047 only) and `makemigrations --check` passed. Frontend vitest 314 tests (27 files), tsc, eslint, prettier and the production build passed.
- **Not verified:** the 189 database tests (tag `cloud`; 11 of them for B042 in `test_identity_lifecycle_merge_db.py`) are **BLOCKED** (no isolated test database). The migration SQL has never been executed. No browser or end-to-end verification. The UAT cleanup has no screen (API only, deliberate scope limit).
