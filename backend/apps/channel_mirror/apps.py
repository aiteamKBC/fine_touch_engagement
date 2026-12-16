from django.apps import AppConfig


class ChannelMirrorConfig(AppConfig):
    """Local copies of the sales-channel databases (B040 / T028): schemas `src_kent_wnl` and
    `src_kent_fine_touch`. Written only by the synchronisation worker."""

    name = "apps.channel_mirror"
    label = "channel_mirror"
