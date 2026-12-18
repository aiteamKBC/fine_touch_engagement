"""Historical sales records (B037 / T024; restored and extended by B039 / T027, 2026-12-15;
design: Engineering/schema/sales-history.md).

Engagement Center private data in the PostgreSQL schema `sales_history`: the digitised history of
sales made before the e-commerce website, with full source provenance. It is NOT an order
management system: rows never trigger shipments, payment requests, stock changes or messages,
and the website's live orders stay authoritative in the website's own system (B027). Customer
identity stays in the shared CRM (`crm.customer`); this schema references it, never the reverse.

Only `apps.sales_history.services` writes these tables. Nothing here is granted to the website.
"""

import uuid

from django.db import models
from django.db.models import F, Q

from apps.crm.models import Customer
from apps.sales_history import vocabulary as v

SCHEMA = "sales_history"
ORIGIN_HISTORICAL_IMPORT = "historical_import"


def history_table(name: str) -> str:
    return f'{SCHEMA}"."{name}'


class ImportBatch(models.Model):
    """One execution of the import over a set of source files (or one reviewed plan)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    label = models.CharField(max_length=100)
    status = models.CharField(max_length=20, default=v.BATCH_PLANNED)
    country_policy = models.CharField(max_length=10)
    parser_version = models.CharField(max_length=10)
    plan_version = models.CharField(max_length=10)
    plan_digest = models.CharField(max_length=64)
    # [{"file_name", "sha256", "size_bytes"}] — no personal data.
    manifest = models.JSONField(default=list)
    # Aggregate counts and money totals only — no personal data.
    statistics = models.JSONField(default=dict, blank=True)
    actor_reference = models.CharField(max_length=200, blank=True, default="")
    error_code = models.CharField(max_length=100, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = history_table("import_batch")
        default_permissions = ()
        ordering = ("-created_at",)
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=v.BATCH_STATUSES), name="hist_batch_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(country_policy__in=v.COUNTRY_POLICIES), name="hist_batch_policy_valid"
            ),
            models.CheckConstraint(
                condition=Q(plan_digest__regex=r"^[0-9a-f]{64}$"), name="hist_batch_digest_format"
            ),
        ]

    def __str__(self) -> str:
        return f"import batch {self.label} ({self.status})"


class SourceFile(models.Model):
    """A source workbook, identified by its content hash (a renamed copy is the same file)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    sha256 = models.CharField(max_length=64, unique=True)
    file_name = models.CharField(max_length=255)
    size_bytes = models.BigIntegerField()
    sheet_names = models.JSONField(default=list)
    period_year = models.PositiveSmallIntegerField(null=True, blank=True)
    period_month = models.PositiveSmallIntegerField(null=True, blank=True)
    first_batch = models.ForeignKey(ImportBatch, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = history_table("source_file")
        default_permissions = ()
        ordering = ("file_name",)
        constraints = [
            models.CheckConstraint(
                condition=Q(sha256__regex=r"^[0-9a-f]{64}$"), name="hist_file_sha_format"
            ),
            models.CheckConstraint(
                condition=Q(period_month__isnull=True)
                | (Q(period_month__gte=1) & Q(period_month__lte=12)),
                name="hist_file_month_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"source file {self.file_name}"


class SourceRow(models.Model):
    """Every worksheet row, kept with its exact cell texts (staging and permanent provenance).

    Rows that are not imported (review, duplicates, exclusions) stay here with their reason, so
    every source row is accounted for and nothing is silently dropped.
    """

    id = models.BigAutoField(primary_key=True)
    source_file = models.ForeignKey(SourceFile, on_delete=models.PROTECT, related_name="rows")
    sheet_name = models.CharField(max_length=100)
    row_number = models.PositiveIntegerField()
    layout = models.CharField(max_length=20)
    row_kind = models.CharField(max_length=30)
    # Column letter → {"kind", "raw", "formula"}: the cell texts exactly as stored.
    raw_cells = models.JSONField(default=dict)
    # Parsed business values (dates and amounts as strings) and the issues found.
    parsed_values = models.JSONField(default=dict, blank=True)
    issues = models.JSONField(default=list, blank=True)
    dedup_key = models.CharField(max_length=64, blank=True, default="")
    resolution = models.CharField(max_length=20, default=v.RES_PENDING)
    resolution_reason = models.CharField(max_length=50, blank=True, default="")
    duplicate_of = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    last_batch = models.ForeignKey(ImportBatch, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = history_table("source_row")
        default_permissions = ()
        ordering = ("source_file", "sheet_name", "row_number")
        constraints = [
            models.UniqueConstraint(
                fields=["source_file", "sheet_name", "row_number"], name="hist_row_unique"
            ),
            models.CheckConstraint(
                condition=Q(row_kind__in=v.ROW_KINDS), name="hist_row_kind_valid"
            ),
            models.CheckConstraint(condition=Q(layout__in=v.LAYOUTS), name="hist_row_layout_valid"),
            models.CheckConstraint(
                condition=Q(resolution__in=v.RESOLUTIONS), name="hist_row_resolution_valid"
            ),
            models.CheckConstraint(
                condition=~Q(resolution=v.RES_DUPLICATE) | Q(duplicate_of__isnull=False),
                name="hist_row_duplicate_has_original",
            ),
            models.CheckConstraint(
                condition=~Q(resolution=v.RES_IMPORTED) | Q(customer__isnull=False),
                name="hist_row_imported_has_customer",
            ),
            models.CheckConstraint(
                condition=Q(dedup_key="") | Q(dedup_key__regex=r"^[0-9a-f]{64}$"),
                name="hist_row_dedup_format",
            ),
        ]
        indexes = [
            models.Index(
                fields=["resolution", "resolution_reason"], name="hist_row_resolution_idx"
            ),
            models.Index(
                fields=["dedup_key"], condition=~Q(dedup_key=""), name="hist_row_dedup_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.row_kind} row {self.row_number} ({self.resolution})"


class Sale(models.Model):
    """One historical invoiced sale, as recorded in one source row.

    The workbooks give one row per sale with its invoice number, payment and shipment details;
    they do not distinguish orders from invoices or give item quantities, so none are invented:
    the items stay a description, and payment and shipment are attributes of the sale (1:1).
    Snapshots keep the name, phone and address exactly as recorded for that sale.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    origin = models.CharField(max_length=30, default=ORIGIN_HISTORICAL_IMPORT)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="+")
    source_row = models.OneToOneField(SourceRow, on_delete=models.PROTECT, related_name="sale")
    batch = models.ForeignKey(ImportBatch, on_delete=models.PROTECT, related_name="sales")
    dedup_key = models.CharField(max_length=64, unique=True)
    # Invoice and dates
    invoice_number = models.CharField(max_length=50, blank=True, default="")
    sale_date = models.DateField(null=True, blank=True)
    date_as_recorded = models.DateField(null=True, blank=True)  # Excel date before correction
    date_text = models.CharField(max_length=100, blank=True, default="")  # date typed as text
    date_interpretation = models.CharField(max_length=40, blank=True, default="")
    # Snapshots as recorded on the sale
    customer_name_snapshot = models.CharField(max_length=200, blank=True, default="")
    phone_original = models.CharField(max_length=32, blank=True, default="")
    phone_e164 = models.CharField(max_length=16)
    address_snapshot = models.CharField(max_length=1000, blank=True, default="")
    items_description = models.CharField(max_length=2000, blank=True, default="")
    # Money (two decimals; currency not stated in the source: left empty until confirmed)
    currency = models.CharField(max_length=3, blank=True, default="")
    total_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    deduction_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    net_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    net_entry = models.CharField(max_length=10, blank=True, default="")  # formula | typed
    cost_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    # Payment
    payment_method_original = models.CharField(max_length=100, blank=True, default="")
    payment_method_code = models.CharField(max_length=30, blank=True, default="")
    payment_status_original = models.CharField(max_length=50, blank=True, default="")
    payment_status = models.CharField(max_length=20, default=v.STATUS_UNKNOWN)
    collection_details = models.CharField(max_length=200, blank=True, default="")
    # Shipment
    shipping_method_original = models.CharField(max_length=100, blank=True, default="")
    shipping_method_code = models.CharField(max_length=30, blank=True, default="")
    waybill_number = models.CharField(max_length=100, blank=True, default="")
    shipping_or_commission_flag = models.BooleanField(null=True, blank=True)
    sequence_label = models.CharField(max_length=20, blank=True, default="")
    issues = models.JSONField(default=list, blank=True)
    # Source layout (monthly sales ledger or yearly customer register, B039) and, for the
    # register, the paper page or image the line was transcribed from.
    source_layout = models.CharField(max_length=20, default=v.LAYOUT_STANDARD)
    source_page_reference = models.CharField(max_length=200, blank=True, default="")
    # Future synchronisation (T027 §8, design only): when the same transaction later arrives from
    # another source system (e.g. an e-commerce order imported from this history), it is linked
    # here so reports count it once. Empty until such a link is confirmed.
    linked_source_system = models.CharField(max_length=30, blank=True, default="")
    linked_source_reference = models.CharField(max_length=200, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = history_table("sale")
        default_permissions = ()
        ordering = ("sale_date", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(origin=ORIGIN_HISTORICAL_IMPORT), name="hist_sale_origin_valid"
            ),
            models.CheckConstraint(
                condition=Q(payment_status__in=v.PAYMENT_STATUSES), name="hist_sale_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(payment_method_code__in=v.PAYMENT_METHOD_CODES),
                name="hist_sale_payment_code_valid",
            ),
            models.CheckConstraint(
                condition=Q(shipping_method_code__in=v.SHIPPING_METHOD_CODES),
                name="hist_sale_shipping_code_valid",
            ),
            models.CheckConstraint(
                condition=Q(net_entry__in=("", "formula", "typed")),
                name="hist_sale_net_entry_valid",
            ),
            models.CheckConstraint(
                condition=Q(currency="") | Q(currency__regex=r"^[A-Z]{3}$"),
                name="hist_sale_currency_format",
            ),
            models.CheckConstraint(
                condition=Q(total_amount__isnull=True) | Q(total_amount__gte=0),
                name="hist_sale_total_not_negative",
            ),
            models.CheckConstraint(
                condition=Q(deduction_amount__isnull=True) | Q(deduction_amount__gte=0),
                name="hist_sale_deduction_not_negative",
            ),
            models.CheckConstraint(
                condition=Q(phone_e164__regex=r"^\+[1-9][0-9]{6,14}$"), name="hist_sale_phone_e164"
            ),
            models.CheckConstraint(
                condition=Q(date_as_recorded__isnull=True)
                | Q(sale_date__isnull=True)
                | Q(date_as_recorded=F("sale_date"))
                | ~Q(date_interpretation=""),
                name="hist_sale_date_correction_explained",
            ),
            models.CheckConstraint(
                condition=Q(dedup_key__regex=r"^[0-9a-f]{64}$"), name="hist_sale_dedup_format"
            ),
            models.CheckConstraint(
                condition=Q(
                    source_layout__in=(
                        v.LAYOUT_STANDARD,
                        v.LAYOUT_NET_FIRST,
                        v.LAYOUT_CUSTOMER_REGISTER,
                    )
                ),
                name="hist_sale_layout_valid",
            ),
            models.CheckConstraint(
                condition=(Q(linked_source_system="") & Q(linked_source_reference=""))
                | (~Q(linked_source_system="") & ~Q(linked_source_reference="")),
                name="hist_sale_link_complete",
            ),
            # One external transaction is linked to at most one historical sale.
            models.UniqueConstraint(
                fields=["linked_source_system", "linked_source_reference"],
                condition=~Q(linked_source_system=""),
                name="hist_sale_link_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["customer", "sale_date"], name="hist_sale_cust_date_idx"),
            models.Index(fields=["sale_date"], name="hist_sale_date_idx"),
            models.Index(
                fields=["invoice_number"],
                condition=~Q(invoice_number=""),
                name="hist_sale_invoice_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"historical sale {self.pk}"


class ReconciliationLine(models.Model):
    """Source-versus-imported totals per batch and file (aggregates only, no personal data).

    source = every money-bearing source row; difference = source − imported − needs review −
    duplicates; a non-zero difference must have an explanation.
    """

    id = models.BigAutoField(primary_key=True)
    batch = models.ForeignKey(ImportBatch, on_delete=models.PROTECT, related_name="reconciliation")
    source_file = models.ForeignKey(
        SourceFile, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    metric = models.CharField(max_length=40)
    source_value = models.DecimalField(max_digits=16, decimal_places=2)
    imported_value = models.DecimalField(max_digits=16, decimal_places=2)
    needs_review_value = models.DecimalField(max_digits=16, decimal_places=2)
    duplicate_value = models.DecimalField(max_digits=16, decimal_places=2)
    difference = models.DecimalField(max_digits=16, decimal_places=2)
    # The workbook's own control total (cached value of its SUM cell), when it has one.
    control_value = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    control_formula = models.CharField(max_length=200, blank=True, default="")
    explanation = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = history_table("reconciliation_line")
        default_permissions = ()
        ordering = ("batch", "source_file", "metric")
        constraints = [
            models.UniqueConstraint(
                fields=["batch", "source_file", "metric"],
                name="hist_recon_unique",
                nulls_distinct=False,
            ),
            models.CheckConstraint(
                condition=Q(difference=0) | ~Q(explanation=""),
                name="hist_recon_difference_explained",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.metric} reconciliation"


class SaleCorrection(models.Model):
    """One field of a historical sale completed or corrected by an authorised employee.

    Owner prompt "Master Implementation, Remediation & Operational Readiness" (2026-12-18, §7):
    staff may complete or correct historical sales when reliable information becomes available.
    The sale row holds the current value (every report reads it); this table is the permanent,
    append-only history of each change: previous and new value, reason, evidence, employee and
    time. The imported originals also stay in `source_row.raw_cells` / `parsed_values`. Rows are
    never updated or deleted (database triggers refuse it). Written only by
    `apps.sales_history.corrections`.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    # One correction request may change several fields: they share `correction_group`.
    correction_group = models.UUIDField(db_index=True)
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="corrections")
    field = models.CharField(max_length=40)
    # Values as text ("" = empty; None = unknown/NULL), exactly as stored before and after.
    # NULL is deliberate: it records an unknown value, which must stay distinct from "".
    previous_value = models.CharField(max_length=2000, null=True, blank=True)  # noqa: DJ001
    new_value = models.CharField(max_length=2000, null=True, blank=True)  # noqa: DJ001
    reason = models.CharField(max_length=500)
    evidence_reference = models.CharField(max_length=200, blank=True, default="")
    actor = models.ForeignKey(
        "accounts.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    actor_reference = models.CharField(max_length=200)
    request_id = models.CharField(max_length=100, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = history_table("sale_correction")
        default_permissions = ()
        ordering = ("-created_at", "field")
        constraints = [
            models.CheckConstraint(
                condition=Q(field__in=v.CORRECTABLE_FIELDS), name="hist_corr_field_valid"
            ),
            models.CheckConstraint(condition=~Q(reason=""), name="hist_corr_reason_required"),
            models.CheckConstraint(
                condition=~Q(actor_reference=""), name="hist_corr_actor_required"
            ),
        ]
        indexes = [models.Index(fields=["sale", "created_at"], name="hist_corr_sale_idx")]

    def __str__(self) -> str:
        return f"correction of {self.field} on historical sale {self.sale_id}"
