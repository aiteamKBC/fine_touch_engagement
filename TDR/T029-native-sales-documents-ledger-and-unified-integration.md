# T029 — Native sales documents, payment ledger and unified-view integration

| Field | Value |
|---|---|
| **ID** | T029 |
| **Created** | 2026-12-27 |
| **Last updated** | 2026-12-27 |
| **Status** | Accepted; **implemented locally, not committed, not deployed** (migrations prepared, not applied) |
| **Approved by owner** | Yes (2026-12-27, owner prompt "Fine Touch Engagement Center — Complete Business Capability Implementation") |
| **Supersedes / Superseded by** | — (revises T028 for direct sales only: unified views gain a native source) |

## 1. Technical context
All reporting reads the `unified` views (T028) through `apps.business.finance`. Statuses are mapped through `crm.channel_status_map`. B041 adds sales created inside the Engagement Center.

## 2. Problem being addressed
How to store native quotations, reservations, orders, collections, refunds and cases so that:
- they cannot be confused with website records;
- every existing figure includes them without a second calculation path;
- financial history cannot be rewritten.

## 3. Architectural constraints
- Modular monolith (T002) with the layered direction (T003): no logic in views or components, and modules call each other only through services and selectors.
- No write to either website database.
- No new dependency.
- Old code must keep working against the new schema during a rolling deployment: added columns carry database defaults.

## 4. Available alternatives
1. A new module `apps.orders` with its own tables, unified through new branches in the existing views (chosen).
2. Insert native sales into the channel mirror tables as a pseudo-channel. Rejected: the mirrors are owned by synchronisation, and this would fabricate website-shaped records.
3. A separate reporting path for native sales. Rejected: two calculation paths would not reconcile.

## 5. Recommended solution
- **Module.** `apps.orders`, tables prefixed `orders_`:
  - documents: `quotation`, `quotation_line`, `reservation`, `reservation_line`, `order`, `order_line`, `order_event`;
  - money: `payment`, `refund`;
  - service: `service_case`, `case_activity`.
- **Supporting changes.** `leads.0004` adds the opportunity pipeline fields. `business.0007` adds `business_customer_profile` for the acquisition channel and customer type.
- **Numbers.** Database sequences produce `QT-`, `RS-`, `SO-` and `CS-YYYY-NNNNNN`. A revision is numbered `<root>-R<n>`.
- **Source identity.** `source_system = 'engagement_center'`. Sale keys are `engagement_center:<uuid>` and `channel_code` is NULL. The channel selector gains the scope `direct`, and `SOURCE_KEY` groups the native sources under it.
- **Status mapping.** `crm.channel_status_map` gets rows for `engagement_center`, seeded by `orders.0002`:
  - orders: delivered and completed map to `completed` (a confirmed sale, Option A); cancelled maps to `cancelled`; everything else maps to `open`;
  - collections: recorded and verified map to `paid`; voided maps to `failed`;
  - refunds: requested and initiated map to `unpaid`; completed maps to `paid` (a confirmed refund); cancelled maps to `failed`.
- **Unified views.** `unified.0005` uses `CREATE OR REPLACE` on `sale`, `sale_line`, `payment`, `customer_360` and `sale_event`. It adds a `UNION ALL` native branch, with every column cast to the live types. The reverse migration restores the `0001`/`0004` definitions.
- **Finance:**
  - website order figures exclude `engagement_center`, and new direct-order and direct-confirmed-sales figures are added;
  - verified native collections join the staff-verified union, so the D-A basis `staff_verified` covers them;
  - the payment summary of an order is paid, partially paid (counted as unpaid, so the receivable is the total less collected), unpaid or refunded.
- **Integrity in the database:**
  - triggers forbid DELETE on every orders table;
  - lines can change only while the parent is editable;
  - status-transition guards on orders, quotations, reservations and refunds;
  - the payment ledger is append-only (only the verify and void columns can be set, once each);
  - events and activities are append-only;
  - CHECK constraints: verifier ≠ recorder, non-negative amounts, line total = quantity × price − discount;
  - (creator, request key) is unique for idempotency;
  - `version` columns provide optimistic locking;
  - all foreign keys are PROTECT.
- **Lifecycle.** `crm.0009` lets the lifecycle function accept `engagement_center:` evidence (contract 2.5.0). It stays gated by `CRM_CHANNEL_LIFECYCLE_ENABLED=False`.
- **Permissions.** An unmanaged `OrdersAccess` model carries the codenames. `orders.0002` grants the Agent and Super Admin defaults (B041 §4.9).

## 6. Reasoning and trade-offs
- The view-branch approach keeps one figure path, so the dashboard, lists, Customer 360 and exports reconcile by construction.
- The cost: the five views must be re-created together, and their reverse must restore the exact previous definitions.

## 7. Approved technical decision
As §5.

## 8. Security implications
- Every action checks a permission. Agents see only their own documents; a hidden document returns *not found*.
- Price overrides and discounts are separate permissions. Discounts and agreed prices below the catalogue price share one ceiling, `FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT` of the list value (default 0: no reduction until the owner approves a figure; a value outside 0–100 stops start-up). The vocabulary endpoint offers discounts only while the ceiling is above 0.
- Verification needs a second person.
- Refund completion is capped at verified money.
- All transitions are audited.

## 9. Performance implications
- Indexed foreign keys and status columns.
- The native branches are small `UNION ALL` additions.
- `orders()` annotates paid and verified sums in one query.

## 10. Maintainability and scalability implications
- Self-contained module.
- Future channels (WhatsApp, Facebook, Instagram, telephony) need only vocabulary values; nothing is integrated.

## 11. Related BRDs
B041, B040, B039, B038, B036, B015, B030.

## 12. Related TDRs
T028, T023, T022, T003, T002.

## 13. Impacted components
`apps.orders` (new), `apps.leads`, `apps.business` (finance, selectors, models), `apps.crm` (migration only), `unified` views, frontend sales screens.

## 14. Risks and limitations
- The migration SQL has **not been executed anywhere**: there is no isolated database.
- The unified views are re-created in production by `unified.0005`, so they must be applied in the runbook order.
- Not implemented: customer merge, deposits as a separate type, and invoices.

## 15. Implementation and verification considerations
- **Apply order:** `crm.0009`, `leads.0004`, `business.0007`, `orders.0001`, `orders.0002`, `unified.0005`, through the guarded procedure (ENVIRONMENTS.md §4).
- **Tests:** the offline suite runs. The `cloud`-tagged reconciliation tests are BLOCKED.

## 16. Decision and revision history
| Date | Change | Previous decision | New decision / status | Reason |
|---|---|---|---|---|
| 2026-12-27 | Created and accepted; implemented locally | Websites were the only source of orders and payments (T028, B040 P5) | Native source `engagement_center` with its own documents, ledger and view branches | Owner prompt "Complete Business Capability Implementation" |
| 2026-12-27 | Discount ceiling and expiry schedule | Unlimited discounts for `apply_discount` holders; expiry run manually only | Ceiling setting (default 0) in `apps.orders.pricing`; Celery Beat entry `orders-expire` (daily 00:15 Cairo, task `orders.expire_due`) on the existing beat | Owner prompt "Final Release Closure" |
| 2026-12-28 | Customer-scoped reads include merged customers (**T030**) | Native documents were read by `customer_id` | `apps.orders.selectors` and `apps.orders.cases` read `customer_group` (the customer and customers merged into it); `customer_id` on native orders stays immutable | B042 customer merge |
| 2026-12-28 | Second caller of the document use cases (**T031**) | Documents were created only from their own pages | `apps.orders.workspace` calls `create_quotation`, `create_reservation`, `create_order`, `convert_quotation`, `convert_reservation` and `transition_quotation` unchanged inside one transaction, with the workspace request key; new append-only tables `orders_sales_interaction(_line)` (`orders.0003`, prepared, not applied) | B043 unified sales workspace |
| 2026-12-31 | Request fingerprints, lock re-check, saved prices on edit, currency totals (mobile readiness; local, not deployed) | A repeated `request_key` returned the first record when the parent matched, whatever the content; the key was checked only before the row lock; edits re-priced every resent line from today's catalogue; payment-list totals added every currency | `apps.core.idempotency`: SHA-256 fingerprint of the validated request (salted with operation and key) stored as `request_digest` in the creation audit event (append-only, same transaction; no schema change), compared on replay → 409 `idempotency_conflict`; the key is checked again after the row lock (order, sale or conversation). `apps.orders.services._edit_pricing`: unchanged lines keep their saved price and snapshot, omitted document discount/delivery keep their values, no repricing when no money changed. `void_payment` keeps open refunds covered. `list_totals.by_currency` and `currency_mixed` / `refund_currency_missing` reasons | Mobile developer requirements CORE-05 to CORE-09, 5B-B04, 5B-B06 (owner prompt of 2026-12-31) |
