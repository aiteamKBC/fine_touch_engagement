from django.apps import AppConfig


class SalesHistoryConfig(AppConfig):
    """Historical sales records and their import (B037 / T024). PostgreSQL schema
    `sales_history`; Engagement Center private data, never shared with the website."""

    name = "apps.sales_history"
    label = "sales_history"
