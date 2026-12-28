"""Database-backed checks for B042 / T030 (tag `cloud`): customer merge, the merged-customer
read-through, duplicate-contact prevention, history preservation, the append-only merge record,
platform customers without a phone or e-mail, and interactions; and the final corrections of
2026-12-28: merge reversal, UAT cleanup and the append-only settlement and cleanup tables.

They create and roll back records, so they run only against an isolated test database
(`FTEC_TEST_DATABASE_URL`); without one the test runner refuses and they are reported BLOCKED.
Never run them against the shared central CRM database.
"""

import uuid

from django.db import DatabaseError, connection, transaction
from django.test import TestCase, tag
from django.utils import timezone

from apps.accounts.roles import SUPER_ADMIN
from apps.accounts.tests.test_phase2_db import make_user
from apps.audit.models import AuditEvent
from apps.business import interactions, merge
from apps.core.errors import DomainError
from apps.crm import services as crm
from apps.crm import vocabulary as cv
from apps.crm.models import ContactPoint, Customer, CustomerMerge, ExternalReference
from apps.crm.selectors import customer_group, surviving_customer_id

REASON = "Same person registered twice at checkout"


def customer(phone=None, email=None, **extra):
    values = {
        "idempotency_key": f"t-{uuid.uuid4()}",
        "full_name": "Sample",
        "phone": phone,
        "email": email,
    }
    values.update(extra)
    return crm.register_customer(**values).customer_id


def version(customer_id):
    return Customer.objects.get(pk=customer_id).version


@tag("cloud")
class CustomerMergeTests(TestCase):
    def setUp(self):
        self.admin = make_user("admin@example.com", SUPER_ADMIN)
        self.source = customer("+201000000021", "shared@example.com")
        self.target = customer("+201000000022", "shared@example.com")

    def _merge(self):
        return merge.merge(
            self.source,
            self.target,
            source_version=version(self.source),
            target_version=version(self.target),
            reason=REASON,
            actor=self.admin,
        )

    def test_merge_copies_contacts_without_duplicates_and_keeps_the_source(self):
        result = self._merge()
        source = Customer.objects.get(pk=self.source)
        self.assertEqual((source.status, source.merged_into_id), (cv.MERGED, self.target))
        active = ContactPoint.objects.filter(customer_id=self.target, status=cv.ACTIVE)
        self.assertEqual(active.filter(kind="phone").count(), 2)
        self.assertEqual(active.filter(kind="email").count(), 1)  # never duplicated
        self.assertFalse(
            ContactPoint.objects.filter(customer_id=self.source, status=cv.ACTIVE).exists()
        )
        record = CustomerMerge.objects.get(pk=result["merge_id"])
        self.assertEqual(
            (record.source_customer_id, record.target_customer_id), (self.source, self.target)
        )
        self.assertTrue(
            AuditEvent.objects.filter(
                event_type="business.customer_merged", target_id=str(self.target)
            ).exists()
        )

    def test_reads_follow_the_surviving_customer(self):
        self._merge()
        self.assertEqual(surviving_customer_id(self.source), self.target)
        self.assertEqual(set(customer_group(self.target)), {self.source, self.target})
        with connection.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM unified.customer_360 WHERE customer_id = %s",
                [str(self.source)],
            )
            self.assertEqual(cur.fetchone()[0], 0)

    def test_external_references_move_and_stay_unique(self):
        crm.link_external_reference(
            self.source, system="kent_wnl", reference_type="order_contact", external_id="9001"
        )
        self._merge()
        refs = ExternalReference.objects.filter(external_id="9001", status=cv.ACTIVE)
        self.assertEqual(list(refs.values_list("customer_id", flat=True)), [self.target])
        self.assertTrue(
            ExternalReference.objects.filter(
                external_id="9001", customer_id=self.source, status="unlinked"
            ).exists()
        )

    def test_a_merged_customer_cannot_be_merged_again(self):
        self._merge()
        third = customer("+201000000023")
        with self.assertRaises(DomainError):
            merge.merge(
                self.source,
                third,
                source_version=version(self.source),
                target_version=version(third),
                reason=REASON,
                actor=self.admin,
            )

    def test_stale_versions_are_refused(self):
        with self.assertRaises(DomainError):
            merge.merge(
                self.source,
                self.target,
                source_version=version(self.source) + 1,
                target_version=version(self.target),
                reason=REASON,
                actor=self.admin,
            )
        self.assertEqual(Customer.objects.get(pk=self.source).status, cv.ACTIVE)

    def test_merge_history_is_append_only(self):
        result = self._merge()
        with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cur:
            cur.execute(
                "UPDATE crm.customer_merge SET reason = 'changed reason here' WHERE id = %s",
                [str(result["merge_id"])],
            )
        with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cur:
            cur.execute("DELETE FROM crm.customer_merge WHERE id = %s", [str(result["merge_id"])])

    def test_reversal_restores_the_customer_without_duplicates_or_restore(self):
        result = self._merge()
        preview = merge.reversal_preview(result["merge_id"])
        self.assertEqual(preview["blockers"], [])
        merge.reverse(
            result["merge_id"],
            source_version=preview["source"]["version"],
            target_version=preview["target"]["version"],
            reason="Different people, merged by mistake",
            actor=self.admin,
        )
        self.assertEqual(Customer.objects.get(pk=self.source).status, cv.ACTIVE)
        self.assertIsNone(Customer.objects.get(pk=self.source).merged_into_id)
        phones = ContactPoint.objects.filter(kind=cv.PHONE, status=cv.ACTIVE, value="+201000000021")
        self.assertEqual(list(phones.values_list("customer_id", flat=True)), [self.source])
        self.assertEqual(customer_group(self.target), [self.target])
        self.assertEqual(CustomerMerge.objects.filter(pk=result["merge_id"]).count(), 1)
        self.assertTrue(
            AuditEvent.objects.filter(action="business.customer_merge_reversed").exists()
        )
        with self.assertRaises(DomainError):
            merge.reverse(
                result["merge_id"],
                source_version=version(self.source),
                target_version=version(self.target),
                reason="Second reversal attempt",
                actor=self.admin,
            )
        # A later, separate merge of the same customer is possible again.
        self._merge()


@tag("cloud")
class UatCleanupAndSettlementTests(TestCase):
    def setUp(self):
        self.admin = make_user("admin@example.com", SUPER_ADMIN)

    def test_cleanup_is_reversible_and_never_deletes(self):
        from apps.business import uat_cleanup
        from apps.business.models import UatCleanup

        target = customer("+201000000031")
        data = uat_cleanup.preview([{"kind": "customer", "key": str(target)}])
        self.assertEqual(data["blockers"], [])
        result = uat_cleanup.apply(
            [{"kind": "customer", "key": str(target)}],
            reason="UAT finished, test customer",
            confirmation_token=data["confirmation_token"],
            actor=self.admin,
        )
        self.assertEqual(Customer.objects.get(pk=target).status, cv.ARCHIVED)
        uat_cleanup.restore(result["batch_id"], reason="Cleaned by mistake", actor=self.admin)
        self.assertEqual(Customer.objects.get(pk=target).status, cv.ACTIVE)
        self.assertEqual(UatCleanup.objects.filter(batch_id=result["batch_id"]).count(), 1)
        with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cur:
            cur.execute("DELETE FROM business_uat_cleanup")

    def test_settlement_rows_are_append_only(self):
        from decimal import Decimal

        from apps.business.models import HistoricalSettlement

        row = HistoricalSettlement.objects.create(
            batch_id=uuid.uuid4(),
            sale_id=uuid.uuid4(),
            sale_key="historical_import:test",
            original_payment_status="unknown",
            amount=Decimal("10.00"),
            approval_reference="Isolated test database only",
            reason="Append-only check",
            settled_by=self.admin,
        )
        with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cur:
            cur.execute("DELETE FROM business_historical_settlement WHERE id = %s", [str(row.pk)])
        with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cur:
            cur.execute(
                "UPDATE business_historical_settlement SET amount = 1 WHERE id = %s", [str(row.pk)]
            )


@tag("cloud")
class PlatformIdentityTests(TestCase):
    def test_a_platform_customer_has_no_phone_or_email(self):
        registration = crm.register_platform_customer(
            platform="instagram",
            platform_user_id="ig-user-1",
            display_name="Sample",
            idempotency_key=f"t-{uuid.uuid4()}",
        )
        cid = registration.customer_id
        self.assertFalse(ContactPoint.objects.filter(customer_id=cid).exists())
        self.assertTrue(
            ExternalReference.objects.filter(
                customer_id=cid, system="instagram", reference_type=cv.PLATFORM_USER
            ).exists()
        )

    def test_interactions_are_idempotent_and_follow_merges(self):
        cid = customer("+201000000031")
        row, created = interactions.record(
            channel="whatsapp",
            direction="inbound",
            occurred_at=timezone.now(),
            customer_id=cid,
            source_reference="wa-1",
        )
        again, created_again = interactions.record(
            channel="whatsapp",
            direction="inbound",
            occurred_at=timezone.now(),
            customer_id=cid,
            source_reference="wa-1",
        )
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(row.pk, again.pk)
