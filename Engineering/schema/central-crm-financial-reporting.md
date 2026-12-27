# Central CRM — financial reporting definitions

Status: **Implemented 2026-12-16** (owner prompt "Central CRM — Production-Grade Financial Data Quality and Synchronization Readiness"). Governing: [B040 §15](../../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md#15-financial-reporting-rules-owner-decision-2026-12-16), [T028](../../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md), B039 import rules ([sales-history.md §9](./sales-history.md)).

Code: `backend/apps/business/finance.py`. Every business selector uses it: dashboard, sales report, sales list and detail, payments, customer list, profile and timeline, product sales, top products and the channel filter. The Super Admin synchronisation monitor uses it as well. API fields: [API_CONTRACTS.md §6.1](../API_CONTRACTS.md#61-financial-figures-2026-12-16).

## 1. Approved decisions
| # | Decision | Source |
|---|---|---|
| F1 | **Option A (channel orders).** A delivered order that was not returned is a confirmed sale, whatever its payment status. | Owner, 2026-12-16 |
| F2 | Confirmed sales, collected payments and outstanding receivables are separate figures. They are never added together. An unpaid delivered order is a receivable, never collected revenue. | Owner, 2026-12-16 |
| F3 | **Historical sales follow B039.** A confirmed purchase is a sale with `payment_status = paid` and `total_amount > 0`. Returned, not-paid, unknown-status and zero-value rows are not purchases. | B039 (2026-12-15), confirmed 2026-12-16 |
| F4 | Customer-register rows (layout `customer_register`) record a past relationship. They are not orders and not purchases. | B039 (sales-history.md §2.2) |

## 2. Classification of every sale (`financial_class`)
| Class | Channel orders | Historical sales |
|---|---|---|
| `confirmed` | Status mapped `counts_as_confirmed_sale` (Kent Fine Touch `delivered`; Kent WNL `DELIVERED`, not cancelled or refunded) | Paid and total above zero |
| `returned` | Kent Fine Touch `returned`; Kent WNL `refunded_at` set | Payment status `returned` (ledger return entries) |
| `cancelled` | Kent Fine Touch `cancelled`; Kent WNL `cancelled_at` set | — |
| `open` | In progress (pending, confirmed, preparing, shipped) | — |
| `not_paid` | — | Payment status `not_paid` |
| `payment_unknown` | — | Payment status `unknown`: the January ledger, with no status column. The owner has not yet decided whether these sales were paid. |
| `unclassified` | A status the owner has not mapped | Paid with a total of zero or less (none today) |
| `register_record` | — | Customer-register row |

The order of the rules is significant: cancelled and returned are decided before the confirmed flag, and the register check comes before every historical rule.

## 3. Figures
| Figure | Definition | Never |
|---|---|---|
| Orders, order value | Every order except register records (all classes) | — |
| Confirmed sales (count, value) | Class `confirmed`; value = the order total. Channels: the total includes shipping. Historical: the net after deductions. | Unpaid historical sales, register rows, cancelled or returned orders |
| Confirmed shipping | Shipping of confirmed channel orders. Historical shipping is not recorded and is counted as `confirmed_shipping_not_recorded`. | Treated as zero |
| Gross collections | Payment records only: Kent Fine Touch `payment` rows with a successful status; ledger rows marked paid with a total above zero (B039); Kent WNL payment attempts in state `PAID` (gateway-verified, owner prompt 2026-12-17; the latest `PAID` attempt per order, so a repeated callback is counted once; see §5). Dated by payment date. Each collection carries an evidence basis (§3a). | Taken from an order total; taken from a Kent WNL order's payment status |
| Confirmed refunds | Refund records with an amount and a successful status | Historical return entries; refunds without an amount |
| Net collections | Gross collections − confirmed refunds | — |
| Outstanding receivables | Confirmed channel orders whose mapped payment status is unpaid or failed: total − verified collections. An unknown payment status or an unverifiable amount gives **no value**; the order is counted in `receivables_unverified`. Historical: none (B039 confirmed sales are paid). | Estimated from incomplete evidence |
| Not confirmed | `payment_unknown`, `not_paid` and `unclassified`, each with its count and value | Counted as sales |
| Suspected test records | Orders whose channel identity has an **open** `suspected_test_record` review. They stay in every total, and their share is shown: orders, value, confirmed value, receivables. | Excluded, classified or deleted automatically. Only staff-confirmed test records (`crm.confirmed_test_record`) are excluded. |
| Currency | `currency` is set only when every record in the figure carries the same recorded currency; otherwise it is null and the UI shows plain amounts. `without_currency` counts the records concerned. | A default currency (the UI default `EGP` was removed) |

## 3a. Evidence basis and the payment workflow figures (2026-12-17)
Owner prompt "Implement Payment & Collection Workflow and Business Dashboard Improvements"; B040 §15c; workflow: [payment-collection-workflow.md](../integration/payment-collection-workflow.md).

| Figure | Definition |
|---|---|
| `collection_basis` / `verification` | `gateway_verified` (Kent WNL `PAID` attempt), `historical_ledger` (B039), `recorded_unverified` (every Kent Fine Touch payment row; a Kent WNL order flagged paid without a `PAID` attempt) |
| Collected from completed sales (`completed_collected`) | Money recorded as collected for class `confirmed` only, split by basis. Returned and cancelled orders never count. |
| Outstanding | = receivables (§3) |
| Collection rate | collected from completed sales ÷ completed-sales value × 100, one decimal (half up); `null` without completed-sales value |
| Average completed order | completed-sales value ÷ completed sales with an amount, 2 decimals; `null` without one |
| Gross / net recorded collections | As §3, split by basis (`gross_verified`, `gross_ledger`, `gross_unverified`) |
| Recorded payments to verify | Collected payment rows that are neither gateway-verified nor historical, plus Kent WNL orders flagged paid without a `PAID` attempt (counted, no amount) |
| Returned orders for refund review | Class `returned`, money recorded as collected, no refund record (`returned_without_refund_record`) |
| Refund status (per order) | `amount_missing`, `refunded`, `partly_refunded`, `review_needed`, `none` |

A return is never proof of a refund; only a refund record with an amount reduces net collections. Delivery never implies collection. Nothing is inferred from an order total.

## 3b. Staff cash collection verification (2026-12-27)
Owner prompt "Approved Business Actions — Final Implementation Scope"; B040 §15c P7 (exception to P5) and P9.

**Table `business_collection_verification`** (migration `business.0006`, prepared, **not applied**):

| Column | Type | Rule |
|---|---|---|
| `id` | uuid (v7) | primary key |
| `sale_key` | varchar(220) | the order (`unified.sale.sale_key`); indexed where not voided |
| `channel_code` | varchar(40) | website channel |
| `amount` | numeric(12,2) | > 0 |
| `currency` | varchar(3) | from the order |
| `collected_at` | timestamptz | not in the future (5-minute tolerance), not before the order |
| `collected_by_id` | FK user, null | the responsible employee; or |
| `collector_name` | varchar(200) | a named collection agent (one of the two is required) |
| `reference` | varchar(200) | required, not blank |
| `note` | varchar(500) | optional |
| `recorded_by_id`, `recorded_at` | FK user, timestamptz | who confirmed it, when |
| `request_key` | uuid | unique per `recorded_by` (duplicate submissions return the first record) |
| `replaces_id` | FK self, null | unique: a record is replaced at most once |
| `voided_at`, `voided_by_id`, `void_reason` | | set together, once, with a non-blank reason |

Append-only: the guard trigger refuses deletes and changes to every column except the void fields (set once). Confirmations for one order are serialised with a transaction-level advisory lock on the order key, and the screen's `expected_verified_amount` must still match.

| Figure | Definition |
|---|---|
| `gateway_verified_amount` | Gateway-verified money of the order (Kent WNL `PAID`) |
| `staff_verified_amount` | Sum of active (not voided) staff verifications, capped at the order amount less gateway-verified money, so later gateway evidence never double counts |
| `verified_collected_amount` | gateway + capped staff |
| `verification_status` (website orders with money due or recorded) | `verified` (verified ≥ target, and when verified exceeds the target, also ≥ the order amount), `partially_verified` (below the target, or cash verified beyond the website record but short of the order amount), `unverified`; null otherwise. The completed-collections split coalesces the gateway and staff columns to 0 so historical ledger rows never enter a verified share (correction 2026-12-27, final release verification) |
| `unverified_amount` | target − verified, never negative |
| `verified_not_recorded_amount` | verified beyond what the website records (the website should be updated) |
| `collection_basis = staff_verified` | not gateway-verified, but verified ≥ recorded collected |
| `completed_collected_staff_verified_value` | Σ over completed sales of min(verified, collected) − min(gateway, collected) |
| `completed_collected_partially_verified` | completed sales with verification status `partially_verified` |

Recorded totals (`collected_amount`, gross and net collections, sales counts) never change: verification only moves money between the recorded-unverified and verified splits. A cash refund needs verified cash and is limited to verified cash less confirmed refunds (P9).

## 4. Completeness flags (`incomplete`)
Every figure set carries `incomplete`, a map from metric to reasons. The UI labels each flagged figure as "Incomplete" and gives the reasons.

| Reason | Raised on | When |
|---|---|---|
| `amount_missing` | order value, returns, payment-unknown value, collections | A record in the figure has no amount: it is counted, not taken as zero |
| `payment_status_unknown` | confirmed sales | Historical sales with unknown payment status exist in the scope (decision pending) |
| `payment_evidence_missing` | receivables | A confirmed order's outstanding amount cannot be established |
| `paid_without_verified_amount` | gross and net collections | A channel order is marked paid with no verified payment amount (Kent WNL) |
| `refund_amount_missing` | net collections | A refund has no amount (Kent WNL records only the refund time) |
| `returned_without_refund_record` | net collections | A returned order has a collected payment and no refund record |
| `historical_returns_unverified` | net collections | Ledger return entries carry no refund evidence |
| `currency_missing` | value figures | The currency is not recorded for a record in that figure |
| `includes_unverified_records` | collected from completed sales, collection rate, gross and net collections | The figure includes money recorded by the website without verification (2026-12-17) |

## 5. Kent WNL payment amount (resolved)
- **Source schema** (read-only, 2026-12-16):
  - `orders_order` carries `subtotal`, `shipping_fee`, `total` (= subtotal + shipping on every row), `payment_status`, `paid_at`, `refunded_at` and `cancel_fee`.
  - `orders_paymentattempt` carries `amount_cents` (CHECK ≥ 0), `currency` and `state`.
  - No CHECK constraint, enum or comment defines the `state` values, and the table has 0 rows.
- **Before:**
  - `unified.payment` built one "payment" row per order from `orders_order.total`.
  - Had the order been marked paid, that row would have counted as collected revenue equal to the order total. This inferred a payment amount.
- **After:**
  - That row stays visible as `amount_basis = order_total_due` (the amount due). It is never collected.
  - Collections come only from payment attempts in a state the owner confirms as "money received" (`KENT_WNL_COLLECTED_ATTEMPT_STATES` = `PAID`, confirmed by the owner prompt of 2026-12-17 as the gateway's verified callback; previously empty).
  - A Kent WNL order marked paid without such an attempt counts in `paid_without_verified_amount`, and the collection figures are flagged incomplete.
- **Today:** one order, `DELIVERED` / `PENDING`, total 8,520 (8,400 + 120 shipping). It is a confirmed sale (Option A), a receivable of 8,520, and 0 collected.

## 6. Preserved data
No source value or historical record is changed: the rules are read-only SQL over the `unified` views and the mirror and `sales_history` tables. Original statuses stay visible beside the unified ones (`source_order_status`, `source_payment_status`). `unified.customer_directory` (view) still holds its pre-rule sums. No API or screen reads them: the customer list recomputes them with these rules, so no view migration is needed.

## Revision history
| Date | Change |
|---|---|
| 2026-12-16 | Created: Option A, B039 historical rule, separate collections/refunds/receivables, completeness flags, suspected-test impact, Kent WNL payment amount resolution |
| 2026-12-17 | §3a evidence basis and workflow figures; Kent WNL `PAID` attempts count as gateway-verified collections (previously no state was verified); flag `includes_unverified_records` |
| 2026-12-27 | §3b staff cash collection verification (table `business_collection_verification`, basis `staff_verified`, verification status and the new figures); `completed_collected_verified_value` now counts gateway evidence only |
