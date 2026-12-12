from django.apps import AppConfig


class AccountsConfig(AppConfig):
    """Identity module: the unified custom user model (T004). Auth flows arrive in Phase 2."""

    name = "apps.accounts"
    label = "accounts"
