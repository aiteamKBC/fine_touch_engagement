"""Seed the application roles (T005 option A, approved 2026-12-12).

Groups `super_admin` and `agent` with their permissions (apps/accounts/roles.py). Additive and
idempotent: existing groups are kept and only missing permissions are added. The reverse
operation is a no-op (no data is deleted).
"""

from django.db import migrations

ROLE_PERMISSIONS = {
    "super_admin": [("accounts", "manage_users"), ("audit", "view_auditevent")],
    "agent": [("accounts", "access_agent_workspace")],
}


def seed_roles(apps, schema_editor):
    from django.contrib.auth.management import create_permissions
    from django.contrib.contenttypes.management import create_contenttypes

    # Permissions are normally created after `migrate` finishes; create them now so they can be
    # assigned in this migration.
    for label in ("accounts", "audit"):
        app_config = apps.get_app_config(label)
        app_config.models_module = True
        create_contenttypes(app_config, apps=apps, verbosity=0)
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None

    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    for role, perms in ROLE_PERMISSIONS.items():
        group, _created = Group.objects.get_or_create(name=role)
        for app_label, codename in perms:
            permission = Permission.objects.get(
                content_type__app_label=app_label, codename=codename
            )
            group.permissions.add(permission)


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0002_phase2_identity"),
        ("audit", "0001_initial"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(seed_roles, migrations.RunPython.noop)]
