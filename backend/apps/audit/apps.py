from django.apps import AppConfig


class AuditConfig(AppConfig):
    """Append-only security and business audit trail (B015, T020)."""

    name = "apps.audit"
    label = "audit"
