# ruff: noqa: E501
"""Detail views for the business CRM screens (B040 / T028; owner prompt "Integrated CRM
Implementation", 2026-12-15).

- `unified.channel_product_detail`: descriptive texts, dimensions and tags of a channel listing.
- `unified.quote_request_detail`: the requester's contact and message of a quotation request.
- `unified.sale_contact`: order contact and delivery address of a channel order.
- `unified.sale_event`: order timeline (Kent Fine Touch order events; Kent WNL status times).

Contact columns (D9 data minimisation): only the API endpoints restricted to the roles that need
them read these views (quote review and order detail; D13); list endpoints never do. Excluded
source columns (staff notes, staff identities, payment secrets) are not in the mirrors at all.
Views only; reverse drops them.
"""

from django.db import migrations

VIEWS = [
    (
        "channel_product_detail",
        """
CREATE VIEW unified.channel_product_detail AS
SELECT 'kent_fine_touch:' || p.id AS product_key,
       'kent_fine_touch'::text AS channel_code,
       NULL::text AS subtitle_ar, NULL::text AS subtitle_en,
       NULL::text AS short_description_ar, NULL::text AS short_description_en,
       nullif(p.description_ar, '') AS description_ar,
       nullif(p.description_en, '') AS description_en,
       NULL::text AS materials_ar, NULL::text AS materials_en,
       NULL::text AS dimensions_ar, NULL::text AS dimensions_en,
       NULL::text AS care_ar, NULL::text AS care_en,
       NULL::numeric AS length_cm, NULL::numeric AS width_cm,
       NULL::numeric AS height_cm, NULL::numeric AS diameter_cm,
       NULL::text AS shape,
       CASE WHEN jsonb_typeof(p.tags) = 'array' THEN p.tags ELSE '[]'::jsonb END AS tags
  FROM src_kent_fine_touch.product p
UNION ALL
SELECT 'kent_wnl:' || p.id::text,
       'kent_wnl'::text,
       coalesce(nullif(p.subtitle_ar, ''), nullif(p.subtitle, '')), nullif(p.subtitle_en, ''),
       coalesce(nullif(p.short_description_ar, ''), nullif(p.short_description, '')),
       nullif(p.short_description_en, ''),
       coalesce(nullif(p.description_ar, ''), nullif(p.description, '')), nullif(p.description_en, ''),
       coalesce(nullif(p.materials_ar, ''), nullif(p.materials, '')), nullif(p.materials_en, ''),
       coalesce(nullif(p.dimensions_ar, ''), nullif(p.dimensions, '')), nullif(p.dimensions_en, ''),
       coalesce(nullif(p.care_ar, ''), nullif(p.care, '')), nullif(p.care_en, ''),
       p.length_cm, p.width_cm, p.height_cm, p.diameter_cm,
       nullif(p.shape, ''),
       coalesce((SELECT jsonb_agg(t.name ORDER BY t.sort_order, t.name)
                   FROM src_kent_wnl.product_tag pt
                   JOIN src_kent_wnl.tag t ON t.id = pt.tag_id AND t.sync_deleted_at IS NULL
                  WHERE pt.product_id = p.id AND pt.sync_deleted_at IS NULL), '[]'::jsonb)
  FROM src_kent_wnl.product p""",
    ),
    (
        "quote_request_detail",
        """
CREATE VIEW unified.quote_request_detail AS
SELECT 'kent_wnl:quote:' || q.id::text AS quote_key,
       'kent_wnl'::text AS channel_code,
       nullif(q.name, '') AS contact_name,
       nullif(q.phone, '') AS contact_phone,
       nullif(q.email, '') AS contact_email,
       nullif(q.organization, '') AS organization,
       nullif(q.country, '') AS country,
       nullif(q.message, '') AS message,
       q.request_details,
       q.personalization,
       nullif(q.personalization_preview, '') AS personalization_preview,
       CASE WHEN q.finish_id IS NOT NULL THEN 'kent_wnl:finish:' || q.finish_id::text END AS variant_key,
       coalesce(nullif(f.name_ar, ''), nullif(f.name, '')) AS finish_name_ar,
       nullif(f.name_en, '') AS finish_name_en,
       nullif(q.language, '') AS language,
       q.updated_at AS source_updated_at
  FROM src_kent_wnl.quote_request q
  LEFT JOIN src_kent_wnl.finish f ON f.id = q.finish_id""",
    ),
    (
        "sale_contact",
        """
CREATE VIEW unified.sale_contact AS
SELECT 'kent_fine_touch:' || o.id::text AS sale_key,
       'kent_fine_touch'::text AS channel_code,
       nullif(o.contact ->> 'name', '') AS contact_name,
       nullif(o.contact ->> 'phone', '') AS contact_phone,
       nullif(o.contact ->> 'email', '') AS contact_email,
       nullif(o.shipping_address ->> 'governorate', '') AS region,
       nullif(o.shipping_address ->> 'city', '') AS city,
       nullif(o.shipping_address ->> 'line1', '') AS address_line1,
       nullif(o.shipping_address ->> 'line2', '') AS address_line2,
       nullif(o.shipping_address ->> 'country', '') AS country,
       nullif(o.notes, '') AS customer_notes
  FROM src_kent_fine_touch."order" o
UNION ALL
SELECT 'kent_wnl:' || o.id::text,
       'kent_wnl'::text,
       nullif(o.name, ''), nullif(o.phone, ''), nullif(o.email, ''),
       coalesce(nullif(z.governorate_ar, ''), nullif(z.governorate, ''), nullif(z.governorate_en, '')),
       nullif(o.city, ''),
       nullif(o.address_line1, ''), nullif(o.address_line2, ''),
       NULL::text,
       nullif(o.notes, '')
  FROM src_kent_wnl."order" o
  LEFT JOIN src_kent_wnl.shipping_zone z ON z.id = o.governorate_id""",
    ),
    (
        "sale_event",
        """
CREATE VIEW unified.sale_event AS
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
 WHERE o.sync_deleted_at IS NULL AND x.at IS NOT NULL""",
    ),
]

FORWARD = [sql for _, sql in VIEWS]
REVERSE = [f"DROP VIEW IF EXISTS unified.{name}" for name, _ in reversed(VIEWS)]


class Migration(migrations.Migration):
    dependencies = [("unified", "0001_views"), ("crm", "0007_channel_provenance_and_test_review")]

    operations = [migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE)]
