"""Historical payment acceptance of a closed Shopify store (SH-17, owner decision 2027-01-01;
B049 §4.9 item 4b, T037 §7a). PREPARED, NOT APPLIED. Apply after shopify.0005.

- New table `shopify_history_payment_acceptance`: one active row per accepted transaction of a
  closed store (unique while not voided), a fixed basis, a positive amount, an approval
  reference, never deleted (trigger). Empty until the owner-approved `--accept-payments --apply`
  run; until then nothing changes anywhere.

Additive only: no existing table, view or row changes. Reverse drops the trigger and the table.
"""

import django.db.models.deletion
import django.utils.timezone
import uuid
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("shopify", "0005_history_recognition"),
    ]

    operations = [
        migrations.CreateModel(
            name="HistoryPaymentAcceptance",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("transaction_key", models.CharField(max_length=60)),
                ("order_key", models.CharField(max_length=60)),
                ("sale_key", models.CharField(max_length=80)),
                ("payment_key", models.CharField(max_length=90)),
                (
                    "basis",
                    models.CharField(default="shopify_history_payment_acceptance", max_length=40),
                ),
                ("amount", models.DecimalField(decimal_places=2, max_digits=14)),
                ("currency", models.CharField(blank=True, default="", max_length=3)),
                ("approval_reference", models.CharField(max_length=200)),
                ("accepted_by_reference", models.CharField(max_length=200)),
                ("accepted_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("voided_at", models.DateTimeField(blank=True, null=True)),
                ("void_reason", models.CharField(blank=True, default="", max_length=300)),
                ("voided_by_reference", models.CharField(blank=True, default="", max_length=200)),
                (
                    "store",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="payment_acceptances",
                        to="shopify.store",
                    ),
                ),
            ],
            options={
                "db_table": "shopify_history_payment_acceptance",
                "ordering": ("accepted_at", "transaction_key"),
                "default_permissions": (),
                "indexes": [
                    models.Index(fields=["sale_key"], name="shopify_acceptance_sale_idx"),
                    models.Index(fields=["payment_key"], name="shopify_acceptance_payment_idx"),
                ],
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(("voided_at__isnull", True)),
                        fields=("transaction_key",),
                        name="shopify_acceptance_once",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("basis", "shopify_history_payment_acceptance")),
                        name="shopify_acceptance_basis_valid",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("amount__gt", 0)), name="shopify_acceptance_positive"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("approval_reference", ""), _negated=True),
                        name="shopify_acceptance_approved",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("void_reason", ""), ("voided_at__isnull", True)),
                            models.Q(
                                ("voided_at__isnull", False),
                                models.Q(("void_reason", ""), _negated=True),
                            ),
                            _connector="OR",
                        ),
                        name="shopify_acceptance_void_valid",
                    ),
                ],
            },
        ),
        migrations.RunSQL(
            sql="CREATE TRIGGER shopify_no_delete_history_payment_acceptance BEFORE DELETE ON"
            " public.shopify_history_payment_acceptance FOR EACH ROW EXECUTE FUNCTION"
            " public.shopify_forbid_delete()",
            reverse_sql="DROP TRIGGER IF EXISTS shopify_no_delete_history_payment_acceptance"
            " ON public.shopify_history_payment_acceptance",
        ),
    ]
