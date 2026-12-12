from django.apps import AppConfig


class CoreConfig(AppConfig):
    """Shared kernel: health checks and cross-cutting foundations (T002)."""

    name = "apps.core"
    label = "core"

    def ready(self) -> None:
        from apps.core import checks  # noqa: F401  (registers system checks)
