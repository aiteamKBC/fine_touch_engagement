from django.urls import path

from apps.recordings.api import views

app_name = "recordings"

urlpatterns = [
    path("operations/recordings/", views.RecordingListView.as_view(), name="recordings"),
    path(
        "operations/recordings/<uuid:recording_id>/download/",
        views.RecordingDownloadView.as_view(),
        name="recording-download",
    ),
    path(
        "operations/calls/<uuid:call_id>/recordings/",
        views.CallRecordingsView.as_view(),
        name="call-recordings",
    ),
    path(
        "operations/recordings/<uuid:recording_id>/audio/",
        views.RecordingAudioView.as_view(),
        name="recording-audio",
    ),
    path(
        "operations/recordings/<uuid:recording_id>/processing/",
        views.RecordingProcessingView.as_view(),
        name="recording-processing",
    ),
]
