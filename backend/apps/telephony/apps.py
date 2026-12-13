from django.apps import AppConfig


class TelephonyConfig(AppConfig):
    """Telephony provider boundary (T011) with the simulated adapter (T021). Owns no tables."""

    name = "apps.telephony"
    label = "telephony"
