# B041 — Native Engagement Center sales: quotations, reservations, orders, payments, fulfilment and service cases

| Field | Value |
|---|---|
| **ID** | B041 |
| **Created** | 2026-12-27 |
| **Last updated** | 2026-12-27 |
| **Status** | Approved (scope); **implemented locally, not committed, not deployed**. Migrations prepared, not applied |
| **Priority** | P1 |
| **Approval basis** | Owner prompt "Fine Touch Engagement Center — Complete Business Capability Implementation", 2026-12-27 ("implement the approved work locally, test it, and prepare one coherent release for manual review and deployment"), building on the 77-journey Full Business Journey Assessment (2026-12-27). Decisions that the prompt did not settle are listed in §8b and stay **Open** |

## 1. Business context
Until now the Engagement Center could see sales but not make them. Every order, payment and refund came from the two websites (Kent WNL and Kent Fine Touch) or from the historical import (B038, B039, B040 P5). Sales staff who closed a deal by phone, WhatsApp, Facebook, Instagram or in the showroom had nowhere to record the quotation, the reservation, the order, the money collected or the after-sales case. The journey assessment of 2026-12-27 found 24 gaps (GAP-01 to GAP-24) along the path Customer → Lead → Opportunity → Quotation → Reservation → Order → Payment → Fulfilment → Completion → After-sales.

## 2. Problem statement
- Direct (non-website) sales are invisible to reporting and to the customer record.
- Opportunities have no stages, value, loss reasons or conversion trail.
- Collections taken by staff cannot be recorded, verified or refunded, except as the D-A verification of website cash-on-delivery orders.
- No service-case record links a customer complaint to an order.
- Work cannot be handed over when an employee leaves or is suspended.

## 3. Business objective
Make the Engagement Center the **system of record for its own direct sales** while the websites stay authoritative for their orders, payments and stock.

## 4. Requirements
1. **Customers.** Creation, editing, several contacts, archive and notes already exist (2026-12-18). New: a customer profile records the acquisition channel (phone, WhatsApp, Facebook, Instagram, showroom, website-assisted, website, referral, returning, corporate, other) and a note; Customer 360 lists the customer's quotations, reservations, orders and service cases. A separate corporate-customer type (company with several people) is **not** implemented: it changes the shared `crm` contract and waits for a decision (register BD-14).
2. **Opportunities.** Each opportunity has a stage (new, contacted, qualified, proposal, negotiation), an estimated value, ownership and reassignment, a won outcome linked to the resulting order, and a lost outcome with a required reason and note. Pipeline reporting counts opportunities by stage and value.
3. **Quotations.** Quotations are independent of the websites and have their own number (`QT-YYYY-NNNNNN`). Each line keeps a snapshot of the product, variant, catalogue price, agreed price and discount. A quotation has a validity date (14 days by default), revisions (`-R1`, `-R2`; a revision supersedes its predecessor), and send, accept, reject and cancel actions. An expired quotation cannot be accepted. A quotation converts to an order **once**.
4. **Reservations** (`RS-…`). Statuses: inquiry, requested, confirmed, expired, converted, cancelled. The hold lasts at most 90 days; a scheduled task expires overdue holds. A reservation **never reserves or deducts website stock**: availability is informational only.
5. **Native orders** (`SO-…`):
   - Order content: the customer, several products and variants, quantities, agreed prices and authorised discounts. A price that differs from the catalogue, or a line outside the catalogue, needs the price-override permission. Any discount needs the discount permission.
   - Order details: delivery charge, sales channel (phone, WhatsApp, Facebook, Instagram, showroom, website-assisted, corporate, other), responsible employee and full history.
   - Entry points: Sales, Customer 360, Customer Management and the Agent Workspace.
   - Identifiers and money records are independent of the websites. A native order is **never** written to a website database and is never presented as a website order.
6. **Fulfilment.** An order moves from confirmed through preparing, ready for dispatch, shipped and delivered to completed. Failed and postponed delivery (the order is then shipped again or cancelled) and cancellation each need a reason. A delivered order cannot be cancelled (returns are deferred, D-B). Delivered and completed orders count as confirmed sales (Option A, B040 §15). Order lines can be edited only while the order is confirmed.
7. **Finance:**
   - **Collections.** Several collections per order (cash, card, bank transfer, mobile wallet, Instapay, cheque, other), each with a reference and evidence.
   - **States.** A collection is *recorded* (collected, not yet verified), *verified* by a second employee (never the recorder) holding the verification permission, or *voided* (with an optional corrected replacement). History is append-only.
   - **Balances.** Collected, verified, outstanding (receivable) and refundable amounts are calculated on the server. Overpayment is refused, and collections against a cancelled order are refused. Creating an order is **never** treated as payment.
   - **Refunds.** A refund goes through requested and initiated to completed, or is cancelled. A request is capped at active collections less open refunds. **Completion is capped at verified money less completed refunds** (the D-D rule, B040 P9).
8. **Service cases** (`CS-…`). A case is linked to a customer and optionally to an order (native or website). It has a category, a priority, open → in progress or waiting for the customer → resolved → closed (or cancelled), with a required resolution, and notes. Returns stay deferred (D-B): a case may record a return *request* but never moves stock or money.
9. **Employees and permissions.** New permissions: view, manage, override price, apply discount, cancel, record payments, verify payments, manage refunds, manage cases, supervise work.
   - Agents get manage, record and cases by default. Super Admins get everything.
   - Agents see only the documents they are responsible for or created.
   - Work transfer moves open opportunities, quotations, reservations, orders and cases from one employee to another in one audited step, for handover or suspension.
10. **Reporting.** A new *Direct* scope sits beside Kent WNL, Kent Fine Touch and Historical in the channel selector. Direct sales flow through the same unified views and finance rules as every other source, so the dashboard, sales lists, payments, Customer 360 and exports reconcile. Additional reports: sales by employee and by sales channel, the pipeline, operations (awaiting fulfilment, overdue, open cases) and acquisition. No new KPI is invented.
11. **Integrity.** The database enforces all of these:
   - idempotency keys, optimistic version checks and transactions;
   - CHECK constraints and protected foreign keys;
   - triggers that forbid deletion, guard status transitions and keep payments, events and activities append-only;
   - audited transitions and price snapshots.
12. **Future channels.** WhatsApp, Facebook, Instagram and telephony are recorded only as sales and acquisition channel values. No integration is built and none is simulated.

## 5. Options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Native records in the Engagement Center, unified with website data in reporting (chosen) | One place for direct sales; reconciles with existing views; websites untouched | New financial records to govern (verification, refunds) |
| B. Create orders on the websites through their APIs | Single order system | Website APIs do not exist (E3); writes to websites are prohibited |
| C. Keep direct sales out of the CRM | No new governance | Leaves GAP-01 to GAP-24 open |

## 6. Agent recommendation
Option A.

## 7. Reasoning
It is the only option that is buildable without touching either website, and it reuses the approved D-A and D-D patterns.

## 8. Final owner-approved decision
Option A, as specified in §4 (owner prompt of 2026-12-27). **B038 and B040 P5 are revised for direct sales only:** the websites remain the system of record for website customers' website orders, payments and stock; the Engagement Center is the system of record for the sales it creates.

### 8b. Decisions still open (defaults implemented where the prompt required the capability)
See the consolidated register in the release package. In short:
- Implemented as configurable or recommended defaults, owner confirmation requested:
  - verifier separation (BD-6): the verifier is always a different employee from the recorder (service check and database CHECK, never relaxed). A site with a single authorised verifier cannot verify that verifier's own entries: a second employee must hold `verify_payments`, and until then such collections stay recorded but unverified;
  - agent visibility of own documents only (BD-9);
  - stock is informational (BD-4).
- Discount authority (BD-5, revised 2026-12-27, owner prompt "Final Release Closure"): nobody has unlimited discount authority. Discounts need `apply_discount`, and line and document discounts plus agreed prices below the catalogue price share one ceiling, `FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT` of the list value. The ceiling defaults to **0**, so no reduction is possible until the owner approves a figure (decision BD-5a). An approval workflow above the ceiling (BD-5b) is not built.
- Not implemented:
  - deposits as a distinct payment type (BD-3);
  - customer merge (BD-13): **approved and implemented on 2026-12-28 by [B042](./B042-customer-identity-lifecycle-reconciliation-and-merge.md)** without rewriting any record;
  - invoices (BD-16).
- Waiting for approval:
  - Supervisor and Finance roles (BD-8, B030: the permissions exist, the roles are not created);
  - activation of the lifecycle switch (BD-12).
- The expiry schedule (R-1) is configured: Celery Beat runs `orders.expire_due` daily at 00:15 Cairo time on the existing worker and beat services. It takes effect only when the release is deployed.

## 9. Acceptance criteria
- Every requirement in §4 is enforced on the backend and covered by offline tests.
- Synthetic database scenarios reconcile: order total = collected + outstanding; dashboard direct figures equal the sum of native orders; verified ≤ collected; completed refunds ≤ verified.
- These scenarios are prepared, but BLOCKED until an isolated test database is approved.
- No write reaches either website database. No website integration changes.

## 10. Dependencies and related BRDs
B035, B036, B038 (revised for direct sales), B039, B040 (P5 revised for direct sales; P7–P9 reused), B015 (audit), B030 (Supervisor role, open), B025 (retention, open).

## 11. Related technical decisions
[T029](../TDR/T029-native-sales-documents-ledger-and-unified-integration.md), T028, T023, T022.

## 12. Impact on existing requirements
- `unified` views gain native branches.
- Website order counts exclude native orders.
- The CRM contract goes to 2.5.0 (`crm.0009` lets native sales count as lifecycle evidence; the lifecycle switch stays off).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-27 | Created, approved in scope and implemented locally | Owner prompt "Complete Business Capability Implementation"; migrations `crm.0009`, `leads.0004`, `business.0007`, `orders.0001`, `orders.0002`, `unified.0005` prepared, not applied |
| 2026-12-27 | BD-5 revised: a discount ceiling (default 0) replaces unlimited discounts for permission holders; R-1 expiry scheduled daily in Celery Beat; BD-6 single-verifier requirement documented | Owner prompt "Final Release Closure". Previous rule: holders of `apply_discount` could discount up to the full value, and the expiry task was not scheduled |
| 2026-12-28 | BD-13 approved and implemented by **B042** | Customer merge was deferred because it seemed to need rewriting historical records. B042 implements it as copy-and-retire with a read-through; no historical or financial record changes (T030; local, not deployed). Native orders, quotations, reservations and service cases of a merged customer appear under the surviving customer |
| 2026-12-28 | Quotations, reservations, orders and conversions can also be created from the unified sales workspace (**B043**) | No rule of this BRD changes: the workspace calls the same use cases with the same permissions, discount ceiling, conversion and payment rules (T031; local, not deployed) |
| 2026-12-31 | Mobile backend readiness defects fixed locally, not deployed (owner prompt "Fine Touch CRM — Mobile Backend Readiness & Remediation (Phases 0–5B)") | No rule changes; existing rules are enforced where they were not: (1) editing a quotation or order never changes the saved price of an unchanged item, and an edit that changes no money field keeps the saved amounts without re-checking price or discount authority (CORE-06; any money change is still priced and authorised as before); (2) a payment cannot be voided while requested or initiated refunds would exceed the remaining payments (the refund-request cap, CORE-07); (3) a repeated request key returns the first record only for the same content, otherwise 409 (CORE-08/09, the documented API contract); (4) amounts in different currencies are never shown as one total (CORE-05). Open for owner decision: a second approver for refund completion (CORE-04), payments dated before the order (CORE-15) |

## 14. Implementation and verification status
- **Implemented locally (2026-12-27), not committed and not deployed:**
  - backend app `apps.orders`, with its API under `/api/v1/crm/`;
  - changes in `leads`, `business`, `crm` and `unified`;
  - frontend screens: orders, quotations, reservations, service cases, the customer sales desk in Customer 360, the opportunity pipeline, work transfer, sales operations on the dashboard, the *Direct* channel scope and entry points in the Agent Workspace. All screens are in Arabic and English.
- **Verification on 2026-12-27:**
  - Backend: offline suite of 1,016 tests passed (1 skipped; final tree after the "Final Release Closure" changes, 2026-12-27); ruff check and format passed; `makemigrations --check` passed.
  - Frontend: vitest passed (26 files, 304 tests); tsc, eslint, prettier and the production build passed.
  - Read-only run of the new reporting code against the live views: the source totals reconcile and the *Direct* scope reports zero.
- **Not verified:**
  - The database integration tests (`test_native_sales_db.py`) are **BLOCKED**: there is no isolated test database.
  - The migration SQL has never been executed.
  - No browser or end-to-end verification has been performed.
- **Known limitations:**
  - The staff list offers active employees only. Work held by a suspended employee is transferred from that employee's page.
  - The channel selector does not filter the native document lists.
  - Product search for order lines uses the default catalogue scope.
  - The decisions in §8b are still open.
- **Production acceptance needs:** the owner-run migration and deployment (Engineering/schema/native-sales.md and the release runbook), the database tests on an approved branch, and UAT.
