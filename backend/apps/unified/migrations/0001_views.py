# ruff: noqa: E501
"""M6: unified read views, schema `unified` (B040 / T028, approved by the owner 2026-12-15).

Views only: no data of their own, nothing is copied. Every view carries `channel_code` (NULL
where a record has no channel: historical sales, CRM-only customers, company-wide calls; D14,
D16), so the Global Channel Selector filters every module with one predicate:
`channel = 'all'` → no filter; otherwise `channel_code = :channel`
(`unified.master_catalogue`: `:channel = ANY (channel_codes)`).

Rules applied (B040 decisions):
- D6: unified order/payment statuses come from crm.channel_status_map; the original status is
  always returned beside it; an unmapped value is `unknown` (listed in unified.unmapped_status).
- D7: `is_test` marks records staff confirmed as tests (crm.confirmed_test_record); business
  reporting selectors exclude them.
- D12: order value (`net_amount`), confirmed sale (`is_confirmed_sale`, from the status map;
  `confirmation_decided = false` when the owner has not decided a status), collected payments
  (unified.payment `is_collected`), refunds (`kind = 'refund'`) and returns
  (`order_status = 'returned'`) are separate columns, never one number.
- D14: historical sales are in every consolidated view with `source_system =
  'historical_import'` and no channel.
- Reporting price is the order-line price, never a catalogue price.
- Contact details stay in the mirrors (identity resolution) and the CRM customer; the views
  expose CRM customer keys, not channel contact data (D9 data minimisation).

Reverse drops the views and helper functions, then the schema with RESTRICT.
"""

from django.db import migrations

_PATH = "SET search_path = pg_catalog, pg_temp"

FUNCTIONS = [
    # Absolute media URL: absolute URLs are kept; a relative path is prefixed with the channel's
    # media base URL (sync.source.media_base_url); NULL while no base URL is configured (E2).
    rf"""
CREATE FUNCTION unified.resolve_media_url(p_path text, p_base text)
RETURNS text LANGUAGE sql IMMUTABLE {_PATH} AS $$
  SELECT CASE
    WHEN p_path IS NULL OR btrim(p_path) = '' THEN NULL
    WHEN p_path ~* '^https?://' THEN p_path
    WHEN p_base IS NULL OR p_base = '' THEN NULL
    ELSE rtrim(p_base, '/') || '/' || ltrim(p_path, '/')
  END
$$""",
    rf"""
CREATE FUNCTION unified.media_storage_provider(p_path text, p_url text)
RETURNS text LANGUAGE sql IMMUTABLE {_PATH} AS $$
  SELECT CASE
    WHEN p_url IS NULL THEN 'unresolved'
    WHEN p_url ~* '^https?://cdn\.shopify\.com/' THEN 'shopify_cdn'
    WHEN p_url ~* '^https?://[^/]+\.supabase\.co/' THEN 'supabase'
    WHEN p_path !~* '^https?://' THEN 'channel_storage'
    ELSE 'other'
  END
$$""",
]

VIEWS = [
    # --- Channel Selector ------------------------------------------------------------------
    (
        "channel",
        """
CREATE VIEW unified.channel AS
SELECT s.code AS channel_code, s.name_ar, s.name_en, s.sort_order, s.is_active
  FROM crm.source_system s
 WHERE s.kind = 'sales_channel'""",
    ),
    # --- Sales -----------------------------------------------------------------------------
    (
        "sale",
        """
CREATE VIEW unified.sale AS
WITH base AS (
  SELECT 'historical_import:' || s.id::text AS sale_key,
         NULL::text AS channel_code,
         'historical_import'::text AS source_system,
         s.id::text AS source_pk,
         nullif(s.invoice_number, '') AS source_reference,
         s.customer_id,
         NULL::timestamptz AS sale_at,
         s.sale_date,
         nullif(s.currency, '') AS currency,
         s.total_amount AS gross_amount,
         s.deduction_amount AS discount_amount,
         NULL::numeric AS shipping_amount,
         s.net_amount,
         NULL::numeric AS cancellation_fee,
         CASE WHEN s.payment_status = 'returned' THEN 'returned' ELSE 'invoiced' END AS source_order_status,
         s.payment_status AS source_payment_status,
         nullif(s.payment_method_code, '') AS payment_method,
         NULL::text AS fulfilment_stage,
         CASE WHEN s.linked_source_system <> ''
              THEN s.linked_source_system || ':' || s.linked_source_reference END AS linked_sale_key,
         NULL::timestamptz AS removed_at_source,
         NULL::timestamptz AS synced_at
    FROM sales_history.sale s
  UNION ALL
  SELECT 'kent_fine_touch:' || o.id::text,
         'kent_fine_touch', 'kent_fine_touch', o.id::text,
         o.number::text,
         coalesce(ea.customer_id, ec.customer_id),
         o.placed_at,
         (o.placed_at AT TIME ZONE 'Africa/Cairo')::date,
         o.currency,
         o.subtotal + coalesce(o.customization_total, 0),
         NULL::numeric,
         o.shipping,
         o.total,
         NULL::numeric,
         o.status,
         o.payment_status,
         o.payment_method,
         o.status,
         NULL::text,
         o.sync_deleted_at,
         o.sync_updated_at
    FROM src_kent_fine_touch."order" o
    LEFT JOIN crm.external_reference ea
      ON ea.system = 'kent_fine_touch' AND ea.reference_type = 'customer_account'
     AND ea.external_id = o.customer_id::text AND ea.status = 'active'
    LEFT JOIN crm.external_reference ec
      ON ec.system = 'kent_fine_touch' AND ec.reference_type = 'order_contact'
     AND ec.external_id = o.id::text AND ec.status = 'active'
  UNION ALL
  SELECT 'kent_wnl:' || o.id::text,
         'kent_wnl', 'kent_wnl', o.id::text,
         o.reference,
         ec.customer_id,
         o.created_at,
         (o.created_at AT TIME ZONE 'Africa/Cairo')::date,
         o.currency,
         o.subtotal,
         NULL::numeric,
         o.shipping_fee,
         o.total,
         o.cancel_fee,
         CASE WHEN o.refunded_at IS NOT NULL THEN 'refunded'
              WHEN o.cancelled_at IS NOT NULL THEN 'cancelled'
              ELSE o.fulfillment_status END,
         o.payment_status,
         o.payment_method,
         o.fulfillment_status,
         NULL::text,
         o.sync_deleted_at,
         o.sync_updated_at
    FROM src_kent_wnl."order" o
    LEFT JOIN crm.external_reference ec
      ON ec.system = 'kent_wnl' AND ec.reference_type = 'order_contact'
     AND ec.external_id = o.id::text AND ec.status = 'active'
)
SELECT b.sale_key, b.channel_code, b.source_system, b.source_pk, b.source_reference,
       b.customer_id, b.sale_at, b.sale_date, b.currency,
       b.gross_amount, b.discount_amount, b.shipping_amount, b.net_amount, b.cancellation_fee,
       b.source_order_status,
       coalesce(mo.unified_value, 'unknown') AS order_status,
       b.source_payment_status,
       coalesce(mp.unified_value, 'unknown') AS payment_status,
       coalesce(mo.counts_as_confirmed_sale, false) AS is_confirmed_sale,
       (mo.counts_as_confirmed_sale IS NOT NULL) AS confirmation_decided,
       b.payment_method, b.fulfilment_stage, b.linked_sale_key,
       (t.id IS NOT NULL) AS is_test,
       b.removed_at_source, b.synced_at
  FROM base b
  LEFT JOIN crm.channel_status_map mo
    ON mo.source_system = b.source_system AND mo.domain = 'order'
   AND mo.source_value = lower(b.source_order_status)
  LEFT JOIN crm.channel_status_map mp
    ON mp.source_system = b.source_system AND mp.domain = 'payment'
   AND mp.source_value = lower(b.source_payment_status)
  LEFT JOIN crm.confirmed_test_record t
    ON t.channel_code = b.channel_code AND t.entity = 'order'
   AND t.source_pk = b.source_pk AND t.status = 'active'""",
    ),
    (
        "sale_line",
        """
CREATE VIEW unified.sale_line AS
SELECT 'historical_import:' || s.id::text || ':1' AS line_key,
       'historical_import:' || s.id::text AS sale_key,
       NULL::text AS channel_code,
       'historical_import'::text AS source_system,
       NULL::text AS product_key,
       NULL::text AS variant_key,
       NULL::uuid AS master_product_id,
       nullif(s.items_description, '') AS title_ar,
       NULL::text AS title_en,
       NULL::text AS sku,
       NULL::integer AS quantity,
       NULL::numeric AS unit_price,
       s.net_amount AS line_total,
       NULL::jsonb AS customization,
       NULL::timestamptz AS removed_at_source
  FROM sales_history.sale s
UNION ALL
SELECT 'kent_fine_touch:item:' || i.id::text,
       'kent_fine_touch:' || i.order_id::text,
       'kent_fine_touch', 'kent_fine_touch',
       'kent_fine_touch:' || i.product_id,
       'kent_fine_touch:' || i.variant_id,
       l.master_product_id,
       i.title_ar, nullif(i.title_en, ''), nullif(i.sku, ''),
       i.quantity, i.unit_price, i.line_total,
       i.customization,
       i.sync_deleted_at
  FROM src_kent_fine_touch.order_item i
  LEFT JOIN LATERAL (
    SELECT x.master_product_id FROM crm.channel_product_link x
     WHERE x.channel_code = 'kent_fine_touch' AND x.link_status = 'confirmed'
       AND x.source_product_pk = i.product_id
       AND x.source_variant_pk IN ('', coalesce(i.variant_id, ''))
     ORDER BY (x.source_variant_pk = '') LIMIT 1) l ON true
UNION ALL
SELECT 'kent_wnl:item:' || i.id::text,
       'kent_wnl:' || i.order_id::text,
       'kent_wnl', 'kent_wnl',
       'kent_wnl:' || i.product_id::text,
       'kent_wnl:finish:' || i.finish_id::text,
       l.master_product_id,
       coalesce(nullif(p.name_ar, ''), p.name), nullif(p.name_en, ''), NULL::text,
       i.qty::integer, i.unit_price, i.qty * i.unit_price,
       i.personalization,
       i.sync_deleted_at
  FROM src_kent_wnl.order_item i
  LEFT JOIN src_kent_wnl.product p ON p.id = i.product_id
  LEFT JOIN LATERAL (
    SELECT x.master_product_id FROM crm.channel_product_link x
     WHERE x.channel_code = 'kent_wnl' AND x.link_status = 'confirmed'
       AND x.source_product_pk = i.product_id::text
       AND x.source_variant_pk IN ('', coalesce(i.finish_id::text, ''))
     ORDER BY (x.source_variant_pk = '') LIMIT 1) l ON true""",
    ),
    (
        "payment",
        """
CREATE VIEW unified.payment AS
WITH base AS (
  SELECT 'historical_import:' || s.id::text AS payment_key,
         'historical_import:' || s.id::text AS sale_key,
         NULL::text AS channel_code,
         'historical_import'::text AS source_system,
         s.id::text AS order_pk,
         'payment'::text AS kind,
         s.payment_status AS source_status,
         s.net_amount AS amount,
         nullif(s.currency, '') AS currency,
         nullif(s.payment_method_code, '') AS method,
         NULL::text AS reference,
         NULL::timestamptz AS occurred_at,
         s.sale_date AS occurred_date,
         NULL::timestamptz AS removed_at_source
    FROM sales_history.sale s
  UNION ALL
  SELECT 'kent_fine_touch:payment:' || p.id::text,
         'kent_fine_touch:' || p.order_id::text,
         'kent_fine_touch', 'kent_fine_touch', p.order_id::text,
         CASE WHEN lower(p.kind) = 'refund' THEN 'refund' ELSE 'payment' END,
         p.status, p.amount, o.currency, p.method, nullif(p.reference, ''),
         p.created_at, (p.created_at AT TIME ZONE 'Africa/Cairo')::date,
         p.sync_deleted_at
    FROM src_kent_fine_touch.payment p
    LEFT JOIN src_kent_fine_touch."order" o ON o.id = p.order_id
  UNION ALL
  SELECT 'kent_wnl:order:' || o.id::text,
         'kent_wnl:' || o.id::text,
         'kent_wnl', 'kent_wnl', o.id::text,
         'payment', o.payment_status, o.total, o.currency, o.payment_method,
         nullif(o.paymob_transaction_id, ''),
         coalesce(o.paid_at, o.created_at),
         (coalesce(o.paid_at, o.created_at) AT TIME ZONE 'Africa/Cairo')::date,
         o.sync_deleted_at
    FROM src_kent_wnl."order" o
  UNION ALL
  -- Kent WNL records only the refund time, not the amount: the amount stays NULL (not invented).
  SELECT 'kent_wnl:refund:' || o.id::text,
         'kent_wnl:' || o.id::text,
         'kent_wnl', 'kent_wnl', o.id::text,
         'refund', 'refunded', NULL::numeric, o.currency, o.payment_method, NULL::text,
         o.refunded_at, (o.refunded_at AT TIME ZONE 'Africa/Cairo')::date,
         o.sync_deleted_at
    FROM src_kent_wnl."order" o
   WHERE o.refunded_at IS NOT NULL
)
SELECT b.payment_key, b.sale_key, b.channel_code, b.source_system, b.kind,
       b.source_status,
       CASE WHEN b.kind = 'refund' THEN 'refunded'
            ELSE coalesce(mp.unified_value, 'unknown') END AS payment_status,
       (b.kind = 'payment' AND mp.unified_value = 'paid') AS is_collected,
       b.amount, b.currency, b.method, b.reference, b.occurred_at, b.occurred_date,
       (t.id IS NOT NULL) AS is_test,
       b.removed_at_source
  FROM base b
  LEFT JOIN crm.channel_status_map mp
    ON mp.source_system = b.source_system AND mp.domain = 'payment'
   AND mp.source_value = lower(b.source_status)
  LEFT JOIN crm.confirmed_test_record t
    ON t.channel_code = b.channel_code AND t.entity = 'order'
   AND t.source_pk = b.order_pk AND t.status = 'active'""",
    ),
    # --- Quotations (leads/opportunities, never sales) --------------------------------------
    (
        "quote_request",
        """
CREATE VIEW unified.quote_request AS
SELECT 'kent_wnl:quote:' || q.id::text AS quote_key,
       'kent_wnl'::text AS channel_code,
       q.id::text AS source_pk,
       q.reference AS source_reference,
       q.status AS source_status,
       q.request_kind,
       ec.customer_id,
       op.id AS opportunity_id,
       CASE WHEN q.product_id IS NOT NULL THEN 'kent_wnl:' || q.product_id::text END AS product_key,
       q.quantity,
       q.confidential,
       q.created_at AS requested_at,
       (t.id IS NOT NULL) AS is_test,
       q.sync_deleted_at AS removed_at_source
  FROM src_kent_wnl.quote_request q
  LEFT JOIN crm.external_reference ec
    ON ec.system = 'kent_wnl' AND ec.reference_type = 'quote_contact'
   AND ec.external_id = q.id::text AND ec.status = 'active'
  LEFT JOIN public.leads_opportunity op
    ON op.channel_code = 'kent_wnl' AND op.channel_reference = q.id::text
  LEFT JOIN crm.confirmed_test_record t
    ON t.channel_code = 'kent_wnl' AND t.entity = 'quote_request'
   AND t.source_pk = q.id::text AND t.status = 'active'""",
    ),
    # --- Customers ------------------------------------------------------------------------
    (
        "customer_channel",
        """
CREATE VIEW unified.customer_channel AS
WITH activity AS (
  SELECT s.customer_id, s.channel_code, coalesce(s.sale_at, s.sale_date::timestamp AT TIME ZONE 'Africa/Cairo') AS at,
         1 AS orders, 0 AS quotes, CASE WHEN s.is_confirmed_sale THEN s.net_amount END AS confirmed_value
    FROM unified.sale s
   WHERE s.channel_code IS NOT NULL AND s.customer_id IS NOT NULL
     AND NOT s.is_test AND s.removed_at_source IS NULL
  UNION ALL
  SELECT q.customer_id, q.channel_code, q.requested_at, 0, 1, NULL
    FROM unified.quote_request q
   WHERE q.customer_id IS NOT NULL AND NOT q.is_test AND q.removed_at_source IS NULL
  UNION ALL
  SELECT e.customer_id, e.system, e.linked_at, 0, 0, NULL
    FROM crm.external_reference e
    JOIN crm.source_system ss ON ss.code = e.system AND ss.kind = 'sales_channel'
   WHERE e.status = 'active'
)
SELECT a.customer_id, a.channel_code,
       min(a.at) AS first_activity_at, max(a.at) AS last_activity_at,
       sum(a.orders)::integer AS orders, sum(a.quotes)::integer AS quote_requests,
       coalesce(sum(a.confirmed_value), 0) AS confirmed_sales_value
  FROM activity a
 GROUP BY a.customer_id, a.channel_code""",
    ),
    (
        "customer_directory",
        """
CREATE VIEW unified.customer_directory AS
SELECT c.id AS customer_id,
       c.customer_type,
       CASE WHEN c.customer_type = 'business' THEN c.organization_name ELSE c.full_name END AS display_name,
       c.status,
       c.lifecycle_stage,
       c.source_system,
       ph.value AS primary_phone,
       coalesce(ch.channel_codes, ARRAY[]::text[]) AS channel_codes,
       coalesce(sa.sales, 0) AS sales,
       coalesce(sa.historical_sales, 0) AS historical_sales,
       coalesce(sa.confirmed_sales_value, 0) AS confirmed_sales_value,
       sa.last_sale_date,
       c.created_at
  FROM crm.customer c
  LEFT JOIN crm.contact_point ph
    ON ph.customer_id = c.id AND ph.kind = 'phone' AND ph.status = 'active' AND ph.is_primary
  LEFT JOIN (
    SELECT cc.customer_id, array_agg(cc.channel_code ORDER BY cc.channel_code) AS channel_codes
      FROM unified.customer_channel cc GROUP BY cc.customer_id) ch ON ch.customer_id = c.id
  LEFT JOIN (
    SELECT s.customer_id,
           count(*)::integer AS sales,
           (count(*) FILTER (WHERE s.source_system = 'historical_import'))::integer AS historical_sales,
           sum(s.net_amount) FILTER (WHERE s.is_confirmed_sale) AS confirmed_sales_value,
           max(s.sale_date) AS last_sale_date
      FROM unified.sale s
     WHERE s.customer_id IS NOT NULL AND NOT s.is_test AND s.removed_at_source IS NULL
     GROUP BY s.customer_id) sa ON sa.customer_id = c.id
 WHERE c.status <> 'merged'""",
    ),
    (
        "customer_360",
        """
CREATE VIEW unified.customer_360 AS
SELECT s.customer_id,
       coalesce(s.sale_at, s.sale_date::timestamp AT TIME ZONE 'Africa/Cairo') AS occurred_at,
       'sale'::text AS entry_type,
       s.channel_code,
       s.source_system,
       s.sale_key AS entry_key,
       s.order_status AS status,
       s.net_amount AS amount,
       s.is_test
  FROM unified.sale s
 WHERE s.customer_id IS NOT NULL
UNION ALL
SELECT q.customer_id, q.requested_at, 'quote_request', q.channel_code, q.channel_code,
       q.quote_key, q.source_status, NULL::numeric, q.is_test
  FROM unified.quote_request q
 WHERE q.customer_id IS NOT NULL
UNION ALL
SELECT o.customer_id, o.created_at, 'opportunity', o.channel_code, 'engagement_center',
       'opportunity:' || o.id::text, o.status, NULL::numeric, o.is_test
  FROM public.leads_opportunity o
 WHERE o.customer_id IS NOT NULL
UNION ALL
SELECT co.customer_id, co.recorded_at, 'call_outcome', NULL::text, 'engagement_center',
       'call:' || co.call_id::text, co.outcome, NULL::numeric,
       (ca.provider = 'simulated')  -- test adapter calls (apps.calls.models.Call.is_test)
  FROM public.calls_calloutcome co
  JOIN public.calls_call ca ON ca.id = co.call_id
 WHERE co.customer_id IS NOT NULL""",
    ),
    # --- Catalogue ------------------------------------------------------------------------
    (
        "channel_product",
        """
CREATE VIEW unified.channel_product AS
SELECT 'kent_fine_touch:' || p.id AS product_key,
       'kent_fine_touch'::text AS channel_code,
       p.id AS source_pk,
       p.handle,
       nullif(p.title_ar, '') AS name_ar,
       nullif(p.title_en, '') AS name_en,
       nullif(p.category, '') AS category,
       nullif(p.type, '') AS product_type,
       NULL::text AS collection,
       NULL::boolean AS is_set,
       NULL::integer AS piece_count,
       NULL::text AS product_code,
       p.attributes AS specifications,
       p.status AS source_status,
       CASE WHEN p.deleted_at IS NOT NULL THEN 'deleted'
            WHEN lower(p.status) = 'active' THEN 'active' ELSE 'hidden' END AS status,
       'EGP'::text AS price_currency,
       v.price_min, v.price_max,
       false AS price_on_request,
       coalesce(v.priced > 0, false) AS is_purchasable,
       CASE WHEN coalesce(v.tracked, 0) = 0 THEN 'not_tracked'
            WHEN v.available_qty > 0 THEN 'in_stock' ELSE 'out_of_stock' END AS availability_state,
       v.available_qty,
       (p.customization ->> 'enabled') = 'true' AS is_personalizable,
       coalesce(v.variants, 0) AS variants,
       l.master_product_id,
       p.updated_at AS source_updated_at,
       p.sync_deleted_at AS removed_at_source,
       p.sync_updated_at AS synced_at
  FROM src_kent_fine_touch.product p
  LEFT JOIN (
    SELECT x.product_id,
           count(*)::integer AS variants,
           (count(*) FILTER (WHERE x.price > 0))::integer AS priced,
           min(x.price) FILTER (WHERE x.price > 0) AS price_min,
           max(x.price) FILTER (WHERE x.price > 0) AS price_max,
           (count(*) FILTER (WHERE coalesce(x.tracker, '') <> ''))::integer AS tracked,
           (sum(x.inventory) FILTER (WHERE coalesce(x.tracker, '') <> ''))::integer AS available_qty
      FROM src_kent_fine_touch.variant x
     WHERE x.sync_deleted_at IS NULL
     GROUP BY x.product_id) v ON v.product_id = p.id
  LEFT JOIN crm.channel_product_link l
    ON l.channel_code = 'kent_fine_touch' AND l.source_product_pk = p.id
   AND l.source_variant_pk = '' AND l.link_status = 'confirmed'
UNION ALL
SELECT 'kent_wnl:' || p.id::text,
       'kent_wnl',
       p.id::text,
       p.slug,
       coalesce(nullif(p.name_ar, ''), p.name),
       nullif(p.name_en, ''),
       pt.slug,
       pt.slug,
       co.slug,
       p.is_full_set,
       p.piece_count::integer,
       nullif(p.code, ''),
       jsonb_strip_nulls(jsonb_build_object(
         'length_cm', p.length_cm, 'width_cm', p.width_cm, 'height_cm', p.height_cm,
         'diameter_cm', p.diameter_cm, 'shape', nullif(p.shape, ''),
         'dimensions_ar', nullif(p.dimensions_ar, ''), 'dimensions_en', nullif(p.dimensions_en, ''),
         'materials_ar', nullif(p.materials_ar, ''), 'materials_en', nullif(p.materials_en, ''),
         'care_ar', nullif(p.care_ar, ''), 'care_en', nullif(p.care_en, ''))),
       CASE WHEN p.is_active THEN 'active' ELSE 'inactive' END,
       CASE WHEN p.is_active THEN 'active' ELSE 'hidden' END,
       'EGP',
       CASE WHEN p.show_price THEN p.price_egp END,
       CASE WHEN p.show_price THEN p.price_egp END,
       (p.price_egp IS NULL OR NOT coalesce(p.show_price, false)),
       coalesce(p.is_purchasable, false),
       CASE WHEN coalesce(p.track_stock, false) THEN
              CASE WHEN p.stock_quantity > 0 THEN 'in_stock' ELSE 'out_of_stock' END
            ELSE 'not_tracked' END,
       CASE WHEN p.track_stock THEN p.stock_quantity END,
       coalesce(p.is_personalizable, false),
       (SELECT count(*)::integer FROM src_kent_wnl.product_finish f
         WHERE f.product_id = p.id AND f.sync_deleted_at IS NULL),
       l.master_product_id,
       p.updated_at,
       p.sync_deleted_at,
       p.sync_updated_at
  FROM src_kent_wnl.product p
  LEFT JOIN src_kent_wnl.product_type pt ON pt.id = p.product_type_id
  LEFT JOIN src_kent_wnl.collection co ON co.id = p.collection_id
  LEFT JOIN crm.channel_product_link l
    ON l.channel_code = 'kent_wnl' AND l.source_product_pk = p.id::text
   AND l.source_variant_pk = '' AND l.link_status = 'confirmed'""",
    ),
    (
        "channel_variant",
        """
CREATE VIEW unified.channel_variant AS
SELECT 'kent_fine_touch:' || v.id AS variant_key,
       'kent_fine_touch:' || v.product_id AS product_key,
       'kent_fine_touch'::text AS channel_code,
       v.id AS source_pk,
       v.options,
       nullif(v.sku, '') AS sku,
       v.position,
       CASE WHEN v.price > 0 THEN v.price END AS price,
       CASE WHEN coalesce(v.tracker, '') = '' THEN 'not_tracked'
            WHEN v.inventory > 0 THEN 'in_stock' ELSE 'out_of_stock' END AS availability_state,
       CASE WHEN coalesce(v.tracker, '') <> '' THEN v.inventory END AS available_qty,
       v.incomplete,
       l.master_product_id,
       v.sync_deleted_at AS removed_at_source
  FROM src_kent_fine_touch.variant v
  LEFT JOIN crm.channel_product_link l
    ON l.channel_code = 'kent_fine_touch' AND l.source_product_pk = v.product_id
   AND l.source_variant_pk = v.id AND l.link_status = 'confirmed'
UNION ALL
-- Kent WNL variants are finishes; the price is the product's price.
SELECT 'kent_wnl:finish:' || f.finish_id::text,
       'kent_wnl:' || f.product_id::text,
       'kent_wnl',
       f.id::text,
       jsonb_build_object('finish', fi.slug, 'name_ar', fi.name_ar, 'name_en', fi.name_en,
                          'swatch_hex', fi.swatch_hex),
       NULL::text,
       fi.sort_order,
       CASE WHEN p.show_price THEN p.price_egp END,
       CASE WHEN coalesce(p.track_stock, false) THEN
              CASE WHEN p.stock_quantity > 0 THEN 'in_stock' ELSE 'out_of_stock' END
            ELSE 'not_tracked' END,
       CASE WHEN p.track_stock THEN p.stock_quantity END,
       false,
       l.master_product_id,
       f.sync_deleted_at
  FROM src_kent_wnl.product_finish f
  LEFT JOIN src_kent_wnl.finish fi ON fi.id = f.finish_id
  LEFT JOIN src_kent_wnl.product p ON p.id = f.product_id
  LEFT JOIN crm.channel_product_link l
    ON l.channel_code = 'kent_wnl' AND l.source_product_pk = f.product_id::text
   AND l.source_variant_pk = f.finish_id::text AND l.link_status = 'confirmed'""",
    ),
    (
        "master_catalogue",
        """
CREATE VIEW unified.master_catalogue AS
SELECT 'master:' || m.id::text AS catalogue_key,
       m.id AS master_product_id,
       true AS is_master,
       m.kind,
       nullif(m.name_ar, '') AS name_ar,
       nullif(m.name_en, '') AS name_en,
       m.product_code,
       coalesce(agg.channel_codes, ARRAY[]::text[]) AS channel_codes,
       coalesce(agg.listings, 0) AS listings,
       agg.price_min, agg.price_max
  FROM crm.master_product m
  LEFT JOIN (
    SELECT l.master_product_id,
           array_agg(DISTINCT l.channel_code ORDER BY l.channel_code) AS channel_codes,
           count(DISTINCT cp.product_key)::integer AS listings,
           min(cp.price_min) AS price_min, max(cp.price_max) AS price_max
      FROM crm.channel_product_link l
      JOIN unified.channel_product cp
        ON cp.channel_code = l.channel_code AND cp.source_pk = l.source_product_pk
       AND cp.removed_at_source IS NULL
     WHERE l.link_status = 'confirmed'
     GROUP BY l.master_product_id) agg ON agg.master_product_id = m.id
 WHERE m.status = 'active'
UNION ALL
-- Listings without a confirmed link are catalogue entries of their own (channel-exclusive
-- products, and products not yet matched): matching never hides a listing.
SELECT cp.product_key, NULL::uuid, false,
       CASE WHEN cp.is_set THEN 'set' ELSE 'item' END,
       cp.name_ar, cp.name_en, cp.product_code,
       ARRAY[cp.channel_code], 1, cp.price_min, cp.price_max
  FROM unified.channel_product cp
 WHERE cp.removed_at_source IS NULL
   AND NOT EXISTS (
     SELECT 1 FROM crm.channel_product_link l
      WHERE l.channel_code = cp.channel_code AND l.source_product_pk = cp.source_pk
        AND l.link_status = 'confirmed')""",
    ),
    (
        "set_component",
        """
CREATE VIEW unified.set_component AS
-- Kent WNL lists set components explicitly. Kent Fine Touch expresses set size as a variant
-- option (unified.channel_variant.options), not as components.
SELECT 'kent_wnl:component:' || sc.id::text AS component_key,
       'kent_wnl'::text AS channel_code,
       'kent_wnl:' || sc.set_id::text AS set_product_key,
       'kent_wnl:' || sc.piece_id::text AS piece_product_key,
       CASE WHEN sc.finish_id IS NOT NULL THEN 'kent_wnl:finish:' || sc.finish_id::text END AS variant_key,
       sc.quantity::integer AS quantity,
       sc.sort_order,
       sc.sync_deleted_at AS removed_at_source
  FROM src_kent_wnl.set_component sc""",
    ),
    (
        "product_media",
        """
CREATE VIEW unified.product_media AS
WITH base AS (
  SELECT 'kent_fine_touch:image:' || i.id::text AS media_key,
         'kent_fine_touch'::text AS channel_code,
         'kent_fine_touch:' || i.product_id AS product_key,
         NULL::text AS variant_key,
         CASE WHEN lower(coalesce(i.kind, '')) = 'video' THEN 'video' ELSE 'image_2d' END AS media_kind,
         'gallery'::text AS media_role,
         i.url AS source_path,
         i.position,
         nullif(i.alt, '') AS alt,
         NULL::text AS material_preset,
         i.sync_deleted_at AS removed_at_source
    FROM src_kent_fine_touch.product_image i
  UNION ALL
  SELECT 'kent_fine_touch:variant_image:' || v.id, 'kent_fine_touch',
         'kent_fine_touch:' || v.product_id, 'kent_fine_touch:' || v.id,
         'image_2d', 'variant', v.image, v.position, NULL, NULL, v.sync_deleted_at
    FROM src_kent_fine_touch.variant v
   WHERE coalesce(v.image, '') <> ''
  UNION ALL
  SELECT 'kent_wnl:image:' || i.id::text, 'kent_wnl',
         'kent_wnl:' || i.product_id::text,
         CASE WHEN i.finish_id IS NOT NULL THEN 'kent_wnl:finish:' || i.finish_id::text END,
         'image_2d', CASE WHEN i.is_primary THEN 'primary' ELSE 'gallery' END,
         coalesce(nullif(i.image_url, ''), nullif(i.image, '')), i.sort_order,
         coalesce(nullif(i.alt_ar, ''), nullif(i.alt, '')), NULL, i.sync_deleted_at
    FROM src_kent_wnl.product_image i
  UNION ALL
  SELECT 'kent_wnl:card:' || p.id::text, 'kent_wnl', 'kent_wnl:' || p.id::text, NULL,
         'image_2d', 'card', p.card_image, 0, nullif(p.card_title, ''), NULL, p.sync_deleted_at
    FROM src_kent_wnl.product p
   WHERE coalesce(p.card_image, '') <> ''
  UNION ALL
  SELECT 'kent_wnl:model_3d:' || p.id::text, 'kent_wnl', 'kent_wnl:' || p.id::text, NULL,
         'model_3d', 'model', p.model_3d, 0, NULL, nullif(p.model_material, ''), p.sync_deleted_at
    FROM src_kent_wnl.product p
   WHERE coalesce(p.model_3d, '') <> ''
  UNION ALL
  SELECT 'kent_wnl:pdf:' || p.id::text, 'kent_wnl', 'kent_wnl:' || p.id::text, NULL,
         'document_pdf', 'document', p.pdf, 0, NULL, NULL, p.sync_deleted_at
    FROM src_kent_wnl.product p
   WHERE coalesce(p.pdf, '') <> ''
)
SELECT b.media_key, b.channel_code, b.product_key, b.variant_key, b.media_kind, b.media_role,
       unified.resolve_media_url(b.source_path, src.media_base_url) AS url,
       b.source_path,
       unified.media_storage_provider(b.source_path,
         unified.resolve_media_url(b.source_path, src.media_base_url)) AS storage_provider,
       b.position, b.alt, b.material_preset, b.removed_at_source
  FROM base b
  LEFT JOIN sync.source src ON src.code = b.channel_code""",
    ),
    # --- Status mapping maintenance (D6) ----------------------------------------------------
    (
        "unmapped_status",
        """
CREATE VIEW unified.unmapped_status AS
-- Source statuses with no mapping row (a value mapped to `unknown` on purpose is not listed).
SELECT s.source_system, 'order'::text AS domain, lower(s.source_order_status) AS source_value,
       count(*)::integer AS records
  FROM unified.sale s
 WHERE s.source_order_status IS NOT NULL
   AND NOT EXISTS (SELECT 1 FROM crm.channel_status_map m
                    WHERE m.source_system = s.source_system AND m.domain = 'order'
                      AND m.source_value = lower(s.source_order_status))
 GROUP BY 1, 2, 3
UNION ALL
SELECT p.source_system, 'payment', lower(p.source_status), count(*)::integer
  FROM unified.payment p
 WHERE p.source_status IS NOT NULL AND p.kind = 'payment'
   AND NOT EXISTS (SELECT 1 FROM crm.channel_status_map m
                    WHERE m.source_system = p.source_system AND m.domain = 'payment'
                      AND m.source_value = lower(p.source_status))
 GROUP BY 1, 2, 3""",
    ),
]

VIEW_NAMES = [name for name, _ in VIEWS]

FORWARD = [
    "CREATE SCHEMA unified",
    "REVOKE ALL ON SCHEMA unified FROM PUBLIC",
    "COMMENT ON SCHEMA unified IS 'Read-only unified views across sales channels and historical sales (B040/T028). Filter by channel_code.'",
    *FUNCTIONS,
    "REVOKE ALL ON FUNCTION unified.resolve_media_url(text, text) FROM PUBLIC",
    "REVOKE ALL ON FUNCTION unified.media_storage_provider(text, text) FROM PUBLIC",
    *[sql for _, sql in VIEWS],
]
REVERSE = [
    *[f"DROP VIEW IF EXISTS unified.{name}" for name in reversed(VIEW_NAMES)],
    "DROP FUNCTION IF EXISTS unified.media_storage_provider(text, text)",
    "DROP FUNCTION IF EXISTS unified.resolve_media_url(text, text)",
    "DROP SCHEMA unified RESTRICT",
]


class Migration(migrations.Migration):
    initial = True

    dependencies = [
        ("crm", "0006_multichannel_registry_and_catalogue"),
        ("channel_sync", "0001_initial"),
        ("channel_mirror", "0002_kent_wnl"),
        ("leads", "0003_opportunity_channel"),
        ("sales_history", "0002_register_layout_and_source_links"),
        ("calls", "0004_queue_routing_transfer_callbacks"),
    ]

    operations = [migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE)]
