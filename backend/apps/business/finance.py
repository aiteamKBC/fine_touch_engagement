# ruff: noqa: E501, S608
"""Financial reporting rules: one definition shared by every business selector.

Approved rules (Engineering/BRDs/B040 §15, TDR T028 §16, API_CONTRACTS §6.1):

- Channel orders, Option A (owner decision 2026-12-16): a delivered, non-returned order is a
  confirmed sale whatever its payment status (crm.channel_status_map `counts_as_confirmed_sale`).
  Cancelled and returned orders are never confirmed sales.
- Historical sales, B039 (schema/sales-history.md §9): a confirmed purchase is a sale with
  `payment_status = paid` and `total_amount > 0`. Returned, not paid, unknown status and
  zero-value rows are not purchases. Customer-register rows (layout `customer_register`) record a
  past relationship, not an order: they are reported apart and never counted as orders or sales.
- Confirmed sales, collected payments and outstanding receivables are separate figures. An unpaid
  delivered order is a receivable, never collected revenue.
- Collections come only from payment records: Kent Fine Touch `payment` rows, historical
  ledger rows marked paid (B039), and Kent WNL payment attempts in a state proven to mean money
  received (`PAID`: set only by the signature-verified Paymob capture callback; owner approval
  2026-12-17). A Kent WNL order marked paid without such an attempt has an unverified collected
  amount: it is never taken from the order total.
- Recorded versus verified (owner prompt "Implement Payment & Collection Workflow", 2026-12-17):
  every collection carries its evidence basis. `gateway_verified`: a verified payment-gateway
  confirmation (Kent WNL `PAID` attempts, one per order). `historical_ledger`: the approved B039
  ledger rule (no new evidence is required of historical records). `recorded_unverified`: a
  website payment flag or record without verification evidence (every Kent Fine Touch payment
  row: its confirmation mechanism cannot be verified). Recorded collections stay in the recorded
  figures; the verified share is reported separately and never mixed into the same number
  without its basis.
- Staff cash verification (owner decision D-A, 2026-12-27; exception to B040 §15c P5): a Super
  Admin may confirm that cash of a cash-on-delivery website order was physically collected
  (`business_collection_verification`, active rows only). It never changes a recorded amount and
  never creates a payment or a sale: it only raises the order's verified amount. Per order, the
  staff part is capped at the order amount less the gateway-verified part, so later gateway
  evidence can never be counted twice. `staff_verified`: recorded money covered by gateway plus
  staff verification with a staff share. `verification_status` (website orders): `unverified`,
  `partially_verified` or `verified` against the amount the website claims as received
  (`verification_target`); `verified_not_recorded_amount`: cash verified in the CRM beyond what
  the website records (the website record needs updating). Online payments are never verified by
  staff: only gateway evidence (P2) verifies them, automatically.
- Native sales (B041/T029, owner prompt "Complete Business Capability Implementation",
  2026-12-27): orders created in the Engagement Center reach the unified views with
  `source_system = 'engagement_center'` and no channel (scope `direct`). They follow the same
  rules: delivered/completed are confirmed sales, collections come only from the native payment
  ledger (never from order creation), and a native collection verified by a second employee
  joins the staff-verified share. `website_orders` excludes them; `direct_*` figures report them.
- Completed-sales collections (`completed_collected_*`) count only money of confirmed sales;
  money of returned or cancelled orders stays in gross/net collections only.
- Refunds: confirmed only with a successful refund record and an amount. Returns recorded in the
  historical ledger and returned orders without a refund record are shown apart. A refund record
  the website reports as failed is not a refund record (F-02, 2026-12-18).
- Returns (C-02, owner prompt "Master Implementation, Remediation & Operational Readiness",
  2026-12-18): `returns` / `returns_value` are returned WEBSITE orders (their order totals,
  positive). Historical ledger return entries carry signed (negative) adjustment amounts with a
  different meaning: they are reported apart as `historical_return_entries(_value)` and never
  added to the website return value. Their signs are shown as recorded, never reinterpreted.
- Purchase orders (owner decision C-02, owner prompt "Final Remediation and Deployment Readiness",
  2026-12-18): a historical return entry is a ledger adjustment, not a purchase order. `orders`,
  `order_value`, the historical-sales counts and every "orders" drill-down use `is_order` (not a
  register row and not a historical return entry). The entries stay visible in every sales list
  and keep their signed value; nothing is deleted or reinterpreted as a confirmed refund.
- Outstanding (F-01): `receivables` counts confirmed sales with a verified amount due;
  `receivables_unverified` those whose amount due cannot be verified (missing amount or payment
  evidence). `receivable_records` = both, exactly the records of the outstanding drill-down.
  Unknown amounts are never counted as zero.
- Missing amounts, unknown payment states and missing currencies are counted and reported, never
  turned into zero or a default currency. Each figure carries `incomplete`: metric → reasons.
- Records under an open "suspected test record" review stay in the totals (staff decide; nothing is
  classified automatically); their share of each figure is shown separately.
- Source deletion (retention policy, owner prompt "CRM Customer Retention and Source Deletion
  Protection", 2026-12-18): a sale, order line or payment record removed at the source stays in
  every figure, list and drill-down with its last known values and status, flagged
  `removed_at_source`. Removal is not a cancellation, return, refund or payment reversal and never
  changes a financial class, collection, refund, receivable or lifecycle stage. Removed catalogue
  rows and quotation requests keep their earlier handling (not financial history).
- Qualifying purchase (owner decision 2026-12-16, B040 §15a): a confirmed sale linked to a CRM
  customer and not under an open suspected-test review. Buyers, repeat buyers and the website
  purchase stages of the customer lifecycle are counted from qualifying purchases only, one per
  sale record (`sale_key`), so a replayed or repeated update can never count a purchase twice.
  Confirmed sales = qualifying purchases + suspected-test confirmed sales + confirmed sales whose
  customer is not identified (an exact partition, shown on the dashboard).
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

HISTORICAL = "historical_import"
REGISTER_LAYOUT = "customer_register"
# Native Engagement Center sales (B041 / T029, unified.0005): source of native orders and their
# payment ledger. A native payment is verified when a second authorised employee confirmed it
# (`verified`); it then counts as staff-verified money, exactly like a D-A cash verification.
NATIVE = "engagement_center"
NATIVE_VERIFIED = "verified"
NATIVE_VERIFIED_ROW = "(x.source_system = 'engagement_center' AND x.source_status = 'verified')"

# Kent WNL `payment_attempt.state` values proven to mean money received. `PAID` is written only by
# the website's Paymob transaction callback after HMAC verification, integration, amount, currency
# and provider-order checks, and only for a successful capture or standalone payment (never
# authorisation-only, pending, voided or refunded transactions); a second success on a paid order
# becomes `REVIEW`, not `PAID` (payment lifecycle audit, website commit 7d7fb91). Approved by the
# owner 2026-12-17; T028 §16. Changing this list needs the owner's confirmation and a T028 entry.
KENT_WNL_COLLECTED_ATTEMPT_STATES: tuple[str, ...] = ("PAID",)

# Evidence basis of a collection.
GATEWAY_VERIFIED = "gateway_verified"
STAFF_VERIFIED = "staff_verified"
HISTORICAL_LEDGER = "historical_ledger"
RECORDED_UNVERIFIED = "recorded_unverified"
COLLECTION_BASES = (GATEWAY_VERIFIED, STAFF_VERIFIED, HISTORICAL_LEDGER, RECORDED_UNVERIFIED)

# Verification status of a website order's collection (D-A).
UNVERIFIED = "unverified"
PARTIALLY_VERIFIED = "partially_verified"
VERIFIED = "verified"
VERIFICATION_STATUSES = (UNVERIFIED, PARTIALLY_VERIFIED, VERIFIED)

VERIFICATION_TABLE = "business_collection_verification"
_verifications_ready = False


def verifications_ready() -> bool:
    """Whether the staff verification table exists (migration business.0006 applied); remembered
    once true. Until then every figure is computed exactly as before, without staff verification.
    A failure to check (no database, offline tests) counts as not ready."""
    global _verifications_ready
    if not _verifications_ready:
        try:
            from django.db import connection

            with connection.cursor() as cursor:
                cursor.execute(f"SELECT to_regclass('public.{VERIFICATION_TABLE}') IS NOT NULL")
                _verifications_ready = bool(cursor.fetchone()[0])
        except Exception:  # noqa: BLE001 - no database: staff verification is not active
            return False
    return _verifications_ready


def _native_staff_sql() -> str:
    """Verified native payments summed per native order (read from unified.payment, so the query
    works before and after migration unified.0005: before it, there are simply no rows)."""
    return f"""SELECT p.sale_key, sum(p.amount) AS amount
                 FROM unified.payment p
                WHERE p.source_system = '{NATIVE}' AND p.kind = 'payment'
                  AND p.source_status = '{NATIVE_VERIFIED}'
                GROUP BY p.sale_key"""


def _staff_sql(verifications: bool | None) -> str:
    """Active staff verifications summed per sale: D-A cash verifications of website orders (no
    rows until their table exists) and verified native payments (B041)."""
    if verifications is None:
        verifications = verifications_ready()
    if not verifications:
        return _native_staff_sql()
    return f"""SELECT v.sale_key, sum(v.amount) AS amount
                 FROM public.{VERIFICATION_TABLE} v
                WHERE v.voided_at IS NULL GROUP BY v.sale_key
               UNION ALL
               {_native_staff_sql()}"""


# Financial classes of a sale (`financial_class`).
CONFIRMED = "confirmed"
RETURNED = "returned"
CANCELLED = "cancelled"
OPEN = "open"
NOT_PAID = "not_paid"  # historical, not paid (B039: not a purchase)
PAYMENT_UNKNOWN = "payment_unknown"  # historical, payment status unknown (B039: not a purchase)
UNCLASSIFIED = "unclassified"  # status not decided by the owner, or a zero-value paid row
REGISTER_RECORD = "register_record"
FINANCIAL_CLASSES = (
    CONFIRMED,
    RETURNED,
    CANCELLED,
    OPEN,
    NOT_PAID,
    PAYMENT_UNKNOWN,
    UNCLASSIFIED,
    REGISTER_RECORD,
)

# A payment row derived from a Kent WNL order (unified.payment): it states the order's payment
# status and total due, it is not a payment record.
DERIVED_PAYMENT = "p.payment_key LIKE 'kent_wnl:order:%%'"


def _sql_list(values: tuple[str, ...]) -> str:
    return ", ".join("'" + v.replace("'", "''") + "'" for v in values)


def verified_attempts_sql() -> str:
    """Kent WNL payment attempts in a verified state, at most one per order (the latest), so a
    repeated or replayed gateway confirmation can never be recognised twice. Empty when no state
    is verified."""
    if not KENT_WNL_COLLECTED_ATTEMPT_STATES:
        return ""
    return f"""SELECT DISTINCT ON (a.order_id) a.id, a.order_id, a.amount_cents, a.currency,
                      a.transaction_id, a.state, a.updated_at
                 FROM src_kent_wnl.payment_attempt a
                WHERE a.state IN ({_sql_list(KENT_WNL_COLLECTED_ATTEMPT_STATES)})
                ORDER BY a.order_id, a.updated_at DESC NULLS LAST, a.id DESC"""


def _attempts_sql() -> str:
    """Verified Kent WNL collections for the per-sale facts (none until a state is confirmed)."""
    attempts = verified_attempts_sql()
    if not attempts:
        return ""
    return f"""
    UNION ALL
    SELECT 'kent_wnl:' || a.order_id::text, a.amount_cents / 100.0, 0, a.amount_cents / 100.0
      FROM ({attempts}) a"""


_SUSPECTED = """
    SELECT 'kent_fine_touch:' || o.id::text AS sale_key
      FROM src_kent_fine_touch."order" o
     WHERE EXISTS (SELECT 1 FROM crm.identity_review r
                    WHERE r.status = 'open' AND r.reason = 'suspected_test_record'
                      AND r.source_system = 'kent_fine_touch'
                      AND ((r.reference_type = 'customer_account' AND r.external_id = o.customer_id::text)
                        OR (r.reference_type = 'order_contact' AND r.external_id = o.id::text)))
    UNION
    SELECT 'kent_wnl:' || r.external_id
      FROM crm.identity_review r
     WHERE r.status = 'open' AND r.reason = 'suspected_test_record'
       AND r.source_system = 'kent_wnl' AND r.reference_type = 'order_contact'"""


def facts_sql(verifications: bool | None = None) -> str:
    """unified.sale plus the derived financial columns, as a parenthesised subquery.

    `verifications`: include staff cash verifications (None: when their table exists). Added
    verification columns (website sales; NULL for historical sales): gateway_verified_amount,
    staff_verified_amount (capped, D-A), verification_target, verification_status,
    unverified_amount, verified_not_recorded_amount.

    Added columns: is_register_record, financial_class, collected_amount (NULL = not verifiable),
    verified_collected_amount (website sales: gateway-verified part; NULL for historical sales),
    receivable_amount (confirmed sales only; NULL = not verifiable), collection_basis (evidence
    basis of the collected amount, NULL when nothing is collected), has_refund_record,
    is_suspected_test, is_qualifying_purchase, is_historical_return_entry, is_order (a purchase
    order: not a register row and not a historical return entry; C-02).
    """
    return f"""(
  WITH collected AS (
    SELECT x.sale_key, sum(x.amount) AS amount, sum(x.without_amount) AS without_amount,
           sum(x.verified_amount) AS verified_amount
      FROM (
        SELECT p.sale_key, p.amount, (p.amount IS NULL)::int AS without_amount, 0 AS verified_amount
          FROM unified.payment p
         WHERE p.kind = 'payment' AND p.is_collected
           AND p.source_system <> '{HISTORICAL}' AND NOT ({DERIVED_PAYMENT}){_attempts_sql()}
      ) x GROUP BY x.sale_key
  ), refunds AS (
    -- A refund record counts unless the website reports it failed (F-02, 2026-12-18): a failed
    -- refund attempt leaves the money with the business, so the order stays in refund review.
    SELECT DISTINCT p.sale_key FROM unified.payment p
      LEFT JOIN crm.channel_status_map m
        ON m.source_system = p.source_system AND m.domain = 'payment'
       AND m.source_value = lower(p.source_status)
     WHERE p.kind = 'refund'
       AND m.unified_value IS DISTINCT FROM 'failed'
  ), suspected AS ({_SUSPECTED}
  ), staff AS ({_staff_sql(verifications)}
  ), base AS (
    SELECT s.*,
           (h.source_layout = '{REGISTER_LAYOUT}') IS TRUE AS is_register_record,
           CASE
             WHEN h.source_layout = '{REGISTER_LAYOUT}' THEN '{REGISTER_RECORD}'
             WHEN s.source_system = '{HISTORICAL}' THEN
               CASE s.source_payment_status
                 WHEN 'returned' THEN '{RETURNED}'
                 WHEN 'paid' THEN CASE WHEN s.gross_amount > 0 THEN '{CONFIRMED}' ELSE '{UNCLASSIFIED}' END
                 WHEN 'not_paid' THEN '{NOT_PAID}'
                 ELSE '{PAYMENT_UNKNOWN}' END
             WHEN s.order_status = 'cancelled' THEN '{CANCELLED}'
             WHEN s.order_status = 'returned' THEN '{RETURNED}'
             WHEN s.is_confirmed_sale THEN '{CONFIRMED}'
             WHEN s.order_status = 'open' THEN '{OPEN}'
             ELSE '{UNCLASSIFIED}'
           END AS financial_class,
           CASE
             WHEN s.source_system = '{HISTORICAL}' THEN
               CASE WHEN s.source_payment_status = 'paid' AND s.gross_amount > 0 THEN s.net_amount
                    WHEN s.source_payment_status = 'not_paid' THEN 0 END
             WHEN c.without_amount > 0 THEN NULL
             WHEN c.amount IS NOT NULL THEN c.amount
             WHEN s.payment_status IN ('unpaid', 'failed') THEN 0
           END AS collected_amount,
           CASE WHEN s.source_system <> '{HISTORICAL}' THEN coalesce(c.verified_amount, 0) END
             AS gateway_verified_amount,
           CASE WHEN s.source_system <> '{HISTORICAL}' THEN
             least(coalesce(sv.amount, 0), greatest(coalesce(s.net_amount, 0) - coalesce(c.verified_amount, 0), 0))
           END AS staff_verified_amount,
           CASE WHEN s.source_system <> '{HISTORICAL}' THEN
             coalesce(c.verified_amount, 0)
             + least(coalesce(sv.amount, 0), greatest(coalesce(s.net_amount, 0) - coalesce(c.verified_amount, 0), 0))
           END AS verified_collected_amount,
           CASE WHEN s.source_system <> '{HISTORICAL}' THEN
             CASE WHEN c.without_amount > 0 THEN s.net_amount
                  WHEN c.amount IS NOT NULL THEN c.amount
                  WHEN s.payment_status = 'paid' THEN s.net_amount
                  ELSE 0 END
           END AS verification_target,
           (r.sale_key IS NOT NULL) AS has_refund_record,
           (st.sale_key IS NOT NULL) AS is_suspected_test
      FROM unified.sale s
      LEFT JOIN sales_history.sale h
        ON s.source_system = '{HISTORICAL}' AND h.id::text = s.source_pk
      LEFT JOIN collected c ON c.sale_key = s.sale_key
      LEFT JOIN refunds r ON r.sale_key = s.sale_key
      LEFT JOIN suspected st ON st.sale_key = s.sale_key
      LEFT JOIN staff sv ON sv.sale_key = s.sale_key
  )
  SELECT b.*,
         (b.financial_class = '{CONFIRMED}' AND b.customer_id IS NOT NULL
          AND NOT b.is_suspected_test) AS is_qualifying_purchase,
         (b.financial_class = '{RETURNED}' AND b.source_system = '{HISTORICAL}') AS is_historical_return_entry,
         (NOT b.is_register_record
          AND NOT (b.financial_class = '{RETURNED}' AND b.source_system = '{HISTORICAL}')) AS is_order,
         CASE
           WHEN b.financial_class <> '{CONFIRMED}' THEN NULL
           WHEN b.source_system = '{HISTORICAL}' THEN 0
           WHEN b.net_amount IS NULL OR b.collected_amount IS NULL THEN NULL
           WHEN b.payment_status = 'paid' THEN 0
           WHEN b.payment_status IN ('unpaid', 'failed') THEN greatest(b.net_amount - b.collected_amount, 0)
         END AS receivable_amount,
         CASE
           WHEN b.collected_amount IS NULL OR b.collected_amount <= 0 THEN NULL
           WHEN b.source_system = '{HISTORICAL}' THEN '{HISTORICAL_LEDGER}'
           WHEN b.gateway_verified_amount >= b.collected_amount THEN '{GATEWAY_VERIFIED}'
           WHEN b.verified_collected_amount >= b.collected_amount THEN '{STAFF_VERIFIED}'
           ELSE '{RECORDED_UNVERIFIED}'
         END AS collection_basis,
         CASE
           WHEN b.source_system = '{HISTORICAL}' THEN NULL
           WHEN b.verified_collected_amount = 0 AND coalesce(b.verification_target, 0) <= 0 THEN NULL
           WHEN b.verified_collected_amount = 0 THEN '{UNVERIFIED}'
           WHEN b.verification_target IS NULL OR b.verified_collected_amount < b.verification_target
             THEN '{PARTIALLY_VERIFIED}'
           -- Cash verified beyond the website record but short of the order amount: a partial
           -- collection, never "verified" (D-A).
           WHEN b.verified_collected_amount > b.verification_target
                AND b.verified_collected_amount < coalesce(b.net_amount, 0) THEN '{PARTIALLY_VERIFIED}'
           ELSE '{VERIFIED}'
         END AS verification_status,
         CASE WHEN b.source_system <> '{HISTORICAL}' AND b.verification_target IS NOT NULL THEN
           greatest(b.verification_target - b.verified_collected_amount, 0) END AS unverified_amount,
         CASE WHEN b.source_system <> '{HISTORICAL}' THEN
           greatest(b.verified_collected_amount - coalesce(b.verification_target, 0), 0)
         END AS verified_not_recorded_amount
    FROM base b
)"""


_FIGURES = """
  (count(*) FILTER (WHERE {a}.is_order))::int AS orders,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.is_order), 0) AS order_value,
  (count(*) FILTER (WHERE {a}.is_order AND {a}.net_amount IS NULL))::int AS orders_without_amount,
  (count(*) FILTER (WHERE {a}.is_register_record))::int AS register_records,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed'))::int AS confirmed_sales,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'confirmed'), 0) AS confirmed_sales_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.net_amount IS NULL))::int AS confirmed_without_amount,
  coalesce(sum({a}.shipping_amount) FILTER (WHERE {a}.financial_class = 'confirmed'), 0) AS confirmed_shipping_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.shipping_amount IS NULL))::int AS confirmed_shipping_not_recorded,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.receivable_amount > 0))::int AS receivables,
  coalesce(sum({a}.receivable_amount) FILTER (WHERE {a}.financial_class = 'confirmed'), 0) AS receivables_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.receivable_amount IS NULL))::int AS receivables_unverified,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed'
                      AND ({a}.receivable_amount > 0 OR {a}.receivable_amount IS NULL)))::int AS receivable_records,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collected_amount > 0))::int AS completed_collected,
  coalesce(sum({a}.collected_amount) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collected_amount > 0), 0) AS completed_collected_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collection_basis = 'gateway_verified'))::int AS completed_collected_verified,
  coalesce(sum(least(coalesce({a}.gateway_verified_amount, 0), {a}.collected_amount)) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collected_amount > 0), 0) AS completed_collected_verified_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collection_basis = 'staff_verified'))::int AS completed_collected_staff_verified,
  coalesce(sum(least(coalesce({a}.verified_collected_amount, 0), {a}.collected_amount) - least(coalesce({a}.gateway_verified_amount, 0), {a}.collected_amount)) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collected_amount > 0), 0) AS completed_collected_staff_verified_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.verification_status = 'partially_verified'))::int AS completed_collected_partially_verified,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collection_basis = 'historical_ledger'))::int AS completed_collected_ledger,
  coalesce(sum({a}.collected_amount) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collection_basis = 'historical_ledger'), 0) AS completed_collected_ledger_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collection_basis = 'recorded_unverified'))::int AS completed_collected_unverified,
  coalesce(sum({a}.collected_amount - coalesce({a}.verified_collected_amount, 0)) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collection_basis = 'recorded_unverified'), 0) AS completed_collected_unverified_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collected_amount IS NULL))::int AS completed_collected_unknown,
  (count(*) FILTER (WHERE {a}.staff_verified_amount > 0))::int AS staff_verified_orders,
  coalesce(sum({a}.staff_verified_amount) FILTER (WHERE {a}.staff_verified_amount > 0), 0) AS staff_verified_orders_value,
  (count(*) FILTER (WHERE {a}.verified_not_recorded_amount > 0))::int AS verified_not_recorded,
  coalesce(sum({a}.verified_not_recorded_amount) FILTER (WHERE {a}.verified_not_recorded_amount > 0), 0) AS verified_not_recorded_value,
  (count(*) FILTER (WHERE {a}.collected_amount > 0))::int AS collected_records,
  coalesce(sum({a}.collected_amount) FILTER (WHERE {a}.collected_amount > 0), 0) AS collected_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'unclassified'))::int AS unclassified,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'unclassified'), 0) AS unclassified_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'payment_unknown'))::int AS payment_unknown,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'payment_unknown'), 0) AS payment_unknown_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'payment_unknown' AND {a}.net_amount IS NULL))::int AS payment_unknown_without_amount,
  (count(*) FILTER (WHERE {a}.financial_class = 'not_paid'))::int AS not_paid,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'not_paid'), 0) AS not_paid_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'returned' AND {a}.source_system <> 'historical_import'))::int AS returns,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'returned' AND {a}.source_system <> 'historical_import'), 0) AS returns_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'returned' AND {a}.source_system <> 'historical_import' AND {a}.net_amount IS NULL))::int AS returns_without_amount,
  (count(*) FILTER (WHERE {a}.financial_class = 'returned' AND {a}.source_system = 'historical_import'))::int AS historical_return_entries,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'returned' AND {a}.source_system = 'historical_import'), 0) AS historical_return_entries_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'returned' AND {a}.source_system = 'historical_import' AND {a}.net_amount IS NULL))::int AS historical_return_entries_without_amount,
  (count(*) FILTER (WHERE {a}.financial_class = 'cancelled'))::int AS cancelled,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'cancelled'), 0) AS cancelled_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'open'))::int AS open_orders,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'open'), 0) AS open_value,
  (count(*) FILTER (WHERE {a}.is_order AND {a}.currency IS NULL))::int AS without_currency,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.currency IS NULL))::int AS confirmed_without_currency,
  (count(*) FILTER (WHERE {a}.receivable_amount > 0 AND {a}.currency IS NULL))::int AS receivables_without_currency,
  CASE WHEN count(*) FILTER (WHERE {a}.is_order AND {a}.currency IS NULL) = 0
            AND count(DISTINCT {a}.currency) FILTER (WHERE {a}.is_order) = 1
       THEN min({a}.currency) FILTER (WHERE {a}.is_order) END AS currency,
  (count(*) FILTER (WHERE {a}.is_order AND {a}.is_suspected_test))::int AS suspected_test_orders,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.is_order AND {a}.is_suspected_test), 0) AS suspected_test_order_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.is_suspected_test))::int AS suspected_test_confirmed_sales,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.is_suspected_test), 0) AS suspected_test_confirmed_value,
  coalesce(sum({a}.receivable_amount) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.is_suspected_test), 0) AS suspected_test_receivables_value,
  (count(*) FILTER (WHERE {a}.is_qualifying_purchase))::int AS qualifying_purchases,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.is_qualifying_purchase), 0) AS qualifying_purchases_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.customer_id IS NULL AND NOT {a}.is_suspected_test))::int AS confirmed_unidentified,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.customer_id IS NULL AND NOT {a}.is_suspected_test), 0) AS confirmed_unidentified_value,
  (count(*) FILTER (WHERE NOT {a}.is_register_record AND {a}.source_system NOT IN ('historical_import', 'engagement_center')))::int AS website_orders,
  coalesce(sum({a}.net_amount) FILTER (WHERE NOT {a}.is_register_record AND {a}.source_system NOT IN ('historical_import', 'engagement_center')), 0) AS website_order_value,
  (count(*) FILTER (WHERE {a}.source_system = 'engagement_center'))::int AS direct_orders,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.source_system = 'engagement_center'), 0) AS direct_order_value,
  (count(*) FILTER (WHERE {a}.source_system = 'engagement_center' AND {a}.financial_class = 'confirmed'))::int AS direct_confirmed_sales,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.source_system = 'engagement_center' AND {a}.financial_class = 'confirmed'), 0) AS direct_confirmed_sales_value,
  (count(*) FILTER (WHERE {a}.is_order AND {a}.source_system = 'historical_import'))::int AS historical_sales,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.is_order AND {a}.source_system = 'historical_import'), 0) AS historical_sales_value,
  (count(*) FILTER (WHERE {a}.sale_date IS NULL))::int AS undated_records"""


def figures_sql(alias: str = "s") -> str:
    """Aggregate figures over rows of facts_sql()."""
    return _FIGURES.format(a=alias)


# Sale-based facts needed to judge collections (same sale filter as the figures).
_COLLECTION_GAPS = """
  (count(*) FILTER (WHERE {a}.source_system <> 'historical_import' AND {a}.payment_status = 'paid'
                      AND {a}.collected_amount IS NULL))::int AS paid_without_verified_amount,
  (count(*) FILTER (WHERE {a}.financial_class = 'returned' AND {a}.collected_amount > 0
                      AND NOT {a}.has_refund_record))::int AS returned_without_refund_record,
  coalesce(sum({a}.collected_amount) FILTER (WHERE {a}.financial_class = 'returned' AND {a}.collected_amount > 0
                      AND NOT {a}.has_refund_record), 0) AS returned_without_refund_value"""


def collection_gaps_sql(alias: str = "s") -> str:
    return _COLLECTION_GAPS.format(a=alias)


_PAYMENT_COLUMNS = (
    "payment_key, sale_key, channel_code, source_system, kind, source_status, payment_status, "
    "is_collected, amount, currency, method, reference, occurred_at, occurred_date, is_test, "
    "removed_at_source"
)


def _verified_attempt_rows_sql() -> str:
    """Verified Kent WNL attempts as payment records (gateway-verified, one per order)."""
    attempts = verified_attempts_sql()
    if not attempts:
        return ""
    return f"""
    UNION ALL
    SELECT 'kent_wnl:attempt:' || a.id::text, 'kent_wnl:' || a.order_id::text, 'kent_wnl', 'kent_wnl',
           'payment', a.state, 'paid', true, a.amount_cents / 100.0, nullif(a.currency, ''), 'PAYMOB',
           nullif(a.transaction_id, ''), coalesce(o.paid_at, a.updated_at),
           (coalesce(o.paid_at, a.updated_at) AT TIME ZONE 'Africa/Cairo')::date,
           (t.id IS NOT NULL), o.sync_deleted_at, true
      FROM ({attempts}) a
      LEFT JOIN src_kent_wnl."order" o ON o.id = a.order_id
      LEFT JOIN crm.confirmed_test_record t
        ON t.channel_code = 'kent_wnl' AND t.entity = 'order' AND t.source_pk = a.order_id::text
       AND t.status = 'active'"""


def payment_facts_sql(verifications: bool | None = None) -> str:
    """Payment records plus `collected`, `refund_confirmed`, `verification` (evidence basis of a
    collection) and `needs_verification`, as a parenthesised subquery.

    Records: unified.payment plus the verified Kent WNL payment attempts. One definition for the
    collection figures and the payment lists behind them, so a drill-down lists exactly the
    records a figure adds up. `needs_verification`: website money recorded as received without
    verification evidence (a Kent Fine Touch payment row counted as collected, or a Kent WNL
    order marked paid without a verified gateway confirmation; that row has no paid amount).

    Staff cash verification (D-A) is decided per order, never per row: when the order's facts say
    its recorded money is covered (`collection_basis = staff_verified`, or `verification_status =
    verified` for a Kent WNL order marked paid without an amount), its collected rows are
    `staff_verified` and no longer need verification. A partly verified order keeps its rows
    unverified (its verified share is reported by the sale figures)."""
    if verifications is None:
        verifications = verifications_ready()
    derived = DERIVED_PAYMENT.replace("p.", "x.")
    if verifications:
        order_join = f"""
      LEFT JOIN (SELECT f.sale_key, f.collection_basis, f.verification_status
                   FROM {facts_sql(True)} f
                  WHERE f.sale_key IN (SELECT v.sale_key FROM public.{VERIFICATION_TABLE} v
                                        WHERE v.voided_at IS NULL)) o ON o.sale_key = x.sale_key"""
        staff_row = f"({NATIVE_VERIFIED_ROW} OR o.collection_basis = '{STAFF_VERIFIED}')"
        staff_order = f"o.verification_status = '{VERIFIED}'"
    else:
        order_join = ""
        staff_row = NATIVE_VERIFIED_ROW
        staff_order = "false"
    return f"""(
  WITH pay AS (
    SELECT {_PAYMENT_COLUMNS}, false AS gateway_verified FROM unified.payment{_verified_attempt_rows_sql()}
  ), facts AS (
    SELECT p.*,
           (p.kind = 'payment' AND p.is_collected AND NOT ({DERIVED_PAYMENT})
            AND (p.source_system <> '{HISTORICAL}' OR h.total_amount > 0)) AS collected,
           (p.kind = 'refund' AND p.amount IS NOT NULL AND EXISTS (
              SELECT 1 FROM crm.channel_status_map m
               WHERE m.source_system = p.source_system AND m.domain = 'payment'
                 AND m.source_value = lower(p.source_status) AND m.unified_value = 'paid')) AS refund_confirmed
      FROM pay p
      LEFT JOIN sales_history.sale h
        ON p.source_system = '{HISTORICAL}' AND p.sale_key = '{HISTORICAL}:' || h.id::text
  )
  SELECT x.*,
         CASE WHEN NOT x.collected THEN NULL
              WHEN x.gateway_verified THEN '{GATEWAY_VERIFIED}'
              WHEN x.source_system = '{HISTORICAL}' THEN '{HISTORICAL_LEDGER}'
              WHEN ({staff_row}) IS TRUE THEN '{STAFF_VERIFIED}'
              ELSE '{RECORDED_UNVERIFIED}' END AS verification,
         ((x.collected AND NOT x.gateway_verified AND x.source_system <> '{HISTORICAL}'
           AND ({staff_row}) IS NOT TRUE)
          OR ({derived} AND x.payment_status = 'paid' AND ({staff_order}) IS NOT TRUE AND NOT EXISTS (
                SELECT 1 FROM pay v WHERE v.sale_key = x.sale_key AND v.gateway_verified))) AS needs_verification
    FROM facts x{order_join}
)"""


def payment_figures_sql(where: str) -> str:
    """Collections and refunds over payment_facts_sql() rows (alias p, dated by occurred_date)."""
    return f"""
SELECT coalesce(sum(p.amount) FILTER (WHERE p.collected), 0) AS gross_collections_value,
       (count(*) FILTER (WHERE p.collected))::int AS gross_collections,
       (count(*) FILTER (WHERE p.collected AND p.amount IS NULL))::int AS collections_without_amount,
       coalesce(sum(abs(p.amount)) FILTER (WHERE p.refund_confirmed), 0) AS confirmed_refunds_value,
       (count(*) FILTER (WHERE p.refund_confirmed))::int AS confirmed_refunds,
       (count(*) FILTER (WHERE p.kind = 'refund' AND p.amount IS NULL))::int AS refunds_without_amount,
       (count(*) FILTER (WHERE p.source_system = '{HISTORICAL}' AND p.source_status = 'returned'))::int
         AS historical_returns,
       coalesce(sum(p.amount) FILTER (WHERE p.source_system = '{HISTORICAL}' AND p.source_status = 'returned'), 0)
         AS historical_returns_value,
       (count(*) FILTER (WHERE p.collected AND p.verification = '{GATEWAY_VERIFIED}'))::int AS gross_verified,
       coalesce(sum(p.amount) FILTER (WHERE p.collected AND p.verification = '{GATEWAY_VERIFIED}'), 0) AS gross_verified_value,
       (count(*) FILTER (WHERE p.collected AND p.verification = '{STAFF_VERIFIED}'))::int AS gross_staff_verified,
       coalesce(sum(p.amount) FILTER (WHERE p.collected AND p.verification = '{STAFF_VERIFIED}'), 0) AS gross_staff_verified_value,
       (count(*) FILTER (WHERE p.collected AND p.verification = '{HISTORICAL_LEDGER}'))::int AS gross_ledger,
       coalesce(sum(p.amount) FILTER (WHERE p.collected AND p.verification = '{HISTORICAL_LEDGER}'), 0) AS gross_ledger_value,
       (count(*) FILTER (WHERE p.collected AND p.verification = '{RECORDED_UNVERIFIED}'))::int AS gross_unverified,
       coalesce(sum(p.amount) FILTER (WHERE p.collected AND p.verification = '{RECORDED_UNVERIFIED}'), 0) AS gross_unverified_value,
       (count(*) FILTER (WHERE p.needs_verification))::int AS payments_to_verify,
       coalesce(sum(p.amount) FILTER (WHERE p.needs_verification AND NOT ({DERIVED_PAYMENT})), 0) AS payments_to_verify_value,
       (count(*) FILTER (WHERE p.needs_verification AND ({DERIVED_PAYMENT})))::int AS payments_to_verify_without_amount,
       (count(*) FILTER (WHERE p.collected AND p.currency IS NULL))::int AS collections_without_currency,
       CASE WHEN count(*) FILTER (WHERE p.collected AND p.currency IS NULL) = 0
                 AND count(DISTINCT p.currency) FILTER (WHERE p.collected) = 1
            THEN min(p.currency) FILTER (WHERE p.collected) END AS collections_currency
  FROM {payment_facts_sql()} p
 WHERE {where}"""


def payment_row_columns(alias: str = "p") -> str:
    """Payment-row columns with the amount basis made explicit (derived rows never collected)."""
    derived = DERIVED_PAYMENT.replace("p.", f"{alias}.")
    return f"""{alias}.payment_key, {alias}.sale_key, {alias}.channel_code, {alias}.source_system, {alias}.kind,
       {alias}.source_status, {alias}.payment_status,
       ({alias}.is_collected AND NOT ({derived})) AS is_collected,
       CASE WHEN {derived} THEN 'order_total_due' ELSE 'payment_record' END AS amount_basis,
       {alias}.amount, {alias}.currency, {alias}.method, {alias}.occurred_at, {alias}.occurred_date,
       {alias}.verification, {alias}.needs_verification"""


def _n(value) -> int:
    return int(value or 0)


def annotate(figures: dict) -> dict:
    """Add derived net collections and `incomplete` (metric → reason codes) to merged figures."""
    incomplete: dict[str, list[str]] = {}

    def flag(metric: str, reason: str, when) -> None:
        if when and metric in figures:
            incomplete.setdefault(metric, []).append(reason)

    if "gross_collections_value" in figures:
        gross = Decimal(str(figures["gross_collections_value"] or 0))
        refunds = Decimal(str(figures.get("confirmed_refunds_value") or 0))
        figures["net_collections_value"] = gross - refunds

    if "completed_collected_value" in figures:
        sales_value = Decimal(str(figures.get("confirmed_sales_value") or 0))
        collected = Decimal(str(figures["completed_collected_value"] or 0))
        # Share of completed-sales value recorded as collected (one decimal, exact arithmetic);
        # None when there is no completed-sales value to compare with.
        figures["collection_rate"] = (
            str((collected * 100 / sales_value).quantize(Decimal("0.1"), ROUND_HALF_UP))
            if sales_value > 0
            else None
        )
        with_amount = _n(figures.get("confirmed_sales")) - _n(
            figures.get("confirmed_without_amount")
        )
        figures["average_completed_value"] = (
            (sales_value / with_amount).quantize(Decimal("0.01"), ROUND_HALF_UP)
            if with_amount > 0
            else None
        )
        for metric in ("completed_collected_value", "collection_rate"):
            flag(
                metric,
                "includes_unverified_records",
                _n(figures.get("completed_collected_unverified")),
            )
            flag(
                metric,
                "paid_without_verified_amount",
                _n(figures.get("completed_collected_unknown")),
            )
        flag("collection_rate", "amount_missing", _n(figures.get("confirmed_without_amount")))
        flag(
            "average_completed_value", "amount_missing", _n(figures.get("confirmed_without_amount"))
        )

    flag("order_value", "amount_missing", _n(figures.get("orders_without_amount")))
    flag("confirmed_sales_value", "amount_missing", _n(figures.get("confirmed_without_amount")))
    flag("confirmed_sales_value", "payment_status_unknown", _n(figures.get("payment_unknown")))
    flag("receivables_value", "payment_evidence_missing", _n(figures.get("receivables_unverified")))
    flag("returns_value", "amount_missing", _n(figures.get("returns_without_amount")))
    flag(
        "historical_return_entries_value",
        "amount_missing",
        _n(figures.get("historical_return_entries_without_amount")),
    )
    flag(
        "payment_unknown_value", "amount_missing", _n(figures.get("payment_unknown_without_amount"))
    )
    for metric in ("gross_collections_value", "net_collections_value"):
        flag(
            metric, "paid_without_verified_amount", _n(figures.get("paid_without_verified_amount"))
        )
        flag(metric, "amount_missing", _n(figures.get("collections_without_amount")))
        flag(metric, "currency_missing", _n(figures.get("collections_without_currency")))
        flag(metric, "includes_unverified_records", _n(figures.get("gross_unverified")))
    flag(
        "net_collections_value", "refund_amount_missing", _n(figures.get("refunds_without_amount"))
    )
    flag(
        "net_collections_value",
        "returned_without_refund_record",
        _n(figures.get("returned_without_refund_record")),
    )
    flag(
        "net_collections_value",
        "historical_returns_unverified",
        _n(figures.get("historical_returns")),
    )
    flag("order_value", "currency_missing", _n(figures.get("without_currency")))
    flag("confirmed_sales_value", "currency_missing", _n(figures.get("confirmed_without_currency")))
    flag("receivables_value", "currency_missing", _n(figures.get("receivables_without_currency")))
    figures["incomplete"] = incomplete
    return figures


def without_values(incomplete: dict | None) -> dict:
    """`incomplete` without money metrics, for users who may not see sales values (D13)."""
    return {k: v for k, v in (incomplete or {}).items() if not k.endswith("_value")}
