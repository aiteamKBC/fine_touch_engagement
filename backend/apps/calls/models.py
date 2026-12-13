"""Calls (T021 Phase 3A; design: Engineering/schema/telephony-calls.md §5–§6).

Only `calls.services` writes these tables. Every call carries its `provider`; in Phase 3A that is
always "simulated" (no real telephony exists), so simulated records stay distinguishable once a
real provider is integrated.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.calls import lifecycle as lc
from apps.calls.phone import E164_PATTERN

_E164_OR_EMPTY = r"^$|" + E164_PATTERN


class Call(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    direction = models.CharField(max_length=10)
    status = models.CharField(max_length=20)
    # The customer-side number: from_e164 for inbound, to_e164 for outbound. The business side
    # is empty until published numbers exist (PhoneNumber is blocked on B018/B019).
    from_e164 = models.CharField(max_length=16, blank=True, default="")
    to_e164 = models.CharField(max_length=16, blank=True, default="")
    agent = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="calls"
    )
    # Who started a simulated inbound call (a Super Admin); NULL for real or agent calls.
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
                name="calls_call_final_has_end",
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
        ]
        indexes = [
            models.Index(fields=["started_at"], name="call_started_idx"),
            models.Index(fields=["agent", "started_at"], name="call_agent_start_idx"),
            models.Index(
                fields=["status"], name="call_open_idx", condition=Q(status__in=lc.OPEN_STATUSES)
            ),
        ]

    def __str__(self) -> str:
        return f"{self.direction} {self.status} ({self.pk})"

    @property
    def remote_number(self) -> str:
        return self.from_e164 if self.direction == lc.INBOUND else self.to_e164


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
