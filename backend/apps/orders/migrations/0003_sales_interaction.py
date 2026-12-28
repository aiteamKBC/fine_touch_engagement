"""Unified sales workspace (B043 / T031; schema: Engineering/schema/sales-workspace.md).

Two append-only tables: `orders_sales_interaction` (one saved workspace outcome and the existing
record it produced) and `orders_sales_interaction_line` (products discussed: catalogue snapshot
and quantity). Rows are never updated or deleted (triggers reuse the orders.0002 functions
`orders_append_only` and `orders_forbid_delete`). No existing table, view or row is changed.
Reverse: drops the triggers and both tables (only before any workspace use in production).
"""

import django.db.models.deletion
import django.utils.timezone
import uuid
from django.conf import settings
from django.db import migrations, models


TRIGGERS = [
    "CREATE TRIGGER orders_sales_interaction_append_only BEFORE UPDATE ON orders_sales_interaction FOR EACH ROW EXECUTE FUNCTION orders_append_only()",
    "CREATE TRIGGER orders_sales_interaction_no_delete BEFORE DELETE ON orders_sales_interaction FOR EACH ROW EXECUTE FUNCTION orders_forbid_delete()",
    "CREATE TRIGGER orders_sales_interaction_line_append_only BEFORE UPDATE ON orders_sales_interaction_line FOR EACH ROW EXECUTE FUNCTION orders_append_only()",
    "CREATE TRIGGER orders_sales_interaction_line_no_delete BEFORE DELETE ON orders_sales_interaction_line FOR EACH ROW EXECUTE FUNCTION orders_forbid_delete()",
]
DROP_TRIGGERS = [
    "DROP TRIGGER IF EXISTS orders_sales_interaction_append_only ON orders_sales_interaction",
    "DROP TRIGGER IF EXISTS orders_sales_interaction_no_delete ON orders_sales_interaction",
    "DROP TRIGGER IF EXISTS orders_sales_interaction_line_append_only ON orders_sales_interaction_line",
    "DROP TRIGGER IF EXISTS orders_sales_interaction_line_no_delete ON orders_sales_interaction_line",
]


class Migration(migrations.Migration):
    dependencies = [
        ("business", "0009_uat_cleanup_and_historical_settlement"),
        ("crm", "0010_customer_merge_and_purchase_evidence"),
        ("leads", "0004_opportunity_pipeline"),
        ("orders", "0002_integrity_and_seed"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="SalesInteraction",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("request_key", models.UUIDField()),
                ("outcome", models.CharField(max_length=20)),
                ("sales_channel", models.CharField(max_length=20)),
                ("direction", models.CharField(max_length=10)),
                ("notes", models.CharField(blank=True, default="", max_length=1000)),
                ("converted", models.BooleanField(default=False)),
                ("follow_up_due_at", models.DateTimeField(blank=True, null=True)),
                ("lost_reason", models.CharField(blank=True, default="", max_length=30)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "created_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "customer",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="crm.customer",
                    ),
                ),
                (
                    "interaction",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="business.customerinteraction",
                    ),
                ),
                (
                    "opportunity",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="leads.opportunity",
                    ),
                ),
                (
                    "order",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="orders.order",
                    ),
                ),
                (
                    "quotation",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="orders.quotation",
                    ),
                ),
                (
                    "reservation",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="orders.reservation",
                    ),
                ),
            ],
            options={
                "db_table": "orders_sales_interaction",
                "ordering": ("-created_at", "-id"),
                "default_permissions": (),
            },
        ),
        migrations.CreateModel(
            name="SalesInteractionLine",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid7, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("position", models.PositiveSmallIntegerField()),
                ("product_key", models.CharField(blank=True, default="", max_length=220)),
                ("variant_key", models.CharField(blank=True, default="", max_length=220)),
                ("master_product_id", models.UUIDField(blank=True, null=True)),
                ("is_custom", models.BooleanField(default=False)),
                ("title", models.CharField(max_length=300)),
                ("title_en", models.CharField(blank=True, default="", max_length=300)),
                ("sku", models.CharField(blank=True, default="", max_length=100)),
                ("description", models.CharField(blank=True, default="", max_length=500)),
                (
                    "catalogue_unit_price",
                    models.DecimalField(blank=True, decimal_places=2, max_digits=12, null=True),
                ),
                ("quantity", models.PositiveIntegerField()),
                (
                    "interaction",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="lines",
                        to="orders.salesinteraction",
                    ),
                ),
            ],
            options={
                "db_table": "orders_sales_interaction_line",
                "ordering": ("interaction", "position"),
                "default_permissions": (),
            },
        ),
        migrations.AddIndex(
            model_name="salesinteraction",
            index=models.Index(fields=["customer", "-created_at"], name="orders_sint_customer_idx"),
        ),
        migrations.AddIndex(
            model_name="salesinteraction",
            index=models.Index(fields=["opportunity", "-created_at"], name="orders_sint_opp_idx"),
        ),
        migrations.AddConstraint(
            model_name="salesinteraction",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "outcome__in",
                        ("lead", "follow_up", "quotation", "reservation", "order", "no_sale"),
                    )
                ),
                name="orders_sint_outcome_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="salesinteraction",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    (
                        "sales_channel__in",
                        (
                            "phone",
                            "whatsapp",
                            "facebook",
                            "instagram",
                            "showroom",
                            "website_assisted",
                            "corporate",
                            "other",
                        ),
                    )
                ),
                name="orders_sint_channel_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="salesinteraction",
            constraint=models.CheckConstraint(
                condition=models.Q(("direction__in", ("inbound", "outbound"))),
                name="orders_sint_direction_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="salesinteraction",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("outcome__in", ("lead", "follow_up", "no_sale")), _negated=True),
                    ("opportunity__isnull", False),
                    _connector="OR",
                ),
                name="orders_sint_opportunity_outcome",
            ),
        ),
        migrations.AddConstraint(
            model_name="salesinteraction",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("outcome", "quotation"), _negated=True),
                    ("quotation__isnull", False),
                    _connector="OR",
                ),
                name="orders_sint_quotation_outcome",
            ),
        ),
        migrations.AddConstraint(
            model_name="salesinteraction",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("outcome", "reservation"), _negated=True),
                    ("reservation__isnull", False),
                    _connector="OR",
                ),
                name="orders_sint_reservation_outcome",
            ),
        ),
        migrations.AddConstraint(
            model_name="salesinteraction",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("outcome", "order"), _negated=True),
                    ("order__isnull", False),
                    _connector="OR",
                ),
                name="orders_sint_order_outcome",
            ),
        ),
        migrations.AddConstraint(
            model_name="salesinteraction",
            constraint=models.CheckConstraint(
                condition=models.Q(("converted", False), ("outcome", "order"), _connector="OR"),
                name="orders_sint_converted_is_order",
            ),
        ),
        migrations.AddConstraint(
            model_name="salesinteraction",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("outcome", "follow_up"), _negated=True),
                    ("follow_up_due_at__isnull", False),
                    _connector="OR",
                ),
                name="orders_sint_follow_up_has_due",
            ),
        ),
        migrations.AddConstraint(
            model_name="salesinteraction",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("outcome", "no_sale"), models.Q(("lost_reason", ""), _negated=True)),
                    models.Q(models.Q(("outcome", "no_sale"), _negated=True), ("lost_reason", "")),
                    _connector="OR",
                ),
                name="orders_sint_lost_reason_consistent",
            ),
        ),
        migrations.AddConstraint(
            model_name="salesinteraction",
            constraint=models.UniqueConstraint(
                fields=("created_by", "request_key"), name="orders_sint_one_per_request"
            ),
        ),
        migrations.AddConstraint(
            model_name="salesinteractionline",
            constraint=models.CheckConstraint(
                condition=models.Q(("quantity__gte", 1), ("quantity__lte", 10000)),
                name="orders_sintline_quantity_range",
            ),
        ),
        migrations.AddConstraint(
            model_name="salesinteractionline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(("is_custom", True), ("product_key", "")),
                    models.Q(("is_custom", False), models.Q(("product_key", ""), _negated=True)),
                    _connector="OR",
                ),
                name="orders_sintline_product_or_custom",
            ),
        ),
        migrations.AddConstraint(
            model_name="salesinteractionline",
            constraint=models.CheckConstraint(
                condition=models.Q(("title__regex", "\\S")), name="orders_sintline_title_present"
            ),
        ),
        migrations.AddConstraint(
            model_name="salesinteractionline",
            constraint=models.UniqueConstraint(
                fields=("interaction", "position"), name="orders_sintline_position_unique"
            ),
        ),
        migrations.RunSQL(
            sql=TRIGGERS,
            reverse_sql=DROP_TRIGGERS,
        ),
    ]
