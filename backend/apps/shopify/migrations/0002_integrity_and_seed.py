"""Integrity and permission seed of the Shopify integration (B049 / T037). PREPARED, NOT APPLIED.

- Integrity: rows of the Shopify tables are never deleted (trigger). Removals at Shopify are
  tombstones (`removed_at`), privacy redactions blank fields in place, and stores are disabled,
  never removed (retention policy 2026-12-18, applied to Shopify).
- Seed (role permissions): Super Admin -> shopify.manage_stores and shopify.view_reports. Agents
  get none (Shopify sales are seen through the existing business.* permissions).

Reverse removes the triggers, the function and the permission grants.
"""

from django.db import migrations

TABLES = (
    "public.shopify_store",
    "public.shopify_webhook_event",
    "public.shopify_sync_run",
    "public.shopify_privacy_request",
    "src_shopify.customer",
    "src_shopify.address",
    "src_shopify.product",
    "src_shopify.variant",
    "src_shopify.media",
    "src_shopify.inventory_level",
    'src_shopify."order"',
    "src_shopify.order_line",
    "src_shopify.transaction",
    "src_shopify.refund",
    "src_shopify.fulfillment",
    "src_shopify.abandoned_checkout",
)

FUNCTION = """
CREATE OR REPLACE FUNCTION public.shopify_forbid_delete()
RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  RAISE EXCEPTION 'shopify_rows_are_never_deleted' USING ERRCODE = 'check_violation';
END
$$"""


def _trigger_name(table: str) -> str:
    return "shopify_no_delete_" + table.split(".")[-1].strip('"')


FORWARD = [
    FUNCTION,
    "REVOKE ALL ON FUNCTION public.shopify_forbid_delete() FROM PUBLIC",
    *[
        f"CREATE TRIGGER {_trigger_name(t)} BEFORE DELETE ON {t} "
        "FOR EACH ROW EXECUTE FUNCTION public.shopify_forbid_delete()"
        for t in TABLES
    ],
]
REVERSE = [
    *[f"DROP TRIGGER IF EXISTS {_trigger_name(t)} ON {t}" for t in TABLES],
    "DROP FUNCTION IF EXISTS public.shopify_forbid_delete()",
]

ROLE_PERMISSIONS = {"super_admin": ["manage_stores", "view_reports"]}


def seed(apps, schema_editor):
    from django.contrib.auth.management import create_permissions
    from django.contrib.contenttypes.management import create_contenttypes

    app_config = apps.get_app_config("shopify")
    app_config.models_module = True
    create_contenttypes(app_config, apps=apps, verbosity=0)
    create_permissions(app_config, apps=apps, verbosity=0)
    app_config.models_module = None
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    for role, codenames in ROLE_PERMISSIONS.items():
        group = Group.objects.filter(name=role).first()
        if group is None:  # roles are seeded by accounts.0003; never created here
            continue
        for codename in codenames:
            group.permissions.add(
                Permission.objects.get(content_type__app_label="shopify", codename=codename)
            )


def unseed(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    permissions = Permission.objects.filter(content_type__app_label="shopify")
    for group in Group.objects.filter(name__in=ROLE_PERMISSIONS):
        group.permissions.remove(*permissions)


class Migration(migrations.Migration):
    dependencies = [
        ("shopify", "0001_initial"),
        ("accounts", "0003_seed_roles"),
    ]

    operations = [
        migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE),
        migrations.RunPython(seed, unseed),
    ]
