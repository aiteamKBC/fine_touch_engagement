"""One-time historical import of a former Shopify store from its seven CSV exports.

Runbook: Engineering/integration/shopify-history-import.md. Output is aggregate only (counts and
money totals), never names, phone numbers, e-mail addresses or addresses.

Dry run, files only (no database):
    manage.py import_shopify_history --source ../.local/shopify_data --store-ref kent_legacy

Dry run with the read-only database comparison (existing customers, existing sales, catalogue):
    ... --check-database --confirm-database <name> [--review-file ../.local/<file>.csv]

Execution (owner approval required; repeats the reviewed plan digest; one transaction):
    ... --execute --plan-digest <digest> --approval "<owner approval reference>"
        --confirm-database <name> [--name-ar ... --name-en ... --shop-domain ...]

Review of a held order (a Super Admin decision recorded by the operator):
    ... --resolve <record id> --as import|duplicate --approval "..." --confirm-database <name>

Reversal of a batch (tombstones what it created; nothing is deleted):
    ... --revert <batch id> --approval "..." --confirm-database <name>

Reconciliation of an executed batch:
    ... --reconcile <batch id> --confirm-database <name>

Owner-approved historical recognition of fulfilled orders of the closed store (SH-14):
    ... --recognise --confirm-database <name>                  (preview, read-only)
    ... --recognise --apply --approval "..." --confirm-database <name>
    ... --void-recognition --reason "..." --approval "..." --confirm-database <name>

Owner-approved acceptance of the payments recorded in the closed store's exports (SH-17):
    ... --accept-payments --confirm-database <name>            (preview, read-only, digest)
    ... --accept-payments --apply --plan-digest <digest> --approval "..." --confirm-database <name>
    ... --void-acceptance --reason "..." --approval "..." --confirm-database <name>
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.core.errors import DomainError
from apps.shopify import history_acceptance as ha
from apps.shopify import history_import as hi
from apps.shopify import vocabulary as v

LOCAL_DIR_NAME = ".local"
DEFAULT_REF = "kent_legacy"


def _inside_local(path: Path) -> bool:
    return LOCAL_DIR_NAME in path.resolve().parts


class Command(BaseCommand):
    help = "Dry-run or execute the historical import of a former Shopify store (aggregates only)."

    def add_arguments(self, parser):
        parser.add_argument("--source", default="", help="Directory holding the seven CSV exports.")
        parser.add_argument("--store-ref", default=DEFAULT_REF)
        parser.add_argument("--check-database", action="store_true")
        parser.add_argument("--review-file", default="")
        parser.add_argument("--execute", action="store_true")
        parser.add_argument("--plan-digest", default="")
        parser.add_argument("--approval", default="")
        parser.add_argument("--actor", default="operator")
        parser.add_argument("--confirm-database", default="")
        parser.add_argument("--name-ar", default=v.HISTORICAL_CHANNEL_NAME_AR)
        parser.add_argument("--name-en", default=v.HISTORICAL_CHANNEL_NAME_EN)
        parser.add_argument("--shop-domain", default="")
        parser.add_argument("--resolve", default="")
        parser.add_argument(
            "--as", dest="resolution", default="", choices=["", *v.HISTORY_RESOLUTIONS]
        )
        parser.add_argument("--revert", default="")
        parser.add_argument("--reconcile", default="")
        parser.add_argument("--recognise", action="store_true")
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--void-recognition", action="store_true")
        parser.add_argument("--accept-payments", action="store_true")
        parser.add_argument("--void-acceptance", action="store_true")
        parser.add_argument("--reason", default="")

    # --- helpers -----------------------------------------------------------------------------
    def _out(self, data) -> None:
        self.stdout.write(json.dumps(data, indent=1, ensure_ascii=False, default=str))

    def _confirm_database(self, options) -> None:
        if options["confirm_database"] != settings.DATABASES["default"]["NAME"]:
            raise CommandError("--confirm-database does not match the configured database.")
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('public.shopify_history_batch') IS NOT NULL")
            if not cursor.fetchone()[0]:
                raise CommandError("The Shopify historical import migration is not applied.")

    def _source(self, options) -> Path:
        source = Path(options["source"])
        if not options["source"] or not source.is_dir():
            raise CommandError("--source must be the directory holding the CSV exports.")
        if not _inside_local(source):
            raise CommandError("Customer exports must stay in the git-ignored .local/ folder.")
        return source

    # --- entry -------------------------------------------------------------------------------
    def handle(self, *args, **options):
        try:
            if options["resolve"]:
                return self._resolve(options)
            if options["revert"]:
                return self._revert(options)
            if options["reconcile"]:
                return self._reconcile(options)
            if options["recognise"] or options["void_recognition"]:
                return self._recognition(options)
            if options["accept_payments"] or options["void_acceptance"]:
                return self._acceptance(options)
            return self._plan(options)
        except DomainError as exc:
            raise CommandError(f"refused: {exc.code}") from exc

    def _plan(self, options) -> None:
        source = self._source(options)
        ref = options["store_ref"]
        if not v.STORE_REF_RE.match(ref):
            raise CommandError("--store-ref is not a valid store reference.")
        check = options["check_database"] or options["execute"]
        if check:
            self._confirm_database(options)
        if options["execute"]:
            return self._execute(source, options)
        if check:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                p = hi.plan(source, store_ref=ref, check_database=True)
        else:
            p = hi.plan(source, store_ref=ref, check_database=False)
        self._out(hi.statistics(p))
        self.stdout.write(f"plan digest: {p.digest}")
        if options["review_file"]:
            self._review_file(p, Path(options["review_file"]))
        if not check:
            self.stdout.write(
                "Files only: no database comparison. Run with --check-database for the plan the "
                "execution will repeat."
            )
        self.stdout.write("Dry run only: nothing was written to the database.")

    def _review_file(self, p, path: Path) -> None:
        if not _inside_local(path):
            raise CommandError(
                "The review file must be written under the git-ignored .local/ folder."
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(
                [
                    "entity",
                    "source_key",
                    "order_name",
                    "order_date",
                    "total",
                    "action",
                    "reason",
                    "matched_sales",
                ]
            )
            for d in p.decisions:
                if d.action in (v.H_LINKED, v.H_HELD, v.H_EXCLUDED):
                    data = d.record.data
                    writer.writerow(
                        [
                            d.record.entity,
                            d.record.source_key,
                            data.get("name", ""),
                            data.get("created_at") or "",
                            data.get("total_price") or "",
                            d.action,
                            d.reason,
                            " ".join(d.matched),
                        ]
                    )
        self.stdout.write(f"review file written ({path.name}): order references and reasons only.")

    def _execute(self, source: Path, options) -> None:
        if not options["plan_digest"] or not options["approval"].strip():
            raise CommandError("--execute needs --plan-digest (from the dry run) and --approval.")
        ref = options["store_ref"]
        batch = hi.execute(
            source,
            store_ref=ref,
            expected_digest=options["plan_digest"],
            approval_reference=options["approval"],
            actor_reference=options["actor"],
            name_ar=options["name_ar"],
            name_en=options["name_en"],
            shop_domain=options["shop_domain"] or f"{ref.replace('_', '-')}-former.myshopify.com",
        )
        self._out(
            {
                "batch": str(batch.pk),
                "status": batch.status,
                "reconciliation_ok": batch.reconciliation.get("ok"),
                "reconciliation": batch.reconciliation.get("checks"),
                "decisions": batch.statistics.get("decisions"),
                "product_links": batch.statistics.get("product_links"),
                "identity": batch.statistics.get("identity"),
            }
        )

    def _resolve(self, options) -> None:
        self._confirm_database(options)
        if not options["resolution"]:
            raise CommandError("--resolve needs --as import|duplicate.")
        record = hi.resolve_held(
            options["resolve"],
            resolution=options["resolution"],
            approval_reference=options["approval"],
            actor_reference=options["actor"],
        )
        self._out({"record": str(record.pk), "resolution": record.resolution})

    def _revert(self, options) -> None:
        self._confirm_database(options)
        self._out(
            hi.revert(
                options["revert"],
                approval_reference=options["approval"],
                actor_reference=options["actor"],
            )
        )

    def _recognition(self, options) -> None:
        self._confirm_database(options)
        ref = options["store_ref"]
        if options["void_recognition"]:
            return self._out(
                hi.void_recognition(
                    ref,
                    reason=options["reason"],
                    approval_reference=options["approval"],
                    actor_reference=options["actor"],
                )
            )
        if not options["apply"]:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                self._out(hi.recognition_preview(ref))
            self.stdout.write("Preview only: nothing was written (--apply --approval records).")
            return None
        return self._out(
            hi.recognise(
                ref, approval_reference=options["approval"], actor_reference=options["actor"]
            )
        )

    def _acceptance(self, options) -> None:
        self._confirm_database(options)
        ref = options["store_ref"]
        if options["void_acceptance"]:
            return self._out(
                ha.void(
                    ref,
                    reason=options["reason"],
                    approval_reference=options["approval"],
                    actor_reference=options["actor"],
                )
            )
        if not options["apply"]:
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                self._out(ha.preview(ref))
            self.stdout.write(
                "Preview only: nothing was written (--apply --plan-digest --approval records)."
            )
            return None
        return self._out(
            ha.accept(
                ref,
                plan_digest=options["plan_digest"],
                approval_reference=options["approval"],
                actor_reference=options["actor"],
            )
        )

    def _reconcile(self, options) -> None:
        from apps.shopify.models import HistoryBatch

        self._confirm_database(options)
        batch = HistoryBatch.objects.select_related("store").filter(pk=options["reconcile"]).first()
        if batch is None:
            raise CommandError("Unknown batch.")
        expected = {k: c["expected"] for k, c in (batch.reconciliation.get("checks") or {}).items()}
        result = hi.reconcile(batch.store, expected)
        self._out(
            {
                "batch": str(batch.pk),
                "status": batch.status,
                "ok": result["ok"],
                "checks": result["checks"],
            }
        )
