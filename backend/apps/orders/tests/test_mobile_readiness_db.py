"""Database-backed scenarios of the mobile backend readiness fixes (tag `cloud`, 2026-12-31).

Synthetic data only; run only against an isolated, disposable test database. Covered: request
keys bound to their content through the creation audit event (CORE-09), concurrent duplicates
returning the first record (CORE-08), voiding a payment that open refunds depend on (CORE-07),
saved amounts kept on edit (CORE-06) and per-currency totals (CORE-05)."""

import threading
import uuid
from decimal import Decimal

from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings, tag

from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.accounts.tests.test_phase2_db import make_user
from apps.audit.models import AuditEvent
from apps.business import selectors
from apps.core import idempotency
from apps.core.errors import Conflict
from apps.orders import payments, services
from apps.orders import vocabulary as v
from apps.orders.models import Payment, Refund
from apps.orders.tests.test_native_sales_db import customer, key, order_data


@tag("cloud")
class RequestKeyContentTests(TestCase):
    def setUp(self):
        self.admin = make_user("keys@example.com", SUPER_ADMIN)
        self.customer_id = customer("+201000000191")

    def test_a_document_key_is_bound_to_its_content(self):
        data = order_data(self.customer_id)
        order, created = services.create_order(self.admin, data)
        self.assertTrue(created)
        event = AuditEvent.objects.get(action="orders.order_created", target_id=str(order.pk))
        self.assertIn(idempotency.DIGEST_KEY, event.metadata)
        self.assertEqual(services.create_order(self.admin, dict(data)), (order, False))
        changed = {**data, "lines": [{**data["lines"][0], "quantity": 2}]}
        with self.assertRaises(Conflict) as ctx:
            services.create_order(self.admin, changed)
        self.assertEqual(ctx.exception.code, "idempotency_conflict")

    def test_payment_and_refund_keys_are_bound_to_their_content(self):
        order, _ = services.create_order(self.admin, order_data(self.customer_id))
        pay = {"request_key": key(), "amount": Decimal("500.00"), "method": v.METHOD_CASH}
        payment, created = payments.record_payment(self.admin, order.pk, pay)
        self.assertTrue(created)
        self.assertEqual(payments.record_payment(self.admin, order.pk, dict(pay)), (payment, False))
        with self.assertRaises(Conflict) as ctx:
            payments.record_payment(self.admin, order.pk, {**pay, "amount": Decimal("400.00")})
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        refund = {
            "request_key": key(),
            "amount": Decimal("100.00"),
            "method": v.METHOD_CASH,
            "reason": "Damaged leg",
        }
        first, created = payments.request_refund(self.admin, order.pk, refund)
        self.assertTrue(created)
        self.assertEqual(
            payments.request_refund(self.admin, order.pk, dict(refund)), (first, False)
        )
        with self.assertRaises(Conflict):
            payments.request_refund(self.admin, order.pk, {**refund, "amount": Decimal("90.00")})
        self.assertEqual(Payment.objects.filter(order=order).count(), 1)
        self.assertEqual(Refund.objects.filter(order=order).count(), 1)


@tag("cloud")
class VoidWithOpenRefundsTests(TestCase):
    def setUp(self):
        self.admin = make_user("void@example.com", SUPER_ADMIN)
        self.order, _ = services.create_order(self.admin, order_data(customer("+201000000192")))

    def test_open_refunds_keep_their_payment(self):
        payment, _ = payments.record_payment(
            self.admin,
            self.order.pk,
            {"request_key": key(), "amount": Decimal("500.00"), "method": v.METHOD_CASH},
        )
        refund, _ = payments.request_refund(
            self.admin,
            self.order.pk,
            {"request_key": key(), "amount": Decimal("200"), "method": "cash", "reason": "x"},
        )
        with self.assertRaises(Conflict) as ctx:
            payments.void_payment(self.admin, payment.pk, reason="Entered twice")
        self.assertEqual(ctx.exception.fields, {"payment": ["open_refunds_exceed_payments"]})
        payment.refresh_from_db()
        self.assertIsNone(payment.voided_at)
        # A corrected replacement that still covers the refund is accepted in the same step.
        voided, corrected = payments.void_payment(
            self.admin,
            payment.pk,
            reason="Wrong amount",
            replacement={"request_key": key(), "amount": Decimal("450"), "method": "cash"},
        )
        self.assertIsNotNone(voided.voided_at)
        self.assertEqual(corrected.amount, Decimal("450.00"))
        # Once the refund is cancelled, the payment can be voided outright.
        payments.transition_refund(self.admin, refund.pk, status=v.REFUND_CANCELLED, reason="No")
        payments.void_payment(self.admin, corrected.pk, reason="Not received")


@tag("cloud")
@override_settings(FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT=50)
class SavedAmountsOnEditTests(TestCase):
    def setUp(self):
        self.admin = make_user("edit-admin@example.com", SUPER_ADMIN)
        self.agent = make_user("edit-agent@example.com", AGENT)
        data = order_data(
            customer("+201000000193"),
            responsible_id=self.agent.pk,
            discount_amount=Decimal("50"),
            lines=[
                {
                    "title": "Custom dining table",
                    "quantity": 1,
                    "unit_price": Decimal("1000"),
                    "discount_amount": Decimal("100"),
                }
            ],
        )
        self.quotation, _ = services.create_quotation(self.admin, data)
        self.order, _ = services.create_order(self.admin, {**data, "request_key": key()})

    def test_editing_notes_keeps_the_saved_amounts(self):
        before = (self.quotation.total, self.quotation.discount_total)
        updated = services.update_quotation(
            self.agent, self.quotation.pk, {"expected_version": 1, "notes": "Call after 5"}
        )
        self.assertEqual((updated.total, updated.discount_total), before)
        self.assertEqual(updated.lines.count(), 1)

    def test_resending_unchanged_lines_needs_no_discount_authority(self):
        # The web form always resends the lines; an employee without discount or price authority
        # can still change the notes of a document an authorised employee priced.
        lines = [
            {
                "title": "Custom dining table",
                "quantity": 1,
                "unit_price": Decimal("1000.00"),
                "discount_amount": Decimal("100.00"),
            }
        ]
        order = services.update_order(
            self.agent,
            self.order.pk,
            {
                "expected_version": 1,
                "lines": lines,
                "discount_amount": Decimal("50.00"),
                "delivery_charge": Decimal("100.00"),
                "notes": "Second floor",
            },
        )
        self.assertEqual(order.total, Decimal("950.00"))
        self.assertEqual(order.notes, "Second floor")


@tag("cloud")
class CurrencyTotalsSqlTests(TestCase):
    def test_payment_list_and_dashboard_queries_run(self):
        admin = make_user("cur@example.com", SUPER_ADMIN)
        order, _ = services.create_order(admin, order_data(customer("+201000000194")))
        payments.record_payment(
            admin, order.pk, {"request_key": key(), "amount": Decimal("10"), "method": "cash"}
        )
        result = selectors.payments(
            channel=None, source="all", date_from=None, date_to=None, basis="all"
        )
        totals = result["list_totals"]
        self.assertEqual(totals["currency"], "EGP")
        self.assertEqual([row["currency"] for row in totals["by_currency"]], ["EGP"])
        dashboard = selectors.dashboard(channel=None, date_from=None, date_to=None)
        self.assertIn("order_currencies", dashboard["totals"])
        self.assertNotIn("currency_mixed", str(dashboard["totals"].get("incomplete")))


@tag("cloud")
class ConcurrentDuplicatePaymentTests(TransactionTestCase):
    """CORE-08: two simultaneous submissions with the same key for the full balance. Before the
    fix the second waited for the order lock and then failed with `exceeds_balance`."""

    def _fixture_teardown(self):
        # The ledger is append-only (database triggers); the disposable database is dropped
        # after the run, so nothing is flushed here.
        return None

    def test_both_submissions_return_the_same_payment(self):
        admin = make_user(f"race-{uuid.uuid4().hex[:6]}@example.com", SUPER_ADMIN)
        order, _ = services.create_order(admin, order_data(customer("+201000000195")))
        data = {"request_key": key(), "amount": order.total, "method": v.METHOD_CASH}
        for _round in range(3):
            data = {**data, "request_key": key()}
            barrier = threading.Barrier(4)
            results, errors = [], []

            def submit(data=data, barrier=barrier, results=results, errors=errors):
                try:
                    barrier.wait()
                    results.append(payments.record_payment(admin, order.pk, dict(data)))
                except Exception as error:  # noqa: BLE001 - reported below
                    errors.append(error)
                finally:
                    connection.close()

            threads = [threading.Thread(target=submit) for _ in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            if _round == 0:
                self.assertEqual(errors, [])
                self.assertEqual(len({str(p.pk) for p, _created in results}), 1)
                self.assertEqual(sum(1 for _p, created in results if created), 1)
                payment = results[0][0]
            else:
                # The balance is now fully paid: a new key is refused for every submission,
                # never a server error.
                self.assertEqual(results, [])
                self.assertTrue(all(getattr(e, "code", "") == "invalid_payment" for e in errors))
        self.assertEqual(
            list(Payment.objects.filter(order=order).values_list("pk", flat=True)), [payment.pk]
        )
