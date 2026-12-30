"""System checks of omnichannel configuration (validation 2026-12-29, scenario DB-76).

A provider or assistant engine that the environment refuses (simulated outside `test`, Meta
without the owner's activation approval, an unknown code) is reported at start-up and by
`manage.py check`, not only at first use.
"""

from django.conf import settings
from django.core.checks import Error, register


@register()
def messaging_configuration(app_configs=None, **kwargs):
    from apps.messaging import registry

    environment = getattr(settings, "FTEC_ENVIRONMENT", "") or ""
    errors = []
    problem = registry.configuration_error(registry.provider_code(), environment)
    if problem:
        errors.append(Error(problem, id="messaging.E001"))
    engine = getattr(settings, "FTEC_MESSAGING_AI_ENGINE", "disabled") or "disabled"
    if engine != "disabled" and environment not in registry.NON_PRODUCTION_ENVIRONMENTS:
        errors.append(
            Error(
                "The simulated assistant engine is used only in the test environment.",
                id="messaging.E002",
            )
        )
    return errors
