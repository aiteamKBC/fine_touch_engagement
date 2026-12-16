"""Agent presence (T021 Phase 3A; design: Engineering/schema/presence.md).

`presence` owns both tables. Only `presence.services` writes them; `calls.services` calls it in
the same transaction as a call transition.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.presence import lifecycle as lc


class AgentPresence(models.Model):
    """Exactly one current-state row per agent (created on first use, never deleted)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="presence"
    )
    state = models.CharField(max_length=20, default=lc.OFFLINE)
    state_since = models.DateTimeField(default=timezone.now)
    current_call = models.ForeignKey(
        "calls.Call", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    # The state to return to when the current call (and its after-call work) ends.
    return_state = models.CharField(max_length=20, blank=True, default="")
    # After-call work (T025 §7.3): the call it follows and when it ends at the latest.
    wrap_up_call = models.ForeignKey(
        "calls.Call", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    wrap_up_until = models.DateTimeField(null=True, blank=True)
    last_heartbeat_at = models.DateTimeField(null=True, blank=True)
    # Audio-device readiness reported by the agent's browser (not a presence state).
    device_status = models.CharField(max_length=20, default=lc.DEVICE_UNKNOWN)
    device_checked_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        default_permissions = ()
        constraints = [
            models.CheckConstraint(
                condition=Q(state__in=lc.STATES), name="presence_agentpresence_state_valid"
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        state=lc.ON_CALL,
                        current_call__isnull=False,
                        return_state__in=lc.RETURN_STATES,
                        wrap_up_until__isnull=True,
                    )
                    | Q(
                        state=lc.WRAP_UP,
                        current_call__isnull=True,
                        return_state__in=lc.RETURN_STATES,
                        wrap_up_until__isnull=False,
                    )
                    | (
                        ~Q(state__in=(lc.ON_CALL, lc.WRAP_UP))
                        & Q(current_call__isnull=True, return_state="", wrap_up_until__isnull=True)
                    )
                ),
                name="presence_agentpresence_call_state_v2",
            ),
            models.CheckConstraint(
                condition=Q(device_status__in=lc.DEVICE_STATUSES),
                name="presence_agentpresence_device_valid",
            ),
        ]
        indexes = [
            models.Index(
                fields=["last_heartbeat_at"],
                name="presence_heartbeat_idx",
                condition=~Q(state=lc.OFFLINE),
            ),
            models.Index(
                fields=["wrap_up_until"],
                name="presence_wrapup_idx",
                condition=Q(state=lc.WRAP_UP),
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user_id}: {self.state}"


class PresenceEvent(models.Model):
    """Append-only history of presence changes (B022 acceptance: auditable)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="presence_events"
    )
    from_state = models.CharField(max_length=20)
    to_state = models.CharField(max_length=20)
    reason = models.CharField(max_length=30)
    call = models.ForeignKey(
        "calls.Call", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    occurred_at = models.DateTimeField(default=timezone.now)

    class Meta:
        default_permissions = ()
        ordering = ("-occurred_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=Q(from_state__in=lc.STATES) & Q(to_state__in=lc.STATES),
                name="presence_presenceevent_states_valid",
            ),
            models.CheckConstraint(
                condition=~Q(from_state=F("to_state")),
                name="presence_presenceevent_state_changed",
            ),
            models.CheckConstraint(
                condition=Q(reason__in=lc.REASONS), name="presence_presenceevent_reason_valid"
            ),
        ]
        indexes = [
            models.Index(fields=["user", "occurred_at"], name="presev_user_occ_idx"),
            models.Index(fields=["occurred_at"], name="presev_occ_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.user_id}: {self.from_state} → {self.to_state}"
