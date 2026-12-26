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
