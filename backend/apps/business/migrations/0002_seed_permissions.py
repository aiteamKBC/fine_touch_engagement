"""Grant the business CRM permissions to the roles (owner prompt "Integrated CRM
Implementation", 2026-12-15; B040 D13: agents restricted and work-related, Super Admins
comprehensive).

Additive and idempotent: only missing permissions are added to the existing groups; no group,
user, session, MFA or audit row is changed. Reverse is a no-op (nothing deleted).
"""

from django.db import migrations

AGENT = ["view_customers", "manage_customers", "view_catalogue"]
SUPER_ADMIN = [*AGENT, "view_sales", "view_quotes", "view_reports", "review_data"]
ROLE_PERMISSIONS = {"super_admin": SUPER_ADMIN, "agent": AGENT}


def seed_permissions(apps, schema_editor):
    from django.contrib.auth.management import create_permissions
    from django.contrib.contenttypes.management import create_contenttypes

    app_config = apps.get_app_config("business")
    app_config.models_module = True
    create_contenttypes(app_config, apps=apps, verbosity=0)
    create_permissions(app_config, apps=apps, verbosity=0)
    app_config.models_module = None

    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    for role, codenames in ROLE_PERMISSIONS.items():
        group = Group.objects.filter(name=role).first()
        if group is None:  # roles are seeded by accounts.0003; never create them here
            continue
        for codename in codenames:
            group.permissions.add(
                Permission.objects.get(content_type__app_label="business", codename=codename)
            )


class Migration(migrations.Migration):
    dependencies = [
        ("business", "0001_initial"),
        ("accounts", "0003_seed_roles"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(seed_permissions, migrations.RunPython.noop)]
