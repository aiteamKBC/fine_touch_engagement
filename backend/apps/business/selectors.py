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
from decimal import Decimal
from uuid import UUID

from django.db import connection

from apps.business import finance
from apps.core.errors import DomainError, NotFound
from apps.crm import vocabulary as cv

MAX_PAGE_SIZE = 100


# --- helpers -----------------------------------------------------------------------------------
def channels() -> list[dict]:
    return rows(
        "SELECT channel_code AS code, name_ar, name_en FROM unified.channel WHERE is_active ORDER BY sort_order"
    )


def validate_channel(value: str | None) -> str | None:
    value = (value or "").strip()
    if value in ("", "all"):
        return None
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


def _phone_digits(q: str | None) -> str | None:
    digits = "".join(ch for ch in (q or "") if ch.isdigit())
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
    clauses = [f"{alias}.removed_at_source IS NULL"]
    params: dict = {}
    if not include_test:
        clauses.append(f"NOT {alias}.is_test")
    if channel:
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


FACTS = finance.facts_sql()


def figures_sql(alias: str = "s") -> str:
    """Aggregate figures over rows of FACTS (apps.business.finance)."""
    return finance.figures_sql(alias)


def payment_figures(*, channel, source, date_from, date_to) -> dict:
    """Collections and refunds (dated by payment date) plus the sale-based collection gaps."""
    where, params = sale_filter(
        channel=channel, source=source, date_from=date_from, date_to=date_to, alias="p"
    )
    where = where.replace("p.sale_date", "p.occurred_date")
    result = one(finance.payment_figures_sql(where), params)
    swhere, sparams = sale_filter(
        channel=channel, source=source, date_from=date_from, date_to=date_to
    )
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
def dashboard(*, channel: str | None, date_from: date | None, date_to: date | None) -> dict:
    where, params = sale_filter(channel=channel, date_from=date_from, date_to=date_to)
    figures = totals(channel=channel, source=SOURCE_ALL, date_from=date_from, date_to=date_to)
    by_source = _grouped(
        f"""SELECT coalesce(s.channel_code, 'historical') AS source, {figures_sql()}
              FROM {FACTS} s WHERE {where} GROUP BY 1 ORDER BY 1""",
        params,
    )
    monthly = rows(
        f"""SELECT to_char(date_trunc('month', s.sale_date), 'YYYY-MM') AS month,
                   coalesce(s.channel_code, 'historical') AS source,
                   coalesce(sum(s.net_amount), 0) AS order_value,
                   coalesce(sum(s.net_amount) FILTER (WHERE s.financial_class = 'confirmed'), 0) AS confirmed_sales_value,
                   coalesce(sum(s.receivable_amount) FILTER (WHERE s.financial_class = 'confirmed'), 0) AS receivables_value,
                   count(*)::int AS orders
              FROM {FACTS} s WHERE {where} AND s.sale_date IS NOT NULL AND NOT s.is_register_record
             GROUP BY 1, 2 ORDER BY 1, 2""",
        params,
    )
    top_products = rows(
        f"""SELECT coalesce(l.master_product_id::text, l.product_key, 'unlinked') AS product_ref,
                   l.product_key, l.master_product_id,
                   max(coalesce(l.title_ar, l.title_en)) AS title_ar,
                   max(coalesce(l.title_en, l.title_ar)) AS title_en,
                   max(l.channel_code) AS channel_code,
                   coalesce(sum(l.quantity), 0)::int AS units,
                   coalesce(sum(l.line_total), 0) AS value
              FROM unified.sale_line l JOIN {FACTS} s ON s.sale_key = l.sale_key
             WHERE {where} AND s.financial_class = 'confirmed' AND l.product_key IS NOT NULL
               AND l.removed_at_source IS NULL
             GROUP BY 1, 2, 3 ORDER BY value DESC NULLS LAST LIMIT 8""",
        params,
    )
    cparams = {"channel": channel}
    customers = one(
        """SELECT count(*)::int AS total,
                  (count(*) FILTER (WHERE d.lifecycle_stage IN ('customer', 'repeat_customer')))::int AS buyers,
                  (count(*) FILTER (WHERE d.lifecycle_stage = 'repeat_customer'))::int AS repeat_buyers
             FROM unified.customer_directory d
            WHERE d.status = 'active' AND (%(channel)s::text IS NULL OR %(channel)s::text = ANY (d.channel_codes))""",
        cparams,
    )
    work = one(
        """SELECT (SELECT count(*) FROM unified.quote_request q WHERE q.removed_at_source IS NULL AND NOT q.is_test
                     AND (%(channel)s::text IS NULL OR q.channel_code = %(channel)s::text))::int AS quote_requests,
                  (SELECT count(*) FROM crm.identity_review r WHERE r.status = 'open'
                     AND (%(channel)s::text IS NULL OR r.source_system = %(channel)s::text))::int AS identity_reviews,
                  (SELECT count(DISTINCT l.master_product_id) FROM crm.channel_product_link l
                    WHERE l.link_status = 'suggested'
                      AND (%(channel)s::text IS NULL OR l.channel_code = %(channel)s::text))::int AS product_suggestions""",
        cparams,
    )
    return {
        "totals": figures,
        "by_source": by_source,
        "monthly": monthly,
        "top_products": top_products,
        "customers": customers,
        "work": work,
        "data_sources": data_sources(),
    }


def data_sources() -> list[dict]:
    """Per channel: when the CRM copy was last refreshed and whether live updates run."""
    return rows(
        """SELECT c.channel_code AS code, c.name_ar, c.name_en,
                  s.snapshot_completed_at AS copied_at,
                  greatest(s.last_success_at, s.snapshot_completed_at) AS updated_at,
                  (s.enabled AND s.state = 'live') AS live_updates
             FROM unified.channel c LEFT JOIN sync.source s ON s.code = c.channel_code
            ORDER BY c.sort_order"""
    )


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
        f"SELECT coalesce(s.channel_code, 'historical') AS source, {figures_sql()} FROM {FACTS} s WHERE {where} GROUP BY 1 ORDER BY 1",
        params,
    )
    by_payment_method = rows(
        f"""SELECT coalesce(nullif(lower(s.payment_method), ''), 'unknown') AS payment_method, count(*)::int AS orders,
                   coalesce(sum(s.net_amount), 0) AS order_value
              FROM {FACTS} s WHERE {where} AND NOT s.is_register_record GROUP BY 1 ORDER BY 3 DESC""",
        params,
    )
    figures = totals(channel=channel, source=source, date_from=date_from, date_to=date_to)
    excluded_tests = one(
        "SELECT count(*)::int AS n FROM unified.sale s WHERE s.is_test"
        + (" AND s.channel_code = %(c)s" if channel else ""),
        {"c": channel},
    )["n"]
    return {
        "totals": figures,
        "series": series,
        "by_status": by_status,
        "by_source": by_source,
        "by_payment_method": by_payment_method,
        "excluded_test_records": excluded_tests,
    }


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
    sort=None,
    page=1,
    page_size=25,
) -> dict:
    where, params = sale_filter(
        channel=channel,
        source=source,
        date_from=date_from,
        date_to=date_to,
        include_test=include_test,
    )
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
                   s.is_suspected_test, s.payment_method, s.is_test, count(*) OVER () AS _total
              {base} ORDER BY {order}, s.sale_key""",
        params,
        page,
        page_size,
    )
    result["summary"] = finance.annotate(one(f"SELECT {figures_sql()} {base}", params))
    return result


# Per-sale money columns hidden from roles without the sales permission (D13).
SALE_AMOUNT_FIELDS = ("net_amount", "collected_amount", "receivable_amount")


def sale_detail(sale_key: str, *, with_contact: bool) -> dict:
    sale = one(
        f"""SELECT s.*, coalesce(nullif(c.full_name, ''), nullif(c.organization_name, '')) AS customer_name
              FROM {FACTS} s LEFT JOIN crm.customer c ON c.id = s.customer_id WHERE s.sale_key = %(k)s""",
        {"k": sale_key},
    )
    if sale is None:
        raise NotFound(code="sale_not_found")
    lines = rows(
        """SELECT l.*, m.url AS image_url FROM unified.sale_line l
             LEFT JOIN LATERAL (SELECT pm.url FROM unified.product_media pm
                                 WHERE pm.product_key = l.product_key AND pm.media_kind = 'image_2d'
                                   AND pm.url IS NOT NULL AND pm.removed_at_source IS NULL
                                 ORDER BY (pm.media_role = 'primary') DESC, pm.position NULLS LAST LIMIT 1) m ON true
            WHERE l.sale_key = %(k)s AND l.removed_at_source IS NULL ORDER BY l.line_key""",
        {"k": sale_key},
    )
    payments = rows(
        f"""SELECT {finance.payment_row_columns()}, p.reference, p.is_test, p.removed_at_source
              FROM unified.payment p WHERE p.sale_key = %(k)s ORDER BY p.occurred_at NULLS LAST""",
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
    }


def payments(
    *, channel, source, date_from, date_to, kind=None, status=None, page=1, page_size=25
) -> dict:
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
    result = paged(
        f"""SELECT {finance.payment_row_columns()}, s.source_reference AS sale_reference,
                   count(*) OVER () AS _total
              FROM unified.payment p LEFT JOIN unified.sale s ON s.sale_key = p.sale_key
             WHERE {where} ORDER BY p.occurred_at DESC NULLS LAST, p.payment_key""",
        params,
        page,
        page_size,
    )
    result["summary"] = finance.annotate(
        payment_figures(channel=channel, source=source, date_from=date_from, date_to=date_to)
    )
    return result


# --- customers ----------------------------------------------------------------------------------
CUSTOMER_SORTS = {
    "name": "d.display_name",
    "created": "d.created_at",
    "sales_value": "fs.confirmed_sales_value",
    "last_sale": "d.last_sale_date",
}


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
) -> dict:
    params: dict = {"channel": channel, "status": status or cv.ACTIVE}
    where = "d.status = %(status)s AND (%(channel)s::text IS NULL OR %(channel)s::text = ANY (d.channel_codes))"
    if stage:
        where += " AND d.lifecycle_stage = %(stage)s"
        params["stage"] = stage
    like, digits = _like(q), _phone_digits(q)
    if like:
        where += """ AND (d.display_name ILIKE %(like)s OR EXISTS (
                        SELECT 1 FROM crm.contact_point cp WHERE cp.customer_id = d.customer_id AND cp.status = 'active'
                           AND (cp.value ILIKE %(like)s OR (%(digits)s::text IS NOT NULL
                                AND regexp_replace(cp.value, '\\D', '', 'g') LIKE '%%' || %(digits)s::text || '%%'))))"""
        params.update(like=like, digits=digits.lstrip("0") if digits else None)
    order = _sort(sort, CUSTOMER_SORTS, "-created")
    sales_cols = (
        """coalesce(fs.sales, 0) AS sales, coalesce(fs.historical_sales, 0) AS historical_sales,
           coalesce(fs.register_records, 0) AS register_records,
           coalesce(fs.confirmed_sales_value, 0) AS confirmed_sales_value, fs.last_sale_date,"""
        if with_sales
        else ""
    )
    # Sales per customer under the financial rules (finance.py): register rows are not sales and
    # only confirmed sales count toward the value (unified.customer_directory predates B039/Option A).
    per_customer = f"""LEFT JOIN (
        SELECT f.customer_id,
               (count(*) FILTER (WHERE NOT f.is_register_record))::int AS sales,
               (count(*) FILTER (WHERE NOT f.is_register_record AND f.source_system = 'historical_import'))::int AS historical_sales,
               (count(*) FILTER (WHERE f.is_register_record))::int AS register_records,
               sum(f.net_amount) FILTER (WHERE f.financial_class = 'confirmed') AS confirmed_sales_value,
               max(f.sale_date) FILTER (WHERE NOT f.is_register_record) AS last_sale_date
          FROM {FACTS} f
         WHERE f.customer_id IS NOT NULL AND NOT f.is_test AND f.removed_at_source IS NULL
         GROUP BY f.customer_id) fs ON fs.customer_id = d.customer_id"""
    return paged(
        f"""SELECT d.customer_id, d.customer_type, d.display_name, d.status, d.lifecycle_stage, d.source_system,
                   d.primary_phone, d.channel_codes, {sales_cols} d.created_at, count(*) OVER () AS _total
              FROM unified.customer_directory d {per_customer}
             WHERE {where} ORDER BY {order}, d.customer_id""",
        params,
        page,
        page_size,
    )


def customer_profile(customer_id: UUID, *, with_sales: bool) -> dict:
    customer = one(
        """SELECT c.id, c.customer_type, c.full_name, c.organization_name, c.preferred_language, c.status,
                  c.lifecycle_stage, c.lifecycle_changed_at, c.source_system, c.version, c.created_at, c.updated_at
             FROM crm.customer c WHERE c.id = %(id)s""",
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
    summary = finance.annotate(
        one(
            f"""SELECT {figures_sql()},
                       min(s.sale_date) FILTER (WHERE NOT s.is_register_record) AS first_sale_date,
                       max(s.sale_date) FILTER (WHERE NOT s.is_register_record) AS last_sale_date
                  FROM {FACTS} s WHERE s.customer_id = %(id)s AND s.removed_at_source IS NULL AND NOT s.is_test""",
            {"id": customer_id},
        )
    )
    if not with_sales:
        for key in list(summary):
            if key.endswith("_value"):
                summary.pop(key)
        summary["incomplete"] = finance.without_values(summary.get("incomplete"))
        for activity in channel_activity:
            activity.pop("confirmed_sales_value", None)
    return {
        "customer": customer,
        "contacts": contacts,
        "addresses": addresses,
        "channel_identities": identities,
        "channel_activity": channel_activity,
        "summary": summary,
    }


def customer_timeline(customer_id: UUID, *, channel: str | None, page=1, page_size=50) -> dict:
    return paged(
        f"""SELECT t.occurred_at, t.entry_type, t.channel_code, t.source_system, t.entry_key, t.status, t.amount,
                  f.financial_class, t.is_test, count(*) OVER () AS _total
             FROM unified.customer_360 t
             LEFT JOIN {FACTS} f ON t.entry_type = 'sale' AND f.sale_key = t.entry_key
            WHERE t.customer_id = %(id)s AND (%(channel)s::text IS NULL OR t.channel_code = %(channel)s::text)
            ORDER BY t.occurred_at DESC NULLS LAST, t.entry_key""",
        {"id": customer_id, "channel": channel},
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


def products(
    *,
    channel,
    q=None,
    status="active",
    product_type=None,
    is_set=None,
    availability=None,
    linked=None,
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
        result["sales"] = one(
            f"""SELECT coalesce(sum(l.quantity), 0)::int AS units, coalesce(sum(l.line_total), 0) AS value,
                      count(DISTINCT l.sale_key)::int AS orders
                 FROM unified.sale_line l JOIN {FACTS} s ON s.sale_key = l.sale_key
                WHERE l.product_key = %(k)s AND s.financial_class = 'confirmed' AND NOT s.is_test
                  AND s.removed_at_source IS NULL AND l.removed_at_source IS NULL""",
            {"k": product_key},
        )
        result["quote_requests"] = one(
            "SELECT count(*)::int AS n FROM unified.quote_request WHERE product_key = %(k)s AND NOT is_test",
            {"k": product_key},
        )["n"]
    return result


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
def quote_requests(*, channel, status=None, include_test=False, page=1, page_size=25) -> dict:
    params: dict = {"channel": channel}
    where = "q.removed_at_source IS NULL AND (%(channel)s::text IS NULL OR q.channel_code = %(channel)s::text)"
    if not include_test:
        where += " AND NOT q.is_test"
    if status:
        where += " AND lower(q.source_status) = lower(%(status)s)"
        params["status"] = status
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


def opportunities(*, channel, status=None, page=1, page_size=25) -> dict:
    params: dict = {"channel": channel}
    where = "NOT o.is_test AND (%(channel)s::text IS NULL OR o.channel_code = %(channel)s::text)"
    if status:
        where += " AND o.status = %(status)s"
        params["status"] = status
    return paged(
        f"""SELECT o.id, o.kind, o.status, o.source_channel, o.channel_code, o.customer_id,
                   coalesce(nullif(c.full_name, ''), nullif(c.organization_name, '')) AS customer_name,
                   o.interest_summary, o.follow_up_due_at, o.created_at, count(*) OVER () AS _total
              FROM public.leads_opportunity o LEFT JOIN crm.customer c ON c.id = o.customer_id
             WHERE {where} ORDER BY o.created_at DESC, o.id""",
        params,
        page,
        page_size,
    )


# --- reviews ------------------------------------------------------------------------------------
def identity_reviews(*, channel, status="open", page=1, page_size=25) -> dict:
    params = {"channel": channel, "status": status or "open"}
    data = paged(
        """SELECT r.id, r.source_system AS channel_code, r.reference_type, r.external_id, r.reason, r.candidates,
                  r.evidence, r.status, r.customer_id, r.resolved_at, r.created_at, count(*) OVER () AS _total
             FROM crm.identity_review r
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
    return data


def _review_record(review: dict) -> dict | None:
    """The channel record under review (Super Admin review screen only)."""
    channel, ref_type, ext = review["channel_code"], review["reference_type"], review["external_id"]
    if channel == cv.SOURCE_KENT_FINE_TOUCH and ref_type == "customer_account":
        return one(
            """SELECT concat_ws(' ', first_name, last_name) AS name, phone, email, created_at AS occurred_at,
                      NULL::text AS sale_key FROM src_kent_fine_touch.customer WHERE id::text = %(e)s""",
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
