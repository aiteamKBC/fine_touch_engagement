# UAT test-data strategy (B042 §7)

Status: **strategy and controlled cleanup prepared locally (2026-12-28, revised the same day by the owner's final B042 corrections).** Owner prompts "Implement Customer Identity, Lifecycle, Historical Reconciliation and Customer Merge" §7 and "Complete the final targeted corrections to B042…". Nothing in this document has been executed. No production test record was created, modified or cleaned.

## 1. Principles
1. **Production stays read-only for testing.** Write-based tests never run against the central CRM database (AGENTS.md §5). Read-only checks run in transactions with `default_transaction_read_only = on`.
2. **No automatic test classification.** A record is never classified, flagged, rejected or excluded because of its name, e-mail, domain, demo/test/example words or a test-like source. UAT records are ordinary records: they are captured, linked and counted in dashboards, reports and customer stages when they meet the normal conditions. Earlier test confirmations (`crm.confirmed_test_record`) no longer exclude anything.
3. **Only an explicit, audited Super Admin cleanup removes UAT records from the figures** (§4). It is never automatic, never a deletion, and is reversible (restore).
4. **No hard deletion.** Customers, sales, payments, notes, merges, interactions, settlements and cleanup rows are protected by append-only or no-delete rules. A test record is *retired* (removed from figures, archived, cancelled, voided), never erased.

## 2. Where write-based UAT runs
| Option | Use | Status |
|---|---|---|
| **A. Disposable Neon branch** of the central CRM database, created for the UAT round and deleted afterwards (recommended) | Database-backed tests (`--tag=cloud`), merge and reversal rehearsals, settlement and cleanup rehearsals, migration rehearsal of `crm.0010`/`business.0008`/`business.0009`/`unified.0006`, end-to-end UAT with synthetic customers | **Needs owner approval** (AGENTS.md §5: no Neon branch without approval). It must be created from the production branch with personal data masked, or seeded with synthetic data only |
| B. Production, read-only | Reconciliation reports (`channel_lifecycle --report`, `historical_settlement` preview), identity preview, UAT cleanup preview, read-only acceptance of screens with existing data | Allowed |
| C. Production writes for UAT | — | **Not allowed** without a separate owner authorisation per action |

A local PostgreSQL replacement is not an option (cloud-first rule, B034).

## 3. Synthetic data conventions (disposable branch only)
- Phone numbers in a reserved block (`+2010000000xx`); names prefixed "UAT". These conventions help people find the records; the system does not use them to classify anything.
- After the round, the records are removed from the figures with the UAT cleanup (§4), or the branch is discarded.

## 4. Controlled UAT cleanup (Super Admin, `business.uat_cleanup`)
1. **Select explicitly** the records: website sales (sale key), quotation requests (quote key) and CRM customers (customer ID). At most 500 per batch.
2. **Preview** (`POST /api/v1/crm/uat-cleanup/preview/`, read-only): dependency checks and impact.
   - Refused (blockers): historical records; records not found or already cleaned; merged customers; customers with historical sales; customers with records that are not selected (`customer_has_unselected_records`), so nothing is left orphaned.
   - Warnings: collected money, an opportunity, engagement history (calls, follow-ups, notes).
   - Impact: counts and amounts that leave the figures, and a confirmation token.
3. **Confirm** (`POST /api/v1/crm/uat-cleanup/`) with the token and a reason (10–500 characters). Refused with `preview_changed` if anything changed since the preview. Selected sales and quotation requests get `is_test = true` and leave every figure; selected customers are archived. One append-only row per record, an audit event `business.uat_records_cleaned`.
4. **Restore** (`POST /api/v1/crm/uat-cleanup/{batch}/restore/`, reason required): the records return to the figures and the archived customers are restored. Audit `business.uat_records_restored`.
5. There is no screen for the cleanup (API only, deliberate scope limit). **No cleanup is performed in production by this change**; each production cleanup needs a separate owner authorisation.

## 5. Other retirement actions (each needs owner authorisation in production)
| Record kind | How it is retired | Reversible |
|---|---|---|
| Native quotation, reservation or order made for testing | Cancel (reason required) | No (cancellation is final) |
| Native collection recorded for testing | Void (reason required) | No |
| Follow-up or callback made for testing | Cancel or complete | No |
| Internal note made for testing | Withdraw | No |
| Interaction | Not removable (append-only) | — |
| Merge made for testing | Reverse (Super Admin, reason, audited); merges are never used to tidy data | — |
| Earlier test confirmation | Withdraw (Data review → Test records); it no longer affects figures | Yes |
| Historical rows and the 179 held rows | **Not touched** (AGENTS.md §7) | — |

## 6. Known candidates (2026-12-28, read-only, no identifiers)
- No active test confirmation exists; no sale is excluded today by a confirmation.
- Nine open "possible test record" reviews remain from the former rule. After deployment, the next identity cycle captures and links these records under the normal rules and closes eight of them (the ninth concerns a deleted website account). The former rule kept 12 sales (3 confirmed, EGP 27,020) out of purchases; none had a linked customer.
- Simulated-provider calls keep their own technical flag (call records, not business figures).

## 7. Sequence for a UAT round
1. Owner approves a disposable branch (or confirms read-only only).
2. Apply the pending migrations to the branch with the guarded procedure. Run `--tag=cloud` tests there.
3. Run the UAT scripts of the release pack (`QA_UAT.md` in the workspace's git-ignored `.local/release/`) against the branch.
4. Delete the branch. In production, use only the authorised actions of §4 and §5.
