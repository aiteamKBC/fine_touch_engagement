from django.apps import AppConfig


class ChannelSyncConfig(AppConfig):
    """Synchronisation state between the central CRM and the sales channels (B040 / T028):
    schema `sync`. Engagement Center private data, never shared with the channels."""

    name = "apps.channel_sync"
    label = "channel_sync"
