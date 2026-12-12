"""Read-only check that the configured database is the expected Neon target (T006).

Prints only non-secret facts; exits non-zero on any mismatch. Safe to run at any time.
"""

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.management.base import BaseCommand, CommandError

from apps.core.database_target import verify_target


class Command(BaseCommand):
    help = "Verify (read-only) that the database is the expected Neon project/branch/endpoint."

    def handle(self, *args, **options):
        try:
            identity = verify_target()
        except ImproperlyConfigured as exc:
            raise CommandError(str(exc)) from exc
        db = settings.DATABASES["default"]
        self.stdout.write(
            "\n".join(
                [
                    f"environment: {settings.FTEC_ENVIRONMENT}",
                    f"access: {settings.FTEC_DATABASE_ACCESS} "
                    f"({'pooled' if db.get('DISABLE_SERVER_SIDE_CURSORS') else 'direct'})",
                    "neon project/branch/endpoint: match expected",
                    f"database: {identity.database}",
                    f"role: {identity.role}",
                    f"server_version: {identity.server_version}",
                    f"sslmode: {db['OPTIONS'].get('sslmode')}",
                    f"channel_binding: {db['OPTIONS'].get('channel_binding', '-')}",
                ]
            )
        )
