from django.apps import AppConfig


class LeadsConfig(AppConfig):
    """Lead management foundation: sales opportunities and enquiries of shared CRM customers
    (B036 / T023). Engagement Center private data in schema `public`; never shared with the
    e-commerce website."""

    name = "apps.leads"
    label = "leads"
