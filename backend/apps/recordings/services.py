"""Recording use cases (T026).

- register_provider_recording: the provider announced a recording (event `recording_available`).
  A metadata row is stored once per provider recording. Its audio is fetched only when storage
  is enabled.
- fetch_and_store: provider audio → approved storage, with size and SHA-256 (worker task).
- open_for_playback: restricted (permission `recordings.play_recording`), audited, streamed.
- request_processing / run_job: transcription and summaries through an approved engine only.

The recording capture policy is OFF (B024): nothing here asks a provider to record a call.
While it is off, a provider announcement of a recording is not stored and no audio is fetched
(O-05, 2026-12-18): storage being enabled is not enough. Only the approved policy decides.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import BinaryIO

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.services import record
from apps.core.errors import Conflict, DomainError, NotFound
from apps.core.request_context import RequestContext
from apps.recordings import engines, models
from apps.recordings.models import ProcessingJob, Recording
from apps.recordings.storage import StorageUnavailable, get_storage
from apps.telephony.ports import ProviderError
from apps.telephony.registry import get_provider

logger = logging.getLogger(__name__)

_ALLOWED_TYPES = ("audio/wav", "audio/x-wav", "audio/mpeg", "audio/ogg", "audio/mp4", "audio/webm")


class RecordingNotAvailable(Conflict):
    code = "recording_not_available"
    default_message = "This recording is not available for playback."


def recording_policy() -> str:
    return getattr(settings, "RECORDING_POLICY", "off")


def capture_enabled() -> bool:
    return recording_policy() != "off"


def register_provider_recording(call, payload: dict, now: datetime) -> Recording | None:
    """Inside the provider-event transaction: store the announcement once.

    Refused while the capture policy is off: no metadata row, no fetch. The provider event itself
    stays in the call's event history (with its safe payload) as evidence of the announcement."""
    if not capture_enabled():
        logger.warning("Recording announcement ignored: the recording capture policy is off")
        return None
    recording_id = str((payload or {}).get("recording_id") or "")[:150]
    if not recording_id:
        logger.warning("Recording announcement without an identifier ignored")
        return None
    content_type = str(payload.get("content_type") or "")[:100]
    duration = payload.get("duration_seconds")
    recording = Recording(
        call=call,
        provider=call.provider,
        provider_recording_id=recording_id,
        is_test=call.is_test,
        content_type=content_type if content_type in _ALLOWED_TYPES else "",
        duration_seconds=int(duration) if isinstance(duration, int) and duration >= 0 else None,
        announced_at=now,
    )
    try:
        with transaction.atomic():
            recording.save(force_insert=True)
    except IntegrityError:
        return Recording.objects.get(provider=call.provider, provider_recording_id=recording_id)
    if get_storage().enabled:
        recording_pk = recording.pk
        transaction.on_commit(lambda: _schedule_fetch(recording_pk))
    return recording


def _schedule_fetch(recording_id) -> None:
    from apps.recordings import tasks

    try:
        tasks.fetch_recording.delay(str(recording_id))
    except Exception:  # no broker: the recording stays pending and is listed on diagnostics
        logger.warning("Recording fetch could not be scheduled (no background worker)")


def fetch_and_store(recording_id) -> Recording:
    """Fetch the audio from the provider and store it (idempotent)."""
    recording = Recording.objects.get(pk=recording_id)
    if recording.status == models.AVAILABLE:
        return recording
    if not capture_enabled():
        raise RecordingNotAvailable()
    storage = get_storage()
    if not storage.enabled:
        raise StorageUnavailable()
    key = f"{recording.announced_at:%Y/%m/%d}/{recording.pk}"
    try:
        stream = get_provider().fetch_recording(recording.provider_recording_id)
        stored = storage.save(key, stream)
    except (ProviderError, ValueError, OSError) as exc:
        code = getattr(exc, "code", type(exc).__name__)[:50]
        Recording.objects.filter(pk=recording.pk).update(status=models.FAILED, error_code=code)
        raise
    with transaction.atomic():
        recording = Recording.objects.select_for_update().get(pk=recording_id)
        recording.status = models.AVAILABLE
        recording.storage_backend = storage.code
        recording.storage_key = stored.key
        recording.size_bytes = stored.size_bytes
        recording.sha256 = stored.sha256
        recording.stored_at = timezone.now()
        recording.error_code = ""
        recording.save()
    return recording


def recordings_of_call(call_id) -> list[Recording]:
    return list(Recording.objects.filter(call_id=call_id).prefetch_related("jobs"))


def recordings_list(
    *,
    date_from=None,
    date_to=None,
    status: str = "",
    agent_id=None,
    include_test: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> list[Recording]:
    """Recordings with their call, newest first (management screen). Dates are datetimes."""
    qs = (
        _recordings(
            date_from=date_from,
            date_to=date_to,
            status=status,
            agent_id=agent_id,
            include_test=include_test,
        )
        .select_related("call", "call__agent")
        .prefetch_related("jobs")
    )
    offset = max(0, offset)
    return list(qs.order_by("-announced_at", "-id")[offset : offset + max(1, min(limit, 200))])


def recordings_count(**filters) -> int:
    return _recordings(**filters).count()


def _recordings(*, date_from=None, date_to=None, status="", agent_id=None, include_test=False):
    qs = Recording.objects.all()
    if date_from is not None:
        qs = qs.filter(announced_at__gte=date_from)
    if date_to is not None:
        qs = qs.filter(announced_at__lt=date_to)
    if status:
        qs = qs.filter(status=status)
    if agent_id is not None:
        qs = qs.filter(call__agent_id=agent_id)
    if not include_test:
        qs = qs.filter(is_test=False)
    return qs


@dataclass(frozen=True)
class Playback:
    stream: BinaryIO
    content_type: str
    size_bytes: int


ACCESS_PURPOSES = ("playback", "download")


def open_for_playback(
    user, recording_id, *, context: RequestContext | None, purpose: str = "playback"
) -> Playback:
    """Every playback or download attempt is audited (who, which recording, when, result)."""
    if purpose not in ACCESS_PURPOSES:
        raise ValueError(purpose)
    recording = Recording.objects.filter(pk=recording_id).first()
    if recording is None:
        raise NotFound()
    outcome = "success"
    try:
        if recording.status != models.AVAILABLE:
            raise RecordingNotAvailable()
        storage = get_storage()
        if storage.code != recording.storage_backend:
            raise RecordingNotAvailable()
        stream = storage.open(recording.storage_key)
    except (RecordingNotAvailable, StorageUnavailable, OSError, ValueError) as exc:
        outcome = "denied"
        raise RecordingNotAvailable() from exc
    finally:
        record(
            f"recordings.{purpose}",
            actor=user,
            target=recording,
            context=context,
            outcome=outcome,
            metadata={"call_id": str(recording.call_id)},
        )
    return Playback(
        stream, recording.content_type or "application/octet-stream", recording.size_bytes or 0
    )


def request_processing(user, recording_id, *, kind: str, language: str) -> ProcessingJob:
    if kind not in models.KINDS:
        raise DomainError(code="invalid_choice", fields={"kind": list(models.KINDS)})
    if language not in models.LANGUAGES:
        raise DomainError(code="invalid_choice", fields={"language": list(models.LANGUAGES)})
    engine = (
        engines.transcription_engine()
        if kind == models.KIND_TRANSCRIPTION
        else engines.summary_engine()
    )
    if not engine.enabled:
        raise engines.ProcessingUnavailable()
    recording = Recording.objects.filter(pk=recording_id).first()
    if recording is None:
        raise NotFound()
    if recording.status != models.AVAILABLE:
        raise RecordingNotAvailable()
    job = ProcessingJob(
        recording=recording, kind=kind, language=language, engine=engine.code, requested_by=user
    )
    try:
        with transaction.atomic():
            job.save(force_insert=True)
    except IntegrityError:  # an active job of this kind exists: return it (retry-safe)
        return ProcessingJob.objects.get(
            recording=recording, kind=kind, status__in=models.JOB_ACTIVE
        )
    job_pk = job.pk
    transaction.on_commit(lambda: _schedule_job(job_pk))
    return job


def _schedule_job(job_id) -> None:
    from apps.recordings import tasks

    try:
        tasks.run_processing_job.delay(str(job_id))
    except Exception:
        logger.warning("Processing job could not be scheduled (no background worker)")


def run_job(job_id) -> ProcessingJob:
    """Worker: run one queued job through its engine."""
    with transaction.atomic():
        job = ProcessingJob.objects.select_for_update().get(pk=job_id)
        if job.status != models.JOB_QUEUED:
            return job
        job.status = models.JOB_RUNNING
        job.started_at = timezone.now()
        job.attempts += 1
        job.save()
    try:
        if job.kind == models.KIND_TRANSCRIPTION:
            recording = job.recording
            with get_storage().open(recording.storage_key) as audio:
                result = {
                    "segments": engines.normalise_segments(
                        engines.transcription_engine().transcribe(
                            audio, content_type=recording.content_type, language=job.language
                        )
                    )
                }
        else:
            transcript = (
                ProcessingJob.objects.filter(
                    recording=job.recording,
                    kind=models.KIND_TRANSCRIPTION,
                    status=models.JOB_SUCCEEDED,
                )
                .order_by("-finished_at")
                .first()
            )
            if transcript is None:
                raise engines.ProcessingUnavailable("A transcript is required first.")
            result = engines.normalise_summary(
                engines.summary_engine().summarise(
                    transcript.result.get("segments", []), language=job.language
                )
            )
        job.status, job.result, job.error_code = models.JOB_SUCCEEDED, result, ""
    except Exception as exc:  # recorded on the job; the engine's message is not stored
        job.status, job.error_code = models.JOB_FAILED, getattr(exc, "code", "engine_error")[:50]
    job.finished_at = timezone.now()
    job.save()
    return job
