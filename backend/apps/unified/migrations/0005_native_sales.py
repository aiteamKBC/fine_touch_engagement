# ruff: noqa: E501
"""Native Engagement Center sales in the unified views (B041 / T029, owner prompt "Complete
Business Capability Implementation", 2026-12-27).

Five views redefined in place (CREATE OR REPLACE VIEW, same columns, names and types: every new
branch casts to the live column types, checked read-only on 2026-12-27). Each view keeps its
existing branches unchanged and gains one source:

- unified.sale: native orders (`engagement_center:<order id>`, channel NULL, source
  `engagement_center`). Statuses map through crm.channel_status_map (orders.0002): delivered and
  completed orders are confirmed sales (Option A, as website orders). The payment summary is
  computed from the payment ledger (paid / partially_paid / unpaid / refunded); order creation is
  never a payment.
- unified.sale_line: native order lines with their product and price snapshots.
- unified.payment: native payment records (`recorded`, `verified`, `voided`) and refunds
  (`refund_requested`, `refund_initiated`, `refund_completed`, `refund_cancelled`). Voided
  payments stay visible and are never collected; only completed refunds are confirmed refunds.
- unified.customer_360: native quotations, reservations and customer service cases (native
  orders already appear as sales).
- unified.sale_event: native order history (creation and status changes).

Every dashboard figure, drill-down, export, Customer 360 and the customer lifecycle use these
views through apps.business.finance, so native sales follow the same approved definitions.
Website and historical branches are byte-for-byte unchanged. Reverse restores the previous
definitions (0001 for sale, sale_line, payment, customer_360; 0004 for sale_event).

Depends on orders.0002 (tables and status rows). Apply only through the guarded procedure
(Engineering/ENVIRONMENTS.md §4) together with the orders migrations.
"""

import importlib

from django.db import migrations

M1 = importlib.import_module("apps.unified.migrations.0001_views")
M4 = importlib.import_module("apps.unified.migrations.0004_sale_event_retention")

ORIGINAL = dict(M1.VIEWS)

SALE_BRANCH = """
  UNION ALL
  SELECT ('engagement_center:' || o.id::text)::text,
         NULL::text, 'engagement_center'::text, o.id::text,
         o.number::text,
         o.customer_id,
         o.created_at,
         (o.created_at AT TIME ZONE 'Africa/Cairo')::date,
         o.currency::text,
         o.subtotal::numeric,
         o.discount_total::numeric,
         o.delivery_charge::numeric,
         o.total::numeric(14,2),
         NULL::numeric,
         o.status::text,
         (CASE WHEN np.collected > 0 AND np.refunded >= np.collected THEN 'refunded'
               WHEN np.collected >= o.total THEN 'paid'
               WHEN np.collected > 0 THEN 'partially_paid'
               ELSE 'unpaid' END)::varchar,
         np.method::text,
         o.status::text,
         NULL::text,
         NULL::timestamptz,
         NULL::timestamptz
    FROM public.orders_order o
    LEFT JOIN LATERAL (
      SELECT coalesce(sum(p.amount) FILTER (WHERE p.voided_at IS NULL), 0) AS collected,
             (array_agg(p.method ORDER BY p.received_at DESC, p.id DESC)
                FILTER (WHERE p.voided_at IS NULL))[1] AS method,
             (SELECT coalesce(sum(r.amount), 0) FROM public.orders_refund r
               WHERE r.order_id = o.id AND r.status = 'completed') AS refunded
        FROM public.orders_payment p WHERE p.order_id = o.id) np ON true
)
SELECT b.sale_key"""

PAYMENT_BRANCH = """
  UNION ALL
  SELECT ('engagement_center:payment:' || p.id::text)::text,
         ('engagement_center:' || p.order_id::text)::text,
         NULL::text, 'engagement_center'::text, p.order_id::text,
         'payment'::text,
         (CASE WHEN p.voided_at IS NOT NULL THEN 'voided'
               WHEN p.verified_at IS NOT NULL THEN 'verified' ELSE 'recorded' END)::varchar,
         p.amount::numeric, p.currency::text, p.method::text, nullif(p.reference, '')::text,
         p.received_at, (p.received_at AT TIME ZONE 'Africa/Cairo')::date,
         NULL::timestamptz
    FROM public.orders_payment p
  UNION ALL
  SELECT ('engagement_center:refund:' || r.id::text)::text,
         ('engagement_center:' || r.order_id::text)::text,
         NULL::text, 'engagement_center'::text, r.order_id::text,
         'refund'::text,
         ('refund_' || r.status)::varchar,
         r.amount::numeric, r.currency::text, r.method::text, nullif(r.reference, '')::text,
         coalesce(r.completed_at, r.requested_at),
         (coalesce(r.completed_at, r.requested_at) AT TIME ZONE 'Africa/Cairo')::date,
         NULL::timestamptz
    FROM public.orders_refund r
)
SELECT b.payment_key"""

SALE_LINE_BRANCH = """
UNION ALL
SELECT ('engagement_center:line:' || l.id::text)::text,
       ('engagement_center:' || l.order_id::text)::text,
       NULL::text, 'engagement_center'::text,
       nullif(l.product_key, '')::text, nullif(l.variant_key, '')::text, l.master_product_id,
       l.title::text, nullif(l.title_en, '')::text, nullif(l.sku, '')::text,
       l.quantity::integer, l.unit_price::numeric, l.line_total::numeric,
       NULL::jsonb, NULL::timestamptz
  FROM public.orders_order_line l"""

CUSTOMER_360_BRANCH = """
UNION ALL
SELECT q.customer_id, q.created_at, 'quotation'::text, NULL::text, 'engagement_center'::text,
       ('quotation:' || q.id::text)::text, q.status::varchar, q.total::numeric, false
  FROM public.orders_quotation q
UNION ALL
SELECT r.customer_id, r.created_at, 'reservation'::text, NULL::text, 'engagement_center'::text,
       ('reservation:' || r.id::text)::text, r.status::varchar, NULL::numeric, false
  FROM public.orders_reservation r
UNION ALL
SELECT c.customer_id, c.created_at, 'service_case'::text, NULL::text, 'engagement_center'::text,
       ('case:' || c.id::text)::text, c.status::varchar, NULL::numeric, false
  FROM public.orders_service_case c"""

SALE_EVENT_BRANCH = """
UNION ALL
SELECT ('engagement_center:event:' || e.id::text)::text,
       ('engagement_center:' || e.order_id::text)::text,
       NULL::text,
       (CASE WHEN e.kind = 'status' THEN 'status_changed' ELSE e.kind END)::text,
       nullif(e.from_status, '')::text, nullif(e.to_status, '')::text,
       NULL::text, e.occurred_at
  FROM public.orders_order_event e"""


def _replace(sql: str) -> str:
    return sql.replace("CREATE VIEW", "CREATE OR REPLACE VIEW", 1)


def _insert_before(sql: str, marker: str, branch: str) -> str:
    if sql.count(marker) != 1:
        raise ValueError(marker)
    return sql.replace(marker, branch, 1)


FORWARD = [
    _insert_before(_replace(ORIGINAL["sale"]), "\n)\nSELECT b.sale_key", SALE_BRANCH),
    _replace(ORIGINAL["sale_line"]) + SALE_LINE_BRANCH,
    _insert_before(_replace(ORIGINAL["payment"]), "\n)\nSELECT b.payment_key", PAYMENT_BRANCH),
    _replace(ORIGINAL["customer_360"]) + CUSTOMER_360_BRANCH,
    M4.FORWARD + SALE_EVENT_BRANCH,
]

REVERSE = [
    M4.FORWARD,
    _replace(ORIGINAL["customer_360"]),
    _replace(ORIGINAL["payment"]),
    _replace(ORIGINAL["sale_line"]),
    _replace(ORIGINAL["sale"]),
]


class Migration(migrations.Migration):
    dependencies = [
        ("unified", "0004_sale_event_retention"),
        ("orders", "0002_integrity_and_seed"),
    ]

    operations = [migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE)]
