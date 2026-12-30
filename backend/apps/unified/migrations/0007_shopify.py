# ruff: noqa: E501, S608  -- SQL is built only from module constants, never input.
"""Shopify in the unified views (B049 / T037 §5.7, owner prompt "B049 - Shopify Commerce
Integration", 2026-12-30). PREPARED, NOT APPLIED. Apply after unified.0006, crm.0011 and
shopify.0002.

Ten views are redefined in place (CREATE OR REPLACE VIEW; same columns, names, order and types),
each keeping its current body and gaining one Shopify branch:
- `sale` and `payment` (on the 0005 bodies, re-wrapped exactly as 0006 does: merge read-through
  and UAT cleanup), `sale_line`, `sale_event` (on 0005), `customer_360` (abandoned checkouts of a
  linked Shopify customer, re-wrapped as 0006), `sale_contact` and `channel_product_detail` (on
  0002), `channel_product` (on 0003), `channel_variant` and `product_media` (on 0001).

Keys: sale `shopify:<store_ref>:<order_id>`, payment `shopify:payment:<store_ref>:<transaction_id>`,
line `shopify:line:<store_ref>:<line_id>`, product `shopify:<store_ref>:<product_id>`, variant
`shopify:<store_ref>:<variant_id>`.

Derived order status (crm.0011 maps it): cancelled (cancelled_at set), refunded (financial status
refunded), delivered (fulfilment status fulfilled and every successful fulfilment carrier-confirmed
delivered: the only confirmed sale, owner decision 2026-12-30), else fulfilled /
partially_fulfilled / unfulfilled (open). Net amount = current total + successful refunds (the
order after edits, before refunds; refunds stay separate payment records). Payment records:
Shopify sale, capture and refund transactions (authorisations and voids are not money).

Without Shopify data every view returns exactly the rows it returned before. Reverse restores
the previous definitions.
"""

import importlib

from django.db import migrations

M1 = importlib.import_module("apps.unified.migrations.0001_views")
M2 = importlib.import_module("apps.unified.migrations.0002_detail_views")
M3 = importlib.import_module("apps.unified.migrations.0003_catalogue_currency_unknown")
M5 = importlib.import_module("apps.unified.migrations.0005_native_sales")
M6 = importlib.import_module("apps.unified.migrations.0006_merged_customer_read_through")

ORIGINAL_1 = dict(M1.VIEWS)
ORIGINAL_2 = dict(M2.VIEWS)


def _replace(sql: str) -> str:
    return sql.replace("CREATE VIEW", "CREATE OR REPLACE VIEW", 1)


def _insert_before(sql: str, marker: str, branch: str) -> str:
    if sql.count(marker) != 1:
        raise ValueError(marker)
    return sql.replace(marker, branch + marker, 1)


# --- sales ---------------------------------------------------------------------------------------
SALE_BRANCH = """
  UNION ALL
  SELECT ('shopify:' || o.key)::text,
         'shopify'::text, 'shopify'::text, o.key::text,
         nullif(o.name, '')::text,
         coalesce(ea.customer_id, ec.customer_id),
         coalesce(o.processed_at, o.source_created_at),
         (coalesce(o.processed_at, o.source_created_at) AT TIME ZONE 'Africa/Cairo')::date,
         nullif(o.currency, '')::text,
         coalesce(o.total_line_items_price, o.subtotal_price)::numeric,
         o.total_discounts::numeric,
         o.total_shipping::numeric,
         (coalesce(o.current_total_price, o.total_price) + coalesce(rf.refunded, 0))::numeric(14,2),
         NULL::numeric,
         (CASE WHEN o.cancelled_at IS NOT NULL THEN 'cancelled'
               WHEN o.financial_status = 'refunded' THEN 'refunded'
               WHEN o.fulfillment_status = 'fulfilled' AND ff.shipped > 0 AND ff.delivered = ff.shipped THEN 'delivered'
               WHEN o.fulfillment_status = 'fulfilled' THEN 'fulfilled'
               WHEN o.fulfillment_status = 'partial' THEN 'partially_fulfilled'
               ELSE 'unfulfilled' END)::text,
         nullif(o.financial_status, '')::varchar,
         nullif(o.payment_method, '')::text,
         coalesce(nullif(ff.latest, ''), nullif(o.fulfillment_status, ''), 'unfulfilled')::text,
         NULL::text,
         o.removed_at,
         o.synced_at
    FROM src_shopify."order" o
    LEFT JOIN crm.external_reference ea
      ON ea.system = 'shopify' AND ea.reference_type = 'customer_account'
     AND o.customer_key <> '' AND ea.external_id = o.customer_key AND ea.status = 'active'
    LEFT JOIN crm.external_reference ec
      ON ec.system = 'shopify' AND ec.reference_type = 'order_contact'
     AND ec.external_id = o.key AND ec.status = 'active'
    LEFT JOIN LATERAL (
      SELECT sum(t.amount) AS refunded FROM src_shopify.transaction t
       WHERE t.order_key = o.key AND t.kind = 'refund' AND t.status = 'success') rf ON true
    LEFT JOIN LATERAL (
      SELECT count(*) FILTER (WHERE f.status = 'success') AS shipped,
             count(*) FILTER (WHERE f.status = 'success' AND f.shipment_status = 'delivered') AS delivered,
             (array_agg(coalesce(nullif(f.shipment_status, ''), f.status)
                ORDER BY f.source_updated_at DESC NULLS LAST, f.key DESC))[1] AS latest
        FROM src_shopify.fulfillment f WHERE f.order_key = o.key) ff ON true"""

PAYMENT_BRANCH = """
  UNION ALL
  SELECT ('shopify:payment:' || t.key)::text,
         ('shopify:' || t.order_key)::text,
         'shopify'::text, 'shopify'::text, t.order_key::text,
         (CASE WHEN t.kind = 'refund' THEN 'refund' ELSE 'payment' END)::text,
         nullif(t.status, '')::varchar,
         t.amount::numeric, nullif(t.currency, '')::text, nullif(t.payment_method, '')::text,
         t.shopify_id::text,
         t.processed_at, (t.processed_at AT TIME ZONE 'Africa/Cairo')::date,
         t.removed_at
    FROM src_shopify.transaction t
   WHERE t.kind IN ('sale', 'capture', 'refund')"""

SALE_LINE_BRANCH = """
UNION ALL
SELECT ('shopify:line:' || l.key)::text,
       ('shopify:' || l.order_key)::text,
       'shopify'::text, 'shopify'::text,
       CASE WHEN l.product_id IS NOT NULL THEN 'shopify:' || s.ref || ':' || l.product_id::text END,
       CASE WHEN l.variant_id IS NOT NULL THEN 'shopify:' || s.ref || ':' || l.variant_id::text END,
       pl.master_product_id,
       l.title::text, NULL::text, nullif(l.sku, '')::text,
       l.quantity::integer, l.price::numeric,
       (coalesce(l.price, 0) * l.quantity - coalesce(l.total_discount, 0))::numeric,
       NULL::jsonb, l.removed_at
  FROM src_shopify.order_line l
  JOIN public.shopify_store s ON s.id = l.store_id
  LEFT JOIN LATERAL (
    SELECT x.master_product_id FROM crm.channel_product_link x
     WHERE x.channel_code = 'shopify' AND x.link_status = 'confirmed'
       AND x.source_product_pk = s.ref || ':' || l.product_id::text
       AND x.source_variant_pk IN ('', coalesce(s.ref || ':' || l.variant_id::text, ''))
     ORDER BY (x.source_variant_pk = '') LIMIT 1) pl ON true"""

SALE_EVENT_BRANCH = """
UNION ALL
SELECT ('shopify:event:' || o.key || ':' || x.kind)::text,
       ('shopify:' || o.key)::text,
       'shopify'::text,
       x.kind::text, NULL::text, NULL::text, NULL::text, x.at
  FROM src_shopify."order" o
 CROSS JOIN LATERAL (VALUES
   ('placed', coalesce(o.processed_at, o.source_created_at)),
   ('paid', (SELECT min(t.processed_at) FROM src_shopify.transaction t
              WHERE t.order_key = o.key AND t.kind IN ('sale', 'capture') AND t.status = 'success')),
   ('fulfilled', (SELECT min(f.source_created_at) FROM src_shopify.fulfillment f
                   WHERE f.order_key = o.key AND f.status = 'success')),
   ('delivered', (SELECT max(f.source_updated_at) FROM src_shopify.fulfillment f
                   WHERE f.order_key = o.key AND f.status = 'success' AND f.shipment_status = 'delivered')),
   ('cancelled', o.cancelled_at),
   ('refunded', (SELECT min(t.processed_at) FROM src_shopify.transaction t
                  WHERE t.order_key = o.key AND t.kind = 'refund' AND t.status = 'success'))
 ) AS x(kind, at)
 WHERE x.at IS NOT NULL"""

CUSTOMER_360_BRANCH = """
UNION ALL
SELECT r.customer_id, coalesce(c.source_created_at, c.synced_at), 'abandoned_checkout'::text,
       'shopify'::text, 'shopify'::text, ('shopify:checkout:' || c.key)::text,
       (CASE WHEN c.completed_at IS NOT NULL THEN 'recovered' ELSE 'abandoned' END)::varchar,
       c.total_price::numeric, false
  FROM src_shopify.abandoned_checkout c
  JOIN crm.external_reference r
    ON r.system = 'shopify' AND r.reference_type = 'customer_account'
   AND c.customer_key <> '' AND r.external_id = c.customer_key AND r.status = 'active'
 WHERE c.removed_at IS NULL"""

SALE_CONTACT_BRANCH = """
UNION ALL
SELECT ('shopify:' || o.key)::text,
       'shopify'::text,
       nullif(o.contact_name, ''), nullif(o.contact_phone, ''), nullif(o.contact_email, ''),
       nullif(o.shipping_province, ''), nullif(o.shipping_city, ''),
       nullif(o.shipping_address1, ''), nullif(o.shipping_address2, ''),
       nullif(o.shipping_country, ''),
       nullif(o.note, '')
  FROM src_shopify."order" o"""

# --- catalogue -----------------------------------------------------------------------------------
_NAME_AR = "CASE WHEN p.title ~ '[\u0600-\u06ff]' THEN nullif(p.title, '') END"
_NAME_EN = "CASE WHEN p.title !~ '[\u0600-\u06ff]' THEN nullif(p.title, '') END"

CHANNEL_PRODUCT_BRANCH = f"""
UNION ALL
SELECT ('shopify:' || p.key)::text,
       'shopify'::text,
       p.key::text,
       nullif(p.handle, ''),
       {_NAME_AR},
       {_NAME_EN},
       nullif(p.product_type, ''),
       nullif(p.product_type, ''),
       NULL::text,
       NULL::boolean,
       NULL::integer,
       NULL::text,
       jsonb_strip_nulls(jsonb_build_object('vendor', nullif(p.vendor, ''))),
       nullif(p.status, ''),
       CASE WHEN p.removed_at IS NOT NULL THEN 'deleted'
            WHEN p.status = 'active' THEN 'active' ELSE 'hidden' END,
       nullif(s.currency, ''),
       v.price_min, v.price_max,
       false,
       (p.status = 'active' AND coalesce(v.priced > 0, false)),
       CASE WHEN coalesce(v.tracked, 0) = 0 THEN 'not_tracked'
            WHEN v.available_qty > 0 THEN 'in_stock' ELSE 'out_of_stock' END,
       v.available_qty,
       false,
       coalesce(v.variants, 0),
       l.master_product_id,
       p.source_updated_at,
       p.removed_at,
       p.synced_at
  FROM src_shopify.product p
  JOIN public.shopify_store s ON s.id = p.store_id
  LEFT JOIN (
    SELECT x.product_key,
           count(*)::integer AS variants,
           (count(*) FILTER (WHERE x.price > 0))::integer AS priced,
           min(x.price) FILTER (WHERE x.price > 0) AS price_min,
           max(x.price) FILTER (WHERE x.price > 0) AS price_max,
           (count(*) FILTER (WHERE x.inventory_tracked))::integer AS tracked,
           (sum(x.inventory_quantity) FILTER (WHERE x.inventory_tracked))::integer AS available_qty
      FROM src_shopify.variant x
     WHERE x.removed_at IS NULL
     GROUP BY x.product_key) v ON v.product_key = p.key
  LEFT JOIN crm.channel_product_link l
    ON l.channel_code = 'shopify' AND l.source_product_pk = p.key
   AND l.source_variant_pk = '' AND l.link_status = 'confirmed'"""

CHANNEL_PRODUCT_DETAIL_BRANCH = """
UNION ALL
SELECT ('shopify:' || p.key)::text,
       'shopify'::text,
       NULL::text, NULL::text, NULL::text, NULL::text,
       CASE WHEN p.description ~ '[\u0600-\u06ff]' THEN nullif(p.description, '') END,
       CASE WHEN p.description !~ '[\u0600-\u06ff]' THEN nullif(p.description, '') END,
       NULL::text, NULL::text, NULL::text, NULL::text, NULL::text, NULL::text,
       NULL::numeric, NULL::numeric, NULL::numeric, NULL::numeric,
       NULL::text,
       CASE WHEN jsonb_typeof(p.tags) = 'array' THEN p.tags ELSE '[]'::jsonb END
  FROM src_shopify.product p"""

CHANNEL_VARIANT_BRANCH = """
UNION ALL
SELECT ('shopify:' || v.key)::text,
       ('shopify:' || v.product_key)::text,
       'shopify'::text,
       v.key::text,
       v.options,
       nullif(v.sku, ''),
       v.position,
       CASE WHEN v.price > 0 THEN v.price END,
       CASE WHEN NOT v.inventory_tracked THEN 'not_tracked'
            WHEN v.inventory_quantity > 0 THEN 'in_stock' ELSE 'out_of_stock' END,
       CASE WHEN v.inventory_tracked THEN v.inventory_quantity END,
       false,
       l.master_product_id,
       v.removed_at
  FROM src_shopify.variant v
  LEFT JOIN crm.channel_product_link l
    ON l.channel_code = 'shopify' AND l.source_product_pk = v.product_key
   AND l.source_variant_pk = v.key AND l.link_status = 'confirmed'"""

PRODUCT_MEDIA_BRANCH = """
  UNION ALL
  SELECT ('shopify:image:' || m.key)::text, 'shopify'::text,
         ('shopify:' || m.product_key)::text, NULL::text,
         'image_2d'::text, (CASE WHEN m.position = 1 THEN 'primary' ELSE 'gallery' END)::text,
         m.src::text, m.position, nullif(m.alt, '')::text, NULL::text, m.removed_at
    FROM src_shopify.media m
   WHERE m.src <> ''"""

# --- assembled -----------------------------------------------------------------------------------
SALE_INNER = _insert_before(M5.FORWARD[0], "\n)\nSELECT b.sale_key", SALE_BRANCH)
PAYMENT_INNER = _insert_before(M5.FORWARD[2], "\n)\nSELECT b.payment_key", PAYMENT_BRANCH)
CUSTOMER_360_INNER = M5.FORWARD[3] + CUSTOMER_360_BRANCH

SALE = M6.wrap(
    SALE_INNER,
    "sale",
    M6.SALE_COLUMNS,
    {"customer_id": M6.MERGED_CUSTOMER, "is_test": M6.cleaned("sale", "sale_key")},
    M6.MERGED_JOIN,
)
PAYMENT = M6.wrap(
    PAYMENT_INNER, "payment", M6.PAYMENT_COLUMNS, {"is_test": M6.cleaned("sale", "sale_key")}
)
CUSTOMER_360 = M6.read_through(CUSTOMER_360_INNER, "customer_360", M6.CUSTOMER_360_COLUMNS)
SALE_LINE = M5.FORWARD[1] + SALE_LINE_BRANCH
SALE_EVENT = M5.FORWARD[4] + SALE_EVENT_BRANCH
SALE_CONTACT = _replace(ORIGINAL_2["sale_contact"]) + SALE_CONTACT_BRANCH
CHANNEL_PRODUCT_DETAIL = (
    _replace(ORIGINAL_2["channel_product_detail"]) + CHANNEL_PRODUCT_DETAIL_BRANCH
)
CHANNEL_PRODUCT = M3.FORWARD.rstrip() + CHANNEL_PRODUCT_BRANCH
CHANNEL_VARIANT = _replace(ORIGINAL_1["channel_variant"]) + CHANNEL_VARIANT_BRANCH
PRODUCT_MEDIA = _insert_before(
    _replace(ORIGINAL_1["product_media"]), "\n)\nSELECT b.media_key", PRODUCT_MEDIA_BRANCH
)

FORWARD = [
    SALE,
    PAYMENT,
    SALE_LINE,
    SALE_EVENT,
    SALE_CONTACT,
    CUSTOMER_360,
    CHANNEL_PRODUCT,
    CHANNEL_PRODUCT_DETAIL,
    CHANNEL_VARIANT,
    PRODUCT_MEDIA,
]
REVERSE = [
    _replace(ORIGINAL_1["product_media"]),
    _replace(ORIGINAL_1["channel_variant"]),
    _replace(ORIGINAL_2["channel_product_detail"]),
    M3.FORWARD,
    M6.FORWARD[3],
    _replace(ORIGINAL_2["sale_contact"]),
    M5.FORWARD[4],
    M5.FORWARD[1],
    M6.FORWARD[1],
    M6.FORWARD[0],
]


class Migration(migrations.Migration):
    dependencies = [
        ("unified", "0006_merged_customer_read_through"),
        ("crm", "0011_shopify_channel"),
        ("shopify", "0002_integrity_and_seed"),
    ]

    operations = [migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE)]
