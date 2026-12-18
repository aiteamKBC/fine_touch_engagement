"""Synchronisation state (B040 / T028 rev. 2026-12-15): offline invariants. No database."""

import importlib

from django.apps import apps as django_apps
from django.test import SimpleTestCase

from apps.channel_sync import vocabulary as v
from apps.channel_sync.models import InboundEvent, OutboundCommand, Source

M2 = importlib.import_module("apps.channel_sync.migrations.0001_initial")


def _constraint(model, name):
    return next(c for c in model._meta.constraints if c.name == name)


class SyncModelTests(SimpleTestCase):
    def test_every_table_is_in_schema_sync(self):
        models_ = list(django_apps.get_app_config("channel_sync").get_models())
        self.assertEqual(len(models_), 9)  # + discrepancy, value history, identity baseline
        for model in models_:
            self.assertTrue(model._meta.db_table.startswith('sync"."'), model.__name__)
            self.assertEqual(model._meta.default_permissions, ())

    def test_trigger_outbox_is_the_default_capture_mode(self):
        """D4 (2026-12-15): database triggers with a durable change log are primary."""
        self.assertEqual(v.CAPTURE_TRIGGER_OUTBOX, "trigger_outbox")
        self.assertEqual(
            Source._meta.get_field("capture_mode").db_default, v.CAPTURE_TRIGGER_OUTBOX
        )
        self.assertFalse(Source._meta.get_field("enabled").db_default)
        self.assertEqual(Source._meta.get_field("state").db_default, v.STATE_NOT_INSTALLED)

    def test_inbound_events_are_idempotent_per_channel_event(self):
        # Y-04: the transaction id is part of the identity (event ids restart after a reinstall).
        unique = _constraint(InboundEvent, "sync_event_unique_xid")
        self.assertEqual(tuple(unique.fields), ("source", "source_event_id", "source_xid"))

    def test_live_state_requires_a_snapshot_horizon(self):
        condition = str(_constraint(Source, "sync_source_live_has_cursor").condition)
        self.assertIn("cursor_xid__isnull", condition)
        self.assertIn("snapshot_completed_at__isnull", condition)

    def test_outbound_command_is_keyed_by_uuid_and_has_no_personal_columns(self):
        self.assertEqual(OutboundCommand._meta.pk.get_internal_type(), "UUIDField")
        names = {f.name for f in OutboundCommand._meta.concrete_fields}
        self.assertFalse(names & {"phone", "email", "name", "full_name", "password"})


class SyncMigrationTests(SimpleTestCase):
    def test_schema_first_and_restrict_on_reverse(self):
        run_sql = M2.Migration.operations[0]
        self.assertEqual(
            run_sql.sql[:2], ["CREATE SCHEMA sync", "REVOKE ALL ON SCHEMA sync FROM PUBLIC"]
        )
        self.assertEqual(run_sql.reverse_sql, ["DROP SCHEMA sync RESTRICT"])

    def test_channels_seeded_disabled_and_nothing_granted(self):
        tail = M2.Migration.operations[-1]
        forward = "\n".join(tail.sql)
        self.assertIn(
            "('kent_wnl', 'src_kent_wnl'), ('kent_fine_touch', 'src_kent_fine_touch')", forward
        )
        self.assertNotIn("enabled", forward.split("INSERT INTO sync.source", 1)[1])
        self.assertIn("outbound_command_no_delete", forward)
        self.assertIn("conflict_no_delete", forward)
        self.assertIn("SET search_path = pg_catalog, pg_temp", forward)
        for token in ("GRANT ", "CREATE ROLE", "ALTER ROLE", "TRUNCATE"):
            self.assertNotIn(token, forward.upper())


class ChangeCaptureSqlTests(SimpleTestCase):
    """The PROPOSED channel-side installation SQL (not applied) stays generated from the spec."""

    def test_committed_files_match_the_generator(self):
        from pathlib import Path

        from apps.channel_sync.capture_sql import install_sql

        folder = (
            Path(__file__).resolve().parents[4] / "Engineering/integration/channel-change-capture"
        )
        for code, name in (
            ("kent_wnl", "kent-wnl.sql"),
            ("kent_fine_touch", "kent-fine-touch.sql"),
        ):
            with self.subTest(channel=code):
                text = (folder / name).read_text(encoding="utf-8")
                self.assertEqual(text, install_sql(code))

    def test_triggers_are_local_and_cover_every_mirrored_table(self):
        from apps.channel_mirror import spec as s
        from apps.channel_sync.capture_sql import install_sql

        for channel in s.CHANNELS:
            sql = install_sql(channel.code)
            self.assertIn("Status: PROPOSED, NOT APPLIED", sql)
            for table in channel.tables:
                self.assertIn(f"AFTER INSERT OR UPDATE OR DELETE ON public.{table.source}\n", sql)
                self.assertIn(f"AFTER TRUNCATE ON public.{table.source}\n", sql)
            lowered = sql.lower()
            for token in ("dblink", "postgres_fdw", "http", "copy ", "password '"):
                self.assertNotIn(token, lowered)
            self.assertIn("default_transaction_read_only = on", sql)

    def test_reader_grants_are_the_allow_list(self):
        from apps.channel_mirror import spec as s
        from apps.channel_sync.capture_sql import install_sql

        for channel in s.CHANNELS:
            grants = [
                x for x in install_sql(channel.code).splitlines() if x.startswith("GRANT SELECT (")
            ]
            self.assertEqual(len(grants), len(channel.tables))
            for line in grants:
                for column in s.FORBIDDEN_COLUMNS:
                    self.assertNotIn(f'"{column}"', line)
