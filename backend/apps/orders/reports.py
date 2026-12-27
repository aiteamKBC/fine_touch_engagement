# ruff: noqa: E501, S608
"""Sales operations, pipeline and employee reports (B041 §12; `business.view_reports`).

Financial figures of native sales come from the same facts as the dashboard
(apps.business.finance.facts_sql over unified.sale), so a figure here always equals the
dashboard's direct-sales figure for the same period, and its drill-down lists the same orders.
Pipeline and operations counts come from the operational records. No KPI is invented: every
figure is a count or sum of an approved definition (confirmed sale, collected, verified,
receivable, completed refund) or a plain count of open records.
"""

from __future__ import annotations

from datetime import date

from django.db import connection
from django.utils import timezone

from apps.business import finance
from apps.leads import vocabulary as lv
from apps.orders import vocabulary as v


def _rows(sql: str, params: dict) -> list[dict]:
    with connection.cursor() as cur:
        cur.execute(sql, params)
        names = [d.name for d in cur.description]
        return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]


def _one(sql: str, params: dict) -> dict:
    rows = _rows(sql, params)
    return rows[0] if rows else {}


def _period(alias: str, column: str) -> str:
    return (
        f"(%(date_from)s::date IS NULL OR {alias}.{column} >= %(date_from)s::date) AND "
        f"(%(date_to)s::date IS NULL OR {alias}.{column} <= %(date_to)s::date)"
    )


def _cairo_date(column: str) -> str:
    return f"({column} AT TIME ZONE 'Africa/Cairo')::date"


_DIRECT_FIGURES = """
  count(*)::int AS orders,
  coalesce(sum(f.net_amount), 0) AS order_value,
  (count(*) FILTER (WHERE f.financial_class = 'confirmed'))::int AS confirmed_sales,
  coalesce(sum(f.net_amount) FILTER (WHERE f.financial_class = 'confirmed'), 0) AS confirmed_sales_value,
  coalesce(sum(f.collected_amount) FILTER (WHERE f.financial_class = 'confirmed' AND f.collected_amount > 0), 0) AS completed_collected_value,
  coalesce(sum(f.verified_collected_amount) FILTER (WHERE f.financial_class = 'confirmed'), 0) AS completed_verified_value,
  coalesce(sum(f.receivable_amount) FILTER (WHERE f.financial_class = 'confirmed'), 0) AS receivables_value,
  (count(*) FILTER (WHERE f.financial_class = 'cancelled'))::int AS cancelled,
  (count(*) FILTER (WHERE f.financial_class = 'open'))::int AS open_orders,
  coalesce(sum(f.net_amount) FILTER (WHERE f.financial_class = 'open'), 0) AS open_value"""


def employee_sales(*, date_from: date | None, date_to: date | None) -> list[dict]:
    """Native sales per responsible employee (attribution: the order's responsible employee)."""
    params = {"date_from": date_from, "date_to": date_to}
    return _rows(
        f"""SELECT o.responsible_id::text AS employee_id, u.full_name AS employee_name, {_DIRECT_FIGURES}
              FROM {finance.facts_sql()} f
              JOIN public.orders_order o ON f.sale_key = 'engagement_center:' || o.id::text
              JOIN public.accounts_user u ON u.id = o.responsible_id
             WHERE f.source_system = '{finance.NATIVE}' AND {_period("f", "sale_date")}
             GROUP BY 1, 2 ORDER BY confirmed_sales_value DESC, 2""",
        params,
    )


def channel_sales(*, date_from: date | None, date_to: date | None) -> list[dict]:
    """Native sales per sales channel where the employee made the sale."""
    params = {"date_from": date_from, "date_to": date_to}
    return _rows(
        f"""SELECT o.sales_channel, {_DIRECT_FIGURES}
              FROM {finance.facts_sql()} f
              JOIN public.orders_order o ON f.sale_key = 'engagement_center:' || o.id::text
             WHERE f.source_system = '{finance.NATIVE}' AND {_period("f", "sale_date")}
             GROUP BY 1 ORDER BY confirmed_sales_value DESC, 1""",
        params,
    )


def direct_totals(*, date_from: date | None, date_to: date | None) -> dict:
    params = {"date_from": date_from, "date_to": date_to}
    return _one(
        f"""SELECT {_DIRECT_FIGURES} FROM {finance.facts_sql()} f
             WHERE f.source_system = '{finance.NATIVE}' AND {_period("f", "sale_date")}""",
        params,
    )


def pipeline(*, date_from: date | None, date_to: date | None) -> dict:
    """Opportunities by stage (open) and by outcome (closed in the period), lost reasons,
    quotation outcomes and conversion counts (no rate is invented: counts only)."""
    params = {"date_from": date_from, "date_to": date_to}
    stages = _rows(
        """SELECT o.stage, count(*)::int AS opportunities, coalesce(sum(o.estimated_value), 0) AS estimated_value
             FROM public.leads_opportunity o WHERE o.status = 'open' AND NOT o.is_test
            GROUP BY 1 ORDER BY 1""",
        params,
    )
    closed = _one(
        f"""SELECT (count(*) FILTER (WHERE o.status = 'won'))::int AS won,
                   (count(*) FILTER (WHERE o.status = 'lost'))::int AS lost
              FROM public.leads_opportunity o
             WHERE o.status IN ('won', 'lost') AND NOT o.is_test
               AND (%(date_from)s::date IS NULL OR {_cairo_date("o.closed_at")} >= %(date_from)s::date)
               AND (%(date_to)s::date IS NULL OR {_cairo_date("o.closed_at")} <= %(date_to)s::date)""",
        params,
    )
    lost = _rows(
        f"""SELECT o.lost_reason AS reason, count(*)::int AS opportunities
              FROM public.leads_opportunity o
             WHERE o.status = 'lost' AND NOT o.is_test
               AND (%(date_from)s::date IS NULL OR {_cairo_date("o.closed_at")} >= %(date_from)s::date)
               AND (%(date_to)s::date IS NULL OR {_cairo_date("o.closed_at")} <= %(date_to)s::date)
             GROUP BY 1 ORDER BY 2 DESC""",
        params,
    )
    quotes = _rows(
        f"""SELECT q.status, count(*)::int AS quotations, coalesce(sum(q.total), 0) AS value
              FROM public.orders_quotation q
             WHERE (%(date_from)s::date IS NULL OR {_cairo_date("q.created_at")} >= %(date_from)s::date)
               AND (%(date_to)s::date IS NULL OR {_cairo_date("q.created_at")} <= %(date_to)s::date)
             GROUP BY 1 ORDER BY 1""",
        params,
    )
    return {
        "open_by_stage": stages,
        "closed": closed,
        "lost_reasons": lost,
        "quotations_by_status": quotes,
        "stages": list(lv.STAGES),
        "lost_reason_codes": list(lv.LOST_REASONS),
    }


def operations() -> dict:
    """Open work across the company right now (counts of operational records)."""
    now = timezone.now()
    params = {"now": now}
    return _one(
        f"""SELECT
          (SELECT count(*) FROM public.leads_opportunity o WHERE o.status = 'open' AND NOT o.is_test)::int AS open_opportunities,
          (SELECT count(*) FROM public.leads_opportunity o WHERE o.status = 'open' AND NOT o.is_test
              AND o.follow_up_due_at < %(now)s AND o.follow_up_done_at IS NULL)::int AS overdue_follow_ups,
          (SELECT count(*) FROM public.orders_quotation q WHERE q.status IN ('draft', 'sent', 'accepted'))::int AS open_quotations,
          (SELECT count(*) FROM public.orders_quotation q WHERE q.status = 'sent' AND q.valid_until < (%(now)s AT TIME ZONE 'Africa/Cairo')::date)::int AS quotations_past_validity,
          (SELECT count(*) FROM public.orders_reservation r WHERE r.status IN ('inquiry', 'requested', 'confirmed'))::int AS active_reservations,
          (SELECT count(*) FROM public.orders_order o WHERE o.status IN ({", ".join(f"'{s}'" for s in v.ORDER_AWAITING_FULFILMENT)}))::int AS orders_awaiting_fulfilment,
          (SELECT count(*) FROM public.orders_order o WHERE o.status IN ('delivery_failed', 'delivery_postponed'))::int AS delivery_exceptions,
          (SELECT count(*) FROM public.orders_payment p WHERE p.voided_at IS NULL AND p.verified_at IS NULL)::int AS payments_to_verify,
          (SELECT count(*) FROM public.orders_refund r WHERE r.status IN ('requested', 'initiated'))::int AS refunds_pending,
          (SELECT count(*) FROM public.orders_service_case c WHERE c.status IN ('open', 'in_progress', 'waiting_customer'))::int AS unresolved_cases,
          (SELECT count(*) FROM public.orders_service_case c WHERE c.status IN ('open', 'in_progress', 'waiting_customer')
              AND c.priority IN ('high', 'urgent'))::int AS urgent_cases,
          (SELECT count(*) FROM public.orders_service_case c WHERE c.status IN ('open', 'in_progress', 'waiting_customer')
              AND c.due_at < %(now)s)::int AS overdue_cases""",
        params,
    )


def acquisition(*, date_from: date | None, date_to: date | None) -> list[dict]:
    """New CRM customers in the period by recorded acquisition source (`unknown` when none)."""
    params = {"date_from": date_from, "date_to": date_to}
    return _rows(
        f"""SELECT coalesce(nullif(p.acquisition_channel, ''), 'unknown') AS acquisition_channel,
                   count(*)::int AS customers
              FROM crm.customer c
              LEFT JOIN public.business_customer_profile p ON p.customer_id = c.id
             WHERE c.status <> 'merged'
               AND (%(date_from)s::date IS NULL OR {_cairo_date("c.created_at")} >= %(date_from)s::date)
               AND (%(date_to)s::date IS NULL OR {_cairo_date("c.created_at")} <= %(date_to)s::date)
             GROUP BY 1 ORDER BY 2 DESC""",
        params,
    )
