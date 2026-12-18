"""Calls (T021; T025; design: Engineering/schema/telephony-calls.md §5–§6).

Only the `calls` service modules write these tables. Every call carries its `provider`; calls of
the test adapter (`simulated`) are test calls and stay distinguishable from real ones.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.calls import dispositions
from apps.calls import lifecycle as lc
from apps.calls.phone import E164_PATTERN
from apps.telephony.simulated import PROVIDER_CODE as TEST_PROVIDER

_E164_OR_EMPTY = r"^$|" + E164_PATTERN
TRANSFER_MODES = ("blind", "attended")


class Call(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    direction = models.CharField(max_length=10)
    status = models.CharField(max_length=20)
    # The customer-side number: from_e164 for inbound, to_e164 for outbound. The business side
    # is empty until published numbers exist (PhoneNumber is blocked on B018/B019).
    from_e164 = models.CharField(max_length=16, blank=True, default="")
    to_e164 = models.CharField(max_length=16, blank=True, default="")
    # NULL while the call waits in the queue (status `queued`).
    agent = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="calls"
    )
    # customer | transfer | consult (lifecycle.LEGS). Transfer and consult legs have a parent.
    leg = models.CharField(max_length=10, default=lc.LEG_CUSTOMER)
    parent_call = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="child_legs"
    )
    transfer_mode = models.CharField(max_length=10, blank=True, default="")
    # Queue and routing (T025 §7.2): last time the call entered the queue, last offer, offers.
    queued_at = models.DateTimeField(null=True, blank=True)
    offered_at = models.DateTimeField(null=True, blank=True)
    offer_count = models.PositiveIntegerField(default=0)
    # The callback or follow-up this outbound call works on (preview dialling, T025 §7.7).
    callback = models.ForeignKey(
        "calls.Callback", on_delete=models.PROTECT, null=True, blank=True, related_name="attempts"
    )
    follow_up = models.ForeignKey(
        "leads.Opportunity", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # Who started a test inbound call (a Super Admin); NULL for real or agent calls.
    initiated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    started_at = models.DateTimeField(default=timezone.now)
    answered_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.CharField(max_length=30, blank=True, default="")
    on_hold = models.BooleanField(default=False)
    muted = models.BooleanField(default=False)
    provider = models.CharField(max_length=30)
    # NULL = unknown; unique when present (database.md §13).
    provider_call_id = models.CharField(max_length=100, null=True, blank=True)  # noqa: DJ001
    # Client-generated key: a retried "place call" request returns the same call.
    request_key = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-started_at", "-id")
        default_permissions = ()
        permissions = [
            ("handle_calls", "Place, receive and control own calls; set own availability"),
            ("view_operations", "View the operational overview and all call history"),
            ("run_simulation", "Start simulated calls for acceptance testing"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(direction__in=lc.DIRECTIONS), name="calls_call_direction_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=lc.STATUSES), name="calls_call_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(end_reason="") | Q(end_reason__in=lc.END_REASONS),
                name="calls_call_end_reason_valid",
            ),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gte=models.F("started_at")),
                name="calls_call_end_after_start",
            ),
            models.CheckConstraint(
                condition=Q(answered_at__isnull=True) | Q(answered_at__gte=models.F("started_at")),
                name="calls_call_answer_after_start",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status__in=lc.FINAL_STATUSES, ended_at__isnull=False) & ~Q(end_reason="")
                )
                | Q(status__in=lc.OPEN_STATUSES, ended_at__isnull=True, end_reason=""),
                name="calls_call_final_has_end_v2",
            ),
            # Queued calls wait for an agent; ringing and connected calls belong to one.
            models.CheckConstraint(
                condition=Q(status=lc.QUEUED, agent__isnull=True, queued_at__isnull=False)
                | Q(status__in=lc.AGENT_OPEN_STATUSES, agent__isnull=False)
                | Q(status__in=lc.FINAL_STATUSES),
                name="calls_call_agent_by_status",
            ),
            models.CheckConstraint(condition=Q(leg__in=lc.LEGS), name="calls_call_leg_valid"),
            models.CheckConstraint(
                condition=(Q(leg=lc.LEG_CUSTOMER) & Q(parent_call__isnull=True, transfer_mode=""))
                | (
                    Q(
                        leg=lc.LEG_TRANSFER,
                        parent_call__isnull=False,
                        transfer_mode__in=TRANSFER_MODES,
                    )
                    | Q(leg=lc.LEG_CONSULT, parent_call__isnull=False, transfer_mode="attended")
                ),
                name="calls_call_leg_parent",
            ),
            models.CheckConstraint(
                condition=Q(status__in=(lc.IN_PROGRESS, lc.COMPLETED, lc.FAILED))
                | Q(answered_at__isnull=True),
                name="calls_call_answered_status",
            ),
            models.CheckConstraint(
                condition=~Q(status__in=(lc.IN_PROGRESS, lc.COMPLETED))
                | Q(answered_at__isnull=False),
                name="calls_call_connected_answered",
            ),
            models.CheckConstraint(
                condition=Q(status=lc.IN_PROGRESS) | Q(on_hold=False, muted=False),
                name="calls_call_controls_connected",
            ),
            models.CheckConstraint(
                condition=Q(from_e164__regex=_E164_OR_EMPTY) & Q(to_e164__regex=_E164_OR_EMPTY),
                name="calls_call_e164_format",
            ),
            models.CheckConstraint(condition=~Q(provider=""), name="calls_call_provider_set"),
            models.UniqueConstraint(
                fields=["provider", "provider_call_id"], name="calls_call_provider_call_unique"
            ),
            models.UniqueConstraint(
                fields=["agent", "request_key"], name="calls_call_request_key_unique"
            ),
            # Final arbiter for "one call at a time per agent" (concurrent requests).
            models.UniqueConstraint(
                fields=["agent"],
                condition=Q(status__in=lc.OPEN_STATUSES),
                name="calls_call_one_open_per_agent",
            ),
            # One transfer in progress per call (double clicks, concurrent requests).
            models.UniqueConstraint(
                fields=["parent_call"],
                condition=Q(status__in=lc.OPEN_STATUSES),
                name="calls_call_one_open_transfer",
            ),
        ]
        indexes = [
            models.Index(fields=["started_at"], name="call_started_idx"),
            models.Index(fields=["agent", "started_at"], name="call_agent_start_idx"),
            models.Index(
                fields=["status"], name="call_open_idx", condition=Q(status__in=lc.OPEN_STATUSES)
            ),
            models.Index(
                fields=["started_at", "id"],
                name="call_queue_fifo_idx",
                condition=Q(status=lc.QUEUED),
            ),
            models.Index(
                fields=["offered_at"], name="call_offer_idx", condition=Q(status=lc.RINGING)
            ),
        ]

    def __str__(self) -> str:
        return f"{self.direction} {self.status} ({self.pk})"

    @property
    def remote_number(self) -> str:
        return self.from_e164 if self.direction == lc.INBOUND else self.to_e164

    @property
    def is_test(self) -> bool:
        """A call of the test adapter: same rules, but never a real operation (T025 §7.9)."""
        return self.provider == TEST_PROVIDER


class CallEvent(models.Model):
    """Append-only lifecycle log of a call (agent actions, provider and system events)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    call = models.ForeignKey(Call, on_delete=models.PROTECT, related_name="events")
    event_type = models.CharField(max_length=30)
    source = models.CharField(max_length=10)
    occurred_at = models.DateTimeField(default=timezone.now)
    received_at = models.DateTimeField(default=timezone.now)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    provider = models.CharField(max_length=30, blank=True, default="")
    # NULL for agent/system events; unique per provider when present (database.md §13).
    provider_event_id = models.CharField(max_length=150, null=True, blank=True)  # noqa: DJ001
    # Whether the event changed the call (False: duplicate in meaning, late or out of order).
    applied = models.BooleanField(default=True)
    payload = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ("occurred_at", "id")
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(event_type__in=lc.EVENT_TYPES), name="calls_callevent_type_valid"
            ),
            models.CheckConstraint(
                condition=Q(source__in=lc.SOURCES), name="calls_callevent_source_valid"
            ),
            models.UniqueConstraint(
                fields=["provider", "provider_event_id"],
                name="calls_callevent_provider_event_unique",
            ),
        ]
        indexes = [
            models.Index(fields=["call", "occurred_at"], name="callevent_call_occ_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.event_type} ({self.call_id})"


class CallOutcome(models.Model):
    """The agent-selected business outcome of a call (B036 / T023; rules: calls.dispositions).

    One per call, recorded by the call's agent. A separate table: the call record, its telephony
    status and its event log are never changed by an outcome. `customer` is the call-to-customer
    relationship in the shared CRM (NULL: unidentified caller, or closed without saving).
    Existing calls are not backfilled.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    call = models.OneToOneField(Call, on_delete=models.PROTECT, related_name="outcome")
    outcome = models.CharField(max_length=30)
    customer = models.ForeignKey(
        "crm.Customer", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # Directory reference of the customer (B038; "crm:<uuid>" for the interim local directory).
    customer_reference = models.CharField(max_length=100, blank=True, default="")
    # For outcomes that save the customer: registered | pending | not_registered_test.
    registration = models.CharField(max_length=20, blank=True, default="")
    # True when saving this outcome created the customer (a new lead); False when it reused one.
    customer_created = models.BooleanField(default=False)
    note = models.CharField(max_length=dispositions.NOTE_MAX_LENGTH, blank=True, default="")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(outcome__in=dispositions.OUTCOMES), name="calls_outcome_valid"
            ),
            # A saved lead is registered (with a reference), pending, or a test-call lead.
            models.CheckConstraint(
                condition=(
                    Q(outcome__in=dispositions.SAVES_CUSTOMER)
                    & (
                        (Q(registration="registered") & ~Q(customer_reference=""))
                        | Q(
                            registration__in=("pending", "not_registered_test"),
                            customer_reference="",
                        )
                    )
                )
                | (~Q(outcome__in=dispositions.SAVES_CUSTOMER) & Q(registration="")),
                name="calls_outcome_registration_v2",
            ),
            models.CheckConstraint(
                condition=~Q(outcome=dispositions.CLOSED_WITHOUT_SAVING)
                | Q(customer__isnull=True, customer_reference=""),
                name="calls_outcome_closed_no_customer_v2",
            ),
            models.CheckConstraint(
                condition=Q(customer_created=False) | Q(registration="registered"),
                name="calls_outcome_created_consistent_v2",
            ),
        ]
        indexes = [
            models.Index(
                fields=["customer", "recorded_at"],
                condition=Q(customer__isnull=False),
                name="calloutcome_customer_idx",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.outcome} ({self.call_id})"


class Callback(models.Model):
    """A customer to call back (T025 §7.7): created for a missed inbound call, worked by an agent
    through preview dialling (reserve → see the record → place the call).

    open → reserved (one agent, time-limited) → completed when an attempt connects;
    an unanswered attempt or an expired reservation returns it to open; staff can cancel it.
    """

    OPEN = "open"
    RESERVED = "reserved"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    STATUSES = (OPEN, RESERVED, COMPLETED, CANCELLED)
    ACTIVE_STATUSES = (OPEN, RESERVED)
    SOURCE_MISSED_CALL = "missed_call"
    SOURCES = (SOURCE_MISSED_CALL,)

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    number_e164 = models.CharField(max_length=16)
    status = models.CharField(max_length=20, default=OPEN)
    source = models.CharField(max_length=20, default=SOURCE_MISSED_CALL)
    source_call = models.ForeignKey(
        Call, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # Created from a test call (T025 §7.9).
    is_test = models.BooleanField(default=False)
    missed_count = models.PositiveIntegerField(default=1)
    attempt_count = models.PositiveIntegerField(default=0)
    reserved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    reserved_until = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("created_at", "id")
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=("open", "reserved", "completed", "cancelled")),
                name="calls_callback_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(source__in=("missed_call",)), name="calls_callback_source_valid"
            ),
            models.CheckConstraint(
                condition=Q(number_e164__regex=E164_PATTERN), name="calls_callback_e164"
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="reserved", reserved_by__isnull=False, reserved_until__isnull=False)
                    | (
                        ~Q(status="reserved")
                        & Q(reserved_by__isnull=True, reserved_until__isnull=True)
                    )
                ),
                name="calls_callback_reservation_consistent",
            ),
            models.CheckConstraint(
                condition=Q(status__in=("open", "reserved"), closed_at__isnull=True)
                | Q(status__in=("completed", "cancelled"), closed_at__isnull=False),
                name="calls_callback_closed_consistent",
            ),
            # One active callback per number and kind (real or test, O-02): a repeated missed
            # call updates it; a test call never counts on the callback of a real customer.
            models.UniqueConstraint(
                fields=["number_e164", "is_test"],
                condition=Q(status__in=("open", "reserved")),
                name="calls_callback_one_active_per_number_kind",
            ),
            # Preview dialling: an agent works on one callback at a time.
            models.UniqueConstraint(
                fields=["reserved_by"],
                condition=Q(status="reserved"),
                name="calls_callback_one_reservation_per_agent",
            ),
        ]
        indexes = [
            models.Index(
                fields=["created_at"],
                name="callback_open_idx",
                condition=Q(status__in=("open", "reserved")),
            ),
        ]

    def __str__(self) -> str:
        return f"callback {self.status} ({self.pk})"
