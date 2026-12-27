# ruff: noqa: E501
"""Order timeline retention (owner prompt "CRM Customer Retention and Source Deletion Protection",
2026-12-18): an order removed at the source keeps its status history.

`unified.sale_event` hid the events of Kent Fine Touch orders whose event rows were removed at the
source, and the placed/paid/cancelled/refunded dates of Kent WNL orders removed at the source.
Under the retention policy an order removed from a website stays in the CRM with its last known
values (finance.py), so its timeline (the evidence of payment, cancellation and refund dates) is
kept too. The order itself is flagged `removed_at_source` in unified.sale.

Impact: one view redefined in place (CREATE OR REPLACE VIEW, same columns and types; no dependent
view). No table, row, permission, constraint, index, function or trigger is created, changed or
removed; no business data is read or written. Reverse restores the previous definition exactly.

Status: APPLIED in production (status correction 2026-12-18, read-only check of django_migrations;
recorded here 2026-12-27). Originally prepared, not applied.
"""

from django.db import migrations

FORWARD = """
CREATE OR REPLACE VIEW unified.sale_event AS
SELECT 'kent_fine_touch:event:' || e.id::text AS event_key,
       'kent_fine_touch:' || e.order_id::text AS sale_key,
       'kent_fine_touch'::text AS channel_code,
       e.kind AS event_kind,
       nullif(e.before, '') AS value_before,
       nullif(e.after, '') AS value_after,
       nullif(e.role, '') AS actor_role,
       e.created_at AS occurred_at
  FROM src_kent_fine_touch.order_event e
UNION ALL
SELECT 'kent_wnl:event:' || o.id::text || ':' || x.kind,
       'kent_wnl:' || o.id::text,
       'kent_wnl'::text,
       x.kind, NULL::text, NULL::text, NULL::text, x.at
  FROM src_kent_wnl."order" o
 CROSS JOIN LATERAL (VALUES ('placed', o.created_at), ('paid', o.paid_at),
                            ('cancelled', o.cancelled_at), ('refunded', o.refunded_at)) AS x(kind, at)
 WHERE x.at IS NOT NULL"""

REVERSE = """
CREATE OR REPLACE VIEW unified.sale_event AS
SELECT 'kent_fine_touch:event:' || e.id::text AS event_key,
       'kent_fine_touch:' || e.order_id::text AS sale_key,
       'kent_fine_touch'::text AS channel_code,
       e.kind AS event_kind,
       nullif(e.before, '') AS value_before,
       nullif(e.after, '') AS value_after,
       nullif(e.role, '') AS actor_role,
       e.created_at AS occurred_at
  FROM src_kent_fine_touch.order_event e
 WHERE e.sync_deleted_at IS NULL
UNION ALL
SELECT 'kent_wnl:event:' || o.id::text || ':' || x.kind,
       'kent_wnl:' || o.id::text,
       'kent_wnl'::text,
       x.kind, NULL::text, NULL::text, NULL::text, x.at
  FROM src_kent_wnl."order" o
 CROSS JOIN LATERAL (VALUES ('placed', o.created_at), ('paid', o.paid_at),
                            ('cancelled', o.cancelled_at), ('refunded', o.refunded_at)) AS x(kind, at)
 WHERE o.sync_deleted_at IS NULL AND x.at IS NOT NULL"""


class Migration(migrations.Migration):
    dependencies = [("unified", "0003_catalogue_currency_unknown")]

    operations = [migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE)]
