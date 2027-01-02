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
- No automatic test classification (final B042 owner decision, 2026-12-28): every record is an
  ordinary business record. Open "suspected test record" reviews and staff test marks no longer
  exclude anything (`is_suspected_test` is kept in the API, always false). Only records a Super
  Admin explicitly removed through the UAT cleanup are `is_test` (unified.0006) and leave the
  figures, exactly like before for confirmed test records.
- Source deletion (retention policy, owner prompt "CRM Customer Retention and Source Deletion
  Protection", 2026-12-18): a sale, order line or payment record removed at the source stays in
  every figure, list and drill-down with its last known values and status, flagged
  `removed_at_source`. Removal is not a cancellation, return, refund or payment reversal and never
  changes a financial class, collection, refund, receivable or lifecycle stage. Removed catalogue
  rows and quotation requests keep their earlier handling (not financial history).
- Qualifying purchase (owner decision 2026-12-16, B040 §15a; test exclusion removed by B042
  2026-12-28): a confirmed sale linked to a CRM customer, one per sale record (`sale_key`), so a
  replayed or repeated update can never count a purchase twice. Confirmed sales = qualifying
  purchases + confirmed sales whose customer is not identified (an exact partition).
- Purchase (B042 §2, owner decision 2026-12-28): the customer classification — lifecycle stages,
  buyers and repeat buyers — counts `is_purchase`, which is independent of payment evidence: a
  completed and confirmed sale linked to a CRM customer, not a register row, not cancelled or
  returned. Website and native sales: exactly the
  qualifying purchases (Option A: delivered, whatever the payment status). Historical sales: an
  invoiced, not returned sale with a positive amount, whether its payment status is paid, unpaid
  or unknown. Payment never changes here: `financial_class`, collected amounts and every money
  figure keep their payment rules, so an unknown or unpaid historical payment stays unknown or
  unpaid and is never counted as collected or verified — unless the owner-approved historical
  settlement below applies to it.
- Historical payment settlement (final B042 owner decision, 2026-12-28): the owner approved
  treating imported historical sales with an unpaid or unknown payment status as paid for the
  historical business baseline. It applies only through an active row of
  `business_historical_settlement` (written by the owner-approved `historical_settlement --apply`
  run; nothing applies before it). A settled sale is a confirmed sale with its imported net amount
  collected, evidence basis `historical_settlement`: never gateway-verified, never staff- or
  employee-verified and never the B039 paid ledger, and reported separately. The imported payment
  status (`source_payment_status`) is unchanged; no payment record, receipt, verification or
  payment date is created. Eligible: imported historical sales only (never website or native
  orders, never future transactions), not a register row, not returned, imported status not paid,
  positive gross and net amounts. One active settlement per sale, and a sale already paid is never
  eligible, so nothing is counted twice.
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
HISTORICAL_SETTLEMENT = "historical_settlement"  # owner-approved baseline settlement (B042)
# Payments recorded in a closed Shopify store's own historical exports, accepted by the owner
# (SH-17, 2027-01-01): never gateway- or staff-verified.
HISTORICAL_ACCEPTANCE = "historical_acceptance"
RECORDED_UNVERIFIED = "recorded_unverified"
COLLECTION_BASES = (
    GATEWAY_VERIFIED,
    STAFF_VERIFIED,
    HISTORICAL_LEDGER,
    HISTORICAL_SETTLEMENT,
    HISTORICAL_ACCEPTANCE,
    RECORDED_UNVERIFIED,
)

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


SETTLEMENT_TABLE = "business_historical_settlement"
_settlements_ready = False

# Imported historical sales eligible for the owner-approved settlement (alias s = unified.sale,
# h = sales_history.sale). One definition for the settlement run, its preview and the facts.
SETTLEMENT_ELIGIBLE = f"""s.source_system = '{HISTORICAL}'
       AND h.source_layout IS DISTINCT FROM '{REGISTER_LAYOUT}'
       AND s.source_payment_status IS DISTINCT FROM 'paid'
       AND s.source_payment_status IS DISTINCT FROM 'returned'
       AND s.gross_amount > 0 AND s.net_amount > 0"""

ELIGIBLE_SETTLEMENT_SQL = f"""SELECT s.sale_key, h.id AS sale_id, s.source_payment_status, s.net_amount, s.currency
  FROM unified.sale s
  JOIN sales_history.sale h ON s.source_system = '{HISTORICAL}' AND h.id::text = s.source_pk
 WHERE {SETTLEMENT_ELIGIBLE}"""


def settlements_ready() -> bool:
    """Whether the settlement table exists (migration business.0009 applied); remembered once
    true. Until then no settlement applies anywhere. No database (offline tests): not ready."""
    global _settlements_ready
    if not _settlements_ready:
        try:
            from django.db import connection

            with connection.cursor() as cursor:
                cursor.execute(f"SELECT to_regclass('public.{SETTLEMENT_TABLE}') IS NOT NULL")
                _settlements_ready = bool(cursor.fetchone()[0])
        except Exception:  # noqa: BLE001 - no database: no settlement applies
            return False
    return _settlements_ready


CLEANUP_TABLE = "business_uat_cleanup"
_cleanup_ready = False


def cleanup_ready() -> bool:
    """Whether the UAT cleanup table exists (business.0009 applied); remembered once true."""
    global _cleanup_ready
    if not _cleanup_ready:
        try:
            from django.db import connection

            with connection.cursor() as cursor:
                cursor.execute(f"SELECT to_regclass('public.{CLEANUP_TABLE}') IS NOT NULL")
                _cleanup_ready = bool(cursor.fetchone()[0])
        except Exception:  # noqa: BLE001 - no database: nothing is cleaned
            return False
    return _cleanup_ready


def _attempt_cleaned_sql() -> str:
    """`is_test` of a verified Kent WNL attempt row: its sale has an active UAT cleanup row (the
    same rule as unified.0006). False until the cleanup table exists."""
    if not cleanup_ready():
        return "false"
    return f"""EXISTS (SELECT 1 FROM public.{CLEANUP_TABLE} u
                    WHERE u.record_kind = 'sale' AND u.record_key = 'kent_wnl:' || a.order_id::text
                      AND u.restored_at IS NULL)"""


def _settled_sql(settlements: str | None) -> str:
    """Settled historical sales (sale_key). `settlements`: None = the active settlement rows when
    their table exists; "simulate" = every eligible sale (read-only preview of the impact);
    "none" = no settlement (the figures before it)."""
    if settlements == "simulate":
        return f"SELECT e.sale_key FROM ({ELIGIBLE_SETTLEMENT_SQL}) e"
    if settlements == "none" or (settlements is None and not settlements_ready()):
        return "SELECT NULL::text AS sale_key WHERE false"
    return f"SELECT DISTINCT t.sale_key FROM public.{SETTLEMENT_TABLE} t WHERE t.voided_at IS NULL"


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


SHOPIFY = "shopify"
SHOPIFY_TRANSACTION_TABLE = "src_shopify.transaction"
_shopify_ready = False


def shopify_ready() -> bool:
    """Whether the Shopify copy exists (migration shopify.0001 applied); remembered once true.
    Until then no Shopify collection is recognised anywhere (there is no Shopify data either)."""
    global _shopify_ready
    if not _shopify_ready:
        try:
            from django.db import connection

            with connection.cursor() as cursor:
                cursor.execute(f"SELECT to_regclass('{SHOPIFY_TRANSACTION_TABLE}') IS NOT NULL")
                _shopify_ready = bool(cursor.fetchone()[0])
        except Exception:  # noqa: BLE001 - no database: no Shopify collection
            return False
    return _shopify_ready


def _shopify_verified_sql() -> str:
    """Gateway-verified Shopify collections for the per-sale facts (B049 §4.5, T037 §5.8): the
    verified share of money already counted from the same unified.payment rows (amount 0 here,
    so nothing is counted twice). `gateway_verified` is set by apps.shopify for a successful sale
    or capture through a gateway Shopify confirmed is not manual, not cash on delivery and not a
    test transaction."""
    if not shopify_ready():
        return ""
    return f"""
    UNION ALL
    SELECT '{SHOPIFY}:' || t.order_key, 0, 0, t.amount
      FROM {SHOPIFY_TRANSACTION_TABLE} t WHERE t.gateway_verified"""


RECOGNITION_TABLE = "shopify_history_recognition"
_recognitions_ready = False

# Orders of a closed (former) Shopify store eligible for the owner-approved historical
# recognition (SH-14, 2026-12-30): fulfilled, not cancelled, not refunded, partly refunded or
# voided, still present, and without a successful refund record. Exactly the rule
# apps.shopify.history_import.recognise() applies; "simulate" previews it read-only.
ELIGIBLE_RECOGNITION_SQL = f"""SELECT '{SHOPIFY}:' || o.key AS sale_key
  FROM src_shopify."order" o
  JOIN public.shopify_store st ON st.id = o.store_id AND st.status = 'closed'
 WHERE o.removed_at IS NULL AND o.cancelled_at IS NULL
   AND o.fulfillment_status = 'fulfilled'
   AND coalesce(o.financial_status, '') NOT IN ('refunded', 'partially_refunded', 'voided')
   AND NOT EXISTS (SELECT 1 FROM {SHOPIFY_TRANSACTION_TABLE} t
                    WHERE t.order_key = o.key AND t.kind = 'refund' AND t.status = 'success'
                      AND t.removed_at IS NULL)"""


def recognitions_ready() -> bool:
    """Whether the recognition table exists (migration shopify.0005 applied); remembered once
    true. Until then no Shopify order is recognised anywhere."""
    global _recognitions_ready
    if not _recognitions_ready:
        try:
            from django.db import connection

            with connection.cursor() as cursor:
                cursor.execute(f"SELECT to_regclass('public.{RECOGNITION_TABLE}') IS NOT NULL")
                _recognitions_ready = bool(cursor.fetchone()[0])
        except Exception:  # noqa: BLE001 - no database: nothing is recognised
            return False
    return _recognitions_ready


def _recognised_sql(recognitions: str | None) -> str:
    """Recognised historical Shopify sales (sale_key). `recognitions`: None = the active rows of
    closed stores when the table exists; "simulate" = every eligible order (read-only preview);
    "none" = no recognition."""
    if recognitions == "simulate":
        if not recognitions_ready():
            return "SELECT NULL::text AS sale_key WHERE false"
        return f"SELECT e.sale_key FROM ({ELIGIBLE_RECOGNITION_SQL}) e"
    if recognitions == "none" or (recognitions is None and not recognitions_ready()):
        return "SELECT NULL::text AS sale_key WHERE false"
    return f"""SELECT DISTINCT r.sale_key FROM public.{RECOGNITION_TABLE} r
                 JOIN public.shopify_store st ON st.id = r.store_id AND st.status = 'closed'
                WHERE r.voided_at IS NULL"""


ACCEPTANCE_TABLE = "shopify_history_payment_acceptance"
_acceptances_ready = False

# Transactions of a closed (former) Shopify store eligible for the owner-approved historical
# payment acceptance (SH-17, 2027-01-01): a successful sale or capture with a positive amount,
# not a test, not gateway-verified (already verified), still present, on a paid or partly paid
# order that is present, not cancelled, not refunded, partly refunded or voided, without a
# successful refund record, not held for review or linked to an existing sale, and without an
# active staff verification (already verified by staff). Pending, failed, authorisation, void and
# refund transactions are never eligible. Exactly the rule apps.shopify.history_import
# .accept_payments() applies; "simulate" previews it read-only.
ELIGIBLE_ACCEPTANCE_SQL = f"""SELECT t.key AS transaction_key, t.order_key,
       '{SHOPIFY}:payment:' || t.key AS payment_key, '{SHOPIFY}:' || t.order_key AS sale_key,
       t.amount, t.currency, o.store_id
  FROM {SHOPIFY_TRANSACTION_TABLE} t
  JOIN src_shopify."order" o ON o.key = t.order_key
  JOIN public.shopify_store st ON st.id = o.store_id AND st.status = 'closed'
 WHERE t.kind IN ('sale', 'capture') AND t.status = 'success' AND NOT t.test
   AND t.removed_at IS NULL AND t.amount > 0 AND NOT t.gateway_verified
   AND o.removed_at IS NULL AND o.cancelled_at IS NULL
   AND o.financial_status IN ('paid', 'partially_paid')
   AND NOT EXISTS (SELECT 1 FROM {SHOPIFY_TRANSACTION_TABLE} r
                    WHERE r.order_key = o.key AND r.kind = 'refund' AND r.status = 'success'
                      AND r.removed_at IS NULL)
   AND NOT EXISTS (SELECT 1 FROM public.shopify_history_record hr
                    WHERE hr.entity = 'order' AND hr.target_key = o.key
                      AND ((hr.action = 'held_for_review' AND hr.resolved_at IS NULL)
                           OR hr.action = 'linked_existing' OR hr.resolution = 'duplicate'))
   AND NOT EXISTS (SELECT 1 FROM public.{VERIFICATION_TABLE} cv
                    WHERE cv.sale_key = '{SHOPIFY}:' || o.key AND cv.voided_at IS NULL)"""


def acceptances_ready() -> bool:
    """Whether the payment acceptance table exists (migration shopify.0006 applied); remembered
    once true. Until then no payment is accepted anywhere."""
    global _acceptances_ready
    if not _acceptances_ready:
        try:
            from django.db import connection

            with connection.cursor() as cursor:
                cursor.execute(f"SELECT to_regclass('public.{ACCEPTANCE_TABLE}') IS NOT NULL")
                _acceptances_ready = bool(cursor.fetchone()[0])
        except Exception:  # noqa: BLE001 - no database: nothing is accepted
            return False
    return _acceptances_ready


def _accepted_rows_sql(acceptances: str | None) -> str:
    """Accepted payment rows (payment_key, sale_key, amount). `acceptances`: None = the active
    rows of closed stores when the table exists; "simulate" = every eligible transaction
    (read-only preview); "none" = no acceptance (the figures before it)."""
    empty = (
        "SELECT NULL::text AS payment_key, NULL::text AS sale_key, 0::numeric AS amount WHERE false"
    )
    if acceptances == "simulate":
        if not acceptances_ready():
            return empty
        return f"SELECT e.payment_key, e.sale_key, e.amount FROM ({ELIGIBLE_ACCEPTANCE_SQL}) e"
    if acceptances == "none" or (acceptances is None and not acceptances_ready()):
        return empty
    return f"""SELECT a.payment_key, a.sale_key, a.amount FROM public.{ACCEPTANCE_TABLE} a
                 JOIN public.shopify_store st ON st.id = a.store_id AND st.status = 'closed'
                WHERE a.voided_at IS NULL"""


def _shopify_gateway_row_sql(alias: str = "payment") -> str:
    """Whether a unified.payment row is a gateway-verified Shopify transaction (`alias`: the
    table's name or alias in the calling query; the unaliased table is `payment`)."""
    if not shopify_ready():
        return "false"
    prefix = f"{SHOPIFY}:payment:"
    return (
        f"({alias}.source_system = '{SHOPIFY}' AND EXISTS (SELECT 1 FROM {SHOPIFY_TRANSACTION_TABLE} st"
        f" WHERE st.key = substr({alias}.payment_key, {len(prefix) + 1}) AND st.gateway_verified))"
    )


def facts_sql(
    verifications: bool | None = None,
    settlements: str | None = None,
    recognitions: str | None = None,
    acceptances: str | None = None,
) -> str:
    """unified.sale plus the derived financial columns, as a parenthesised subquery.

    `verifications`: include staff cash verifications (None: when their table exists).
    `settlements`: the owner-approved historical settlement (see `_settled_sql`).
    `recognitions`: the owner-approved recognition of fulfilled orders of a closed Shopify store
    (SH-14, see `_recognised_sql`): a confirmed sale with its actual payment evidence unchanged
    (`is_historical_recognition`; receivables and collections follow the payment records).
    `acceptances`: the owner-approved acceptance of payments recorded in a closed Shopify store's
    exports (SH-17, see `_accepted_rows_sql`): `accepted_amount` (money already counted as
    collected, never verified) gives the basis `historical_acceptance` and is not awaiting
    verification; amounts, classes and receivables are unchanged. Added
    verification columns (website sales; NULL for historical sales): gateway_verified_amount,
    staff_verified_amount (capped, D-A), verification_target, verification_status,
    unverified_amount, verified_not_recorded_amount.

    Added columns: is_register_record, financial_class, collected_amount (NULL = not verifiable),
    verified_collected_amount (website sales: gateway-verified part; NULL for historical sales),
    receivable_amount (confirmed sales only; NULL = not verifiable), collection_basis (evidence
    basis of the collected amount, NULL when nothing is collected), has_refund_record,
    is_suspected_test (always false since B042, kept for the API), is_historical_settlement,
    is_qualifying_purchase, is_purchase (customer classification, B042 §2),
    is_historical_return_entry, is_order (a purchase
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
           AND p.source_system <> '{HISTORICAL}' AND NOT ({DERIVED_PAYMENT}){_attempts_sql()}{_shopify_verified_sql()}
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
  ), settled AS ({_settled_sql(settlements)}
  ), recognised AS ({_recognised_sql(recognitions)}
  ), staff AS ({_staff_sql(verifications)}
  ), accepted AS (
    SELECT a.sale_key, sum(a.amount) AS amount FROM ({_accepted_rows_sql(acceptances)}) a
     GROUP BY a.sale_key
  ), base AS (
    SELECT s.*,
           (h.source_layout = '{REGISTER_LAYOUT}') IS TRUE AS is_register_record,
           CASE
             WHEN h.source_layout = '{REGISTER_LAYOUT}' THEN '{REGISTER_RECORD}'
             WHEN s.source_system = '{HISTORICAL}' THEN
               CASE WHEN se.sale_key IS NOT NULL AND {SETTLEMENT_ELIGIBLE} THEN '{CONFIRMED}'
               ELSE CASE s.source_payment_status
                 WHEN 'returned' THEN '{RETURNED}'
                 WHEN 'paid' THEN CASE WHEN s.gross_amount > 0 THEN '{CONFIRMED}' ELSE '{UNCLASSIFIED}' END
                 WHEN 'not_paid' THEN '{NOT_PAID}'
                 ELSE '{PAYMENT_UNKNOWN}' END END
             WHEN s.order_status = 'cancelled' THEN '{CANCELLED}'
             WHEN s.order_status = 'returned' THEN '{RETURNED}'
             WHEN s.is_confirmed_sale THEN '{CONFIRMED}'
             WHEN rc.sale_key IS NOT NULL AND r.sale_key IS NULL THEN '{CONFIRMED}'
             WHEN s.order_status = 'open' THEN '{OPEN}'
             ELSE '{UNCLASSIFIED}'
           END AS financial_class,
           CASE
             WHEN s.source_system = '{HISTORICAL}' THEN
               CASE WHEN s.source_payment_status = 'paid' AND s.gross_amount > 0 THEN s.net_amount
                    WHEN se.sale_key IS NOT NULL AND {SETTLEMENT_ELIGIBLE} THEN s.net_amount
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
           CASE WHEN s.source_system <> '{HISTORICAL}' THEN
             least(coalesce(ac.amount, 0), coalesce(c.amount, 0))
           END AS accepted_amount,
           false AS is_suspected_test,
           (se.sale_key IS NOT NULL AND {SETTLEMENT_ELIGIBLE}) IS TRUE AS is_historical_settlement,
           (rc.sale_key IS NOT NULL AND r.sale_key IS NULL AND NOT coalesce(s.is_confirmed_sale, false)
            AND s.order_status IS DISTINCT FROM 'cancelled' AND s.order_status IS DISTINCT FROM 'returned')
             AS is_historical_recognition
      FROM unified.sale s
      LEFT JOIN sales_history.sale h
        ON s.source_system = '{HISTORICAL}' AND h.id::text = s.source_pk
      LEFT JOIN collected c ON c.sale_key = s.sale_key
      LEFT JOIN refunds r ON r.sale_key = s.sale_key
      LEFT JOIN settled se ON se.sale_key = s.sale_key
      LEFT JOIN recognised rc ON rc.sale_key = s.sale_key
      LEFT JOIN staff sv ON sv.sale_key = s.sale_key
      LEFT JOIN accepted ac ON ac.sale_key = s.sale_key
  )
  SELECT b.*,
         (b.financial_class = '{CONFIRMED}' AND b.customer_id IS NOT NULL) AS is_qualifying_purchase,
         (b.customer_id IS NOT NULL AND NOT b.is_register_record
          AND CASE WHEN b.source_system = '{HISTORICAL}'
                   THEN b.is_confirmed_sale AND b.source_payment_status IS DISTINCT FROM 'returned'
                        AND coalesce(b.gross_amount, 0) > 0
                   ELSE b.financial_class = '{CONFIRMED}' END) AS is_purchase,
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
           WHEN b.is_historical_settlement THEN '{HISTORICAL_SETTLEMENT}'
           WHEN b.source_system = '{HISTORICAL}' THEN '{HISTORICAL_LEDGER}'
           WHEN b.gateway_verified_amount >= b.collected_amount THEN '{GATEWAY_VERIFIED}'
           WHEN b.verified_collected_amount >= b.collected_amount THEN '{STAFF_VERIFIED}'
           WHEN b.accepted_amount > 0
                AND b.verified_collected_amount + b.accepted_amount >= b.collected_amount
             THEN '{HISTORICAL_ACCEPTANCE}'
           ELSE '{RECORDED_UNVERIFIED}'
         END AS collection_basis,
         CASE
           WHEN b.source_system = '{HISTORICAL}' THEN NULL
           -- Nothing awaits verification: no recorded money, or all of it accepted (SH-17).
           WHEN b.verified_collected_amount = 0
                AND coalesce(b.verification_target, 0) - coalesce(b.accepted_amount, 0) <= 0 THEN NULL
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
           greatest(b.verification_target - b.verified_collected_amount - coalesce(b.accepted_amount, 0), 0)
         END AS unverified_amount,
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
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collection_basis = 'historical_settlement'))::int AS completed_collected_settlement,
  coalesce(sum({a}.collected_amount) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collection_basis = 'historical_settlement'), 0) AS completed_collected_settlement_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collection_basis = 'historical_acceptance'))::int AS completed_collected_acceptance,
  coalesce(sum({a}.collected_amount - coalesce({a}.verified_collected_amount, 0)) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collection_basis = 'historical_acceptance'), 0) AS completed_collected_acceptance_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collection_basis = 'recorded_unverified'))::int AS completed_collected_unverified,
  coalesce(sum({a}.collected_amount - coalesce({a}.verified_collected_amount, 0) - coalesce({a}.accepted_amount, 0)) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.collection_basis = 'recorded_unverified'), 0) AS completed_collected_unverified_value,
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
  (count(DISTINCT {a}.currency) FILTER (WHERE {a}.is_order))::int AS order_currencies,
  (count(DISTINCT {a}.currency) FILTER (WHERE {a}.financial_class = 'confirmed'))::int AS confirmed_currencies,
  (count(DISTINCT {a}.currency) FILTER (WHERE {a}.receivable_amount > 0))::int AS receivables_currencies,
  CASE WHEN count(*) FILTER (WHERE {a}.is_order AND {a}.currency IS NULL) = 0
            AND count(DISTINCT {a}.currency) FILTER (WHERE {a}.is_order) = 1
       THEN min({a}.currency) FILTER (WHERE {a}.is_order) END AS currency,
  0 AS suspected_test_orders,
  0 AS suspected_test_order_value,
  0 AS suspected_test_confirmed_sales,
  0 AS suspected_test_confirmed_value,
  0 AS suspected_test_receivables_value,
  (count(*) FILTER (WHERE {a}.is_qualifying_purchase))::int AS qualifying_purchases,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.is_qualifying_purchase), 0) AS qualifying_purchases_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.customer_id IS NULL))::int AS confirmed_unidentified,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.customer_id IS NULL), 0) AS confirmed_unidentified_value,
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
           {_attempt_cleaned_sql()},
           o.sync_deleted_at, true
      FROM ({attempts}) a
      LEFT JOIN src_kent_wnl."order" o ON o.id = a.order_id"""


def payment_facts_sql(
    verifications: bool | None = None,
    settlements: str | None = None,
    acceptances: str | None = None,
) -> str:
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
    unverified (its verified share is reported by the sale figures).

    Historical settlement (B042): the imported payment row of a settled historical sale (one per
    sale, dated by the sale date as every historical row) is collected with verification
    `historical_settlement`; its source status stays as imported.

    Historical payment acceptance (SH-17): an accepted payment row of a closed Shopify store keeps
    its amount and collection, has verification `historical_acceptance` and no longer needs
    verification. Gateway evidence and staff verification keep precedence."""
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
    SELECT {_PAYMENT_COLUMNS}, {_shopify_gateway_row_sql()} AS gateway_verified FROM unified.payment{_verified_attempt_rows_sql()}
  ), settled AS ({_settled_sql(settlements)}
  ), accepted AS (SELECT DISTINCT a.payment_key FROM ({_accepted_rows_sql(acceptances)}) a
  ), facts AS (
    SELECT p.*,
           (ap.payment_key IS NOT NULL) AS accepted,
           (p.source_system = '{HISTORICAL}' AND p.kind = 'payment' AND se.sale_key IS NOT NULL
            AND NOT p.is_collected AND lower(coalesce(p.source_status, '')) NOT IN ('paid', 'returned')
            AND h.total_amount > 0 AND p.amount > 0) AS settled,
           (p.kind = 'payment' AND NOT ({DERIVED_PAYMENT})
            AND (p.is_collected OR (p.source_system = '{HISTORICAL}' AND se.sale_key IS NOT NULL
                                    AND lower(coalesce(p.source_status, '')) NOT IN ('paid', 'returned')
                                    AND p.amount > 0))
            AND (p.source_system <> '{HISTORICAL}' OR h.total_amount > 0)) AS collected,
           (p.kind = 'refund' AND p.amount IS NOT NULL AND EXISTS (
              SELECT 1 FROM crm.channel_status_map m
               WHERE m.source_system = p.source_system AND m.domain = 'payment'
                 AND m.source_value = lower(p.source_status) AND m.unified_value = 'paid')) AS refund_confirmed
      FROM pay p
      LEFT JOIN sales_history.sale h
        ON p.source_system = '{HISTORICAL}' AND p.sale_key = '{HISTORICAL}:' || h.id::text
      LEFT JOIN settled se ON se.sale_key = p.sale_key
      LEFT JOIN accepted ap ON ap.payment_key = p.payment_key
  )
  SELECT x.*,
         CASE WHEN NOT x.collected THEN NULL
              WHEN x.gateway_verified THEN '{GATEWAY_VERIFIED}'
              WHEN x.settled THEN '{HISTORICAL_SETTLEMENT}'
              WHEN x.source_system = '{HISTORICAL}' THEN '{HISTORICAL_LEDGER}'
              WHEN ({staff_row}) IS TRUE THEN '{STAFF_VERIFIED}'
              WHEN x.accepted THEN '{HISTORICAL_ACCEPTANCE}'
              ELSE '{RECORDED_UNVERIFIED}' END AS verification,
         ((x.collected AND NOT x.gateway_verified AND x.source_system <> '{HISTORICAL}'
           AND ({staff_row}) IS NOT TRUE AND NOT x.accepted)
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
       (count(*) FILTER (WHERE p.collected AND p.verification = '{HISTORICAL_SETTLEMENT}'))::int AS gross_settlement,
       coalesce(sum(p.amount) FILTER (WHERE p.collected AND p.verification = '{HISTORICAL_SETTLEMENT}'), 0) AS gross_settlement_value,
       (count(*) FILTER (WHERE p.collected AND p.verification = '{HISTORICAL_ACCEPTANCE}'))::int AS gross_acceptance,
       coalesce(sum(p.amount) FILTER (WHERE p.collected AND p.verification = '{HISTORICAL_ACCEPTANCE}'), 0) AS gross_acceptance_value,
       (count(*) FILTER (WHERE p.collected AND p.verification = '{RECORDED_UNVERIFIED}'))::int AS gross_unverified,
       coalesce(sum(p.amount) FILTER (WHERE p.collected AND p.verification = '{RECORDED_UNVERIFIED}'), 0) AS gross_unverified_value,
       (count(*) FILTER (WHERE p.needs_verification))::int AS payments_to_verify,
       coalesce(sum(p.amount) FILTER (WHERE p.needs_verification AND NOT ({DERIVED_PAYMENT})), 0) AS payments_to_verify_value,
       (count(*) FILTER (WHERE p.needs_verification AND ({DERIVED_PAYMENT})))::int AS payments_to_verify_without_amount,
       (count(*) FILTER (WHERE p.collected AND p.currency IS NULL))::int AS collections_without_currency,
       (count(DISTINCT p.currency) FILTER (WHERE p.collected))::int AS collections_currencies,
       (count(*) FILTER (WHERE p.refund_confirmed AND p.currency IS NULL))::int AS refunds_without_currency,
       (count(DISTINCT p.currency) FILTER (WHERE p.collected OR p.refund_confirmed))::int AS net_currencies,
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
    # CORE-05: amounts in different currencies are never one valid figure. The total stays (for
    # comparison with earlier reports) but is marked incomplete; `currency` is then null.
    flag("order_value", "currency_mixed", _n(figures.get("order_currencies")) > 1)
    flag("confirmed_sales_value", "currency_mixed", _n(figures.get("confirmed_currencies")) > 1)
    flag("receivables_value", "currency_mixed", _n(figures.get("receivables_currencies")) > 1)
    flag("gross_collections_value", "currency_mixed", _n(figures.get("collections_currencies")) > 1)
    flag("net_collections_value", "currency_mixed", _n(figures.get("net_currencies")) > 1)
    flag(
        "net_collections_value",
        "refund_currency_missing",
        _n(figures.get("refunds_without_currency")),
    )
    figures["incomplete"] = incomplete
    return figures


def without_values(incomplete: dict | None) -> dict:
    """`incomplete` without money metrics, for users who may not see sales values (D13)."""
    return {k: v for k, v in (incomplete or {}).items() if not k.endswith("_value")}
