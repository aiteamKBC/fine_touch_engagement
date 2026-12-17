"""Grant the recordings permissions to the Super Admin role (owner-authorised 2026-12-14).

Restricted recording playback (audited) and transcription/summary requests (T026).

Additive and idempotent: only missing permissions are added to the existing group; no group,
user, session, MFA or audit row is changed. The reverse operation is a no-op (nothing deleted).
"""

from django.db import migrations

ROLE_PERMISSIONS = {"super_admin": ["play_recording", "manage_processing"]}


def seed_permissions(apps, schema_editor):
    from django.contrib.auth.management import create_permissions
    from django.contrib.contenttypes.management import create_contenttypes

    app_config = apps.get_app_config("recordings")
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
            permission = Permission.objects.get(content_type__app_label="recordings", codename=codename)
            group.permissions.add(permission)


class Migration(migrations.Migration):
    dependencies = [
        ("recordings", "0001_initial"),
        ("accounts", "0003_seed_roles"),
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
    ]

    operations = [migrations.RunPython(seed_permissions, migrations.RunPython.noop)]
