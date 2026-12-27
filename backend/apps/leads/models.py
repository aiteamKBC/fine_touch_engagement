"""Sales opportunities, enquiries and follow-ups (B036 / T023; B038 / T025; design:
Engineering/schema/customers.md §8).

Engagement Center records (B038: the Engagement Center is authoritative for opportunities, lead
interactions and follow-ups). The customer lives in the customer directory: an opportunity keeps
the directory `customer_reference` and, for the interim local directory, the `crm.customer` key.
It also keeps the contact snapshot the agent captured, so a lead is never lost while the
directory is unavailable. Only `leads.services` writes it.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.calls.phone import E164_PATTERN
from apps.leads import vocabulary as v


class Opportunity(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    # Interim local directory only (B038); NULL when registration is pending or for test calls.
    customer = models.ForeignKey(
        "crm.Customer", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    customer_reference = models.CharField(max_length=100, blank=True, default="")
    registration = models.CharField(max_length=20, default=v.REGISTERED)
    # Contact snapshot captured by the agent (for follow-up calls).
    contact_e164 = models.CharField(max_length=16, blank=True, default="")
    contact_name = models.CharField(max_length=200, blank=True, default="")
    # Created on a test call (T025 §7.9).
    is_test = models.BooleanField(default=False)
    kind = models.CharField(max_length=30)
    status = models.CharField(max_length=20, default=v.OPEN)
    source_channel = models.CharField(max_length=30)
    # Sales channel the opportunity belongs to (B040 D16, Global Channel Selector): set when it
    # originates from a channel (a Kent WNL quotation request) or is known; NULL for company-wide
    # call-centre opportunities. `channel_reference` is the channel record's key (the quotation
    # request id): one opportunity per channel record, so synchronisation is idempotent.
    channel = models.ForeignKey(
        "crm.SourceSystem",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        db_column="channel_code",
        related_name="+",
    )
    channel_reference = models.CharField(max_length=200, blank=True, default="")
    # Product interest as the agent recorded it. Free text until a product catalogue contract
    # exists (the e-commerce product contract is unknown; no product IDs are invented).
    interest_summary = models.CharField(max_length=v.INTEREST_MAX_LENGTH, blank=True, default="")
    # Responsible employee.
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    # The call in which the agent captured it (one opportunity per call at most).
    origin_call = models.ForeignKey(
        "calls.Call", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # Agent follow-up (T025 §7.7): due time, and when it was done. Automated follow-up
    # workflows remain future work (B029).
    follow_up_due_at = models.DateTimeField(null=True, blank=True)
    follow_up_done_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    # Pipeline (B041 §5, leads.0004): stage while open; won/lost outcome. `outcome_reference` is
    # the native order's sale key for a won opportunity; `lost_reason` is required when lost.
    stage = models.CharField(max_length=20, default=v.STAGE_NEW, db_default=v.STAGE_NEW)
    estimated_value = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    lost_reason = models.CharField(max_length=30, blank=True, default="", db_default="")
    close_note = models.CharField(
        max_length=v.CLOSE_NOTE_MAX_LENGTH, blank=True, default="", db_default=""
    )
    outcome_reference = models.CharField(max_length=220, blank=True, default="", db_default="")
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-created_at", "-id")
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=v.KINDS), name="leads_opp_kind_valid"),
            models.CheckConstraint(
                condition=Q(status__in=v.STATUSES), name="leads_opp_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(source_channel__in=v.CHANNELS), name="leads_opp_channel_valid"
            ),
            models.CheckConstraint(
                condition=(Q(status=v.OPEN) & Q(closed_at__isnull=True))
                | (Q(status__in=v.CLOSED_STATUSES) & Q(closed_at__isnull=False)),
                name="leads_opp_closed_consistent",
            ),
            models.CheckConstraint(
                condition=Q(closed_at__isnull=True) | Q(closed_at__gte=F("created_at")),
                name="leads_opp_close_after_create",
            ),
            models.CheckConstraint(
                condition=(
                    Q(registration=v.REGISTERED) & ~Q(customer_reference="")
                    | Q(registration__in=(v.PENDING, v.NOT_REGISTERED_TEST), customer_reference="")
                ),
                name="leads_opp_registration_valid",
            ),
            models.CheckConstraint(
                condition=Q(customer__isnull=True) | Q(registration=v.REGISTERED),
                name="leads_opp_local_customer_registered",
            ),
            models.CheckConstraint(
                condition=Q(contact_e164="") | Q(contact_e164__regex=E164_PATTERN),
                name="leads_opp_contact_e164",
            ),
            models.CheckConstraint(
                condition=Q(follow_up_done_at__isnull=True) | Q(follow_up_due_at__isnull=False),
                name="leads_opp_follow_up_done_has_due",
            ),
            models.CheckConstraint(
                condition=Q(channel_reference="") | Q(channel__isnull=False),
                name="leads_opp_channel_ref_has_channel",
            ),
            models.UniqueConstraint(
                fields=["channel", "channel_reference"],
                condition=~Q(channel_reference=""),
                name="leads_opp_one_per_channel_record",
            ),
            models.CheckConstraint(condition=Q(stage__in=v.STAGES), name="leads_opp_stage_valid"),
            models.CheckConstraint(
                condition=(Q(status=v.LOST) & Q(lost_reason__in=v.LOST_REASONS))
                | (~Q(status=v.LOST) & Q(lost_reason="")),
                name="leads_opp_lost_reason_consistent",
            ),
            models.CheckConstraint(
                condition=Q(estimated_value__isnull=True) | Q(estimated_value__gte=0),
                name="leads_opp_estimated_value_not_negative",
            ),
            # Retry safety: a call yields at most one opportunity.
            models.UniqueConstraint(
                fields=["origin_call"],
                condition=Q(origin_call__isnull=False),
                name="leads_opp_one_per_call",
            ),
        ]
        indexes = [
            models.Index(fields=["customer", "created_at"], name="leads_opp_cust_created_idx"),
            models.Index(fields=["channel", "created_at"], name="leads_opp_channel_created_idx"),
            models.Index(
                fields=["owner", "status"],
                condition=Q(status=v.OPEN),
                name="leads_opp_owner_open_idx",
            ),
            models.Index(
                fields=["owner", "follow_up_due_at"],
                condition=Q(status=v.OPEN, follow_up_done_at__isnull=True)
                & Q(follow_up_due_at__isnull=False),
                name="leads_opp_follow_up_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.status} ({self.pk})"
