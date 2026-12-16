"""Start-up check: the telephony provider must be valid for the environment (registry rules)."""

from django.core.checks import Error, register

from apps.telephony import registry


@register()
def telephony_provider_check(app_configs, **kwargs):
    code, environment = registry._selected()
    problem = registry.configuration_error(code, environment)
    if problem is None:
        return []
    return [
        Error(
            problem,
            hint="Set FTEC_TELEPHONY_PROVIDER to a supported provider for this environment, or "
            "to 'none' (Engineering/ENVIRONMENTS.md §2). Production never uses the test adapter.",
            id="telephony.E001",
        )
    ]
