"""Customer management (owner approval 2026-12-18): phone/e-mail removal and primary choice,
archive and restore with a reason, internal notes, and the record history endpoint.

Offline: CRM operations, queries, transactions and audit writes are mocked."""

import uuid
from contextlib import nullcontext
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from apps.business import notes, services
from apps.business import permissions as p
from apps.business.tests.test_api_offline import ADMIN, AGENT, CHANNELS, call, person
from apps.core.errors import Conflict, DomainError, Forbidden, NotFound

CUSTOMER_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000c1")
CONTACT_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000d1")
OTHER_CONTACT = uuid.UUID("0190c0de-0000-7000-8000-0000000000d2")
NOTE_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000e9")
ACTOR = SimpleNamespace(pk=uuid.UUID("0190c0de-0000-7000-8000-0000000000a1"), full_name="Agent")
BASE = f"/api/v1/crm/customers/{CUSTOMER_ID}"


def contact(**extra):
    values = {
        "pk": CONTACT_ID,
        "kind": "phone",
        "status": "active",
        "is_primary": True,
        "customer": SimpleNamespace(status="active"),
    }
    values.update(extra)
    return SimpleNamespace(**values)


class ContactTests(SimpleTestCase):
    def setUp(self):
        patches = {
            "atomic": mock.patch.object(services.transaction, "atomic"),
            "crm": mock.patch.object(services, "crm"),
            "contacts": mock.patch.object(services, "ContactPoint"),
        }
        self.m = SimpleNamespace(**{k: v.start() for k, v in patches.items()})
        for v in patches.values():
            self.addCleanup(v.stop)
        objects = self.m.contacts.objects
        self.lookup = objects.filter.return_value.select_related.return_value.first
        self.lookup.return_value = contact()
        # Remaining active contacts after the removal.
        self.remaining = objects.filter.return_value
        self.remaining.exists.return_value = True
        successors = self.remaining.filter.return_value.order_by.return_value.values_list
        self.successor = successors.return_value.first
        self.successor.return_value = OTHER_CONTACT

    def remove(self):
        return services.remove_contact(CUSTOMER_ID, CONTACT_ID, actor=ACTOR, context=None)

    def test_removing_the_primary_promotes_the_oldest_contact_of_that_kind(self):
        result = self.remove()
        self.m.crm.remove_contact_point.assert_called_once_with(
            CONTACT_ID, actor=ACTOR, context=None
        )
        self.m.crm.set_primary_contact_point.assert_called_once_with(
            OTHER_CONTACT, actor=ACTOR, context=None
        )
        self.assertEqual(result, {"removed": True, "primary_contact_id": OTHER_CONTACT})
        self.remaining.filter.assert_called_with(kind="phone")

    def test_a_secondary_contact_is_removed_without_changing_the_primary(self):
        self.lookup.return_value = contact(is_primary=False)
        self.assertEqual(self.remove(), {"removed": True, "primary_contact_id": None})
        self.m.crm.set_primary_contact_point.assert_not_called()

    def test_the_last_contact_cannot_be_removed(self):
        self.remaining.exists.return_value = False
        with self.assertRaises(DomainError) as raised:
            self.remove()
        self.assertEqual(raised.exception.code, "last_contact")
        # Raised inside the transaction: the CRM removal is rolled back with it.
        self.m.atomic.assert_called_once()

    def test_removal_is_idempotent(self):
        self.lookup.return_value = contact(status="removed")
        self.assertEqual(self.remove(), {"removed": False, "primary_contact_id": None})
        self.m.crm.remove_contact_point.assert_not_called()

    def test_another_customers_contact_or_an_archived_customer_is_refused(self):
        self.lookup.return_value = None
        with self.assertRaises(NotFound):
            self.remove()
        self.lookup.return_value = contact(customer=SimpleNamespace(status="archived"))
        with self.assertRaises(Conflict) as raised:
            self.remove()
        self.assertEqual(raised.exception.code, "customer_not_active")
        self.m.crm.remove_contact_point.assert_not_called()

    def test_set_primary(self):
        self.lookup.return_value = contact(is_primary=False)
        services.set_primary_contact(CUSTOMER_ID, CONTACT_ID, actor=ACTOR, context=None)
        self.m.crm.set_primary_contact_point.assert_called_once_with(
            CONTACT_ID, actor=ACTOR, context=None
        )
        self.m.crm.set_primary_contact_point.reset_mock()
        self.lookup.return_value = contact(is_primary=True)
        services.set_primary_contact(CUSTOMER_ID, CONTACT_ID, actor=ACTOR, context=None)
        self.m.crm.set_primary_contact_point.assert_not_called()
        self.lookup.return_value = contact(status="removed", is_primary=False)
        with self.assertRaises(Conflict):
            services.set_primary_contact(CUSTOMER_ID, CONTACT_ID, actor=ACTOR, context=None)


class ArchiveTests(SimpleTestCase):
    def test_reason_required_and_audited(self):
        with (
            mock.patch.object(services.transaction, "atomic"),
            mock.patch.object(services, "crm") as crm,
            mock.patch.object(services, "audit") as audit,
        ):
            for operation in (services.archive_customer, services.restore_customer):
                with self.assertRaises(DomainError) as raised:
                    operation(
                        CUSTOMER_ID, expected_version=3, reason=" ", actor=ACTOR, context=None
                    )
                self.assertEqual(raised.exception.code, "reason_required")
            crm.archive_customer.assert_not_called()
            crm.archive_customer.return_value = 4
            self.assertEqual(
                services.archive_customer(
                    CUSTOMER_ID, expected_version=3, reason=" Duplicate ", actor=ACTOR, context=None
                ),
                4,
            )
            crm.archive_customer.assert_called_once_with(
                CUSTOMER_ID, expected_version=3, actor=ACTOR, context=None
            )
            args, kwargs = audit.record.call_args
            self.assertEqual(args[0], "business.customer_archived")
            self.assertEqual(kwargs["target_id"], str(CUSTOMER_ID))
            self.assertEqual(kwargs["metadata"], {"reason": "Duplicate"})
            services.restore_customer(
                CUSTOMER_ID, expected_version=4, reason="Back", actor=ACTOR, context=None
            )
            self.assertEqual(audit.record.call_args.args[0], "business.customer_restored")


class NotesServiceTests(SimpleTestCase):
    def setUp(self):
        patches = {
            "available": mock.patch.object(notes, "available", return_value=True),
            "customer": mock.patch.object(notes, "_customer"),
            "model": mock.patch.object(notes, "CustomerNote"),
            "atomic": mock.patch.object(notes.transaction, "atomic", return_value=nullcontext()),
            "audit": mock.patch.object(notes, "audit"),
        }
        self.m = SimpleNamespace(**{k: v.start() for k, v in patches.items()})
        for v in patches.values():
            self.addCleanup(v.stop)
        self.m.model.objects.filter.return_value.first.return_value = None
        self.m.model.objects.create.side_effect = lambda **kw: SimpleNamespace(pk=NOTE_ID, **kw)

    def test_body_is_required_trimmed_and_limited(self):
        for body, code in (("", "required"), ("   ", "required"), ("x" * 2001, "too_long")):
            with self.assertRaises(DomainError) as raised:
                notes.add_note(CUSTOMER_ID, body=body, request_key=None, actor=ACTOR)
            self.assertEqual(raised.exception.code, code)
        note, created = notes.add_note(
            CUSTOMER_ID, body="  Called back  ", request_key=None, actor=ACTOR
        )
        self.assertTrue(created)
        self.assertEqual(note.body, "Called back")

    def test_unavailable_until_the_migration_is_applied(self):
        self.m.available.return_value = False
        with self.assertRaises(Conflict) as raised:
            notes.add_note(CUSTOMER_ID, body="x", request_key=None, actor=ACTOR)
        self.assertEqual(raised.exception.code, "notes_unavailable")
        listing = notes.list_notes(
            CUSTOMER_ID, ACTOR, can_manage=True, can_withdraw_any=False, page=1, page_size=25
        )
        self.assertEqual(listing["available"], False)
        self.assertEqual(listing["results"], [])

    def test_a_repeated_request_returns_the_first_note(self):
        key = uuid.uuid4()
        first = SimpleNamespace(pk=NOTE_ID, customer_id=CUSTOMER_ID, body="x")
        self.m.model.objects.filter.return_value.first.return_value = first
        note, created = notes.add_note(CUSTOMER_ID, body="x", request_key=key, actor=ACTOR)
        self.assertIs(note, first)
        self.assertFalse(created)
        self.m.model.objects.create.assert_not_called()
        # The same key with another text is a different request (CORE-09).
        with self.assertRaises(Conflict) as ctx:
            notes.add_note(CUSTOMER_ID, body="y", request_key=key, actor=ACTOR)
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        # The same key for another customer is a client error, not a silent reuse.
        first.customer_id = uuid.uuid4()
        with self.assertRaises(Conflict):
            notes.add_note(CUSTOMER_ID, body="x", request_key=key, actor=ACTOR)

    def test_audit_never_contains_the_text(self):
        notes.add_note(CUSTOMER_ID, body="Private detail 0100", request_key=None, actor=ACTOR)
        args, kwargs = self.m.audit.record.call_args
        self.assertEqual(args[0], "business.customer_note_added")
        self.assertEqual(kwargs["metadata"], {"note_id": str(NOTE_ID), "length": 19})
        self.assertNotIn("Private", str(kwargs))

    def test_withdraw_own_or_any_with_review_access(self):
        note = SimpleNamespace(
            pk=NOTE_ID, author_id=uuid.uuid4(), deleted_at=None, save=mock.Mock()
        )
        lookup = self.m.model.objects.select_for_update.return_value.filter.return_value.first
        lookup.return_value = note
        with self.assertRaises(Forbidden):
            notes.withdraw_note(
                CUSTOMER_ID, NOTE_ID, reason="", actor=ACTOR, can_withdraw_any=False
            )
        note.save.assert_not_called()
        notes.withdraw_note(
            CUSTOMER_ID, NOTE_ID, reason=" Wrong customer ", actor=ACTOR, can_withdraw_any=True
        )
        self.assertIsNotNone(note.deleted_at)
        self.assertEqual(note.deleted_by_id, ACTOR.pk)
        self.assertEqual(note.delete_reason, "Wrong customer")
        self.assertEqual(self.m.audit.record.call_args.args[0], "business.customer_note_withdrawn")
        # Withdrawing again changes nothing.
        note.save.reset_mock()
        notes.withdraw_note(CUSTOMER_ID, NOTE_ID, reason="", actor=ACTOR, can_withdraw_any=True)
        note.save.assert_not_called()


@mock.patch("apps.business.selectors.channels", return_value=CHANNELS)
class CustomerManagementApiTests(SimpleTestCase):
    def test_archive_and_restore_need_review_access(self, _channels):
        body = {"expected_version": 2, "reason": "Duplicate"}
        with mock.patch.object(services, "archive_customer", return_value=3) as archive:
            self.assertEqual(call(AGENT, "post", f"{BASE}/archive/", body).status_code, 403)
            archive.assert_not_called()
            response = call(ADMIN, "post", f"{BASE}/archive/", body)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {"version": 3})
        self.assertEqual(archive.call_args.kwargs["expected_version"], 2)
        self.assertEqual(call(ADMIN, "post", f"{BASE}/archive/", {"reason": "x"}).status_code, 400)

    def test_contact_actions_need_customer_management(self, _channels):
        viewer = person({p.VIEW_CUSTOMERS})
        path = f"{BASE}/contacts/{CONTACT_ID}/remove/"
        with mock.patch.object(
            services, "remove_contact", return_value={"removed": True, "primary_contact_id": None}
        ) as remove:
            self.assertEqual(call(viewer, "post", path).status_code, 403)
            remove.assert_not_called()
            self.assertEqual(call(AGENT, "post", path).status_code, 200)
        self.assertEqual(str(remove.call_args.args[1]), str(CONTACT_ID))
        with mock.patch.object(services, "set_primary_contact") as primary:
            self.assertEqual(
                call(AGENT, "post", f"{BASE}/contacts/{CONTACT_ID}/primary/").status_code, 200
            )
            primary.assert_called_once()

    def test_notes_read_write_and_withdraw(self, _channels):
        viewer = person({p.VIEW_CUSTOMERS})
        listing = {"available": True, "count": 0, "page": 1, "page_size": 25, "results": []}
        with mock.patch.object(notes, "list_notes", return_value=listing) as list_notes:
            self.assertEqual(call(viewer, "get", f"{BASE}/notes/").status_code, 200)
            self.assertFalse(list_notes.call_args.kwargs["can_manage"])
            call(ADMIN, "get", f"{BASE}/notes/")
            self.assertTrue(list_notes.call_args.kwargs["can_withdraw_any"])
        with (
            mock.patch.object(notes, "add_note", return_value=(SimpleNamespace(), True)) as add,
            mock.patch.object(notes, "note_payload", return_value={"id": str(NOTE_ID)}),
        ):
            self.assertEqual(call(viewer, "post", f"{BASE}/notes/", {"body": "x"}).status_code, 403)
            response = call(AGENT, "post", f"{BASE}/notes/", {"body": " Hello "})
            self.assertEqual(response.status_code, 201)
            self.assertEqual(add.call_args.kwargs["body"], "Hello")
            self.assertEqual(
                call(AGENT, "post", f"{BASE}/notes/", {"body": "x" * 2001}).status_code, 400
            )
        with mock.patch.object(notes, "withdraw_note") as withdraw:
            path = f"{BASE}/notes/{NOTE_ID}/withdraw/"
            self.assertEqual(call(AGENT, "post", path, {"reason": "typo"}).status_code, 200)
            self.assertFalse(withdraw.call_args.kwargs["can_withdraw_any"])
            call(ADMIN, "post", path, {})
            self.assertTrue(withdraw.call_args.kwargs["can_withdraw_any"])

    def test_history_is_readable_with_customer_access(self, _channels):
        page = {"count": 0, "page": 1, "page_size": 25, "results": []}
        with mock.patch("apps.business.selectors.customer_history", return_value=page) as history:
            self.assertEqual(call(AGENT, "get", f"{BASE}/history/?page=2").status_code, 200)
            self.assertEqual(history.call_args.kwargs["page"], 2)
            self.assertEqual(call(person(set()), "get", f"{BASE}/history/").status_code, 403)
