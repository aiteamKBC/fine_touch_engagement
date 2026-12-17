"""Historical sales import (B037 / T024): database-backed tests (tag `cloud`).

These execute the import against a database: staging, CRM customer resolution, sales, lifecycle
evidence, reconciliation, idempotent re-runs, overlap handling and the delete guards. They create
and roll back synthetic records, so they run only on an isolated test database
(`FTEC_TEST_DATABASE_URL`). None exists (owner decision 2026-12-12): they are BLOCKED, the runner
refuses to run them against the shared Neon database, and the real import must not run before
they pass on an approved isolated database. Fictional data only.
"""

from django.db import DatabaseError, transaction
from django.test import TestCase, tag

from apps.crm import services as crm_services
from apps.crm import vocabulary as crm_v
from apps.crm.models import Customer, LifecycleTransition
from apps.sales_history import services
from apps.sales_history import vocabulary as v
from apps.sales_history.models import ImportBatch, ReconciliationLine, Sale, SourceRow
from apps.sales_history.tests.test_offline import TempLocal, feb_workbook


def run(folder, label="test batch"):
    prepared = services.prepare(folder, country_policy="EG")
    return prepared, services.execute(prepared, label=label, expected_digest=prepared.plan.digest)


@tag("cloud")
class ImportExecutionTests(TestCase):
    def test_import_creates_customers_sales_and_staging(self):
        with TempLocal() as folder:
            feb_workbook(folder)
            prepared, batch = run(folder)
        self.assertEqual(batch.status, v.BATCH_COMPLETED)
        self.assertEqual(SourceRow.objects.count(), len(prepared.plan.decisions))  # every row kept
        self.assertEqual(Sale.objects.count(), 4)
        self.assertEqual(Customer.objects.count(), 3)  # one per phone number
        self.assertTrue(
            all(c.source_system == crm_v.SOURCE_HISTORICAL_IMPORT for c in Customer.objects.all())
        )
        self.assertEqual(Sale.objects.filter(customer__contacts__value="+201000000001").count(), 2)
        review = SourceRow.objects.filter(resolution=v.RES_NEEDS_REVIEW)
        self.assertEqual(
            set(review.values_list("resolution_reason", flat=True)),
            {v.REVIEW_PHONE_MISSING, v.REVIEW_NO_CUSTOMER},
        )

    def test_reconciliation_has_no_unexplained_difference(self):
        with TempLocal() as folder:
            feb_workbook(folder)
            _, batch = run(folder)
        lines = ReconciliationLine.objects.filter(batch=batch, source_file__isnull=True)
        totals = {line.metric: line for line in lines}
        self.assertEqual(totals["total_amount"].source_value, 4500)
        self.assertTrue(all(line.difference == 0 for line in lines))

    def test_rerun_is_idempotent(self):
        with TempLocal() as folder:
            feb_workbook(folder)
            run(folder, "first")
            counts = (Customer.objects.count(), Sale.objects.count(), SourceRow.objects.count())
            _, second = run(folder, "second")
        self.assertEqual(
            (Customer.objects.count(), Sale.objects.count(), SourceRow.objects.count()), counts
        )
        self.assertEqual(second.statistics["execution"]["sales_imported"], 0)
        self.assertEqual(second.statistics["execution"]["already_imported"], 4)

    def test_overlapping_workbook_adds_nothing(self):
        with TempLocal() as folder:
            feb_workbook(folder)
            run(folder, "first")
            feb_workbook(folder, name="FEB - 2026 (copy).xlsx")
            run(folder, "with copy")
        self.assertEqual(Sale.objects.count(), 4)
        self.assertEqual(SourceRow.objects.filter(resolution=v.RES_DUPLICATE).count(), 5)

    def test_existing_customer_is_reused_unchanged(self):
        existing = crm_services.resolve_customer_by_phone(
            phone="+201000000001", full_name="Website Name"
        )
        with TempLocal() as folder:
            feb_workbook(folder)
            run(folder)
        customer = Customer.objects.get(pk=existing.customer_id)
        self.assertEqual(customer.full_name, "Website Name")
        self.assertEqual(customer.source_system, crm_v.SOURCE_ENGAGEMENT_CENTER)
        self.assertEqual(Sale.objects.filter(customer=customer).count(), 2)

    def test_lifecycle_from_confirmed_paid_sales_only(self):
        with TempLocal() as folder:
            feb_workbook(folder)
            run(folder)
        repeat = Customer.objects.get(contacts__value="+201000000001")
        returned = Customer.objects.get(contacts__value="+201100000003")
        self.assertEqual(repeat.lifecycle_stage, crm_v.STAGE_REPEAT_CUSTOMER)  # two paid sales
        self.assertEqual(returned.lifecycle_stage, crm_v.STAGE_LEAD)  # returned only: no purchase
        transition = LifecycleTransition.objects.get(
            customer=repeat, to_stage=crm_v.STAGE_REPEAT_CUSTOMER
        )
        self.assertEqual(transition.reason, "historical_purchase")
        self.assertTrue(transition.evidence_reference.startswith("sales_history:batch:"))

    def test_history_cannot_be_deleted(self):
        with TempLocal() as folder:
            feb_workbook(folder)
            run(folder)
        with self.assertRaises(DatabaseError), transaction.atomic():
            Sale.objects.all().delete()
        with self.assertRaises(DatabaseError), transaction.atomic():
            SourceRow.objects.all().delete()

    def test_changed_plan_writes_nothing(self):
        with TempLocal() as folder:
            feb_workbook(folder)
            prepared = services.prepare(folder, country_policy="EG")
            with self.assertRaises(services.PlanMismatch):
                services.execute(prepared, label="x", expected_digest="0" * 64)
        self.assertFalse(ImportBatch.objects.exists())
        self.assertFalse(Customer.objects.exists())

    def test_historical_operations_refuse_bad_evidence(self):
        customer = crm_services.resolve_historical_customer(
            phone="+201000000009", full_name="Sample"
        )
        from apps.core.errors import DomainError

        with self.assertRaises(DomainError):
            crm_services.record_historical_purchase(
                customer.customer_id, paid_purchases=1, evidence_reference="no-evidence"
            )
        with self.assertRaises(DomainError):
            crm_services.record_historical_purchase(
                customer.customer_id, paid_purchases=0, evidence_reference="sales_history:x"
            )
        self.assertEqual(
            Customer.objects.get(pk=customer.customer_id).lifecycle_stage, crm_v.STAGE_LEAD
        )
