"""Shared CRM (B035 / T022): database-backed tests (tag `cloud`).

They execute the SQL operations, constraints and triggers, create and roll back synthetic
records, and open concurrent connections, so they must run only against an isolated test
database (`FTEC_TEST_DATABASE_URL`). Under the owner decision of 2026-12-12 no such database
exists: these tests are reported as BLOCKED and the test runner refuses to run them against the
shared Neon database. All data below is fictional.
"""

import threading
import uuid

from django.db import (
    DatabaseError,
    IntegrityError,
    close_old_connections,
    connection,
    transaction,
)
from django.test import TestCase, TransactionTestCase, tag

from apps.core.errors import Conflict, DomainError, Forbidden, NotFound
from apps.crm import selectors, services
from apps.crm import vocabulary as v
from apps.crm.models import (
    ContactPoint,
    Customer,
    CustomerEvent,
    IdempotencyRecord,
    LifecycleTransition,
)

PHONE = "+201000000001"


def key() -> str:
    return f"test-{uuid.uuid4()}"


def register(**extra):
    values = {"idempotency_key": key(), "full_name": "Sample Customer", "phone": PHONE}
    values.update(extra)
    return services.register_customer(**values)


@tag("cloud")
class SchemaTests(TestCase):
    def test_tables_live_in_schema_crm_only(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'crm' "
                "ORDER BY 1"
            )
            crm_tables = [row[0] for row in cursor.fetchall()]
            cursor.execute(
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name LIKE 'crm%%'"
            )
            in_public = cursor.fetchone()[0]
        self.assertEqual(
            crm_tables,
            [
                "address",
                "contact_point",
                "customer",
                "customer_event",
                "external_reference",
                "idempotency_record",
                "lifecycle_transition",
            ],
        )
        self.assertEqual(in_public, 0)

    def test_public_cannot_execute_crm_functions(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM pg_proc p WHERE p.pronamespace = 'crm'::regnamespace "
                "AND has_function_privilege('public', p.oid, 'EXECUTE')"
            )
            self.assertEqual(cursor.fetchone()[0], 0)

    def test_contract_version(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT crm.contract_version()")
            self.assertEqual(cursor.fetchone()[0], v.CONTRACT_VERSION)

    def test_normalisation_parity(self):
        from apps.crm.tests.test_offline import EMAIL_VALID, PHONE_VALID

        with connection.cursor() as cursor:
            for raw, expected in PHONE_VALID:
                cursor.execute("SELECT crm.normalize_phone(%s)", [raw])
                self.assertEqual(cursor.fetchone()[0], expected)
            for raw, expected in EMAIL_VALID:
                cursor.execute("SELECT crm.normalize_email(%s)", [raw])
                self.assertEqual(cursor.fetchone()[0], expected)


@tag("cloud")
class IdentityTests(TestCase):
    def test_registration_creates_profile_contacts_and_audit(self):
        result = register(email="Sample@Example.com", email_verification="email_link")
        self.assertTrue(result.created)
        profile = selectors.get_customer(result.customer_id)
        self.assertEqual(profile["display_name"], "Sample Customer")
        self.assertEqual(profile["source_system"], v.SOURCE_ENGAGEMENT_CENTER)
        values = {c["kind"]: c for c in profile["contact_points"]}
        self.assertEqual(values["phone"]["value"], PHONE)
        self.assertTrue(values["phone"]["is_primary"])
        self.assertEqual(values["email"]["value"], "sample@example.com")
        self.assertTrue(values["email"]["verified"])
        events = CustomerEvent.objects.filter(customer_id=result.customer_id)
        self.assertEqual(events.filter(action="created").count(), 3)
        self.assertTrue(all(e.operation == "register_customer" for e in events))

    def test_same_key_same_request_returns_same_customer(self):
        k = key()
        first = register(idempotency_key=k)
        second = register(idempotency_key=k)
        self.assertEqual(first.customer_id, second.customer_id)
        self.assertFalse(second.created)
        self.assertEqual(Customer.objects.count(), 1)

    def test_same_key_different_request_is_refused(self):
        k = key()
        register(idempotency_key=k)
        with self.assertRaises(Conflict) as raised:
            register(idempotency_key=k, full_name="Another Name")
        self.assertEqual(raised.exception.code, "idempotency_conflict")

    def test_a_phone_number_belongs_to_one_customer(self):
        """B036: registering a number another customer owns is refused, not shared."""
        a = register(full_name="First Person")
        with self.assertRaises(Conflict) as raised:
            register(full_name="Second Person", phone="0020 100 000 0001")
        self.assertEqual(raised.exception.code, "phone_belongs_to_another_customer")
        self.assertEqual(Customer.objects.count(), 1)
        matches = selectors.match_customers_by_contact("phone", "+20 100 000 0001")
        self.assertEqual([m.customer_id for m in matches], [a.customer_id])

    def test_adding_another_customers_number_is_refused(self):
        a = register(full_name="First Person").customer_id
        b = register(full_name="Second Person", phone="+201000000002").customer_id
        with self.assertRaises(Conflict):
            services.add_contact_point(b, kind="phone", value="+20 100 000 0001")
        self.assertEqual(selectors.customer_id_for_phone(PHONE), a)

    def test_unique_index_is_the_final_arbiter(self):
        register(full_name="First Person")
        b = register(full_name="Second Person", phone="+201000000002").customer_id
        with self.assertRaises(IntegrityError), transaction.atomic():
            ContactPoint.objects.create(
                customer_id=b, kind="phone", value=PHONE, source_system=v.SOURCE_ENGAGEMENT_CENTER
            )

    def test_removed_number_can_be_registered_again(self):
        a = register(full_name="First Person").customer_id
        services.remove_contact_point(ContactPoint.objects.get(customer_id=a).id)
        b = register(full_name="Second Person").customer_id
        self.assertNotEqual(a, b)
        self.assertEqual(selectors.customer_id_for_phone(PHONE), b)

    def test_business_customer_requires_organization_name(self):
        with self.assertRaises(DomainError) as raised:
            register(customer_type=v.BUSINESS, organization_name="")
        self.assertEqual(raised.exception.code, "required")

    def test_invalid_phone_is_rejected_by_the_database(self):
        with self.assertRaises(DomainError) as raised:
            register(phone="01000000000")
        self.assertEqual(raised.exception.code, "invalid_phone")

    def test_optimistic_version(self):
        customer = register().customer_id
        version = services.update_customer(
            customer, expected_version=1, changes={"preferred_language": "ar"}
        )
        self.assertEqual(version, 2)
        with self.assertRaises(Conflict):
            services.update_customer(customer, expected_version=1, changes={"full_name": "X"})
        unchanged = services.update_customer(
            customer, expected_version=2, changes={"preferred_language": "ar"}
        )
        self.assertEqual(unchanged, 2)  # no change, no new version

    def test_archived_customer_cannot_change(self):
        customer = register().customer_id
        services.archive_customer(customer, expected_version=1)
        with self.assertRaises(Conflict) as raised:
            services.add_contact_point(customer, kind="email", value="x@example.com")
        self.assertEqual(raised.exception.code, "customer_not_active")
        self.assertEqual(selectors.match_customers_by_contact("phone", PHONE), [])

    def test_unknown_customer(self):
        with self.assertRaises(NotFound):
            selectors.get_customer(uuid.uuid4())


@tag("cloud")
class ContactAndAddressTests(TestCase):
    def test_one_primary_per_kind(self):
        customer = register().customer_id
        second = services.add_contact_point(
            customer, kind="phone", value="+201000000002", make_primary=True
        )
        primaries = ContactPoint.objects.filter(customer_id=customer, kind="phone", is_primary=True)
        self.assertEqual(list(primaries.values_list("id", flat=True)), [second])

    def test_repeated_contact_is_a_no_op(self):
        customer = register().customer_id
        first = services.add_contact_point(customer, kind="phone", value=PHONE)
        again = services.add_contact_point(customer, kind="phone", value="0020 100 000 0001")
        self.assertEqual(first, again)
        self.assertEqual(ContactPoint.objects.filter(customer_id=customer).count(), 1)

    def test_removed_contact_is_kept_for_history(self):
        customer = register().customer_id
        contact = ContactPoint.objects.get(customer_id=customer)
        services.remove_contact_point(contact.id)
        services.remove_contact_point(contact.id)  # idempotent
        contact.refresh_from_db()
        self.assertEqual(contact.status, v.REMOVED)
        self.assertFalse(contact.is_primary)

    def test_address_default_and_duplicate_prevention(self):
        customer = register().customer_id
        address = {"country_code": "eg", "city": "Cairo", "street_line1": "1 Sample Street"}
        first = services.add_address(customer, address=address)
        again = services.add_address(customer, address=address)
        self.assertEqual(first, again)
        profile = selectors.get_customer(customer)
        self.assertEqual(profile["addresses"][0]["country_code"], "EG")
        self.assertTrue(profile["addresses"][0]["is_default"])

    def test_address_validation(self):
        customer = register().customer_id
        with self.assertRaises(DomainError) as raised:
            services.add_address(customer, address={"country_code": "EG", "city": "Cairo"})
        self.assertEqual(raised.exception.code, "required")
        with self.assertRaises(DomainError) as raised:
            services.add_address(customer, address={"unexpected": "x"})
        self.assertEqual(raised.exception.code, "unknown_field")

    def test_external_identity_links_once(self):
        a = register().customer_id
        b = register(full_name="Other Person", phone="+201000000003").customer_id
        link = services.link_external_reference(
            a, system="ecommerce", reference_type="account", external_id="web-1001"
        )
        again = services.link_external_reference(
            a, system="ecommerce", reference_type="account", external_id="web-1001"
        )
        self.assertEqual(link, again)
        with self.assertRaises(Conflict) as raised:
            services.link_external_reference(
                b, system="ecommerce", reference_type="account", external_id="web-1001"
            )
        self.assertEqual(raised.exception.code, "external_reference_conflict")
        self.assertEqual(
            selectors.find_customer_by_external_reference("ecommerce", "account", "web-1001"), a
        )


@tag("cloud")
class IntegrityGuardTests(TestCase):
    def test_hard_delete_is_refused(self):
        customer = register().customer_id
        with self.assertRaises(DatabaseError) as raised, transaction.atomic():
            Customer.objects.filter(id=customer).delete()
        self.assertIn("delete_not_allowed", str(raised.exception))

    def test_audit_history_is_append_only(self):
        customer = register().customer_id
        with self.assertRaises(DatabaseError), transaction.atomic():
            CustomerEvent.objects.filter(customer_id=customer).update(operation="tampered")

    def test_provenance_is_immutable(self):
        customer = register().customer_id
        with self.assertRaises(DatabaseError), transaction.atomic():
            Customer.objects.filter(id=customer).update(source_system=v.SOURCE_ECOMMERCE)

    def test_primary_uniqueness_is_enforced_by_the_database(self):
        customer = register().customer_id
        with self.assertRaises(IntegrityError), transaction.atomic():
            ContactPoint.objects.create(
                customer_id=customer,
                kind="phone",
                value="+201000000009",
                is_primary=True,
                source_system=v.SOURCE_ENGAGEMENT_CENTER,
            )

    def test_unknown_caller_is_refused(self):
        """Without crm_ecommerce membership or schema ownership a caller gets CRM07.

        Needs a second, unprivileged login role on the isolated test database; creating roles
        requires owner approval (database.md §27), so this remains BLOCKED even there.
        """
        self.skipTest("BLOCKED: needs an approved unprivileged test login role.")
        self.assertRaises(Forbidden)  # pragma: no cover


@tag("cloud")
class GuestCheckoutTests(TestCase):
    """B036 guest checkout: resolve or create by phone number, never changing an existing
    customer and never disclosing profile data."""

    def resolve(self, phone=PHONE, **extra):
        return services.resolve_customer_by_phone(phone=phone, **extra)

    def test_new_number_creates_an_unverified_lead(self):
        result = self.resolve(full_name="Sample Customer", source_reference="order-ref-1")
        self.assertTrue(result.created)
        customer = Customer.objects.get(pk=result.customer_id)
        self.assertEqual(customer.lifecycle_stage, v.STAGE_LEAD)
        self.assertEqual(customer.source_reference, "order-ref-1")
        contact = ContactPoint.objects.get(customer=customer)
        self.assertEqual((contact.value, contact.is_primary), (PHONE, True))
        self.assertIsNone(contact.verified_at)  # possession of the number is not proven
        self.assertEqual(contact.verification_method, "")

    def test_equivalent_formats_resolve_to_the_same_customer(self):
        first = self.resolve(full_name="Sample Customer")
        for raw in ("0020 100 000 0001", "+20-100-000-0001", "+٢٠١٠٠٠٠٠٠٠٠١"):
            with self.subTest(raw=raw):
                again = self.resolve(phone=raw, full_name="Sample Customer")
                self.assertEqual(again.customer_id, first.customer_id)
                self.assertFalse(again.created)
        self.assertEqual(Customer.objects.count(), 1)

    def test_existing_customer_is_never_overwritten(self):
        original = register(
            full_name="Original Name", email="sample@example.com", email_verification="email_link"
        ).customer_id
        before = Customer.objects.get(pk=original)
        result = self.resolve(full_name="Different Name", preferred_language="en")
        self.assertEqual((result.customer_id, result.created), (original, False))
        after = Customer.objects.get(pk=original)
        self.assertEqual(
            (after.full_name, after.preferred_language, after.version),
            (before.full_name, before.preferred_language, before.version),
        )
        self.assertEqual(ContactPoint.objects.filter(customer_id=original).count(), 2)
        self.assertFalse(CustomerEvent.objects.filter(action="updated").exists())

    def test_existing_lead_is_resolved_and_keeps_its_stage(self):
        lead = self.resolve(full_name="Sample Customer").customer_id
        services.advance_lifecycle_stage(lead, to_stage=v.STAGE_PROSPECT, reason="call_qualified")
        again = self.resolve(full_name="Sample Customer")
        self.assertEqual(again.customer_id, lead)
        self.assertEqual(Customer.objects.get(pk=lead).lifecycle_stage, v.STAGE_PROSPECT)

    def test_name_is_required_only_to_create(self):
        with self.assertRaises(DomainError) as raised:
            self.resolve()
        self.assertIn("full_name", raised.exception.fields)
        created = self.resolve(full_name="Sample Customer").customer_id
        self.assertEqual(self.resolve().customer_id, created)

    def test_retry_with_key_returns_the_original_answer(self):
        k = key()
        first = self.resolve(full_name="Sample Customer", idempotency_key=k)
        retry = self.resolve(full_name="Sample Customer", idempotency_key=k)
        self.assertEqual(first, retry)  # created=True both times: the original outcome
        self.assertEqual(IdempotencyRecord.objects.count(), 1)
        with self.assertRaises(Conflict):
            self.resolve(phone="+201000000002", full_name="Sample Customer", idempotency_key=k)

    def test_archived_customer_keeps_its_identity(self):
        customer = self.resolve(full_name="Sample Customer").customer_id
        services.archive_customer(customer, expected_version=1)
        self.assertEqual(self.resolve(full_name="Sample Customer").customer_id, customer)
        self.assertEqual(Customer.objects.count(), 1)


@tag("cloud")
class LifecycleTests(TestCase):
    def test_creation_is_recorded_in_conversion_history(self):
        customer = register().customer_id
        history = list(
            LifecycleTransition.objects.filter(customer_id=customer).values_list(
                "from_stage", "to_stage", "reason"
            )
        )
        self.assertEqual(history, [("", v.STAGE_LEAD, v.LIFECYCLE_REASON_CREATED)])

    def test_advance_is_forward_only_and_never_downgrades(self):
        customer = register().customer_id
        self.assertEqual(
            services.advance_lifecycle_stage(
                customer, to_stage=v.STAGE_PROSPECT, reason="call_wants_to_order"
            ),
            v.STAGE_PROSPECT,
        )
        # Repeating, or asking for an earlier stage, is a no-op.
        self.assertEqual(
            services.advance_lifecycle_stage(customer, to_stage=v.STAGE_LEAD, reason="retry"),
            v.STAGE_PROSPECT,
        )
        self.assertEqual(LifecycleTransition.objects.filter(customer_id=customer).count(), 2)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Customer.objects.filter(pk=customer).update(lifecycle_stage=v.STAGE_LEAD)

    def test_purchase_stages_need_order_confirmation(self):
        customer = register().customer_id
        for stage in v.PURCHASE_STAGES:
            with self.subTest(stage=stage):
                with self.assertRaises(Forbidden):
                    services.advance_lifecycle_stage(customer, to_stage=stage, reason="order_seen")
                with self.assertRaises(DatabaseError), transaction.atomic():
                    Customer.objects.filter(pk=customer).update(lifecycle_stage=stage)
        self.assertEqual(Customer.objects.get(pk=customer).lifecycle_stage, v.STAGE_LEAD)

    def test_lifecycle_is_independent_of_record_state(self):
        customer = register().customer_id
        services.advance_lifecycle_stage(customer, to_stage=v.STAGE_PROSPECT, reason="qualified")
        services.archive_customer(customer, expected_version=2)
        record = Customer.objects.get(pk=customer)
        self.assertEqual((record.status, record.lifecycle_stage), (v.ARCHIVED, v.STAGE_PROSPECT))

    def test_conversion_history_is_append_only(self):
        customer = register().customer_id
        with self.assertRaises(DatabaseError), transaction.atomic():
            LifecycleTransition.objects.filter(customer_id=customer).delete()
        with self.assertRaises(DatabaseError), transaction.atomic():
            LifecycleTransition.objects.filter(customer_id=customer).update(reason="edited")

    def test_profile_and_caller_context_include_lifecycle(self):
        customer = register().customer_id
        self.assertEqual(selectors.get_customer(customer)["lifecycle_stage"], v.STAGE_LEAD)
        caller = selectors.identify_caller("0020 100 000 0001")
        self.assertEqual(
            (caller.customer_id, caller.display_name, caller.lifecycle_stage),
            (customer, "Sample Customer", v.STAGE_LEAD),
        )
        self.assertIsNone(selectors.identify_caller("+201000000099"))


@tag("cloud")
class ConcurrencyTests(TransactionTestCase):
    """Concurrent requests from separate connections (each thread has its own connection)."""

    def _race(self, *calls):
        barrier = threading.Barrier(len(calls))
        results, errors = [None] * len(calls), []

        def run(index, call):
            try:
                barrier.wait(timeout=10)
                results[index] = call()
            except Exception as exc:  # collected for assertions
                errors.append(exc)
            finally:
                close_old_connections()

        threads = [threading.Thread(target=run, args=(i, c)) for i, c in enumerate(calls)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        return results, errors

    def test_concurrent_registration_with_one_key_creates_one_customer(self):
        k = key()
        results, errors = self._race(*(lambda: register(idempotency_key=k) for _ in range(4)))
        self.assertEqual(errors, [])
        self.assertEqual(len({r.customer_id for r in results}), 1)
        self.assertEqual(sum(r.created for r in results), 1)
        self.assertEqual(Customer.objects.count(), 1)
        self.assertEqual(IdempotencyRecord.objects.count(), 1)

    def test_concurrent_registration_of_one_external_identity(self):
        # Different idempotency keys (separate submissions), same website account: the advisory
        # lock and the partial UNIQUE index must yield exactly one customer.
        def raw():
            return services.call_operation(
                "register_customer",
                {
                    "p_idempotency_key": key(),
                    "p_full_name": "Sample Customer",
                    "p_external_system": "ecommerce",
                    "p_external_reference_type": "account",
                    "p_external_id": "web-2002",
                },
            )

        results, errors = self._race(raw, raw, raw)
        self.assertEqual(errors, [])
        self.assertEqual(len({row[0] for row in results}), 1)
        self.assertEqual(Customer.objects.count(), 1)

    def test_concurrent_primary_changes_keep_one_primary(self):
        customer = register().customer_id
        ids = [
            services.add_contact_point(customer, kind="phone", value=f"+20100000001{i}")
            for i in range(3)
        ]
        _, errors = self._race(*(lambda i=i: services.set_primary_contact_point(i) for i in ids))
        self.assertEqual(errors, [])
        self.assertEqual(
            ContactPoint.objects.filter(
                customer_id=customer, kind="phone", is_primary=True
            ).count(),
            1,
        )

    def test_concurrent_checkouts_with_one_number_create_one_customer(self):
        """Separate submissions (different keys, equivalent formats) for one new number."""
        formats = ["+201000000001", "0020 100 000 0001", "+20-100-000-0001", "+٢٠١٠٠٠٠٠٠٠٠١"]
        calls = [
            lambda raw=raw: services.resolve_customer_by_phone(
                phone=raw, full_name="Sample Customer", idempotency_key=key()
            )
            for raw in formats
        ]
        results, errors = self._race(*calls)
        self.assertEqual(errors, [])
        self.assertEqual(len({r.customer_id for r in results}), 1)
        self.assertEqual(sum(r.created for r in results), 1)
        self.assertEqual(Customer.objects.count(), 1)
        self.assertEqual(ContactPoint.objects.count(), 1)

    def test_concurrent_add_of_one_number_to_two_customers(self):
        a = register(full_name="First Person", phone="+201000000002").customer_id
        b = register(full_name="Second Person", phone="+201000000003").customer_id
        _, errors = self._race(
            lambda: services.add_contact_point(a, kind="phone", value=PHONE),
            lambda: services.add_contact_point(b, kind="phone", value=PHONE),
        )
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], Conflict)
        self.assertEqual(
            ContactPoint.objects.filter(kind="phone", value=PHONE, status="active").count(), 1
        )
