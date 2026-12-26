"""Database-backed release checks for the 2026-12-18 operations (tag `cloud`).

Follow-up concurrency and the one-open-follow-up rule, reassignment and cancellation, customer
archive/restore, contact removal and primary choice (including concurrent removals), customer
notes and their append-only trigger, audit writes, the record history query, and permissions.

They create and roll back records, so they run only against an isolated test database
(`FTEC_TEST_DATABASE_URL`); without one the test runner refuses and they are reported BLOCKED.
"""

import threading
import uuid
from datetime import timedelta

from django.db import DatabaseError, close_old_connections, connection, transaction
from django.test import TestCase, TransactionTestCase, tag
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.accounts.tests.test_phase2_db import make_user
from apps.audit.models import AuditEvent
from apps.business import notes, selectors, services
from apps.business.models import CustomerNote
from apps.core.errors import Conflict, DomainError
from apps.crm import services as crm
from apps.crm.models import ContactPoint, Customer
from apps.leads import services as leads
from apps.leads import vocabulary as lv
from apps.leads.models import Opportunity

PHONE_1 = "+201000000011"
PHONE_2 = "+201000000012"


def customer(phone=PHONE_1, **extra):
    values = {"idempotency_key": f"t-{uuid.uuid4()}", "full_name": "Sample", "phone": phone}
    values.update(extra)
    return crm.register_customer(**values).customer_id


def due(days=1):
    return timezone.now() + timedelta(days=days)


@tag("cloud")
class FollowUpRuleTests(TestCase):
    def setUp(self):
        self.agent = make_user("agent@example.com", AGENT)
        self.other = make_user("agent2@example.com", AGENT)
        self.admin = make_user("admin@example.com", SUPER_ADMIN)
        self.customer = customer()

    def test_profile_follow_up_then_a_second_is_refused(self):
        first = leads.schedule_customer_follow_up(
            self.agent, customer_id=self.customer, due_at=due()
        )
        self.assertEqual(first.contact_e164, PHONE_1)
        self.assertEqual(first.source_channel, lv.CHANNEL_OTHER)
        with self.assertRaises(Conflict) as raised:
            leads.schedule_customer_follow_up(self.agent, customer_id=self.customer, due_at=due(2))
        self.assertEqual(raised.exception.code, "follow_up_exists")
        self.assertTrue(
            AuditEvent.objects.filter(
                action="calls.follow_up_scheduled", target_id=str(first.pk)
            ).exists()
        )

    def test_call_outcome_supersedes_and_keeps_the_earlier_follow_up(self):
        earlier = leads.schedule_customer_follow_up(
            self.agent, customer_id=self.customer, due_at=due()
        )
        new = leads.open_opportunity(
            kind=lv.KIND_PRODUCT_INTEREST,
            source_channel=lv.CHANNEL_INBOUND_CALL,
            owner=self.agent,
            created_by=self.agent,
            customer_id=self.customer,
            customer_reference=f"crm:{self.customer}",
            follow_up_due_at=due(3),
        )
        earlier.refresh_from_db()
        self.assertIsNotNone(earlier.follow_up_done_at)
        self.assertIsNotNone(earlier.follow_up_due_at)  # kept
        self.assertIsNone(new.follow_up_done_at)
        open_ones = Opportunity.objects.filter(
            owner=self.agent, customer_id=self.customer, follow_up_done_at__isnull=True
        ).exclude(follow_up_due_at=None)
        self.assertEqual(list(open_ones), [new])
        self.assertTrue(
            AuditEvent.objects.filter(
                action="calls.follow_up_completed", metadata__origin="superseded_by_call"
            ).exists()
        )

    def test_reassign_reschedule_cancel(self):
        follow_up = leads.schedule_customer_follow_up(
            self.agent, customer_id=self.customer, due_at=due()
        )
        with self.assertRaises(Conflict) as raised:
            leads.reassign_follow_up(
                self.admin, follow_up.pk, owner_id=self.other.pk, expected_owner_id=self.other.pk
            )
        self.assertEqual(raised.exception.code, "follow_up_changed")
        with self.assertRaises(DomainError) as raised:
            leads.reassign_follow_up(
                self.admin, follow_up.pk, owner_id=self.admin.pk, expected_owner_id=self.agent.pk
            )
        self.assertEqual(
            raised.exception.code, "owner_not_eligible"
        )  # Super Admin handles no calls
        leads.reassign_follow_up(
            self.admin, follow_up.pk, owner_id=self.other.pk, expected_owner_id=self.agent.pk
        )
        follow_up.refresh_from_db()
        self.assertEqual(follow_up.owner_id, self.other.pk)
        # The new owner now has one: a second one for the same customer cannot be moved to them.
        second = leads.schedule_customer_follow_up(
            self.agent, customer_id=self.customer, due_at=due()
        )
        with self.assertRaises(Conflict) as raised:
            leads.reassign_follow_up(
                self.admin, second.pk, owner_id=self.other.pk, expected_owner_id=self.agent.pk
            )
        self.assertEqual(raised.exception.code, "follow_up_exists")
        leads.supervisor_reschedule_follow_up(self.admin, follow_up.pk, due(5))
        leads.cancel_follow_up(self.admin, follow_up.pk, reason="Customer asked")
        follow_up.refresh_from_db()
        self.assertIsNone(follow_up.follow_up_due_at)
        self.assertEqual(follow_up.status, lv.OPEN)
        for action in (
            "calls.follow_up_reassigned",
            "calls.follow_up_rescheduled",
            "calls.follow_up_cancelled",
        ):
            self.assertTrue(AuditEvent.objects.filter(action=action).exists(), action)

    def test_past_times_are_refused(self):
        with self.assertRaises(DomainError):
            leads.schedule_customer_follow_up(
                self.agent, customer_id=self.customer, due_at=timezone.now() - timedelta(hours=1)
            )


@tag("cloud")
class FollowUpConcurrencyTests(TransactionTestCase):
    def test_two_simultaneous_requests_create_one_follow_up(self):
        agent = make_user("agent@example.com", AGENT)
        customer_id = customer()
        barrier = threading.Barrier(2)
        results = []

        def schedule():
            try:
                barrier.wait()
                leads.schedule_customer_follow_up(agent, customer_id=customer_id, due_at=due())
                results.append("created")
            except Conflict as exc:
                results.append(exc.code)
            finally:
                close_old_connections()

        threads = [threading.Thread(target=schedule) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results), ["created", "follow_up_exists"])
        self.assertEqual(
            Opportunity.objects.filter(owner=agent, customer_id=customer_id).count(), 1
        )


@tag("cloud")
class CustomerManagementTests(TestCase):
    def setUp(self):
        self.admin = make_user("admin@example.com", SUPER_ADMIN)
        self.customer = customer()
        crm.add_contact_point(self.customer, kind="phone", value=PHONE_2)

    def contacts(self):
        return ContactPoint.objects.filter(customer_id=self.customer, status="active")

    def test_remove_primary_promotes_and_last_contact_is_kept(self):
        primary = self.contacts().get(is_primary=True)
        result = services.remove_contact(self.customer, primary.pk, actor=self.admin, context=None)
        self.assertTrue(result["removed"])
        remaining = self.contacts().get()
        self.assertTrue(remaining.is_primary)
        with self.assertRaises(DomainError) as raised:
            services.remove_contact(self.customer, remaining.pk, actor=self.admin, context=None)
        self.assertEqual(raised.exception.code, "last_contact")
        self.assertTrue(self.contacts().filter(pk=remaining.pk).exists())  # rolled back

    def test_set_primary(self):
        secondary = self.contacts().get(is_primary=False)
        services.set_primary_contact(self.customer, secondary.pk, actor=self.admin, context=None)
        self.assertEqual(self.contacts().get(is_primary=True).pk, secondary.pk)

    def test_archive_and_restore_with_version_and_audit(self):
        version = Customer.objects.get(pk=self.customer).version
        with self.assertRaises(Conflict):
            services.archive_customer(
                self.customer,
                expected_version=version + 5,
                reason="x",
                actor=self.admin,
                context=None,
            )
        version = services.archive_customer(
            self.customer,
            expected_version=version,
            reason="Duplicate",
            actor=self.admin,
            context=None,
        )
        self.assertEqual(Customer.objects.get(pk=self.customer).status, "archived")
        with self.assertRaises(Conflict):
            services.remove_contact(
                self.customer, self.contacts().first().pk, actor=self.admin, context=None
            )
        services.restore_customer(
            self.customer,
            expected_version=version,
            reason="Mistake",
            actor=self.admin,
            context=None,
        )
        self.assertEqual(Customer.objects.get(pk=self.customer).status, "active")
        reasons = AuditEvent.objects.filter(target_id=str(self.customer)).values_list(
            "action", "metadata__reason"
        )
        self.assertIn(("business.customer_archived", "Duplicate"), list(reasons))
        history = selectors.customer_history(self.customer, page=1, page_size=50)
        kinds = {row["kind"] for row in history["results"]}
        self.assertEqual(kinds, {"change", "lifecycle", "staff"})


@tag("cloud")
class ContactConcurrencyTests(TransactionTestCase):
    def test_two_removals_never_leave_a_customer_without_contact(self):
        admin = make_user("admin@example.com", SUPER_ADMIN)
        customer_id = customer()
        crm.add_contact_point(customer_id, kind="phone", value=PHONE_2)
        ids = list(
            ContactPoint.objects.filter(customer_id=customer_id, status="active").values_list(
                "pk", flat=True
            )
        )
        barrier = threading.Barrier(2)
        results = []

        def remove(contact_id):
            try:
                barrier.wait()
                services.remove_contact(customer_id, contact_id, actor=admin, context=None)
                results.append("removed")
            except DomainError as exc:
                results.append(exc.code)
            finally:
                close_old_connections()

        threads = [threading.Thread(target=remove, args=(i,)) for i in ids]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(results), ["last_contact", "removed"])
        self.assertEqual(
            ContactPoint.objects.filter(customer_id=customer_id, status="active").count(), 1
        )


@tag("cloud")
class NotesTests(TestCase):
    def setUp(self):
        notes._available = False
        self.agent = make_user("agent@example.com", AGENT)
        self.other = make_user("agent2@example.com", AGENT)
        self.customer = customer()

    def test_add_idempotent_withdraw_and_audit_without_text(self):
        key = uuid.uuid4()
        note, created = notes.add_note(
            self.customer, body="Private 0100", request_key=key, actor=self.agent
        )
        again, created_again = notes.add_note(
            self.customer, body="Private 0100", request_key=key, actor=self.agent
        )
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(note.pk, again.pk)
        event = AuditEvent.objects.get(action="business.customer_note_added")
        self.assertNotIn("Private", str(event.metadata))
        from apps.core.errors import Forbidden

        with self.assertRaises(Forbidden):
            notes.withdraw_note(
                self.customer, note.pk, reason="", actor=self.other, can_withdraw_any=False
            )
        notes.withdraw_note(
            self.customer, note.pk, reason="typo", actor=self.agent, can_withdraw_any=False
        )
        listing = notes.list_notes(
            self.customer, self.agent, can_manage=True, can_withdraw_any=False, page=1, page_size=10
        )
        self.assertEqual(listing["count"], 0)

    def test_trigger_keeps_notes_append_only(self):
        note, _ = notes.add_note(self.customer, body="Original", request_key=None, actor=self.agent)
        for sql in (
            "UPDATE business_customer_note SET body = 'changed' WHERE id = %s",
            "DELETE FROM business_customer_note WHERE id = %s",
        ):
            with (
                self.subTest(sql=sql),
                self.assertRaises(DatabaseError),
                transaction.atomic(),
                connection.cursor() as cursor,
            ):
                cursor.execute(sql, [note.pk])
        self.assertEqual(CustomerNote.objects.get(pk=note.pk).body, "Original")


@tag("cloud")
class PermissionTests(TestCase):
    def test_agents_cannot_archive_or_export_customers(self):
        from apps.calls.tests.test_operations_db import signed_in_client

        make_user("agent@example.com", AGENT)
        customer_id = customer()
        client: APIClient = signed_in_client("agent@example.com")
        archive = client.post(
            f"/api/v1/crm/customers/{customer_id}/archive/",
            {"expected_version": 1, "reason": "x"},
            format="json",
        )
        self.assertEqual(archive.status_code, 403)
        self.assertEqual(client.get("/api/v1/crm/customers/export/").status_code, 403)
        self.assertEqual(client.get("/api/v1/operations/follow-ups/").status_code, 403)
        note = client.post(
            f"/api/v1/crm/customers/{customer_id}/notes/", {"body": "Hello"}, format="json"
        )
        self.assertEqual(note.status_code, 201)
