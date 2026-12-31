# ruff: noqa: E501, S608
"""Business CRM read side (B040 / T028). Reads the `unified` views only (and the CRM's own
tables), with one server-side channel filter for every module (Global Channel Selector):

    channel = None  → all channels and historical sales
    channel = code  → rows whose `channel_code` is that channel (historical rows excluded)

Reporting rules (B040): confirmed test records are excluded (D7) and so are records removed at
the source; order value, confirmed sales, unclassified orders, collected payments, refunds and
returns are always separate figures (D12); historical sales are included in consolidated
figures and filterable on their own (`source=historical`, D14).

SQL identifiers are constants; every value is a bound parameter.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from django.db import connection

from apps.business import channel_accounts, collection_verification, finance, financial_actions
from apps.core.errors import DomainError, NotFound
from apps.crm import vocabulary as cv

MAX_PAGE_SIZE = 100


# --- helpers -----------------------------------------------------------------------------------
def channels() -> list[dict]:
    return rows(
        "SELECT channel_code AS code, name_ar, name_en FROM unified.channel WHERE is_active ORDER BY sort_order"
    )


# Source scopes of the Global Channel Selector besides the channels themselves (owner decision
# 2026-12-18, "Financial Source Separation"): every website together, or historical data only.
# `websites` becomes channel None + source `channels` (serializers); `historical` stays a channel
# value: sale_filter turns it into the historical rows, and website-only records (products,
# quotations, reviews) match nothing under it, which is exact: the history has none.
WEBSITES_SCOPE = "websites"
HISTORICAL_SCOPE = "historical"
# Native Engagement Center sales only (B041, 2026-12-27): orders employees create in the CRM.
# They have no website channel (channel_code NULL, source `engagement_center`); "all" includes
# them, a website channel or `websites` excludes them, `historical` excludes them.
DIRECT_SCOPE = "direct"
# Source of a sale as figures group it: its website channel, `direct` for native sales,
# `historical` for the history (alias s).
SOURCE_KEY = (
    "coalesce(s.channel_code, CASE WHEN s.source_system = 'engagement_center' "
    "THEN 'direct' ELSE 'historical' END)"
)


def validate_channel(value: str | None) -> str | None:
    value = (value or "").strip()
    if value in ("", "all"):
        return None
    if value in (WEBSITES_SCOPE, HISTORICAL_SCOPE, DIRECT_SCOPE):
        return value
    if value not in {c["code"] for c in channels()}:
        raise DomainError(code="invalid_channel", fields={"channel": ["invalid_channel"]})
    return value


def _decode(value):
    if isinstance(value, str) and value[:1] in ("{", "["):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def rows(sql: str, params: dict | list | None = None) -> list[dict]:
    with connection.cursor() as cur:
        cur.execute(sql, params if params else None)
        names = [c.name for c in cur.description]
        return [{n: _decode(v) for n, v in zip(names, r, strict=True)} for r in cur.fetchall()]


def one(sql: str, params: dict | list | None = None) -> dict | None:
    result = rows(sql, params)
    return result[0] if result else None


def page_window(page: int, page_size: int) -> tuple[int, int]:
    page_size = max(1, min(int(page_size or 25), MAX_PAGE_SIZE))
    page = max(1, int(page or 1))
    return page_size, (page - 1) * page_size


def paged(sql: str, params: dict, page: int, page_size: int) -> dict:
    """`sql` must select `count(*) OVER () AS _total`."""
    size, offset = page_window(page, page_size)
    data = rows(f"{sql} LIMIT {size} OFFSET {offset}", params)
    total = data[0].pop("_total") if data else 0
    for row in data[1:]:
        row.pop("_total", None)
    return {"results": data, "count": total, "page": offset // size + 1, "page_size": size}


def _sort(value: str | None, allowed: dict[str, str], default: str) -> str:
    key = (value or "").strip()
    descending = key.startswith("-")
    column = allowed.get(key.lstrip("-"))
    if not column:
        return allowed[default.lstrip("-")] + (" DESC" if default.startswith("-") else "")
    return column + (" DESC NULLS LAST" if descending else " ASC NULLS LAST")


def _like(q: str | None) -> str | None:
    q = (q or "").strip()
    if not q:
        return None
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
# Arabic letter variants folded for name search (same folding as identity matching).
ARABIC_FOLD_FROM = "أإآٱىةـ"
ARABIC_FOLD_TO = "اااايه"


def fold_arabic(text: str | None) -> str:
    """Name search folding: alef forms → ا, ى → ي, ة → ه, tatweel removed, lower case."""
    table = str.maketrans(ARABIC_FOLD_FROM[:-1], ARABIC_FOLD_TO, "ـ")
    return (text or "").translate(table).lower()


def fold_sql(expression: str) -> str:
    """The same folding in SQL (translate drops tatweel: it has no counterpart)."""
    return f"lower(translate({expression}, '{ARABIC_FOLD_FROM}', '{ARABIC_FOLD_TO}'))"


def _phone_digits(q: str | None) -> str | None:
    """Digits of a phone search, Arabic-Indic digits included (٠١٠… finds 010…)."""
    digits = "".join(ch for ch in (q or "").translate(_ARABIC_DIGITS) if ch.isdigit())
    return digits if len(digits) >= 6 else None


# --- sales filter (shared by sales list, payments, dashboard and reports) ---------------------
SOURCE_ALL, SOURCE_HISTORICAL, SOURCE_CHANNELS = "all", "historical", "channels"


def sale_filter(
    *,
    channel: str | None,
    source: str = SOURCE_ALL,
    date_from: date | None = None,
    date_to: date | None = None,
    alias: str = "s",
    include_test: bool = False,
) -> tuple[str, dict]:
    # Records removed at the source stay in scope (retention policy 2026-12-18, finance.py).
    clauses = ["true"]
    params: dict = {}
    if not include_test:
        clauses.append(f"NOT {alias}.is_test")
    if channel == HISTORICAL_SCOPE:
        clauses.append(f"{alias}.source_system = 'historical_import'")
    elif channel == DIRECT_SCOPE:
        clauses.append(f"{alias}.source_system = '{finance.NATIVE}'")
    elif channel == WEBSITES_SCOPE:
        clauses.append(f"{alias}.channel_code IS NOT NULL")
    elif channel:
        clauses.append(f"{alias}.channel_code = %(f_channel)s")
        params["f_channel"] = channel
    elif source == SOURCE_HISTORICAL:
        clauses.append(f"{alias}.source_system = 'historical_import'")
    elif source == SOURCE_CHANNELS:
        clauses.append(f"{alias}.channel_code IS NOT NULL")
    if date_from:
        clauses.append(f"{alias}.sale_date >= %(f_from)s")
        params["f_from"] = date_from
    if date_to:
        clauses.append(f"{alias}.sale_date <= %(f_to)s")
        params["f_to"] = date_to
    return " AND ".join(clauses), params


class _Facts:
    """`{FACTS}` in a query: the financial facts subquery, built when the query is built so the
    staff verification part follows migration business.0006 (finance.verifications_ready)."""

    def __format__(self, spec: str) -> str:
        return finance.facts_sql()

    def __str__(self) -> str:
        return finance.facts_sql()


FACTS = _Facts()


def current_line(line: str = "l", sale: str = "s") -> str:
    """Whether an order line counts in current product-sales figures (order-line rule, owner
    prompt 2026-12-18). A line counts while it exists at the source, and when it was removed
    together with its whole order: a deleted order keeps its last recorded lines. A line removed
    while its order still exists was edited out of that order at the website: it stays in the
    order's history (sale detail) but no longer counts, so product figures follow the current
    order. Tombstones written by one synchronisation transaction share one timestamp (engine)."""
    return (
        f"({line}.removed_at_source IS NULL OR ({sale}.removed_at_source IS NOT NULL"
        f" AND {line}.removed_at_source >= {sale}.removed_at_source))"
    )


SOURCE_REVIEW_PAYMENT_REMOVED = "payment_removed"
SOURCE_REVIEW_LINES_MISMATCH = "lines_mismatch"


def source_review_sql(a: str = "s") -> str:
    """Why a website order that still exists at the source needs staff review, or NULL. A removal
    is never turned into a refund, payment reversal or adjustment; when the evidence does not add
    up, the order is flagged instead:
    - `payment_removed`: a payment record was removed while its order still exists. The payment
      stays in collections with its last recorded values (no reversal is inferred).
    - `lines_mismatch`: order lines were removed and the remaining lines no longer add up to the
      order's amount, so the edit cannot be confirmed from the source.
    A line removal whose remaining lines match the order's amount is a confirmed order edit."""
    return f"""(CASE WHEN {a}.removed_at_source IS NULL AND {a}.source_system <> '{finance.HISTORICAL}' THEN
      CASE WHEN EXISTS (SELECT 1 FROM unified.payment rp
                         WHERE rp.sale_key = {a}.sale_key AND rp.removed_at_source IS NOT NULL)
             THEN '{SOURCE_REVIEW_PAYMENT_REMOVED}'
           WHEN EXISTS (SELECT 1 FROM unified.sale_line rl
                         WHERE rl.sale_key = {a}.sale_key AND rl.removed_at_source IS NOT NULL)
            AND {a}.gross_amount IS DISTINCT FROM (
                SELECT sum(cl.line_total) FROM unified.sale_line cl
                 WHERE cl.sale_key = {a}.sale_key AND cl.removed_at_source IS NULL)
             THEN '{SOURCE_REVIEW_LINES_MISMATCH}' END END)"""


# A payment record belongs to a customer through its order (payment records carry no customer).
CUSTOMER_PAYMENT = (
    "p.sale_key IN (SELECT cs.sale_key FROM unified.sale cs WHERE cs.customer_id = %(customer_id)s)"
)


def figures_sql(alias: str = "s") -> str:
    """Aggregate figures over rows of FACTS (apps.business.finance)."""
    return finance.figures_sql(alias)


def payment_figures(*, channel, source, date_from, date_to, customer_id=None) -> dict:
    """Collections and refunds (dated by payment date) plus the sale-based collection gaps.
    `customer_id` narrows both to one customer's orders (Customer 360)."""
    where, params = sale_filter(
        channel=channel, source=source, date_from=date_from, date_to=date_to, alias="p"
    )
    where = where.replace("p.sale_date", "p.occurred_date")
    swhere, sparams = sale_filter(
        channel=channel, source=source, date_from=date_from, date_to=date_to
    )
    if customer_id:
        where += f" AND {CUSTOMER_PAYMENT}"
        swhere += " AND s.customer_id = %(customer_id)s"
        params["customer_id"] = sparams["customer_id"] = customer_id
    result = one(finance.payment_figures_sql(where), params)
    result.update(
        one(f"SELECT {finance.collection_gaps_sql()} FROM {FACTS} s WHERE {swhere}", sparams)
    )
    return result


def totals(*, channel, source, date_from, date_to) -> dict:
    where, params = sale_filter(
        channel=channel, source=source, date_from=date_from, date_to=date_to
    )
    figures = one(f"SELECT {figures_sql()} FROM {FACTS} s WHERE {where}", params)
    figures.update(
        payment_figures(channel=channel, source=source, date_from=date_from, date_to=date_to)
    )
    return finance.annotate(figures)


def _grouped(sql: str, params: dict) -> list[dict]:
    return [finance.annotate(row) for row in rows(sql, params)]


# --- dashboard and reports ----------------------------------------------------------------------
_SCOPE = "CASE WHEN s.source_system = 'historical_import' THEN 'historical' ELSE 'website' END"


def share(part, whole) -> str | None:
    """Percentage of `whole`, one decimal, exact decimal arithmetic (None when whole is 0)."""
    if not whole:
        return None
    return str((Decimal(part) * 100 / Decimal(whole)).quantize(Decimal("0.1"), ROUND_HALF_UP))


def status_breakdown(where: str, params: dict) -> dict:
    """Orders by status, website orders and historical ledger sales apart (never mixed).

    Website orders are grouped by unified order status and financial class, with the source
    statuses mapped to them; historical sales by their B039 financial class (the ledger has payment
    states only). Register rows and historical return entries are not purchase orders and are left
    out (C-02; the return entries are reported apart as `historical_return_entries`). `orders_share` is the share of the
    scope's orders, `value_share` of the scope's order value (None when that value is not positive)."""
    data = rows(
        f"""SELECT {_SCOPE} AS scope,
                   CASE WHEN s.source_system = 'historical_import' THEN s.financial_class ELSE s.order_status END AS status,
                   s.financial_class,
                   array_agg(DISTINCT coalesce(nullif(CASE WHEN s.source_system = 'historical_import'
                             THEN s.source_payment_status ELSE s.source_order_status END, ''), 'unknown')) AS source_statuses,
                   count(*)::int AS orders,
                   coalesce(sum(s.net_amount), 0) AS value,
                   (count(*) FILTER (WHERE s.net_amount IS NULL))::int AS without_amount,
                   (count(*) FILTER (WHERE s.is_suspected_test))::int AS suspected_test_orders,
                   CASE WHEN count(*) FILTER (WHERE s.currency IS NULL) = 0 AND count(DISTINCT s.currency) = 1
                        THEN min(s.currency) END AS currency
              FROM {FACTS} s WHERE {where} AND s.is_order
             GROUP BY 1, 2, 3 ORDER BY 1 DESC, 5 DESC, 2""",
        params,
    )
    scopes: dict = {}
    for row in data:
        row["source_statuses"] = sorted(row["source_statuses"] or [])
        scope = scopes.setdefault(
            row["scope"],
            {
                "orders": 0,
                "value": Decimal(0),
                "without_amount": 0,
                "currencies": set(),
                "rows": [],
            },
        )
        scope["orders"] += row["orders"]
        scope["value"] += row["value"] or 0
        scope["without_amount"] += row["without_amount"]
        scope["currencies"].add(row["currency"])
        scope["rows"].append(row)
    for scope in scopes.values():
        currencies = scope.pop("currencies")
        scope["currency"] = next(iter(currencies)) if len(currencies) == 1 else None
        for row in scope["rows"]:
            row["orders_share"] = share(row["orders"], scope["orders"])
            row["value_share"] = share(row["value"], scope["value"]) if scope["value"] > 0 else None
    return scopes


def buyers_sql(where: str) -> str:
    """One row per identified customer with purchases (finance: `is_purchase`, the customer
    classification of B042 §2, independent of payment evidence) among the sales matching `where`
    (alias s). Purchases are distinct sale records."""
    return f"""SELECT s.customer_id, count(DISTINCT s.sale_key)::int AS purchases,
                      sum(s.net_amount) AS value,
                      (count(*) FILTER (WHERE s.net_amount IS NULL))::int AS without_amount,
                      min(s.sale_date) AS first_purchase_date, max(s.sale_date) AS last_purchase_date,
                      array_agg(DISTINCT {SOURCE_KEY}) AS sources
                 FROM {FACTS} s WHERE {where} AND s.is_purchase GROUP BY s.customer_id"""


def directory_scope(channel: str | None, source: str = SOURCE_ALL, alias: str = "d") -> str:
    """Customers (unified.customer_directory) belonging to the selected channel or source scope:
    a channel → customers known to it; websites → known to any channel; historical → customers
    with historical sales records. Parameter `channel`."""
    if channel == HISTORICAL_SCOPE or (not channel and source == SOURCE_HISTORICAL):
        # unified.sale, not sales_history.sale: historical sales of a merged customer belong to
        # the surviving customer (B042 §5, unified.0006).
        return (
            f"EXISTS (SELECT 1 FROM unified.sale hs WHERE hs.customer_id = {alias}.customer_id"
            f" AND hs.source_system = '{finance.HISTORICAL}')"
        )
    if channel == WEBSITES_SCOPE or (not channel and source == SOURCE_CHANNELS):
        return f"cardinality({alias}.channel_codes) > 0"
    if channel == DIRECT_SCOPE:
        return f"EXISTS (SELECT 1 FROM unified.sale ns WHERE ns.customer_id = {alias}.customer_id AND ns.source_system = '{finance.NATIVE}')"
    return f"(%(channel)s::text IS NULL OR %(channel)s::text = ANY ({alias}.channel_codes))"


def customer_metrics(*, channel, date_from, date_to, source=SOURCE_ALL) -> dict:
    """CRM contacts (all-time, active, every stage) and buyers / repeat buyers (customers with
    qualifying purchases in the selected channel and period, counted once per CRM customer)."""
    where, params = sale_filter(
        channel=channel, source=source, date_from=date_from, date_to=date_to
    )
    buyers = one(
        f"""SELECT count(*)::int AS buyers,
                   (count(*) FILTER (WHERE b.purchases >= 2))::int AS repeat_buyers,
                   coalesce(sum(b.purchases), 0)::int AS qualifying_purchases
              FROM ({buyers_sql(where)}) b""",
        params,
    )
    contacts = one(
        """SELECT count(*)::int AS contacts,
                  (count(*) FILTER (WHERE d.lifecycle_stage = 'lead'))::int AS leads,
                  (count(*) FILTER (WHERE d.lifecycle_stage = 'prospect'))::int AS prospects,
                  (count(*) FILTER (WHERE d.lifecycle_stage = 'customer'))::int AS customers,
                  (count(*) FILTER (WHERE d.lifecycle_stage = 'repeat_customer'))::int AS repeat_customers
             FROM unified.customer_directory d
            WHERE d.status = 'active' AND """
        + directory_scope(channel, source),
        {"channel": channel},
    )
    return {**contacts, **buyers}


TOP_PRODUCT_REF = "coalesce(l.master_product_id::text, l.product_key, 'unlinked')"


def top_products(where: str, params: dict) -> dict:
    """Best-selling products by confirmed line value. Only sales with product lines can appear
    (historical ledger sales have none); line values exclude shipping."""
    items = rows(
        f"""SELECT {TOP_PRODUCT_REF} AS product_ref,
                   -- One row per master product (C-04): its channel listings are merged, exactly
                   -- as the drill-down merges them by product_ref. product_key is kept only when
                   -- the row has a single listing.
                   CASE WHEN count(DISTINCT l.product_key) = 1 THEN min(l.product_key) END AS product_key,
                   (array_agg(l.master_product_id) FILTER (WHERE l.master_product_id IS NOT NULL))[1]
                     AS master_product_id,
                   count(DISTINCT l.product_key)::int AS listings,
                   max(coalesce(l.title_ar, l.title_en)) AS title_ar,
                   max(l.title_en) AS title_en,
                   CASE WHEN count(DISTINCT l.channel_code) = 1 THEN min(l.channel_code) END AS channel_code,
                   coalesce(sum(l.quantity), 0)::int AS units,
                   coalesce(sum(l.line_total), 0) AS value,
                   count(DISTINCT s.sale_key)::int AS orders,
                   (count(DISTINCT s.sale_key) FILTER (WHERE s.is_suspected_test))::int AS suspected_test_orders
              FROM unified.sale_line l JOIN {FACTS} s ON s.sale_key = l.sale_key
             WHERE {where} AND s.financial_class = 'confirmed' AND l.product_key IS NOT NULL
               AND {current_line()}
             GROUP BY 1 ORDER BY value DESC NULLS LAST, 1 LIMIT 8""",
        params,
    )
    coverage = one(
        f"""SELECT (count(*) FILTER (WHERE s.financial_class = 'confirmed'))::int AS confirmed_sales,
                   (count(*) FILTER (WHERE s.financial_class = 'confirmed' AND x.has_lines))::int AS with_product_lines,
                   coalesce(sum(s.net_amount) FILTER (WHERE s.financial_class = 'confirmed' AND x.has_lines), 0)
                     AS with_product_lines_value,
                   coalesce(sum(s.shipping_amount) FILTER (WHERE s.financial_class = 'confirmed' AND x.has_lines), 0)
                     AS shipping_value,
                   (count(*) FILTER (WHERE s.financial_class = 'confirmed' AND NOT x.has_lines
                                       AND s.source_system = 'historical_import'))::int AS historical_without_lines
              FROM {FACTS} s
              CROSS JOIN LATERAL (SELECT EXISTS (
                  SELECT 1 FROM unified.sale_line l WHERE l.sale_key = s.sale_key
                     AND l.product_key IS NOT NULL AND {current_line()}) AS has_lines) x
             WHERE {where}""",
        params,
    )
    return {"items": items, "coverage": coverage}


# A quotation request still needs follow-up until the website marks it won or lost.
QUOTE_OPEN = "upper(coalesce(q.source_status, '')) NOT IN ('WON', 'LOST')"


def work_counts(channel: str | None) -> dict:
    """Work waiting for staff: open queues, cumulative (not limited by the date range)."""
    return one(
        f"""SELECT (SELECT count(*) FROM unified.quote_request q WHERE q.removed_at_source IS NULL AND NOT q.is_test
                     AND (%(channel)s::text IS NULL OR q.channel_code = %(channel)s::text))::int AS quote_requests,
                  (SELECT count(*) FROM unified.quote_request q WHERE q.removed_at_source IS NULL AND NOT q.is_test
                     AND (%(channel)s::text IS NULL OR q.channel_code = %(channel)s::text)
                     AND EXISTS (SELECT 1 FROM crm.identity_review r WHERE r.status = 'open'
                                   AND r.reason = 'suspected_test_record' AND r.reference_type = 'quote_contact'
                                   AND r.source_system = q.channel_code AND r.external_id = q.source_pk))::int
                    AS quote_requests_suspected_test,
                  (SELECT count(*) FROM unified.quote_request q WHERE q.removed_at_source IS NULL AND NOT q.is_test
                     AND (%(channel)s::text IS NULL OR q.channel_code = %(channel)s::text)
                     AND {QUOTE_OPEN})::int AS quote_requests_open,
                  (SELECT count(*) FROM crm.identity_review r WHERE r.status = 'open'
                     AND (%(channel)s::text IS NULL OR r.source_system = %(channel)s::text))::int AS identity_reviews,
                  (SELECT count(*) FROM crm.identity_review r WHERE r.status = 'open' AND r.reference_type = 'quote_contact'
                     AND (%(channel)s::text IS NULL OR r.source_system = %(channel)s::text))::int
                    AS identity_reviews_quote_contacts,
                  (SELECT count(*) FROM crm.identity_review r WHERE r.status = 'open' AND r.reason = 'suspected_test_record'
                     AND (%(channel)s::text IS NULL OR r.source_system = %(channel)s::text))::int
                    AS identity_reviews_suspected_test,
                  (SELECT count(DISTINCT l.master_product_id) FROM crm.channel_product_link l
                    WHERE l.link_status = 'suggested'
                      AND (%(channel)s::text IS NULL OR l.channel_code = %(channel)s::text))::int AS product_suggestions,
                  (SELECT count(*) FROM crm.channel_product_link l
                    WHERE l.link_status = 'suggested'
                      AND (%(channel)s::text IS NULL OR l.channel_code = %(channel)s::text))::int
                    AS product_suggestion_links""",
        {"channel": channel},
    )


def dashboard(
    *,
    channel: str | None,
    date_from: date | None,
    date_to: date | None,
    source: str = SOURCE_ALL,
) -> dict:
    where, params = sale_filter(
        channel=channel, source=source, date_from=date_from, date_to=date_to
    )
    figures = totals(channel=channel, source=source, date_from=date_from, date_to=date_to)
    by_source = _grouped(
        f"""SELECT {SOURCE_KEY} AS source, {figures_sql()}
              FROM {FACTS} s WHERE {where} GROUP BY 1 ORDER BY 1""",
        params,
    )
    monthly = rows(
        f"""SELECT to_char(date_trunc('month', s.sale_date), 'YYYY-MM') AS month,
                   {SOURCE_KEY} AS source,
                   coalesce(sum(s.net_amount), 0) AS order_value,
                   coalesce(sum(s.net_amount) FILTER (WHERE s.financial_class = 'confirmed'), 0) AS confirmed_sales_value,
                   (count(*) FILTER (WHERE s.financial_class = 'confirmed'))::int AS confirmed_sales,
                   coalesce(sum(s.receivable_amount) FILTER (WHERE s.financial_class = 'confirmed'), 0) AS receivables_value,
                   count(*)::int AS orders
              FROM {FACTS} s WHERE {where} AND s.sale_date IS NOT NULL AND s.is_order
             GROUP BY 1, 2 ORDER BY 1, 2""",
        params,
    )
    undated = one(
        f"""SELECT (count(*) FILTER (WHERE s.financial_class = 'confirmed'))::int AS confirmed_sales,
                   coalesce(sum(s.net_amount) FILTER (WHERE s.financial_class = 'confirmed'), 0) AS confirmed_sales_value
              FROM {FACTS} s WHERE {where} AND s.sale_date IS NULL AND s.is_order""",
        params,
    )
    products = top_products(where, params)
    return {
        "totals": figures,
        "by_source": by_source,
        "status_breakdown": status_breakdown(where, params),
        "monthly": monthly,
        "monthly_undated": undated,
        "undated": undated_records(
            channel=channel, source=source, date_from=date_from, date_to=date_to
        ),
        "top_products": products["items"],
        "product_coverage": products["coverage"],
        "customers": customer_metrics(
            channel=channel, source=source, date_from=date_from, date_to=date_to
        ),
        "source": HISTORICAL_SCOPE if channel == HISTORICAL_SCOPE else source,
        "work": work_counts(channel),
        "suspected_related_customers": len(suspected_related_customers(channel)),
        "data_sources": data_sources(),
    }


def data_sources() -> list[dict]:
    """Per channel: when the CRM copy was last refreshed and whether automatic updates run.

    The number of changes waiting at the source is not known here: it is read from the channel
    database only during an update cycle, and ordinary requests never query a channel database.
    It is reported as unknown (`pending_changes` None), never as zero."""
    data = rows(
        """SELECT c.channel_code AS code, c.name_ar, c.name_en,
                  s.snapshot_completed_at AS copied_at,
                  greatest(s.last_success_at, s.snapshot_completed_at) AS updated_at,
                  (s.enabled AND s.state = 'live') AS live_updates,
                  coalesce(s.enabled, false) AS automatic_updates_enabled,
                  (coalesce(s.consecutive_failures, 0) > 0) AS last_update_failed,
                  (SELECT count(*) FROM sync.conflict k WHERE k.source_id = c.channel_code AND k.status = 'open')::int
                    AS open_conflicts
             FROM unified.channel c LEFT JOIN sync.source s ON s.code = c.channel_code
            ORDER BY c.sort_order"""
    )
    for row in data:
        row["pending_changes"] = None
    return data


def suspected_related_customers(channel: str | None) -> dict:
    """Active CRM customers sharing a phone number or e-mail address with a record held under an
    open suspected-test review (customer id → review ids). Review evidence only: nothing is
    linked, merged or classified (owner decision 2026-12-16: such customers join the review)."""
    from apps.channel_sync import identity

    related: dict = {}
    for review in rows(
        """SELECT r.id, r.source_system, r.reference_type, r.external_id FROM crm.identity_review r
            WHERE r.status = 'open' AND r.reason = 'suspected_test_record'
              AND (%(channel)s::text IS NULL OR r.source_system = %(channel)s::text)
            ORDER BY r.created_at, r.id""",
        {"channel": channel},
    ):
        found = identity.find_identity(
            review["source_system"], review["reference_type"], review["external_id"]
        )
        if found is None:
            continue
        for customer_id in identity.contact_owners(found):
            related.setdefault(str(customer_id), []).append(str(review["id"]))
    return related


# Payment method of a sale as the report groups it (lower case; `unknown` when not recorded).
PAYMENT_METHOD_KEY = "coalesce(nullif(lower(s.payment_method), ''), 'unknown')"

# A sale with a line of one channel product (alias s; parameter `product_key`).
PRODUCT_LINE = f"""EXISTS (SELECT 1 FROM unified.sale_line pl WHERE pl.sale_key = s.sale_key
                  AND pl.product_key = %(product_key)s AND {current_line("pl", "s")})"""


def sales_report(*, channel, source, date_from, date_to, group: str) -> dict:
    where, params = sale_filter(
        channel=channel, source=source, date_from=date_from, date_to=date_to
    )
    trunc = {"day": "day", "week": "week", "month": "month", "year": "year"}.get(group, "month")
    fmt = {"day": "YYYY-MM-DD", "week": 'IYYY-"W"IW', "month": "YYYY-MM", "year": "YYYY"}[trunc]
    series = _grouped(
        f"""SELECT to_char(date_trunc('{trunc}', s.sale_date), '{fmt}') AS period, {figures_sql()}
              FROM {FACTS} s WHERE {where} AND s.sale_date IS NOT NULL GROUP BY 1 ORDER BY 1""",
        params,
    )
    by_status = rows(
        f"""SELECT s.financial_class, s.order_status, s.payment_status, count(*)::int AS orders,
                   coalesce(sum(s.net_amount), 0) AS order_value,
                   (count(*) FILTER (WHERE s.net_amount IS NULL))::int AS without_amount
              FROM {FACTS} s WHERE {where} GROUP BY 1, 2, 3 ORDER BY 4 DESC, 1, 2, 3""",
        params,
    )
    by_source = _grouped(
        f"SELECT {SOURCE_KEY} AS source, {figures_sql()} FROM {FACTS} s WHERE {where} GROUP BY 1 ORDER BY 1",
        params,
    )
    by_payment_method = rows(
        f"""SELECT {PAYMENT_METHOD_KEY} AS payment_method, count(*)::int AS orders,
                   coalesce(sum(s.net_amount), 0) AS order_value
              FROM {FACTS} s WHERE {where} AND s.is_order GROUP BY 1 ORDER BY 3 DESC""",
        params,
    )
    figures = totals(channel=channel, source=source, date_from=date_from, date_to=date_to)
    # Confirmed test records the same filters would otherwise include (F-07).
    test_where, test_params = sale_filter(
        channel=channel, source=source, date_from=date_from, date_to=date_to, include_test=True
    )
    excluded_tests = one(
        f"SELECT count(*)::int AS n FROM unified.sale s WHERE {test_where} AND s.is_test",
        test_params,
    )["n"]
    return {
        "totals": figures,
        "series": series,
        "by_status": by_status,
        "by_source": by_source,
        "by_payment_method": by_payment_method,
        "excluded_test_records": excluded_tests,
        "undated": undated_records(
            channel=channel, source=source, date_from=date_from, date_to=date_to
        ),
    }


def undated_records(*, channel, source, date_from, date_to) -> dict:
    """Records without a sale date in the scope (F-06). Dates are never invented: under a date
    range these records cannot be placed in it and are excluded, so the count is reported with
    `excluded_by_date_range` and the records can be listed (`sales(undated=True)`) for manual date
    completion through the historical correction capability."""
    where, params = sale_filter(channel=channel, source=source)
    data = one(
        f"""SELECT count(*)::int AS records,
                   (count(*) FILTER (WHERE s.is_order))::int AS orders,
                   (count(*) FILTER (WHERE s.is_register_record))::int AS register_records,
                   (count(*) FILTER (WHERE s.is_historical_return_entry))::int AS historical_return_entries,
                   (count(*) FILTER (WHERE s.financial_class = 'confirmed'))::int AS confirmed_sales,
                   (count(*) FILTER (WHERE s.source_system = 'historical_import'))::int AS historical_records
              FROM {FACTS} s WHERE {where} AND s.sale_date IS NULL""",
        params,
    )
    data["excluded_by_date_range"] = bool(date_from or date_to) and data["records"] > 0
    return data


# --- sales, payments --------------------------------------------------------------------------
SALE_SORTS = {
    "date": "s.sale_at",
    "sale_date": "s.sale_date",
    "amount": "s.net_amount",
    "reference": "s.source_reference",
}


def sales(
    *,
    channel,
    source,
    date_from,
    date_to,
    order_status=None,
    payment_status=None,
    financial_class=None,
    q=None,
    customer_id=None,
    include_test=False,
    financial_classes=None,
    orders_only=False,
    undated=False,
    receivable=None,
    collection=None,
    suspected_test=None,
    qualifying_only=False,
    product_ref=None,
    product_key=None,
    identified=None,
    payment_method=None,
    source_review=False,
    sort=None,
    page=1,
    page_size=25,
) -> dict:
    """Sales and orders, with the summary computed over every matching record (not the page).

    Drill-down filters (dashboard): `financial_classes` (several classes), `orders_only` (purchase
    orders: no register rows, no historical return entries; C-02), `undated` (records without a
    sale date, F-06; combine it with no date range), `receivable` (`due`: amount due > 0; `due_or_unverified`: also confirmed sales
    whose amount due cannot be verified), `collection` (`completed_collected`: confirmed sales with
    money recorded as collected; `refund_review`: returned orders with money recorded as collected
    and no refund record), `suspected_test` (True/False), `qualifying_only`
    (qualifying purchases) and `product_ref` (confirmed sales with a line of that product, using
    the top-products key). Product 360 and reports: `product_key` (orders with a line of that
    channel product, any financial class), `identified` (True: linked to a CRM customer; False:
    purchaser not identified) and `payment_method` (the report's method key, `unknown` for none).
    `source_review`: website orders flagged for review because records were removed at the source
    while the order still exists (source_review_sql)."""
    where, params = sale_filter(
        channel=channel,
        source=source,
        date_from=date_from,
        date_to=date_to,
        include_test=include_test,
    )
    if financial_classes:
        where += " AND s.financial_class = ANY (%(financial_classes)s)"
        params["financial_classes"] = list(financial_classes)
    if orders_only:
        where += " AND s.is_order"
    if undated:
        where += " AND s.sale_date IS NULL"
    if receivable == "due":
        where += " AND s.financial_class = 'confirmed' AND s.receivable_amount > 0"
    elif receivable == "due_or_unverified":
        where += " AND s.financial_class = 'confirmed' AND (s.receivable_amount > 0 OR s.receivable_amount IS NULL)"
    if collection == "completed_collected":
        where += " AND s.financial_class = 'confirmed' AND s.collected_amount > 0"
    elif collection == "refund_review":
        where += " AND s.financial_class = 'returned' AND s.collected_amount > 0 AND NOT s.has_refund_record"
    # Staff cash verification drill-downs (D-A): each matches its figure in finance._FIGURES.
    elif collection == "staff_verified":
        where += " AND s.financial_class = 'confirmed' AND s.collection_basis = 'staff_verified'"
    elif collection == "partially_verified":
        where += (
            " AND s.financial_class = 'confirmed' AND s.verification_status = 'partially_verified'"
        )
    elif collection == "staff_verified_orders":
        where += " AND s.staff_verified_amount > 0"
    elif collection == "verified_not_recorded":
        where += " AND s.verified_not_recorded_amount > 0"
    if suspected_test is not None:
        where += " AND s.is_suspected_test = %(suspected_test)s"
        params["suspected_test"] = bool(suspected_test)
    if qualifying_only:
        where += " AND s.is_qualifying_purchase"
    if product_ref:
        where += f""" AND s.financial_class = 'confirmed' AND EXISTS (
            SELECT 1 FROM unified.sale_line l WHERE l.sale_key = s.sale_key AND l.product_key IS NOT NULL
               AND {current_line()} AND {TOP_PRODUCT_REF} = %(product_ref)s)"""
        params["product_ref"] = product_ref
    if product_key:
        where += f" AND {PRODUCT_LINE}"
        params["product_key"] = product_key
    if identified is not None:
        where += " AND s.customer_id IS NOT NULL" if identified else " AND s.customer_id IS NULL"
    if payment_method:
        where += f" AND {PAYMENT_METHOD_KEY} = %(payment_method)s"
        params["payment_method"] = payment_method
    if source_review:
        where += f" AND {source_review_sql()} IS NOT NULL"
    if order_status:
        where += " AND s.order_status = %(order_status)s"
        params["order_status"] = order_status
    if payment_status:
        where += " AND s.payment_status = %(payment_status)s"
        params["payment_status"] = payment_status
    if financial_class:
        where += " AND s.financial_class = %(financial_class)s"
        params["financial_class"] = financial_class
    if customer_id:
        where += " AND s.customer_id = %(customer_id)s"
        params["customer_id"] = customer_id
    like = _like(q)
    if like:
        where += " AND (s.source_reference ILIKE %(like)s OR c.full_name ILIKE %(like)s OR c.organization_name ILIKE %(like)s)"
        params["like"] = like
    order = _sort(sort, SALE_SORTS, "-date")
    base = f"""FROM {FACTS} s LEFT JOIN crm.customer c ON c.id = s.customer_id WHERE {where}"""
    result = paged(
        f"""SELECT s.sale_key, s.channel_code, s.source_system, s.source_reference, s.customer_id,
                   coalesce(nullif(c.full_name, ''), nullif(c.organization_name, '')) AS customer_name,
                   s.sale_at, s.sale_date, s.currency, s.net_amount, s.order_status, s.source_order_status,
                   s.payment_status, s.source_payment_status, s.is_confirmed_sale, s.confirmation_decided,
                   s.financial_class, s.collected_amount, s.receivable_amount, s.is_register_record,
                   s.is_historical_return_entry, s.is_order, s.is_historical_recognition,
                   s.verified_collected_amount, s.collection_basis, s.has_refund_record,
                   s.staff_verified_amount, s.verification_status, s.unverified_amount,
                   s.verified_not_recorded_amount,
                   s.is_suspected_test, s.is_qualifying_purchase, s.payment_method, s.is_test,
                   s.shipping_amount, s.removed_at_source, {source_review_sql()} AS source_review,
                   count(*) OVER () AS _total
              {base} ORDER BY {order}, s.sale_key""",
        params,
        page,
        page_size,
    )
    result["summary"] = finance.annotate(one(f"SELECT {figures_sql()} {base}", params))
    return result


# Per-sale money columns hidden from roles without the sales permission (D13).
SALE_AMOUNT_FIELDS = (
    "net_amount",
    "collected_amount",
    "verified_collected_amount",
    "gateway_verified_amount",
    "staff_verified_amount",
    "verification_target",
    "unverified_amount",
    "verified_not_recorded_amount",
    "receivable_amount",
    "shipping_amount",
)

# Figure keys that are money or derived from money (hidden without the sales permission, D13).
_DERIVED_MONEY_KEYS = ("collection_rate",)


def is_money_key(key: str) -> bool:
    return key.endswith("_value") or key in _DERIVED_MONEY_KEYS


def hide_amounts(summary: dict) -> dict:
    """Remove money figures (`*_value` and ratios of money) from a summary, in place; record
    counts and the incomplete reasons that do not reveal amounts stay."""
    for key in list(summary):
        if is_money_key(key):
            summary.pop(key)
    summary["incomplete"] = finance.without_values(summary.get("incomplete"))
    return summary


def sale_detail(sale_key: str, *, with_contact: bool) -> dict:
    sale = one(
        f"""SELECT s.*, coalesce(nullif(c.full_name, ''), nullif(c.organization_name, '')) AS customer_name,
                   {source_review_sql()} AS source_review
              FROM {FACTS} s LEFT JOIN crm.customer c ON c.id = s.customer_id WHERE s.sale_key = %(k)s""",
        {"k": sale_key},
    )
    if sale is None:
        raise NotFound(code="sale_not_found")
    # Every recorded line is listed (history); `counts_in_product_sales` is false for a line
    # removed at the website while the order still exists (current_line).
    lines = rows(
        f"""SELECT l.*, m.url AS image_url, {current_line()} AS counts_in_product_sales
              FROM unified.sale_line l JOIN unified.sale s ON s.sale_key = l.sale_key
             LEFT JOIN LATERAL (SELECT pm.url FROM unified.product_media pm
                                 WHERE pm.product_key = l.product_key AND pm.media_kind = 'image_2d'
                                   AND pm.url IS NOT NULL AND pm.removed_at_source IS NULL
                                 ORDER BY (pm.media_role = 'primary') DESC, pm.position NULLS LAST LIMIT 1) m ON true
            WHERE l.sale_key = %(k)s ORDER BY l.line_key""",
        {"k": sale_key},
    )
    payments = rows(
        f"""SELECT {finance.payment_row_columns()}, p.collected, p.refund_confirmed, p.reference,
                   p.is_test, p.removed_at_source
              FROM {finance.payment_facts_sql()} p WHERE p.sale_key = %(k)s
             ORDER BY p.occurred_at NULLS LAST, p.payment_key""",
        {"k": sale_key},
    )
    events = rows(
        "SELECT event_kind, value_before, value_after, actor_role, occurred_at FROM unified.sale_event WHERE sale_key = %(k)s ORDER BY occurred_at",
        {"k": sale_key},
    )
    contact = None
    if with_contact:
        contact = one("SELECT * FROM unified.sale_contact WHERE sale_key = %(k)s", {"k": sale_key})
    return {
        "sale": sale,
        "lines": lines,
        "payments": payments,
        "events": events,
        "contact": contact,
        "identity_review": sale_identity_review(sale),
        "financial": financial_actions.financial_summary(
            sale, payments, collection_verification.records_of(sale_key)
        ),
        "history": historical_record(sale),
    }


def historical_record(sale: dict) -> dict | None:
    """A historical sale's correctable values as stored, the value of each corrected field as
    imported, and its correction history (owner decision 2026-12-18, section 7). None for website
    orders: they are corrected at their website, never in the CRM."""
    if sale.get("source_system") != finance.HISTORICAL:
        return None
    from apps.sales_history import corrections
    from apps.sales_history import vocabulary as hv

    values = one(
        f"""SELECT {", ".join("h." + f for f in hv.CORRECTABLE_FIELDS)}, h.source_layout,
                   h.date_as_recorded, h.date_interpretation, h.source_page_reference
              FROM sales_history.sale h WHERE h.id = %(id)s""",
        {"id": sale["source_pk"]},
    )
    if values is None:
        return None
    ready = corrections.available()
    return {
        "corrections_available": ready,
        "values": {f: corrections.as_text(values[f]) for f in hv.CORRECTABLE_FIELDS},
        "source_layout": values["source_layout"],
        "date_as_recorded": values["date_as_recorded"],
        "date_interpretation": values["date_interpretation"],
        "source_page_reference": values["source_page_reference"],
        "original_values": corrections.original_values(sale["source_pk"]) if ready else {},
        "corrections": corrections.history(sale["source_pk"]) if ready else [],
        "options": {
            "payment_status": list(hv.PAYMENT_STATUSES),
            "payment_method_code": list(hv.PAYMENT_METHOD_CODES),
        },
    }


def sale_identity_review(sale: dict) -> dict | None:
    """The latest identity review of the identity behind a website order: the order contact for
    guest orders and Kent WNL, the customer account for Kent Fine Touch account orders."""
    system = sale.get("source_system")
    if system == cv.SOURCE_SHOPIFY:  # B049: order contact, or the order's Shopify customer
        order_pk = sale["sale_key"].split(":", 1)[1]
        return one(
            """SELECT r.id, r.reason, r.status, r.reference_type, r.customer_id, r.created_at, r.resolved_at
                 FROM crm.identity_review r
                WHERE r.source_system = 'shopify'
                  AND ((r.reference_type = 'order_contact' AND r.external_id = %(pk)s)
                    OR (r.reference_type = 'customer_account' AND r.external_id = (
                          SELECT o.customer_key FROM src_shopify."order" o WHERE o.key = %(pk)s)))
                ORDER BY (r.status = 'open') DESC, r.created_at DESC LIMIT 1""",
            {"pk": order_pk},
        )
    if system not in (cv.SOURCE_KENT_FINE_TOUCH, cv.SOURCE_KENT_WNL):
        return None
    order_pk = sale["sale_key"].split(":", 1)[1]
    return one(
        """SELECT r.id, r.reason, r.status, r.reference_type, r.customer_id, r.created_at, r.resolved_at
             FROM crm.identity_review r
            WHERE r.source_system = %(sys)s
              AND ((r.reference_type = 'order_contact' AND r.external_id = %(pk)s)
                OR (%(sys)s = 'kent_fine_touch' AND r.reference_type = 'customer_account' AND r.external_id = (
                      SELECT o.customer_id::text FROM src_kent_fine_touch."order" o WHERE o.id::text = %(pk)s)))
            ORDER BY (r.status = 'open') DESC, r.created_at DESC LIMIT 1""",
        {"sys": system, "pk": order_pk},
    )


PAYMENT_BASES = ("collected", "refund_confirmed", "net", "to_verify")


def payments(
    *,
    channel,
    source,
    date_from,
    date_to,
    kind=None,
    status=None,
    basis=None,
    customer_id=None,
    page=1,
    page_size=25,
) -> dict:
    """Payment records (dated by payment date). `basis` lists exactly the records behind a figure:
    `collected` (gross collections), `refund_confirmed` (confirmed refunds), `net` (both) or
    `to_verify` (website money recorded as received without verification evidence; a Kent WNL
    order marked paid without a verified confirmation has no paid amount and adds nothing).
    `list_totals` adds up every matching record (refunds negative), not only the page;
    `customer_id` lists one customer's records and narrows the summary to them (Customer 360)."""
    where, params = sale_filter(
        channel=channel, source=source, date_from=date_from, date_to=date_to, alias="p"
    )
    where = where.replace("p.sale_date", "p.occurred_date")
    if kind:
        where += " AND p.kind = %(kind)s"
        params["kind"] = kind
    if status:
        where += " AND p.payment_status = %(status)s"
        params["status"] = status
    if basis == "collected":
        where += " AND p.collected"
    elif basis == "refund_confirmed":
        where += " AND p.refund_confirmed"
    elif basis == "net":
        where += " AND (p.collected OR p.refund_confirmed)"
    elif basis == "to_verify":
        where += " AND p.needs_verification"
    if customer_id:
        where += f" AND {CUSTOMER_PAYMENT}"
        params["customer_id"] = customer_id
    facts = finance.payment_facts_sql()
    derived = finance.DERIVED_PAYMENT
    # The amount of an order-derived row is the amount due, not money received: it never adds to a
    # list of recorded-but-unverified payments.
    amount_expr = (
        f"CASE WHEN {derived} THEN NULL ELSE p.amount END" if basis == "to_verify" else "p.amount"
    )
    result = paged(
        f"""SELECT {finance.payment_row_columns()}, p.collected, p.refund_confirmed,
                   s.source_reference AS sale_reference, count(*) OVER () AS _total
              FROM {facts} p LEFT JOIN unified.sale s ON s.sale_key = p.sale_key
             WHERE {where} ORDER BY p.occurred_at DESC NULLS LAST, p.payment_key""",
        params,
        page,
        page_size,
    )
    # CORE-05: totals per currency; records without a currency are counted apart. `amount` is the
    # single total only when every record has the same known currency (otherwise null).
    signed = f"CASE WHEN p.kind = 'refund' THEN -abs({amount_expr}) ELSE {amount_expr} END"
    by_currency = rows(
        f"""SELECT p.currency, count(*)::int AS records,
                   coalesce(sum({signed}), 0) AS amount,
                   (count(*) FILTER (WHERE ({amount_expr}) IS NULL))::int AS without_amount
              FROM {facts} p WHERE {where}
             GROUP BY p.currency ORDER BY p.currency NULLS LAST""",
        params,
    )
    known = [row for row in by_currency if row["currency"]]
    unknown = sum(row["records"] for row in by_currency if not row["currency"])
    single = known[0] if len(known) == 1 and unknown == 0 else None
    result["list_totals"] = {
        "records": sum(row["records"] for row in by_currency),
        "amount": single["amount"] if single else (0 if not by_currency else None),
        "currency": single["currency"] if single else None,
        "without_amount": sum(row["without_amount"] for row in by_currency),
        "without_currency": unknown,
        "by_currency": known,
    }
    result["summary"] = finance.annotate(
        payment_figures(
            channel=channel,
            source=source,
            date_from=date_from,
            date_to=date_to,
            customer_id=customer_id,
        )
    )
    return result


def payment_detail(payment_key: str) -> dict:
    """One payment record with its order (status, money recorded and still due) and the other
    payment records of that order. Same facts as the payment lists and figures, so evidence
    (`verification`), `collected` and `refund_confirmed` mean the same everywhere."""
    facts = finance.payment_facts_sql()
    payment = one(
        f"""SELECT {finance.payment_row_columns()}, p.collected, p.refund_confirmed, p.reference,
                   p.is_test, p.removed_at_source
              FROM {facts} p WHERE p.payment_key = %(k)s""",
        {"k": payment_key},
    )
    if payment is None:
        raise NotFound(code="payment_not_found")
    sale = one(
        f"""SELECT s.sale_key, s.source_reference, s.channel_code, s.source_system, s.customer_id,
                   coalesce(nullif(c.full_name, ''), nullif(c.organization_name, '')) AS customer_name,
                   s.sale_date, s.currency, s.net_amount, s.order_status, s.payment_status, s.payment_method,
                   s.financial_class, s.collected_amount, s.verified_collected_amount, s.receivable_amount,
                   s.collection_basis, s.has_refund_record, s.is_suspected_test, s.is_test
              FROM {FACTS} s LEFT JOIN crm.customer c ON c.id = s.customer_id WHERE s.sale_key = %(k)s""",
        {"k": payment["sale_key"]},
    )
    related = rows(
        f"""SELECT {finance.payment_row_columns()}, p.collected, p.refund_confirmed
              FROM {facts} p WHERE p.sale_key = %(s)s AND p.payment_key <> %(k)s
             ORDER BY p.occurred_at NULLS LAST, p.payment_key""",
        {"s": payment["sale_key"], "k": payment_key},
    )
    return {"payment": payment, "sale": sale, "related_payments": related}


def buyers(
    *,
    channel,
    date_from,
    date_to,
    min_purchases=1,
    product_key=None,
    page=1,
    page_size=25,
    with_sales=False,
    source=SOURCE_ALL,
) -> dict:
    """Customers with qualifying purchases in the channel and period (dashboard Buyers and Repeat
    buyers): one row per CRM customer with its purchase count; the summary covers every buyer.
    `product_key` (Product 360): only purchases with a line of that channel product."""
    where, params = sale_filter(
        channel=channel, source=source, date_from=date_from, date_to=date_to
    )
    if product_key:
        where += f" AND {PRODUCT_LINE}"
        params["product_key"] = product_key
    params["min_purchases"] = max(1, int(min_purchases or 1))
    base = f"({buyers_sql(where)}) b"
    result = paged(
        f"""SELECT b.customer_id, coalesce(nullif(c.full_name, ''), nullif(c.organization_name, '')) AS display_name,
                   c.lifecycle_stage, c.status, b.purchases, b.value, b.without_amount,
                   b.first_purchase_date, b.last_purchase_date, b.sources, count(*) OVER () AS _total
              FROM {base} JOIN crm.customer c ON c.id = b.customer_id
             WHERE b.purchases >= %(min_purchases)s
             ORDER BY b.purchases DESC, b.value DESC NULLS LAST, b.customer_id""",
        params,
        page,
        page_size,
    )
    result["summary"] = one(
        f"""SELECT (count(*) FILTER (WHERE b.purchases >= %(min_purchases)s))::int AS customers,
                   coalesce(sum(b.purchases) FILTER (WHERE b.purchases >= %(min_purchases)s), 0)::int AS purchases,
                   coalesce(sum(b.value) FILTER (WHERE b.purchases >= %(min_purchases)s), 0) AS value,
                   count(*)::int AS buyers, (count(*) FILTER (WHERE b.purchases >= 2))::int AS repeat_buyers
              FROM {base}""",
        params,
    )
    if not with_sales:
        result["summary"]["value"] = None
        for row in result["results"]:
            row["value"] = None
    return result


def product_sales(
    *,
    channel,
    date_from,
    date_to,
    product_ref=None,
    product_key=None,
    page=1,
    page_size=25,
    source=SOURCE_ALL,
) -> dict:
    """The confirmed sale lines behind one top-products entry (same key and rules: confirmed sales,
    product lines only, line values without shipping). `product_key` instead lists the lines of
    one channel product (Product 360 units, value and completed orders)."""
    where, params = sale_filter(
        channel=channel, source=source, date_from=date_from, date_to=date_to
    )
    if product_key:
        match = "l.product_key = %(product_key)s"
        params["product_key"] = product_key
    else:
        match = f"{TOP_PRODUCT_REF} = %(product_ref)s"
        params["product_ref"] = product_ref
    base = f"""FROM unified.sale_line l JOIN {FACTS} s ON s.sale_key = l.sale_key
              WHERE {where} AND s.financial_class = 'confirmed' AND l.product_key IS NOT NULL
                AND {current_line()} AND {match}"""
    result = paged(
        f"""SELECT l.line_key, l.product_key, l.title_ar, l.title_en, l.sku, l.quantity, l.unit_price, l.line_total,
                   s.sale_key, s.source_reference, s.channel_code, s.sale_date, s.currency, s.order_status,
                   s.payment_status, s.is_suspected_test, s.net_amount, s.shipping_amount, count(*) OVER () AS _total
              {base} ORDER BY s.sale_date DESC NULLS LAST, l.line_key""",
        params,
        page,
        page_size,
    )
    result["summary"] = one(
        f"""SELECT count(*)::int AS lines, count(DISTINCT s.sale_key)::int AS orders,
                   coalesce(sum(l.quantity), 0)::int AS units, coalesce(sum(l.line_total), 0) AS value,
                   (count(DISTINCT s.sale_key) FILTER (WHERE s.is_suspected_test))::int AS suspected_test_orders,
                   CASE WHEN count(*) FILTER (WHERE s.currency IS NULL) = 0 AND count(DISTINCT s.currency) = 1
                        THEN min(s.currency) END AS currency
              {base}""",
        params,
    )
    return result


# --- customers ----------------------------------------------------------------------------------
CUSTOMER_SORTS = {
    "name": "d.display_name",
    "created": "d.created_at",
    "sales_value": "fs.confirmed_sales_value",
    # The list shows the last sale under the financial rules and the selected scope (F-07).
    "last_sale": "fs.last_sale_date",
}
# Sorts that reveal sales information: only with business.view_sales (S-01).
CUSTOMER_SALES_SORTS = frozenset({"sales_value", "last_sale"})


def _account_scope(channel) -> str:
    """Accounts considered for the selected channel: that website's accounts when one website is
    selected (none for a website without accounts), otherwise every website's accounts."""
    if channel and channel not in (HISTORICAL_SCOPE, WEBSITES_SCOPE):
        return "a.channel_code = %(channel)s::text"
    return "true"


def customers(
    *,
    channel,
    q=None,
    stage=None,
    status=cv.ACTIVE,
    sort=None,
    page=1,
    page_size=25,
    with_sales=False,
    source=SOURCE_ALL,
    account_status=None,
) -> dict:
    """Customer directory. The sales columns and the sales sorts follow the selected channel and
    source scope (C-03) and are only available with sales access: without it the sales sorts are
    ignored, so a ranking by spend cannot be inferred from the order of the list (S-01, D13).

    `account_status` (retention policy 2026-12-18): customers with at least one linked website
    account in that status (`active`, `disabled`, `deleted`, `unknown`), or with no linked
    account (`none`), within the selected channel. A customer with several accounts matches each
    of their statuses; every row lists its accounts one by one (`website_accounts`)."""
    params: dict = {"channel": channel, "status": status or cv.ACTIVE}
    where = "d.status = %(status)s AND " + directory_scope(channel, source)
    if stage:
        where += " AND d.lifecycle_stage = %(stage)s"
        params["stage"] = stage
    accounts_sql = channel_accounts.ACCOUNT_ROWS_SQL
    account_scope = _account_scope(channel)
    if account_status == channel_accounts.ACCOUNT_NONE:
        where += f""" AND NOT EXISTS (SELECT 1 FROM ({accounts_sql}) a
                                  WHERE a.customer_id = d.customer_id AND {account_scope})"""
    elif account_status:
        where += f""" AND EXISTS (SELECT 1 FROM ({accounts_sql}) a
                              WHERE a.customer_id = d.customer_id AND {account_scope}
                                AND a.account_status = %(account_status)s)"""
        params["account_status"] = account_status
    like, digits = _like(fold_arabic(q)), _phone_digits(q)
    if like:
        where += f""" AND ({fold_sql("d.display_name")} LIKE %(like)s OR EXISTS (
                        SELECT 1 FROM crm.contact_point cp WHERE cp.customer_id = d.customer_id AND cp.status = 'active'
                           AND (cp.value ILIKE %(like)s OR (%(digits)s::text IS NOT NULL
                                AND regexp_replace(cp.value, '\\D', '', 'g') LIKE '%%' || %(digits)s::text || '%%'))))"""
        params.update(like=like, digits=digits.lstrip("0") if digits else None)
    allowed_sorts = (
        CUSTOMER_SORTS
        if with_sales
        else {k: v for k, v in CUSTOMER_SORTS.items() if k not in CUSTOMER_SALES_SORTS}
    )
    order = _sort(sort, allowed_sorts, "-created")
    sales_cols = (
        """coalesce(fs.sales, 0) AS sales, coalesce(fs.historical_sales, 0) AS historical_sales,
           coalesce(fs.register_records, 0) AS register_records,
           CASE WHEN coalesce(fs.confirmed_sales, 0) = 0 THEN 0 ELSE fs.confirmed_sales_value END
             AS confirmed_sales_value,
           coalesce(fs.confirmed_without_amount, 0) AS confirmed_without_amount, fs.last_sale_date,"""
        if with_sales
        else ""
    )
    scope_where, scope_params = sale_filter(channel=channel, source=source, alias="f")
    params.update(scope_params)
    # Sales per customer under the financial rules (finance.py): register rows are not sales and
    # only confirmed sales count toward the value (unified.customer_directory predates B039/Option A).
    per_customer = f"""LEFT JOIN (
        SELECT f.customer_id,
               (count(*) FILTER (WHERE f.is_order))::int AS sales,
               (count(*) FILTER (WHERE f.is_order AND f.source_system = 'historical_import'))::int AS historical_sales,
               (count(*) FILTER (WHERE f.is_register_record))::int AS register_records,
               (count(*) FILTER (WHERE f.financial_class = 'confirmed'))::int AS confirmed_sales,
               (count(*) FILTER (WHERE f.financial_class = 'confirmed' AND f.net_amount IS NULL))::int
                 AS confirmed_without_amount,
               sum(f.net_amount) FILTER (WHERE f.financial_class = 'confirmed') AS confirmed_sales_value,
               max(f.sale_date) FILTER (WHERE f.is_order) AS last_sale_date
          FROM {FACTS} f
         WHERE f.customer_id IS NOT NULL AND {scope_where}
         GROUP BY f.customer_id) fs ON fs.customer_id = d.customer_id"""
    return paged(
        f"""SELECT d.customer_id, d.customer_type, d.display_name, d.status, d.lifecycle_stage, d.source_system,
                   d.primary_phone, d.channel_codes, {sales_cols}
                   (SELECT coalesce(jsonb_agg(jsonb_build_object('channel', a.channel_code, 'status', a.account_status)
                                              ORDER BY a.channel_code, a.linked_at, a.link_id), '[]'::jsonb)
                      FROM ({accounts_sql}) a WHERE a.customer_id = d.customer_id) AS website_accounts,
                   d.created_at, count(*) OVER () AS _total
              FROM unified.customer_directory d {per_customer}
             WHERE {where} ORDER BY {order}, d.customer_id""",
        params,
        page,
        page_size,
    )


def customer_profile(
    customer_id: UUID,
    *,
    with_sales: bool,
    with_review: bool = False,
    channel: str | None = None,
    source: str = SOURCE_ALL,
) -> dict:
    """Customer 360 header, contacts and summary. The summary uses the dashboard rules (test
    records excluded) for the selected channel, or every channel and historical sales when none
    is selected; with sales access it adds the customer's collections and refunds."""
    customer = one(
        """SELECT c.id, c.customer_type, c.full_name, c.organization_name, c.preferred_language, c.status,
                  c.lifecycle_stage, c.lifecycle_changed_at, c.source_system, c.version, c.created_at, c.updated_at,
                  c.merged_into_id,
                  CASE WHEN m.customer_type = 'business' THEN m.organization_name ELSE m.full_name END
                    AS merged_into_name
             FROM crm.customer c LEFT JOIN crm.customer m ON m.id = c.merged_into_id
            WHERE c.id = %(id)s""",
        {"id": customer_id},
    )
    if customer is None:
        raise NotFound(code="customer_not_found")
    contacts = rows(
        """SELECT id, kind, value, label, is_primary, verified_at IS NOT NULL AS verified, source_system, created_at
             FROM crm.contact_point WHERE customer_id = %(id)s AND status = 'active'
            ORDER BY kind, is_primary DESC, created_at""",
        {"id": customer_id},
    )
    addresses = rows(
        """SELECT id, label, recipient_name, country_code, region, city, district, street_line1, street_line2,
                  building, floor, apartment, landmark, is_default, source_system
             FROM crm.address WHERE customer_id = %(id)s AND status = 'active' ORDER BY is_default DESC, created_at""",
        {"id": customer_id},
    )
    identities = rows(
        """SELECT e.system AS channel_code, e.reference_type, e.external_id, e.linked_at
             FROM crm.external_reference e WHERE e.customer_id = %(id)s AND e.status = 'active'
              AND e.system IN (SELECT code FROM crm.source_system WHERE kind = 'sales_channel')
            ORDER BY e.linked_at""",
        {"id": customer_id},
    )
    channel_activity = rows(
        "SELECT * FROM unified.customer_channel WHERE customer_id = %(id)s ORDER BY channel_code",
        {"id": customer_id},
    )
    where, params = sale_filter(channel=channel, source=source)
    figures = one(
        f"""SELECT {figures_sql()},
                   min(s.sale_date) FILTER (WHERE s.is_order) AS first_sale_date,
                   max(s.sale_date) FILTER (WHERE s.is_order) AS last_sale_date
              FROM {FACTS} s WHERE s.customer_id = %(id)s AND {where}""",
        {**params, "id": customer_id},
    )
    if with_sales:
        figures.update(
            payment_figures(
                channel=channel,
                source=source,
                date_from=None,
                date_to=None,
                customer_id=customer_id,
            )
        )
    summary = finance.annotate(figures)
    summary["channel"] = channel
    if not with_sales:
        hide_amounts(summary)
        for activity in channel_activity:
            activity.pop("confirmed_sales_value", None)
    from apps.business import interactions, lifecycle, merge

    result = {
        "customer": customer,
        "merges": merge.merge_history(customer_id),
        "interactions": interactions.of_customer(customer_id),
        "contacts": contacts,
        "addresses": addresses,
        "channel_identities": identities,
        "channel_activity": channel_activity,
        "summary": summary,
        "lifecycle_check": lifecycle.lifecycle_check(customer_id),
    }
    if with_review:
        # Open suspected-test reviews whose record shares this customer's phone or e-mail (the
        # customer is reviewed with them; nothing is classified automatically).
        result["test_review_evidence"] = suspected_related_customers(None).get(str(customer_id), [])
    return result


# Native quotations, reservations and service cases (B041, unified.0005) appear with source
# `engagement_center`; native orders appear as sales.
TIMELINE_ENTRY_TYPES = (
    "sale",
    "quote_request",
    "opportunity",
    "call_outcome",
    "quotation",
    "reservation",
    "service_case",
    "abandoned_checkout",  # Shopify (B049 4.6): shown only, never a sale
)


def customer_timeline(
    customer_id: UUID, *, channel: str | None, entry_type: str | None = None, page=1, page_size=50
) -> dict:
    """The customer's activity (unified.customer_360), newest first. Call outcomes and
    Engagement Center opportunities without a channel appear only when no channel is selected."""
    return paged(
        f"""SELECT t.occurred_at, t.entry_type, t.channel_code, t.source_system, t.entry_key, t.status, t.amount,
                  f.financial_class, t.is_test, count(*) OVER () AS _total
             FROM unified.customer_360 t
             LEFT JOIN {FACTS} f ON t.entry_type = 'sale' AND f.sale_key = t.entry_key
            WHERE t.customer_id = %(id)s
              AND (%(channel)s::text IS NULL OR t.channel_code = %(channel)s::text
                   OR (%(channel)s::text = 'historical' AND t.source_system = 'historical_import')
                   OR (%(channel)s::text = 'websites' AND t.channel_code IS NOT NULL)
                   OR (%(channel)s::text = 'direct' AND t.source_system = 'engagement_center'
                       AND t.entry_type IN ('sale', 'quotation', 'reservation')))
              AND (%(entry_type)s::text IS NULL OR t.entry_type = %(entry_type)s::text)
            ORDER BY t.occurred_at DESC NULLS LAST, t.entry_key""",
        {"id": customer_id, "channel": channel, "entry_type": entry_type},
        page,
        page_size,
    )


# --- catalogue ----------------------------------------------------------------------------------
PRODUCT_SORTS = {
    "name": "coalesce(p.name_ar, p.name_en)",
    "price": "p.price_min",
    "updated": "p.source_updated_at",
}

_PRIMARY_IMAGE = """LEFT JOIN LATERAL (
    SELECT pm.url FROM unified.product_media pm
     WHERE pm.product_key = p.product_key AND pm.media_kind = 'image_2d' AND pm.removed_at_source IS NULL
     ORDER BY (pm.url IS NOT NULL) DESC, (pm.media_role IN ('primary', 'card')) DESC, pm.position NULLS LAST, pm.media_key
     LIMIT 1) img ON true"""


def primary_image_urls(product_keys) -> dict[str, str]:
    """The catalogue's primary image of each product (the same choice as the product list), for
    screens that show products by key (B043 workspace). Products without an image are omitted."""
    keys = sorted({str(k) for k in product_keys if k})
    if not keys:
        return {}
    found = rows(
        f"""SELECT p.product_key, img.url AS image_url
              FROM unified.channel_product p {_PRIMARY_IMAGE}
             WHERE p.product_key = ANY(%(k)s)""",
        {"k": keys},
    )
    return {row["product_key"]: row["image_url"] for row in found if row["image_url"]}


def products(
    *,
    channel,
    q=None,
    status="active",
    product_type=None,
    is_set=None,
    availability=None,
    linked=None,
    master=None,
    sort=None,
    page=1,
    page_size=24,
) -> dict:
    params: dict = {"channel": channel}
    where = "p.removed_at_source IS NULL AND (%(channel)s::text IS NULL OR p.channel_code = %(channel)s::text)"
    if status:
        where += " AND p.status = %(status)s"
        params["status"] = status
    if product_type:
        where += " AND (p.product_type = %(ptype)s OR p.category = %(ptype)s)"
        params["ptype"] = product_type
    if is_set is not None:
        where += " AND coalesce(p.is_set, false) = %(is_set)s"
        params["is_set"] = is_set
    if availability:
        where += " AND p.availability_state = %(availability)s"
        params["availability"] = availability
    if linked is not None:
        where += " AND (p.master_product_id IS NOT NULL) = %(linked)s"
        params["linked"] = linked
    if master:
        # Exact master-product filter (B044): the channel listings linked to one master product.
        where += " AND p.master_product_id = %(master)s::uuid"
        params["master"] = str(master)
    like = _like(q)
    if like:
        where += " AND (p.name_ar ILIKE %(like)s OR p.name_en ILIKE %(like)s OR p.handle ILIKE %(like)s OR p.product_code ILIKE %(like)s)"
        params["like"] = like
    order = _sort(sort, PRODUCT_SORTS, "name")
    result = paged(
        f"""SELECT p.product_key, p.channel_code, p.name_ar, p.name_en, p.category, p.product_type, p.collection,
                   p.is_set, p.piece_count, p.product_code, p.status, p.price_currency, p.price_min, p.price_max,
                   p.price_on_request, p.availability_state, p.available_qty, p.variants, p.master_product_id,
                   img.url AS image_url, count(*) OVER () AS _total
              FROM unified.channel_product p {_PRIMARY_IMAGE}
             WHERE {where} ORDER BY {order}, p.product_key""",
        params,
        page,
        page_size,
    )
    result["facets"] = rows(
        """SELECT coalesce(p.product_type, p.category) AS value, count(*)::int AS n FROM unified.channel_product p
             WHERE p.removed_at_source IS NULL AND (%(channel)s::text IS NULL OR p.channel_code = %(channel)s::text)
               AND coalesce(p.product_type, p.category) IS NOT NULL GROUP BY 1 ORDER BY 2 DESC LIMIT 30""",
        {"channel": channel},
    )
    return result


def product_detail(product_key: str, *, with_sales: bool) -> dict:
    product = one(
        f"SELECT p.*, img.url AS image_url FROM unified.channel_product p {_PRIMARY_IMAGE} WHERE p.product_key = %(k)s",
        {"k": product_key},
    )
    if product is None:
        raise NotFound(code="product_not_found")
    detail = one(
        "SELECT * FROM unified.channel_product_detail WHERE product_key = %(k)s", {"k": product_key}
    )
    variants = rows(
        "SELECT * FROM unified.channel_variant WHERE product_key = %(k)s AND removed_at_source IS NULL ORDER BY position NULLS LAST, variant_key",
        {"k": product_key},
    )
    if product["channel_code"] == cv.SOURCE_KENT_WNL:
        finish_names = {
            r["variant_key"]: r
            for r in rows(
                """SELECT 'kent_wnl:finish:' || f.id::text AS variant_key, coalesce(nullif(f.name_ar, ''), f.name) AS name_ar,
                          f.name_en, f.swatch_hex FROM src_kent_wnl.finish f"""
            )
        }
        for variant in variants:
            variant.update(
                {
                    k: v
                    for k, v in finish_names.get(variant["variant_key"], {}).items()
                    if k != "variant_key"
                }
            )
    media = rows(
        """SELECT media_key, variant_key, media_kind, media_role, url, storage_provider, position, alt, material_preset
             FROM unified.product_media WHERE product_key = %(k)s AND removed_at_source IS NULL
            ORDER BY (media_kind = 'image_2d') DESC, (media_role IN ('primary', 'card')) DESC, position NULLS LAST, media_key""",
        {"k": product_key},
    )
    components = rows(
        f"""SELECT sc.piece_product_key AS product_key, sc.variant_key, sc.quantity, sc.sort_order,
                   p.name_ar, p.name_en, p.price_min, p.status, img.url AS image_url
              FROM unified.set_component sc
              LEFT JOIN unified.channel_product p ON p.product_key = sc.piece_product_key
              {_PRIMARY_IMAGE}
             WHERE sc.set_product_key = %(k)s AND sc.removed_at_source IS NULL ORDER BY sc.sort_order NULLS LAST""",
        {"k": product_key},
    )
    part_of = rows(
        """SELECT sc.set_product_key AS product_key, p.name_ar, p.name_en, sc.quantity
             FROM unified.set_component sc JOIN unified.channel_product p ON p.product_key = sc.set_product_key
            WHERE sc.piece_product_key = %(k)s AND sc.removed_at_source IS NULL""",
        {"k": product_key},
    )
    master = None
    if product.get("master_product_id"):
        master = one(
            "SELECT id, kind, name_ar, name_en, product_code, status FROM crm.master_product WHERE id = %(m)s",
            {"m": product["master_product_id"]},
        )
        master["listings"] = rows(
            f"""SELECT p.product_key, p.channel_code, p.name_ar, p.name_en, p.price_min, p.price_max, p.status,
                       img.url AS image_url
                  FROM unified.channel_product p {_PRIMARY_IMAGE}
                 WHERE p.master_product_id = %(m)s ORDER BY p.channel_code""",
            {"m": product["master_product_id"]},
        )
    suggestions = rows(
        """SELECT l.id AS link_id, l.master_product_id, l.match_score, m.name_ar, m.name_en
             FROM crm.channel_product_link l JOIN crm.master_product m ON m.id = l.master_product_id
            WHERE l.channel_code = %(c)s AND l.source_product_pk = %(pk)s AND l.link_status = 'suggested'""",
        {"c": product["channel_code"], "pk": product["source_pk"]},
    )
    result = {
        "product": product,
        "detail": detail,
        "variants": variants,
        "media": media,
        "components": components,
        "part_of_sets": part_of,
        "master": master,
        "suggestions": suggestions,
    }
    if with_sales:
        result["sales"] = product_sales_summary(product_key)
    result["quote_requests"] = one(
        """SELECT count(*)::int AS n FROM unified.quote_request
            WHERE product_key = %(k)s AND NOT is_test AND removed_at_source IS NULL""",
        {"k": product_key},
    )["n"]
    return result


def product_sales_summary(product_key: str) -> dict:
    """Product 360 figures over the product's confirmed sales (Option A), all time, test records
    excluded; units and value come from the product's own order lines (shipping excluded).

    - `orders`: confirmed sales with a line of the product; `all_orders`: its orders of any class.
    - `buyers`: distinct CRM customers with a qualifying purchase of it (dashboard definition:
      confirmed, identified, not a suspected test); `unidentified_orders`: confirmed sales whose
      purchaser is not linked to a CRM customer; suspected test orders are counted, not hidden.
    - Lines without a quantity or value are counted, so a missing figure is never shown as zero."""
    figures = one(
        f"""SELECT coalesce(sum(l.quantity), 0)::int AS units, coalesce(sum(l.line_total), 0) AS value,
                   count(DISTINCT l.sale_key)::int AS orders,
                   (count(DISTINCT s.customer_id) FILTER (WHERE s.is_qualifying_purchase))::int AS buyers,
                   (count(DISTINCT l.sale_key) FILTER (WHERE s.customer_id IS NULL))::int AS unidentified_orders,
                   (count(DISTINCT l.sale_key) FILTER (WHERE s.is_suspected_test))::int AS suspected_test_orders,
                   (count(*) FILTER (WHERE l.quantity IS NULL))::int AS lines_without_quantity,
                   (count(*) FILTER (WHERE l.line_total IS NULL))::int AS lines_without_value,
                   CASE WHEN count(*) FILTER (WHERE s.currency IS NULL) = 0 AND count(DISTINCT s.currency) <= 1
                        THEN min(s.currency) END AS currency,
                   (count(DISTINCT s.currency) > 1) AS mixed_currency,
                   min(s.sale_date) AS first_sale_date, max(s.sale_date) AS last_sale_date
              FROM unified.sale_line l JOIN {FACTS} s ON s.sale_key = l.sale_key
             WHERE l.product_key = %(k)s AND s.financial_class = 'confirmed' AND NOT s.is_test
               AND {current_line()}""",
        {"k": product_key},
    )
    figures["all_orders"] = one(
        f"""SELECT count(*)::int AS n FROM {FACTS} s
             WHERE NOT s.is_test AND {PRODUCT_LINE}""",
        {"product_key": product_key},
    )["n"]
    return figures


def master_catalogue(*, channel, q=None, page=1, page_size=24) -> dict:
    params: dict = {"channel": channel}
    where = "(%(channel)s::text IS NULL OR %(channel)s::text = ANY (m.channel_codes))"
    like = _like(q)
    if like:
        where += " AND (m.name_ar ILIKE %(like)s OR m.name_en ILIKE %(like)s OR m.product_code ILIKE %(like)s)"
        params["like"] = like
    return paged(
        f"""SELECT m.*, count(*) OVER () AS _total FROM unified.master_catalogue m WHERE {where}
             ORDER BY m.is_master DESC, coalesce(m.name_ar, m.name_en), m.catalogue_key""",
        params,
        page,
        page_size,
    )


# --- quotation requests, opportunities -----------------------------------------------------------
def quote_requests(
    *,
    channel,
    status=None,
    include_test=False,
    open_only=False,
    customer_id=None,
    product_key=None,
    q=None,
    date_from=None,
    date_to=None,
    page=1,
    page_size=25,
) -> dict:
    params: dict = {"channel": channel}
    where = "q.removed_at_source IS NULL AND (%(channel)s::text IS NULL OR q.channel_code = %(channel)s::text)"
    if product_key:
        where += " AND q.product_key = %(product_key)s"
        params["product_key"] = product_key
    if customer_id:
        where += f" AND {merged_group_sql('q.customer_id')}"
        params["customer_id"] = customer_id
    if open_only:
        where += f" AND {QUOTE_OPEN}"
    if not include_test:
        where += " AND NOT q.is_test"
    if status:
        where += " AND lower(q.source_status) = lower(%(status)s)"
        params["status"] = status
    like = _like(q)
    if like:
        # Text search (B044): website reference, customer and product names.
        where += (
            " AND (q.source_reference ILIKE %(like)s OR c.full_name ILIKE %(like)s"
            " OR c.organization_name ILIKE %(like)s OR p.name_ar ILIKE %(like)s OR p.name_en ILIKE %(like)s)"
        )
        params["like"] = like
    if date_from:
        where += " AND (q.requested_at AT TIME ZONE 'Africa/Cairo')::date >= %(date_from)s"
        params["date_from"] = date_from
    if date_to:
        where += " AND (q.requested_at AT TIME ZONE 'Africa/Cairo')::date <= %(date_to)s"
        params["date_to"] = date_to
    return paged(
        f"""SELECT q.quote_key, q.channel_code, q.source_reference, q.source_status, q.request_kind, q.customer_id,
                   coalesce(nullif(c.full_name, ''), nullif(c.organization_name, '')) AS customer_name,
                   q.opportunity_id, q.product_key, p.name_ar AS product_name_ar, p.name_en AS product_name_en,
                   q.quantity, q.confidential, q.requested_at, q.is_test,
                   (q.opportunity_id IS NULL) AS awaiting_assignment, count(*) OVER () AS _total
              FROM unified.quote_request q
              LEFT JOIN crm.customer c ON c.id = q.customer_id
              LEFT JOIN unified.channel_product p ON p.product_key = q.product_key
             WHERE {where} ORDER BY q.requested_at DESC NULLS LAST, q.quote_key""",
        params,
        page,
        page_size,
    )


def quote_detail(quote_key: str) -> dict:
    quote = one(
        """SELECT q.*, coalesce(nullif(c.full_name, ''), nullif(c.organization_name, '')) AS customer_name,
                  p.name_ar AS product_name_ar, p.name_en AS product_name_en
             FROM unified.quote_request q LEFT JOIN crm.customer c ON c.id = q.customer_id
             LEFT JOIN unified.channel_product p ON p.product_key = q.product_key WHERE q.quote_key = %(k)s""",
        {"k": quote_key},
    )
    if quote is None:
        raise NotFound(code="quote_not_found")
    quote["detail"] = one(
        "SELECT * FROM unified.quote_request_detail WHERE quote_key = %(k)s", {"k": quote_key}
    )
    quote["identity_review"] = one(
        """SELECT id, reason, status FROM crm.identity_review
            WHERE source_system = 'kent_wnl' AND reference_type = 'quote_contact' AND external_id = %(pk)s
            ORDER BY created_at DESC LIMIT 1""",
        {"pk": quote["source_pk"]},
    )
    return quote


def merged_group_sql(column: str) -> str:
    """`column` belongs to %(customer_id)s or to a customer merged into it (B042 §5)."""
    return (
        f"({column} = %(customer_id)s OR {column} IN (SELECT mc.id FROM crm.customer mc"
        " WHERE mc.merged_into_id = %(customer_id)s AND mc.status = 'merged'))"
    )


def opportunities(*, channel, status=None, customer_id=None, page=1, page_size=25) -> dict:
    params: dict = {"channel": channel}
    where = "NOT o.is_test AND (%(channel)s::text IS NULL OR o.channel_code = %(channel)s::text)"
    if customer_id:
        # Includes the opportunities of customers merged into this one (B042 §5).
        where += f" AND {merged_group_sql('o.customer_id')}"
        params["customer_id"] = customer_id
    if status:
        where += " AND o.status = %(status)s"
        params["status"] = status
    return paged(
        f"""SELECT o.id, o.kind, o.status, o.source_channel, o.channel_code, o.customer_id,
                   coalesce(nullif(c.full_name, ''), nullif(c.organization_name, '')) AS customer_name,
                   o.interest_summary, o.follow_up_due_at, o.follow_up_done_at, o.created_at,
                   o.stage, o.estimated_value, o.lost_reason,
                   count(*) OVER () AS _total
              FROM public.leads_opportunity o LEFT JOIN crm.customer c ON c.id = o.customer_id
             WHERE {where} ORDER BY o.created_at DESC, o.id""",
        params,
        page,
        page_size,
    )


def opportunity_detail(opportunity_id) -> dict:
    """One opportunity with what is recorded about it: customer, owner, follow-up and closing
    dates, the quotation requests assigned to it and the call it was captured in (with the
    agent's outcome note). No probability, forecast or expected value is derived."""
    opportunity = one(
        """SELECT o.id, o.kind, o.status, o.source_channel, o.channel_code, o.customer_id, o.registration,
                  coalesce(nullif(c.full_name, ''), nullif(c.organization_name, '')) AS customer_name,
                  o.contact_name, o.interest_summary, o.follow_up_due_at, o.follow_up_done_at,
                  o.closed_at, o.created_at, o.updated_at, o.is_test,
                  o.stage, o.estimated_value, o.lost_reason, o.close_note, o.outcome_reference,
                  ow.full_name AS owner_name, cb.full_name AS created_by_name, o.origin_call_id
             FROM public.leads_opportunity o
             LEFT JOIN crm.customer c ON c.id = o.customer_id
             LEFT JOIN public.accounts_user ow ON ow.id = o.owner_id
             LEFT JOIN public.accounts_user cb ON cb.id = o.created_by_id
            WHERE o.id = %(id)s""",
        {"id": opportunity_id},
    )
    if opportunity is None:
        raise NotFound(code="opportunity_not_found")
    opportunity["quote_requests"] = rows(
        """SELECT q.quote_key, q.channel_code, q.source_reference, q.source_status, q.requested_at,
                  q.product_key, p.name_ar AS product_name_ar, p.name_en AS product_name_en, q.quantity, q.is_test
             FROM unified.quote_request q LEFT JOIN unified.channel_product p ON p.product_key = q.product_key
            WHERE q.opportunity_id = %(id)s AND q.removed_at_source IS NULL
            ORDER BY q.requested_at DESC NULLS LAST, q.quote_key""",
        {"id": opportunity_id},
    )
    opportunity["origin_call"] = None
    if opportunity["origin_call_id"]:
        opportunity["origin_call"] = one(
            """SELECT k.id, k.direction, k.status, k.started_at, a.full_name AS agent_name,
                      co.outcome, co.note, co.recorded_at
                 FROM public.calls_call k
                 LEFT JOIN public.accounts_user a ON a.id = k.agent_id
                 LEFT JOIN public.calls_calloutcome co ON co.call_id = k.id
                WHERE k.id = %(id)s""",
            {"id": opportunity["origin_call_id"]},
        )
    return opportunity


# --- reviews ------------------------------------------------------------------------------------
def identity_reviews(*, channel, status="open", page=1, page_size=25) -> dict:
    params = {"channel": channel, "status": status or "open"}
    data = paged(
        """SELECT r.id, r.source_system AS channel_code, r.reference_type, r.external_id, r.reason, r.candidates,
                  r.evidence, r.status, r.customer_id, r.resolved_at, r.created_at,
                  -- B042 §1: a suspected-test flag on a record already captured and linked; staff
                  -- confirm it as a test record or clear the flag (never link it again).
                  e.customer_id AS linked_customer_id,
                  CASE WHEN lc.customer_type = 'business' THEN lc.organization_name ELSE lc.full_name END
                    AS linked_customer_name,
                  count(*) OVER () AS _total
             FROM crm.identity_review r
             LEFT JOIN crm.external_reference e
               ON e.system = r.source_system AND e.reference_type = r.reference_type
              AND e.external_id = r.external_id AND e.status = 'active'
             LEFT JOIN crm.customer lc ON lc.id = e.customer_id
            WHERE r.status = %(status)s AND (%(channel)s::text IS NULL OR r.source_system = %(channel)s::text)
            ORDER BY r.created_at, r.id""",
        params,
        page,
        page_size,
    )
    for review in data["results"]:
        review["record"] = _review_record(review)
        candidates = [c for c in review.get("candidates") or [] if c]
        review["candidate_customers"] = (
            rows(
                """SELECT customer_id, display_name, primary_phone, lifecycle_stage FROM unified.customer_directory
                    WHERE customer_id = ANY (%(ids)s::uuid[])""",
                {"ids": candidates},
            )
            if candidates
            else []
        )
        review["related_customers"] = (
            _related_customers(review, exclude=set(candidates))
            if review["status"] == "open"
            else []
        )
    return data


def _related_customers(review: dict, *, exclude: set) -> list[dict]:
    """Existing CRM customers sharing the reviewed record's phone number or e-mail address (shown
    so staff review them together; owner decision 2026-12-16). Never linked automatically."""
    from apps.channel_sync import identity

    found = identity.find_identity(
        review["channel_code"], review["reference_type"], review["external_id"]
    )
    owners = identity.contact_owners(found) if found else {}
    owners = {str(k): v for k, v in owners.items() if str(k) not in exclude}
    if not owners:
        return []
    related = rows(
        """SELECT customer_id, display_name, primary_phone, lifecycle_stage, channel_codes
             FROM unified.customer_directory WHERE customer_id = ANY (%(ids)s::uuid[])
            ORDER BY display_name, customer_id""",
        {"ids": list(owners)},
    )
    for customer in related:
        customer["shared"] = sorted(set(owners.get(str(customer["customer_id"]), [])))
    return related


def _review_record(review: dict) -> dict | None:
    """The channel record under review (Super Admin review screen only)."""
    channel, ref_type, ext = review["channel_code"], review["reference_type"], review["external_id"]
    if channel == cv.SOURCE_KENT_FINE_TOUCH and ref_type == "customer_account":
        return one(
            """SELECT concat_ws(' ', first_name, last_name) AS name, phone, email, created_at AS occurred_at,
                      NULL::text AS sale_key FROM src_kent_fine_touch.customer WHERE id::text = %(e)s""",
            {"e": ext},
        )
    if channel == cv.SOURCE_SHOPIFY and ref_type == "customer_account":
        return one(
            """SELECT concat_ws(' ', first_name, last_name) AS name, phone, email,
                      source_created_at AS occurred_at, NULL::text AS sale_key
                 FROM src_shopify.customer WHERE key = %(e)s""",
            {"e": ext},
        )
    if ref_type == "order_contact":
        return one(
            """SELECT contact_name AS name, contact_phone AS phone, contact_email AS email, s.sale_at AS occurred_at,
                      c.sale_key, s.net_amount, s.order_status
                 FROM unified.sale_contact c JOIN unified.sale s ON s.sale_key = c.sale_key
                WHERE c.sale_key = %(k)s""",
            {"k": f"{channel}:{ext}"},
        )
    if ref_type == "quote_contact":
        return one(
            """SELECT d.contact_name AS name, d.contact_phone AS phone, d.contact_email AS email,
                      q.requested_at AS occurred_at, q.quote_key FROM unified.quote_request_detail d
                 JOIN unified.quote_request q ON q.quote_key = d.quote_key WHERE d.quote_key = %(k)s""",
            {"k": f"{channel}:quote:{ext}"},
        )
    return None


def product_suggestions(*, channel, page=1, page_size=20) -> dict:
    data = paged(
        """SELECT m.id AS master_product_id, m.kind, m.name_ar, m.name_en, m.status, m.created_at,
                  count(*) OVER () AS _total
             FROM crm.master_product m
            WHERE EXISTS (SELECT 1 FROM crm.channel_product_link l WHERE l.master_product_id = m.id
                            AND l.link_status = 'suggested'
                            AND (%(channel)s::text IS NULL OR l.channel_code = %(channel)s::text))
            ORDER BY m.created_at, m.id""",
        {"channel": channel},
        page,
        page_size,
    )
    for master in data["results"]:
        master["links"] = rows(
            f"""SELECT l.id AS link_id, l.channel_code, l.source_product_pk, l.link_status, l.match_score,
                       l.match_evidence, p.product_key, p.name_ar, p.name_en, p.price_min, p.price_max, p.status,
                       p.is_set, p.piece_count, img.url AS image_url
                  FROM crm.channel_product_link l
                  LEFT JOIN unified.channel_product p
                         ON p.channel_code = l.channel_code AND p.source_pk = l.source_product_pk
                  {_PRIMARY_IMAGE}
                 WHERE l.master_product_id = %(m)s AND l.link_status <> 'rejected' ORDER BY l.channel_code""",
            {"m": master["master_product_id"]},
        )
    return data


def test_records(*, channel, page=1, page_size=50) -> dict:
    return paged(
        """SELECT t.id, t.channel_code, t.entity, t.source_pk, t.status, t.reason, t.created_at, t.withdrawn_at,
                  count(*) OVER () AS _total
             FROM crm.confirmed_test_record t
            WHERE (%(channel)s::text IS NULL OR t.channel_code = %(channel)s::text)
            ORDER BY t.status, t.created_at DESC""",
        {"channel": channel},
        page,
        page_size,
    )


def held_historical_rows(*, reason=None, page=1, page_size=25) -> dict:
    """The rows held for review by the historical import (read-only; B039)."""
    params: dict = {}
    where = "r.resolution = 'needs_review'"
    if reason:
        where += " AND r.resolution_reason = %(reason)s"
        params["reason"] = reason
    data = paged(
        f"""SELECT r.id, f.file_name, r.sheet_name, r.row_number, r.row_kind, r.resolution_reason, r.issues,
                   r.parsed_values ->> 'sale_date' AS sale_date,
                   r.parsed_values ->> 'invoice_number' AS invoice_number,
                   r.parsed_values ->> 'customer_name' AS customer_name,
                   r.parsed_values ->> 'phone_original' AS phone_original,
                   r.parsed_values ->> 'net_amount' AS net_amount,
                   r.parsed_values ->> 'payment_status' AS payment_status,
                   count(*) OVER () AS _total
              FROM sales_history.source_row r JOIN sales_history.source_file f ON f.id = r.source_file_id
             WHERE {where} ORDER BY f.file_name, r.sheet_name, r.row_number""",
        params,
        page,
        page_size,
    )
    data["reasons"] = rows(
        "SELECT resolution_reason AS reason, count(*)::int AS n FROM sales_history.source_row WHERE resolution = 'needs_review' GROUP BY 1 ORDER BY 2 DESC"
    )
    return data


def to_number(value) -> float | None:
    return float(value) if isinstance(value, Decimal) else value


# --- customer record history (owner approval 2026-12-18) ---------------------------------------
HISTORY_KINDS = ("change", "lifecycle", "staff")


def customer_history(customer_id: UUID, *, page: int = 1, page_size: int = 25) -> dict:
    """Who changed what on a customer's record, newest first, from the append-only sources:
    `crm.customer_event` (changed field names only, never values), `crm.lifecycle_transition`
    (stage from/to and the reason) and the Engagement Center audit trail for decisions made on the
    customer (archive and restore with their reason, notes added or withdrawn). The person is
    shown when the change was made by an employee; channel synchronisation and imports show as
    the system."""
    params = {"id": customer_id, "target": str(customer_id)}
    return paged(
        """SELECT h.*, u.full_name AS actor_name, count(*) OVER () AS _total FROM (
               SELECT 'change' AS kind, 'e' || e.id AS entry_id, e.occurred_at, e.entity,
                      e.action, e.operation, e.changed_fields, e.source_system,
                      e.actor_reference, NULL::text AS from_stage, NULL::text AS to_stage,
                      NULL::text AS reason, NULL::jsonb AS details
                 FROM crm.customer_event e WHERE e.customer_id = %(id)s
               UNION ALL
               SELECT 'lifecycle', 't' || t.id, t.occurred_at, 'customer', 'lifecycle', '',
                      '[]'::jsonb, t.source_system, t.actor_reference, t.from_stage, t.to_stage,
                      t.reason, NULL
                 FROM crm.lifecycle_transition t WHERE t.customer_id = %(id)s
               UNION ALL
               SELECT 'staff', 'a' || a.id, a.occurred_at, 'customer', a.action, '', '[]'::jsonb,
                      'engagement_center',
                      CASE WHEN a.actor_id IS NULL THEN 'system' ELSE 'employee:' || a.actor_id END,
                      NULL, NULL, a.metadata ->> 'reason',
                      jsonb_strip_nulls(jsonb_build_object('note_id', a.metadata ->> 'note_id'))
                 FROM audit_auditevent a
                WHERE a.target_type = 'crm.customer' AND a.target_id = %(target)s
                  AND a.action LIKE 'business.%%'
           ) h
           LEFT JOIN accounts_user u ON h.actor_reference = 'employee:' || u.id::text
          ORDER BY h.occurred_at DESC, h.entry_id DESC""",
        params,
        page,
        page_size,
    )
