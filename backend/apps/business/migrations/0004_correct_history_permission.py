"""Grant `business.correct_history` to the Super Admin role (owner prompt "Master Implementation,
Remediation & Operational Readiness", 2026-12-18, section 7: authorised manual completion and
correction of historical sales).

PREPARED, NOT APPLIED to the central CRM. Additive and idempotent, same pattern as business.0003:
creates the permission row and adds it to the existing `super_admin` group only; no group, user,
session or audit row is changed. Reverse is a no-op.
"""

from django.db import migrations

ROLE_PERMISSIONS = {"super_admin": ["correct_history"]}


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
    dependencies = [("business", "0003_confirm_payments_permission")]

    operations = [migrations.RunPython(grant, migrations.RunPython.noop)]
