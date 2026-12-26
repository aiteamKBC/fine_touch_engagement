"""Recordings API (T026). Views handle HTTP only; rules live in apps.recordings.services.

- operations/calls/<id>/recordings/        `calls.view_operations`: metadata only.
- operations/recordings/                   `calls.view_operations`: recordings with their call.
- operations/recordings/<id>/audio/        `recordings.play_recording`: every attempt audited.
- operations/recordings/<id>/download/     `recordings.play_recording`: file download, audited.
- operations/recordings/<id>/processing/   `recordings.manage_processing`: transcription or
                                           summary job (refused while no engine is enabled).
"""

from __future__ import annotations

import mimetypes

from django.http import FileResponse
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require
from apps.calls import selectors as call_selectors
from apps.calls.permissions import CanViewOperations
from apps.calls.selectors import business_day_bounds
from apps.core import paging
from apps.core.errors import NotFound
from apps.core.paging import PageQuery
from apps.core.request_context import RequestContext
from apps.recordings import engines, models, services, storage

CanPlayRecordings = require("recordings.play_recording")
CanManageProcessing = require("recordings.manage_processing")


class ProcessingRequestSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=models.KINDS)
    language = serializers.ChoiceField(choices=models.LANGUAGES, required=False, default="auto")


def _job(job, *, with_result: bool = False) -> dict:
    """Transcripts and summaries are as sensitive as the audio: their content is included only
    for users who may play recordings."""
    return {
        "id": str(job.pk),
        "kind": job.kind,
        "language": job.language,
        "status": job.status,
        "error_code": job.error_code,
        "created_at": job.created_at,
        "finished_at": job.finished_at,
        "result": job.result if with_result and job.status == models.JOB_SUCCEEDED else None,
    }


def _may_read_content(user) -> bool:
    return user.has_perm("recordings.play_recording")


def _call_summary(call) -> dict:
    return {
        "id": str(call.pk),
        "direction": call.direction,
        "status": call.status,
        "started_at": call.started_at,
        "agent": None if call.agent_id is None else call.agent.full_name,
    }


def recording_payload(recording, *, with_results: bool = False, with_call: bool = False) -> dict:
    payload = {
        "id": str(recording.pk),
        "status": recording.status,
        "simulated": recording.is_test,
        "content_type": recording.content_type,
        "size_bytes": recording.size_bytes,
        "duration_seconds": recording.duration_seconds,
        "error_code": recording.error_code,
        "announced_at": recording.announced_at,
        "stored_at": recording.stored_at,
        "jobs": [_job(job, with_result=with_results) for job in recording.jobs.all()],
    }
    if with_call:
        payload["call"] = _call_summary(recording.call)
    return payload


def _no_store(response):
    response["Cache-Control"] = "no-store"
    return response


class CallRecordingsView(APIView):
    permission_classes = [CanViewOperations]

    def get(self, request: Request, call_id) -> Response:
        if call_selectors.call_with_events(call_id) is None:
            raise NotFound()
        return _no_store(
            Response(
                {
                    "capture": _capture(),
                    "recordings": [
                        recording_payload(r, with_results=_may_read_content(request.user))
                        for r in services.recordings_of_call(call_id)
                    ],
                }
            )
        )


class RecordingListFilter(PageQuery):
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    status = serializers.ChoiceField(choices=models.STATUSES, required=False, default="")
    agent = serializers.UUIDField(required=False)
    include_test = serializers.BooleanField(required=False, default=False)


class RecordingListView(APIView):
    """GET operations/recordings/ — recordings with their call (metadata; newest first)."""

    permission_classes = [CanViewOperations]

    def get(self, request: Request) -> Response:
        serializer = RecordingListFilter(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        filters = {
            "date_from": business_day_bounds(data["date_from"])[0]
            if data.get("date_from")
            else None,
            "date_to": business_day_bounds(data["date_to"])[1] if data.get("date_to") else None,
            "status": data["status"],
            "agent_id": data.get("agent"),
            "include_test": data["include_test"],
        }
        offset, limit = paging.window(data["page"], data["page_size"])
        rows = services.recordings_list(**filters, limit=limit, offset=offset)
        return _no_store(
            Response(
                {
                    "capture": _capture(),
                    "recordings": [recording_payload(r, with_call=True) for r in rows],
                    **paging.info(
                        services.recordings_count(**filters), data["page"], data["page_size"]
                    ),
                }
            )
        )


def _capture() -> dict:
    return {
        "policy": services.recording_policy(),
        "storage": storage.get_storage().code,
        "transcription": engines.transcription_engine().enabled,
        "summary": engines.summary_engine().enabled,
    }


def _audio_response(request: Request, recording_id, *, purpose: str):
    playback = services.open_for_playback(
        request.user, recording_id, context=RequestContext.from_request(request), purpose=purpose
    )
    response = FileResponse(playback.stream, content_type=playback.content_type)
    if playback.size_bytes:
        response["Content-Length"] = str(playback.size_bytes)
    response["Cache-Control"] = "no-store"
    if purpose == "download":
        extension = mimetypes.guess_extension(playback.content_type) or ".bin"
        response["Content-Disposition"] = (
            f'attachment; filename="call-recording-{recording_id}{extension}"'
        )
    else:
        response["Content-Disposition"] = "inline"
    response["X-Content-Type-Options"] = "nosniff"
    return response


class RecordingAudioView(APIView):
    permission_classes = [CanPlayRecordings]

    def get(self, request: Request, recording_id):
        return _audio_response(request, recording_id, purpose="playback")


class RecordingDownloadView(APIView):
    permission_classes = [CanPlayRecordings]

    def get(self, request: Request, recording_id):
        return _audio_response(request, recording_id, purpose="download")


class RecordingProcessingView(APIView):
    permission_classes = [CanManageProcessing]

    def post(self, request: Request, recording_id) -> Response:
        serializer = ProcessingRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        job = services.request_processing(request.user, recording_id, **serializer.validated_data)
        return _no_store(Response(_job(job), status=status.HTTP_202_ACCEPTED))
