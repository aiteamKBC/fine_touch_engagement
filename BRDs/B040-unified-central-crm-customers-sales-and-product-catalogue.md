# B040 — Unified multi-channel central CRM: customers, sales history and product catalogue

| Field | Value |
|---|---|
| **ID** | B040 |
| **Created** | 2026-12-15 |
| **Last updated** | 2026-12-15 |
| **Status** | **Approved** 2026-12-15 (owner prompt "Phase 3 — Central CRM Database Implementation", subject to the final decisions in §4). Database foundation **implemented**; synchronisation, initial load and CRM screens not implemented (§14). |
| **Priority** | P1 |
| **Approval basis** | Requirements from the owner prompts "Phase 2 — Central CRM Database Investigation, Unified Data Model & Master ERD", "Phase 2 — Additional Read-Only Business Investigation" and "Phase 2 — Final Architecture Alignment"; approval and decisions D2–D16 from "Phase 3 — Central CRM Database Implementation" (all 2026-12-15). |

## 1. Business context
Phase 1 (B039) made the Engagement Center database the **central CRM** and imported 524 historical customers and 555 historical sales. Fine Touch sells online through **two permanent sales channels** (owner, 2026-12-15):

| Channel | Website | Verified content (read-only, 2026-12-15) |
|---|---|---|
| **Kent WNL** | 3D e-commerce website | 335 products incl. 29 furniture sets with explicit components; quote-led (3 priced products); quotation requests; no customer accounts; 1 order |
| **Kent Fine Touch** | 2D e-commerce website | 222 products, 259 variants with per-variant prices and stock; customer accounts; 8 orders; payments |

The catalogues partially overlap; Kent WNL also has newly added products and sets. Identical catalogues are not a requirement. No product identifier is shared between the channels, and no customer currently appears in more than one system ([source-databases.md](../Engineering/integration/source-databases.md)).

## 2. Problem statement
Customers, purchases, quotations and products are spread over three databases. Staff cannot see a customer's full history across channels and historical invoices, cannot report on all sales together or per channel, and cannot search the full product range of both channels when advising a customer.

## 3. Business requirements
**Multi-channel CRM**
1. One central CRM for all sales channels; **no separate CRM application per channel**.
2. A **Global Channel Selector** in the future CRM interface: **All Channels** (consolidated), **Kent WNL** (its products, customers, orders, sales, payments and quotations) and **Kent Fine Touch** (its products, customers, orders, sales and payments). The selection applies consistently across relevant modules, dashboards, searches, filters and reports.
3. **Historical sales** are included in consolidated reporting and remain independently filterable.
4. Every order and commercial record keeps its **original sales channel**.
5. Additional sales channels can be added later without a major redesign.

**Customers and sales**

6. One **Customer Directory** and **Customer 360** across both channels and historical records, with **no duplicate customers** (reliable identity resolution; uncertain cases reviewed, never merged automatically).
7. One **Sales History** with channel, date, source and status filters; imported records, provenance and reconciliation evidence preserved.
8. **Quotation requests are leads or sales opportunities**, never completed sales.
9. The CRM creates and manages its own customers **independently of storefront account creation**.
10. **Selective two-way synchronisation** where technically feasible and authorised, particularly customer creation and updates.

**Product catalogue**

11. Both channels' catalogue data is **stored locally** in the CRM: products, variants, furniture sets and components, categories, specifications, prices, media references and available inventory information, with source identifiers and relationships preserved.
12. A **Master Product Catalogue** with **gradual, verified linking** of equivalent products; matching never blocks import or synchronisation; channel-exclusive products are preserved.
13. Channel-specific prices, availability and furniture-set configurations are preserved.
14. **2D images and 3D media**, including future Supabase-hosted assets, are supported.
15. **Product administration remains in the channel applications.** Factory, warehouse and manufacturing management are out of scope.

**Application**

16. The CRM supports customer management, sales reporting, Customer 360, the product catalogue, leads, opportunities, quotations, support cases, follow-ups and employee management.
17. The comprehensive CRM is restricted to **Super Admin**; **agents** have restricted access to what their assigned work needs.
18. A professional business application; user-facing language follows AGENTS §9.

## 4. Decisions (approved 2026-12-15 unless stated)
External dependencies are requests E1–E9 in the [sync doc](../Engineering/integration/central-crm-synchronization.md) §7.

| # | Decision | Owner decision | How the design applies it |
|---|---|---|---|
| D1 | Which storefronts stay | Both permanent: Kent WNL and Kent Fine Touch (answered 2026-12-15, "Final Architecture Alignment") | Registry rows `kent_wnl`, `kent_fine_touch` (`crm.source_system`). |
| D2 | CRM → channel customer changes | **Approved:** customer creation and approved contact updates from the CRM, with selective two-way synchronisation where supported. | Outbound commands (`sync.outbound_command`) delivered only through a channel API: Kent Fine Touch account invitation/creation and contact updates (E3). Kent WNL has no customer accounts, so nothing is sent there until it has them (E6). |
| D3 | Automatic customer linking | **Approved:** link automatically on a valid, unique normalised phone number only when no conflicting identity evidence exists; uncertain matches go to review. | `crm.identity_review` queue; never merged automatically (resolver: synchronisation implementation). |
| D4 | Change capture | **Approved:** database triggers with a durable change log are the primary mechanism, not periodic fingerprint polling. Triggers never connect to remote databases or make network requests. | Channel-side `crm_sync.change_event` written by triggers in the same transaction (proposed installation SQL, not applied: needs separate authorisation, E7). Replaces the earlier technical resolution (polling). |
| D5 | Synchronisation speed | **Approved:** near-real-time (target: seconds) with periodic reconciliation. | Worker wakes on notifications with a short fallback poll; nightly and post-recovery reconciliation. Cost: channel Neon computes stay active while the worker runs (B017). |
| D6 | Order and payment statuses | **Approved:** unified statuses, original source statuses preserved. | `crm.channel_status_map` (data, not code); unmapped values report as `unknown` and are listed in `unified.unmapped_status`. |
| D7 | Test records | **Approved:** exclude confirmed test records from business reporting. | `crm.confirmed_test_record` → `is_test` on every unified view; reporting excludes it. Channel flags (E5) can feed it later. |
| D8 | Product media | References only, 2D and 3D, future Supabase (technical resolution, accepted with T028) | `unified.product_media` with media kind and storage provider. |
| D9 | Privacy and data access | **Approved:** restricted access and data minimisation. **Open:** final retention and privacy policies (B016/B025). | Allow-listed mirror columns (no credentials, secrets or channel staff notes); views expose CRM keys, not channel contact data; retention of mirrored personal data pending B025. |
| D10 | Channel-team agreements | Replaced by external requests E1–E9 (unchanged principle: owner-level credentials are never used by synchronisation). | Sync doc §7. |
| D11 | Cross-channel product equivalence | Gradual, verified linking; non-blocking; exclusives preserved (answered 2026-12-15) | `crm.master_product` + `crm.channel_product_link` (suggested → confirmed/rejected by staff). |
| D12 | Revenue measures | **Approved:** separate order values, confirmed sales, collected payments, refunds and returns. | Separate columns in `unified.sale` and `unified.payment`. Which channel statuses count as a confirmed sale is status-map data: only delivered/invoiced are marked today; other statuses stay "not decided" until the owner sets them. |
| D13 | Access | **Approved:** agents have restricted, work-related access; Super Admins have comprehensive CRM access. | Enforced in the future selectors/API (the selector never widens access). |
| D14 | Historical sales | **Approved:** part of consolidated reporting and independently filterable. | `source_system = 'historical_import'`, no channel; included in All Channels, excluded from single-channel views. |
| D15 | Shared product codes | **Approved:** supported without blocking initial synchronisation. | Optional unique `crm.master_product.product_code`; channel codes kept on listings (E8). |
| D16 | Calls and follow-ups | **Approved:** company-wide, with channel association where known. | No channel on calls; `leads_opportunity.channel_code` where an opportunity comes from a channel; Customer 360 entries show their channel when known. |

## 5. Options and trade-offs
See [T028](../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md) §4, the [master model](../Engineering/schema/central-crm-master-model.md) §1 and the [sync doc](../Engineering/integration/central-crm-synchronization.md) §3.

## 6. Agent recommendation
Approved; see §8. Next: authorise the channel-side change-capture installation and read-only roles (E1, E7), the synchronisation worker, and the initial load (with a dry run), in that order.

## 7. Reasoning
- **One engine, many channels.** A registry row plus a mirror schema and adapter adds a channel; nothing else changes.
- **History and channel provenance stay intact.** Unification happens in views; every row keeps its channel.
- **No silent merges** of customers or products.
- **Durable change capture that tolerates reordering.** Trigger events are committed with the business change; the worker always re-reads the current row, so event order and repetition cannot corrupt the copy.

## 8. Final owner-approved decision
**Approved 2026-12-15** (owner prompt "Phase 3 — Central CRM Database Implementation"): B040 with decisions D2–D16 as in §4; T028 accepted with trigger-based change capture (D4) and near-real-time synchronisation (D5). Authorised: additive migrations on the central CRM database only. Not authorised: changes to either channel database, live synchronisation, the initial external import, CRM screens.

## 9. Acceptance criteria
- Every sale, payment, quotation, opportunity and channel product carries its channel; the channel selector gives the same totals in every module for the same filters; All Channels = sum of channels + unattributed (historical) records.
- A customer present in both channels and/or history appears **once**, with every channel identity listed; ambiguous cases appear in a review queue.
- Quote requests appear as leads/opportunities and never in sales or revenue.
- Both catalogues are visible locally in full, including channel-exclusive products, specifications, availability, set configurations and 2D/3D media; product links never change channel prices or configurations.
- A deleted or changed product never alters what an earlier purchase shows.
- Synchronisation survives downtime without losing or duplicating changes; System status (Super Admin) shows freshness, conflicts and paused channels.
- No product can be edited in the CRM; a CRM customer change reaches a channel only through its approved interface and never echoes back.
- Agents cannot open the comprehensive directory, reporting or export.

## 10. Dependencies and related BRDs
B039 (central CRM, historical import), B038 (partially superseded), B035/B036 (customer master, one customer per phone, guest checkout), B027 (CRM/order integration), B031 (reporting), B016/B025 (residency, retention), B017 (budget: Neon compute), B002/B030 (roles).

## 11. Related technical decisions
T028 (Accepted 2026-12-15), T027, T022, T023, T020, T005, T010.

## 12. Impact on existing requirements
- **B027:** the order-system integration question is answered by this BRD.
- **B035/T022:** the hard-coded `source_system` lists are replaced by the registry (contract 2.2.0); the legacy `ecommerce` website code stays as a registry row (kind `integration`) for the existing operations. The on-hold website role is unchanged.
- **B038:** storefront customer and sales ownership is refined field by field (sync doc §2).
- **B039:** unchanged; historical sales stay CRM-owned and unattributed to a channel (D14).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-15 | Created (Draft) from the Phase 2 owner prompt and the read-only investigation | Requirements recorded; D1–D13 proposed, none approved |
| 2026-12-15 | Revised for the multi-channel alignment | Title changed (was "Unified central CRM: customers, sales history and product catalogue"). Channels named Kent WNL / Kent Fine Touch (were the "e-commerce"/"products" storefronts). D1 answered (was open: which storefront is live). D11 answered (was: optional staff-confirmed links, no matching). D4, D8 marked resolved (technical). D10 replaced by external requests E1–E8. D14–D16 added. Requirements 1–5, 8–9 and 11–15 added from the owner prompt; earlier requirements kept. |
| 2026-12-15 | **Approved** with final decisions D2–D16 (owner prompt "Phase 3 — Central CRM Database Implementation") | Previous states: D2 open (recommended: invitation and name/phone/email updates to Kent Fine Touch only); D3 open (recommended: link on phone when names do not conflict); **D4 resolved (technical) as Stage 1 hash-diff polling with an optional Stage 2 trigger outbox — replaced by the owner: triggers with a durable change log are primary**; D5 open (recommended: every 15 minutes in business hours) — replaced by near-real-time; D6 open (mapping in master model §4.2); D7 open (channel flags); D9 open; D12 open (recommended a single net revenue figure) — replaced by separate measures; D13 open (recommended scope as approved); D14 open (recommended unattributed) — approved as consolidated and filterable; D15 open; D16 open (recommended "not channel-specific" indicator). D10 now E1–E9. |
| 2026-12-16 | Implementation status updated (owner prompt "Synchronization and Data Quality Hardening") | Safeguards and monitoring implemented; migration prepared, not applied; decisions unchanged |
| 2026-12-16 | **Financial reporting rules approved** (owner prompt "Central CRM — Production-Grade Financial Data Quality and Synchronization Readiness"), §15 | Previously: D12 required separate measures without defining them; historical sales were counted as confirmed by the status map (540 sales), against B039 (337). Now: Option A for channel orders, B039 for historical sales, separate confirmed sales / collections / receivables (F1–F4) |
| 2026-12-16 | Implementation status updated (owner prompt "Central CRM — Controlled Production Synchronization Implementation") | Capture not installed, M12 not applied | Capture installed, channels live, worker pending |
| 2026-12-15 | Implementation status updated (owner prompt "Integrated CRM Implementation") | Initial snapshot, identity resolution, product suggestions, engine, API and screens implemented and verified; decisions unchanged; §14 previously listed these as not implemented |
| 2026-12-17 | Implementation status updated (owner prompt "Implement Customer 360° Side Drawer") | Customer profile was a page and a single-column drawer section without tabs, payments, quotations or channel-scoped figures; now the Customer 360 drawer on the Customers page ([record](../Engineering/integration/customer-360.md)); decisions unchanged |
| 2026-12-17 | Implementation status updated (owner prompt "Unified Engagement Center — Complete Application Experience & Business Integration") | Products, payments, opportunities, report figures, calls, employees and audit events were separate pages or plain lists; now one record drawer with related-record navigation across the application ([record](../Engineering/integration/record-drawer.md)); decisions and financial rules unchanged |
| 2026-12-17 | **Payment and collection workflow required and implemented (CRM side)** (owner prompt "Implement Payment & Collection Workflow and Business Dashboard Improvements"), §15c | Previously: no Kent WNL attempt state counted as collected; recorded and verified collections were not distinguished; the dashboard had no collection rate, order overview or action list; staff had no collection or refund action. Now P1–P6; actions unavailable until the website APIs exist; `business.0003` prepared, not applied |
| 2026-12-18 | Implementation status updated (owner prompt "Master Implementation, Remediation & Operational Readiness", 2026-12-18) | Historical sales could not be completed or corrected; website and historical returns were added together; the source selector offered all channels or one channel only | Controlled historical corrections (§14), returns split, five-way source selection; four migrations prepared, not applied; decisions unchanged |
| 2026-12-16 | **Dashboard rules approved and implemented** (owner prompt "Business Dashboard — Approved Implementation"), §15b | Previously: the dashboard showed a single "customers" total (all CRM records) beside buyers without a definition; channel purchases never advanced the lifecycle stage. Now: G1–G6. The lifecycle rule (G3) is prepared but inactive: crm.0008 is not applied |
| 2026-12-18 | Owner decisions C-02, F-01, F-06, F-07 implemented; production status confirmed | Return entries counted as orders; outstanding card count differed from its drill-down; undated records silently left out of date ranges; Kent Fine Touch prices shown as EGP; D2 staff requests not built | Purchase orders exclude historical return entries; outstanding verified/unverifiable split; undated records counted, flagged and listable; unknown catalogue currency (`unified.0003` prepared); website-account requests (D2) queued, not delivered. Owner confirmed the 2026-12-17 deployment (`ab2a362`, `business.0003`, `crm.0008`) and that change-capture installation was authorised | Owner prompt "Final Remediation and Deployment Readiness" |
| 2026-12-18 | **Permanent CRM data retention policy approved and implemented** | Deleting a website account unlinked it; orders, payments and lines removed from a website dropped out of sales, collections and the lifecycle count; customers could not be filtered by website account status | CRM customers, their links, lifecycle stage and financial history are kept when a website deletes records; removal is shown, never treated as cancellation, return, refund or reversal; suspicious mass deletions pause synchronisation until an authorised review; customer filter by website account status (active, disabled, deleted from website, no website account, unknown) | Owner prompt "CRM Customer Retention and Source Deletion Protection", 2026-12-18 |
| 2026-12-18 | **Order lines edited at the website** | Items removed from an order that still exists kept counting in product sales | Product sales follow the current order; removed items stay visible in the order history; a deleted order keeps all its items and payments; orders whose website changes do not add up are flagged "Needs review" without any financial adjustment | Owner prompt "final targeted correction", 2026-12-18 |
| 2026-12-27 | **Business actions D-A, D-C and D-D approved and implemented locally** (§15c P7–P9) | P5 allowed no CRM record of a collection; quotation requests waited for an assignment rule; a cash refund could be offered from recorded (unverified) money | Staff cash-collection verification for cash-on-delivery orders as an exception to P5; manual quotation assignment by Super Admins; cash refunds limited to verified cash. D-B deferred. `business.0006` prepared, not applied; not committed or deployed | Owner prompt "Approved Business Actions — Final Implementation Scope" |
| 2026-12-27 | **P5 revised by B041 for direct sales** | P5: no CRM record of orders or collections except D-A verification | Sales created in the Engagement Center (B041, T029) have their own orders, collections, verification and refunds, reported through the same unified views under the *Direct* scope; P5 still governs website orders. Local, not deployed | Owner prompt "Complete Business Capability Implementation" |
| 2026-12-28 | **D3/D7 and the lifecycle rule revised by B042** | D3/D7: a record with a test sign (name, local page or e-mail words such as demo/test/example) went to review instead of being captured; the lifecycle rule counted website purchases only and historical stages reflected paid sales only | Test suspicion is a flag raised after capture (e-mail never a sign); genuine conflicts stay in review. The customer stage uses one purchase rule for every source (`is_purchase`, payment evidence not required); G2 `is_qualifying_purchase` and every financial figure are unchanged (B042, T030; implemented locally, not deployed) | Owner prompt "Implement Customer Identity, Lifecycle, Historical Reconciliation and Customer Merge", 2026-12-28 |
| 2026-12-28 | **D3/D7 and G2 revised by the final B042 corrections** | Test signs raised a post-capture flag that kept sales out of purchases; confirmed test marks and open flags excluded records from figures; a phone under a different name went to review; imported unpaid or unknown payments were never settled | No automatic test classification: only an explicit, audited Super Admin UAT cleanup removes records from figures; phone-driven matching links a single phone owner even when the name differs; imported historical sales with unpaid or unknown payment can be settled as paid for the historical baseline through separate, auditable settlement records (basis `historical_settlement`; originals unchanged; never website, native or future sales) (B042, T030; implemented locally, not applied) | Owner prompt "Complete the final targeted corrections to B042…", 2026-12-28 |
| 2027-01-01 | **P3 note: closed Shopify store exception (SH-17)** | A closed store's recorded payments stayed "recorded, not verified" permanently | Accepted from the closed store's own records on a separate, audited basis, never verified; amounts unchanged ([B049](./B049-shopify-commerce-integration.md) §4.9 item 4c) | Owner prompt "Proceed with the following final decisions", 2027-01-01 |

## 14. Implementation and verification status
- **Database foundation implemented 2026-12-15** (M1–M6: `crm.0006`, `channel_sync.0001`, `channel_mirror.0001`/`0002`, `leads.0003`, `unified.0001`), then **M9–M11** (`crm.0007`, `unified.0002`, `business.0001`/`0002`) on 2026-12-15 (owner prompt "Integrated CRM Implementation"). Existing records verified byte-identical by read-only fingerprints (524 pre-existing customers, 555 historical sales, 857 source rows including the 179 held rows). Details: [central-crm-master-model.md](../Engineering/schema/central-crm-master-model.md).
- **Implemented 2026-12-15 (Integrated CRM Implementation):**
  - one-time initial snapshot of both channels through the existing connections in enforced read-only transactions (Kent Fine Touch 2,739 rows, Kent WNL 1,701; integrity re-verified);
  - D3 identity resolution (1 customer created from Kent Fine Touch with 2 channel links; 6 records queued for review as suspected test records) and D11 product suggestions (6, awaiting staff confirmation; none confirmed automatically);
  - the synchronisation engine (built, not live), the business API (`/api/v1/crm/`, [API_CONTRACTS.md §6](../Engineering/API_CONTRACTS.md)) and the bilingual CRM screens with the Global Channel Selector (D2 view filter; D13 roles: agents see customers and the catalogue without sales amounts; Super Admins see everything; D14 historical sales in All channels only).
- **Verified:** backend offline suite 508 passed (1 skipped); frontend 128 tests, lint, typecheck and build pass; agent permissions scanned against the real data (no sales amount reaches an agent; 13 Super Admin endpoints answer 403); real-browser check of every screen in Arabic and English against the real data through a read-only harness; dashboard figures reconcile with the database per channel. Database tests: **BLOCKED** (no isolated test database).
- **Not implemented or not started:** channel-side change capture and reader roles (E1, E7, E9: separate owner authorisation), recurring synchronisation (needs those and Redis/Celery, T010), outbound customer delivery (E3), the quotation assignment rule, retention of mirrored personal data (D9, B025), Kent WNL media (E2), CRM roles M7 (deferred: no consumer yet).
- Record: [implementation checkpoint](../Engineering/integration/central-crm-integrated-implementation-checkpoint.md).
- **Hardening 2026-12-16:** synchronisation correctness and data-quality safeguards and the Super Admin monitoring panel implemented (migration `channel_sync.0002_hardening` prepared, not applied; nothing activated). Open business decisions surfaced: historical "confirmed sale" definition (reports count 540 sales, the approved import rule 337), confirmed-but-unpaid channel orders, returns without refund records, Kent WNL refund amounts, suspected test records, the quotation assignment rule. Record: [hardening checkpoint](../Engineering/integration/central-crm-sync-hardening-checkpoint.md).
- **Financial data quality 2026-12-16:** the §15 rules are implemented in every report, list, profile and filter, and reconciled read-only against the CRM and both channel databases (34 of 34 checks). Before → after: confirmed sales 543 / 3,599,978.52 → 340 / 3,246,913.52; the difference is the 160 register rows, 40 January sales with unknown payment status (349,765.00) and 3 unpaid sales (3,300.00). Incomplete figures are labelled; open decisions are listed in the checkpoint. Inbound and two-way synchronisation: NO-GO. Record: [financial readiness checkpoint](../Engineering/integration/central-crm-financial-readiness-checkpoint.md).
- **Controlled production synchronisation 2026-12-16** (owner prompt "Central CRM — Controlled Production Synchronization Implementation"): M12 applied; change capture and the read-only reader installed on both channel databases (channel owners' authorisation confirmed by the owner); starting positions set; both channels live with verified capture. Business data unchanged in the CRM and both channels; financial figures identical (34 of 34 checks). **Inbound: NO-GO for unattended operation** (no continuous worker; failure recovery not verified in production). **Two-way: NO-GO.** Record: [production synchronisation checkpoint](../Engineering/integration/central-crm-production-sync-checkpoint.md).
- **Business dashboard 2026-12-16** (owner prompt "Business Dashboard — Approved Implementation"): the §15b rules, the order-status breakdown, the three customer metrics and the side-drawer drill-downs are implemented. They were reconciled read-only against the central CRM (243 of 243 checks; Kent Fine Touch status baseline matched exactly). The lifecycle rule is implemented but **inactive**: `crm.0008` is prepared and **not applied**, the setting is off, and there is no production backfill. Integration tests against a database: **NOT VERIFIED** (no isolated test database). Record: [business-dashboard.md](../Engineering/integration/business-dashboard.md).

- **Customer 360 side drawer 2026-12-17** (owner prompt "Implement Customer 360° Side Drawer"): the Customers page opens a customer in the side drawer; the profile is organised in tabs (overview, orders, payments and refunds, contact details, quotations and opportunities, calls and follow-ups, activity). It uses the §15/§15b/§15c rules, the selected channel and the existing permissions. No migration, model or permission change; financial rules unchanged. Verified: backend 661 offline tests (1 skipped), frontend 175; read-only reconciliation 474 of 474 (sampled customers per channel and all-customer totals = dashboard); real-browser check in English, Arabic and as an agent (desktop and mobile). In the current data only historical sales are linked to customers (website orders, quotation requests and calls are not yet linked), so multi-channel profiles are verified with synthetic fixtures only. Database integration tests: **NOT VERIFIED**. Record: [customer-360.md](../Engineering/integration/customer-360.md).
- **Unified record drawer 2026-12-17** (owner prompt "Unified Engagement Center — Complete Application Experience & Business Integration"): every list opens its records in the shared side drawer, with related records navigable inside it (Back, context kept, Escape/outside click/close, unsaved-change protection, RTL and mobile). Adds Product 360 (completed orders, units, value, buyers, unidentified purchasers, quotation requests; historical sales are not linked to products and are not included), payment detail (recorded vs verified), opportunity detail (no derived probability or forecast) and drillable reports. Same §15/§15b/§15c rules and permissions; no migration, model or permission change. Verified: backend 679 offline tests (1 skipped), frontend 186; read-only reconciliation 1,514 of 1,514; real-browser check in English, Arabic and as an agent (desktop and mobile). Opportunities, opportunity links and call-to-customer links have no data yet and are verified with synthetic fixtures only. Database integration tests: **NOT VERIFIED**. Record: [record-drawer.md](../Engineering/integration/record-drawer.md).
- **Payment and collection workflow 2026-12-17** (owner prompt "Implement Payment & Collection Workflow and Business Dashboard Improvements"; §15c): evidence basis on every collection, the new dashboard sections and drill-downs, and the order payment and collection section are implemented. Staff actions are **unavailable** (no website financial API yet); `business.0003` is **prepared, not applied**. Verified: backend 646 offline tests, frontend 166; read-only live checks match the acceptance example and every drill-down (54 of 54; dashboard 243 of 243); synthetic scenarios 45 of 45. Database integration tests: **NOT VERIFIED**. Record: [payment-collection-workflow.md](../Engineering/integration/payment-collection-workflow.md).
- **Remediation and operational readiness 2026-12-18** (owner prompt "Master Implementation, Remediation & Operational Readiness", 2026-12-18):
  - historical sales can be completed or corrected by authorised staff through a controlled form: only listed fields, a required reason, optional evidence, the value seen for each change (a concurrent change is refused), unknown kept apart from zero, the original value and every change kept in an append-only log and the audit log, no automatic correction and no reimport (prepared migrations `sales_history.0003` and `business.0004`, not applied: until then corrections are refused);
  - website returns and historical return entries are reported separately and never added together; failed refunds no longer count as refunds;
  - the source selector offers All sources, All websites, Kent WNL, Kent Fine Touch and Historical sales, applied to every figure, list and customer page; collection rates are always computed from amounts;
  - customer list sales figures use the same rules as the dashboard; unknown amounts are counted apart from confirmed zeros; product rankings group one product across channels;
  - test calls and callbacks are kept apart from real work; synchronisation hardening items Y-01..Y-04 done in code (nothing activated);
  - record: the final report of that prompt; migrations in [database.md](../Engineering/database.md).
- **Business actions 2026-12-27** (owner prompt "Approved Business Actions — Final Implementation Scope"; §15c P7–P9), **implemented locally, not committed or deployed:** staff verification of cash-on-delivery collections with history and controlled correction, the verified / partially verified / unverified / outstanding split on the dashboard, sales, order and payment details, drill-downs and exports; cash refunds limited to verified cash; manual quotation assignment with an audited history and the assigned employee's access. The quotation assignment rule listed above as not implemented is now decided (P8). Migration `business.0006` **prepared, not applied**. Verified: backend offline suite 982 (1 skipped), frontend 290; read-only check against the primary database without the new table (figures unchanged). Database integration tests: **BLOCKED** (no isolated test database). D-B and the website end-to-end acceptance tests remain open. Record: [payment-collection-workflow.md §4a–§4c](../Engineering/integration/payment-collection-workflow.md).

## 15. Financial reporting rules (owner decision 2026-12-16)
Approved by the owner in the prompt "Central CRM — Production-Grade Financial Data Quality and Synchronization Readiness" (Option A). Definitions and field-level detail: [central-crm-financial-reporting.md](../Engineering/schema/central-crm-financial-reporting.md).

| # | Rule |
|---|---|
| F1 | A delivered channel order that was not returned is a **confirmed sale**, whatever its payment status. |
| F2 | **Confirmed sales**, **collected payments** and **outstanding receivables** are separate figures, never added together. An unpaid delivered order is a receivable, never collected revenue. |
| F3 | Historical sales follow B039: a confirmed purchase is paid with a total above zero. Returned, not-paid, unknown-status and zero-value rows are not purchases. |
| F4 | Customer-register rows are past relationships, not orders or purchases. |

Also required (same prompt):
- cancelled and returned orders are never confirmed sales;
- gross collections, confirmed refunds and net collections are distinguished;
- receivables come only from reliable source evidence;
- missing amounts, unknown payment states and missing currencies are never turned into zero or a default, and affected figures are marked incomplete;
- payment amounts are never inferred from order totals without an approved, verified source rule;
- records under review as possible tests stay in the totals with their impact shown, and are never classified or deleted automatically.

## 15b. Business dashboard, customer metrics and channel-purchase lifecycle (owner decision 2026-12-16)
Approved by the owner in the prompt "Business Dashboard — Approved Implementation". Screen, drawer and verification: [business-dashboard.md](../Engineering/integration/business-dashboard.md); API: [API_CONTRACTS.md §6.2](../Engineering/API_CONTRACTS.md).

| # | Rule |
|---|---|
| G1 | **Suspected test records:** these stay in the totals, with a prominent warning and their impact shown. Customers who share identity evidence with them (customer C1 on 2026-12-16) are surfaced for the review workflow. Nothing is classified, merged, deleted or deactivated automatically. |
| G2 | **Qualifying purchase:** a confirmed sale (§15) with a resolved customer that is not a suspected test record. Cancelled, returned, confirmed-test and unresolved suspected-test orders never qualify. Payment is not required (Option A). |
| G3 | **Website lifecycle:** the first delivered, non-returned qualifying website order makes the customer a Customer; two or more distinct qualifying purchases make a Repeat Customer. The rule is idempotent, never downgrades a stage, preserves history, and does not backfill production. |
| G4 | **Three customer metrics, never mixed:** <br>• **CRM contacts:** all-time, active, every stage. <br>• **Buyers:** distinct customers with qualifying purchases in the selected channel and period. <br>• **Repeat buyers:** buyers with two or more qualifying purchases. <br>Customers are deduplicated by CRM customer; unresolved identities are not buyers. The screen explains the difference between confirmed sales and buyers: confirmed sales = qualifying purchases + suspected-test sales + sales without an identified customer. |
| G5 | **Order status breakdown:** count, value and share for each status, with website orders and historical sales kept apart. Nothing is hard-coded. |
| G6 | **Drill-down:** every figure with records behind it opens them in a side drawer without leaving the dashboard. The drawer's count and total equal the figure, regardless of paging. Permissions are enforced by the backend. |

**Activation of G3:**
- G3 is implemented, but writes nothing until both of these happen:
  - migration `crm.0008_channel_purchase_lifecycle` is applied through the guarded procedure (recorded as applied on 2026-12-17; documented as not applied until 2026-12-18);
  - `FTEC_CRM_CHANNEL_LIFECYCLE_ENABLED` is turned on.
- Applying the migration and any production evaluation need separate owner authorisation.

## 15c. Payment, collection and refund workflow (owner decision 2026-12-17)
Required by the owner in the prompt "Implement Payment & Collection Workflow and Business Dashboard Improvements", after the read-only audit "Payment, Collection & Refund Lifecycle — Business Process Audit". Workflow, website-team requirements and verification: [payment-collection-workflow.md](../Engineering/integration/payment-collection-workflow.md); API: [API_CONTRACTS.md §6.3](../Engineering/API_CONTRACTS.md); figures: [central-crm-financial-reporting.md §3a](../Engineering/schema/central-crm-financial-reporting.md).

| # | Rule |
|---|---|
| P1 | Order, payment and refund statuses are independent; none is derived from another. Option A (§15 F1) is preserved. |
| P2 | Electronic payments: a verified gateway confirmation (Kent WNL attempt state `PAID`) establishes payment automatically and is counted once per order. Pending, failed, expired and authorisation-only states never count. Kent Fine Touch payments are not assumed verified. |
| P3 | Cash on delivery stays unpaid until collection is confirmed; delivery never implies collection. Staff can confirm delivery and collection together, or collection of an already delivered order. A paid flag without evidence stays distinguishable from a verified collection. *(Closed Shopify store exception, SH-17, 2027-01-01: successful payments recorded in a permanently closed store's original exports are accepted on a separate, audited basis, reported separately and never counted as verified; [B049](./B049-shopify-commerce-integration.md) §4.9 item 4c.)* |
| P4 | Returns are excluded from completed sales and are not proof of a refund. Only confirmed refunds reduce net collections; duplicate or excessive refunds are refused; electronic refunds are never issued from the CRM. |
| P5 | The websites stay authoritative (B038). Staff actions (Super Admin, `business.confirm_payments`) are sent to the website financial API; the CRM keeps no competing ledger. Without that API an action is shown as unavailable: nothing is pretended, queued, recorded or counted, and no mirror changes. |
| P6 | Dashboard sections: Sales and collections (completed sales, collected from completed sales, outstanding, collection rate, average completed order, recorded vs verified), Order overview, Financial summary (gross recorded collections, confirmed refunds, net recorded collections, warnings), Customers (unchanged), Action required. Every metric opens its records with an exactly reconciled count and amount. |
| P7 | **Cash collection verification (D-A, approved 2026-12-27; an explicit exception to P5).** Super Admins (`business.confirm_payments`) confirm cash actually collected for website cash-on-delivery orders (in progress, completed or returned): full or partial amount, date and time (Cairo), the responsible employee or a named collection agent, a reference and an optional note, after a review step. Each confirmation is a permanent CRM record (append-only; never deleted); a wrong one is corrected with a required, audited reason, optionally replaced in the same step. Duplicate submissions, over-collection (beyond the order amount less gateway and earlier staff verification) and concurrent confirmations are refused. The website's order and payment records are never changed, and no sale, payment or recorded total is created or altered. "Succeeded" alone is not evidence. Online payments are never confirmed by staff: they are verified automatically from gateway evidence only (P2, unchanged); later gateway evidence takes precedence, so nothing is counted twice. *(Extended 2026-12-30 by the owner's B049 answer: also Shopify cash-on-delivery orders; [B049](./B049-shopify-commerce-integration.md) §8a.)* |
| P8 | **Quotation assignment (D-C, approved 2026-12-27).** The assignment rule is manual: a Super Admin with operations supervision assigns or reassigns a website quotation request to an active employee who handles calls, with a follow-up time. The request then appears in that employee's follow-up list and the employee can open it. Every assignment is audited; quotation data, prices and the website status are unchanged. No pricing or catalogue management. |
| P9 | **Refund protection (D-D, approved 2026-12-27).** Collection, delivery, return and refund stay separate events. A cash refund requires a verified cash collection and never exceeds the verified cash less confirmed refunds (backend-enforced, explained in Arabic and English). Electronic refunds are recognised from gateway evidence only. A refund is never inferred from a returned or cancelled order. Actions that depend on a missing website integration stay unavailable; nothing is simulated. |

D-B (a returns module) is **deferred**: existing return information and the refund review indicators are kept.

**Dependencies:** each website must deliver the financial API in [payment-collection-workflow.md §6](../Engineering/integration/payment-collection-workflow.md); migration `business.0003` (prepared, not applied) must be applied before anyone holds the permission. P7 needs migration `business.0006_collection_verification` (prepared 2026-12-27, **not applied**); until it is applied, verification answers 409 `verification_unavailable` and every figure is computed exactly as before. Out of scope: bank settlement, courier systems, ledgers, profit, multi-level approvals, new gateways, deposits.
