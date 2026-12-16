"""Channel mirrors (B040 / T028): offline invariants of the mirror schemas. No database."""

import importlib

from django.apps import apps as django_apps
from django.db import models
from django.test import SimpleTestCase

from apps.channel_mirror import spec as s
from apps.channel_mirror.models import MIRROR_MODELS

M3 = importlib.import_module("apps.channel_mirror.migrations.0001_kent_fine_touch")
M4 = importlib.import_module("apps.channel_mirror.migrations.0002_kent_wnl")


class MirrorSpecTests(SimpleTestCase):
    def test_channels_and_table_counts(self):
        self.assertEqual([ch.code for ch in s.CHANNELS], ["kent_wnl", "kent_fine_touch"])
        self.assertEqual(len(s.KENT_WNL.tables), 17)
        self.assertEqual(len(s.KENT_FINE_TOUCH.tables), 10)
        self.assertEqual(len(MIRROR_MODELS), 27)

    def test_secrets_and_staff_notes_are_never_mirrored(self):
        for channel in s.CHANNELS:
            for table in channel.tables:
                names = {c.name for c in table.columns} | {c.source_name for c in table.columns}
                with self.subTest(table=f"{channel.code}.{table.name}"):
                    self.assertFalse(names & s.FORBIDDEN_COLUMNS)
                    self.assertFalse(names & set(table.excluded))

    def test_known_sensitive_source_columns_are_listed_as_excluded(self):
        self.assertIn("password", s.table("kent_fine_touch", "customer").excluded)
        self.assertIn("google_sub", s.table("kent_fine_touch", "customer").excluded)
        self.assertIn("access_key", s.table("kent_fine_touch", "order").excluded)
        self.assertIn("checkout_url", s.table("kent_wnl", "payment_attempt").excluded)
        self.assertIn("internal_notes", s.table("kent_wnl", "order").excluded)

    def test_column_names_are_unique_per_table(self):
        for channel in s.CHANNELS:
            for table in channel.tables:
                names = [c.name for c in table.columns]
                self.assertEqual(len(names), len(set(names)), table.name)
                self.assertNotIn("id", names)


class MirrorModelTests(SimpleTestCase):
    def test_every_mirror_table_is_in_its_channel_schema(self):
        models_ = list(django_apps.get_app_config("channel_mirror").get_models())
        self.assertEqual(len(models_), 27)
        for (code, name), model in MIRROR_MODELS.items():
            schema = {"kent_wnl": "src_kent_wnl", "kent_fine_touch": "src_kent_fine_touch"}[code]
            self.assertEqual(model._meta.db_table, f'{schema}"."{name}')
            self.assertEqual(model._meta.default_permissions, ())

    def test_no_relations_and_business_columns_nullable(self):
        """Rows arrive in any order and the source owns its integrity: no FKs, nothing required."""
        for model in MIRROR_MODELS.values():
            for field in model._meta.concrete_fields:
                with self.subTest(field=f"{model.__name__}.{field.name}"):
                    self.assertFalse(field.is_relation)
                    if field.primary_key or field.name.startswith("sync_"):
                        continue
                    self.assertTrue(field.null)

    def test_sync_metadata_on_every_table(self):
        for model in MIRROR_MODELS.values():
            names = {f.name for f in model._meta.concrete_fields}
            self.assertTrue(set(s.SYNC_COLUMNS) <= names, model.__name__)
            self.assertFalse(model._meta.get_field("sync_row_hash").null)
            self.assertTrue(model._meta.get_field("sync_deleted_at").null)

    def test_primary_key_mirrors_the_source_key(self):
        self.assertIsInstance(
            MIRROR_MODELS[("kent_fine_touch", "order")]._meta.pk, models.UUIDField
        )
        self.assertIsInstance(
            MIRROR_MODELS[("kent_fine_touch", "product")]._meta.pk, models.CharField
        )
        self.assertIsInstance(MIRROR_MODELS[("kent_wnl", "order")]._meta.pk, models.BigIntegerField)


class MirrorMigrationTests(SimpleTestCase):
    def _tables(self, migration):
        return [
            op.options["db_table"]
            for op in migration.Migration.operations
            if hasattr(op, "options") and "db_table" in op.options
        ]

    def test_one_migration_per_channel_schema(self):
        kft, wnl = self._tables(M3), self._tables(M4)
        self.assertEqual(len(kft), 10)
        self.assertEqual(len(wnl), 17)
        self.assertTrue(all(t.startswith('src_kent_fine_touch"."') for t in kft))
        self.assertTrue(all(t.startswith('src_kent_wnl"."') for t in wnl))

    def test_schema_created_first_without_public_access_and_dropped_restrict(self):
        for migration, schema in ((M3, "src_kent_fine_touch"), (M4, "src_kent_wnl")):
            run_sql = migration.Migration.operations[0]
            self.assertEqual(
                run_sql.sql[:2],
                [f"CREATE SCHEMA {schema}", f"REVOKE ALL ON SCHEMA {schema} FROM PUBLIC"],
            )
            self.assertEqual(run_sql.reverse_sql, [f"DROP SCHEMA {schema} RESTRICT"])
            text = " ".join(run_sql.sql).upper()
            self.assertNotIn("GRANT ", text)
