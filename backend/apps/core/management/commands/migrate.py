"""Guarded `migrate` (T006 rev. 2026-12-12). Overrides Django's built-in command.

Before any schema write it requires:
1. Migration access (FTEC_DATABASE_ACCESS=migration → direct, non-pooled Neon URL), except in
   the isolated test environment where Django's test runner migrates its throwaway database.
2. A verified target: the connected Neon project, branch and endpoint must equal the expected
   identity configured for this environment.
`--plan` and `--check` are read-only and are allowed with application access.
"""

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.management.base import CommandError
from django.core.management.commands.migrate import Command as DjangoMigrateCommand

from apps.core.database_target import verify_target


class Command(DjangoMigrateCommand):
    def handle(self, *args, **options):
        read_only = options.get("plan") or options.get("check_unapplied")
        if (
            not read_only
            and settings.FTEC_ENVIRONMENT != "test"
            and settings.FTEC_DATABASE_ACCESS != "migration"
        ):
            raise CommandError(
                "Schema changes need migration access: run with FTEC_DATABASE_ACCESS=migration "
                "(direct Neon connection). The pooled application URL is not used for DDL."
            )
        try:
            identity = verify_target(options["database"])
        except ImproperlyConfigured as exc:
            raise CommandError(str(exc)) from exc
        if options["verbosity"] >= 1 and settings.FTEC_ENVIRONMENT != "test":
            self.stdout.write(
                f"Verified database target: environment={settings.FTEC_ENVIRONMENT}, "
                f"database={identity.database}, PostgreSQL {identity.server_version}."
            )
        return super().handle(*args, **options)
