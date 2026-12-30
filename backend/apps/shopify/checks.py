"""System checks of the Shopify configuration (T037 §5.9): a refused provider or an unsafe switch
combination is reported at start-up and by `manage.py check`, not only at first use."""

from django.core.checks import Error, Warning, register


@register()
def shopify_configuration(app_configs=None, **kwargs):
    from apps.shopify import activation, registry

    problems = []
    error = registry.configuration_error(registry.provider_code(), activation.environment())
    if error:
        problems.append(Error(error, id="shopify.E001"))
    if not activation.approved() and (activation.webhooks_switch() or activation.sync_switch()):
        problems.append(
            Warning(
                "Shopify webhooks or synchronisation are switched on but stay closed until the "
                "owner's activation approval is recorded (FTEC_SHOPIFY_ACTIVATION_APPROVAL).",
                id="shopify.W001",
            )
        )
    if activation.sync_switch() and registry.provider_code() == "disabled":
        problems.append(
            Warning(
                "Shopify synchronisation is switched on but the provider is disabled: nothing is "
                "imported or reconciled.",
                id="shopify.W002",
            )
        )
    return problems
