# T037 — Shopify commerce integration architecture

| Field | Value |
|---|---|
| **ID** | T037 |
| **Created** | 2026-12-30 |
| **Last updated** | 2026-12-30 |
| **Status** | **Accepted for local implementation** (2026-12-30); **implemented locally, not committed, not deployed**; provider `disabled`, webhooks and synchronisation off, channel hidden |
| **Approved by owner** | Yes, for local implementation (owner prompt "B049 — Shopify Commerce Integration", 2026-12-30, and the owner's answers of the same day) |
| **Supersedes / Superseded by** | — |

## 1. Technical context
B049 adds Shopify stores as a read-only commerce source. The website synchronisation (T028) is trigger and transaction-ID based and cannot be used with Shopify. Unified views (`unified.*`), identity resolution (`apps.channel_sync.identity`), financial definitions (`apps.business.finance`), lifecycle (`apps.business.lifecycle`) and the D-A verification already exist.

## 2. Problem being addressed
Receive Shopify data reliably (signed webhooks, retries, reconciliation), keep it per store, and expose it through the existing unified model without double counting and without changing existing rules.

## 3. Architectural constraints
- No new dependency (Python standard library `urllib` for HTTPS, as the Meta adapter).
- Inbound only: no Shopify mutation is ever called.
- Modules interact through services and selectors; provider code only in adapters (AGENTS §3).
- Shopify's current official API: GraphQL Admin API **2026-10** and webhooks (shopify.dev, accessed 2026-12-30).
- Every live path disabled by default; owner activation gate as for messaging.

## 4. Available alternatives
- Reuse `apps.channel_sync` (`sync.source` requires trigger capture or a transaction cursor; not applicable).
- Bulk operations for every import (asynchronous JSONL; kept for a later, larger store).
- One registry source per store (dynamic sources would ripple through the status map, the purchase function and every channel filter).

## 5. Recommended solution
### 5.1 Module `apps.shopify`
`models` (store, webhook event, sync run, privacy request; mirror tables), `signatures` (HMAC), `adapters` (`disabled`, `simulated` test-only, `graphql`), `parsing` (webhook REST JSON and GraphQL nodes → one normalised shape), `ingest` (idempotent upserts), `intake` (webhook endpoint and processing), `sync` (import and reconciliation), `identity` (resolution through `channel_sync.identity`), `health`, `privacy`, `checkouts` (abandoned checkouts and manual follow-up), `selectors` (lists and store report), `api`, `tasks`, `checks`, `activation`.

### 5.2 Store connection (`shopify_store`)
`ref` (`^[a-z][a-z0-9_]{1,19}$`, permanent), `shop_domain` (`*.myshopify.com`, unique), names, `currency`, `status` (`disabled`, `active`, `paused`, `uninstalled`), `credential_ref`, `webhooks_enabled`, `sync_enabled`, cursors and health fields. Credentials: environment variables `FTEC_SHOPIFY_CLIENT_ID_<CREDENTIAL_REF>`, `FTEC_SHOPIFY_CLIENT_SECRET_<CREDENTIAL_REF>` and, during a secret rotation, `FTEC_SHOPIFY_CLIENT_SECRET_PREVIOUS_<CREDENTIAL_REF>`. The access token comes from Shopify's client-credentials grant for a Dev Dashboard app in the merchant's own organisation: form-encoded `POST https://{shop}/admin/oauth/access_token` with `client_id`, `client_secret`, `grant_type=client_credentials`; the answer carries `access_token`, `scope` and `expires_in` (86399 seconds). It works only when the app and the store belong to the **same Shopify organisation** (B049 SH-10). Cached in memory only, never stored (verified against shopify.dev, 2026-12-30).

### 5.3 Local copy (schema `src_shopify`)
Tables `customer`, `address`, `product`, `variant`, `media`, `inventory_level`, `order`, `order_line`, `transaction`, `refund`, `fulfillment`, `abandoned_checkout`. Every row carries its store and a key `<store_ref>:<shopify numeric ID>`, so stores never collide. Each row keeps `source_updated_at`; an upsert with an older `updated_at` is ignored (webhooks are unordered). Deletions are tombstones (`removed_at`), never row deletions, as for the websites (retention policy 2026-12-18). Detailed columns: [Engineering/schema/shopify-commerce.md](../Engineering/schema/shopify-commerce.md).

### 5.4 Webhook intake (`POST /api/v1/shopify/webhooks/`)
Order of checks: endpoint enabled (404), size ≤ 1 MiB (413), store found by `X-Shopify-Shop-Domain` and webhooks enabled for it (401), `X-Shopify-Hmac-Sha256` = base64 HMAC-SHA256(client secret, raw body), constant-time, previous secret accepted during rotation (401), JSON object (400). Stored once per (store, `X-Shopify-Webhook-Id`); a retry answers 200 without a new row. Processing after commit (Celery; the retry job otherwise), with backoff 1, 5, 15, 60, 240 minutes and 6 attempts, then manual reprocessing (audited). The response is immediate (Shopify's 5-second limit). Nothing from the request is logged.

Topics handled: `customers/create|update|delete|enable|disable|merge`, `products/create|update|delete`, `inventory_levels/update|connect|disconnect`, `orders/create|updated|paid|cancelled|fulfilled|partially_fulfilled|edited|delete`, `order_transactions/create`, `refunds/create`, `fulfillments/create|update`, `checkouts/create|update|delete`, `app/uninstalled`, `shop/update`, `customers/data_request`, `customers/redact`, `shop/redact`. Others are stored and marked ignored.

### 5.5 Import and reconciliation
GraphQL queries with cursor pagination (`first: 100`, `sortKey: UPDATED_AT`), cost-aware throttling (waits on `THROTTLED`), filtered by `updated_at:>=` the store's cursor for reconciliation (hourly beat entry `shopify-reconcile`). Each run is a `shopify_sync_run` with counts. Deprecated fields are avoided (`defaultEmailAddress`, `defaultPhoneNumber`, `addressesV2`, inventory `quantities(names: ["available"])`); amounts use `shopMoney`.

**Field-level errors (finalisation 2026-12-30):** a response with data and only field-level errors (each with a `path`; typically a protected customer field the store's plan or the app's approval does not include, which Shopify returns as `null`) is applied, and the run counts `<resource>:withheld_fields`. A response without data, or with an error that has no `path` (access denied, throttling exhausted), fails the run (`query_refused`).

**Manual runs in the background (finalisation 2026-12-30):** `POST stores/<id>/sync/` records the run as `queued` and answers 202; after commit `shopify.run_sync(run_id)` is queued and the worker executes it (`sync.execute`, a no-op for a run that is no longer queued, so a duplicate delivery never runs twice). The store is locked while the run is opened and at most one run per store is `queued` or `running`. After every page the run saves its counts, `current_resource` and `progressed_at`; the screen polls the store detail while a run is active. `sync.expire_stale` (at every new run and before the hourly reconciliation) closes a queued run not started within 30 minutes (`worker_not_started`) and a running run without progress for 2 hours (`interrupted`); a late finish of a closed run changes nothing and never moves the cursor. A broker that refuses the task closes the run as `queue_unavailable`. The hourly reconciliation already runs in the worker and executes at once (`sync.run`).

### 5.6 Identity
Shopify identities (`customer_account` = Shopify customer; `order_contact` = guest order or order whose customer is not in the copy) are added to `channel_sync.identity` as an *explicit-only* source: they are resolved only when Shopify asks (`resolve("shopify")`), never by the website cycles. The same `decide` rules, review queue, creation and staff review screens apply. References: `crm.external_reference(system='shopify', external_id='<store_ref>:<id>')`. Shopify links keep no `sync.identity_baseline` row (that table references the website `sync.source` rows, which Shopify does not join, and the website synchronisation registry is left unchanged): `save_baseline` skips explicit-only sources (found and fixed during validation, 2026-12-30).

**Later identity changes (B049 SH-9, decided 2026-12-30).** Shopify keeps its own baselines and change records, with the website rules reused unchanged:
- `shopify_identity_baseline` (store, reference type, external ID unique, CRM customer, keyed hashes of name, phone and email, observed at) and `shopify_identity_change` (store, reference, customer, field, rule, CRM and source value hashes, `open`/`reviewed`, outcome `crm_updated`/`no_change`, reviewer and time; one open record per reference, field and source value hash). Migration `shopify.0003`. Hashes only (HMAC with the server secret), never values. Rows are never deleted (trigger).
- `shopify.identity.detect_changes()` runs after resolution in every webhook batch and run (`after_changes`): first observation, or a link moved by a customer merge, records the baseline; a changed field opens one change per field and observed value with `channel_sync.identity.assess_changes` (rules `channel_<field>_changed`, or `channel_<phone|email>_on_other_customer` when the new value belongs to another active customer — the genuine conflict); a Shopify customer tombstoned at Shopify is recorded once (`source_record_deleted`). A privacy redaction is never a change, and blanks the baseline hashes of the redacted records. The CRM customer, its contacts, links and historical records are never rewritten, nothing is merged and no customer is created.
- Staff review: `GET /api/v1/shopify/identity-changes/` and `POST …/<id>/review/` (`shopify.manage_stores`, audited `shopify.identity_change_reviewed`). The review records what staff did; any correction of the customer is made through the existing customer screens.

### 5.7 Unified views (`unified.0007_shopify`)
Shopify branches added to `sale`, `sale_line`, `payment`, `sale_contact`, `sale_event`, `customer_360` (abandoned checkouts of known customers), `channel_product`, `channel_product_detail`, `channel_variant` and `product_media`, in place (same columns and types), layered on 0006. Keys: sale `shopify:<store_ref>:<order_id>`, payment `shopify:payment:<store_ref>:<transaction_id>`.

Derived order status (mapped by `crm.channel_status_map`, rows seeded by `crm.0011`):
| Derived status | Rule | Unified | Confirmed sale |
|---|---|---|---|
| `cancelled` | `cancelled_at` set | cancelled | no |
| `refunded` | financial status refunded | returned | no |
| `delivered` | fulfilment status fulfilled and every successful fulfilment has shipment status delivered | completed | **yes** |
| `fulfilled`, `partially_fulfilled`, `unfulfilled` | otherwise | open | — |

Net amount = Shopify `current_total_price` plus successful refund transactions (the order total after edits, before refunds; refunds stay separate records, as for the websites).

### 5.8 Financial rules
- `crm.0011`: registry row `shopify` (sales channel, **inactive**), status map rows, `crm.record_channel_purchase` accepts `shopify:` evidence; contract 2.7.0.
- `finance.facts_sql` and `payment_facts_sql`: gateway-verified Shopify transactions (`src_shopify.transaction.gateway_verified`: sale or capture, success, not test, gateway not cash on delivery or manual, and Shopify's `manualPaymentGateway` known false) count as gateway-verified collection, from the same payment row (counted once).
- D-A: `shopify` added to the eligible channels of `collection_verification` and `financial_actions`; Shopify cash-on-delivery orders carry payment method `cod`.

### 5.9 Switches and activation
`FTEC_SHOPIFY_PROVIDER` (`disabled` default, `simulated` test environment only, `graphql`), `FTEC_SHOPIFY_WEBHOOKS_ENABLED`, `FTEC_SHOPIFY_SYNC_ENABLED`, `FTEC_SHOPIFY_ACTIVATION_APPROVAL` (empty = not approved; outside the test environment nothing live opens without it), `FTEC_SHOPIFY_API_VERSION` (`2026-10`), `FTEC_SHOPIFY_PAYLOAD_RETENTION_DAYS` (0 = keep). System checks warn on unsafe combinations. Activating a store (Super Admin, needs the approval) makes the Shopify channel visible.

### 5.10 Permissions
`shopify.manage_stores` (stores, health, events, privacy requests, abandoned-checkout follow-ups) and `shopify.view_reports` (store report): Super Admin only. Shopify sales themselves follow the existing `business.*` permissions.

## 6. Reasoning and trade-offs
A separate intake keeps Shopify's model (webhooks, GraphQL, per-store secrets) out of the website engine, while the unified views make every existing screen and figure work without new business logic. One registry source keeps the purchase function, status map and channel filters simple; store-level views filter on the key prefix.

## 7. Approved technical decision
§5, accepted for local implementation on 2026-12-30.

### 7a. Former store: one-time historical import (revision 2026-12-30)
Owner prompt of 2026-12-30 on the former Kent Shopify store (B049 §4.9). Accepted for local implementation by that prompt; execution needs SH-11 and SH-12.
1. **Reuse, not a second pipeline.** A store status `closed` (history only; `set_switches` and activation refuse it). The CSV exports are parsed offline (`apps.shopify.history_csv`) into the same normalised records the GraphQL adapter produces and written by the existing `apps.shopify.ingest` functions into `src_shopify`. Identity then runs through the existing `identity.after_changes()` (B042 resolution, SH-9 change detection, lifecycle evaluation).
2. **Synthetic identifiers.** Records the exports give no Shopify ID (products, variants, lines, transactions, fulfilments, addresses, discounts, inventory location) get `-(sha256(kind|natural key)[:8] & (2^62-1)) - 1`: stable across runs and always negative, so never equal to a real Shopify ID. `unified.payment.reference` is NULL for them.
3. **Duplicate prevention.** Orders are matched against non-Shopify `unified.sale` rows of the CRM customers owning the order's phones and emails (merges followed), on Cairo dates and the total, subtotal and total-without-shipping amounts against gross and net: only an existing sale of the same customer whose `source_reference` equals the Shopify order name links (revision 2026-12-30; previously "same amount within 3 days links"); the same amount within 3 days holds as `probable_existing_sale`; several matches, a match with a B039 register row still under review, the same amount within 31 days or any amount within 7 days hold as possible duplicates. Linked and held orders are not written; a held order's normalised content is kept in its history record for a later `import` decision.
4. **Products.** A handle matching exactly one live Kent Fine Touch mirror product is suggested to that product's master (existing confirmed or suggested link); otherwise a proposed master is created. Links are always `suggested` (B040 D11).
5. **Closed-store presentation** (`unified.0008`): channel products and variants of a closed store are hidden, not purchasable, unpriced and `not_tracked`; original values stay in `src_shopify`.
6. **Execution safeguards.** Advisory lock and one transaction; re-plan inside the transaction and compare the reviewed digest; once-only per digest; approval reference required; database name confirmed; post-write reconciliation (record counts, order total, unified sales and payments) with rollback on any difference, repeated when a held order is imported later; audit events; history tables protected from deletes by triggers.
7. **Recovery.** Revert tombstones what the batch created (and held orders imported later), withdraws its pending product suggestions and retires its proposed masters (CRM tables forbid deletes); updated records and CRM customers created by identity resolution are kept and reported.
8. New tables `public.shopify_history_batch`, `public.shopify_history_record`, `src_shopify.discount`; `src_shopify.order` gains `tags`, `discount_codes`, `shipping_method` (migration `shopify.0004`).
9. **Historical recognition (SH-14, revision 2026-12-30).** Table `public.shopify_history_recognition` (migration `shopify.0005`; one active row per order, fixed basis `shopify_historical_recognition`, approval reference, void with reason, delete-protected). `finance.facts_sql(recognitions=...)` adds a `recognised` CTE (active rows of **closed** stores; `simulate` = the eligibility query for previews) and classifies such a sale `confirmed` (after the cancelled/returned branches, only without a refund record), exposing `is_historical_recognition`. Everything built on the facts (dashboards, reports, purchase history, `is_purchase` and the B042 lifecycle) follows without other changes. `unified.sale` and `is_confirmed_sale` are untouched (no delivery invented); payments, collections and receivables follow the payment records. `history_import.recognise()` records eligible orders in one audited transaction and re-evaluates the lifecycle of their customers; `void_recognition()` withdraws; `revert()` voids the recognition of the orders it removes.
10. **Source label.** While the former store is the only Shopify store, the history import names the `shopify` registry source "Shopify – Historical" / "Shopify – السجل التاريخي"; activating a live store renames it "Shopify". The channel code stays `shopify` (one source, store-level views by key prefix), so filters, identity and status maps are unchanged.
11. **Historical payment acceptance (SH-17, revision 2027-01-01).** Table `public.shopify_history_payment_acceptance` (migration `shopify.0006`; one active row per transaction, fixed basis `shopify_history_payment_acceptance`, positive amount, approval reference, void fields; a trigger forbids deletes). `apps.business.finance` holds the single eligibility rule (`ELIGIBLE_ACCEPTANCE_SQL`) and adds the evidence basis `historical_acceptance`: in `facts_sql` an `accepted_amount` (capped by the collected amount) gives the basis after gateway and staff evidence, is deducted from `unverified_amount` and clears `verification_status` when nothing else awaits verification; in `payment_facts_sql` an accepted row has verification `historical_acceptance` and no `needs_verification`. Amounts, `collected_amount`, `receivable_amount` and `financial_class` are unchanged. New figures `completed_collected_acceptance(_value)` and `gross_acceptance(_value)`; the readiness guard `acceptances_ready()` keeps everything as before until the table exists. Service `apps.shopify.history_acceptance` (preview with digest, exclusions and figures before/after; accept under the store row lock with digest re-check; void) and `import_shopify_history --accept-payments | --void-acceptance`; audit events `shopify.history_payments_accepted`, `shopify.history_payment_acceptance_voided`.

## 8. Security implications
Per-store HMAC with constant-time comparison and rotation; store bound by domain before the signature is checked; secrets only in the environment; access tokens in memory only; payload retention configurable; privacy webhooks honoured; endpoints throttled (`shopify_webhook`). Protected customer data requirements: [shopify-setup.md](../Engineering/integration/shopify-setup.md) §4.

## 9. Performance implications
Webhook handling is a single insert; processing is per event. Unified views gain one branch each with indexed joins on keys. Reconciliation pages of 100 within Shopify's cost limits.

## 10. Maintainability and scalability implications
API version pinned in one setting; adapters isolate HTTP; parsing accepts REST and GraphQL shapes into one normalised form tested against fixtures.

## 11. Related BRDs
B049; B040, B041, B042, B044.

## 12. Related TDRs
T028, T030, T033, T036.

## 13. Impacted components
New `apps.shopify`; migrations `shopify.0001`, `shopify.0002`, `shopify.0003`, `shopify.0004` (§7a), `shopify.0005`, `shopify.0006` (§7a items 9 and 11), `crm.0011`, `unified.0007`, `unified.0008` (§7a); `apps.shopify.history_csv`, `apps.shopify.history_import`, `apps.shopify.history_acceptance` and the `import_shopify_history` command (§7a); `business.finance`, `business.collection_verification`, `business.financial_actions`, `business.export_labels`, `channel_sync.identity` (explicit-only Shopify source), `leads.services.open_channel_opportunity` (optional kind); frontend Shopify administration, store report and abandoned checkouts, Customer 360 entries.

## 14. Risks and limitations
- Orders without carrier tracking never become confirmed sales (SH-5).
- `manualPaymentGateway` is known only after a GraphQL read; webhook-only transactions stay unverified until the next reconciliation.
- 60-day order history without `read_all_orders` (SH-4).
- Manual runs need the Celery worker; without it a queued run is closed as `worker_not_started` after 30 minutes.
- The client-credentials grant reaches only stores in the app's own Shopify organisation (SH-10); another authorisation flow is not built.
- From 2027-01-01, custom apps receive `abandonedCheckoutUrl` only with all four protected customer fields granted; without them the recovery link stays empty (SH-2).
- Former store (§7a): the CSV exports carry no carrier delivery evidence, so its orders never become confirmed sales (SH-14); order lines are linked to products by name only (121 of 210 unmatched lines keep their own name and price); discount codes used on orders but missing from the discounts export are kept on the order only.
- Former store: rolling back `shopify.0004` is refused while a closed store exists (the status check would be violated); revert the batch and retire the store record first.
- Carrier "delivered" depends on Shopify's tracking of the carrier (or an app posting fulfilment events); untracked deliveries never confirm a sale (SH-5).

## 15. Implementation and verification considerations
See [Engineering/integration/shopify-validation-report.md](../Engineering/integration/shopify-validation-report.md).

**Verification (2026-12-30, disposable isolated database, synthetic data):** migrations forward, rollback and re-apply OK; `apps.shopify` 57/57; full backend regression 1,697 tests with no new failure; frontend 464/464 with typecheck, lint, format and build passing; 8 browser checks (20 assertions) passed in English and Arabic at desktop and mobile widths. Five defects found and fixed (report §5). Database-backed tests against the shared database remain BLOCKED by policy.

**Finalisation verification (2026-12-30, same disposable isolated database, synthetic data; [report §9](../Engineering/integration/shopify-validation-report.md)):** B042 lifecycle refresh defect fixed (regression tests fail with the former code, pass with the fix); SH-9 change detection and review, background runs, naming and the documentation-driven adapter changes implemented; migrations forward, rollback and re-apply OK with `shopify.0003`; full backend regression 1,721 tests with the same 54 pre-existing failing tests as before B049 and no new failure; frontend 474/474 with typecheck, lint, format and build passing; 36 browser checks passed in English and Arabic at desktop and mobile widths. Database-backed tests against the shared database remain BLOCKED by policy.

**Former store import (2026-12-30, disposable isolated database, synthetic data; [report §10](../Engineering/integration/shopify-validation-report.md)):** see B049 §14. Not run against the central CRM database (SH-11 pending).

**Final release readiness (2026-12-30, disposable isolated database, synthetic data; [report](../Engineering/integration/final-release-readiness.md)):** SH-14 recognition (`shopify.0005`), the order-number link and probable-duplicate hold, and the "Shopify – Historical" source label are implemented. All 12 pending migrations went forward, back to the production state and forward again. Backend normal mode: 1,369 OK. Full suite on the disposable database: no new failure (53 pre-existing, analysed in report §6.3). Frontend: 476/476, and typecheck, lint, format and build pass. Real-browser end-to-end run: 145 assertions passed, 0 failed (history checks H1–H15, a navigation sweep, a disconnected state), with 373 screenshots. External acceptance against real stores is not done (SH-11, SH-12).

## 16. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-30 | Created and accepted for local implementation | Owner prompt "B049 — Shopify Commerce Integration" and owner answers, 2026-12-30 |
| 2026-12-30 | Finalisation: identity-change detection for Shopify (§5.6, SH-9; previously "Shopify links keep no baseline … later identity changes on Shopify are not reported as conflicts"); manual runs queued to the worker with progress and stale-run recovery (§5.5; previously "Import now and Reconcile now run inside the HTTP request"); form-encoded token request and field-level error handling after checking the official documentation; migration `shopify.0003` | Owner prompt "Finalize B049 before release", 2026-12-30 |
| 2026-12-30 | §7a added: one-time historical import of the former Kent Shopify store (closed store, offline CSV parsing through the existing ingestion, duplicate linking and holding, reconciliation, revert); migrations `shopify.0004`, `unified.0008`. No previous decision changed | Owner prompt on the former Kent Shopify store, 2026-12-30 |
| 2027-01-01 | §7a: read-only selectors `apps.shopify.history` and endpoints `/api/v1/shopify/history/*` over closed stores only, using the shared financial facts (no second calculation); no migration. Messaging gains a read-only `channels/status/` summary for the Digital channels pages | Owner prompt "Fine Touch CRM — Complete Digital Channels and Shopify Historical Data Implementation", 2027-01-01 |
| 2027-01-01 | SH-16: `apps.business.collection_verification.verification_basis()` returns `closed_store_manual_payment` for a manual payment of a Shopify store with status `closed` (checked in `public.shopify_store` at eligibility time), beside `cash_on_delivery`; eligibility, the lock, request keys, evidence validation, the cap and corrections are the existing D-A ones. The audit events record `verification_basis` and the unchanged `payment_method`. No model, migration or figure change (verified money already follows `business.CollectionVerification`). | Owner decision |
| 2027-01-01 | Unified abandoned checkouts: `GET /shopify/checkouts/` gains `source` (Global Channel Selector values, validated; only `shopify`, `websites` and all sources match rows) and returns `sources` plus `reference`, follow-up owner, status and time per row; new read-only `GET /shopify/checkouts/{key}/` (details, follow-up, `can_follow_up`; never the recovery link); `POST …/follow-up/` accepts optional `due_at`, `expected_owner_id`, `reason` and then schedules or reassigns through `apps.leads.services.assign_channel_follow_up` (generalised to Shopify checkout opportunities, with the audit actions `shopify.checkout_follow_up_assigned` / `_reassigned`; quotation requests unchanged). In the interface the checkout is a `checkout` record of the application-wide record drawer. No model or migration change | Owner prompt "Fine Touch CRM — Unified Abandoned Checkouts", 2027-01-01 |
| 2027-01-01 | §7a item 11 (SH-17): historical payment acceptance for closed stores, migration `shopify.0006` (prepared, not applied), evidence basis `historical_acceptance` in the shared financial facts; no amount, class or receivable changes | Owner decision |
