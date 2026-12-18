# ruff: noqa: E501
"""Central CRM channel synchronisation (B040 / T028). Output: counts only, never record data.

manage.py channel_sync snapshot --channel kent_wnl [--one-time-existing-connection --confirm]
    Initial copy / full comparison into the mirrors. Uses the dedicated read-only reader
    (FTEC_<CHANNEL>_SYNC_URL). `--one-time-existing-connection` allows the existing channel
    connection for the owner-authorised one-time snapshot (2026-12-15), always in READ ONLY
    transactions; it is refused for every other action.
manage.py channel_sync identities [--channel …]   resolve channel identities (D3)
manage.py channel_sync suggest-products            product link suggestions (D11)
manage.py channel_sync run --once | --interval N   near-real-time consumption of live channels
manage.py channel_sync reconcile --channel …       full comparison (dedicated reader only)
manage.py channel_sync enable|disable --channel …  allow or stop recurring synchronisation
manage.py channel_sync resume --channel …          resume a paused channel after fixing the cause
manage.py channel_sync approve-deletions --channel … --confirm
    authorised review of a change window refused as a mass deletion: applies it (rows are
    marked removed at the source, never deleted; CRM customers and sales history are kept),
    resumes the channel and is audited (retention policy, 2026-12-18)
manage.py channel_sync verify [--channel …]        verify capture triggers and schema (reader only)
manage.py channel_sync detect-changes [--channel …] linked identity changes → conflicts (C1)
manage.py channel_sync status                      state per channel (no record data)
"""

import time

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.channel_mirror import spec
from apps.channel_sync import engine, identity, integrity, matcher, source_db, tasks
from apps.channel_sync.models import Source, TableState

CHANNELS = [c.code for c in spec.CHANNELS]


class Command(BaseCommand):
    help = "Central CRM channel synchronisation (snapshot, identities, run, reconcile, status)."

    def add_arguments(self, parser):
        parser.add_argument(
            "action",
            choices=[
                "snapshot",
                "identities",
                "suggest-products",
                "run",
                "reconcile",
                "enable",
                "disable",
                "resume",
                "approve-deletions",
                "verify",
                "detect-changes",
                "status",
            ],
        )
        parser.add_argument("--channel", choices=CHANNELS)
        parser.add_argument("--one-time-existing-connection", action="store_true")
        parser.add_argument("--confirm", action="store_true")
        parser.add_argument("--allow-mass-tombstone", action="store_true")
        parser.add_argument("--once", action="store_true")
        parser.add_argument("--interval", type=int)

    def handle(self, *args, action, channel=None, **opts):
        handler = getattr(self, "_" + action.replace("-", "_"))
        handler(channel, opts)

    def _channels(self, channel):
        return [channel] if channel else CHANNELS

    def _snapshot(self, channel, opts):
        if not channel:
            raise CommandError("--channel is required for a snapshot.")
        owner_once = opts["one_time_existing_connection"]
        if owner_once and not opts["confirm"]:
            raise CommandError(
                "The one-time snapshot through the existing connection needs --confirm."
            )
        run, counts = engine.snapshot(
            channel,
            allow_owner_once=owner_once,
            allow_mass_tombstone=opts["allow_mass_tombstone"],
        )
        self.stdout.write(
            f"{channel}: run {run.pk} {run.status}; read={counts.read} inserted={counts.inserted} "
            f"updated={counts.updated} unchanged={counts.unchanged} tombstoned={counts.tombstoned}"
        )
        for table, c in counts.tables.items():
            self.stdout.write(f"  {table}: {c}")

    def _reconcile(self, channel, opts):
        for code in self._channels(channel):
            run, counts = engine.reconcile(code, allow_mass_tombstone=opts["allow_mass_tombstone"])
            self.stdout.write(
                f"{code}: reconcile run {run.pk}; inserted={counts.inserted} "
                f"updated={counts.updated} tombstoned={counts.tombstoned}"
            )

    def _identities(self, channel, opts):
        outcome = identity.resolve(channel)
        self.stdout.write(f"identities: {dict(outcome) or 'nothing pending'}")

    def _suggest_products(self, channel, opts):
        self.stdout.write(f"product suggestions: {dict(matcher.suggest()) or 'none'}")

    def _run(self, channel, opts):
        interval = opts["interval"]
        if not opts["once"] and not interval:
            raise CommandError("Use --once or --interval N.")
        if interval is not None and not 1 <= interval <= 300:
            raise CommandError("--interval must be between 1 and 300 seconds.")
        while True:
            for code in self._channels(channel):
                try:
                    status, delivered = tasks.run_cycle(code)  # same cycle as the worker (Y-03)
                    self.stdout.write(
                        f"{timezone.now():%H:%M:%S} {code}: {status} outbound={delivered}"
                    )
                except Exception as exc:  # report and continue with the next cycle
                    self.stderr.write(
                        f"{code}: failed ({getattr(exc, 'code', type(exc).__name__)})"
                    )
            if opts["once"]:
                return
            time.sleep(interval)

    def _enable(self, channel, opts):
        if not channel:
            raise CommandError("--channel is required.")
        engine.set_enabled(channel, True)
        self.stdout.write(f"{channel}: enabled (runs only once the channel is live)")

    def _disable(self, channel, opts):
        if not channel:
            raise CommandError("--channel is required.")
        engine.set_enabled(channel, False)
        self.stdout.write(f"{channel}: disabled")

    def _resume(self, channel, opts):
        if not channel:
            raise CommandError("--channel is required.")
        engine.resume(channel)
        self.stdout.write(f"{channel}: resumed (the next cycle verifies capture and schema first)")

    def _approve_deletions(self, channel, opts):
        if not channel:
            raise CommandError("--channel is required.")
        if not opts["confirm"]:
            raise CommandError(
                "Review the refused window first (status, failed run counts), then add --confirm."
            )
        result = engine.consume(channel, approve_deletions=True)
        self.stdout.write(
            f"{channel}: {result.status}; events={result.events} "
            f"tombstoned={result.counts.tombstoned} (marked removed at source, nothing deleted)"
        )
        for table, c in result.counts.tables.items():
            self.stdout.write(f"  {table}: {c}")

    def _verify(self, channel, opts):
        for code in self._channels(channel):
            with source_db.open_snapshot(code, purpose=source_db.PURPOSE_SYNC) as ses:
                report = integrity.verify(
                    ses.conn, engine.channel_spec(code), capture_installed=ses.capture_installed
                )
            self.stdout.write(f"{code}: {report.status} {report.as_detail()}")

    def _detect_changes(self, channel, opts):
        self.stdout.write(f"identity changes: {dict(identity.detect_changes(channel)) or 'none'}")

    def _status(self, channel, opts):
        for source in Source.objects.filter(pk__in=self._channels(channel)):
            self.stdout.write(
                f"{source.pk}: enabled={source.enabled} state={source.state} capture={source.capture_mode} "
                f"cursor={source.cursor_xid} snapshot_completed={source.snapshot_completed_at} "
                f"capture={source.capture_status} failures={source.consecutive_failures} "
                f"paused_reason={source.paused_reason or '-'}"
            )
            for t in TableState.objects.filter(source=source):
                self.stdout.write(
                    f"  {t.source_table}: source={t.rows_source} mirror={t.rows_mirror} {t.reconcile_status}"
                )
