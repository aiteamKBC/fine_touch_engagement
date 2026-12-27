"""Expire sent quotations past their validity date and reservations past their end time.

Idempotent and safe to repeat. Celery Beat runs the same work daily at 00:15 Cairo time (task
`orders.expire_due`); supervisors can also run it from the Sales operations screen.
"""

from django.core.management.base import BaseCommand

from apps.orders import services


class Command(BaseCommand):
    help = "Expire due quotations and reservations (native sales)."

    def handle(self, *args, **options):
        counts = services.expire_due()
        self.stdout.write(
            f"expired quotations={counts['quotations']} reservations={counts['reservations']}"
        )
