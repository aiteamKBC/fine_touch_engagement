from django.apps import AppConfig


class CallsConfig(AppConfig):
    """Calls: lifecycle, history and the operational overview (T021 Phase 3A).

    Orchestrates presence (calls → presence services) and subscribes to the accounts module's
    `sessions_ended` signal, so accounts never depends on calls (T002).
    """

    name = "apps.calls"
    label = "calls"

    def ready(self) -> None:
        from apps.accounts.signals import sessions_ended
        from apps.calls import services

        def _receiver(sender, user, reason, **kwargs):
            services.on_sessions_ended(user, reason)

        sessions_ended.connect(_receiver, weak=False, dispatch_uid="calls.end_agent_activity")
