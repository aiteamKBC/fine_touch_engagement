from django.apps import AppConfig


class RecordingsConfig(AppConfig):
    """Call recordings, their storage and their processing jobs (T026). Capture is OFF until
    B024 (coverage and consent) is decided; storage and AI engines are disabled until B016,
    T012 and B026 approve a location and a processor."""

    name = "apps.recordings"
    label = "recordings"
