"""Website purchase stages of the customer lifecycle (owner decision 2026-12-16).

    manage.py channel_lifecycle            evaluate only (read-only; the default)
    manage.py channel_lifecycle --apply    advance the stages the qualifying purchases support

`--apply` writes to customer records: it refuses to run unless the lifecycle is active (migration
crm.0008 applied and CRM_CHANNEL_LIFECYCLE_ENABLED), and a production run needs owner approval.
Output is counts only (no customer identifiers or personal data).
"""

from collections import Counter

from django.core.management.base import BaseCommand, CommandError

from apps.business import lifecycle


class Command(BaseCommand):
    help = "Evaluate (default) or apply the website purchase stages of the customer lifecycle."

    def add_arguments(self, parser):
        parser.add_argument("--channel", default=None)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **opts):
        channel = opts["channel"]
        if not opts["apply"]:
            evaluations = lifecycle.evaluate(channel=channel)
            counts = Counter(item.action for item in evaluations)
            unsupported = sum(
                1
                for item in evaluations
                if not lifecycle.supported(item.current_stage, item.target)
            )
            self.stdout.write(
                f"evaluated={len(evaluations)} actions={dict(counts) or 'none'} "
                f"unsupported_stages={unsupported} active={lifecycle.is_active()}"
            )
            return
        if not lifecycle.is_active():
            raise CommandError(
                "Inactive: apply migration crm.0008 and set "
                "FTEC_CRM_CHANNEL_LIFECYCLE_ENABLED first."
            )
        self.stdout.write(f"applied: {dict(lifecycle.qualify(channel=channel)) or 'nothing to do'}")
