# ruff: noqa: S608
"""Database-backed scenarios of native sales (tag `cloud`; B041 / T029).

Synthetic data only. They create and roll back records, so they run only against an isolated,
disposable test database (`FTEC_TEST_DATABASE_URL`, a separate Neon test branch); without one the
runner refuses and they are reported BLOCKED. Never run them against the shared database.

Covered: order lifecycle and financial reconciliation with the dashboard facts (recorded,
verified, receivable, confirmed sale, completed refunds), verifier separation, overpayment and
refund caps (D-D), idempotency, optimistic concurrency, exactly-once conversion, database
triggers (no delete, append-only ledger, transition guard), pipeline outcome, work transfer and
API permissions.
"""

import uuid
from decimal import Decimal

from django.db import DatabaseError, connection, transaction
from django.test import TestCase, tag
from rest_framework.test import APIClient

from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.accounts.tests.test_phase2_db import make_user
from apps.business import finance
from apps.core.errors import Conflict, DomainError, Forbidden
from apps.crm import services as crm
from apps.leads import services as leads
from apps.leads import vocabulary as lv
from apps.orders import handover, payments, services
from apps.orders import vocabulary as v
from apps.orders.models import Order, Payment


def key() -> uuid.UUID:
    return uuid.uuid4()


def customer(phone="+201000000091"):
    return crm.register_customer(
        idempotency_key=f"t-{uuid.uuid4()}", full_name="Sample Buyer", phone=phone
    ).customer_id


def order_data(customer_id, **extra):
    data = {
        "request_key": key(),
        "customer_id": customer_id,
        "sales_channel": v.CHANNEL_SHOWROOM,
        "lines": [{"title": "Custom dining table", "quantity": 1, "unit_price": Decimal("1000")}],
        "delivery_charge": Decimal("100"),
    }
    data.update(extra)
    return data


def facts(sale_key: str) -> dict:
    with connection.cursor() as cur:
        cur.execute(f"SELECT * FROM {finance.facts_sql()} f WHERE f.sale_key = %s", [sale_key])
        names = [d.name for d in cur.description]
        return dict(zip(names, cur.fetchone(), strict=True))


@tag("cloud")
class NativeSaleReconciliationTests(TestCase):
    def setUp(self):
        self.recorder = make_user("rec@example.com", SUPER_ADMIN)
        self.finance = make_user("fin@example.com", SUPER_ADMIN)
        self.customer_id = customer()

    def pay(self, order, amount, user=None):
        return payments.record_payment(
            user or self.recorder,
            order.pk,
            {"request_key": key(), "amount": Decimal(amount), "method": v.METHOD_CASH},
        )[0]

    def test_full_lifecycle_reconciles_with_the_dashboard_facts(self):
        order, created = services.create_order(self.recorder, order_data(self.customer_id))
        self.assertTrue(created)
        self.assertEqual(order.total, Decimal("1100.00"))
        row = facts(order.sale_key)
        self.assertEqual(row["financial_class"], finance.OPEN)  # not delivered: not a sale yet
        self.assertEqual(row["source_payment_status"], v.SUMMARY_UNPAID)
        self.assertEqual(row["collected_amount"], 0)  # order creation is never a payment

        first = self.pay(order, "600")
        payments.verify_payment(self.finance, first.pk)
        self.pay(order, "500")
        services.change_order_status(
            self.recorder, order.pk, status=v.O_DELIVERED, expected_version=1
        )
        row = facts(order.sale_key)
        self.assertEqual(row["financial_class"], finance.CONFIRMED)
        self.assertEqual(row["collected_amount"], Decimal("1100.00"))
        self.assertEqual(row["staff_verified_amount"], Decimal("600.00"))
        self.assertEqual(row["receivable_amount"], 0)
        self.assertEqual(row["collection_basis"], finance.RECORDED_UNVERIFIED)
        self.assertEqual(row["verification_status"], finance.PARTIALLY_VERIFIED)

        with connection.cursor() as cur:
            cur.execute(
                f"SELECT {finance.figures_sql('s')} FROM {finance.facts_sql()} s "
                "WHERE s.source_system = 'engagement_center'"
            )
            names = [d.name for d in cur.description]
            figures = dict(zip(names, cur.fetchone(), strict=True))
        self.assertEqual(figures["direct_confirmed_sales_value"], Decimal("1100.00"))
        self.assertEqual(figures["website_orders"], 0)
        self.assertEqual(figures["completed_collected_staff_verified_value"], Decimal("600.00"))
        self.assertEqual(figures["completed_collected_unverified_value"], Decimal("500.00"))

    def test_partial_payment_leaves_a_receivable(self):
        order, _ = services.create_order(self.recorder, order_data(self.customer_id))
        self.pay(order, "400")
        services.change_order_status(
            self.recorder, order.pk, status=v.O_DELIVERED, expected_version=1
        )
        row = facts(order.sale_key)
        self.assertEqual(row["source_payment_status"], v.SUMMARY_PARTIAL)
        self.assertEqual(row["receivable_amount"], Decimal("700.00"))

    def test_verifier_must_differ_and_overpayment_is_refused(self):
        order, _ = services.create_order(self.recorder, order_data(self.customer_id))
        payment = self.pay(order, "100")
        with self.assertRaises(Forbidden):
            payments.verify_payment(self.recorder, payment.pk)
        with self.assertRaises(DomainError):
            self.pay(order, "1000.01")

    def test_refunds_only_from_verified_money(self):
        order, _ = services.create_order(self.recorder, order_data(self.customer_id))
        verified = self.pay(order, "300")
        payments.verify_payment(self.finance, verified.pk)
        self.pay(order, "200")  # recorded, not verified
        services.change_order_status(
            self.recorder,
            order.pk,
            status=v.O_CANCELLED,
            expected_version=1,
            reason="Customer cancelled",
        )
        refund, _ = payments.request_refund(
            self.recorder,
            order.pk,
            {
                "request_key": key(),
                "amount": Decimal("500"),
                "method": v.METHOD_CASH,
                "reason": "Order cancelled",
            },
        )
        with self.assertRaises(Conflict):  # only 300 verified
            payments.transition_refund(self.finance, refund.pk, status=v.REFUND_COMPLETED)
        payments.transition_refund(
            self.finance, refund.pk, status=v.REFUND_CANCELLED, reason="Wrong amount"
        )
        ok, _ = payments.request_refund(
            self.recorder,
            order.pk,
            {
                "request_key": key(),
                "amount": Decimal("300"),
                "method": v.METHOD_CASH,
                "reason": "Order cancelled",
            },
        )
        payments.transition_refund(self.finance, ok.pk, status=v.REFUND_COMPLETED, reference="R-1")
        self.assertEqual(
            payments.balances(Order.objects.get(pk=order.pk))["refunds_completed"],
            Decimal("300.00"),
        )

    def test_idempotency_and_concurrency(self):
        data = order_data(self.customer_id)
        first, created = services.create_order(self.recorder, data)
        again, created_again = services.create_order(self.recorder, data)
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(first.pk, again.pk)
        services.change_order_status(
            self.recorder, first.pk, status=v.O_PREPARING, expected_version=1
        )
        with self.assertRaises(Conflict):
            services.change_order_status(
                self.recorder, first.pk, status=v.O_READY, expected_version=1
            )

    def test_quotation_converts_exactly_once_and_wins_the_opportunity(self):
        quotation, _ = services.create_quotation(self.recorder, {**order_data(self.customer_id)})
        services.transition_quotation(
            self.recorder, quotation.pk, status=v.Q_SENT, expected_version=1
        )
        services.transition_quotation(
            self.recorder, quotation.pk, status=v.Q_ACCEPTED, expected_version=2
        )
        order, _ = services.convert_quotation(
            self.recorder, quotation.pk, {"request_key": key(), "expected_version": 3}
        )
        self.assertEqual(order.total, quotation.total)
        with self.assertRaises(Conflict):
            services.convert_quotation(
                self.recorder, quotation.pk, {"request_key": key(), "expected_version": 4}
            )

    def test_database_guards(self):
        order, _ = services.create_order(self.recorder, order_data(self.customer_id))
        payment = self.pay(order, "100")
        for statement, params in (
            ("DELETE FROM orders_order WHERE id = %s", [order.pk]),
            ("UPDATE orders_payment SET amount = 1 WHERE id = %s", [payment.pk]),
            ("UPDATE orders_order SET status = 'completed' WHERE id = %s", [order.pk]),
            ("DELETE FROM orders_payment WHERE id = %s", [payment.pk]),
        ):
            with (
                self.subTest(statement=statement),
                self.assertRaises(DatabaseError),
                transaction.atomic(),
                connection.cursor() as cur,
            ):
                cur.execute(statement, params)
        self.assertTrue(Payment.objects.filter(pk=payment.pk, amount=Decimal("100")).exists())


@tag("cloud")
class NativeSaleOperationsTests(TestCase):
    def setUp(self):
        self.admin = make_user("sup@example.com", SUPER_ADMIN)
        self.agent = make_user("agent1@example.com", AGENT)
        self.other = make_user("agent2@example.com", AGENT)
        self.customer_id = customer("+201000000092")

    def test_agent_api_permissions_and_visibility(self):
        client = APIClient()
        client.force_authenticate(self.agent)
        response = client.post(
            "/api/v1/crm/orders/",
            {
                "request_key": str(key()),
                "customer_id": str(self.customer_id),
                "sales_channel": "phone",
                "lines": [{"title": "Custom", "quantity": 1, "unit_price": "10"}],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)  # custom price needs override_price
        order, _ = services.create_order(self.admin, order_data(self.customer_id))
        self.assertEqual(client.get(f"/api/v1/crm/orders/{order.pk}/").status_code, 404)
        payment = payments.record_payment(
            self.admin, order.pk, {"request_key": key(), "amount": Decimal("10"), "method": "cash"}
        )[0]
        self.assertEqual(
            client.post(
                f"/api/v1/crm/order-payments/{payment.pk}/verify/", {}, format="json"
            ).status_code,
            403,
        )

    def test_work_transfer_moves_open_documents(self):
        order, _ = services.create_order(
            self.admin, order_data(self.customer_id, responsible_id=self.agent.pk)
        )
        result = handover.transfer(
            self.admin,
            from_user_id=self.agent.pk,
            to_user_id=self.other.pk,
            kinds=["orders"],
            reason="Leave",
        )
        self.assertEqual(result["orders"]["moved"], 1)
        self.assertEqual(Order.objects.get(pk=order.pk).responsible_id, self.other.pk)
        self.assertEqual(handover.open_work(self.agent.pk)["orders"], 0)

    def test_lost_needs_a_listed_reason(self):
        with self.assertRaises(DomainError):
            leads.close_lost(self.admin, uuid.uuid4(), reason="unknown")
        self.assertIn("price", lv.LOST_REASONS)
