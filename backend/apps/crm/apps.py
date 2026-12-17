from django.apps import AppConfig


class CrmConfig(AppConfig):
    """Shared customer master in PostgreSQL schema `crm` (B035 / T022).

    Shared with the Fine Touch e-commerce backend through approved SQL operations only. Other
    Engagement Center modules read it through `apps.crm.selectors` and change it through
    `apps.crm.services` (T002).
    """

    name = "apps.crm"
    label = "crm"
