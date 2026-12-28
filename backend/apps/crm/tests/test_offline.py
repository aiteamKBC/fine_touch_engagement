"""Shared CRM (B035 / T022): offline regression tests. No database is touched.

Covers contact normalisation (with the parity vectors published in the integration package),
model and migration invariants (schema isolation, constraints, SECURITY DEFINER hygiene, no
grants or destructive statements), consistency between the proposed e-commerce role SQL and
the operations that exist, and the service layer's error translation.
The behaviour of the SQL operations themselves needs a database: see test_crm_db.py (tag
`cloud`, BLOCKED without an isolated test database).
"""

import importlib
import re
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.apps import apps as django_apps
from django.db import DatabaseError
from django.test import SimpleTestCase

from apps.core.errors import Conflict, DomainError, Forbidden, NotFound
from apps.crm import selectors, services
from apps.crm import vocabulary as v
from apps.crm.normalization import (
    ARABIC_DIGITS,
    E164_PATTERN,
    EMAIL_PATTERN,
    InvalidEmail,
    InvalidPhone,
    normalize_email,
    normalize_phone,
)

M1 = importlib.import_module("apps.crm.migrations.0001_initial")
M2 = importlib.import_module("apps.crm.migrations.0002_integrity_and_operations")
M4 = importlib.import_module("apps.crm.migrations.0004_guest_checkout_and_lifecycle_operations")
REPO = Path(__file__).resolve().parents[4]
ROLE_SQL = (REPO / "Engineering/integration/shared-crm/proposed-ecommerce-role.sql").read_text(
    encoding="utf-8"
)

# Parity vectors: identical expectations for crm.normalize_phone / crm.normalize_email.
PHONE_VALID = [
    ("+201000000000", "+201000000000"),
    ("+20 100 000 0000", "+201000000000"),
    ("00201000000000", "+201000000000"),
    ("+20-100-000-0000", "+201000000000"),
    ("(+20) 100.000.0000", "+201000000000"),
    ("+٢٠١٠٠٠٠٠٠٠٠٠", "+201000000000"),
    ("۰۰۹۶۶۵۰۰۰۰۰۰۰۰", "+966500000000"),
    ("  +44 20 0000 0000  ", "+442000000000"),
]
PHONE_INVALID = ["", None, "01000000000", "+0100000000", "+20", "+2010000000000000", "+20abc0000"]
EMAIL_VALID = [
    ("Customer@Example.com", "customer@example.com"),
    ("  first.last+tag@example.co ", "first.last+tag@example.co"),
]
EMAIL_INVALID = [
    "",
    None,
    "no-at-sign",
    "two@@example.com",
    "a@b",
    "a b@example.com",
    "é@example.com",
]


def _sql_text() -> str:
    return "\n".join([*M2.ALL_FUNCTIONS, *M2.TRIGGERS, M2.REVOKE_PUBLIC])


def _function_name(sql: str) -> str:
    return re.search(r"CREATE (?:OR REPLACE )?FUNCTION (crm\.[a-z_]+)\(", sql).group(1)


def _signature(sql: str) -> str:
    """`crm.name(type, type…)` with IN argument types only, as GRANT/REVOKE spell it."""
    name = _function_name(sql)
    start = sql.index(name + "(") + len(name) + 1
    depth, end = 1, start
    while depth:
        depth += {"(": 1, ")": -1}.get(sql[end], 0)
        end += 1
    args = sql[start : end - 1].strip()
    types = []
    for part in [p.strip() for p in args.split(",") if p.strip()]:
        if part.startswith("OUT "):
            continue
        types.append(part.split()[1].lower())
    return f"{name}({', '.join(types)})"


class NormalizationTests(SimpleTestCase):
    def test_valid_phones(self):
        for raw, expected in PHONE_VALID:
            with self.subTest(raw=raw):
                self.assertEqual(normalize_phone(raw), expected)

    def test_invalid_phones(self):
        for raw in PHONE_INVALID:
            with self.subTest(raw=raw), self.assertRaises(InvalidPhone):
                normalize_phone(raw)

    def test_valid_emails(self):
        for raw, expected in EMAIL_VALID:
            with self.subTest(raw=raw):
                self.assertEqual(normalize_email(raw), expected)

    def test_invalid_emails(self):
        for raw in EMAIL_INVALID:
            with self.subTest(raw=raw), self.assertRaises(InvalidEmail):
                normalize_email(raw)

    def test_too_long_email(self):
        with self.assertRaises(InvalidEmail):
            normalize_email("a" * 250 + "@example.com")

    def test_sql_uses_the_same_rules(self):
        phone_sql = next(s for s in M2.NORMALISATION if "crm.normalize_phone" in s)
        self.assertIn(ARABIC_DIGITS, phone_sql)
        self.assertIn("'^\\+[1-9][0-9]{6,14}$'", phone_sql)
        self.assertIn("left(v, 2) = '00'", phone_sql)
        email_sql = next(s for s in M2.NORMALISATION if "crm.normalize_email" in s)
        self.assertIn("octet_length(v) <> char_length(v)", email_sql)  # ASCII only
        self.assertIn("> 254", email_sql)
        self.assertEqual(E164_PATTERN, r"^\+[1-9][0-9]{6,14}$")
        self.assertEqual(EMAIL_PATTERN, r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


class SchemaIsolationTests(SimpleTestCase):
    def test_every_crm_table_is_in_schema_crm(self):
        models = list(django_apps.get_app_config("crm").get_models())
        # 7 (contract 2.1.0) + 6 (crm.0006, B040/T028) + customer_merge (crm.0010, B042)
        self.assertEqual(len(models), 15)
        for model in models:
            with self.subTest(model=model.__name__):
                self.assertTrue(model._meta.db_table.startswith('crm"."'))
                self.assertEqual(model._meta.default_permissions, ())

    def test_no_other_app_uses_schema_crm(self):
        for model in django_apps.get_models():
            if model._meta.app_label != "crm":
                self.assertNotIn('crm"."', model._meta.db_table)

    def test_crm_relations_stay_inside_crm(self):
        """The shared schema never references Engagement Center tables (accounts, calls…)."""
        for model in django_apps.get_app_config("crm").get_models():
            for field in model._meta.get_fields():
                if field.is_relation and field.concrete:
                    with self.subTest(field=f"{model.__name__}.{field.name}"):
                        self.assertEqual(field.related_model._meta.app_label, "crm")

    def test_integrity_constraints_exist(self):
        names = {
            c.name
            for model in django_apps.get_app_config("crm").get_models()
            for c in model._meta.constraints
        }
        for required in (
            "crm_contact_unique_active",
            "crm_contact_one_primary",
            "crm_contact_value_format",
            "crm_contact_verification_pair",
            "crm_address_one_default",
            "crm_extref_unique_active",
            "crm_idem_key_unique",
            "crm_customer_name_required",
            "crm_customer_merge_consistent",
            "crm_contact_phone_unique",
            "crm_customer_lifecycle_valid",
            "crm_lifecycle_changes_stage",
        ):
            self.assertIn(required, names)

    def test_active_phone_number_is_globally_unique(self):
        """B036: an active normalised phone number belongs to exactly one customer."""
        from apps.crm.models import ContactPoint

        constraint = next(
            c for c in ContactPoint._meta.constraints if c.name == "crm_contact_phone_unique"
        )
        self.assertEqual(tuple(constraint.fields), ("value",))
        self.assertEqual(
            sorted(constraint.condition.children), [("kind", v.PHONE), ("status", v.ACTIVE)]
        )

    def test_email_may_still_be_shared(self):
        from apps.crm.models import ContactPoint

        for constraint in ContactPoint._meta.constraints:
            condition = str(getattr(constraint, "condition", ""))
            if tuple(getattr(constraint, "fields", ())) == ("value",):
                self.assertIn(v.PHONE, condition)

    def test_lifecycle_stage_is_separate_from_record_state(self):
        from apps.crm.models import Customer

        self.assertEqual(v.LIFECYCLE_STAGES, ("lead", "prospect", "customer", "repeat_customer"))
        self.assertFalse(set(v.LIFECYCLE_STAGES) & set(v.CUSTOMER_STATUSES))
        field = Customer._meta.get_field("lifecycle_stage")
        self.assertEqual(field.db_default, v.STAGE_LEAD)
        self.assertEqual(v.PURCHASE_STAGES, (v.STAGE_CUSTOMER, v.STAGE_REPEAT_CUSTOMER))
        self.assertFalse(set(v.STAFF_SETTABLE_STAGES) & set(v.PURCHASE_STAGES))


class MigrationSafetyTests(SimpleTestCase):
    def test_initial_migration_creates_schema_without_grants(self):
        run_sql = M1.Migration.operations[0]
        self.assertEqual(
            run_sql.sql[:2], ["CREATE SCHEMA crm", "REVOKE ALL ON SCHEMA crm FROM PUBLIC"]
        )
        self.assertEqual(run_sql.reverse_sql, ["DROP SCHEMA crm RESTRICT"])
        for operation in M1.Migration.operations[1:]:
            table = getattr(operation, "options", {}).get("db_table")
            if table is not None:
                self.assertTrue(table.startswith('crm"."'))

    def test_no_grants_roles_or_destructive_statements(self):
        forward = _sql_text().upper()
        for token in (
            "GRANT ",
            "CREATE ROLE",
            "ALTER ROLE",
            "DROP ",
            "TRUNCATE",
            "DELETE FROM",
            "ALTER DEFAULT PRIVILEGES",
            "CREATE OR REPLACE",
            "PUBLIC.",
            "ACCOUNTS_",
            "CALLS_CALL",
            "AUDIT_AUDITEVENT",
            "DJANGO_",
            "PRESENCE_",
            "AUTH_",
        ):
            with self.subTest(token=token):
                self.assertNotIn(token, forward)

    def test_all_data_access_is_schema_qualified_to_crm(self):
        pattern = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE)\s+([A-Za-z_\"][\w.\"]*)", re.I)
        for sql in M2.ALL_FUNCTIONS:
            body = re.sub(r"DISTINCT FROM", "", sql.split("$$", 1)[1], flags=re.I)
            for target in pattern.findall(body):
                lowered = target.lower()
                if lowered in {"v_owner", "v_customer", "v_id", "v_fields", "o_record_id"}:
                    continue  # SELECT … INTO <variable>
                if lowered.startswith(("v_", "r", "jsonb_object_keys")) and "." not in lowered:
                    continue
                with self.subTest(function=_function_name(sql), target=target):
                    self.assertTrue(lowered.startswith(("crm.", "pg_catalog.")), target)

    def test_every_function_pins_search_path_with_pg_temp_last(self):
        for sql in M2.ALL_FUNCTIONS:
            with self.subTest(function=_function_name(sql)):
                self.assertIn("SET search_path = pg_catalog, pg_temp", sql)
                self.assertTrue(_function_name(sql).startswith("crm."))

    def test_only_operations_are_security_definer(self):
        for sql in M2.OPERATIONS:
            self.assertIn("SECURITY DEFINER", sql, _function_name(sql))
        for sql in M2.HELPERS + M2.NORMALISATION + M2.TRIGGER_FUNCTIONS:
            self.assertNotIn("SECURITY DEFINER", sql, _function_name(sql))
        self.assertEqual(len(M2.OPERATIONS), 17)

    def test_public_execute_is_revoked_after_all_functions(self):
        sql = M2.Migration.operations[0].sql
        self.assertEqual(sql[-1], M2.REVOKE_PUBLIC)
        self.assertIn("REVOKE ALL ON FUNCTION %s FROM PUBLIC", M2.REVOKE_PUBLIC)
        self.assertIn("pronamespace = 'crm'::regnamespace", M2.REVOKE_PUBLIC)

    def test_dynamic_sql_only_in_privilege_blocks(self):
        for sql in M2.ALL_FUNCTIONS:
            self.assertNotIn("EXECUTE format", sql, _function_name(sql))
            self.assertNotIn("EXECUTE '", sql, _function_name(sql))

    def test_tables_are_protected_by_triggers(self):
        joined = "\n".join(M2.TRIGGERS)
        for table in ("customer", "contact_point", "address", "external_reference"):
            for suffix in ("touch", "audit", "no_delete"):
                self.assertIn(f"CREATE TRIGGER {table}_{suffix} ", joined)
        self.assertIn("customer_event_append_only BEFORE UPDATE OR DELETE", joined)

    def test_vocabularies_match_sql(self):
        sql = _sql_text()
        methods = ", ".join(f"'{m}'" for m in v.VERIFICATION_METHODS)
        self.assertIn(f"ARRAY[{methods}]", sql)
        labels = ", ".join(f"'{label}'" for label in v.CONTACT_LABELS)
        self.assertIn(f"ARRAY[{labels}]", sql)
        self.assertIn("ARRAY['individual', 'business']", sql)
        self.assertIn("ARRAY['', 'ar', 'en']", sql)
        self.assertIn("ARRAY['phone', 'email']", sql)
        self.assertIn("{1,29}", sql)  # CODE_PATTERN
        self.assertEqual(v.CODE_PATTERN, r"^[a-z][a-z0-9_]{1,29}$")
        self.assertIn("{8,100}", sql)  # IDEMPOTENCY_KEY_PATTERN
        for state in (
            v.SQLSTATE_VALIDATION,
            v.SQLSTATE_IDEMPOTENCY_CONFLICT,
            v.SQLSTATE_NOT_FOUND,
            v.SQLSTATE_VERSION_CONFLICT,
            v.SQLSTATE_INVALID_STATE,
            v.SQLSTATE_REFERENCE_CONFLICT,
            v.SQLSTATE_NOT_PERMITTED,
        ):
            self.assertIn(f"'{state}'", sql)
        self.assertIn(f"LIMIT {v.MATCH_LIMIT}", sql)

    def test_no_automatic_merge_on_contact_match(self):
        register = next(s for s in M2.OPERATIONS if "crm.register_customer(" in s)
        # Registration may reuse a customer only through an already-linked external identity
        # or the caller's own idempotency key, never through a phone or e-mail match.
        self.assertNotIn("crm.contact_point c\n   WHERE c.kind", register)
        self.assertNotIn("match_customers_by_contact", register)


class ProposedRoleTests(SimpleTestCase):
    """The proposed e-commerce role SQL (not applied) stays consistent and least-privilege."""

    def _grants(self) -> list[str]:
        block = re.search(r"GRANT EXECUTE ON FUNCTION(.*?)TO crm_ecommerce;", ROLE_SQL, re.S)
        return [
            re.sub(r"\s+", " ", line.strip().rstrip(","))
            for line in block.group(1).splitlines()
            if line.strip()
        ]

    def test_granted_signatures_exist(self):
        existing = {_signature(sql) for sql in M2.OPERATIONS + M2.NORMALISATION + M4.OPERATIONS}
        for granted in self._grants():
            with self.subTest(granted=granted):
                self.assertIn(granted, existing)

    def test_website_gets_guest_checkout_only(self):
        """B036 §11: resolution by phone, nothing that reads or changes private CRM data."""
        self.assertEqual(
            self._grants(),
            [
                "crm.contract_version()",
                "crm.normalize_phone(text)",
                "crm.resolve_customer_by_phone(text, text, text, text, text, text, text)",
            ],
        )
        granted = " ".join(self._grants())
        for name in (
            "get_customer",
            "match_customers_by_contact",
            "register_customer",
            "update_customer",
            "add_contact_point",
            "add_address",
            "link_external_reference",
            "advance_lifecycle_stage",
            "archive_customer",
            "crm._",
            "crm.tg_",
        ):
            self.assertNotIn(name, granted)

    def test_no_table_privileges_or_dangerous_attributes(self):
        active = "\n".join(
            line for line in ROLE_SQL.splitlines() if not line.lstrip().startswith("--")
        ).upper()
        self.assertNotRegex(active, r"GRANT\s+(SELECT|INSERT|UPDATE|DELETE|TRUNCATE|ALL)\b")
        self.assertNotRegex(active, r"ON\s+(ALL\s+)?TABLES?\b")
        self.assertNotRegex(active, r"GRANT\s+CREATE\b")
        self.assertNotRegex(
            active, r"\b(?<!NO)(SUPERUSER|CREATEROLE|CREATEDB|BYPASSRLS|REPLICATION)\b"
        )
        self.assertNotRegex(active, r"PASSWORD\s+'")
        self.assertIn("PASSWORD NULL", active)
        self.assertIn("SET FALSE", active)
        self.assertNotIn("REVOKE TEMPORARY", active)  # Part C stays commented (separate approval)

    def test_role_name_matches_caller_detection(self):
        caller = next(s for s in M2.HELPERS if "crm._caller_system()" in s)
        self.assertIn("'crm_ecommerce'", caller)
        self.assertIn("CREATE ROLE crm_ecommerce NOLOGIN", ROLE_SQL)


def _body(sql: str) -> str:
    return sql.split("$$", 1)[1]


class GuestCheckoutMigrationTests(SimpleTestCase):
    """Migration crm.0004 (B036 / T023): guest checkout, phone ownership and the lifecycle."""

    def resolve_sql(self) -> str:
        return next(s for s in M4.OPERATIONS if "crm.resolve_customer_by_phone(" in s)

    def test_no_grants_roles_or_destructive_statements_forward(self):
        forward = "\n".join([*M4.ALL_FUNCTIONS, *M4.TRIGGERS]).upper()
        forward = forward.replace("BEFORE UPDATE OR DELETE ON CRM.LIFECYCLE_TRANSITION", "")
        for token in (
            "GRANT ",
            "CREATE ROLE",
            "ALTER ROLE",
            "DROP ",
            "TRUNCATE",
            "DELETE FROM",
            "ALTER TABLE",
            "PUBLIC.",
            "ACCOUNTS_",
            "CALLS_",
            "LEADS_",
            "DJANGO_",
            "AUTH_",
        ):
            with self.subTest(token=token):
                self.assertNotIn(token, forward)

    def test_only_existing_functions_are_replaced(self):
        for sql in M4.NEW_FUNCTIONS:
            self.assertTrue(sql.lstrip().startswith("CREATE FUNCTION"), _function_name(sql))
        replaced = [_function_name(sql) for sql in M4.REPLACED_FUNCTIONS]
        self.assertEqual(replaced, ["crm._add_contact", "crm.get_customer", "crm.contract_version"])
        originals = {_function_name(s): _signature(s) for s in M2.ALL_FUNCTIONS}
        for sql in M4.REPLACED_FUNCTIONS:  # same signature: CREATE OR REPLACE keeps privileges
            self.assertEqual(_signature(sql), originals[_function_name(sql)])

    def test_reverse_restores_previous_definitions(self):
        reverse = M4.Migration.operations[0].reverse_sql
        for marker in ("crm._add_contact(", "crm.get_customer(", "crm.contract_version("):
            original = next(s for s in M2.ALL_FUNCTIONS if marker in s)
            self.assertIn(
                original.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1), reverse
            )
        self.assertEqual(reverse[-1], M2.REVOKE_PUBLIC)
        self.assertEqual(len(M4.DROP_NEW_FUNCTIONS), len(M4.NEW_FUNCTIONS))

    def test_hygiene_of_every_function(self):
        for sql in M4.ALL_FUNCTIONS:
            name = _function_name(sql)
            with self.subTest(function=name):
                self.assertIn("SET search_path = pg_catalog, pg_temp", sql)
                self.assertNotIn("EXECUTE format", sql)
                self.assertEqual(
                    "SECURITY DEFINER" in sql, sql in M4.OPERATIONS + [M4.GET_CUSTOMER]
                )
        self.assertEqual(M4.Migration.operations[0].sql[-1], M2.REVOKE_PUBLIC)

    def test_all_data_access_is_schema_qualified_to_crm(self):
        pattern = re.compile(r"\b(?:FROM|JOIN|INTO|UPDATE)\s+([A-Za-z_\"][\w.\"]*)", re.I)
        for sql in M4.ALL_FUNCTIONS:
            body = re.sub(r"'[^']*'", "''", _body(sql))  # ignore words inside string literals
            body = re.sub(r"DISTINCT FROM", "", body, flags=re.I)
            for target in pattern.findall(body):
                lowered = target.lower()
                if lowered.startswith(("v_", "r", "jsonb_object_keys")) and "." not in lowered:
                    continue  # SELECT … INTO <variable>
                with self.subTest(function=_function_name(sql), target=target):
                    self.assertTrue(lowered.startswith(("crm.", "pg_catalog.")), target)

    def test_resolution_never_changes_an_existing_customer(self):
        body = _body(self.resolve_sql())
        self.assertNotIn("UPDATE crm.", body)
        self.assertNotIn("crm._address_fields", body)
        self.assertIn("INSERT INTO crm.customer", body)
        # The only new contact is the unverified phone of a newly created customer.
        self.assertIn(
            "crm._add_contact(v_customer, 'phone', v_phone, '', true, '', v_source)", body
        )

    def test_resolution_returns_identity_only(self):
        sql = self.resolve_sql()
        self.assertIn("RETURNS TABLE (customer_id uuid, created boolean)", sql)
        self.assertNotIn("jsonb_build_object('id'", sql)

    def test_resolution_is_serialised_per_number(self):
        body = _body(self.resolve_sql())
        lock = body.index("PERFORM crm._lock_phone(v_phone)")
        self.assertLess(lock, body.index("FROM crm.contact_point c"))
        self.assertLess(lock, body.index("INSERT INTO crm.customer"))
        self.assertIn("hashtextextended('crm.phone:' || p_phone, 0)", M4.HELPERS[0])

    def test_name_required_only_to_create(self):
        body = _body(self.resolve_sql())
        self.assertLess(
            body.index("RETURN QUERY SELECT v_customer, false"),
            body.index("'required', 'full_name'"),
        )

    def test_add_contact_refuses_numbers_of_other_customers(self):
        body = _body(M4.ADD_CONTACT)
        self.assertIn("PERFORM crm._lock_phone(p_value)", body)
        self.assertIn("'phone_belongs_to_another_customer'", body)
        # The owner is never disclosed to the website.
        self.assertIn("CASE WHEN p_source = 'ecommerce' THEN '' ELSE v_owner::text END", body)

    def test_profile_read_is_engagement_center_only(self):
        self.assertIn("PERFORM crm._require_engagement_center()", M4.GET_CUSTOMER)
        self.assertIn("'lifecycle_stage', r.lifecycle_stage", M4.GET_CUSTOMER)

    def test_lifecycle_rules(self):
        advance = next(s for s in M4.OPERATIONS if "crm.advance_lifecycle_stage(" in s)
        self.assertIn("PERFORM crm._require_engagement_center()", advance)
        self.assertIn("'order_confirmation_required'", advance)
        self.assertIn("<= crm._stage_rank(r.lifecycle_stage)", advance)  # never a downgrade
        guard = next(s for s in M4.TRIGGER_FUNCTIONS if "tg_lifecycle_guard" in s)
        self.assertIn("'lifecycle_downgrade_not_allowed'", guard)
        self.assertIn("crm.lifecycle_evidence", guard)
        stages = ", ".join(f"'{s}'" for s in v.LIFECYCLE_STAGES)
        self.assertEqual(M4._STAGES, f"ARRAY[{stages}]")
        triggers = "\n".join(M4.TRIGGERS)
        self.assertIn("customer_lifecycle_guard BEFORE INSERT OR UPDATE ON crm.customer", triggers)
        self.assertIn("lifecycle_transition_append_only BEFORE UPDATE OR DELETE", triggers)

    def test_contract_version_matches(self):
        # crm.0004 introduced 2.0.0; crm.0005 (historical import, B039) 2.1.0; crm.0006
        # (multi-channel registry and catalogue, B040/T028) 2.2.0; crm.0007 (channel provenance)
        # 2.3.0; crm.0008 (website purchase stages) 2.4.0, the deployed contract (applied
        # 2026-12-17).
        self.assertEqual(M4.CONTRACT_VERSION, "2.0.0")
        self.assertIn("'2.0.0'", M4.CONTRACT)
        m5 = importlib.import_module("apps.crm.migrations.0005_historical_import_operations")
        self.assertEqual(m5.CONTRACT_VERSION, "2.1.0")
        m6 = importlib.import_module("apps.crm.migrations.0006_multichannel_registry_and_catalogue")
        self.assertEqual(m6.CONTRACT_VERSION, "2.2.0")
        self.assertIn(m5.CONTRACT, m6.Migration.operations[-1].reverse_sql)
        m7 = importlib.import_module("apps.crm.migrations.0007_channel_provenance_and_test_review")
        self.assertEqual(m7.CONTRACT_VERSION, "2.3.0")
        self.assertIn("'2.3.0'", m7.CONTRACT)
        self.assertIn(m6.CONTRACT, m7.Migration.operations[-1].reverse_sql)
        m8 = importlib.import_module("apps.crm.migrations.0008_channel_purchase_lifecycle")
        # The deployed contract (vocabulary) is the latest applied migration's: crm.0008.
        self.assertEqual(m8.CONTRACT_VERSION, v.CONTRACT_VERSION)
        self.assertEqual(m8.CONTRACT_VERSION, "2.4.0")
        self.assertIn("'2.4.0'", m8.CONTRACT)
        self.assertIn(m7.CONTRACT, m8.Migration.operations[-1].reverse_sql)
        self.assertIn(f"crm.contract_version() = {v.CONTRACT_VERSION}", ROLE_SQL)


class FakeDriverError(Exception):
    """Stands in for psycopg's error (sqlstate + diagnostics) without a database."""


def _db_error(sqlstate, message="", hint="", detail=""):
    cause = FakeDriverError(message)
    cause.sqlstate = sqlstate
    cause.diag = SimpleNamespace(message_primary=message, message_hint=hint, message_detail=detail)
    error = DatabaseError(message)
    error.__cause__ = cause
    return error


class ServiceTranslationTests(SimpleTestCase):
    def test_sqlstates_map_to_domain_errors(self):
        cases = [
            ("CRM01", "invalid_phone", DomainError),
            ("CRM02", "idempotency_conflict", Conflict),
            ("CRM03", "customer_not_found", NotFound),
            ("CRM04", "version_conflict", Conflict),
            ("CRM05", "customer_not_active", Conflict),
            ("CRM06", "external_reference_conflict", Conflict),
            ("CRM07", "caller_not_permitted", Forbidden),
        ]
        for sqlstate, code, kind in cases:
            with self.subTest(sqlstate=sqlstate):
                translated = services.translate_error(_db_error(sqlstate, code, "phone", "x"))
                self.assertIsInstance(translated, kind)
                self.assertEqual(translated.code, code)

    def test_validation_error_names_the_field(self):
        translated = services.translate_error(
            _db_error("CRM01", "invalid_phone", "phone", "International format.")
        )
        self.assertEqual(translated.fields, {"phone": ["International format."]})

    def test_other_database_errors_are_not_swallowed(self):
        error = _db_error("23505", "duplicate key")
        self.assertIs(services.translate_error(error), error)

    def test_call_uses_named_arguments_and_one_transaction(self):
        cursor = mock.MagicMock()
        cursor.fetchone.return_value = (uuid.UUID(int=1), True)
        connection = mock.MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        with (
            mock.patch.object(services, "connection", connection),
            mock.patch.object(services.transaction, "atomic") as atomic,
        ):
            result = services.register_customer(
                idempotency_key="order-0001-attempt", full_name="Sample Customer", phone="+20100"
            )
        atomic.assert_called_once()
        sql, params = cursor.execute.call_args.args
        self.assertTrue(
            sql.startswith("SELECT * FROM crm.register_customer(p_idempotency_key => %s")
        )
        self.assertIn("p_actor_reference => %s", sql)
        self.assertEqual(params[0], "order-0001-attempt")
        self.assertEqual(result, services.Registration(uuid.UUID(int=1), True))

    def test_database_error_is_translated(self):
        connection = mock.MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.execute.side_effect = _db_error("CRM04", "version_conflict", "version", "3")
        with (
            mock.patch.object(services, "connection", connection),
            mock.patch.object(services.transaction, "atomic"),
            self.assertRaises(Conflict) as raised,
        ):
            services.update_customer(uuid.UUID(int=1), expected_version=2, changes={})
        self.assertEqual(raised.exception.code, "version_conflict")

    def test_operation_name_is_an_identifier(self):
        with self.assertRaises(ValueError):
            services.call_operation("get_customer(); DROP SCHEMA crm; --", {})

    def test_actor_reference_never_contains_personal_data(self):
        staff = SimpleNamespace(is_authenticated=True, pk=uuid.UUID(int=7))
        self.assertEqual(services._actor_reference(staff), f"employee:{uuid.UUID(int=7)}")
        self.assertEqual(services._actor_reference(None), "system")


class SelectorTests(SimpleTestCase):
    def test_profile_json_text_is_decoded(self):
        with mock.patch.object(selectors, "call_operation", return_value=('{"id": "x"}',)):
            self.assertEqual(selectors.get_customer(uuid.UUID(int=1)), {"id": "x"})

    def test_contact_matches(self):
        rows = [(uuid.UUID(int=1), True, True), (uuid.UUID(int=2), False, True)]
        with mock.patch.object(selectors, "call_operation", return_value=rows) as call:
            matches = selectors.match_customers_by_contact("email", "shared@example.com")
        self.assertEqual(len(matches), 2)  # shared e-mail: both candidates, no merge
        self.assertEqual(call.call_args.kwargs, {"fetch": "all"})

    def test_directory_page_size_is_bounded(self):
        with mock.patch.object(selectors, "Customer") as model:
            chain = model.objects.filter.return_value.order_by.return_value
            selectors.customer_directory(limit=10_000)
            chain.only.return_value.__getitem__.assert_called_once_with(
                slice(None, selectors.DIRECTORY_MAX_PAGE)
            )


class GuestCheckoutServiceTests(SimpleTestCase):
    def _run(self, call, row):
        cursor = mock.MagicMock()
        cursor.fetchone.return_value = row
        connection = mock.MagicMock()
        connection.cursor.return_value.__enter__.return_value = cursor
        with (
            mock.patch.object(services, "connection", connection),
            mock.patch.object(services.transaction, "atomic"),
        ):
            result = call()
        return result, cursor.execute.call_args.args

    def test_resolution_uses_the_shared_operation(self):
        result, (sql, params) = self._run(
            lambda: services.resolve_customer_by_phone(
                phone="0020 100 000 0000", full_name="Sample Customer", idempotency_key="k-0001-aa"
            ),
            (uuid.UUID(int=5), False),
        )
        self.assertTrue(sql.startswith("SELECT * FROM crm.resolve_customer_by_phone(p_phone => %s"))
        self.assertEqual(params[0], "0020 100 000 0000")  # normalised by the database, once
        self.assertEqual(result, services.Resolution(uuid.UUID(int=5), False))

    def test_lifecycle_advance_uses_named_arguments(self):
        result, (sql, params) = self._run(
            lambda: services.advance_lifecycle_stage(
                uuid.UUID(int=5), to_stage=v.STAGE_PROSPECT, reason="call_wants_to_order"
            ),
            (v.STAGE_PROSPECT,),
        )
        self.assertIn("crm.advance_lifecycle_stage(p_customer_id => %s, p_to_stage => %s", sql)
        self.assertEqual(result, v.STAGE_PROSPECT)

    def test_phone_conflict_maps_to_conflict(self):
        translated = services.translate_error(
            _db_error("CRM06", "phone_belongs_to_another_customer", "phone", "")
        )
        self.assertIsInstance(translated, Conflict)
        self.assertEqual(translated.code, "phone_belongs_to_another_customer")


class CallerIdentificationTests(SimpleTestCase):
    def test_invalid_number_is_unidentified_without_a_query(self):
        with mock.patch.object(selectors, "ContactPoint") as contacts:
            self.assertIsNone(selectors.customer_id_for_phone("not a number"))
            self.assertIsNone(selectors.identify_caller(""))
        contacts.objects.filter.assert_not_called()

    def test_lookup_uses_the_normalised_active_phone(self):
        owner = uuid.UUID(int=9)
        with (
            mock.patch.object(selectors, "ContactPoint") as contacts,
            mock.patch.object(selectors, "Customer") as customers,
        ):
            contacts.objects.filter.return_value.values_list.return_value.first.return_value = owner
            customers.objects.filter.return_value.values_list.return_value.first.return_value = None
            self.assertEqual(selectors.customer_id_for_phone("0020 100 000 0000"), owner)
        contacts.objects.filter.assert_called_once_with(
            kind=v.PHONE, status=v.ACTIVE, value="+201000000000"
        )

    def test_merged_customer_resolves_to_the_survivor(self):
        merged, survivor = uuid.UUID(int=1), uuid.UUID(int=2)
        with (
            mock.patch.object(selectors, "ContactPoint") as contacts,
            mock.patch.object(selectors, "Customer") as customers,
        ):
            contacts.objects.filter.return_value.values_list.return_value.first.return_value = (
                merged
            )
            customers.objects.filter.return_value.values_list.return_value.first.side_effect = [
                survivor,
                None,
            ]
            self.assertEqual(selectors.customer_id_for_phone("+201000000000"), survivor)

    def test_caller_context_has_no_contact_or_financial_data(self):
        fields = set(selectors.CallerContext.__dataclass_fields__)
        self.assertEqual(
            fields,
            {
                "customer_id",
                "display_name",
                "customer_type",
                "lifecycle_stage",
                "status",
                "preferred_language",
            },
        )
