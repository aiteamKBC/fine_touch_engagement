"""UAT cleanup register and owner-approved historical payment settlement (final B042 owner
decisions, owner prompt "Complete the final targeted corrections to B042", 2026-12-28).

PREPARED, NOT APPLIED. Apply after business.0008 and before unified.0006 through the guarded
procedure (Engineering/ENVIRONMENTS.md §4). Creates two empty tables; writes no business data.

- `business_uat_cleanup`: acceptance-test records a Super Admin explicitly removed from the
  business figures (never deleted; unified.0006 reads an active row as `is_test`). Append-only:
  the trigger refuses deletes and every change except restoring a row once.
- `business_historical_settlement`: imported historical sales with an unpaid or unknown payment
  status that the owner approved to treat as paid for the historical baseline (evidence basis
  `historical_settlement`). Append-only: the trigger refuses deletes and every change except
  voiding a row once. One active row per sale. Nothing writes here except the owner-approved
  `manage.py historical_settlement --apply` run.
- `business.uat_cleanup`: permission row, granted to the existing `super_admin` group only
  (never creates a group). Reverse leaves the grant (no-op).

Reverse drops both tables (PostgreSQL refuses nothing here; run the reverse only while both are
empty — see the release runbook).
"""

import django.db.models.deletion
import django.utils.timezone
import uuid
from django.conf import settings
from django.db import migrations, models


GUARD_SQL = """
CREATE FUNCTION business_uat_cleanup_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'UAT cleanup evidence is never deleted' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.restored_at IS NOT NULL
     OR NEW.id IS DISTINCT FROM OLD.id OR NEW.batch_id IS DISTINCT FROM OLD.batch_id
     OR NEW.record_kind IS DISTINCT FROM OLD.record_kind
     OR NEW.record_key IS DISTINCT FROM OLD.record_key OR NEW.reason IS DISTINCT FROM OLD.reason
     OR NEW.impact IS DISTINCT FROM OLD.impact OR NEW.cleaned_by_id IS DISTINCT FROM OLD.cleaned_by_id
     OR NEW.cleaned_at IS DISTINCT FROM OLD.cleaned_at THEN
    RAISE EXCEPTION 'UAT cleanup evidence is append-only' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END
$$;
CREATE TRIGGER business_uat_cleanup_guard BEFORE UPDATE OR DELETE ON business_uat_cleanup
  FOR EACH ROW EXECUTE FUNCTION business_uat_cleanup_guard();
CREATE FUNCTION business_historical_settlement_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    RAISE EXCEPTION 'settlements are never deleted' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.voided_at IS NOT NULL
     OR NEW.id IS DISTINCT FROM OLD.id OR NEW.batch_id IS DISTINCT FROM OLD.batch_id
     OR NEW.sale_id IS DISTINCT FROM OLD.sale_id OR NEW.sale_key IS DISTINCT FROM OLD.sale_key
     OR NEW.original_payment_status IS DISTINCT FROM OLD.original_payment_status
     OR NEW.amount IS DISTINCT FROM OLD.amount OR NEW.currency IS DISTINCT FROM OLD.currency
     OR NEW.approval_reference IS DISTINCT FROM OLD.approval_reference
     OR NEW.reason IS DISTINCT FROM OLD.reason OR NEW.settled_by_id IS DISTINCT FROM OLD.settled_by_id
     OR NEW.settled_at IS DISTINCT FROM OLD.settled_at THEN
    RAISE EXCEPTION 'settlements are append-only' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END
$$;
CREATE TRIGGER business_historical_settlement_guard
  BEFORE UPDATE OR DELETE ON business_historical_settlement
  FOR EACH ROW EXECUTE FUNCTION business_historical_settlement_guard();
"""
UNGUARD_SQL = """
DROP TRIGGER IF EXISTS business_historical_settlement_guard ON business_historical_settlement;
DROP FUNCTION IF EXISTS business_historical_settlement_guard();
DROP TRIGGER IF EXISTS business_uat_cleanup_guard ON business_uat_cleanup;
DROP FUNCTION IF EXISTS business_uat_cleanup_guard();
"""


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
        codename="uat_cleanup",
        defaults={"name": "Remove selected acceptance-test records from business figures"},
    )
    group = Group.objects.filter(name="super_admin").first()
    if group is not None:  # roles are seeded by accounts.0003; never create them here
        group.permissions.add(permission)


class Migration(migrations.Migration):
    dependencies = [
        ("business", "0008_merge_and_interactions"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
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
                    (
                        "uat_cleanup",
                        "Remove selected acceptance-test records from business figures",
                    ),
                ),
            },
        ),
        migrations.CreateModel(
            name="HistoricalSettlement",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("batch_id", models.UUIDField()),
                ("sale_id", models.UUIDField()),
                ("sale_key", models.CharField(max_length=80)),
                (
                    "original_payment_status",
                    models.CharField(blank=True, default="", max_length=30),
                ),
                ("amount", models.DecimalField(decimal_places=2, max_digits=14)),
                ("currency", models.CharField(blank=True, default="", max_length=3)),
                ("approval_reference", models.CharField(max_length=300)),
                ("reason", models.CharField(max_length=500)),
                ("settled_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("voided_at", models.DateTimeField(blank=True, null=True)),
                ("void_reason", models.CharField(blank=True, default="", max_length=500)),
                (
                    "settled_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "voided_by",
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
                "db_table": "business_historical_settlement",
                "ordering": ("-settled_at", "-id"),
                "default_permissions": (),
                "indexes": [models.Index(fields=["batch_id"], name="business_hset_batch_idx")],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("amount__gt", 0)), name="business_hset_amount_positive"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("sale_key__startswith", "historical_import:")),
                        name="business_hset_historical_only",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("original_payment_status__in", ("paid", "returned")), _negated=True
                        ),
                        name="business_hset_unpaid_or_unknown",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("approval_reference", ""), _negated=True),
                            models.Q(("reason", ""), _negated=True),
                        ),
                        name="business_hset_approval_present",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("voided_at__isnull", True), ("voided_by__isnull", True)),
                            models.Q(("voided_at__isnull", False), ("voided_by__isnull", False)),
                            _connector="OR",
                        ),
                        name="business_hset_void_consistent",
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(("voided_at__isnull", True)),
                        fields=("sale_id",),
                        name="business_hset_one_active",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="UatCleanup",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("batch_id", models.UUIDField()),
                ("record_kind", models.CharField(max_length=20)),
                ("record_key", models.CharField(max_length=200)),
                ("reason", models.CharField(max_length=500)),
                ("impact", models.JSONField(default=dict)),
                ("cleaned_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("restored_at", models.DateTimeField(blank=True, null=True)),
                ("restore_reason", models.CharField(blank=True, default="", max_length=500)),
                (
                    "cleaned_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "restored_by",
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
                "db_table": "business_uat_cleanup",
                "ordering": ("-cleaned_at", "-id"),
                "default_permissions": (),
                "indexes": [models.Index(fields=["batch_id"], name="business_uat_batch_idx")],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            ("record_kind__in", ("sale", "quote_request", "customer"))
                        ),
                        name="business_uat_kind_valid",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("record_key", ""), _negated=True),
                        name="business_uat_key_present",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("record_key__startswith", "historical_import:"), _negated=True
                        ),
                        name="business_uat_not_historical",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("restored_at__isnull", True), ("restored_by__isnull", True)),
                            models.Q(
                                ("restored_at__isnull", False), ("restored_by__isnull", False)
                            ),
                            _connector="OR",
                        ),
                        name="business_uat_restore_consistent",
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(("restored_at__isnull", True)),
                        fields=("record_kind", "record_key"),
                        name="business_uat_one_active",
                    ),
                ],
            },
        ),
        migrations.RunSQL(sql=GUARD_SQL, reverse_sql=UNGUARD_SQL),
        migrations.RunPython(grant, migrations.RunPython.noop),
    ]
