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
  received. No such state is verified yet (KENT_WNL_COLLECTED_ATTEMPT_STATES is empty), so a
  Kent WNL order marked paid has an unverified collected amount: it is never taken from the
  order total.
- Refunds: confirmed only with a successful refund record and an amount. Returns recorded in the
  historical ledger and returned orders without a refund record are shown apart.
- Missing amounts, unknown payment states and missing currencies are counted and reported, never
  turned into zero or a default currency. Each figure carries `incomplete`: metric → reasons.
- Records under an open "suspected test record" review stay in the totals (staff decide; nothing is
  classified automatically); their share of each figure is shown separately.
- Qualifying purchase (owner decision 2026-12-16, B040 §15a): a confirmed sale linked to a CRM
  customer and not under an open suspected-test review. Buyers, repeat buyers and the website
  purchase stages of the customer lifecycle are counted from qualifying purchases only, one per
  sale record (`sale_key`), so a replayed or repeated update can never count a purchase twice.
  Confirmed sales = qualifying purchases + suspected-test confirmed sales + confirmed sales whose
  customer is not identified (an exact partition, shown on the dashboard).
"""

from __future__ import annotations

from decimal import Decimal

HISTORICAL = "historical_import"
REGISTER_LAYOUT = "customer_register"

# Kent WNL `payment_attempt.state` values proven (by the channel owner) to mean money received.
# The source declares no vocabulary (no CHECK, enum or comment; 0 rows on 2026-12-16), so none is
# verified. Adding a value here needs the owner's confirmation and a T028 entry.
KENT_WNL_COLLECTED_ATTEMPT_STATES: tuple[str, ...] = ()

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


def _attempts_sql() -> str:
    """Verified Kent WNL collections (none until a state is confirmed)."""
    if not KENT_WNL_COLLECTED_ATTEMPT_STATES:
        return ""
    return f"""
    UNION ALL
    SELECT 'kent_wnl:' || a.order_id::text, a.amount_cents / 100.0, 0
      FROM src_kent_wnl.payment_attempt a
     WHERE a.sync_deleted_at IS NULL AND a.state IN ({_sql_list(KENT_WNL_COLLECTED_ATTEMPT_STATES)})"""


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


def facts_sql() -> str:
    """unified.sale plus the derived financial columns, as a parenthesised subquery.

    Added columns: is_register_record, financial_class, collected_amount (NULL = not verifiable),
    receivable_amount (confirmed sales only; NULL = not verifiable), has_refund_record,
    is_suspected_test, is_qualifying_purchase.
    """
    return f"""(
  WITH collected AS (
    SELECT x.sale_key, sum(x.amount) AS amount, sum(x.without_amount) AS without_amount
      FROM (
        SELECT p.sale_key, p.amount, (p.amount IS NULL)::int AS without_amount
          FROM unified.payment p
         WHERE p.kind = 'payment' AND p.is_collected AND p.removed_at_source IS NULL
           AND p.source_system <> '{HISTORICAL}' AND NOT ({DERIVED_PAYMENT}){_attempts_sql()}
      ) x GROUP BY x.sale_key
  ), refunds AS (
    SELECT DISTINCT p.sale_key FROM unified.payment p
     WHERE p.kind = 'refund' AND p.removed_at_source IS NULL
  ), suspected AS ({_SUSPECTED}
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
           (r.sale_key IS NOT NULL) AS has_refund_record,
           (st.sale_key IS NOT NULL) AS is_suspected_test
      FROM unified.sale s
      LEFT JOIN sales_history.sale h
        ON s.source_system = '{HISTORICAL}' AND h.id::text = s.source_pk
      LEFT JOIN collected c ON c.sale_key = s.sale_key
      LEFT JOIN refunds r ON r.sale_key = s.sale_key
      LEFT JOIN suspected st ON st.sale_key = s.sale_key
  )
  SELECT b.*,
         (b.financial_class = '{CONFIRMED}' AND b.customer_id IS NOT NULL
          AND NOT b.is_suspected_test) AS is_qualifying_purchase,
         CASE
           WHEN b.financial_class <> '{CONFIRMED}' THEN NULL
           WHEN b.source_system = '{HISTORICAL}' THEN 0
           WHEN b.net_amount IS NULL OR b.collected_amount IS NULL THEN NULL
           WHEN b.payment_status = 'paid' THEN 0
           WHEN b.payment_status IN ('unpaid', 'failed') THEN greatest(b.net_amount - b.collected_amount, 0)
         END AS receivable_amount
    FROM base b
)"""


_FIGURES = """
  (count(*) FILTER (WHERE NOT {a}.is_register_record))::int AS orders,
  coalesce(sum({a}.net_amount) FILTER (WHERE NOT {a}.is_register_record), 0) AS order_value,
  (count(*) FILTER (WHERE NOT {a}.is_register_record AND {a}.net_amount IS NULL))::int AS orders_without_amount,
  (count(*) FILTER (WHERE {a}.is_register_record))::int AS register_records,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed'))::int AS confirmed_sales,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'confirmed'), 0) AS confirmed_sales_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.net_amount IS NULL))::int AS confirmed_without_amount,
  coalesce(sum({a}.shipping_amount) FILTER (WHERE {a}.financial_class = 'confirmed'), 0) AS confirmed_shipping_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.shipping_amount IS NULL))::int AS confirmed_shipping_not_recorded,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.receivable_amount > 0))::int AS receivables,
  coalesce(sum({a}.receivable_amount) FILTER (WHERE {a}.financial_class = 'confirmed'), 0) AS receivables_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.receivable_amount IS NULL))::int AS receivables_unverified,
  (count(*) FILTER (WHERE {a}.financial_class = 'unclassified'))::int AS unclassified,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'unclassified'), 0) AS unclassified_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'payment_unknown'))::int AS payment_unknown,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'payment_unknown'), 0) AS payment_unknown_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'payment_unknown' AND {a}.net_amount IS NULL))::int AS payment_unknown_without_amount,
  (count(*) FILTER (WHERE {a}.financial_class = 'not_paid'))::int AS not_paid,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'not_paid'), 0) AS not_paid_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'returned'))::int AS returns,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'returned'), 0) AS returns_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'returned' AND {a}.net_amount IS NULL))::int AS returns_without_amount,
  (count(*) FILTER (WHERE {a}.financial_class = 'cancelled'))::int AS cancelled,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'cancelled'), 0) AS cancelled_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'open'))::int AS open_orders,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'open'), 0) AS open_value,
  (count(*) FILTER (WHERE NOT {a}.is_register_record AND {a}.currency IS NULL))::int AS without_currency,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.currency IS NULL))::int AS confirmed_without_currency,
  (count(*) FILTER (WHERE {a}.receivable_amount > 0 AND {a}.currency IS NULL))::int AS receivables_without_currency,
  CASE WHEN count(*) FILTER (WHERE NOT {a}.is_register_record AND {a}.currency IS NULL) = 0
            AND count(DISTINCT {a}.currency) = 1 THEN min({a}.currency) END AS currency,
  (count(*) FILTER (WHERE NOT {a}.is_register_record AND {a}.is_suspected_test))::int AS suspected_test_orders,
  coalesce(sum({a}.net_amount) FILTER (WHERE NOT {a}.is_register_record AND {a}.is_suspected_test), 0) AS suspected_test_order_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.is_suspected_test))::int AS suspected_test_confirmed_sales,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.is_suspected_test), 0) AS suspected_test_confirmed_value,
  coalesce(sum({a}.receivable_amount) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.is_suspected_test), 0) AS suspected_test_receivables_value,
  (count(*) FILTER (WHERE {a}.is_qualifying_purchase))::int AS qualifying_purchases,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.is_qualifying_purchase), 0) AS qualifying_purchases_value,
  (count(*) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.customer_id IS NULL AND NOT {a}.is_suspected_test))::int AS confirmed_unidentified,
  coalesce(sum({a}.net_amount) FILTER (WHERE {a}.financial_class = 'confirmed' AND {a}.customer_id IS NULL AND NOT {a}.is_suspected_test), 0) AS confirmed_unidentified_value,
  (count(*) FILTER (WHERE NOT {a}.is_register_record AND {a}.source_system <> 'historical_import'))::int AS website_orders,
  coalesce(sum({a}.net_amount) FILTER (WHERE NOT {a}.is_register_record AND {a}.source_system <> 'historical_import'), 0) AS website_order_value,
  (count(*) FILTER (WHERE NOT {a}.is_register_record AND {a}.source_system = 'historical_import'))::int AS historical_sales,
  coalesce(sum({a}.net_amount) FILTER (WHERE NOT {a}.is_register_record AND {a}.source_system = 'historical_import'), 0) AS historical_sales_value"""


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


def payment_facts_sql() -> str:
    """unified.payment plus `collected` and `refund_confirmed`, as a parenthesised subquery.

    One definition for the collection figures and the payment lists behind them, so a drill-down
    lists exactly the records a figure adds up."""
    return f"""(
  SELECT p.*,
         (p.kind = 'payment' AND p.is_collected AND NOT ({DERIVED_PAYMENT})
          AND (p.source_system <> '{HISTORICAL}' OR h.total_amount > 0)) AS collected,
         (p.kind = 'refund' AND p.amount IS NOT NULL AND EXISTS (
            SELECT 1 FROM crm.channel_status_map m
             WHERE m.source_system = p.source_system AND m.domain = 'payment'
               AND m.source_value = lower(p.source_status) AND m.unified_value = 'paid')) AS refund_confirmed
    FROM unified.payment p
    LEFT JOIN sales_history.sale h
      ON p.source_system = '{HISTORICAL}' AND p.sale_key = '{HISTORICAL}:' || h.id::text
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
       {alias}.amount, {alias}.currency, {alias}.method, {alias}.occurred_at, {alias}.occurred_date"""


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

    flag("order_value", "amount_missing", _n(figures.get("orders_without_amount")))
    flag("confirmed_sales_value", "amount_missing", _n(figures.get("confirmed_without_amount")))
    flag("confirmed_sales_value", "payment_status_unknown", _n(figures.get("payment_unknown")))
    flag("receivables_value", "payment_evidence_missing", _n(figures.get("receivables_unverified")))
    flag("returns_value", "amount_missing", _n(figures.get("returns_without_amount")))
    flag(
        "payment_unknown_value", "amount_missing", _n(figures.get("payment_unknown_without_amount"))
    )
    for metric in ("gross_collections_value", "net_collections_value"):
        flag(
            metric, "paid_without_verified_amount", _n(figures.get("paid_without_verified_amount"))
        )
        flag(metric, "amount_missing", _n(figures.get("collections_without_amount")))
        flag(metric, "currency_missing", _n(figures.get("collections_without_currency")))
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
