"""Permission holder for the business CRM (no table is created: managed = False)."""

from django.db import migrations, models

from apps.business.models import PERMISSIONS


class Migration(migrations.Migration):
    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name="BusinessAccess",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ],
            options={
                "managed": False,
                "db_table": "business_access_unused",
                "default_permissions": (),
                "permissions": PERMISSIONS,
            },
        ),
    ]
