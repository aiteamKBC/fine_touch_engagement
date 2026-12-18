# ruff: noqa: E501
"""Catalogue currency (F-07; owner prompt "Final Remediation and Deployment Readiness",
2026-12-18): stop asserting a currency the source does not record.

`unified.channel_product.price_currency` was the constant 'EGP' for both channels. Kent WNL
prices come from the column `price_egp`, so EGP is the source's own statement and stays. Kent
Fine Touch variant prices (`src_kent_fine_touch.variant.price`) carry no currency, and no
catalogue table in that source records one, so the currency is now NULL (unknown) and the
screens say it is not recorded. Kent Fine Touch ORDERS carry their own `currency` column and are
unaffected.

Impact: one view redefined in place (CREATE OR REPLACE VIEW, same columns and types; the
dependent view unified.master_catalogue is unchanged). No table, row, permission, constraint,
index, function or trigger is created, changed or removed; no business data is read or written.
Reverse restores the previous definition exactly.

Status: PREPARED, NOT APPLIED (apply only through the guarded procedure, ENVIRONMENTS.md §4).
"""

from django.db import migrations

FORWARD = """
CREATE OR REPLACE VIEW unified.channel_product AS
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
       NULL::text AS price_currency,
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
   AND l.source_variant_pk = '' AND l.link_status = 'confirmed'
"""

REVERSE = """
CREATE OR REPLACE VIEW unified.channel_product AS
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
   AND l.source_variant_pk = '' AND l.link_status = 'confirmed'
"""


class Migration(migrations.Migration):
    dependencies = [("unified", "0002_detail_views")]

    operations = [migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE)]
