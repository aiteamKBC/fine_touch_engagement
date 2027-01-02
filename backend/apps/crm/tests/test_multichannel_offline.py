"""Central CRM contract 2.2.0 (crm.0006; B040 / T028): offline invariants. No database."""

import importlib
import re

from django.test import SimpleTestCase

from apps.crm import models as crm_models
from apps.crm import vocabulary as v

M6 = importlib.import_module("apps.crm.migrations.0006_multichannel_registry_and_catalogue")
M2 = importlib.import_module("apps.crm.migrations.0002_integrity_and_operations")


class RegistryTests(SimpleTestCase):
    def test_migration_seed_matches_vocabulary(self):
        self.assertEqual(M6.REGISTRY, v.SOURCE_REGISTRY)
        codes = {row[0] for row in v.SOURCE_REGISTRY}
        self.assertTrue(set(v.SOURCE_SYSTEMS) <= codes)  # every existing value stays valid
        self.assertEqual(
            [row[0] for row in v.SOURCE_REGISTRY if row[1] == v.KIND_SALES_CHANNEL],
            list(v.SALES_CHANNELS),
        )
        for code, kind, name_ar, name_en, _ in v.SOURCE_REGISTRY:
            self.assertRegex(code, v.CODE_PATTERN)
            self.assertIn(kind, v.SOURCE_KINDS)
            self.assertTrue(name_ar and name_en)

    def test_check_lists_replaced_by_foreign_keys(self):
        for model in (
            crm_models.Customer,
            crm_models.ContactPoint,
            crm_models.Address,
            crm_models.ExternalReference,
            crm_models.IdempotencyRecord,
        ):
            names = {c.name for c in model._meta.constraints}
            self.assertFalse({n for n in names if n.endswith("_source_valid")}, model.__name__)
        tables = [t for t, _ in M6.SOURCE_FK_TABLES]
        self.assertEqual(
            tables,
            ["customer", "contact_point", "address", "external_reference", "idempotency_record"],
        )
        for sql in M6.ADD_SOURCE_FKS:
            self.assertIn(
                "REFERENCES crm.source_system (code) ON UPDATE RESTRICT ON DELETE RESTRICT", sql
            )

    def test_operations_still_accept_only_their_callers(self):
        """The registry widens what may be stored, not what the SQL operations accept."""
        sql = "\n".join(M2.ALL_FUNCTIONS)
        self.assertIn("ARRAY['engagement_center', 'historical_import']", sql)


class StatusMapTests(SimpleTestCase):
    def test_seed_values_are_valid(self):
        seen = set()
        for source, domain, value, unified, confirmed, _note in M6.STATUS_MAP:
            with self.subTest(row=(source, domain, value)):
                self.assertIn(source, {row[0] for row in M6.REGISTRY})
                self.assertIn(domain, v.STATUS_DOMAINS)
                self.assertRegex(value, r"^[a-z0-9][a-z0-9_ -]{0,59}$")
                allowed = (
                    v.UNIFIED_ORDER_STATUSES if domain == "order" else v.UNIFIED_PAYMENT_STATUSES
                )
                self.assertIn(unified, allowed)
                if domain == "payment":
                    self.assertIsNone(confirmed)
                self.assertNotIn((source, domain, value), seen)
                seen.add((source, domain, value))

    def test_confirmed_sale_only_where_unambiguous(self):
        """D12: only completed sales count; open channel statuses are left to the owner (NULL)."""
        for _source, domain, _value, unified, confirmed, _note in M6.STATUS_MAP:
            if domain != "order":
                continue
            if unified == "open":
                self.assertIsNone(confirmed)
            if unified in ("cancelled", "returned"):
                self.assertIs(confirmed, False)
            if confirmed:
                self.assertEqual(unified, "completed")


class MigrationSafetyTests(SimpleTestCase):
    def _forward(self) -> str:
        return "\n".join(M6.Migration.operations[-1].sql)

    def test_no_grants_roles_or_data_removal(self):
        forward = self._forward().upper()
        for token in (
            "GRANT ",
            "CREATE ROLE",
            "ALTER ROLE",
            "TRUNCATE",
            "DELETE FROM",
            "DROP ",
            "UPDATE CRM.",
        ):
            self.assertNotIn(token, forward)

    def test_public_execute_revoked_last(self):
        self.assertEqual(M6.Migration.operations[-1].sql[-1], M2.REVOKE_PUBLIC)

    def test_new_functions_pin_search_path_and_are_not_definer(self):
        for sql in M6.TRIGGER_FUNCTIONS:
            self.assertIn("SET search_path = pg_catalog, pg_temp", sql)
            self.assertNotIn("SECURITY DEFINER", sql)

    def test_business_tables_cannot_be_deleted(self):
        triggers = "\n".join(M6.TRIGGERS)
        for table in (
            "source_system",
            "identity_review",
            "master_product",
            "channel_product_link",
            "confirmed_test_record",
        ):
            self.assertIn(
                f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON crm.{table}", triggers
            )

    def test_staff_attribution_is_opaque(self):
        """The shared schema never references Engagement Center tables (T022)."""
        for model in (
            crm_models.IdentityReview,
            crm_models.ChannelProductLink,
            crm_models.MasterProduct,
            crm_models.ConfirmedTestRecord,
        ):
            for field in model._meta.concrete_fields:
                if field.is_relation:
                    self.assertEqual(field.related_model._meta.app_label, "crm")
            self.assertTrue(
                any(re.search(r"_reference$", f.name) for f in model._meta.concrete_fields)
            )


M10 = importlib.import_module("apps.crm.migrations.0010_customer_merge_and_purchase_evidence")
M12 = importlib.import_module("apps.crm.migrations.0012_platform_display_names")


class PlatformDisplayNameMigrationTests(SimpleTestCase):
    """crm.0012 (owner decision 2027-01-01): Arabic labels of three platforms become English."""

    def test_renames_only_the_three_platform_labels_from_their_seeded_values(self):
        seeded = {code: name_ar for code, _kind, name_ar, _en, _sort in M10.PLATFORMS}
        self.assertEqual([code for code, *_ in M12.RENAMES], ["whatsapp", "facebook", "instagram"])
        for code, old, _new in M12.RENAMES:
            self.assertEqual(seeded[code], old)
        current = {
            code: (name_ar, name_en) for code, _k, name_ar, name_en, _s in v.COMMUNICATION_PLATFORMS
        }
        for code, _old, new in M12.RENAMES:
            self.assertEqual(current[code], (new, new))

    def test_update_touches_only_the_arabic_label_of_an_unchanged_row(self):
        sql = M12.UPDATE
        self.assertTrue(sql.startswith("UPDATE crm.source_system SET name_ar = %s WHERE"))
        self.assertIn("code = %s AND kind = 'communication' AND name_ar = %s", sql)
        for token in ("DELETE", "DROP", "INSERT", "name_en", "is_active", "sort_order"):
            self.assertNotIn(token, sql)

    def test_migration_is_reversible(self):
        (operation,) = M12.Migration.operations
        self.assertTrue(operation.reversible)
        self.assertEqual(M12.Migration.dependencies, [("crm", "0011_shopify_channel")])
