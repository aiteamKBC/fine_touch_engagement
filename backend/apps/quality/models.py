"""Quality evaluations (T026; design: Engineering/schema/recordings-quality.md).

A Super Admin (permission `quality.evaluate_calls`) scores a call against a versioned
scorecard. A draft can be edited by its evaluator; a submitted evaluation is final (corrections
are a new evaluation by another evaluator or a future supervisor workflow, B030). The evaluated
agent can read their own submitted evaluations. Only `quality.services` writes this table.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

DRAFT = "draft"
SUBMITTED = "submitted"
STATUSES = (DRAFT, SUBMITTED)


class QualityEvaluation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    call = models.ForeignKey("calls.Call", on_delete=models.PROTECT, related_name="+")
    agent = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    evaluator = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    scorecard_version = models.CharField(max_length=10)
    scores = models.JSONField(default=dict)
    score_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    comment = models.CharField(max_length=2000, blank=True, default="")
    status = models.CharField(max_length=10, default=DRAFT)
    is_test = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)
    submitted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-id")
        default_permissions = ()
        permissions = [("evaluate_calls", "Evaluate calls for quality")]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=STATUSES), name="quality_evaluation_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(status=DRAFT, submitted_at__isnull=True)
                | Q(status=SUBMITTED, submitted_at__isnull=False, score_percent__isnull=False),
                name="quality_evaluation_submitted_scored",
            ),
            models.CheckConstraint(
                condition=Q(score_percent__isnull=True)
                | Q(score_percent__gte=0, score_percent__lte=100),
                name="quality_evaluation_percent_range",
            ),
            models.CheckConstraint(
                condition=~Q(evaluator=models.F("agent")),
                name="quality_evaluation_not_self",
            ),
            # One evaluation per call and evaluator.
            models.UniqueConstraint(
                fields=["call", "evaluator"], name="quality_evaluation_one_per_evaluator"
            ),
        ]
        indexes = [
            models.Index(fields=["agent", "submitted_at"], name="quality_eval_agent_idx"),
        ]

    def __str__(self) -> str:
        return f"evaluation {self.status} ({self.pk})"
