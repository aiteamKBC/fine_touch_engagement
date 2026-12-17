"""Migration graph guards (B038 2026-12-14; revised by B039 2026-12-15).

The historical-sales module was parked by B038 and restored by B039 into the central CRM
database. Offline: the loader reads migration files only.
"""

from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase

PARKED = Path(settings.BASE_DIR) / "parked"


class HistoricalSalesGraphTests(SimpleTestCase):
    def setUp(self):
        self.loader = MigrationLoader(None, ignore_no_migrations=True)

    def test_restored_app_is_installed(self):
        self.assertIn("apps.sales_history", settings.INSTALLED_APPS)
        self.assertTrue(apps.is_installed("apps.sales_history"))

    def test_historical_migrations_follow_the_crm_extension(self):
        nodes = set(self.loader.graph.nodes)
        self.assertIn(("crm", "0005_historical_import_operations"), nodes)
        self.assertIn(("sales_history", "0001_initial"), nodes)
        self.assertIn(("sales_history", "0002_register_layout_and_source_links"), nodes)
        parents = self.loader.graph.node_map[("sales_history", "0001_initial")].parents
        self.assertIn(("crm", "0005_historical_import_operations"), {p.key for p in parents})

    def test_parked_copy_stays_outside_the_application(self):
        # The pre-B039 copy is kept for reference only: not importable, not discoverable.
        self.assertTrue((PARKED / "historical_sales" / "README.md").is_file())
        self.assertFalse((PARKED / "__init__.py").exists())
        self.assertFalse((PARKED / "historical_sales" / "__init__.py").exists())

    def test_graph_has_a_single_leaf_per_app(self):
        conflicts = self.loader.detect_conflicts()
        self.assertEqual(conflicts, {})
