"""Import the historical sales workbooks (B037 / T024).

Runbook: Engineering/schema/sales-history.md §8.

Dry run (default; reads the files only, no database):
    manage.py import_sales_history --source ../.local/historical-data --country-policy EG
    [--check-existing]       read-only lookup of how many phone numbers already have a customer
    [--review-file PATH]     row locations and reasons (no names, phones or amounts), .local/ only

Execution (writes; only after the owner-approved preconditions in the runbook):
    manage.py import_sales_history --source … --country-policy EG --execute
        --plan-digest <digest from the dry run> --label "<batch label>"
        --confirm-database <name>

Output is aggregate only: counts and totals, never names, phone numbers, addresses or references.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.sales_history import services
from apps.sales_history import vocabulary as v
from apps.sales_history.planning import statistics

LOCAL_DIR_NAME = ".local"


def _inside_local(path: Path) -> bool:
    return LOCAL_DIR_NAME in path.resolve().parts


class Command(BaseCommand):
    help = "Dry-run or execute the historical sales import (aggregate output only)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--source", required=True, help="Directory holding the .xlsx workbooks."
        )
        parser.add_argument("--country-policy", required=True, choices=v.COUNTRY_POLICIES)
        parser.add_argument("--check-existing", action="store_true")
        parser.add_argument("--review-file", default="")
        parser.add_argument("--execute", action="store_true")
        parser.add_argument("--plan-digest", default="")
        parser.add_argument("--label", default="")
        parser.add_argument("--confirm-database", default="")

    def handle(self, *args, **options):
        source = Path(options["source"])
        if not source.is_dir():
            raise CommandError("The source directory does not exist.")
        if not _inside_local(source):
            raise CommandError("Source workbooks must stay in the git-ignored .local/ folder.")
        _chosen, excluded = services.discover(source)
        prepared = services.prepare(source, country_policy=options["country_policy"])
        stats = statistics(prepared.plan)
        manifest = [
            {
                "file": f.name,
                "sha256": f.sha256,
                "size_bytes": f.size_bytes,
                "sheets": list(f.sheet_names),
            }
            for f in prepared.files
        ]
        self.stdout.write(
            json.dumps(
                {
                    "files": len(prepared.files),
                    "manifest": manifest,
                    "excluded_files": excluded,
                    **stats,
                },
                indent=1,
                ensure_ascii=False,
            )
        )
        self.stdout.write(f"plan digest: {prepared.plan.digest}")
        if options["check_existing"]:
            self._check_existing(prepared)
        if options["review_file"]:
            self._write_review_file(prepared, Path(options["review_file"]))
        if not options["execute"]:
            self.stdout.write("Dry run only: nothing was written to the database.")
            return
        self._execute(prepared, options)

    def _check_existing(self, prepared) -> None:
        phones = sorted(prepared.plan.groups)
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION READ ONLY")
            cursor.execute(
                "SELECT count(DISTINCT value) FROM crm.contact_point "
                "WHERE kind = 'phone' AND status = 'active' AND value = ANY(%s)",
                [phones],
            )
            existing = cursor.fetchone()[0]
        self.stdout.write(
            f"read-only check: {existing} of {len(phones)} phone numbers already belong "
            "to a CRM customer"
        )

    def _write_review_file(self, prepared, path: Path) -> None:
        if not _inside_local(path):
            raise CommandError(
                "The review file must be written under the git-ignored .local/ folder."
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                ["workbook", "sheet", "row", "row_kind", "resolution", "reason", "issues"]
            )
            for d in prepared.plan.decisions:
                if d.resolution in (v.RES_NEEDS_REVIEW, v.RES_DUPLICATE):
                    writer.writerow(
                        [
                            d.record.workbook,
                            d.record.sheet,
                            d.record.row_number,
                            d.record.kind,
                            d.resolution,
                            d.reason,
                            ";".join(d.record.issues),
                        ]
                    )
        self.stdout.write(
            f"review file written ({path.name}); it lists row locations and reasons only."
        )

    def _execute(self, prepared, options) -> None:
        if not options["plan_digest"] or not options["label"]:
            raise CommandError("--execute needs --plan-digest (from the dry run) and --label.")
        expected_db = settings.DATABASES["default"]["NAME"]
        if options["confirm_database"] != expected_db:
            raise CommandError("--confirm-database does not match the configured database.")
        call_command("verify_database_target")
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('sales_history.sale') IS NOT NULL")
            if not cursor.fetchone()[0]:
                raise CommandError("The sales_history migrations are not applied.")
        batch = services.execute(
            prepared,
            label=options["label"],
            expected_digest=options["plan_digest"],
            progress=lambda message: self.stdout.write(message),
        )
        self.stdout.write(
            json.dumps(
                {
                    "batch": str(batch.pk),
                    "status": batch.status,
                    **batch.statistics.get("execution", {}),
                },
                indent=1,
            )
        )
