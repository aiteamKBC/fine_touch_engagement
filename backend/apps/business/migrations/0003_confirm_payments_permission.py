"""Grant `business.confirm_payments` to the Super Admin role (owner prompt "Implement Payment &
Collection Workflow", 2026-12-17: financial actions for authorised Super Admin users).

Recorded as APPLIED to the central CRM on 2026-12-17 (django_migrations, checked read-only on
2026-12-18; previously documented as prepared, not applied). Additive and idempotent: creates the permission row and
adds it to the existing `super_admin` group only; no group, user, session or audit row is changed.
Reverse is a no-op (nothing deleted). Before it was applied no user held the permission, so the
financial actions were hidden as well as unavailable.
"""

from django.db import migrations

ROLE_PERMISSIONS = {"super_admin": ["confirm_payments"]}


def grant(apps, schema_editor):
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
    dependencies = [("business", "0002_seed_permissions")]

    operations = [migrations.RunPython(grant, migrations.RunPython.noop)]
