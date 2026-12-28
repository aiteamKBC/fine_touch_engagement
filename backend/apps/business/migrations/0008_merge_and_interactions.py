"""Customer merge permission and the interaction history (B042 / T030, owner prompt "Implement
Customer Identity, Lifecycle, Historical Reconciliation and Customer Merge", 2026-12-28).

PREPARED, NOT APPLIED. Apply after crm.0010 through the guarded procedure
(Engineering/ENVIRONMENTS.md §4).

- `business.merge_customers`: permission row, granted to the existing `super_admin` group only
  (never creates a group; same pattern as business.0003/0004). Reverse leaves the grant (no-op).
- `business_customer_interaction`: append-only interaction history (B042 §6). A trigger refuses
  every update and delete except attaching an unattached interaction to a customer once. Empty
  table; nothing writes to it until a communication platform is approved and integrated.
"""

import django.db.models.deletion
import django.utils.timezone
import uuid
from django.conf import settings
from django.db import migrations, models


GUARD_SQL = """
CREATE FUNCTION business_customer_interaction_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'interactions are never deleted' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.id IS DISTINCT FROM OLD.id OR NEW.channel IS DISTINCT FROM OLD.channel
     OR NEW.direction IS DISTINCT FROM OLD.direction
     OR NEW.platform_system IS DISTINCT FROM OLD.platform_system
     OR NEW.platform_identity IS DISTINCT FROM OLD.platform_identity
     OR NEW.occurred_at IS DISTINCT FROM OLD.occurred_at OR NEW.summary IS DISTINCT FROM OLD.summary
     OR NEW.source_reference IS DISTINCT FROM OLD.source_reference
     OR NEW.recorded_by_id IS DISTINCT FROM OLD.recorded_by_id
     OR NEW.created_at IS DISTINCT FROM OLD.created_at
     OR (OLD.customer_id IS NOT NULL AND NEW.customer_id IS DISTINCT FROM OLD.customer_id) THEN
    RAISE EXCEPTION 'interactions are append-only' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END
$$;
CREATE TRIGGER business_customer_interaction_guard
  BEFORE UPDATE OR DELETE ON business_customer_interaction
  FOR EACH ROW EXECUTE FUNCTION business_customer_interaction_guard();
"""
UNGUARD_SQL = """
DROP TRIGGER IF EXISTS business_customer_interaction_guard ON business_customer_interaction;
DROP FUNCTION IF EXISTS business_customer_interaction_guard();
"""

ROLE_PERMISSIONS = {"super_admin": ["merge_customers"]}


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
    ContentType = apps.get_model("contenttypes", "ContentType")
    content_type = ContentType.objects.get(app_label="business", model="businessaccess")
    permission, _ = Permission.objects.get_or_create(
        content_type=content_type,
        codename="merge_customers",
        defaults={"name": "Merge duplicate customer records"},
    )
    for role in ROLE_PERMISSIONS:
        group = Group.objects.filter(name=role).first()
        if group is None:  # roles are seeded by accounts.0003; never create them here
            continue
        group.permissions.add(permission)


class Migration(migrations.Migration):
    dependencies = [
        ("business", "0007_customer_profile"),
        ("crm", "0010_customer_merge_and_purchase_evidence"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="CustomerInteraction",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("channel", models.CharField(max_length=30)),
                ("direction", models.CharField(max_length=10)),
                ("platform_system", models.CharField(blank=True, default="", max_length=30)),
                ("platform_identity", models.CharField(blank=True, default="", max_length=200)),
                ("occurred_at", models.DateTimeField()),
                ("summary", models.CharField(blank=True, default="", max_length=1000)),
                ("source_reference", models.CharField(blank=True, default="", max_length=200)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "customer",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="crm.customer",
                    ),
                ),
                (
                    "recorded_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "business_customer_interaction",
                "ordering": ("-occurred_at", "-id"),
                "default_permissions": (),
                "indexes": [
                    models.Index(
                        fields=["customer", "occurred_at"], name="business_inter_cust_idx"
                    ),
                    models.Index(
                        fields=["platform_system", "platform_identity"],
                        name="business_inter_platform_idx",
                    ),
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            (
                                "channel__in",
                                (
                                    "phone",
                                    "whatsapp",
                                    "facebook_messenger",
                                    "facebook_comment",
                                    "instagram",
                                    "website_chat",
                                    "email",
                                    "sms",
                                    "in_person",
                                    "other",
                                ),
                            )
                        ),
                        name="business_interaction_channel_valid",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("direction__in", ("inbound", "outbound"))),
                        name="business_interaction_direction_valid",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("platform_system", ""), ("platform_identity", "")),
                            models.Q(
                                models.Q(("platform_system", ""), _negated=True),
                                models.Q(("platform_identity", ""), _negated=True),
                            ),
                            _connector="OR",
                        ),
                        name="business_interaction_platform_pair",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("customer__isnull", False),
                            models.Q(("platform_identity", ""), _negated=True),
                            _connector="OR",
                        ),
                        name="business_interaction_identifiable",
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(("source_reference", ""), _negated=True),
                        fields=("channel", "source_reference"),
                        name="business_interaction_source_unique",
                    ),
                ],
            },
        ),
        migrations.AlterModelOptions(
            name="businessaccess",
            options={
                "default_permissions": (),
                "managed": False,
                "permissions": (
                    ("view_customers", "View customers and Customer 360"),
                    ("manage_customers", "Create customers and update their contact details"),
                    ("view_catalogue", "View the product catalogue"),
                    ("view_sales", "View sales, orders and payments"),
                    ("view_quotes", "View quotation requests and opportunities"),
                    ("view_reports", "View the business dashboard and reports"),
                    (
                        "review_data",
                        "Review identities, product links, test records and held historical rows",
                    ),
                    (
                        "confirm_payments",
                        "Confirm collections and manual refunds through the website",
                    ),
                    ("correct_history", "Complete and correct historical sales records"),
                    ("merge_customers", "Merge duplicate customer records"),
                ),
            },
        ),
        migrations.RunSQL(sql=GUARD_SQL, reverse_sql=UNGUARD_SQL),
        migrations.RunPython(grant, migrations.RunPython.noop),
    ]
