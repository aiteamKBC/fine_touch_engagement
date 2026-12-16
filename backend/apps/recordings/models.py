"""Call recordings and their processing (T026; design: Engineering/schema/recordings-quality.md).

Only `recordings.services` writes these tables. A recording row is created when the provider
announces a recording (`recording_available`); its audio is stored only through an approved
storage adapter. Nothing here records a call: capture is the provider's, and it is OFF until B024.
"""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

PENDING = "pending"  # announced by the provider, audio not stored yet
AVAILABLE = "available"  # audio stored and verified (size, SHA-256)
FAILED = "failed"  # the audio could not be fetched or stored
STATUSES = (PENDING, AVAILABLE, FAILED)

KIND_TRANSCRIPTION = "transcription"
KIND_SUMMARY = "summary"
KINDS = (KIND_TRANSCRIPTION, KIND_SUMMARY)
LANGUAGES = ("ar-EG", "en", "auto")  # Egyptian Arabic, English, detect

JOB_QUEUED = "queued"
JOB_RUNNING = "running"
JOB_SUCCEEDED = "succeeded"
JOB_FAILED = "failed"
JOB_STATUSES = (JOB_QUEUED, JOB_RUNNING, JOB_SUCCEEDED, JOB_FAILED)
JOB_ACTIVE = (JOB_QUEUED, JOB_RUNNING)


class Recording(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    call = models.ForeignKey("calls.Call", on_delete=models.PROTECT, related_name="recordings")
    provider = models.CharField(max_length=30)
    provider_recording_id = models.CharField(max_length=150)
    status = models.CharField(max_length=20, default=PENDING)
    is_test = models.BooleanField(default=False)
    storage_backend = models.CharField(max_length=30, blank=True, default="")
    storage_key = models.CharField(max_length=300, blank=True, default="")
    content_type = models.CharField(max_length=100, blank=True, default="")
    size_bytes = models.BigIntegerField(null=True, blank=True)
    sha256 = models.CharField(max_length=64, blank=True, default="")
    duration_seconds = models.PositiveIntegerField(null=True, blank=True)
    error_code = models.CharField(max_length=50, blank=True, default="")
    announced_at = models.DateTimeField(default=timezone.now)
    stored_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("announced_at", "id")
        default_permissions = ()
        permissions = [
            ("play_recording", "Play call recordings (every playback is audited)"),
            ("manage_processing", "Request transcription and summaries of recordings"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=STATUSES), name="recordings_recording_status_valid"
            ),
            models.CheckConstraint(
                condition=~Q(status=AVAILABLE)
                | (
                    ~Q(storage_key="")
                    & ~Q(storage_backend="")
                    & Q(size_bytes__isnull=False, stored_at__isnull=False)
                    & Q(sha256__regex=r"^[0-9a-f]{64}$")
                ),
                name="recordings_recording_available_stored",
            ),
            models.UniqueConstraint(
                fields=["provider", "provider_recording_id"],
                name="recordings_recording_provider_unique",
            ),
        ]
        indexes = [models.Index(fields=["call", "announced_at"], name="recording_call_idx")]

    def __str__(self) -> str:
        return f"recording {self.status} ({self.pk})"


class ProcessingJob(models.Model):
    """A transcription or summary of one recording, by an approved engine (B026)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid7, editable=False)
    recording = models.ForeignKey(Recording, on_delete=models.PROTECT, related_name="jobs")
    kind = models.CharField(max_length=20)
    language = models.CharField(max_length=10, default="auto")
    status = models.CharField(max_length=20, default=JOB_QUEUED)
    engine = models.CharField(max_length=50)
    attempts = models.PositiveIntegerField(default=0)
    error_code = models.CharField(max_length=50, blank=True, default="")
    # Transcript segments [{start, end, speaker, text}] or {"summary": ...}; never audio.
    result = models.JSONField(null=True, blank=True)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("created_at", "id")
        default_permissions = ()
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=KINDS), name="recordings_job_kind_valid"),
            models.CheckConstraint(
                condition=Q(status__in=JOB_STATUSES), name="recordings_job_status_valid"
            ),
            models.CheckConstraint(
                condition=Q(language__in=LANGUAGES), name="recordings_job_language_valid"
            ),
            models.CheckConstraint(
                condition=~Q(status=JOB_SUCCEEDED) | Q(result__isnull=False),
                name="recordings_job_succeeded_has_result",
            ),
            # One active job per recording and kind (retries are new jobs after a failure).
            models.UniqueConstraint(
                fields=["recording", "kind"],
                condition=Q(status__in=JOB_ACTIVE),
                name="recordings_job_one_active_per_kind",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.status} ({self.pk})"
