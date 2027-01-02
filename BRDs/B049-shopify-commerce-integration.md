# B049 — Shopify commerce integration

| Field | Value |
|---|---|
| **ID** | B049 |
| **Created** | 2026-12-30 |
| **Last updated** | 2026-12-30 |
| **Status** | Approved for direction and local implementation; **implemented locally (every Shopify switch off, the channel hidden), not committed, not deployed**. **No connection to a real Shopify store approved** (§8b). Revised 2026-12-30: one-time historical import of the former Kent Shopify store (§4.9), **prepared and validated locally, not run** |
| **Priority** | P1 |
| **Approval basis** | Owner prompt "B049 — Shopify Commerce Integration", 2026-12-30, and the owner's answers of the same day (§8a); owner prompt on the former Kent Shopify store's historical import, 2026-12-30 (§4.9) |

## 1. Business context
- Fine Touch already consolidates two websites (Kent WNL and Kent Fine Touch, B040), the sales employees record directly (B041), historical sales (B039) and social conversations (B045–B048) in one central CRM.
- The business also sells, or will sell, through one or more **Shopify stores**. Their customers, products and orders are invisible to the CRM today.

## 2. Problem statement
- Employees cannot see a Shopify buyer's orders on the customer profile, and the same person may already be a CRM customer through a website, a call or a conversation.
- Dashboards and reports miss Shopify revenue, or would count it twice if it were copied by hand.
- Shopify reports *paid* for cash-on-delivery orders as soon as staff mark them, which is not evidence that money was collected.

## 3. Business objective
Bring every connected Shopify store into the existing unified CRM, read-only, so that customers, products and sales appear once, next to the other channels, under the same identity, lifecycle and financial rules.

## 4. Approved requirements
### 4.1 Stores and connection
1. Several Shopify stores can be connected. Each store is registered in the CRM by a Super Admin with a short reference, its `*.myshopify.com` domain, names in Arabic and English and its currency.
2. Credentials are never stored in the database. Each store names an environment-variable suffix; the client ID and client secret of the store's own Shopify app are read from `FTEC_SHOPIFY_CLIENT_ID_<REF>` and `FTEC_SHOPIFY_CLIENT_SECRET_<REF>` at call time.
3. A store starts **disabled**. Enabling it, its webhooks or its synchronisation needs the owner's activation approval (§8b) and the global switches (T037 §5.9).
4. Shopify is **one sales channel** ("Shopify") in the channel selector, hidden until a store is activated. Stores are a sub-filter of that channel in Shopify screens and reports. The brand name is written **"Shopify" in both languages** (registry, badges and selector; finalisation 2026-12-30). The combined scope of the websites and Shopify is labelled **"All online stores"** (Arabic "جميع المتاجر الإلكترونية"; formerly "All websites").

### 4.2 Synchronisation (inbound only)
1. **Shopify is the system of record** for Shopify-originated customers, products and orders. The CRM never writes to Shopify.
2. **Initial import** of customers, products (variants, images, prices, inventory), orders (lines, transactions, refunds, fulfilments) and abandoned checkouts, page by page through the GraphQL Admin API.
3. **Continuous inbound synchronisation** through Shopify webhooks, with an hourly **reconciliation** of everything updated since the last cursor, so a missed webhook is recovered.
4. **Webhook security:** every delivery is verified with the store's client secret (HMAC-SHA256 of the raw body, base64), bound to the store by its domain, size-capped and stored once per (store, webhook ID). Retries use the same ID and are recognised.
5. **Ordering:** Shopify does not guarantee delivery order; a record is updated only when the incoming version is not older than the stored one.
6. **Retries and health:** a failed event is retried (1, 5, 15, 60, 240 minutes; 6 attempts), then a Super Admin can reprocess it. Each store shows its connection health (last event, last import and reconciliation, failures, uninstalled).
7. **Shopify privacy webhooks** (customer data request, customer redaction, shop redaction) are recorded; a redaction blanks the person's personal fields in the Shopify copy, and a data request is recorded for staff review.
8. **App uninstalled** marks the store uninstalled and stops its synchronisation.
9. **Manual runs in the background (finalisation 2026-12-30):** *Import now* and *Reconcile now* queue the run and return at once; the background worker executes it. The screen shows the run waiting, the resource being read and the records processed so far, then the outcome (completed with the record count, or failed with a business-readable reason). Only one run per store is queued or running at a time. A run the worker never started (30 minutes) or that stopped making progress (2 hours) is closed as failed so it never blocks the store; nothing already copied is undone and the next run re-reads.
10. **Withheld protected fields:** when Shopify withholds a protected customer field (store plan or app approval), the page is still applied (orders, amounts and statuses synchronise) and the run counts the withheld fields.

### 4.3 Customers and identity
1. Shopify customers and the contacts of guest orders are matched to CRM customers with the **existing identity rules** (B040 D3 as revised by B042): a unique normalised phone links; a new phone creates a customer; genuine conflicts go to the identity review queue. Nothing is merged automatically, and no record is ever classified as a test automatically.
2. A person who buys in two stores, or in a store and on a website, is **one** CRM customer.
3. Abandoned checkouts **never create customers**.
4. **Later identity changes (SH-9, decided 2026-12-30):** once a Shopify customer or guest-order contact is linked, a later change of name, phone or email in Shopify is detected with the **same rules as the website channels**: one review item per field and observed value ("name changed", "phone changed", "email changed", or "new phone/email belongs to another customer" — the genuine conflict), and a customer deleted in Shopify is recorded once. **Nothing is applied automatically**: the CRM customer, its contacts and links and all historical records stay unchanged, and no customer is created. A Super Admin reviews each item from the Shopify stores screen and records the outcome (CRM details updated through the customer profile, or CRM details kept). A privacy redaction is never treated as a change.

### 4.4 Products and catalogue
1. Shopify products, variants, images, prices and inventory appear in the catalogue as **Shopify listings**, per store.
2. Shopify listings can be linked to master products by staff, as for the websites (B040 D4); nothing is linked automatically.

### 4.5 Orders, payments and financial rules
1. Shopify orders appear in sales, Customer 360, the sales workspace context, dashboards and reports, **once each**, keyed by store and order.
2. **Confirmed sale (owner decision 2026-12-30):** a Shopify order counts as a confirmed (delivered) sale only when **every** fulfilment is **carrier-confirmed delivered**. Fulfilled but not delivered orders are *in delivery* (open). Cancelled orders are cancelled; fully refunded orders are returned.
3. **Payments:** Shopify transactions are the payment records (sales and captures; refunds as refunds). Authorisations and voids are not money.
4. **Gateway-verified collection:** a successful sale or capture through a non-manual payment gateway, not a test transaction, is gateway-verified once Shopify has confirmed that the gateway is not a manual one.
5. **Cash on delivery and manual payments (owner decision 2026-12-30):** *paid* marked by store staff is **recorded, not verified**. Super Admins can **verify cash collection of Shopify cash-on-delivery orders** exactly as for website orders (the D-A exception of B040 §15c P7, extended to Shopify). Other manual methods stay recorded, not verified. **Exception (SH-16, owner decision 2027-01-01):** manual payments imported from a permanently closed store (§4.9) can be verified by a Super Admin with the same D-A safeguards: actual payment evidence with a reference, payment date and the responsible employee or recipient, one record per request, audited corrections. The verification is kept on its own basis (*closed-store manual payment*): the original payment method and the imported records are unchanged, it is never classed as cash on delivery, and it never recognises a sale or confirms delivery. Manual payments of a store that is still trading stay recorded, not verified. **Historical payment acceptance (SH-17, owner decision 2027-01-01):** successful payments recorded in a permanently closed store's original exports are accepted as evidence of collection under a separate, audited basis (§4.9 item 4c); they are never classed as gateway- or staff-verified.
6. Lifecycle stages (B042) come from Shopify purchases exactly as from website purchases, through the existing evaluation, and only while the lifecycle is active.
7. Shopify *test* orders are not excluded automatically (B042); they are never gateway-verified, and a Super Admin can remove one from the figures through the UAT cleanup.

### 4.6 Abandoned checkouts
1. **Show only (owner decision 2026-12-30):** abandoned checkouts are imported and shown on the customer profile (when the checkout belongs to a known Shopify customer) and in a Shopify list for Super Admins.
2. A Super Admin can **turn one into a follow-up opportunity manually**, choosing the responsible employee. No follow-up is ever created automatically.
3. **Unified workspace (revision 2027-01-01):** *Sales operations → Abandoned checkouts* (`/commerce/checkouts`, same page, route and permission `shopify.manage_stores`) lists the abandoned checkouts of every source that provides them, with the searchable data source selector, store, status and date filters. Only Shopify provides abandoned checkouts: the Kent WNL and Kent Fine Touch websites keep no cart or checkout data (no such table in their databases or mirrors), so the selector offers only the sources that hold checkouts. The Shopify historical dashboard keeps its tab and links to the workspace filtered to Shopify.
4. **Details:** every row opens the checkout's details (reference, date, source, store, customer and contact details, products with quantities and original prices, value and currency, status, follow-up and responsible employee). Opening a checkout reads only: it creates, assigns and changes nothing, and the recovery link is never shown.
5. **CRM actions, through existing audited workflows:** open the linked customer; add an internal note to that customer (customer notes; a checkout that is not linked to a customer has no notes of its own, and linking happens only through identity review); create the checkout's follow-up for an employee who handles calls with a follow-up time, which then appears in that employee's follow-up list and in follow-up supervision; reassign it, with the employee the screen showed (a follow-up moved meanwhile is refused). Duplicates are refused: one follow-up per checkout, a second first request is refused (`checkout_already_followed_up`), and one employee never holds two open follow-ups for the same customer. The imported checkout is never changed beyond its follow-up link, nobody is contacted automatically, and an abandoned checkout is never a sale.

### 4.7 Reporting and attribution
1. A **Shopify store report** for Super Admins: orders, confirmed sales, collected and verified amounts, refunds, abandoned checkouts and their recovery, per store and period.
2. **Campaign attribution** only where Shopify provides reliable evidence: the UTM source, medium and campaign of the order's landing page are recorded and reported per store. No model infers attribution.
3. Amounts in a currency other than the store currency are never converted; a store whose currency is not EGP is shown with its own currency.

### 4.8 Language and interface
Every new screen is bilingual (Arabic and English) and follows the B044 layout. No phase names, IDs or technical jargon in the interface (AGENTS §9).

### 4.9 Former store: one-time historical import (revision 2026-12-30)
Owner prompt of 2026-12-30: the former Kent Shopify store has ceased trading permanently; its history must be preserved without a live connection. Procedure and aggregate figures: [shopify-history-import.md](../Engineering/integration/shopify-history-import.md).
1. The former store is a Shopify store with the status **closed** (history only). A closed store can never be activated, switched on or synchronised. It is shown as "Closed (history only)".
2. Its seven CSV exports (orders, transactions, customers, products, inventory, abandoned checkouts, discounts) are imported **once**, through the same ingestion and identity rules as live Shopify data, with original identifiers, dates, amounts, statuses and source attribution kept.
3. **Only missing records are imported.** Customers are linked by the B042 identity rules; customers without a phone are kept through the existing identity evidence and review workflow. An order is linked to an existing register or website sale (not imported, its Shopify association kept) only on identifier evidence: an existing sale of the same customer that records the Shopify order number. Phone, amount and date proximity are never proof on their own (revision 2026-12-30, final release readiness): a probable or possible match, or a match with a register row still under review, is held for Super Admin review and is neither imported nor counted until decided. Products are suggested to the existing Kent Fine Touch master product with the same handle (never confirmed automatically, B040 D11).
4. No payment or delivery confirmation is invented: cash-on-delivery and manual payments stay recorded, not verified (except the owner-approved acceptance of item 4c); no delivery event is created (§4.5).
4a. **Owner-approved historical sales (SH-14, decided 2026-12-30).** Eligible fulfilled orders of the closed former store (fulfilled, not cancelled, not refunded or voided, no refund record, not held) are recognised as historical sales on a separate, audited basis: they count as confirmed sales in dashboards, financial reports, purchase history, Shopify and historical reports, source and date filters, and in the Customer / Repeat Customer lifecycle. Their payment evidence is unchanged (recorded, not verified; pending stays receivable). Never for an active store or any other channel; future Shopify stores keep §4.5.
4b. **Source label.** The former store's sales are a distinct source, "Shopify – Historical" / "Shopify – السجل التاريخي", never folded into the generic historical sales; the store is named the same by default (SH-15).
4c. **Historical payment acceptance (SH-17, decided 2027-01-01).** The owner accepts the successful payments recorded in the closed former store's original exports as evidence that the money was received. Each accepted transaction gets one audited record on the separate basis `shopify_history_payment_acceptance` (evidence "Accepted from the closed store's records (owner-approved)"); it is **never** shown or counted as gateway-verified or staff-verified and is reported separately. Eligible: a successful sale or capture with a positive amount, not a test, not gateway-verified, on an order that is present, not cancelled, paid or partly paid, without a refund record, not held for review or linked to an existing sale, and without an active staff verification. Pending, failed, authorisation, void, refund, unpaid, held and already verified records are never accepted. The imported order and transaction records, statuses, methods and amounts are unchanged; because the payments were already counted as collected, **no total, collection, receivable, sale, purchase or lifecycle figure changes**: the payments only move from "Not verified" to the accepted basis and leave the verification queue. One active acceptance per transaction; a re-run accepts nothing twice. Staff verification (D-A, SH-16) and its corrections stay available and take precedence. Execution: a read-only preview with the figures before and after and a digest, the owner's approval reference, a matching digest, one transaction, audit; withdrawal (void) with a reason keeps the rows. Closed stores only; never any other store or channel.
5. Abandoned checkouts are historical lead evidence; no automatic follow-up (§4.6).
6. Historical prices, inventory and discounts stay in the store's own copy; the closed store's products are hidden and never offered or priced in the catalogue.
7. The import needs a reviewed dry run, the owner's approval reference, a matching plan digest and a clean reconciliation; it runs in one transaction, is audited, can run only once, and can be reverted without deleting anything.
8. B049 stays in place for future stores, with live integration disabled.

## 5. Options considered
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Copy Shopify data by periodic export files | Simple | Manual, late, duplicates, no identity |
| B. Reuse the website trigger/outbox synchronisation engine | One engine | Shopify cannot install database triggers; the engine is built on transaction IDs |
| **C. A dedicated Shopify intake (signed webhooks + GraphQL import and reconciliation) writing to a local Shopify copy, exposed through the existing unified views** (chosen) | Reuses identity, unified views, financial rules and screens; inbound only; per-store isolation | One more module to operate |
| D. Write orders into the native order tables | Single table | Mixes systems of record; forbidden by B041 (native orders are never website orders) |

## 6. Agent recommendation
Option C.

## 7. Reasoning
It reuses everything B040–B048 established (identity, unified views, financial definitions, lifecycle, catalogue links, Customer 360, D-A) and adds only what Shopify needs: its own intake, copy and store administration.

## 8. Final owner-approved decision
### 8a. Approved
The owner prompt "B049 — Shopify Commerce Integration" (2026-12-30) approves §4 as direction and authorises local implementation with mocked payloads and synthetic data. The owner's answers of 2026-12-30:

| # | Question | Decision |
|---|---|---|
| 1 | Isolated validation database | A new disposable local PostgreSQL container on 127.0.0.1, synthetic data only, removed afterwards (same one-off exception as 2026-12-29, ENVIRONMENTS §5) |
| 2 | What makes a Shopify order a confirmed sale | **Carrier-confirmed delivery only** |
| 3 | Cash on delivery and manual payments | **Recorded, not verified; D-A staff cash verification extended to Shopify cash-on-delivery orders** |
| 4 | Abandoned checkouts | **Show only; manual follow-up by a Super Admin; no automatic follow-up** |

**Finalisation (owner prompt "Finalize B049 before release", 2026-12-30):** fix the B042 lifecycle refresh after website synchronisation; resolve SH-9 by detecting later Shopify identity changes and genuine conflicts with the existing CRM identity rules, without duplicates or rewriting history (§4.3 item 4); run manual imports in the background with progress and failure feedback (§4.2 item 9); consistent "Shopify" naming and "All online stores" (§4.1 item 4); verify the activation prerequisites against the current official Shopify documentation (done 2026-12-30, [setup §8](../Engineering/integration/shopify-setup.md)). No real store, credential, production migration or deployment is authorised by it.

### 8b. Decisions still open (with recommendations, revised 2026-12-30)
| ID | Decision needed | Recommendation |
|---|---|---|
| SH-1 | Activation: which stores, in which order and when; the owner's activation approval reference (`FTEC_SHOPIFY_ACTIVATION_APPROVAL`); approval of the five migrations and the deployment | Start with one store: import, review identity matches and changes for a week, then switch on its webhooks; add the other stores one at a time |
| SH-2 | Plan and protected customer data of each store. **Confirmed 2026-12-30:** custom apps get Level 2 data (name, email, phone, address) only on stores on the **Grow plan or higher**; on a lower plan those fields come back empty | Confirm every store is on Grow or higher and request all four protected fields in the Dev Dashboard before activation; do not activate a store without them (customer matching cannot work, and from 2027-01-01 abandoned-checkout recovery links also need all four) |
| SH-3 | Privacy, cross-border processing and retention of Shopify personal data (B016, B025), including how long raw webhook payloads are kept; who answers Shopify customer data requests within 30 days | Settle B016/B025 for Shopify before any real data; blank processed payloads after 30 days; name one Super Admin as owner of data requests |
| SH-4 | History depth: import orders older than 60 days (`read_all_orders`). **Confirmed:** a Dev Dashboard app under a merchant organisation needs no Shopify approval for it | Request it, and import the full history once, so lifecycle stages and Customer 360 are complete |
| SH-5 | Orders without carrier tracking (local pickup, own delivery, carriers Shopify does not track): today they never become confirmed sales | Keep the strict rule at activation; decide afterwards whether staff may confirm delivery manually (a separate, audited action) |
| SH-6 | Stores whose currency is not EGP: reporting treatment (no conversion is made) | Activate EGP stores only; show any other currency per store and keep it out of EGP totals |
| SH-7 | Overlap with the existing websites' catalogues: which Shopify listings to link to master products | Staff link listings manually from the catalogue, as for the websites |
| SH-8 | Whether Shopify returns (the Returns API) should mark orders returned beyond full refunds | Not now: full refunds already mark the order returned; revisit after a month of data |
| SH-9 | ~~Detection of later identity changes~~ **Decided 2026-12-30** (finalisation prompt): detected and recorded for review with the website rules, never applied (§4.3 item 4) | — |
| SH-10 (added 2026-12-30, documentation check) | **Shopify organisation of the stores.** The client-credentials token request works only when the app and the store belong to the **same Shopify organisation**. A store owned by another organisation would need a different authorisation flow, which is not built | Keep every store in the Fine Touch merchant organisation and create each app there; report any store outside it before activation |
| SH-11 (added 2026-12-30, former store) | **Read-only comparison with the central CRM database.** The database-checked dry run of the former store's exports, needed for the real link/hold/import decisions and the plan digest. Forbidden by the import prompt ("even read-only") | Approve one read-only run on the server after the migrations, with aggregate output and the review file kept in `.local/` |
| SH-12 (added 2026-12-30, former store) | **Execution of the import.** Approval of `shopify.0004` and `unified.0008` (with the five B049 migrations) and of the reviewed plan digest, with an approval reference | Execute only the digest reviewed in SH-11, on the same day as the dry run, outside business hours |
| SH-13 (added 2026-12-30, former store) | **Review of held orders and identity reviews.** Who decides held orders (import as a separate sale or mark as the existing sale) and by when | One Super Admin, within two weeks of the import; marking "duplicate" whenever the register sale has the same customer and amount |
| ~~SH-14~~ (former store) | **Decided 2026-12-30** (owner prompt "Final Omnichannel, Shopify & Historical Data Release Readiness"): eligible fulfilled orders are owner-approved historical sales on a separate, audited basis (§4.9 item 4a). Previous recommendation: "Keep the strict rule … approve a separate, audited historical basis rather than changing §4.5" (followed) | — |
| ~~SH-17~~ (former store) | **Decided 2027-01-01** (owner prompt "Proceed with the following final decisions"): option (b), separate audited historical payment acceptance (§4.9 item 4c). Production run needs separate owner approval ([runbook §12](../Engineering/integration/shopify-history-import.md)) | — |
| SH-15 (added 2026-12-30, former store) | **Display name and former domain of the former store.** Defaults now "Shopify – Historical" / "Shopify – السجل التاريخي" (owner prompt 2026-12-30) and a placeholder domain | Keep the default name; supply the former `myshopify.com` domain before execution if wanted (optional, shown only on the stores screen) |

## 9. Acceptance criteria
- [x] Webhook HMAC verification, store binding, size cap, deduplication on (store, webhook ID), out-of-order protection (offline and database tests on the isolated database, §14).
- [x] Initial import and reconciliation from mocked GraphQL pages; idempotent re-run.
- [x] One CRM customer per phone across stores and channels; conflicts go to review.
- [x] Orders, payments and refunds counted once; carrier-delivered rule; COD recorded unverified and verifiable by staff; gateway-verified collections.
- [x] Store isolation: a store's secret cannot write another store's records.
- [x] Customer 360, sales list, dashboard and store report include Shopify figures correctly.
- [x] Everything disabled by default; nothing live without the activation approval.
- [x] Later identity changes recorded for review with the website rules, never applied; genuine conflicts flagged; privacy redactions excluded (SH-9, finalisation 2026-12-30).
- [x] Manual runs queued to the background worker with progress, outcome and stale-run recovery (finalisation 2026-12-30).
- [x] "Shopify" written the same in both languages; "All online stores" scope label.
- [ ] Connection to a real store: **not authorised** (SH-1).
- [x] Former store (§4.9): closed store, offline parsing of all seven exports, duplicate linking and holding, reconciliation with rollback, once-only execution, review and revert, validated on the disposable database with synthetic data (2026-12-30).
- [ ] Former store: read-only comparison with the central CRM (SH-11) and execution (SH-12): **not authorised**.

## 10. Dependencies and related BRDs
- **Depends on:** B040 (unified CRM), B041 (native sales boundary), B042 (identity, lifecycle, no test classification), B044 (interface).
- **Related:** B016, B025 (open), B047 (attribution reporting pattern).

## 11. Related technical decisions
[T037](../TDR/T037-shopify-commerce-integration-architecture.md) (Shopify integration architecture); T028 (unified views), T030 (identity), T033 (signed intake pattern).

## 12. Impact on existing requirements
- **B040 §15c P7 (D-A):** staff cash verification extended to Shopify cash-on-delivery orders (owner decision 2026-12-30). No other financial rule changes.
- **B040 channel list:** Shopify added as a third external sales channel, hidden until activation.
- Website synchronisation, Meta integrations, bots and n8n are unchanged.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-30 | Created; direction and local implementation approved; four owner decisions recorded; activation open | Owner prompt "B049 — Shopify Commerce Integration" and owner answers, 2026-12-30 |
| 2026-12-30 | Finalisation: SH-9 decided (detect and review, never apply); manual runs in the background; naming; activation prerequisites verified against the official documentation (SH-2 and SH-4 confirmed or corrected, SH-10 added, `read_customer_merge` scope added); recommendations added to §8b. Previous SH-9 text: "Detection of later identity changes for Shopify customers … Recommended: a Shopify baseline table in a later change, if wanted" | Owner prompt "Finalize B049 before release", 2026-12-30 |
| 2026-12-30 | §4.9 added: one-time historical import of the former Kent Shopify store into a closed store; SH-11 to SH-15 added. No previous decision changed | Owner prompt on the former Kent Shopify store, 2026-12-30 |
| 2026-12-30 | §4.9 revised: SH-14 decided (owner-approved historical recognition, item 4a); "Shopify – Historical" source label (4b); duplicate rule tightened: proximity alone never links, only an order-number identifier does (item 3; previously "the same amount within 3 days is the same sale and is linked"); SH-15 default name changed | Owner prompt "Final Omnichannel, Shopify & Historical Data Release Readiness — B045–B049", 2026-12-30 |
| 2027-01-01 | §4.9: the former store's history gets a read-only business dashboard (Digital channels → Shopify — Historical data: overview, orders, customers, products, payments, abandoned checkouts, discounts), independent of the live switches and of store administration, for holders of `shopify.view_reports`. The real exports were imported into an isolated local database to validate it. No business rule, permission or migration changed; production import still needs SH-11/SH-12 | Owner prompt "Fine Touch CRM — Complete Digital Channels and Shopify Historical Data Implementation", 2027-01-01 |
| 2027-01-01 | Shopify figures are part of the main Reports page for the Shopify source (per-store customers, open/cancelled/returned orders, verification evidence, payments to verify, refunds, abandoned checkouts, campaigns), without repeating the unified headline figures. Labels clarified, figures unchanged: confirmed sales of a former store are its owner-approved historical sales (no delivery confirmation); "Collected" becomes "Recorded payments (all orders)" (all payments the store recorded, including those on orders that are not sales, e.g. production EGP 699,699 = 656,699 on the 108 recognised sales + 43,000 on open orders); recorded payments are not verified collections; outstanding receivables concern confirmed sales only | Owner prompt "Fine Touch CRM — Unified Reports and Global Data Source Selector", 2027-01-01 |
| 2027-01-01 | Payment verification of the former store's orders (investigation, owner prompt "Historical Payment Verification and Sales Navigation Review"; no rule, calculation or data change). Its recorded payments appear in Payments to verify → *Online store payments* (renamed from *Website payments*; a source filter narrows it to *Shopify – Historical*), in the dashboard's *to verify* drill-down and in Payments with the Shopify source; each order opens in the CRM sale page. Cash-on-delivery money is verified there with the existing D-A staff verification (Super Admin: `business.view_sales` + `business.confirm_payments`; idempotent, audited, correctable; it never recognises an open order, invents delivery or changes the imported records). Shopify orders no longer show the website hand-off actions (nothing is ever sent to Shopify). A store's *manual* payments have no approved verification method and are explained as such; extending D-A to them is open decision SH-16. My work's online store count now uses the queue's scope (confirmed test records excluded). | Owner prompt 2027-01-01 |
| 2027-01-01 | **SH-16 decided** (owner prompt "Proceed with the final two approved improvements before deployment"): staff verification of manual payments imported from a permanently closed store, through the existing D-A service on its own basis `closed_store_manual_payment` (§4.5). No migration, no figure or recognition rule changed; the two production payments are left for Super Admins to verify in the application. | Owner decision |
| 2027-01-01 | §4.6 items 3–5: the abandoned checkouts become one workspace under Sales operations for every source that provides them (today Shopify only; the Kent websites keep no checkout data), with read-only details and the existing CRM actions (customer, customer notes, follow-up with a time for an employee who handles calls, reassignment, duplicate refusal). The original decision (show only, manual follow-up by a Super Admin, never automatic) is unchanged; the follow-up time is optional in the API, so the previous behaviour remains available. No migration | Owner prompt "Fine Touch CRM — Unified Abandoned Checkouts", 2027-01-01 |
| 2027-01-01 | **SH-17 decided** (option b): §4.5 item 5 and §4.9 item 4 revised, item 4c added: successful payments recorded in the closed former store's exports are accepted on a separate, audited basis, never verified; previously they stayed "recorded, not verified" and in the verification queue permanently. No amount, collection or receivable changes. Migration `shopify.0006` prepared, not applied | Owner prompt "Proceed with the following final decisions", 2027-01-01 |

## 14. Implementation and verification status
**Implemented locally on 2026-12-30; not committed, not deployed; every Shopify switch off.** See [T037 §15](../TDR/T037-shopify-commerce-integration-architecture.md), [Engineering/schema/shopify-commerce.md](../Engineering/schema/shopify-commerce.md) and [Engineering/integration/shopify-setup.md](../Engineering/integration/shopify-setup.md). Verification evidence: [Engineering/integration/shopify-validation-report.md](../Engineering/integration/shopify-validation-report.md).

**Verification (2026-12-30, disposable isolated database, synthetic data):** migrations forward, rollback and re-apply OK; `apps.shopify` 57/57; full backend regression 1,697 tests with no new failure; frontend 464/464 with typecheck, lint, format and build passing; 8 browser checks (20 assertions) passed in English and Arabic at desktop and mobile widths. Five defects found and fixed (report §5). Database-backed tests against the shared database remain BLOCKED by policy.

**Finalisation verification (2026-12-30, same disposable isolated database, synthetic data; [report §9](../Engineering/integration/shopify-validation-report.md)):** B042 lifecycle refresh defect fixed (regression tests fail with the former code, pass with the fix); SH-9 change detection and review, background runs, naming and the documentation-driven adapter changes implemented; migrations forward, rollback and re-apply OK with `shopify.0003`; full backend regression 1,721 tests with the same 54 pre-existing failing tests as before B049 and no new failure; frontend 474/474 with typecheck, lint, format and build passing; 36 browser checks passed in English and Arabic at desktop and mobile widths. Database-backed tests against the shared database remain BLOCKED by policy.

**Former store import (2026-12-30, disposable isolated database, synthetic data; [report §10](../Engineering/integration/shopify-validation-report.md)):** migrations `shopify.0004` and `unified.0008` forward, rollback and re-apply OK; history tests 35 (offline 15, database 20); a synthetic export set at the real store's scale imported, re-run, resolved, reconciled and reverted; the real exports parsed offline only (aggregate figures in [shopify-history-import.md](../Engineering/integration/shopify-history-import.md)). **Not run against the central CRM database; the production comparison is pending (SH-11).**

**Final release readiness (2026-12-30, disposable isolated database, synthetic data; [report](../Engineering/integration/final-release-readiness.md)):** SH-14 recognition (`shopify.0005`), the order-number link and probable-duplicate hold, and the "Shopify – Historical" source label are implemented. All 12 pending migrations went forward, back to the production state and forward again. Backend normal mode: 1,369 OK. Full suite on the disposable database: no new failure (53 pre-existing, analysed in report §6.3). Frontend: 476/476, and typecheck, lint, format and build pass. Real-browser end-to-end run: 145 assertions passed, 0 failed (history checks H1–H15, a navigation sweep, a disconnected state), with 373 screenshots. External acceptance against real stores is not done (SH-11, SH-12).

**SH-17 historical payment acceptance (2027-01-01, implemented locally, not committed or deployed):** migration `shopify.0006_history_payment_acceptance` (table `public.shopify_history_payment_acceptance`) **prepared, not applied in production**; command `import_shopify_history --accept-payments` (preview, `--apply` with digest and approval, `--void-acceptance`). Verified on the existing isolated database with synthetic exports: 8 new database tests pass (eligibility and exclusions, digest guard, idempotency, unique and no-delete guards, unchanged totals and imported records, queue and basis, void, staff verification precedence, transaction flags); backend offline 1,409 OK; frontend 498/498. Read-only preview on the isolated copy of the former store's exports: 108 payments, EGP 723,699.00, verification queue 108 → 0, confirmed sales, collections and receivables unchanged. The production figures are read only by the approved preview ([runbook §12](../Engineering/integration/shopify-history-import.md)).
