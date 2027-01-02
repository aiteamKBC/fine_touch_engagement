# ruff: noqa: E501, S608  -- SQL is built from module constants; values are parameters.
"""Read models of the historical data of closed Shopify stores (B049 §4.9, T037 §7a; business
dashboard of the former store, revision 2027-01-01).

Read-only. Every figure comes from the records stored by the one-time historical import
(`src_shopify`, the B049 store copy) and from the shared financial facts
(`apps.business.finance`), so a recognised sale here is exactly a confirmed sale on the main
dashboard, and outstanding amounts follow the payment records (nothing is invented). Independent
of the live integration: no provider, credential, switch or activation approval is read, and
only stores with status `closed` are shown. Removed (reverted) records are never shown.
"""

from __future__ import annotations

from datetime import date

from apps.business import finance
from apps.business.selectors import _like, one, paged, rows
from apps.shopify import vocabulary as v

# Stores in scope: closed stores only (optionally one of them).
_STORES = "public.shopify_store st"


def _store_clause(alias: str, store_ref: str | None, params: dict) -> str:
    clause = f"{alias}.store_id IN (SELECT id FROM public.shopify_store WHERE status = '{v.STORE_CLOSED}'"
    if store_ref:
        params["ref"] = store_ref
        clause += " AND ref = %(ref)s"
    return clause + ")"


def _dates(column: str, date_from: date | None, date_to: date | None, params: dict) -> list[str]:
    out = []
    local = f"({column} AT TIME ZONE 'Africa/Cairo')::date"
    if date_from:
        params["from"] = date_from
        out.append(f"{local} >= %(from)s")
    if date_to:
        params["to"] = date_to
        out.append(f"{local} <= %(to)s")
    return out


# Each order with its financial facts (one row per order; facts are absent for held records,
# which are not in the store copy).
def _orders_sql() -> str:
    return f"""
  SELECT o.key, o.store_id, o.shopify_id, o.name, o.customer_key, o.contact_name,
         o.currency, o.total_price, coalesce(o.current_total_price, o.total_price) AS current_total,
         o.subtotal_price, o.total_discounts, o.total_shipping, o.total_tax,
         o.financial_status, o.fulfillment_status, o.payment_method, o.cancelled_at,
         coalesce(o.processed_at, o.source_created_at) AS placed_at,
         o.utm_source, o.utm_medium, o.utm_campaign, o.discount_codes,
         f.sale_key, f.customer_id, f.financial_class, f.is_historical_recognition,
         f.net_amount, f.receivable_amount, f.collected_amount
    FROM src_shopify."order" o
    LEFT JOIN {finance.facts_sql()} f
      ON f.source_system = '{v.SOURCE}' AND f.source_pk = o.key
   WHERE o.removed_at IS NULL"""


def stores() -> list[dict]:
    """Closed stores with their import state (the dashboard header and store filter)."""
    return rows(
        f"""SELECT st.ref, st.name_ar, st.name_en, st.currency, st.status, st.last_import_at,
                   (SELECT count(*) FROM public.shopify_history_batch b
                     WHERE b.store_id = st.id AND b.status = '{v.HISTORY_BATCH_COMPLETED}')::int AS batches,
                   (SELECT max(b.created_at) FROM public.shopify_history_batch b
                     WHERE b.store_id = st.id AND b.status = '{v.HISTORY_BATCH_COMPLETED}') AS imported_at,
                   (SELECT count(*) FROM public.shopify_history_record r
                      JOIN public.shopify_history_batch b ON b.id = r.batch_id
                     WHERE b.store_id = st.id AND b.status = '{v.HISTORY_BATCH_COMPLETED}'
                       AND r.entity = 'order' AND r.action = '{v.H_HELD}' AND r.resolution = '')::int AS held_orders,
                   (SELECT count(*) FROM public.shopify_history_record r
                      JOIN public.shopify_history_batch b ON b.id = r.batch_id
                     WHERE b.store_id = st.id AND b.status = '{v.HISTORY_BATCH_COMPLETED}'
                       AND r.entity = 'order' AND r.action = '{v.H_LINKED}')::int AS linked_orders
              FROM {_STORES}
             WHERE st.status = '{v.STORE_CLOSED}'
             ORDER BY st.ref"""
    )


def overview(*, store_ref: str | None, date_from: date | None, date_to: date | None) -> dict:
    params: dict = {}
    where = [
        _store_clause("o", store_ref, params),
        *_dates("coalesce(o.processed_at, o.source_created_at)", date_from, date_to, params),
    ]
    base = f"WITH x AS ({_orders_sql()} AND {' AND '.join(where)})"
    totals = (
        one(
            f"""{base}
        SELECT count(*)::int AS orders,
               coalesce(sum(x.current_total), 0) AS order_value,
               (count(*) FILTER (WHERE x.financial_class = 'confirmed'))::int AS recognised_sales,
               coalesce(sum(x.net_amount) FILTER (WHERE x.financial_class = 'confirmed'), 0) AS recognised_value,
               (count(*) FILTER (WHERE x.cancelled_at IS NOT NULL))::int AS cancelled_orders,
               coalesce(sum(x.current_total) FILTER (WHERE x.cancelled_at IS NOT NULL), 0) AS cancelled_value,
               (count(*) FILTER (WHERE x.financial_class = 'open'))::int AS open_orders,
               coalesce(sum(x.receivable_amount) FILTER (WHERE x.receivable_amount > 0), 0) AS outstanding_value,
               (count(*) FILTER (WHERE x.receivable_amount > 0))::int AS outstanding_orders,
               coalesce(sum(x.collected_amount) FILTER (WHERE x.collected_amount > 0), 0) AS collected_value,
               coalesce(sum(x.total_discounts), 0) AS discount_value,
               (count(*) FILTER (WHERE x.total_discounts > 0))::int AS discounted_orders,
               coalesce(sum(x.total_shipping), 0) AS shipping_value,
               (count(DISTINCT x.customer_id))::int AS crm_customers,
               (count(DISTINCT nullif(x.customer_key, '')))::int AS store_customers,
               (count(DISTINCT x.customer_id) FILTER (WHERE x.financial_class = 'confirmed'))::int AS buyers,
               min(x.placed_at) AS first_order_at, max(x.placed_at) AS last_order_at,
               min(x.currency) AS currency, (count(DISTINCT x.currency))::int AS currencies
          FROM x"""
        )
        or {}
    )
    recognised = totals.get("recognised_sales") or 0
    totals["average_recognised_value"] = (
        round(totals["recognised_value"] / recognised, 2) if recognised else None
    )
    totals["average_order_value"] = (
        round(totals["order_value"] / totals["orders"], 2) if totals.get("orders") else None
    )
    trend = rows(
        f"""{base}
        SELECT to_char(date_trunc('month', x.placed_at AT TIME ZONE 'Africa/Cairo'), 'YYYY-MM') AS month,
               count(*)::int AS orders, coalesce(sum(x.current_total), 0) AS order_value,
               (count(*) FILTER (WHERE x.financial_class = 'confirmed'))::int AS recognised_sales,
               coalesce(sum(x.net_amount) FILTER (WHERE x.financial_class = 'confirmed'), 0) AS recognised_value
          FROM x WHERE x.placed_at IS NOT NULL GROUP BY 1 ORDER BY 1"""
    )
    by_class = rows(
        f"""{base}
        SELECT coalesce(x.financial_class, 'not_imported') AS financial_class, count(*)::int AS orders,
               coalesce(sum(x.current_total), 0) AS value
          FROM x GROUP BY 1 ORDER BY 2 DESC"""
    )
    by_payment = rows(
        f"""{base}
        SELECT coalesce(nullif(x.financial_status, ''), 'unknown') AS status, count(*)::int AS orders,
               coalesce(sum(x.current_total), 0) AS value
          FROM x GROUP BY 1 ORDER BY 2 DESC"""
    )
    by_fulfilment = rows(
        f"""{base}
        SELECT coalesce(nullif(x.fulfillment_status, ''), 'unfulfilled') AS status, count(*)::int AS orders,
               coalesce(sum(x.current_total), 0) AS value
          FROM x GROUP BY 1 ORDER BY 2 DESC"""
    )
    top_products = rows(
        f"""{base}
        SELECT l.title, sum(l.quantity)::int AS quantity,
               coalesce(sum(coalesce(l.price, 0) * l.quantity - coalesce(l.total_discount, 0)), 0) AS value,
               (count(DISTINCT x.key))::int AS orders
          FROM x JOIN src_shopify.order_line l ON l.order_key = x.key AND l.removed_at IS NULL
         WHERE x.cancelled_at IS NULL
         GROUP BY l.title ORDER BY value DESC, quantity DESC LIMIT 10"""
    )
    codes = rows(
        f"""{base}
        SELECT c.code, count(*)::int AS orders, coalesce(sum(x.total_discounts), 0) AS value
          FROM x CROSS JOIN LATERAL jsonb_array_elements_text(x.discount_codes::jsonb) AS c(code)
         GROUP BY c.code ORDER BY 2 DESC, 1 LIMIT 10"""
    )
    campaigns = rows(
        f"""{base}
        SELECT nullif(x.utm_source, '') AS utm_source, nullif(x.utm_medium, '') AS utm_medium,
               nullif(x.utm_campaign, '') AS utm_campaign, count(*)::int AS orders,
               (count(*) FILTER (WHERE x.financial_class = 'confirmed'))::int AS recognised_sales,
               coalesce(sum(x.net_amount) FILTER (WHERE x.financial_class = 'confirmed'), 0) AS recognised_value
          FROM x WHERE x.utm_source <> '' OR x.utm_campaign <> ''
         GROUP BY 1, 2, 3 ORDER BY recognised_value DESC, orders DESC LIMIT 20"""
    )
    cparams: dict = {}
    cwhere = [
        "c.removed_at IS NULL",
        _store_clause("c", store_ref, cparams),
        *_dates("c.source_created_at", date_from, date_to, cparams),
    ]
    checkouts = one(
        f"""SELECT count(*)::int AS checkouts, coalesce(sum(c.total_price), 0) AS value,
                   (count(*) FILTER (WHERE c.completed_at IS NOT NULL))::int AS recovered
              FROM src_shopify.abandoned_checkout c WHERE {" AND ".join(cwhere)}""",
        cparams,
    )
    return {
        "totals": totals,
        "trend": trend,
        "by_class": by_class,
        "by_payment_status": by_payment,
        "by_fulfilment_status": by_fulfilment,
        "top_products": top_products,
        "discount_codes": codes,
        "campaigns": campaigns,
        "checkouts": checkouts,
    }


ORDER_CLASSES = ("confirmed", "open", "cancelled", "returned", "not_paid", "unclassified")


def orders(
    *,
    store_ref=None,
    q=None,
    financial_class=None,
    payment_status=None,
    fulfilment_status=None,
    recognised=None,
    date_from=None,
    date_to=None,
    page=1,
    page_size=25,
) -> dict:
    params: dict = {}
    where = [
        _store_clause("o", store_ref, params),
        *_dates("coalesce(o.processed_at, o.source_created_at)", date_from, date_to, params),
    ]
    like = _like(q)
    if like:
        params["q"] = like
        where.append(
            "(o.name ILIKE %(q)s OR o.contact_name ILIKE %(q)s OR o.contact_phone ILIKE %(q)s OR o.contact_email ILIKE %(q)s)"
        )
    outer = []
    if financial_class:
        params["class"] = financial_class
        outer.append("x.financial_class = %(class)s")
    if payment_status:
        params["pay"] = payment_status
        outer.append("x.financial_status = %(pay)s")
    if fulfilment_status:
        params["ful"] = fulfilment_status
        outer.append("coalesce(nullif(x.fulfillment_status, ''), 'unfulfilled') = %(ful)s")
    if recognised is True:
        outer.append("x.is_historical_recognition")
    elif recognised is False:
        outer.append("NOT coalesce(x.is_historical_recognition, false)")
    return paged(
        f"""WITH x AS ({_orders_sql()} AND {" AND ".join(where)})
        SELECT x.key, x.name, x.contact_name, x.currency, x.current_total AS total, x.total_discounts,
               x.financial_status, coalesce(nullif(x.fulfillment_status, ''), 'unfulfilled') AS fulfilment_status,
               x.cancelled_at, x.placed_at, x.sale_key, x.customer_id, cu.full_name AS customer_name,
               x.financial_class, coalesce(x.is_historical_recognition, false) AS is_historical_recognition,
               x.receivable_amount, x.collected_amount,
               (SELECT count(*) FROM src_shopify.order_line l WHERE l.order_key = x.key AND l.removed_at IS NULL)::int AS lines,
               count(*) OVER () AS _total
          FROM x LEFT JOIN crm.customer cu ON cu.id = x.customer_id
         {"WHERE " + " AND ".join(outer) if outer else ""}
         ORDER BY x.placed_at DESC NULLS LAST, x.key""",
        params,
        page,
        page_size,
    )


def order_detail(order_key: str) -> dict | None:
    params: dict = {"key": order_key}
    head = one(
        f"""WITH x AS ({_orders_sql()} AND o.key = %(key)s AND {_store_clause("o", None, params)})
        SELECT x.*, cu.full_name AS customer_name, st.ref AS store_ref, st.name_ar AS store_name_ar,
               st.name_en AS store_name_en,
               o.shipping_city, o.shipping_province, o.shipping_method, o.note, o.tags,
               o.contact_email, o.contact_phone, o.cancel_reason, o.gateway_names
          FROM x JOIN src_shopify."order" o ON o.key = x.key
          JOIN public.shopify_store st ON st.id = x.store_id
          LEFT JOIN crm.customer cu ON cu.id = x.customer_id""",
        params,
    )
    if not head:
        return None
    head.pop("store_id", None)
    head["lines"] = rows(
        """SELECT l.key, l.title, l.variant_title, l.sku, l.quantity, l.price, l.total_discount,
                  (coalesce(l.price, 0) * l.quantity - coalesce(l.total_discount, 0)) AS value,
                  l.product_id
             FROM src_shopify.order_line l
            WHERE l.order_key = %(key)s AND l.removed_at IS NULL ORDER BY l.key""",
        {"key": order_key},
    )
    head["transactions"] = rows(
        f"""SELECT t.key, t.kind, t.status, t.gateway, t.payment_method, t.amount, t.currency,
                  t.processed_at, t.gateway_verified, {_accepted_column()}
             FROM src_shopify.transaction t
            WHERE t.order_key = %(key)s AND t.removed_at IS NULL
            ORDER BY t.processed_at NULLS LAST, t.key""",
        {"key": order_key},
    )
    head["recognition"] = one(
        """SELECT r.basis, r.net_amount, r.approval_reference, r.recognised_at
             FROM public.shopify_history_recognition r
            WHERE r.order_key = %(key)s AND r.voided_at IS NULL""",
        {"key": order_key},
    )
    return head


def _accepted_column() -> str:
    """`accepted`: the transaction's payment is accepted from the store's own records (SH-17,
    an active acceptance row); false until migration shopify.0006 is applied."""
    if not finance.acceptances_ready():
        return "false AS accepted"
    return f"""EXISTS (SELECT 1 FROM public.{finance.ACCEPTANCE_TABLE} a
                        WHERE a.transaction_key = t.key AND a.voided_at IS NULL) AS accepted"""


def customers(*, store_ref=None, q=None, linked=None, page=1, page_size=25) -> dict:
    params: dict = {}
    where = ["c.removed_at IS NULL", _store_clause("c", store_ref, params)]
    like = _like(q)
    if like:
        params["q"] = like
        where.append(
            "(c.first_name ILIKE %(q)s OR c.last_name ILIKE %(q)s OR c.email ILIKE %(q)s OR c.phone ILIKE %(q)s)"
        )
    if linked is True:
        where.append("r.customer_id IS NOT NULL")
    elif linked is False:
        where.append("r.customer_id IS NULL")
    return paged(
        f"""SELECT c.key, trim(concat_ws(' ', c.first_name, c.last_name)) AS name, c.email, c.phone,
                   c.source_created_at AS created_at, c.email_marketing,
                   r.customer_id, cu.full_name AS crm_name, cu.lifecycle_stage,
                   coalesce(a.orders, 0)::int AS orders, coalesce(a.order_value, 0) AS order_value,
                   coalesce(a.recognised_sales, 0)::int AS recognised_sales,
                   coalesce(a.recognised_value, 0) AS recognised_value, a.last_order_at,
                   count(*) OVER () AS _total
              FROM src_shopify.customer c
              LEFT JOIN crm.external_reference r
                ON r.system = '{v.SOURCE}' AND r.reference_type = 'customer_account'
               AND r.external_id = c.key AND r.status = 'active'
              LEFT JOIN crm.customer cu ON cu.id = r.customer_id
              LEFT JOIN LATERAL (
                SELECT count(*) AS orders, sum(x.current_total) AS order_value,
                       count(*) FILTER (WHERE x.financial_class = 'confirmed') AS recognised_sales,
                       sum(x.net_amount) FILTER (WHERE x.financial_class = 'confirmed') AS recognised_value,
                       max(x.placed_at) AS last_order_at
                  FROM ({_orders_sql()} AND o.customer_key = c.key) x) a ON true
             WHERE {" AND ".join(where)}
             ORDER BY coalesce(a.recognised_value, 0) DESC, a.last_order_at DESC NULLS LAST, c.key""",
        params,
        page,
        page_size,
    )


def products(*, store_ref=None, q=None, status=None, page=1, page_size=25) -> dict:
    params: dict = {}
    where = ["p.removed_at IS NULL", _store_clause("p", store_ref, params)]
    like = _like(q)
    if like:
        params["q"] = like
        where.append("(p.title ILIKE %(q)s OR p.handle ILIKE %(q)s OR p.vendor ILIKE %(q)s)")
    if status:
        params["status"] = status
        where.append("p.status = %(status)s")
    return paged(
        f"""SELECT p.key, p.title, p.handle, p.status, p.product_type, p.vendor,
                   va.variants, va.price_min, va.price_max, va.inventory,
                   (SELECT m.src FROM src_shopify.media m
                     WHERE m.product_key = p.key AND m.removed_at IS NULL
                     ORDER BY m.position NULLS LAST, m.key LIMIT 1) AS image,
                   (SELECT count(*) FROM src_shopify.media m
                     WHERE m.product_key = p.key AND m.removed_at IS NULL)::int AS images,
                   coalesce(sold.quantity, 0)::int AS sold_quantity, coalesce(sold.value, 0) AS sold_value,
                   coalesce(sold.orders, 0)::int AS orders,
                   lk.master_product_id, lk.link_status,
                   count(*) OVER () AS _total
              FROM src_shopify.product p
              JOIN public.shopify_store st ON st.id = p.store_id
              LEFT JOIN LATERAL (
                SELECT count(*)::int AS variants, min(x.price) AS price_min, max(x.price) AS price_max,
                       sum(x.inventory_quantity)::int AS inventory
                  FROM src_shopify.variant x WHERE x.product_key = p.key AND x.removed_at IS NULL) va ON true
              LEFT JOIN LATERAL (
                SELECT sum(l.quantity) AS quantity,
                       sum(coalesce(l.price, 0) * l.quantity - coalesce(l.total_discount, 0)) AS value,
                       count(DISTINCT l.order_key) AS orders
                  FROM src_shopify.order_line l
                  JOIN src_shopify."order" o ON o.key = l.order_key AND o.removed_at IS NULL AND o.cancelled_at IS NULL
                 WHERE l.removed_at IS NULL AND l.store_id = p.store_id AND l.product_id = p.shopify_id) sold ON true
              LEFT JOIN LATERAL (
                SELECT k.master_product_id, k.link_status FROM crm.channel_product_link k
                 WHERE k.channel_code = '{v.SOURCE}' AND k.source_product_pk = p.key
                   AND k.link_status IN ('confirmed', 'suggested')
                 ORDER BY (k.link_status = 'confirmed') DESC, (k.source_variant_pk = '') DESC LIMIT 1) lk ON true
             WHERE {" AND ".join(where)}
             ORDER BY coalesce(sold.value, 0) DESC, p.title, p.key""",
        params,
        page,
        page_size,
    )


def transactions(
    *,
    store_ref=None,
    q=None,
    kind=None,
    status=None,
    date_from=None,
    date_to=None,
    page=1,
    page_size=25,
) -> dict:
    params: dict = {}
    where = [
        "t.removed_at IS NULL",
        _store_clause("t", store_ref, params),
        *_dates("t.processed_at", date_from, date_to, params),
    ]
    like = _like(q)
    if like:
        params["q"] = like
        where.append("(o.name ILIKE %(q)s OR o.contact_name ILIKE %(q)s OR t.gateway ILIKE %(q)s)")
    if kind:
        params["kind"] = kind
        where.append("t.kind = %(kind)s")
    if status:
        params["status"] = status
        where.append("t.status = %(status)s")
    result = paged(
        f"""SELECT t.key, t.order_key, o.name AS order_name, o.contact_name, t.kind, t.status,
                   t.gateway, t.payment_method, t.amount, t.currency, t.processed_at,
                   t.gateway_verified, {_accepted_column()},
                   ('{v.SOURCE}:' || t.order_key) AS sale_key,
                   count(*) OVER () AS _total
              FROM src_shopify.transaction t
              LEFT JOIN src_shopify."order" o ON o.key = t.order_key
             WHERE {" AND ".join(where)}
             ORDER BY t.processed_at DESC NULLS LAST, t.key""",
        params,
        page,
        page_size,
    )
    result["summary"] = rows(
        f"""SELECT t.kind, t.status, count(*)::int AS records, coalesce(sum(t.amount), 0) AS amount
              FROM src_shopify.transaction t
              LEFT JOIN src_shopify."order" o ON o.key = t.order_key
             WHERE {" AND ".join(where)}
             GROUP BY 1, 2 ORDER BY 1, 2""",
        params,
    )
    return result


def checkouts(
    *, store_ref=None, q=None, date_from=None, date_to=None, page=1, page_size=25
) -> dict:
    params: dict = {}
    where = [
        "c.removed_at IS NULL",
        _store_clause("c", store_ref, params),
        *_dates("c.source_created_at", date_from, date_to, params),
    ]
    like = _like(q)
    if like:
        params["q"] = like
        where.append(
            "(c.contact_name ILIKE %(q)s OR c.contact_email ILIKE %(q)s OR c.contact_phone ILIKE %(q)s)"
        )
    return paged(
        f"""SELECT c.key,
                   coalesce(nullif(c.contact_name, ''),
                            nullif(trim(concat_ws(' ', sc.first_name, sc.last_name)), '')) AS contact_name,
                   c.currency, c.total_price, c.lines,
                   c.source_created_at AS created_at, c.completed_at,
                   CASE WHEN c.completed_at IS NOT NULL THEN 'recovered' ELSE 'abandoned' END AS state,
                   c.opportunity_id, r.customer_id, cu.full_name AS customer_name,
                   count(*) OVER () AS _total
              FROM src_shopify.abandoned_checkout c
              LEFT JOIN crm.external_reference r
                ON r.system = '{v.SOURCE}' AND r.reference_type = 'customer_account'
               AND r.external_id = c.customer_key AND c.customer_key <> '' AND r.status = 'active'
              LEFT JOIN crm.customer cu ON cu.id = r.customer_id
              LEFT JOIN src_shopify.customer sc ON sc.key = c.customer_key AND c.customer_key <> ''
             WHERE {" AND ".join(where)}
             ORDER BY c.source_created_at DESC NULLS LAST, c.key""",
        params,
        page,
        page_size,
    )


def discounts(*, store_ref=None, page=1, page_size=25) -> dict:
    params: dict = {}
    where = ["d.removed_at IS NULL", _store_clause("d", store_ref, params)]
    oparams: dict = {}
    owhere = _store_clause("o", store_ref, oparams)
    used = {
        r["code"].lower(): r
        for r in rows(
            f"""SELECT c.code, count(*)::int AS orders, coalesce(sum(o.total_discounts), 0) AS value
                  FROM src_shopify."order" o
                 CROSS JOIN LATERAL jsonb_array_elements_text(o.discount_codes::jsonb) AS c(code)
                 WHERE o.removed_at IS NULL AND {owhere}
                 GROUP BY c.code""",
            oparams,
        )
    }
    result = paged(
        f"""SELECT d.key, d.code, d.value, d.value_type, d.discount_type, d.status, d.times_used,
                   d.usage_limit, d.once_per_customer, d.minimum_requirement, d.starts_at, d.ends_at,
                   count(*) OVER () AS _total
              FROM src_shopify.discount d
             WHERE {" AND ".join(where)}
             ORDER BY d.starts_at DESC NULLS LAST, d.code""",
        params,
        page,
        page_size,
    )
    listed = set()
    for row in result["results"]:
        stats = used.get((row["code"] or "").lower())
        listed.add((row["code"] or "").lower())
        row["orders"] = stats["orders"] if stats else 0
        row["order_discount_value"] = stats["value"] if stats else 0
    known = {
        (r["code"] or "").lower()
        for r in rows(
            f"SELECT d.code FROM src_shopify.discount d WHERE {' AND '.join(where)}", params
        )
    }
    # Codes used on orders but absent from the discounts export (kept on the order only).
    result["codes_not_exported"] = sorted(
        (
            {"code": r["code"], "orders": r["orders"], "order_discount_value": r["value"]}
            for key, r in used.items()
            if key not in known
        ),
        key=lambda r: (-r["orders"], r["code"]),
    )
    return result
