"""Business CRM permissions (T005: checks are on permission codenames, never role names).

`BusinessAccess` is an unmanaged model with no table: it only gives the permissions a content
type. Role grants (business.0002, D13):
- Agent: view_customers, manage_customers, view_catalogue (restricted, work-related access).
- Super Admin: every permission below (comprehensive access); `confirm_payments` is granted by
  business.0003 (applied to the central CRM 2026-12-17) and `correct_history` by business.0004
  (applied to the central CRM 2026-12-18).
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
