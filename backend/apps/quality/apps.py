from django.apps import AppConfig


class QualityConfig(AppConfig):
    """Quality evaluations of calls by Super Admins against a versioned scorecard (T026)."""

    name = "apps.quality"
    label = "quality"
