"""Concurrent sessions per user (B013 revision 2026-12-31, owner prompt "Allow Concurrent Web
and Mobile Sessions").

Replaces "one active session per user" with "one active session per (user, slot)", slots 1..2
(`policy.MAX_ACTIVE_SESSIONS`). Existing rows get slot 1: before this migration at most one row
per user is active, so the new unique constraint holds for every existing row. The new
constraints are added before the old one is removed, so the table is never unconstrained.

Deployment order: apply this migration first, then deploy the code. The column has a database
default of 1, so the previous code (which revokes every session before inserting one and does
not know the column) keeps working against the new schema; the new code needs the new schema.

Reversal: only possible while no user has two active sessions; revoke second sessions first
(`accounts_usersession` rows with slot 2 and revoked_at NULL), otherwise re-adding
`accounts_usersession_one_active_per_user` fails and the reversal makes no change.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_seed_roles"),
    ]

    operations = [
        migrations.AddField(
            model_name="usersession",
            name="slot",
            field=models.PositiveSmallIntegerField(default=1, db_default=1),
        ),
        migrations.AddConstraint(
            model_name="usersession",
            constraint=models.UniqueConstraint(
                condition=models.Q(("revoked_at__isnull", True)),
                fields=("user", "slot"),
                name="accounts_usersession_one_active_per_slot",
            ),
        ),
        migrations.AddConstraint(
            model_name="usersession",
            constraint=models.CheckConstraint(
                condition=models.Q(("slot__gte", 1), ("slot__lte", 2)),
                name="accounts_usersession_slot_valid",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="usersession",
            name="accounts_usersession_one_active_per_user",
        ),
    ]
