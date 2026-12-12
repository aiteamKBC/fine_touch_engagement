"""Audit events (B015 option A, approved 2026-12-12; design: Engineering/schema/audit.md).

Append-only at the application level: rows can be inserted and read, never updated or deleted
through the ORM. Database-level enforcement (INSERT/SELECT-only grants) requires the
least-privilege role split, which is a production go-live requirement (Engineering/database.md
§27).
"""

import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class ActorType(models.TextChoices):
    USER = "user"
    SYSTEM = "system"
    ANONYMOUS = "anonymous"


class Outcome(models.TextChoices):
    SUCCESS = "success"
    FAILURE = "failure"
    DENIED = "denied"


class AppendOnlyError(RuntimeError):
    pass


class AuditEventQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError("Audit events are append-only.")

    def delete(self):
        raise AppendOnlyError("Audit events are append-only.")


class AuditEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    occurred_at = models.DateTimeField(default=timezone.now)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )
    actor_type = models.CharField(max_length=10, choices=ActorType.choices)
    action = models.CharField(max_length=64)
    outcome = models.CharField(max_length=10, choices=Outcome.choices)
    target_type = models.CharField(max_length=64, blank=True, default="")
    target_id = models.CharField(max_length=64, blank=True, default="")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    request_id = models.CharField(max_length=64, blank=True, default="")
    metadata = models.JSONField(default=dict, blank=True)

    objects = AuditEventQuerySet.as_manager()

    class Meta:
        default_permissions = ("view",)  # no add/change/delete permissions exist
        ordering = ("-occurred_at", "-id")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(actor_type__in=ActorType.values),
                name="audit_auditevent_actor_type_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(outcome__in=Outcome.values),
                name="audit_auditevent_outcome_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(actor_type=ActorType.USER, actor__isnull=False)
                    | (~models.Q(actor_type=ActorType.USER) & models.Q(actor__isnull=True))
                ),
                name="audit_auditevent_actor_consistent",
            ),
        ]
        indexes = [
            models.Index(fields=["occurred_at"], name="audit_time_idx"),
            models.Index(fields=["actor", "occurred_at"], name="audit_actor_time_idx"),
            models.Index(
                fields=["target_type", "target_id", "occurred_at"], name="audit_target_idx"
            ),
            models.Index(fields=["action", "occurred_at"], name="audit_action_time_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.occurred_at:%Y-%m-%dT%H:%M:%SZ} {self.action} {self.outcome}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("Audit events are append-only.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Audit events are append-only.")
