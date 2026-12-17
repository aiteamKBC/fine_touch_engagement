"""Run the call-centre maintenance cycle (T025 §7.5).

On the Linux server, as a supervised process when the Celery worker is not used:
    python manage.py run_call_center_maintenance --interval 5
`--once` runs one cycle (for checks). Output: step counts only, never call or customer data.
"""

import time

from django.core.management.base import BaseCommand, CommandError

from apps.calls import maintenance


class Command(BaseCommand):
    help = "Run the call-centre maintenance cycle once or every --interval seconds."

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--once", action="store_true")
        group.add_argument("--interval", type=int)

    def handle(self, *args, once=False, interval=None, **options):
        if interval is not None and not 1 <= interval <= 60:
            raise CommandError("--interval must be between 1 and 60 seconds.")
        while True:
            summary = maintenance.run(source=maintenance.SOURCE_COMMAND)
            self.stdout.write(f"{summary['at']} {summary['counts']} errors={summary['errors']}")
            if once:
                return
            time.sleep(interval)
