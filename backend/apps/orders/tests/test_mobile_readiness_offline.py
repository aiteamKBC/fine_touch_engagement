"""Offline checks of the mobile backend readiness fixes (2026-12-31): request-key fingerprints
(CORE-09, 5B-B04), duplicates that committed while waiting for a lock (CORE-08), payment voiding
with open refunds (CORE-07), saved prices on edit (CORE-06) and currency totals (CORE-05).
No database is used (SimpleTestCase); the database-backed behaviour is in the *_db tests."""

import contextlib
import uuid
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase
from django.utils import timezone

from apps.business import finance, selectors
from apps.core import idempotency
from apps.core.errors import Conflict, DomainError
from apps.orders import payments, pricing, services
from apps.orders import permissions as p
from apps.orders.tests.test_native_sales_offline import FakeUser, snapshot

ORDER_ID = uuid.uuid4()


def nullcontext(*_a, **_k):
    return contextlib.nullcontext()


# --- fingerprints ---------------------------------------------------------------------------------
class FingerprintTests(SimpleTestCase):
    def test_same_content_same_fingerprint(self):
        key = uuid.uuid4()
        a = idempotency.digest("s", key, {"amount": Decimal("10.00"), "b": [1, {"x": " y "}]})
        b = idempotency.digest("s", key, {"b": [1, {"x": "y"}], "amount": Decimal("10")})
        self.assertEqual(a, b)

    def test_keys_are_not_content_and_scope_and_key_salt_the_fingerprint(self):
        key = uuid.uuid4()
        base = idempotency.digest("s", key, {"amount": "1"})
        self.assertEqual(base, idempotency.digest("s", key, {"amount": "1", "request_key": key}))
        self.assertNotEqual(base, idempotency.digest("s", key, {"amount": "2"}))
        self.assertNotEqual(base, idempotency.digest("t", key, {"amount": "1"}))
        self.assertNotEqual(base, idempotency.digest("s", uuid.uuid4(), {"amount": "1"}))

    def test_records_without_a_fingerprint_keep_the_earlier_behaviour(self):
        existing = SimpleNamespace(pk="r1", _meta=SimpleNamespace(app_label="a", model_name="m"))
        with mock.patch.object(idempotency, "stored_digest", return_value=None):
            idempotency.ensure_same(existing, action="x", request_digest="abc")
        with mock.patch.object(idempotency, "stored_digest", return_value="abc"):
            idempotency.ensure_same(existing, action="x", request_digest="abc")
        with (
            mock.patch.object(idempotency, "stored_digest", return_value="other"),
            self.assertRaises(idempotency.IdempotencyConflict) as ctx,
        ):
            idempotency.ensure_same(existing, action="x", request_digest="abc")
        self.assertEqual(ctx.exception.code, "idempotency_conflict")
        self.assertEqual(ctx.exception.status_code, 409)


# --- payments -------------------------------------------------------------------------------------
class PaymentTests(SimpleTestCase):
    def setUp(self):
        self.actor = FakeUser(p.RECORD_PAYMENTS, p.VERIFY_PAYMENTS, pk="u1")
        self.order = SimpleNamespace(
            pk=ORDER_ID,
            number="SO-1",
            total=Decimal("1000.00"),
            status="confirmed",
            currency="EGP",
            created_at=timezone.now() - timedelta(days=1),
        )
        patches = {
            "model": mock.patch.object(payments, "Payment"),
            "locked": mock.patch.object(payments, "_locked_order", return_value=self.order),
            "balances": mock.patch.object(payments, "balances"),
            "audit": mock.patch.object(payments, "audit"),
            "atomic": mock.patch.object(payments.transaction, "atomic", side_effect=nullcontext),
            "digest": mock.patch.object(idempotency, "stored_digest", return_value=None),
        }
        self.m = SimpleNamespace(**{name: patch.start() for name, patch in patches.items()})
        for patch in patches.values():
            self.addCleanup(patch.stop)
        self.existing = SimpleNamespace(pk="pay1", order_id=ORDER_ID)
        self.data = {
            "request_key": uuid.uuid4(),
            "amount": Decimal("400.00"),
            "method": "cash",
            "received_at": timezone.now(),
        }

    def test_a_duplicate_committed_while_waiting_for_the_order_lock_is_returned(self):
        # CORE-08: the second request no longer reports `exceeds_balance` computed from figures
        # that already include the first payment.
        self.m.model.objects.filter.return_value.first.side_effect = [None, self.existing]
        payment, created = payments.record_payment(self.actor, ORDER_ID, self.data)
        self.assertEqual((payment, created), (self.existing, False))
        self.m.balances.assert_not_called()
        self.m.model.objects.create.assert_not_called()

    def test_the_same_key_with_other_content_is_refused(self):
        # CORE-09: identical retry → first record; different amount → 409.
        self.m.model.objects.filter.return_value.first.return_value = self.existing
        first = idempotency.digest(
            "orders.payment", self.data["request_key"], {**self.data, "order": ORDER_ID}
        )
        self.m.digest.return_value = first
        self.assertEqual(
            payments.record_payment(self.actor, ORDER_ID, self.data), (self.existing, False)
        )
        with self.assertRaises(Conflict) as ctx:
            payments.record_payment(
                self.actor, ORDER_ID, {**self.data, "amount": Decimal("399.00")}
            )
        self.assertEqual(ctx.exception.code, "idempotency_conflict")

    def test_a_new_payment_stores_its_fingerprint(self):
        self.m.model.objects.filter.return_value.first.return_value = None
        self.m.balances.return_value = {"paid": Decimal(0)}
        self.m.model.objects.create.return_value = SimpleNamespace(
            pk="p2",
            order=self.order,
            amount=Decimal("400.00"),
            method="cash",
            received_at=self.data["received_at"],
            reference="",
        )
        payments.record_payment(self.actor, ORDER_ID, self.data)
        metadata = self.m.audit.record.call_args.kwargs["metadata"]
        self.assertEqual(
            metadata[idempotency.DIGEST_KEY],
            idempotency.digest(
                "orders.payment", self.data["request_key"], {**self.data, "order": ORDER_ID}
            ),
        )

    def void(self, *, pending, replacement=None):
        payment = SimpleNamespace(
            pk="pay1",
            order=self.order,
            amount=Decimal("400.00"),
            method="cash",
            received_at=self.data["received_at"],
            reference="",
            verified_at=None,
            voided_at=None,
            save=mock.Mock(),
        )
        self.m.balances.return_value = {
            "paid": Decimal("400.00"),
            "verified": Decimal(0),
            "refunds_completed": Decimal(0),
            "refunds_pending": pending,
        }
        self.m.model.objects.filter.return_value.exists.return_value = False
        with mock.patch.object(payments, "_locked_payment", return_value=(payment, self.order)):
            result = payments.void_payment(
                self.actor, "pay1", reason="entered twice", replacement=replacement
            )
        return payment, result

    def test_a_payment_open_refunds_depend_on_cannot_be_voided(self):
        # CORE-07: a requested or initiated refund must stay covered by active payments.
        with self.assertRaises(Conflict) as ctx:
            self.void(pending=Decimal("100.00"))
        self.assertEqual(ctx.exception.code, "payment_refunded")
        self.assertEqual(ctx.exception.fields, {"payment": ["open_refunds_exceed_payments"]})
        self.m.audit.record.assert_not_called()

    def test_a_replacement_that_still_covers_the_open_refunds_is_allowed(self):
        self.m.model.objects.create.return_value = SimpleNamespace(
            pk="pay2",
            order=self.order,
            amount=Decimal("300.00"),
            method="cash",
            received_at=self.data["received_at"],
            reference="",
        )
        replacement = {**self.data, "amount": Decimal("300.00"), "request_key": uuid.uuid4()}
        payment, (voided, corrected) = self.void(pending=Decimal("100.00"), replacement=replacement)
        self.assertIsNotNone(corrected)
        payment.save.assert_called_once()

    def test_a_payment_without_open_refunds_can_be_voided(self):
        payment, (voided, corrected) = self.void(pending=Decimal(0))
        self.assertIsNone(corrected)
        payment.save.assert_called_once()

    def test_a_reused_replacement_key_is_a_conflict_not_a_server_error(self):
        self.m.model.objects.filter.return_value.exists.return_value = True
        payment = SimpleNamespace(
            pk="pay1", order=self.order, amount=Decimal("400.00"), verified_at=None, voided_at=None
        )
        self.m.balances.return_value = {
            "paid": Decimal("400.00"),
            "verified": Decimal(0),
            "refunds_completed": Decimal(0),
            "refunds_pending": Decimal(0),
        }
        with (
            mock.patch.object(payments, "_locked_payment", return_value=(payment, self.order)),
            self.assertRaises(Conflict) as ctx,
        ):
            payments.void_payment(
                self.actor, "pay1", reason="x", replacement={**self.data, "request_key": "k"}
            )
        self.assertEqual(ctx.exception.code, "idempotency_conflict")


# --- saved prices on edit -------------------------------------------------------------------------
def saved_line(**overrides):
    line = {
        "position": 1,
        "product_key": "kent_wnl:1",
        "variant_key": "",
        "master_product_id": None,
        "is_custom": False,
        "title": "Sofa (saved)",
        "title_en": "Sofa",
        "sku": "S1",
        "description": "",
        "catalogue_unit_price": Decimal("900.00"),  # catalogue price when the line was added
        "unit_price": Decimal("900.00"),
        "quantity": 1,
        "discount_amount": Decimal("0.00"),
        "line_total": Decimal("900.00"),
    }
    line.update(overrides)
    return SimpleNamespace(**line)


class LinesManager:
    def __init__(self, lines):
        self._lines = lines

    def order_by(self, *_):
        return list(self._lines)


def document(lines, *, discount_total=Decimal(0), delivery=Decimal(0)):
    subtotal = sum((line.unit_price * line.quantity for line in lines), Decimal(0))
    return SimpleNamespace(
        lines=LinesManager(lines),
        subtotal=subtotal,
        discount_total=discount_total,
        delivery_charge=delivery,
        total=subtotal - discount_total + delivery,
    )


class SavedPriceTests(SimpleTestCase):
    """The catalogue price of kent_wnl:1 is now 1000.00 (`snapshot`); it was 900.00 when the
    line was added."""

    def setUp(self):
        real = pricing.price_lines
        self.calls = []

        def price_lines(*args, **kwargs):
            self.calls.append(kwargs)
            return real(*args, snapshot=snapshot, **kwargs)

        patch = mock.patch.object(services.pricing, "price_lines", side_effect=price_lines)
        patch.start()
        self.addCleanup(patch.stop)
        self.agent = FakeUser(p.MANAGE_ORDERS)

    def test_no_money_field_means_no_repricing(self):
        doc = document([saved_line()])
        self.assertIsNone(services._edit_pricing(doc, {"notes": "x"}, actor=self.agent))

    def test_resending_unchanged_lines_keeps_the_saved_amounts(self):
        # The web form sends unit_price null when the price equals the saved catalogue price.
        doc = document([saved_line(description="old")])
        lines = [
            {"product_key": "kent_wnl:1", "quantity": 1, "unit_price": None, "description": "new"}
        ]
        priced = services._edit_pricing(doc, {"lines": lines, "notes": "x"}, actor=self.agent)
        self.assertEqual(priced.total, Decimal("900.00"))
        self.assertEqual(priced.lines[0]["unit_price"], Decimal("900.00"))
        self.assertEqual(priced.lines[0]["title"], "Sofa (saved)")
        self.assertEqual(priced.lines[0]["description"], "new")
        self.assertEqual(self.calls, [])  # nothing re-priced, no authority re-checked

    def test_an_unchanged_discounted_document_can_be_edited_by_an_employee_without_discounts(self):
        line = saved_line(discount_amount=Decimal("50.00"), line_total=Decimal("850.00"))
        doc = document([line], discount_total=Decimal("70.00"), delivery=Decimal("30.00"))
        lines = [{"product_key": "kent_wnl:1", "quantity": 1, "discount_amount": Decimal("50")}]
        priced = services._edit_pricing(
            doc, {"lines": lines, "discount_amount": Decimal("20.00")}, actor=self.agent
        )
        self.assertEqual(priced.discount_total, Decimal("70.00"))
        self.assertEqual(priced.total, doc.total)

    def test_a_changed_quantity_keeps_the_saved_unit_price_and_snapshot(self):
        doc = document([saved_line()])
        lines = [{"product_key": "kent_wnl:1", "quantity": 2}]
        priced = services._edit_pricing(doc, {"lines": lines}, actor=self.agent)
        self.assertEqual(priced.lines[0]["unit_price"], Decimal("900.00"))
        self.assertEqual(priced.lines[0]["catalogue_unit_price"], Decimal("900.00"))
        self.assertEqual(priced.total, Decimal("1800.00"))
        self.assertFalse(priced.price_overridden)

    def test_new_lines_and_changed_prices_use_todays_catalogue(self):
        doc = document([saved_line()])
        lines = [
            {"product_key": "kent_wnl:1", "quantity": 1},
            {"product_key": "kent_wnl:1", "quantity": 1},  # a second, new line
        ]
        priced = services._edit_pricing(doc, {"lines": lines}, actor=self.agent)
        self.assertEqual(
            [line["unit_price"] for line in priced.lines], [Decimal("900.00"), Decimal("1000.00")]
        )

    def test_omitted_document_discount_and_delivery_keep_their_saved_values(self):
        doc = document([saved_line()], discount_total=Decimal(0), delivery=Decimal("30.00"))
        lines = [{"product_key": "kent_wnl:1", "quantity": 2}]
        priced = services._edit_pricing(doc, {"lines": lines}, actor=self.agent)
        self.assertEqual(priced.delivery_charge, Decimal("30.00"))
        self.assertEqual(priced.total, Decimal("1830.00"))

    def test_discount_authority_still_applies_when_money_changes(self):
        doc = document([saved_line()])
        lines = [{"product_key": "kent_wnl:1", "quantity": 1, "discount_amount": Decimal("10")}]
        with self.assertRaises(DomainError) as ctx:
            services._edit_pricing(doc, {"lines": lines}, actor=self.agent)
        self.assertEqual(ctx.exception.code, "discount_not_allowed")

    def test_a_product_removed_at_its_source_stays_on_an_existing_line(self):
        doc = document([saved_line(product_key="kent_wnl:gone")])
        lines = [{"product_key": "kent_wnl:gone", "quantity": 3}]
        priced = services._edit_pricing(doc, {"lines": lines}, actor=self.agent)
        self.assertEqual(priced.total, Decimal("2700.00"))
        with self.assertRaises(DomainError):  # a new line of it is still refused
            services._edit_pricing(doc, {"lines": [*lines, *lines]}, actor=self.agent)


# --- currencies -----------------------------------------------------------------------------------
class CurrencyTests(SimpleTestCase):
    def totals(self, by_currency):
        with (
            mock.patch.object(selectors, "paged", return_value={"results": []}),
            mock.patch.object(selectors, "rows", return_value=by_currency),
            mock.patch.object(selectors, "payment_figures", return_value={}),
        ):
            return selectors.payments(
                channel=None, source="all", date_from=None, date_to=None, basis="net"
            )["list_totals"]

    def row(self, currency, records, amount, without_amount=0):
        return {
            "currency": currency,
            "records": records,
            "amount": Decimal(amount),
            "without_amount": without_amount,
        }

    def test_one_currency_gives_one_total(self):
        totals = self.totals([self.row("EGP", 3, "150.00")])
        self.assertEqual((totals["amount"], totals["currency"]), (Decimal("150.00"), "EGP"))
        self.assertEqual(totals["without_currency"], 0)

    def test_mixed_or_unknown_currencies_are_never_one_figure(self):
        totals = self.totals(
            [self.row("EGP", 2, "100.00"), self.row("USD", 1, "5.00"), self.row(None, 1, "7.00")]
        )
        self.assertIsNone(totals["amount"])
        self.assertIsNone(totals["currency"])
        self.assertEqual(totals["records"], 4)
        self.assertEqual(totals["without_currency"], 1)
        self.assertEqual([r["currency"] for r in totals["by_currency"]], ["EGP", "USD"])
        totals = self.totals([self.row("EGP", 2, "100.00"), self.row(None, 1, "7.00")])
        self.assertIsNone(totals["amount"])

    def test_an_empty_list_totals_zero(self):
        totals = self.totals([])
        self.assertEqual((totals["records"], totals["amount"]), (0, 0))

    def test_dashboard_figures_in_more_than_one_currency_are_marked_incomplete(self):
        figures = finance.annotate(
            {
                "order_value": Decimal(10),
                "confirmed_sales_value": Decimal(10),
                "receivables_value": Decimal(0),
                "gross_collections_value": Decimal(10),
                "confirmed_refunds_value": Decimal(1),
                "order_currencies": 2,
                "confirmed_currencies": 1,
                "receivables_currencies": 0,
                "collections_currencies": 2,
                "net_currencies": 2,
                "refunds_without_currency": 1,
            }
        )
        incomplete = figures["incomplete"]
        self.assertIn("currency_mixed", incomplete["order_value"])
        self.assertNotIn("confirmed_sales_value", incomplete)
        self.assertIn("currency_mixed", incomplete["gross_collections_value"])
        self.assertIn("currency_mixed", incomplete["net_collections_value"])
        self.assertIn("refund_currency_missing", incomplete["net_collections_value"])

    def test_the_figures_count_currencies(self):
        self.assertIn("AS order_currencies", finance.figures_sql())
        self.assertIn("AS net_currencies", finance.payment_figures_sql("true"))


# --- messages (5B-B04) ----------------------------------------------------------------------------
class MessageKeyTests(SimpleTestCase):
    def test_a_message_key_is_bound_to_its_conversation_and_content(self):
        from apps.messaging import services as messaging

        existing = SimpleNamespace(pk="m1", conversation_id="c1")
        with mock.patch.object(idempotency, "stored_digest", return_value="first") as stored:
            messaging._same_message(existing, "c1", "first")
            self.assertEqual(stored.call_args.kwargs["target"], ("messaging.conversation", "c1"))
            self.assertEqual(stored.call_args.kwargs["metadata_filter"], {"message_id": "m1"})
            with self.assertRaises(Conflict) as ctx:
                messaging._same_message(existing, "c1", "changed text")
            self.assertEqual(ctx.exception.code, "idempotency_conflict")
            with self.assertRaises(Conflict):
                messaging._same_message(existing, "c2", "first")
