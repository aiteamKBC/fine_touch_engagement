"""Grant the Phase 3A operational permissions to the existing roles (T021, owner-authorised
2026-12-12).

- agent:       calls.handle_calls
- super_admin: calls.view_operations, calls.run_simulation

Additive and idempotent: only missing permissions are added to the existing groups; no group,
user, session, MFA or audit row is changed. The reverse operation is a no-op (nothing deleted).
"""

from django.db import migrations

ROLE_PERMISSIONS = {
    "agent": ["handle_calls"],
    "super_admin": ["view_operations", "run_simulation"],
}


def seed_permissions(apps, schema_editor):
    from django.contrib.auth.management import create_permissions
    from django.contrib.contenttypes.management import create_contenttypes

    # Permissions are normally created after `migrate` finishes; create them now so they can be
    # assigned in this migration.
    app_config = apps.get_app_config("calls")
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
            permission = Permission.objects.get(content_type__app_label="calls", codename=codename)
            group.permissions.add(permission)


class Migration(migrations.Migration):
    dependencies = [
        ("calls", "0001_initial"),
        ("accounts", "0003_seed_roles"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(seed_permissions, migrations.RunPython.noop)]
