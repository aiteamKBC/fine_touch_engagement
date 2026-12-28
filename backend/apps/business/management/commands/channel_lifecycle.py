"""Purchase stages of the customer lifecycle (owner decisions 2026-12-16 and 2026-12-28, B042 §2-3).

    manage.py channel_lifecycle            evaluate only (read-only; the default)
    manage.py channel_lifecycle --report   before/after reconciliation report (read-only, JSON)
    manage.py channel_lifecycle --apply    advance the stages the purchases support

`--apply` writes to customer records: it refuses to run unless the lifecycle is active (migrations
crm.0008 and crm.0010 applied and CRM_CHANNEL_LIFECYCLE_ENABLED), and a production run needs owner
approval. It is forward only: no stage is ever lowered, and payment states are never changed.
Output is counts only (no customer identifiers or personal data).
"""

import json
from collections import Counter

from django.core.management.base import BaseCommand, CommandError

from apps.business import lifecycle


class Command(BaseCommand):
    help = "Evaluate (default) or apply the website purchase stages of the customer lifecycle."

    def add_arguments(self, parser):
        parser.add_argument("--channel", default=None)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--report", action="store_true")

    def handle(self, *args, **opts):
        channel = opts["channel"]
        if opts["report"]:
            report = lifecycle.reconciliation_report()
            self.stdout.write(json.dumps(report, default=str, indent=2, ensure_ascii=False))
            return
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
                "Inactive: apply migrations crm.0008 and crm.0010 and set "
                "FTEC_CRM_CHANNEL_LIFECYCLE_ENABLED first."
            )
        self.stdout.write(f"applied: {dict(lifecycle.qualify(channel=channel)) or 'nothing to do'}")
