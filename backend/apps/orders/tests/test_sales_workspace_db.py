"""Database-backed journeys of the unified sales workspace (tag `cloud`; B043 / T031).

Synthetic data only. They create and roll back records, so they run only against an isolated,
disposable test database (a separate Neon test branch); without one they are reported BLOCKED.
Never run them against the shared database.

Covered: new interested caller (Lead, no order), returning customer (stage kept, opportunity
continued), follow-up (one open follow-up per employee and customer), quotation, reservation,
direct order (no payment), reservation and quotation conversion (exactly once), no sale (lost,
stage kept), repeated submission, permissions and append-only triggers.
"""

import uuid
from datetime import timedelta
from decimal import Decimal

from django.db import DatabaseError, connection, transaction
from django.test import TestCase, tag
from django.utils import timezone

from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.accounts.tests.test_phase2_db import make_user
from apps.core.errors import Forbidden
from apps.crm import services as crm
from apps.crm.models import Customer
from apps.leads import vocabulary as lv
from apps.leads.models import Opportunity
from apps.orders import services, workspace
from apps.orders import vocabulary as v
from apps.orders.models import Order, Payment, SalesInteraction


def customer(phone):
    return crm.register_customer(
        idempotency_key=f"t-{uuid.uuid4()}", full_name="Sample Buyer", phone=phone
    ).customer_id


def custom_line(**extra):
    return {"title": "Custom wardrobe", "quantity": 1, "unit_price": Decimal("2000"), **extra}


def outcome(customer_id, name, **extra):
    return {
        "request_key": uuid.uuid4(),
        "customer_id": customer_id,
        "outcome": name,
        "sales_channel": v.CHANNEL_PHONE,
        "direction": "inbound",
        "notes": "Synthetic conversation",
        **extra,
    }


@tag("cloud")
class SalesWorkspaceJourneyTests(TestCase):
    def setUp(self):
        self.admin = make_user("ws-admin@example.com", SUPER_ADMIN)
        self.agent = make_user("ws-agent@example.com", AGENT)

    def stage(self, customer_id):
        return Customer.objects.get(pk=customer_id).lifecycle_stage

    def test_new_interested_caller_is_a_lead_without_any_order(self):
        cid = customer("+201000000301")
        row, created = workspace.save_outcome(
            self.admin, outcome(cid, "lead", lines=[{"title": "Corner sofa", "quantity": 1}])
        )
        self.assertTrue(created)
        self.assertEqual(self.stage(cid), "lead")
        self.assertEqual(row.opportunity.status, lv.OPEN)
        self.assertFalse(Order.objects.filter(customer_id=cid).exists())
        self.assertEqual(row.lines.count(), 1)
        self.assertIsNotNone(row.interaction_id)

    def test_returning_customer_continues_the_opportunity_and_keeps_the_stage(self):
        cid = customer("+201000000302")
        first, _ = workspace.save_outcome(self.admin, outcome(cid, "lead"))
        stage = self.stage(cid)
        second, _ = workspace.save_outcome(
            self.admin, outcome(cid, "lead", opportunity_id=first.opportunity_id)
        )
        self.assertEqual(second.opportunity_id, first.opportunity_id)
        self.assertEqual(Opportunity.objects.filter(customer_id=cid).count(), 1)
        self.assertEqual(self.stage(cid), stage)

    def test_follow_up_keeps_one_open_follow_up_per_employee_and_customer(self):
        cid = customer("+201000000303")
        due = timezone.now() + timedelta(days=2)
        workspace.save_outcome(self.admin, outcome(cid, "follow_up", follow_up_due_at=due))
        workspace.save_outcome(
            self.admin, outcome(cid, "follow_up", follow_up_due_at=due + timedelta(days=1))
        )
        open_follow_ups = Opportunity.objects.filter(
            customer_id=cid,
            owner=self.admin,
            status=lv.OPEN,
            follow_up_due_at__isnull=False,
            follow_up_done_at__isnull=True,
        )
        self.assertEqual(open_follow_ups.count(), 1)

    def test_direct_order_records_no_payment_and_repeats_safely(self):
        cid = customer("+201000000304")
        data = outcome(cid, "order", lines=[custom_line()])
        row, created = workspace.save_outcome(self.admin, data)
        again, created_again = workspace.save_outcome(self.admin, data)
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(again.pk, row.pk)
        self.assertEqual(Order.objects.filter(customer_id=cid).count(), 1)
        self.assertFalse(Payment.objects.filter(order=row.order).exists())
        self.assertEqual(row.order.status, v.O_CONFIRMED)

    def test_reservation_converts_into_one_order(self):
        cid = customer("+201000000305")
        reservation_row, _ = workspace.save_outcome(
            self.admin,
            outcome(
                cid,
                "reservation",
                lines=[custom_line()],
                reservation_status=v.R_CONFIRMED,
                reserved_until=timezone.now() + timedelta(days=3),
            ),
        )
        reservation = reservation_row.reservation
        convert = {"kind": "reservation", "id": reservation.pk, "expected_version": 1}
        row, _ = workspace.save_outcome(self.admin, outcome(cid, "order", convert=convert))
        self.assertTrue(row.converted)
        self.assertEqual(row.order.reservation_id, reservation.pk)
        with self.assertRaises(services.DocumentConverted):
            workspace.save_outcome(self.admin, outcome(cid, "order", convert=convert))

    def test_sent_quotation_is_accepted_and_converted_once(self):
        cid = customer("+201000000306")
        quotation_row, _ = workspace.save_outcome(
            self.admin, outcome(cid, "quotation", lines=[custom_line()])
        )
        quotation = services.transition_quotation(
            self.admin, quotation_row.quotation_id, status=v.Q_SENT, expected_version=1
        )
        row, _ = workspace.save_outcome(
            self.admin,
            outcome(
                cid,
                "order",
                convert={
                    "kind": "quotation",
                    "id": quotation.pk,
                    "expected_version": quotation.version,
                    "record_acceptance": True,
                },
            ),
        )
        self.assertEqual(row.order.quotation_id, quotation.pk)
        self.assertEqual(Order.objects.filter(quotation_id=quotation.pk).count(), 1)

    def test_no_sale_closes_lost_and_keeps_a_customers_stage(self):
        cid = customer("+201000000307")
        workspace.save_outcome(self.admin, outcome(cid, "order", lines=[custom_line()]))
        stage = self.stage(cid)
        row, _ = workspace.save_outcome(self.admin, outcome(cid, "no_sale", lost_reason="price"))
        self.assertEqual(row.opportunity.status, lv.LOST)
        self.assertEqual(self.stage(cid), stage)

    def test_agent_without_document_rights_cannot_create_documents(self):
        agent = make_user("ws-limited@example.com", AGENT)
        cid = customer("+201000000308")
        if agent.has_perm("orders.manage_orders"):
            self.skipTest("the seeded agent role holds orders.manage_orders")
        with self.assertRaises(Forbidden):
            workspace.save_outcome(agent, outcome(cid, "order", lines=[custom_line()]))

    def test_workspace_rows_are_append_only(self):
        cid = customer("+201000000309")
        row, _ = workspace.save_outcome(self.admin, outcome(cid, "lead"))
        with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cur:
            cur.execute("UPDATE orders_sales_interaction SET notes = 'x' WHERE id = %s", [row.pk])
        with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cur:
            cur.execute("DELETE FROM orders_sales_interaction WHERE id = %s", [row.pk])
        self.assertTrue(SalesInteraction.objects.filter(pk=row.pk).exists())
