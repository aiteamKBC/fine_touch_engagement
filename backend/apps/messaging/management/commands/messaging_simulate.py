"""Feed the Meta webhook fixtures through intake and processing (synthetic data only).

Refuses to run unless FTEC_ENVIRONMENT is "test" AND an isolated test database is configured
(FTEC_TEST_DATABASE_URL, config.settings.test). It never runs against the shared primary
database: development shares it with production (B034), so development is refused too. Until
the owner approves an isolated database the command is BLOCKED.
"""

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "meta"


def refusal() -> str | None:
    if getattr(settings, "FTEC_ENVIRONMENT", "") != "test":
        return "messaging_simulate runs only with config.settings.test."
    if not getattr(settings, "FTEC_TEST_DATABASE_CONFIGURED", False):
        return "No isolated test database is configured (FTEC_TEST_DATABASE_URL): BLOCKED."
    if (getattr(settings, "FTEC_MESSAGING_PROVIDER", "") or "") != "simulated":
        return "Set FTEC_MESSAGING_PROVIDER=simulated for the simulation."
    return None


class Command(BaseCommand):
    help = "Process the Meta webhook fixtures against an isolated test database (synthetic)."

    def add_arguments(self, parser):
        parser.add_argument("--fixture", action="append", default=[], help="Fixture file name")

    def handle(self, *args, **options):
        problem = refusal()
        if problem:
            raise CommandError(problem)
        from apps.messaging import intake, signatures

        names = options["fixture"] or sorted(p.name for p in FIXTURES.glob("*.json"))
        for name in names:
            payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            event, created = intake.store("meta", payload, signatures.body_digest(body))
            status = intake.process_event(event.pk) if created else event.status
            self.stdout.write(f"{name}: {status}")
