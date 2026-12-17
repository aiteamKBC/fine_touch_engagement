from django.apps import AppConfig


class BusinessConfig(AppConfig):
    """Business CRM (B040 / T028): dashboard, customers, Customer 360, catalogue, sales,
    payments, quotation requests, reviews and reporting over the central CRM.

    Reads the `unified` views; writes only through `apps.crm` services and review services.
    Owns no tables: `models.BusinessAccess` exists only to carry the permissions (T005).
    """

    name = "apps.business"
    label = "business"
