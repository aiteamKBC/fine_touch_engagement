# T030 — Customer identity capture, purchase classification, merge read-through and platform identities

| Field | Value |
|---|---|
| **ID** | T030 |
| **Created** | 2026-12-28 |
| **Last updated** | 2026-12-28 (final targeted corrections) |
| **Status** | Accepted; **implemented locally, not committed, not deployed** (migrations `crm.0010`, `business.0008`, `business.0009`, `unified.0006` prepared, not applied) |
| **Approved by owner** | Yes (2026-12-28, owner prompt "Implement Customer Identity, Lifecycle, Historical Reconciliation and Customer Merge": "Create BRD/TDR revisions and forward migrations"; revised by the owner prompt "Complete the final targeted corrections to B042…", 2026-12-28) |
| **Supersedes / Superseded by** | — (revises T028 for identity resolution and the lifecycle rule, and T029 for customer-scoped reads) |

## 1. Technical context
- Identity resolution (`apps.channel_sync.identity`, T028) decides link, create or review for every website identity.
- The financial rule module (`apps.business.finance`) derives `financial_class` and `is_qualifying_purchase` per sale.
- The lifecycle rule (`apps.business.lifecycle`, `crm.record_channel_purchase`, crm.0008/0009) is inactive behind `FTEC_CRM_CHANNEL_LIFECYCLE_ENABLED`.
- The `crm` schema is written only through SECURITY DEFINER functions. Triggers forbid changing `customer_id` on contacts, addresses and external references, on native orders (`orders.0002`) and on notes (`business.0005`). Historical records must never be modified.

## 2. Problem being addressed
Implement B042: capture without test classification, phone-driven matching, one purchase rule for every source, an auditable historical settlement, a merge that keeps every record and can be reversed, a controlled UAT cleanup, and identities without a phone or e-mail.

## 3. Architectural constraints
- No change to either website, the synchronisation configuration or the external Meta bot.
- No new dependency.
- No production write. Forward migrations only.
- Layering (T003): services and selectors only; no logic in views or components.

## 4. Available alternatives
1. **Merge by rewriting `customer_id`**: rejected (rewrites financial and historical rows; blocked by triggers).
2. **Copy-and-retire plus read-through** (chosen): the merge copies the customer's own reference data (contacts, addresses, external references) to the survivor and retires the originals. Records that belong to a sale or an event keep their customer; reads map merged customers to the survivor.
3. **Purchase rule inside `financial_class`**: rejected. It would move payment classes and financial totals; B042 §2 requires the two dimensions to stay separate.
4. **Settlement by updating imported payment statuses**: rejected (rewrites historical evidence; indistinguishable from genuine payments). **Separate append-only settlement rows** (chosen).
5. **Un-merge by database restore**: rejected by the owner. **Mirror reversal** (chosen): retire the copies on the survivor and insert fresh rows on the restored customer, so the merge record and the retired originals stay untouched.

## 5. Recommended solution
### 5.1 Identity capture (`apps.channel_sync.identity`) — revised by the final corrections
- **No test classification.** The test-sign and local-origin logic (`has_test_signs`, `test_suspicion`, `_test_flag`, `flag_suspected_test`, `close_suspected_test_flag`) and the use of `ConfirmedTestRecord` in identity and quotation processing are removed. `review_services.mark_test_record` and `review_dismiss(mark_test=True)` raise `test_classification_retired`. Opportunities are created with `is_test = false`.
- **`decide()`**: a single active owner of the normalised phone → link (evidence `phone_match`, plus `name_differs` when the names differ); no owner → create. Review only for genuine conflicts: several candidates (`multiple_candidates`), archived owner (`conflicting_evidence`), e-mail on another customer, missing or invalid phone. The vocabulary keeps `name_conflict_for_phone` and `suspected_test_record` only as `SUPERSEDED_REVIEW_REASONS`; `open_or_update_review` refuses to open them.
- **Queries**: Kent Fine Touch orders without a live account (also orders removed at the source), all Kent WNL orders, live accounts and quotation requests. `pending_identities()` reprocesses identities whose only review is open with a superseded reason. `resolve()` closes that review (`close_superseded_review`, status `linked` or `created`) after linking or creating.
- `preview()`: read-only counts (`…:reprocessed_review` marks reprocessed reviews).
- Review actions on a linked record are refused with `record_already_linked`.

### 5.2 Purchase classification (`apps.business.finance`)
Per-sale column `is_purchase`:

```
customer_id IS NOT NULL AND NOT is_register_record AND
CASE WHEN historical THEN is_confirmed_sale AND source_payment_status IS DISTINCT FROM 'returned'
                          AND coalesce(gross_amount, 0) > 0
     ELSE financial_class = 'confirmed' END
```

`is_suspected_test` is now the constant `false`, and the `suspected_test_*` figures are 0 (kept for contract compatibility). The lifecycle rule and the buyers list use `is_purchase`; financial totals use `is_qualifying_purchase` and `financial_class`.

### 5.3 Lifecycle rule (`apps.business.lifecycle`)
- Every source counts. The evidence is the latest purchase of any source. A channel run filters by channel only when one is given.
- `crm.record_channel_purchase` accepts `historical_import:` evidence with reason `historical_purchase` (crm.0010).
- `is_active()` = setting AND crm.0008 operation AND crm.0010 function present.
- `reconciliation_report()` and `channel_lifecycle --report`: read-only before and after.

### 5.4 Customer merge
- **`crm.customer_merge`** (crm.0010): append-only. Holds the source (foreign key, related name `merge_records`, index `crm_merge_source_idx`) and the target, the reason, JSON snapshots (no contact values), `moved` (including `contact_pairs`, `address_pairs`, `reference_pairs` and `repointed_ids`), `related`, `db_role`, `actor_reference`, `request_id` and `merged_at`.
- **`crm.merge_customers(...)`**: Engagement Center only, SECURITY DEFINER. Locks both customers in identifier order; checks versions (`CRM04 version_conflict`); copies contacts (no duplicates; phone unique among active customers), addresses and external references to the target and retires them on the source; moves the lifecycle forward (reason `customer_merge`); marks the source `merged`; re-points earlier merges; inserts the merge record. No DELETE, no `customer_id` update.
- **`apps.business.merge`**: `preview()`, `merge()` (audit `business.customer_merged`; lifecycle re-evaluated on commit), `merge_history()` (adds `reversed_at`, `reversal_reason`).
- **Read-through**: `unified.0006` wraps `unified.sale` and `unified.customer_360` with `coalesce(merged_into_id, customer_id)`; Python reads use `apps.crm.selectors.customer_group` / `merged_group_sql`.

### 5.5 Merge reversal (final corrections)
- **`crm.customer_merge_reversal`** (crm.0010): one per merge (one-to-one `merge`, related name `reversal`), reason required, append-only trigger. Holds what was restored, actor and request.
- **`crm.unmerge_customers(p_merge_id, p_source_version, p_target_version, p_reason, actor, request) RETURNS uuid`**: Engagement Center only, SECURITY DEFINER. Refuses `merge_not_found`, `merge_already_reversed`, `merge_not_current` (the source is no longer merged into this target), `target_not_active`, `version_conflict`, `contact_in_use` (a phone of the source is held by another active customer), and a reason under 10 characters. Then: activates the source; for each recorded pair, retires the still-active copy on the target and inserts a fresh row on the source (contacts, addresses, external references, so website sales and quotation requests follow back); re-points back the merges that the merge had flattened; steps the target's stage back only when its latest lifecycle transition is this merge's own change (reason `merge_reversal`; `tg_lifecycle_guard` redefined in `GUARD_0010` to allow exactly that verified downgrade); inserts the reversal record. No DELETE and no `customer_id` update; the merge record is untouched.
- **`apps.business.merge.reversal_preview(merge_id)`**: the merge, both customers, `restores` / `not_restored` per kind, `links_added_after_merge`, `stage_reverts`, blockers (`merge_already_reversed`, `merge_not_current`, `target_not_active`, `unmerge_not_installed`, `contact_in_use`) and warnings (`copies_removed_since_merge`, `links_added_after_merge`, `stage_kept`). **`reverse()`** validates the reason, runs the function, writes audit `business.customer_merge_reversed` and re-evaluates both customers on commit.
- **API**: `GET crm/merges/{id}/reversal/preview/`, `POST crm/merges/{id}/reversal/` (`business.merge_customers`). Screen: "Separate records" in the customer's merge history.

### 5.6 Historical settlement (final corrections)
- **`business_historical_settlement`** (business.0009): batch, sale (id and key), original payment status, amount, currency, approval reference, reason, settled by/at, voided at/by/reason. Constraints: amount > 0, historical only, original status unpaid or unknown, approval present, void consistency, **one active settlement per sale** (partial unique). Append-only trigger: the only allowed update is voiding.
- **Finance**: `facts_sql(settlements=…)` adds a `settled` CTE. A settled, eligible sale (`SETTLEMENT_ELIGIBLE`: historical, not register, not paid, not returned, gross and net > 0) has `financial_class = confirmed`, `collected_amount = net_amount` (replacing, never adding), `collection_basis = historical_settlement` and `is_historical_settlement = true`. `payment_facts_sql` gains the same rule with verification `historical_settlement`. New figures `completed_collected_settlement(_value)` and `gross_settlement(_value)`. Before business.0009 is applied, `settlements_ready()` is false and nothing changes.
- **`apps.business.historical_settlement`**: `pending()`, `impact()` (before = no settlement, after = simulated; checks), `apply()` (locks the table; refuses unless the expected count and total match the preview, `settlement_preview_changed`; audit `business.historical_settlement_applied`), `void_batch()` (audit `business.historical_settlement_voided`). Command `historical_settlement`: preview by default; `--apply --actor --approval-reference --reason --expected-count --expected-total`; `--void-batch`. The actor must be an active Super Admin with `business.merge_customers`.

### 5.7 UAT cleanup (final corrections)
- **`business_uat_cleanup`** (business.0009): batch, record kind (`sale`, `quote_request`, `customer`), record key, reason (10–500), impact JSON, cleaned by/at, restored at/by/reason. Constraints: valid kind, key present, never a historical record, restore consistency, one active row per record. Append-only trigger: the only allowed update is restoring.
- **`is_test` now means an active cleanup row.** `unified.0006` overrides `is_test` on `unified.sale`, `unified.payment` (by sale key) and `unified.quote_request` (by quote key); the verified-attempt rows in finance use `_attempt_cleaned_sql()`. `cleanup_ready()` guards the reference before the table exists.
- **`apps.business.uat_cleanup`**: `preview(records)` (blockers `historical_record`, `not_found`, `already_cleaned`, `customer_merged`, `customer_has_historical_sales`, `customer_has_unselected_records`, `cleanup_not_installed`; warnings `has_collected_money`, `has_opportunity`, `customer_has_engagement_history`; impact totals; SHA-256 `confirmation_token`), `apply(records, reason, confirmation_token)` (refuses `preview_changed`; archives selected customers through `crm.archive_customer`; audit `business.uat_records_cleaned`), `restore(batch_id, reason)` (audit `business.uat_records_restored`), `batches()`. Nothing is deleted.
- **API** (`business.uat_cleanup`, Super Admin only, granted by business.0009): `GET/POST crm/uat-cleanup/`, `POST crm/uat-cleanup/preview/`, `POST crm/uat-cleanup/{batch}/restore/`. No screen (deliberate scope limit).

### 5.8 Platform identities and interactions
- `crm.source_system` gains kind `communication`, with five seeded platforms. Reference type `platform_identity`; `register_platform_customer` uses reference type `platform_user` and no contact.
- **`business_customer_interaction`** (business.0008): append-only (the only allowed update attaches a customer to an anonymous interaction), unique per (channel, source reference). Service `apps.business.interactions`.

### 5.9 Search
Customer search folds Arabic letter forms on both sides, and phone search accepts Arabic-Indic digits.

## 6. Reasoning and trade-offs
The read-through costs one join per view row and a small group lookup for Python reads. In return no historical or financial row ever changes, and the reversal can rebuild the pre-merge state from the recorded pairs. Settlement and cleanup are separate registers so that the originals stay intact and every change of the figures is attributable and reversible.

## 7. Approved technical decision
Accepted as described (owner prompts of 2026-12-28).

## 8. Security implications
- Merge and reversal need `business.merge_customers`; the UAT cleanup needs `business.uat_cleanup`; both are granted to the Super Admin role only. Functions run SECURITY DEFINER with a pinned `search_path`, behind `_require_engagement_center`.
- The merge and reversal records hold no contact values. Audit events hold IDs, reasons and counts.
- Settlement and cleanup rows are append-only; void and restore need a reason and are audited. The settlement command refuses a mismatch with the previewed count and total.

## 9. Performance implications
`unified.sale` and `unified.customer_360` gain a left join on `crm.customer`; `unified.sale`, `unified.payment` and `unified.quote_request` gain an indexed `EXISTS` on the cleanup table; the financial classification gains one join on the settlement table (partial unique index on active rows).

## 10. Maintainability and scalability implications
New per-customer reads of tables outside the unified views must use `customer_group` or `merged_group_sql`. New financial figures must read `facts_sql`, so settlement and cleanup apply automatically.

## 11. Related BRDs
B042, B040, B041, B039.

## 12. Related TDRs
T028, T029, T023, T022.

## 13. Impacted components
- `apps.channel_sync.identity`, `apps.channel_sync.quotes`;
- `apps.crm` (vocabulary, models, services, selectors, review_services, migration 0010);
- `apps.business` (finance, lifecycle, selectors, merge, historical_settlement, uat_cleanup, interactions, notes, permissions, export labels, API, command `historical_settlement`, migrations 0008 and 0009);
- `apps.leads.selectors`, `apps.orders.selectors`, `apps.orders.cases`;
- `apps.unified` migration 0006;
- frontend `features/crm/CustomerMerge.tsx`, `api.ts`, `OrderFinancial.tsx`, `pages/crm/CustomersPages.tsx`, `DashboardPage.tsx`, `ReviewPages.tsx` and the locales.

## 14. Risks and limitations
- A reversal cannot return contacts or links removed from the survivor after the merge, nor records linked to the survivor after the merge (shown as warnings). It is refused when a phone now belongs to another customer.
- After deployment, the live synchronisation applies the new identity rules on its next cycle (links, creations, closes the 8 reprocessed reviews). This is a consequence of the owner-run deployment, not a separate step.
- The migration SQL has not been executed (no isolated database). Apply it first to a disposable copy when one is approved.
- Order of application: crm.0010 needs crm.0009 (native sales); business.0008 needs business.0007; business.0009 needs business.0008; unified.0006 needs unified.0005, crm.0010 and business.0009.

## 15. Implementation and verification considerations
- Offline tests: `apps/business/tests/test_identity_lifecycle_merge_offline.py`, `test_b042_final_corrections_offline.py` (35 tests), plus the updated existing suites.
- Database tests: `apps/business/tests/test_identity_lifecycle_merge_db.py` (tag `cloud`, 11 tests, BLOCKED).
- Frontend tests: `features/crm/CustomerMerge.test.tsx` (merge, reversal and review), `pages/Supervision.test.tsx`.
- Production read-only reports: B042 §14.

## 16. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-28 | Created and accepted; implemented locally | Owner prompt "Implement Customer Identity, Lifecycle, Historical Reconciliation and Customer Merge" |
| 2026-12-28 | Final targeted corrections | Owner prompt "Complete the final targeted corrections to B042…". Previous design: test signs and local origin raised a post-capture `suspected_test_record` flag that kept sales out of purchases; a phone under a different name opened `name_conflict_for_phone`; no settlement; no un-merge (recovery by database restore); `is_test` came from confirmed test marks. Revised §§2, 4, 5.1, 5.2, 5.5–5.7, 8–10, 13–16 |
| 2026-12-30 | Defect fix: `_live_identities` reads the four identity columns (the five-column unpack left by the test-sign removal made `detect_changes` fail and skipped the lifecycle evaluation after each website cycle); added `live_identities` and `assess_changes` for Shopify (B049 SH-9). No rule changed | Owner prompt "Finalize B049 before release", 2026-12-30 |
