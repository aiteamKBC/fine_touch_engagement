from django.apps import AppConfig


class UnifiedConfig(AppConfig):
    """Read-only unified views across all sales channels and historical sales (B040 / T028):
    schema `unified`. Every row carries `channel_code` for the Global Channel Selector."""

    name = "apps.unified"
    label = "unified"
