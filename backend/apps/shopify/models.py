# ruff: noqa: DJ008  (copy rows inherit __str__ from MirrorRow)
"""Shopify commerce integration (B049 / T037).

Tables in schema public (`shopify_*`): store connections, the raw webhook event store,
synchronisation runs and Shopify privacy requests. The local copy of each store lives in schema
`src_shopify`: every row carries its store and a key `<store_ref>:<shopify numeric id>`, so two
stores never collide. Shopify is the system of record: the copy is written only from Shopify data
(webhooks, import, reconciliation) and never sent back. Deletions are tombstones (`removed_at`).

Credentials are never stored: a store's `credential_ref` names the environment variables
`FTEC_SHOPIFY_CLIENT_ID_<REF>` / `FTEC_SHOPIFY_CLIENT_SECRET_<REF>` read at call time.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.shopify import vocabulary as v

USER = settings.AUTH_USER_MODEL


def _in(field: str, values) -> Q:
    return Q(**{f"{field}__in": tuple(values)})


def _src(table: str) -> str:
    return f'src_shopify"."{table}'


class ShopifyAccess(models.Model):
    """Unmanaged model without a table: gives the module's permissions a content type."""

    class Meta:
        managed = False
        db_table = "shopify_access_unused"  # never created or queried
        default_permissions = ()
        permissions = (
            ("manage_stores", "Manage Shopify stores, their health, events and privacy requests"),
            ("view_reports", "See the Shopify store report and its amounts"),
        )

    def __str__(self) -> str:
        return "shopify access"


class Store(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    ref = models.CharField(max_length=20, unique=True)
    shop_domain = models.CharField(max_length=120, unique=True)
    name_ar = models.CharField(max_length=120)
    name_en = models.CharField(max_length=120)
    currency = models.CharField(max_length=3, default="EGP")
    status = models.CharField(max_length=20, default=v.STORE_DISABLED)
    credential_ref = models.CharField(max_length=40)
    webhooks_enabled = models.BooleanField(default=False)
    sync_enabled = models.BooleanField(default=False)
    reconcile_cursor = models.DateTimeField(null=True, blank=True)
    last_import_at = models.DateTimeField(null=True, blank=True)
    last_reconcile_at = models.DateTimeField(null=True, blank=True)
    last_event_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=60, blank=True, default="")  # code only
    last_error_at = models.DateTimeField(null=True, blank=True)
    health = models.CharField(max_length=20, default=v.HEALTH_UNKNOWN)
    health_checked_at = models.DateTimeField(null=True, blank=True)
    uninstalled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(
        USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "shopify_store"
        default_permissions = ()
        ordering = ("ref",)
        constraints = [
            models.CheckConstraint(
                condition=Q(ref__regex=v.STORE_REF_PATTERN), name="shopify_store_ref_valid"
            ),
            models.CheckConstraint(
                condition=Q(shop_domain__regex=v.SHOP_DOMAIN_PATTERN),
                name="shopify_store_domain_valid",
            ),
            models.CheckConstraint(
                condition=Q(credential_ref__regex=v.CREDENTIAL_REF_PATTERN),
                name="shopify_store_credential_valid",
            ),
            models.CheckConstraint(
                condition=Q(currency__regex=v.CURRENCY_PATTERN), name="shopify_store_currency_valid"
            ),
            models.CheckConstraint(
                condition=_in("status", v.STORE_STATES), name="shopify_store_status_valid"
            ),
            models.CheckConstraint(
                condition=_in("health", v.HEALTH_STATES), name="shopify_store_health_valid"
            ),
            models.CheckConstraint(
                condition=~Q(name_ar="") & ~Q(name_en=""), name="shopify_store_names_present"
            ),
        ]

    def __str__(self) -> str:
        return self.ref


class WebhookEvent(models.Model):
    """Raw event store: every verified delivery is kept once per (store, webhook ID)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="events")
    webhook_id = models.CharField(max_length=100)
    topic = models.CharField(max_length=60)
    api_version = models.CharField(max_length=20, blank=True, default="")
    triggered_at = models.DateTimeField(null=True, blank=True)
    shopify_event_id = models.CharField(max_length=100, blank=True, default="")
    payload = models.JSONField(default=dict)
    payload_sha256 = models.CharField(max_length=64)
    received_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=20, default=v.E_RECEIVED)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=60, blank=True, default="")  # code only, no PII
    processed_at = models.DateTimeField(null=True, blank=True)
    payload_purged_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "shopify_webhook_event"
        default_permissions = ()
        ordering = ("-received_at", "-id")
        constraints = [
            models.UniqueConstraint(fields=["store", "webhook_id"], name="shopify_event_once"),
            models.CheckConstraint(
                condition=_in("status", v.EVENT_STATES), name="shopify_event_status_valid"
            ),
            models.CheckConstraint(condition=~Q(webhook_id=""), name="shopify_event_id_present"),
        ]
        indexes = [
            models.Index(fields=["status", "next_attempt_at"], name="shopify_event_retry_idx"),
            models.Index(fields=["store", "-received_at"], name="shopify_event_store_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.topic} {self.status}"


class SyncRun(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="runs")
    kind = models.CharField(max_length=20)
    status = models.CharField(max_length=20, default=v.RUN_RUNNING)
    started_at = models.DateTimeField(default=timezone.now)
    finished_at = models.DateTimeField(null=True, blank=True)
    since = models.DateTimeField(null=True, blank=True)
    counts = models.JSONField(default=dict)
    error_code = models.CharField(max_length=60, blank=True, default="")
    started_by = models.ForeignKey(
        USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # Progress of a background run (B049 finalisation): the resource being read and the time of
    # the last completed page (a run without progress for RUN_STALL_TIMEOUT is closed as failed).
    current_resource = models.CharField(max_length=30, blank=True, default="")
    progressed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "shopify_sync_run"
        default_permissions = ()
        ordering = ("-started_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=_in("kind", v.RUN_KINDS), name="shopify_run_kind_valid"
            ),
            models.CheckConstraint(
                condition=_in("status", v.RUN_STATES), name="shopify_run_status_valid"
            ),
        ]


class PrivacyRequest(models.Model):
    """Shopify privacy webhooks (customer data request, customer redaction, shop redaction).
    The Shopify customer ID is kept (needed to find the records); no other personal data."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="privacy_requests")
    kind = models.CharField(max_length=30)
    shopify_customer_id = models.BigIntegerField(null=True, blank=True)
    orders_requested = models.JSONField(default=list)
    received_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=20, default=v.PRIVACY_OPEN)
    redacted_records = models.PositiveIntegerField(default=0)
    completed_at = models.DateTimeField(null=True, blank=True)
    completed_by = models.ForeignKey(
        USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    event = models.OneToOneField(
        WebhookEvent, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        db_table = "shopify_privacy_request"
        default_permissions = ()
        ordering = ("-received_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=_in("kind", v.PRIVACY_KINDS), name="shopify_privacy_kind_valid"
            ),
            models.CheckConstraint(
                condition=_in("status", v.PRIVACY_STATES), name="shopify_privacy_status_valid"
            ),
        ]


class IdentityBaseline(models.Model):
    """What a linked Shopify identity looked like when last observed (SH-9; the Shopify
    counterpart of `sync.identity_baseline`, which belongs to the website channels). Keyed hashes
    only (HMAC with the server secret), never the values; blanked by a privacy redaction."""

    id = models.BigAutoField(primary_key=True)
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="+")
    reference_type = models.CharField(max_length=40)
    external_id = models.CharField(max_length=60)  # "<store_ref>:<shopify id>"
    customer = models.ForeignKey("crm.Customer", on_delete=models.PROTECT, related_name="+")
    name_hash = models.CharField(max_length=64, blank=True, default="")
    phone_hash = models.CharField(max_length=64, blank=True, default="")
    email_hash = models.CharField(max_length=64, blank=True, default="")
    observed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "shopify_identity_baseline"
        default_permissions = ()
        ordering = ("reference_type", "external_id")
        constraints = [
            models.UniqueConstraint(
                fields=["reference_type", "external_id"], name="shopify_baseline_unique"
            ),
        ]

    def __str__(self) -> str:
        return f"baseline {self.reference_type}:{self.external_id}"


class IdentityChange(models.Model):
    """A later change of a linked Shopify identity (SH-9), under the website channels' rules: one
    open record per field and observed value, never applied to the CRM customer. Staff review it
    and record what they did. Hashes only, never the values."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="identity_changes")
    reference_type = models.CharField(max_length=40)
    external_id = models.CharField(max_length=60)
    customer = models.ForeignKey("crm.Customer", on_delete=models.PROTECT, related_name="+")
    field_name = models.CharField(max_length=10)
    rule = models.CharField(max_length=60)
    crm_value_hash = models.CharField(max_length=64, blank=True, default="")
    source_value_hash = models.CharField(max_length=64, blank=True, default="")
    status = models.CharField(max_length=20, default=v.CHANGE_OPEN)
    outcome = models.CharField(max_length=20, blank=True, default="")
    reviewed_by = models.ForeignKey(
        USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    detected_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "shopify_identity_change"
        default_permissions = ()
        ordering = ("-detected_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=_in("status", v.CHANGE_STATES), name="shopify_change_status_valid"
            ),
            models.CheckConstraint(
                condition=_in("rule", v.CHANGE_RULES), name="shopify_change_rule_valid"
            ),
            models.CheckConstraint(
                condition=_in("field_name", v.CHANGE_FIELDS), name="shopify_change_field_valid"
            ),
            models.CheckConstraint(
                condition=Q(status=v.CHANGE_OPEN, outcome="")
                | Q(status=v.CHANGE_REVIEWED, outcome__in=v.CHANGE_OUTCOMES),
                name="shopify_change_outcome_valid",
            ),
            models.UniqueConstraint(
                fields=["reference_type", "external_id", "field_name", "source_value_hash"],
                condition=Q(status=v.CHANGE_OPEN),
                name="shopify_change_open_unique",
            ),
        ]
        indexes = [models.Index(fields=["store", "status"], name="shopify_change_store_idx")]

    def __str__(self) -> str:
        return f"change {self.external_id}:{self.field_name}"


class HistoryBatch(models.Model):
    """One execution of the one-time historical import of a former store from its CSV exports.
    Aggregates only (counts and money totals as text), never personal data."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="history_batches")
    status = models.CharField(max_length=20, default=v.HISTORY_BATCH_COMPLETED)
    parser_version = models.CharField(max_length=10)
    plan_digest = models.CharField(max_length=64)
    # [{"kind", "file_name", "sha256", "size_bytes", "rows"}]
    manifest = models.JSONField(default=list)
    statistics = models.JSONField(default=dict)
    reconciliation = models.JSONField(default=dict)
    approval_reference = models.CharField(max_length=200)
    actor_reference = models.CharField(max_length=200)
    created_at = models.DateTimeField(default=timezone.now)
    reverted_at = models.DateTimeField(null=True, blank=True)
    reverted_by_reference = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        db_table = "shopify_history_batch"
        default_permissions = ()
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=_in("status", v.HISTORY_BATCH_STATES),
                name="shopify_history_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(plan_digest__regex=r"^[0-9a-f]{64}$"),
                name="shopify_history_digest_format",
            ),
            models.CheckConstraint(
                condition=~Q(approval_reference=""), name="shopify_history_approval_present"
            ),
            models.CheckConstraint(
                condition=Q(status=v.HISTORY_BATCH_REVERTED, reverted_at__isnull=False)
                | (~Q(status=v.HISTORY_BATCH_REVERTED) & Q(reverted_at__isnull=True)),
                name="shopify_history_revert_consistent",
            ),
        ]

    def __str__(self) -> str:
        return f"history batch {self.pk} ({self.status})"


class HistoryRecord(models.Model):
    """What the historical import did with one source record. The source key is a Shopify ID,
    product handle or discount name (never personal data). A held record keeps its parsed
    payload so a Super Admin decision can import it later; nothing else keeps a payload."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    batch = models.ForeignKey(HistoryBatch, on_delete=models.PROTECT, related_name="records")
    entity = models.CharField(max_length=30)
    source_key = models.CharField(max_length=300)
    target_key = models.CharField(max_length=80, blank=True, default="")
    action = models.CharField(max_length=20)
    reason = models.CharField(max_length=40, blank=True, default="")
    matched_sale_keys = models.JSONField(default=list)
    content_hash = models.CharField(max_length=64)
    payload = models.JSONField(null=True, blank=True)
    resolution = models.CharField(max_length=20, blank=True, default="")
    resolved_by_reference = models.CharField(max_length=200, blank=True, default="")
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "shopify_history_record"
        default_permissions = ()
        ordering = ("batch", "entity", "source_key")
        constraints = [
            models.UniqueConstraint(
                fields=["batch", "entity", "source_key"], name="shopify_history_record_once"
            ),
            models.CheckConstraint(
                condition=_in("entity", v.HISTORY_ENTITIES), name="shopify_history_entity_valid"
            ),
            models.CheckConstraint(
                condition=_in("action", v.HISTORY_ACTIONS), name="shopify_history_action_valid"
            ),
            models.CheckConstraint(
                condition=_in("reason", v.HISTORY_REASONS), name="shopify_history_reason_valid"
            ),
            models.CheckConstraint(
                condition=Q(resolution="", resolved_at__isnull=True)
                | Q(
                    action=v.H_HELD, resolution__in=v.HISTORY_RESOLUTIONS, resolved_at__isnull=False
                ),
                name="shopify_history_resolution_valid",
            ),
            models.CheckConstraint(
                condition=Q(payload__isnull=True) | Q(action=v.H_HELD),
                name="shopify_history_payload_only_held",
            ),
        ]
        indexes = [
            models.Index(fields=["action", "resolution"], name="shopify_history_review_idx"),
            models.Index(fields=["entity", "source_key"], name="shopify_history_source_idx"),
        ]

    def __str__(self) -> str:
        return f"history {self.entity}:{self.source_key} ({self.action})"


class HistoryRecognition(models.Model):
    """Owner-approved historical sale recognition of one order of a closed (former) Shopify store
    (SH-14, owner decision 2026-12-30). A fulfilled, non-cancelled, non-refunded order of the
    former store counts as a confirmed sale for figures, purchase history and lifecycle, on this
    separate, audited basis. Nothing about the order changes: no delivery event, payment,
    verification or collection is recorded. Never for an active store or any other channel.
    Voiding (with a reason) withdraws the recognition; rows are never deleted."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="recognitions")
    order_key = models.CharField(max_length=60)
    sale_key = models.CharField(max_length=80)
    basis = models.CharField(max_length=40, default=v.RECOGNITION_BASIS)
    net_amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    approval_reference = models.CharField(max_length=200)
    recognised_by_reference = models.CharField(max_length=200)
    recognised_at = models.DateTimeField(default=timezone.now)
    voided_at = models.DateTimeField(null=True, blank=True)
    void_reason = models.CharField(max_length=300, blank=True, default="")
    voided_by_reference = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        db_table = "shopify_history_recognition"
        default_permissions = ()
        ordering = ("recognised_at", "order_key")
        constraints = [
            models.UniqueConstraint(
                fields=["order_key"],
                condition=Q(voided_at__isnull=True),
                name="shopify_recognition_once",
            ),
            models.CheckConstraint(
                condition=Q(basis=v.RECOGNITION_BASIS), name="shopify_recognition_basis_valid"
            ),
            models.CheckConstraint(
                condition=~Q(approval_reference=""), name="shopify_recognition_approved"
            ),
            models.CheckConstraint(
                condition=Q(voided_at__isnull=True, void_reason="")
                | (Q(voided_at__isnull=False) & ~Q(void_reason="")),
                name="shopify_recognition_void_valid",
            ),
        ]
        indexes = [models.Index(fields=["sale_key"], name="shopify_recognition_sale_idx")]

    def __str__(self) -> str:
        return f"recognition {self.order_key}"


class HistoryPaymentAcceptance(models.Model):
    """Owner-approved acceptance of one successful payment recorded in a closed (former) Shopify
    store's own historical exports (SH-17, owner decision 2027-01-01). The recorded money keeps
    its amount and is already counted as collected; acceptance only gives it a separate, audited
    evidence basis (`historical_acceptance`), so it leaves the verification queue. It is never
    gateway- or staff-verified, changes no imported record, and applies only to closed stores.
    Voiding (with a reason) withdraws it; rows are never deleted."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="payment_acceptances")
    transaction_key = models.CharField(max_length=60)
    order_key = models.CharField(max_length=60)
    sale_key = models.CharField(max_length=80)
    payment_key = models.CharField(max_length=90)
    basis = models.CharField(max_length=40, default=v.PAYMENT_ACCEPTANCE_BASIS)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, blank=True, default="")
    approval_reference = models.CharField(max_length=200)
    accepted_by_reference = models.CharField(max_length=200)
    accepted_at = models.DateTimeField(default=timezone.now)
    voided_at = models.DateTimeField(null=True, blank=True)
    void_reason = models.CharField(max_length=300, blank=True, default="")
    voided_by_reference = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        db_table = "shopify_history_payment_acceptance"
        default_permissions = ()
        ordering = ("accepted_at", "transaction_key")
        constraints = [
            models.UniqueConstraint(
                fields=["transaction_key"],
                condition=Q(voided_at__isnull=True),
                name="shopify_acceptance_once",
            ),
            models.CheckConstraint(
                condition=Q(basis=v.PAYMENT_ACCEPTANCE_BASIS),
                name="shopify_acceptance_basis_valid",
            ),
            models.CheckConstraint(condition=Q(amount__gt=0), name="shopify_acceptance_positive"),
            models.CheckConstraint(
                condition=~Q(approval_reference=""), name="shopify_acceptance_approved"
            ),
            models.CheckConstraint(
                condition=Q(voided_at__isnull=True, void_reason="")
                | (Q(voided_at__isnull=False) & ~Q(void_reason="")),
                name="shopify_acceptance_void_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["sale_key"], name="shopify_acceptance_sale_idx"),
            models.Index(fields=["payment_key"], name="shopify_acceptance_payment_idx"),
        ]

    def __str__(self) -> str:
        return f"payment acceptance {self.transaction_key}"


# --- local copy (schema src_shopify) ------------------------------------------------------------
class MirrorRow(models.Model):
    key = models.CharField(max_length=60, primary_key=True)  # "<store_ref>:<shopify id>"
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="+")
    shopify_id = models.BigIntegerField()
    source_updated_at = models.DateTimeField(null=True, blank=True)
    removed_at = models.DateTimeField(null=True, blank=True)
    synced_at = models.DateTimeField(default=timezone.now)

    class Meta:
        abstract = True
        default_permissions = ()

    def __str__(self) -> str:
        return self.key


class Customer(MirrorRow):
    first_name = models.CharField(max_length=200, blank=True, default="")
    last_name = models.CharField(max_length=200, blank=True, default="")
    email = models.CharField(max_length=254, blank=True, default="")
    phone = models.CharField(max_length=40, blank=True, default="")
    state = models.CharField(max_length=20, blank=True, default="")
    email_marketing = models.CharField(max_length=30, blank=True, default="")
    tags = models.JSONField(default=list)
    source_created_at = models.DateTimeField(null=True, blank=True)
    redacted_at = models.DateTimeField(null=True, blank=True)
    merged_into_key = models.CharField(max_length=60, blank=True, default="")

    class Meta(MirrorRow.Meta):
        db_table = _src("customer")
        constraints = [
            models.UniqueConstraint(fields=["store", "shopify_id"], name="shopify_customer_once")
        ]


class Address(MirrorRow):
    customer_key = models.CharField(max_length=60)
    name = models.CharField(max_length=200, blank=True, default="")
    phone = models.CharField(max_length=40, blank=True, default="")
    address1 = models.CharField(max_length=300, blank=True, default="")
    address2 = models.CharField(max_length=300, blank=True, default="")
    city = models.CharField(max_length=120, blank=True, default="")
    province = models.CharField(max_length=120, blank=True, default="")
    country_code = models.CharField(max_length=2, blank=True, default="")
    zip = models.CharField(max_length=20, blank=True, default="")
    is_default = models.BooleanField(default=False)

    class Meta(MirrorRow.Meta):
        db_table = _src("address")
        indexes = [models.Index(fields=["customer_key"], name="shopify_address_customer_idx")]


class Product(MirrorRow):
    title = models.CharField(max_length=500, blank=True, default="")
    handle = models.CharField(max_length=255, blank=True, default="")
    description = models.TextField(blank=True, default="")
    product_type = models.CharField(max_length=255, blank=True, default="")
    vendor = models.CharField(max_length=255, blank=True, default="")
    status = models.CharField(max_length=20, blank=True, default="")
    tags = models.JSONField(default=list)
    source_created_at = models.DateTimeField(null=True, blank=True)

    class Meta(MirrorRow.Meta):
        db_table = _src("product")
        constraints = [
            models.UniqueConstraint(fields=["store", "shopify_id"], name="shopify_product_once")
        ]


class Variant(MirrorRow):
    product_key = models.CharField(max_length=60)
    title = models.CharField(max_length=500, blank=True, default="")
    sku = models.CharField(max_length=255, blank=True, default="")
    price = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    compare_at_price = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    position = models.IntegerField(null=True, blank=True)
    options = models.JSONField(default=dict)
    inventory_item_id = models.BigIntegerField(null=True, blank=True)
    inventory_tracked = models.BooleanField(default=False)
    inventory_quantity = models.IntegerField(null=True, blank=True)
    image_id = models.BigIntegerField(null=True, blank=True)

    class Meta(MirrorRow.Meta):
        db_table = _src("variant")
        indexes = [
            models.Index(fields=["product_key"], name="shopify_variant_product_idx"),
            models.Index(fields=["store", "inventory_item_id"], name="shopify_variant_item_idx"),
        ]


class Media(MirrorRow):
    product_key = models.CharField(max_length=60)
    src = models.CharField(max_length=1000, blank=True, default="")
    alt = models.CharField(max_length=500, blank=True, default="")
    position = models.IntegerField(null=True, blank=True)

    class Meta(MirrorRow.Meta):
        db_table = _src("media")
        indexes = [models.Index(fields=["product_key"], name="shopify_media_product_idx")]


class InventoryLevel(models.Model):
    key = models.CharField(max_length=80, primary_key=True)  # "<ref>:<item id>:<location id>"
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="+")
    inventory_item_id = models.BigIntegerField()
    location_id = models.BigIntegerField()
    available = models.IntegerField(null=True, blank=True)
    source_updated_at = models.DateTimeField(null=True, blank=True)
    removed_at = models.DateTimeField(null=True, blank=True)
    synced_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = _src("inventory_level")
        default_permissions = ()
        indexes = [
            models.Index(fields=["store", "inventory_item_id"], name="shopify_level_item_idx")
        ]


class Order(MirrorRow):
    name = models.CharField(max_length=60, blank=True, default="")
    customer_key = models.CharField(max_length=60, blank=True, default="")
    contact_name = models.CharField(max_length=200, blank=True, default="")
    contact_email = models.CharField(max_length=254, blank=True, default="")
    contact_phone = models.CharField(max_length=40, blank=True, default="")
    currency = models.CharField(max_length=3, blank=True, default="")
    presentment_currency = models.CharField(max_length=3, blank=True, default="")
    subtotal_price = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    total_line_items_price = models.DecimalField(
        max_digits=14, decimal_places=2, null=True, blank=True
    )
    total_discounts = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    total_shipping = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    total_tax = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    total_price = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    current_total_price = models.DecimalField(
        max_digits=14, decimal_places=2, null=True, blank=True
    )
    financial_status = models.CharField(max_length=30, blank=True, default="")
    fulfillment_status = models.CharField(max_length=30, blank=True, default="")
    payment_method = models.CharField(max_length=60, blank=True, default="")
    gateway_names = models.JSONField(default=list)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=30, blank=True, default="")
    closed_at = models.DateTimeField(null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    source_created_at = models.DateTimeField(null=True, blank=True)
    test = models.BooleanField(default=False)
    source_name = models.CharField(max_length=60, blank=True, default="")
    note = models.TextField(blank=True, default="")
    shipping_city = models.CharField(max_length=120, blank=True, default="")
    shipping_province = models.CharField(max_length=120, blank=True, default="")
    shipping_address1 = models.CharField(max_length=300, blank=True, default="")
    shipping_address2 = models.CharField(max_length=300, blank=True, default="")
    shipping_country = models.CharField(max_length=2, blank=True, default="")
    landing_site = models.CharField(max_length=1000, blank=True, default="")
    referring_site = models.CharField(max_length=1000, blank=True, default="")
    utm_source = models.CharField(max_length=200, blank=True, default="")
    utm_medium = models.CharField(max_length=200, blank=True, default="")
    utm_campaign = models.CharField(max_length=200, blank=True, default="")
    redacted_at = models.DateTimeField(null=True, blank=True)
    # Evidence carried by the CSV exports of a former store (historical import), blank for orders
    # received from the API: staff tags (e.g. the channel the order came through), the discount
    # code text entered on the order and the shipping method name.
    tags = models.JSONField(default=list)
    discount_codes = models.JSONField(default=list)
    shipping_method = models.CharField(max_length=120, blank=True, default="")

    class Meta(MirrorRow.Meta):
        db_table = _src("order")
        constraints = [
            models.UniqueConstraint(fields=["store", "shopify_id"], name="shopify_order_once")
        ]
        indexes = [models.Index(fields=["customer_key"], name="shopify_order_customer_idx")]


class OrderLine(MirrorRow):
    order_key = models.CharField(max_length=60)
    product_id = models.BigIntegerField(null=True, blank=True)
    variant_id = models.BigIntegerField(null=True, blank=True)
    title = models.CharField(max_length=500, blank=True, default="")
    variant_title = models.CharField(max_length=500, blank=True, default="")
    sku = models.CharField(max_length=255, blank=True, default="")
    quantity = models.IntegerField(default=0)
    price = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    total_discount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)

    class Meta(MirrorRow.Meta):
        db_table = _src("order_line")
        indexes = [models.Index(fields=["order_key"], name="shopify_line_order_idx")]


class Transaction(MirrorRow):
    order_key = models.CharField(max_length=60)
    kind = models.CharField(max_length=20, blank=True, default="")
    status = models.CharField(max_length=30, blank=True, default="")
    gateway = models.CharField(max_length=120, blank=True, default="")
    payment_method = models.CharField(max_length=60, blank=True, default="")
    amount = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True, default="")
    processed_at = models.DateTimeField(null=True, blank=True)
    test = models.BooleanField(default=False)
    parent_id = models.BigIntegerField(null=True, blank=True)
    # Shopify's manualPaymentGateway (GraphQL); NULL until a GraphQL read confirms it.
    manual_gateway = models.BooleanField(null=True, blank=True)
    gateway_verified = models.BooleanField(default=False)

    class Meta(MirrorRow.Meta):
        db_table = _src("transaction")
        indexes = [models.Index(fields=["order_key"], name="shopify_transaction_order_idx")]


class Refund(MirrorRow):
    order_key = models.CharField(max_length=60)
    note = models.CharField(max_length=500, blank=True, default="")
    restock = models.BooleanField(default=False)
    source_created_at = models.DateTimeField(null=True, blank=True)

    class Meta(MirrorRow.Meta):
        db_table = _src("refund")
        indexes = [models.Index(fields=["order_key"], name="shopify_refund_order_idx")]


class Fulfillment(MirrorRow):
    order_key = models.CharField(max_length=60)
    status = models.CharField(max_length=30, blank=True, default="")
    shipment_status = models.CharField(max_length=30, blank=True, default="")
    tracking_company = models.CharField(max_length=200, blank=True, default="")
    tracking_number = models.CharField(max_length=200, blank=True, default="")
    source_created_at = models.DateTimeField(null=True, blank=True)

    class Meta(MirrorRow.Meta):
        db_table = _src("fulfillment")
        indexes = [models.Index(fields=["order_key"], name="shopify_fulfillment_order_idx")]


class AbandonedCheckout(MirrorRow):
    customer_key = models.CharField(max_length=60, blank=True, default="")
    contact_name = models.CharField(max_length=200, blank=True, default="")
    contact_email = models.CharField(max_length=254, blank=True, default="")
    contact_phone = models.CharField(max_length=40, blank=True, default="")
    currency = models.CharField(max_length=3, blank=True, default="")
    total_price = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    lines = models.JSONField(default=list)  # [{title, quantity, price}]
    recovery_url = models.CharField(max_length=1000, blank=True, default="")
    source_created_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    redacted_at = models.DateTimeField(null=True, blank=True)
    opportunity_id = models.UUIDField(null=True, blank=True)
    followed_up_at = models.DateTimeField(null=True, blank=True)
    followed_up_by = models.ForeignKey(
        USER, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta(MirrorRow.Meta):
        db_table = _src("abandoned_checkout")
        indexes = [models.Index(fields=["customer_key"], name="shopify_checkout_customer_idx")]


class Discount(MirrorRow):
    """A discount code of a former store, kept from its discounts export (historical evidence
    only: never applied to a price, quotation or order)."""

    code = models.CharField(max_length=255)
    value = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    value_type = models.CharField(max_length=30, blank=True, default="")
    discount_type = models.CharField(max_length=60, blank=True, default="")
    discount_class = models.CharField(max_length=30, blank=True, default="")
    minimum_requirement = models.CharField(max_length=120, blank=True, default="")
    customer_selection = models.CharField(max_length=60, blank=True, default="")
    context = models.CharField(max_length=60, blank=True, default="")
    combines_with = models.JSONField(default=dict)
    times_used = models.IntegerField(default=0)
    once_per_customer = models.BooleanField(default=False)
    usage_limit = models.IntegerField(null=True, blank=True)
    status = models.CharField(max_length=30, blank=True, default="")
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)

    class Meta(MirrorRow.Meta):
        db_table = _src("discount")
        constraints = [
            models.UniqueConstraint(fields=["store", "shopify_id"], name="shopify_discount_once")
        ]
