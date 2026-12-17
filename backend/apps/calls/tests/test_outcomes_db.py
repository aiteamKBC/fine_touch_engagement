"""Call outcomes, lead capture and lead-to-checkout continuity (B036 / T023): database-backed
tests (tag `cloud`).

They create and roll back synthetic records, so they run only against an isolated test database
(`FTEC_TEST_DATABASE_URL`). Under the owner decision of 2026-12-12 none exists: these tests are
BLOCKED and the test runner refuses to run them against the shared Neon database. All data below
is fictional.
"""

import threading
from datetime import timedelta

from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, tag
from django.urls import reverse
from django.utils import timezone

from apps.accounts.roles import AGENT
from apps.accounts.tests.test_phase2_db import make_user
from apps.calls import dispositions as d
from apps.calls import lifecycle as lc
from apps.calls import services
from apps.calls.models import Call, CallEvent, CallOutcome
from apps.calls.tests.test_operations_db import signed_in_client
from apps.crm import services as crm_services
from apps.crm import vocabulary as crm_v
from apps.crm.models import ContactPoint, Customer, LifecycleTransition
from apps.leads.models import Opportunity

NUMBER = "+201000000000"
# A call recorded under a provider code other than the test adapter, as a real network call
# would be (isolated test database only). Test-adapter calls never reach the directory.
NETWORK = "network-under-test"


def ended_call(agent, number=NUMBER, status=lc.COMPLETED, provider=NETWORK):
    now = timezone.now()
    answered = now - timedelta(minutes=3) if status == lc.COMPLETED else None
    return Call.objects.create(
        direction=lc.INBOUND,
        status=status,
        from_e164=number,
        agent=agent,
        provider=provider,
        started_at=now - timedelta(minutes=4),
        answered_at=answered,
        ended_at=now,
        end_reason=lc.REMOTE_HANGUP if status == lc.COMPLETED else lc.CALLER_ABANDONED,
    )


@tag("cloud")
class OutcomeFlowTests(TestCase):
    def setUp(self):
        self.agent = make_user("agent@example.com", AGENT)
        self.client = signed_in_client("agent@example.com")

    def post(self, call, **body):
        url = reverse("calls:agent-call-outcome", kwargs={"call_id": call.pk})
        return self.client.post(url, body, format="json")

    def test_unknown_caller_is_unidentified_and_not_created(self):
        call = ended_call(self.agent)
        url = reverse("calls:agent-call-customer", kwargs={"call_id": call.pk})
        self.assertEqual(
            self.client.get(url).json(),
            {"identified": False, "state": "unidentified", "customer": None},
        )
        self.assertEqual(Customer.objects.count(), 0)

    def test_save_as_lead_creates_customer_and_opportunity(self):
        call = ended_call(self.agent)
        response = self.post(
            call, outcome=d.INTERESTED, full_name="Sample Caller", interest_summary="Sofas"
        )
        self.assertEqual(response.status_code, 201)
        body = response.json()["outcome"]
        customer = Customer.objects.get()
        self.assertEqual(
            (body["customer_reference"], body["registration"], body["customer_created"]),
            (f"crm:{customer.pk}", "registered", True),
        )
        self.assertEqual(customer.lifecycle_stage, crm_v.STAGE_LEAD)
        self.assertEqual(customer.source_reference, f"call:{call.pk}")
        opportunity = Opportunity.objects.get()
        self.assertEqual((opportunity.owner, opportunity.origin_call), (self.agent, call))
        self.assertEqual(body["opportunity_id"], str(opportunity.pk))
        # Identified on the next call from the same number.
        again = ended_call(self.agent)
        url = reverse("calls:agent-call-customer", kwargs={"call_id": again.pk})
        self.assertEqual(self.client.get(url).json()["customer"]["reference"], f"crm:{customer.pk}")

    def test_test_call_lead_is_kept_but_never_registered(self):
        call = ended_call(self.agent, provider="simulated")
        response = self.post(call, outcome=d.INTERESTED, full_name="Sample Caller")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["outcome"]["registration"], "not_registered_test")
        self.assertEqual(Customer.objects.count(), 0)
        opportunity = Opportunity.objects.get()
        self.assertTrue(opportunity.is_test)
        self.assertIsNone(opportunity.customer_id)

    def test_close_without_saving_preserves_call_and_creates_nobody(self):
        call = ended_call(self.agent)
        before = (Call.objects.filter(pk=call.pk).values().get(), CallEvent.objects.count())
        response = self.post(call, outcome=d.CLOSED_WITHOUT_SAVING, note="Wrong number")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(Customer.objects.count(), 0)
        self.assertEqual(Opportunity.objects.count(), 0)
        after = (Call.objects.filter(pk=call.pk).values().get(), CallEvent.objects.count())
        self.assertEqual(before, after)

    def test_existing_customer_keeps_id_and_is_not_downgraded(self):
        existing = crm_services.resolve_customer_by_phone(phone=NUMBER, full_name="Known Customer")
        crm_services.advance_lifecycle_stage(
            existing.customer_id, to_stage=crm_v.STAGE_PROSPECT, reason="qualified"
        )
        call = ended_call(self.agent)
        response = self.post(call, outcome=d.INTERESTED, full_name="Another Spelling")
        body = response.json()["outcome"]
        self.assertEqual(
            (body["customer_reference"], body["customer_created"]),
            (f"crm:{existing.customer_id}", False),
        )
        customer = Customer.objects.get()
        self.assertEqual(
            (customer.full_name, customer.lifecycle_stage),
            ("Known Customer", crm_v.STAGE_PROSPECT),
        )

    def test_wants_to_order_qualifies_as_prospect_without_purchase(self):
        call = ended_call(self.agent)
        self.post(call, outcome=d.WANTS_TO_ORDER, full_name="Sample Caller")
        customer = Customer.objects.get()
        self.assertEqual(customer.lifecycle_stage, crm_v.STAGE_PROSPECT)
        self.assertEqual(
            list(LifecycleTransition.objects.values_list("to_stage", "reason")),
            [(crm_v.STAGE_LEAD, "created"), (crm_v.STAGE_PROSPECT, "call_wants_to_order")],
        )

    def test_retry_and_conflicting_outcome(self):
        call = ended_call(self.agent)
        first = self.post(call, outcome=d.INTERESTED, full_name="Sample Caller")
        retry = self.post(call, outcome=d.INTERESTED, full_name="Sample Caller")
        self.assertEqual((first.status_code, retry.status_code), (201, 200))
        self.assertEqual(Customer.objects.count(), 1)
        self.assertEqual(Opportunity.objects.count(), 1)
        self.assertEqual(self.post(call, outcome=d.NOT_INTERESTED).status_code, 409)

    def test_other_agents_call_is_not_found(self):
        other = make_user("other.agent@example.com", AGENT)
        call = ended_call(other)
        self.assertEqual(self.post(call, outcome=d.CLOSED_WITHOUT_SAVING).status_code, 404)
        url = reverse("calls:agent-call-customer", kwargs={"call_id": call.pk})
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertFalse(CallOutcome.objects.exists())

    def test_lead_then_guest_checkout_uses_the_same_customer(self):
        """B036 §9: a lead saved on a call is resolved, not duplicated, at website checkout."""
        call = ended_call(self.agent)
        self.post(call, outcome=d.INTERESTED, full_name="Sample Caller")
        lead = Customer.objects.get()
        checkout = crm_services.resolve_customer_by_phone(
            phone="0020 100 000 0000", full_name="Website Spelling", idempotency_key="order-77-try1"
        )
        self.assertEqual((checkout.customer_id, checkout.created), (lead.pk, False))
        self.assertEqual(Customer.objects.count(), 1)
        self.assertEqual(ContactPoint.objects.count(), 1)
        self.assertEqual(CallOutcome.objects.get().customer_id, lead.pk)


@tag("cloud")
class OutcomeConcurrencyTests(TransactionTestCase):
    def test_concurrent_outcome_requests_record_one_outcome_and_one_customer(self):
        agent = make_user("agent@example.com", AGENT)
        call = ended_call(agent)
        barrier = threading.Barrier(3)
        errors = []

        def run():
            try:
                barrier.wait(timeout=10)
                services.record_call_outcome(
                    agent, call.pk, outcome=d.INTERESTED, full_name="Sample Caller"
                )
            except Exception as exc:  # collected for assertions
                errors.append(exc)
            finally:
                close_old_connections()

        threads = [threading.Thread(target=run) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertEqual(CallOutcome.objects.count(), 1)
        self.assertEqual(Customer.objects.count(), 1)
        self.assertEqual(Opportunity.objects.count(), 1)
