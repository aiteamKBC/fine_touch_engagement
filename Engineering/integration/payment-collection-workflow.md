# Payment, collection and refund workflow (CRM side)

**Status:** 🟢 implemented 2026-12-17. The CRM side is complete. Staff actions are **unavailable** until each website delivers the financial API in §6, Migration `business.0003` is recorded as applied on 2026-12-17 (database.md, status correction 2026-12-18), so Super Admins hold `business.confirm_payments`.

**Owner prompt:** "Implement Payment & Collection Workflow and Business Dashboard Improvements" (2026-12-17), following the read-only audit "Payment, Collection & Refund Lifecycle — Business Process Audit".

**Governing documents:**
- [B038](../../BRDs/B038-e-commerce-platform-as-customer-and-sales-system-of-record.md): the websites own live orders and payments.
- [B040 §15–§15c](../../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md).
- [T028](../../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md).
- API: [API_CONTRACTS.md §6.1–§6.3](../API_CONTRACTS.md).
- Figure definitions: [central-crm-financial-reporting.md](../schema/central-crm-financial-reporting.md).

## 1. Principles
1. **Three independent statuses.** Order status, payment status and refund status are separate. None is derived from another.
2. **The websites are authoritative.** The CRM keeps no ledger of its own and never writes to mirrored website rows. A staff action asks the website to record the event. The website's record then reaches the CRM through inbound synchronisation, like any other website change.
3. **Option A is preserved.** A delivered, non-returned order is a completed (confirmed) sale whatever its payment status. Its unpaid amount is outstanding, never collected.
4. **Recorded is not verified.** Every collected amount carries its evidence basis, and an unverified amount is never shown as verified.

## 2. Evidence basis of a collection (`collection_basis`, `verification`)
| Basis | Meaning | Source |
|---|---|---|
| `gateway_verified` | The payment gateway confirmed it | A Kent WNL `payment_attempt` in state `PAID`: the gateway's transaction callback after signature verification. Approved as verified confirmation by the owner prompt of 2026-12-17. Only the latest `PAID` attempt per order counts (`DISTINCT ON`), so a repeated callback is never counted twice. |
| `historical_ledger` | Imported historical sale | B039 ledger rows |
| `staff_verified` | A Super Admin confirmed the cash was collected (cash on delivery, added 2026-12-27, §4a; and manual payments of a permanently closed Shopify store, SH-16, 2027-01-01) | Active rows of `business_collection_verification`, capped at the order amount less gateway-verified money |
| `historical_acceptance` | A successful payment recorded in a permanently closed Shopify store's original exports, accepted by the owner (SH-17, 2027-01-01). Never gateway- or staff-verified; reported separately; not awaiting verification | Active rows of `public.shopify_history_payment_acceptance` (closed stores only). The amount was already counted as collected, so totals, collections and receivables do not change. Staff verification keeps precedence |
| `recorded_unverified` | The website recorded money as received, with no verification evidence | Every Kent Fine Touch payment row (no gateway evidence is assumed). Also a Kent WNL order flagged paid without a `PAID` attempt: this one has no amount and is counted separately (`paid_without_verified_amount`). |

These states never count as collected: pending, failed, expired and authorisation-only attempts, any non-`PAID` attempt state, and an order total. A Kent WNL order-derived row is the amount **due** (`amount_basis = order_total_due`), never a collection.

## 3. Workflows
| Case | What establishes payment | CRM behaviour |
|---|---|---|
| Electronic (Kent WNL gateway) | A `PAID` attempt | Counted automatically as `gateway_verified`; it cannot be duplicated |
| Electronic (Kent Fine Touch) | Not verifiable from the website data | Recorded amounts are counted as `recorded_unverified` and listed under **Recorded payments to verify** |
| Cash on delivery, not yet delivered | — | The order is in progress (`open`). Action: **Confirm delivery and collection** |
| Cash on delivery, delivered, unpaid | — | A completed sale with an outstanding amount; it is never inferred as collected from delivery. Action: **Confirm collection** |
| Manual "paid" flag without evidence | — | Shown as recorded, not verified; listed for verification |
| Return | — | Excluded from completed sales. A return is not proof of a refund: money recorded as received with no refund record goes to **Returned orders for refund review** |
| Manual refund (cash, transfer or wallet) | A confirmed refund record from the website | Reduces net collections. Action: **Confirm manual refund**, limited to money collected by hand less refunds already confirmed. Gateway payments are refunded through the gateway only, never from the CRM. |

## 4. Staff actions (Super Admin, `business.confirm_payments`)
- **Endpoint:** `POST /api/v1/crm/sales/{sale_key}/financial-actions/{action}/`. See API_CONTRACTS §6.3.
- **Fields:** amount, date, method, and reference and/or note. The employee is the signed-in user and cannot be entered.
- **Validation (backend, authoritative):**
  - The action must be eligible.
  - The amount must be greater than 0 and no more than the outstanding or refundable amount.
  - The date must not be in the future or before the order date.
  - The method must be from the allowed list.
  - A reference or a note is required.
- **Eligibility:**
  - Delivery and collection: a website cash-on-delivery order in progress with an amount outstanding.
  - Collection: a completed order with an amount outstanding.
  - Manual refund: money collected by hand that has not been fully refunded.
- **Website connection not available (both websites today):**
  - `channel_port()` returns none.
  - The order screen shows the eligible actions as "Not available in the CRM: the website records this confirmation, and the order updates once it does" (Arabic: "غير متاح في النظام: يُسجِّل الموقع هذا التأكيد، ويُحدَّث الطلب بعد تسجيله."), with no button and no form. (2026-12-26: replaced the earlier label "Recorded on the website", which could be read as "already recorded"; owner prompt "CRM Business Actions Audit & Financial Operations Completion".)
  - The API answers 503 `website_integration_unavailable`.
  - Nothing is queued, stored, audited or counted, and no mirror row or figure changes.
- **Once a website API exists:**
  - The validated command is sent through the adapter. It is idempotent on `idempotency_key` and carries the expected state.
  - The audit event `business.financial_action` is recorded with the website's reference.
  - The screen says only that the website accepted the confirmation. The figures change when the website's own record arrives through synchronisation.
- **Interface:** the form has a review-then-confirm step, unsaved-change protection, and one idempotency key per form (a retry reuses it). It never shows a success message unless the website accepted.

## 4a. Cash collection verification (D-A, 2026-12-27)
Owner prompt "Approved Business Actions — Final Implementation Scope"; B040 §15c P7, an explicit exception to P5. API: API_CONTRACTS §6.3a.

- **Where:** Sales → open an order → *Payment and collection* → *Cash collection verification* → **Confirm cash collection** (Super Admin with `business.confirm_payments`). The same section shows the permanent history, each entry with **Correct**.
- **Eligible:** website cash-on-delivery orders that are in progress, completed or returned, with an order amount, while some of it is not yet verified. Online payments are never confirmed by staff (reason shown: verified automatically by the payment gateway).
- **Form:** amount (prefilled with what is not yet verified; partial amounts allowed), date and time in Cairo time, the responsible employee or a named collection agent, a reference and an optional note → **Review** (states the amount, date and reference, and that the website's records do not change) → **Confirm**.
- **Protection:** one request key per form (a repeated submission returns the first record); over-collection refused; a concurrent confirmation on the same order is refused (`verification_changed`) and the order refreshes; field errors return to the form.
- **Correction:** a required reason; optionally the corrected collection in the same step. The wrong record stays, marked corrected, with who, when and why. Both are audited.
- **Effect:** the order moves from *Not verified* to *Partially verified* or *Verified*; the dashboard, sales, order and payment details, drill-downs and exports show the verified, staff-verified, unverified and outstanding amounts. No sale or payment is created; recorded totals and the website's records are unchanged. When staff verify more cash than the website records, the order and the dashboard action list say so (*Verified cash not recorded on the website*).
- **Before the migration** (`business.0006`, prepared, not applied): the section explains that verification is not yet available and every figure is computed as before.
- **Presentation (2027-01-01 UI cleanup; no rule or figure changed):** the card shows each fact once. The verification status sits beside the verified amount; the *Not verified (recorded only)* badge is omitted when that status is shown; a refund row appears only when something was refunded or a refund needs review; the history and Shopify historical panel omit order facts already shown. The explanation of what a confirmation records appears in the form. One short note marks a payment recorded but not confirmed ("Recorded as paid; the collection has not been confirmed in the CRM yet"); the outstanding amount shows that nothing more is due.

## 4b. Refund protection (D-D, 2026-12-27)
- Collection, delivery, return and refund remain separate events; a refund is never inferred from a returned or cancelled order.
- **Confirm manual refund** requires a verified cash collection and is limited to verified cash less confirmed refunds; otherwise the order explains *Available only after the cash collection of this order is verified*. An order with nothing collected has nothing to refund.
- Electronic refunds are recognised from gateway evidence only (`online_refund_through_gateway`), never entered by staff.
- The action still goes to the website financial API (§4) and stays **unavailable** while no website API exists: nothing is simulated, queued or recorded.

## 4c. Quotation assignment (D-C, 2026-12-27)
- **Where:** Quotations → open a request → *Assignment* → **Assign** / **Reassign** (Super Admin with quotation access and operations supervision). The list shows an *Assigned to* column.
- The employee (active, handles calls) and a follow-up time (Cairo time) are chosen; reassignment carries the owner the screen showed, so a request moved meanwhile is refused, not overwritten. One open follow-up per employee and customer.
- The assigned employee finds the request in **Agent workspace → Follow-ups**, marked *Quotation request*, and opens it with **View request** (read-only; prices and the website status stay with the website).
- Every assignment and reassignment is audited. Quotation data is unchanged.

## 5. Dashboard sections
**A. Sales and collections**
- Completed sales.
- Collected from completed sales, split by evidence basis.
- Outstanding.
- Collection rate: collected from completed sales ÷ completed-sales value, one decimal.
- Average completed order: completed-sales value ÷ completed sales with an amount.

**B. Order overview** (rows add up to the total, in count and value)
- All orders, completed, in progress, cancelled, returned.
- "Other (status not determined)": payment unknown, not paid, unclassified. Shown only when not zero.

**C. Financial summary**
- Gross recorded collections, split by basis.
- Confirmed refunds.
- Net recorded collections.
- Warnings, including returns without a refund record.

**D. Customers:** unchanged.

**E. Action required**
- Completed orders awaiting collection.
- Recorded payments to verify.
- Returned orders for refund review.
- Open quotation requests (status not WON or LOST).
- Suspected test orders. These are the existing warning, with no new review process.
- Identity and product reviews (unchanged).

Every figure opens its records in the side drawer, using the same channel, dates and rules. The drawer's count and amount come from the backend summary of every matching record.

**Acceptance example, Kent Fine Touch (all dates), live read-only, 2026-12-17:**

| Figure | Value |
|---|---|
| Orders | 8 / 101,044 |
| Completed sales | 2 / 18,500 |
| Collected from completed sales | 2,500 (not verified) |
| Outstanding | 16,000 |
| Collection rate | 13.5% |
| Average completed order | 9,250 |
| Gross recorded collections | 19,000 (2 not verified) |
| Confirmed refunds | 0 |
| Net recorded collections | 19,000, with the returned-without-refund warning |
| Recorded payments to verify | 2 / 19,000 |
| Returned orders for refund review | 1 / 16,500 |

The 16,500 of the returned order is not in completed-sales collections. Synthetic full-refund scenario: refunds 16,500, net 2,500, outstanding 16,000, completed sales 18,500, gross 19,000.

## 6. Website financial API: minimum requirements (for each website team)
The CRM sends one command per action and needs a synchronous answer. The requirements for each website are:
1. **An authenticated endpoint**, server to server: a per-website credential stored in the CRM `.env` only, over TLS. It must accept `confirm_delivery_and_collection`, `confirm_collection` and `confirm_manual_refund`.
2. **The request** carries:
   - `idempotency_key`, `action`, `order_id`, `order_reference`;
   - `amount` (decimal string), `currency`, `occurred_on` (date), `method`, `reference`, `note`;
   - `employee_id`, `employee_name`;
   - `expected_payment_status`, `expected_collected_amount`, `requested_at`.
3. **Idempotency:** the same `idempotency_key` returns the original result and never records twice.
4. **Website-side validation:**
   - Refuse when the order no longer matches the expected state.
   - Refuse when the amount exceeds what is outstanding or refundable.
   - Refuse an action that is not allowed for the order (for example, a manual refund of a gateway payment).
   - Return a stable error code for each case.
5. **What the website records:**
   - **Collection:** a payment record (amount, date, method, reference, employee) and the order's payment status.
   - **Delivery and collection:** also the delivery status.
   - **Refund:** a refund record with its amount.
   - The website records each event once and in its own data.
6. **Response:** `{ "website_reference": "…", "status": "recorded" }`.
7. **Synchronisation:** the recorded rows must be captured by the existing change capture, so they reach the CRM mirrors and figures. Kent Fine Touch payment rows need a recorded **verification basis** (for example, a gateway transaction id or a staff confirmation) before the CRM can show them as verified.
8. **Kent WNL refunds:** the CRM needs a refund record with an amount. Gateway refunds stay in the gateway.

When an API is delivered, a new adapter is written behind `FinancialChannelPort` (provider code in an adapter, AGENTS.md §3). That adapter needs a TDR entry and owner approval before it is connected.

## 7. What is not done here (out of scope or blocked)
- 2026-12-27: D-B (returns module) deferred; website financial APIs still missing (collection, refund and delivery confirmations to the websites stay unavailable); Kent Fine Touch has no gateway evidence, so its online payments, if any, stay unverified until it provides some.
- **Blocked on the website teams (§6):** writing anything to the websites, and enabling the actions.
- **Recorded as applied 2026-12-17** (documented until 2026-12-18 as prepared, not applied): migration `business.0003_confirm_payments_permission`, which grants `business.confirm_payments` to Super Admins. The actions stay unavailable until each website delivers its financial API.
- **Out of scope:** bank settlement, courier systems, a CRM ledger, profit, multi-level approvals, new gateways, deposits, website changes.

## 8. Verification (2026-12-17)
- **Offline tests:**
  - backend 646 passed, 1 skipped;
  - `test_payment_workflow_offline.py` covers verified SQL, figure rules, summary, validation, submit, API and drill filters;
  - frontend 166 passed (`CrmPayments.test.tsx` is new);
  - lint, format, typecheck and build pass.
- **Read-only live checks** (session forced read-only; not committed):
  - `.local/payment_impl/check_live.py` matches the acceptance example;
  - `.local/payment_impl/drill_live.py`: 54 of 54 checks. Every new figure equals its drill-down per channel, and the overview rows add up;
  - `.local/dashboard_impl/reconcile.py`: 243 of 243.
- **Synthetic scenarios:** `.local/payment_impl/synthetic_check.py` runs the production SQL over isolated in-memory rows in a read-only session, with no writes: 45 of 45. It covers the full refund, a duplicate `PAID` callback, and a paid flag without an amount.
- **Database integration tests:** **NOT VERIFIED**, because there is no isolated test database.
