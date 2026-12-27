from django.apps import AppConfig


class OrdersConfig(AppConfig):
    """Native Engagement Center sales: quotations, reservations, orders, payments, refunds and
    customer service cases (B041 / T029)."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.orders"
    label = "orders"
    verbose_name = "Native sales and customer service"
