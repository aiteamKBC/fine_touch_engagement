from django.apps import AppConfig


class CustomerDirectoryConfig(AppConfig):
    """Customer-directory boundary (B038 / T025 §7.6): the only way Engagement Center modules
    reach customer identity. The e-commerce platform is the system of record; until its adapter
    exists, the interim adapter is the local `crm` schema. No models of its own."""

    name = "apps.customer_directory"
    label = "customer_directory"
