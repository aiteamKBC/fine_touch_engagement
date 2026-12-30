from django.apps import AppConfig


class MessagingConfig(AppConfig):
    """Omnichannel conversations: Facebook Messenger and comments, Instagram messages and
    comments, WhatsApp and Meta Lead Ads (B045-B048 / T033-T036). Every live integration ships
    disabled; provider code lives only in `apps.messaging.adapters`."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.messaging"
    label = "messaging"
    verbose_name = "Omnichannel conversations"

    def ready(self):
        from apps.messaging import checks  # noqa: F401  (registers the system checks)
