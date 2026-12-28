"""Business CRM permissions (T005: checks are on permission codenames, never role names).

`BusinessAccess` is an unmanaged model with no table: it only gives the permissions a content
type. Role grants (business.0002, D13):
- Agent: view_customers, manage_customers, view_catalogue (restricted, work-related access).
- Super Admin: every permission below (comprehensive access); `confirm_payments` is granted by
  business.0003 (applied to the central CRM 2026-12-17) and `correct_history` by business.0004
  (applied to the central CRM 2026-12-18); `merge_customers` by business.0008 and `uat_cleanup`
  by business.0009 (B042, prepared).
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Length
from django.db.models.lookups import LessThanOrEqual
from django.utils import timezone

NOTE_MAX_LENGTH = 2000
NOTE_REASON_MAX_LENGTH = 500
VERIFICATION_REFERENCE_MAX_LENGTH = 200
VERIFICATION_TEXT_MAX_LENGTH = 500
COLLECTOR_NAME_MAX_LENGTH = 200

PERMISSIONS = (
    ("view_customers", "View customers and Customer 360"),
    ("manage_customers", "Create customers and update their contact details"),
    ("view_catalogue", "View the product catalogue"),
    ("view_sales", "View sales, orders and payments"),
    ("view_quotes", "View quotation requests and opportunities"),
    ("view_reports", "View the business dashboard and reports"),
    ("review_data", "Review identities, product links, test records and held historical rows"),
    ("confirm_payments", "Confirm collections and manual refunds through the website"),
    ("correct_history", "Complete and correct historical sales records"),
    ("merge_customers", "Merge duplicate customer records"),
    ("uat_cleanup", "Remove selected acceptance-test records from business figures"),
)


class BusinessAccess(models.Model):
    class Meta:
        managed = False
        db_table = "business_access_unused"  # never created or queried
        default_permissions = ()
        permissions = PERMISSIONS

    def __str__(self) -> str:
        return "business access"


class CustomerNote(models.Model):
    """An internal note about a customer, written by staff (2026-12-18).

    Engagement Center only: never sent to a website or written into the shared `crm` schema
    (CRM-only information stays internal, B040). Notes are append-only: the text, customer,
    author and time cannot change (database trigger, business.0005). A note written by mistake
    is withdrawn (`deleted_at`, `deleted_by`, `delete_reason`) and stays in the table for the
    audit trail; withdrawn notes are not listed. `request_key` makes a repeated submission of the
    same form return the first note instead of a duplicate.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    customer = models.ForeignKey(
        "crm.Customer", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    body = models.TextField()
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    request_key = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    delete_reason = models.CharField(max_length=NOTE_REASON_MAX_LENGTH, blank=True, default="")

    class Meta:
        db_table = "business_customer_note"
        default_permissions = ()
        ordering = ("-created_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=Q(body__regex=r"\S"), name="business_note_body_not_blank"
            ),
            models.CheckConstraint(
                condition=LessThanOrEqual(Length("body"), NOTE_MAX_LENGTH),
                name="business_note_body_length",
            ),
            models.CheckConstraint(
                condition=(
                    Q(deleted_at__isnull=True, deleted_by__isnull=True, delete_reason="")
                    | Q(deleted_at__isnull=False, deleted_by__isnull=False)
                ),
                name="business_note_withdrawal_consistent",
            ),
            models.UniqueConstraint(
                fields=["author", "request_key"],
                condition=Q(request_key__isnull=False),
                name="business_note_one_per_request",
            ),
        ]
        indexes = [
            models.Index(
                fields=["customer", "-created_at"],
                condition=Q(deleted_at__isnull=True),
                name="business_note_customer_idx",
            )
        ]

    def __str__(self) -> str:
        return f"note {self.pk}"


class CollectionVerification(models.Model):
    """A staff confirmation that cash of a cash-on-delivery website order was physically collected
    (owner decision D-A, 2026-12-27: an approved exception to B040 §15c P5).

    The website stays authoritative for the order, its payment records and their amounts: this
    record never changes them and is never sent to a website. It only moves money from "recorded"
    to "verified" in the CRM figures (apps.business.finance). Several records can verify one order
    (partial collections); together they never exceed the order amount less any gateway-verified
    amount (checked by the service under a per-order lock).

    Records are append-only (database trigger, business.0006): a wrong confirmation is voided with
    a reason (`voided_*`), optionally replaced by a corrected record (`replaces`), and both stay in
    the table for the audit trail. `request_key` makes a repeated submission return the first
    record instead of a duplicate.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    sale_key = models.CharField(max_length=220)
    channel_code = models.CharField(max_length=40)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=3, blank=True, default="")
    collected_at = models.DateTimeField()
    collected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    collector_name = models.CharField(max_length=COLLECTOR_NAME_MAX_LENGTH, blank=True, default="")
    reference = models.CharField(max_length=VERIFICATION_REFERENCE_MAX_LENGTH)
    note = models.CharField(max_length=VERIFICATION_TEXT_MAX_LENGTH, blank=True, default="")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    recorded_at = models.DateTimeField(default=timezone.now)
    request_key = models.UUIDField()
    replaces = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    void_reason = models.CharField(max_length=VERIFICATION_TEXT_MAX_LENGTH, blank=True, default="")

    class Meta:
        db_table = "business_collection_verification"
        default_permissions = ()
        ordering = ("recorded_at", "id")
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gt=0), name="business_verification_amount_positive"
            ),
            models.CheckConstraint(
                condition=Q(reference__regex=r"\S"), name="business_verification_reference"
            ),
            models.CheckConstraint(
                condition=Q(collected_by__isnull=False) | Q(collector_name__regex=r"\S"),
                name="business_verification_collector",
            ),
            models.CheckConstraint(
                condition=(
                    Q(voided_at__isnull=True, voided_by__isnull=True, void_reason="")
                    | (
                        Q(voided_at__isnull=False, voided_by__isnull=False)
                        & Q(void_reason__regex=r"\S")
                    )
                ),
                name="business_verification_void_consistent",
            ),
            models.UniqueConstraint(
                fields=["recorded_by", "request_key"], name="business_verification_one_per_request"
            ),
            models.UniqueConstraint(
                fields=["replaces"],
                condition=Q(replaces__isnull=False),
                name="business_verification_one_correction",
            ),
        ]
        indexes = [
            models.Index(
                fields=["sale_key"],
                condition=Q(voided_at__isnull=True),
                name="business_verification_sale_idx",
            )
        ]

    def __str__(self) -> str:
        return f"collection verification {self.pk}"


ACQUISITION_CHANNELS = (
    "phone",
    "whatsapp",
    "facebook",
    "instagram",
    "showroom",
    "website_assisted",
    "corporate",
    "other",
    "website",
    "referral",
    "returning",
)  # = apps.orders.vocabulary.ACQUISITION_CHANNELS (kept literal: no import cycle)


class CustomerProfile(models.Model):
    """Engagement Center facts about a customer that are not part of the shared `crm` contract
    (B041 §4, 2026-12-27): how the customer first reached the company. One row per customer,
    written by staff, audited; never sent to a website."""

    customer = models.OneToOneField(
        "crm.Customer", on_delete=models.PROTECT, primary_key=True, related_name="+"
    )
    acquisition_channel = models.CharField(max_length=20, blank=True, default="")
    acquisition_note = models.CharField(max_length=NOTE_REASON_MAX_LENGTH, blank=True, default="")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "business_customer_profile"
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(acquisition_channel="")
                | Q(acquisition_channel__in=ACQUISITION_CHANNELS),
                name="business_profile_acquisition_valid",
            )
        ]

    def __str__(self) -> str:
        return f"profile {self.pk}"


# --- Interaction history (B042 §6, T030 §6; readiness for communication platforms) -------------
# Communication channel of one interaction: how the person and the company talked. Separate from
# the acquisition source (CustomerProfile), the sales channel (where a sale was made) and the
# lifecycle stage (crm.customer).
INTERACTION_CHANNELS = (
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
)
INTERACTION_DIRECTIONS = ("inbound", "outbound")
INTERACTION_SUMMARY_MAX_LENGTH = 1000


class CustomerInteraction(models.Model):
    """One conversation, message thread, comment or call with an identifiable person.

    Append-only (database trigger, business.0008): an interaction is never edited or deleted. The
    only permitted change is attaching it once to a customer when an interaction recorded under a
    platform identity is later identified (`customer` NULL → a customer). An interaction belongs
    to a customer or carries a platform identity (for example a Messenger user ID): anonymous
    visitors are never recorded. After a customer merge the rows keep their original customer
    and are read through the surviving customer (B042 §5). No platform adapter writes here yet.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    customer = models.ForeignKey(
        "crm.Customer", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    channel = models.CharField(max_length=30)
    direction = models.CharField(max_length=10)
    platform_system = models.CharField(max_length=30, blank=True, default="")
    platform_identity = models.CharField(max_length=200, blank=True, default="")
    occurred_at = models.DateTimeField()
    summary = models.CharField(max_length=INTERACTION_SUMMARY_MAX_LENGTH, blank=True, default="")
    source_reference = models.CharField(max_length=200, blank=True, default="")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "business_customer_interaction"
        default_permissions = ()
        ordering = ("-occurred_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=Q(channel__in=INTERACTION_CHANNELS),
                name="business_interaction_channel_valid",
            ),
            models.CheckConstraint(
                condition=Q(direction__in=INTERACTION_DIRECTIONS),
                name="business_interaction_direction_valid",
            ),
            models.CheckConstraint(
                condition=(Q(platform_system="") & Q(platform_identity=""))
                | (~Q(platform_system="") & ~Q(platform_identity="")),
                name="business_interaction_platform_pair",
            ),
            models.CheckConstraint(
                condition=Q(customer__isnull=False) | ~Q(platform_identity=""),
                name="business_interaction_identifiable",
            ),
            models.UniqueConstraint(
                fields=["channel", "source_reference"],
                condition=~Q(source_reference=""),
                name="business_interaction_source_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["customer", "occurred_at"], name="business_inter_cust_idx"),
            models.Index(
                fields=["platform_system", "platform_identity"], name="business_inter_platform_idx"
            ),
        ]

    def __str__(self) -> str:
        return f"interaction {self.pk}"


# --- UAT cleanup and historical payment settlement (final B042 owner decisions, 2026-12-28) ----
UAT_KIND_SALE = "sale"
UAT_KIND_QUOTE_REQUEST = "quote_request"
UAT_KIND_CUSTOMER = "customer"
UAT_KINDS = (UAT_KIND_SALE, UAT_KIND_QUOTE_REQUEST, UAT_KIND_CUSTOMER)
UAT_REASON_MIN = 10
UAT_REASON_MAX = 500


class UatCleanup(models.Model):
    """One acceptance-test (UAT) record that a Super Admin explicitly removed from the business
    figures after testing (B042 §1). Nothing is deleted: the record stays in its source, every
    list and figure reads it as `is_test` (unified.0006) and the row is the audit evidence.

    Only explicit selections reach this table (`apps.business.uat_cleanup`: dependency checks,
    impact preview, confirmation token and reason). Append-only (trigger, business.0009): the
    only permitted change is restoring a row once (`restored_*`), which brings the record back
    into the figures; a row is never deleted. Historical imported sales are never accepted.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    batch_id = models.UUIDField()
    record_kind = models.CharField(max_length=20)
    record_key = models.CharField(max_length=200)
    reason = models.CharField(max_length=UAT_REASON_MAX)
    impact = models.JSONField(default=dict)
    cleaned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    cleaned_at = models.DateTimeField(default=timezone.now)
    restored_at = models.DateTimeField(null=True, blank=True)
    restored_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    restore_reason = models.CharField(max_length=UAT_REASON_MAX, blank=True, default="")

    class Meta:
        db_table = "business_uat_cleanup"
        default_permissions = ()
        ordering = ("-cleaned_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=Q(record_kind__in=UAT_KINDS), name="business_uat_kind_valid"
            ),
            models.CheckConstraint(condition=~Q(record_key=""), name="business_uat_key_present"),
            models.CheckConstraint(
                condition=~Q(record_key__startswith="historical_import:"),
                name="business_uat_not_historical",
            ),
            models.CheckConstraint(
                condition=(Q(restored_at__isnull=True) & Q(restored_by__isnull=True))
                | (Q(restored_at__isnull=False) & Q(restored_by__isnull=False)),
                name="business_uat_restore_consistent",
            ),
            models.UniqueConstraint(
                fields=["record_kind", "record_key"],
                condition=Q(restored_at__isnull=True),
                name="business_uat_one_active",
            ),
        ]
        indexes = [models.Index(fields=["batch_id"], name="business_uat_batch_idx")]

    def __str__(self) -> str:
        return f"uat cleanup {self.record_kind}"


class HistoricalSettlement(models.Model):
    """Owner-approved settlement of one imported historical sale whose imported payment status is
    unpaid or unknown (final B042 owner decision, 2026-12-28): the historical business baseline
    treats it as paid.

    Evidence basis `historical_settlement`, kept apart from gateway-verified payments, staff- or
    employee-verified collections and the B039 paid ledger. The imported sale and its payment
    status are never modified (`original_payment_status` repeats it for the audit); no gateway
    transaction, receipt, verification or payment date is created. One active row per sale
    (partial unique index), so a sale can never be settled twice; the amount is the imported net
    amount. Append-only (trigger, business.0009): the only permitted change is voiding a row
    once (`voided_*`), which returns the sale to its imported status in every figure.
    Written only by `manage.py historical_settlement --apply` (owner-approved run).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    batch_id = models.UUIDField()
    sale_id = models.UUIDField()
    sale_key = models.CharField(max_length=80)
    original_payment_status = models.CharField(max_length=30, blank=True, default="")
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    currency = models.CharField(max_length=3, blank=True, default="")
    approval_reference = models.CharField(max_length=300)
    reason = models.CharField(max_length=500)
    settled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    settled_at = models.DateTimeField(default=timezone.now)
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    void_reason = models.CharField(max_length=500, blank=True, default="")

    class Meta:
        db_table = "business_historical_settlement"
        default_permissions = ()
        ordering = ("-settled_at", "-id")
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="business_hset_amount_positive"),
            models.CheckConstraint(
                condition=Q(sale_key__startswith="historical_import:"),
                name="business_hset_historical_only",
            ),
            models.CheckConstraint(
                condition=~Q(original_payment_status__in=("paid", "returned")),
                name="business_hset_unpaid_or_unknown",
            ),
            models.CheckConstraint(
                condition=~Q(approval_reference="") & ~Q(reason=""),
                name="business_hset_approval_present",
            ),
            models.CheckConstraint(
                condition=(Q(voided_at__isnull=True) & Q(voided_by__isnull=True))
                | (Q(voided_at__isnull=False) & Q(voided_by__isnull=False)),
                name="business_hset_void_consistent",
            ),
            models.UniqueConstraint(
                fields=["sale_id"],
                condition=Q(voided_at__isnull=True),
                name="business_hset_one_active",
            ),
        ]
        indexes = [models.Index(fields=["batch_id"], name="business_hset_batch_idx")]

    def __str__(self) -> str:
        return "historical settlement"
