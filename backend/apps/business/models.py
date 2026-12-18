"""Business CRM permissions (T005: checks are on permission codenames, never role names).

`BusinessAccess` is an unmanaged model with no table: it only gives the permissions a content
type. Role grants (business.0002, D13):
- Agent: view_customers, manage_customers, view_catalogue (restricted, work-related access).
- Super Admin: every permission below (comprehensive access); `confirm_payments` is granted by
  business.0003 (applied to the central CRM 2026-12-17) and `correct_history` by business.0004
  (prepared 2026-12-18, not applied).
"""

from django.db import models

PERMISSIONS = (
    ("view_customers", "View customers and Customer 360"),
    ("manage_customers", "Create customers and update their contact details"),
    ("view_catalogue", "View the product catalogue"),
    ("view_sales", "View sales, orders and payments"),
    ("view_quotes", "View quotation requests and opportunities"),
    ("view_reports", "View the business dashboard and reports"),
    ("review_data", "Review identities, product links, test records and held historical rows"),
    ("confirm_payments", "Confirm collections and manual refunds through the website"),
    ("correct_history", "Complete and correct historical sales records"),
)


class BusinessAccess(models.Model):
    class Meta:
        managed = False
        db_table = "business_access_unused"  # never created or queried
        default_permissions = ()
        permissions = PERMISSIONS

    def __str__(self) -> str:
        return "business access"
