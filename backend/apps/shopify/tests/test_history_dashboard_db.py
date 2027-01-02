"""Database-backed tests of the historical business dashboard of closed Shopify stores and of the
Digital Channels status endpoint (revision 2027-01-01). Tagged `cloud`: isolated database only
(AGENTS.md §5). Synthetic exports and synthetic register sales only.
"""

from __future__ import annotations

from decimal import Decimal

from django.contrib.auth.models import Group
from django.db import connection
from django.test import TestCase, override_settings, tag
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.business import finance
from apps.sales_history.tests.test_import_db import run as run_register_import
from apps.sales_history.tests.test_offline import TempLocal, feb_workbook
from apps.shopify import history
from apps.shopify import history_import as hi
from apps.shopify import vocabulary as v
from apps.shopify.models import (
    AbandonedCheckout,
    Customer,
    Discount,
    HistoryRecognition,
    Order,
    Product,
    Transaction,
)
from apps.shopify.tests.history_fixtures import write_exports
from apps.shopify.tests.test_shopify_db import GATE, make_store

REF = "kent_legacy"
NAMES = {"name_ar": "متجر Shopify السابق", "name_en": "Former Shopify store"}
DOMAIN = "kent-legacy-former.myshopify.com"
HISTORY = "/api/v1/shopify/history/"


def user(email: str, role: str) -> User:
    account = User.objects.create_user(email, email.split("@")[0], "Synthetic-pass-123456")
    account.is_active = True
    account.save()
    account.groups.set([Group.objects.get(name=role)])
    return account


def scalar(sql: str, params=None):
    with connection.cursor() as cur:
        cur.execute(sql, params or [])
        return cur.fetchone()[0]


@tag("cloud")
@override_settings(**GATE)
class HistoryDashboardTests(TestCase):
    def setUp(self):
        self.tmp = TempLocal()
        base = self.tmp.__enter__()
        self.addCleanup(self.tmp.__exit__, None, None, None)
        register = base.parent / "register"
        register.mkdir()
        feb_workbook(register)
        run_register_import(register)
        self.folder = write_exports(base.parent / "shopify")
        plan = hi.plan(self.folder, store_ref=REF, check_database=True)
        self.batch = hi.execute(
            self.folder,
            store_ref=REF,
            expected_digest=plan.digest,
            approval_reference="Owner approval (synthetic)",
            actor_reference="operator",
            shop_domain=DOMAIN,
            **NAMES,
        )
        hi.recognise(REF, approval_reference="SH-14 (synthetic)", actor_reference="operator")
        self.admin = user("admin.history@example.com", SUPER_ADMIN)
        self.agent = user("agent.history@example.com", AGENT)
        self.client = APIClient()

    def orders_in_copy(self) -> int:
        return Order.objects.filter(store__ref=REF, removed_at__isnull=True).count()

    # --- selectors ------------------------------------------------------------------------------
    def test_stores_list_only_the_closed_store_with_review_counts(self):
        make_store("alpha")  # a live (non-closed) store never appears in the history
        stores = history.stores()
        self.assertEqual([s["ref"] for s in stores], [REF])
        self.assertEqual(stores[0]["status"], v.STORE_CLOSED)
        self.assertEqual(stores[0]["batches"], 1)
        self.assertGreaterEqual(stores[0]["held_orders"], 1)  # #1002 is held for review

    def test_overview_matches_the_store_copy_and_the_shared_financial_facts(self):
        data = history.overview(store_ref=None, date_from=None, date_to=None)
        totals = data["totals"]
        self.assertEqual(totals["orders"], self.orders_in_copy())
        recognised = HistoryRecognition.objects.filter(voided_at__isnull=True).count()
        self.assertEqual(totals["recognised_sales"], recognised)
        confirmed = scalar(
            f"SELECT coalesce(sum(net_amount), 0) FROM {finance.facts_sql()} s"  # noqa: S608
            " WHERE s.source_system = 'shopify' AND s.financial_class = 'confirmed'"
        )
        self.assertEqual(Decimal(totals["recognised_value"]), Decimal(confirmed))
        cancelled = Order.objects.filter(
            store__ref=REF, removed_at__isnull=True, cancelled_at__isnull=False
        ).count()
        self.assertEqual(totals["cancelled_orders"], cancelled)
        self.assertEqual(sum(r["orders"] for r in data["by_class"]), totals["orders"])
        self.assertEqual(data["checkouts"]["checkouts"], AbandonedCheckout.objects.count())

    def test_live_store_orders_are_not_in_the_history(self):
        alpha = make_store("alpha")
        Order.objects.create(
            key="alpha:555",
            store=alpha,
            shopify_id=555,
            name="#555",
            currency="EGP",
            total_price=Decimal("100.00"),
        )
        self.assertEqual(
            history.overview(store_ref=None, date_from=None, date_to=None)["totals"]["orders"],
            self.orders_in_copy(),
        )
        self.assertFalse(any(r["key"] == "alpha:555" for r in history.orders()["results"]))

    def test_lists_and_filters(self):
        recognised = history.orders(recognised=True)
        self.assertEqual(
            recognised["count"], HistoryRecognition.objects.filter(voided_at__isnull=True).count()
        )
        self.assertTrue(all(r["is_historical_recognition"] for r in recognised["results"]))
        self.assertTrue(
            all(r["cancelled_at"] for r in history.orders(financial_class="cancelled")["results"])
        )
        self.assertEqual(history.orders(q="#1003")["count"], 1)
        self.assertEqual(history.customers()["count"], Customer.objects.count())
        self.assertEqual(history.products()["count"], Product.objects.count())
        self.assertEqual(history.transactions()["count"], Transaction.objects.count())
        self.assertEqual(history.checkouts()["count"], AbandonedCheckout.objects.count())
        self.assertEqual(history.discounts()["count"], Discount.objects.count())

    def test_order_detail_has_lines_payments_and_recognition(self):
        row = history.orders(recognised=True)["results"][0]
        detail = history.order_detail(row["key"])
        self.assertTrue(detail["lines"])
        self.assertIsNotNone(detail["recognition"])
        self.assertEqual(detail["sale_key"], f"shopify:{row['key']}")
        self.assertIsNone(history.order_detail("alpha:999"))

    def test_reverted_batch_disappears_from_the_history(self):
        hi.void_recognition(REF, reason="test", approval_reference="x", actor_reference="op")
        hi.revert(self.batch.pk, approval_reference="x", actor_reference="op")
        totals = history.overview(store_ref=None, date_from=None, date_to=None)["totals"]
        self.assertEqual(totals["orders"], 0)
        self.assertEqual(history.orders()["count"], 0)

    # --- API ------------------------------------------------------------------------------------
    def test_api_is_for_report_viewers_only(self):
        paths = [
            "stores/",
            "overview/",
            "orders/",
            "customers/",
            "products/",
            "transactions/",
            "checkouts/",
            "discounts/",
        ]
        self.client.force_authenticate(self.agent)
        for path in paths:
            self.assertEqual(self.client.get(HISTORY + path).status_code, 403, path)
        self.client.force_authenticate(self.admin)
        for path in paths:
            self.assertEqual(self.client.get(HISTORY + path).status_code, 200, path)
        key = history.orders()["results"][0]["key"]
        self.assertEqual(self.client.get(f"{HISTORY}orders/{key}/").status_code, 200)
        self.assertEqual(self.client.get(f"{HISTORY}orders/alpha:1/").status_code, 404)
        bad = self.client.get(HISTORY + "overview/?date_from=2026-02-01&date_to=2026-01-01")
        self.assertEqual(bad.status_code, 400)

    def test_history_works_with_every_live_switch_off(self):
        self.client.force_authenticate(self.admin)
        with override_settings(
            FTEC_SHOPIFY_PROVIDER="disabled",
            FTEC_SHOPIFY_WEBHOOKS_ENABLED=False,
            FTEC_SHOPIFY_SYNC_ENABLED=False,
        ):
            response = self.client.get(HISTORY + "overview/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["totals"]["orders"], self.orders_in_copy())


@tag("cloud")
@override_settings(FTEC_MESSAGING_PROVIDER="disabled")
class ChannelStatusTests(TestCase):
    URL = "/api/v1/messaging/channels/status/"

    def test_platforms_report_not_connected_without_accounts(self):
        client = APIClient()
        client.force_authenticate(user("admin.channels@example.com", SUPER_ADMIN))
        data = client.get(self.URL).json()
        self.assertEqual(
            {p["platform"] for p in data["platforms"]}, {"facebook", "instagram", "whatsapp"}
        )
        self.assertTrue(all(p["state"] == "not_connected" for p in data["platforms"]))
        self.assertTrue(all(p["sending_available"] is False for p in data["platforms"]))
        self.assertEqual(data["platforms"][0]["conversations"]["total"], 0)

    def test_agents_see_only_their_own_conversations_and_no_credentials(self):
        client = APIClient()
        client.force_authenticate(user("agent.channels@example.com", AGENT))
        response = client.get(self.URL)
        self.assertEqual(response.status_code, 200)
        text = response.content.decode()
        self.assertNotIn("credential", text)
        self.assertNotIn("external_id", text)


@tag("cloud")
@override_settings(**GATE)
class HistoryPaymentVerificationTests(TestCase):
    """Staff verification (D-A) of the cash-on-delivery payments of a closed store's orders
    (investigation of 2027-01-01): an internal CRM operation through the existing service, with
    the store never contacted. Synthetic exports only: #1003 is a cash-on-delivery order with a
    recorded payment of 3,500."""

    def setUp(self):
        self.tmp = TempLocal()
        base = self.tmp.__enter__()
        self.addCleanup(self.tmp.__exit__, None, None, None)
        register = base.parent / "register"
        register.mkdir()
        feb_workbook(register)
        run_register_import(register)
        folder = write_exports(base.parent / "shopify")
        plan = hi.plan(folder, store_ref=REF, check_database=True)
        hi.execute(
            folder,
            store_ref=REF,
            expected_digest=plan.digest,
            approval_reference="Owner approval (synthetic)",
            actor_reference="operator",
            shop_domain=DOMAIN,
            **NAMES,
        )
        self.admin = user("admin.verify@example.com", SUPER_ADMIN)
        self.agent = user("agent.verify@example.com", AGENT)
        self.client = APIClient()
        self.key = scalar(
            "SELECT sale_key FROM unified.sale WHERE channel_code = 'shopify'"
            " AND source_reference = '#1003'"
        )

    def facts(self):
        from apps.business import selectors as bsel

        return bsel.one(
            f"SELECT s.* FROM {finance.facts_sql()} s WHERE s.sale_key = %(k)s",  # noqa: S608
            {"k": self.key},
        )

    def queue(self, channel):
        from apps.business import selectors as bsel

        return bsel.payments(
            channel=channel, source="all", date_from=None, date_to=None, basis="to_verify"
        )

    def verify(self, request_key, amount="3500.00"):
        return self.client.post(
            f"/api/v1/crm/sales/{self.key}/collection-verifications/",
            {
                "request_key": str(request_key),
                "amount": amount,
                "collected_at": "2025-06-04T10:00:00+03:00",
                "collector_name": "Courier (synthetic)",
                "reference": "Receipt R-1003",
            },
            format="json",
        )

    def test_payment_is_in_the_queue_the_filters_and_the_counters(self):
        from apps.business import selectors as bsel
        from apps.orders import work

        for channel in ("shopify", "websites"):
            keys = [row["sale_key"] for row in self.queue(channel)["results"]]
            self.assertIn(self.key, keys, channel)
        self.assertNotIn(self.key, [r["sale_key"] for r in self.queue("direct")["results"]])
        figures = bsel.payment_figures(
            channel="websites", source="all", date_from=None, date_to=None
        )
        self.assertEqual(figures["payments_to_verify"], self.queue("websites")["count"])
        self.assertEqual(work._website_to_verify(), self.queue("websites")["count"])
        # The order and its payments open in the CRM, with the staff verification offered.
        self.client.force_authenticate(self.admin)
        detail = self.client.get(f"/api/v1/crm/sales/{self.key}/").json()
        self.assertEqual(detail["sale"]["source_reference"], "#1003")
        self.assertTrue(detail["payments"])
        state = detail["financial"]["collection_verification"]
        self.assertTrue(state["eligible"] and state["can_verify"])

    def test_agents_cannot_verify(self):
        from uuid import uuid4

        from apps.business.models import CollectionVerification

        self.client.force_authenticate(self.agent)
        self.assertEqual(self.verify(uuid4()).status_code, 403)
        self.assertFalse(CollectionVerification.objects.exists())

    def test_verification_is_recorded_once_audited_and_never_recognises_the_order(self):
        from uuid import uuid4

        from apps.audit.models import AuditEvent
        from apps.business import collection_verification as cvs
        from apps.business import selectors as bsel
        from apps.business.models import CollectionVerification

        before = self.queue("shopify")["count"]
        order_key = self.key.partition(":")[2]
        transactions = Transaction.objects.filter(order_key=order_key).count()
        self.assertGreater(transactions, 0)
        self.assertEqual(self.facts()["financial_class"], "open")
        self.client.force_authenticate(self.admin)
        key = uuid4()
        first = self.verify(key)
        self.assertEqual(first.status_code, 201, first.content)
        replay = self.verify(key)  # the same request again: the same record, nothing added
        self.assertEqual(replay.status_code, 200)
        self.assertFalse(replay.json()["created"])
        second = self.verify(uuid4())  # a new request for money already verified: refused
        self.assertEqual(second.status_code, 409)
        self.assertEqual(CollectionVerification.objects.count(), 1)
        self.assertEqual(
            AuditEvent.objects.filter(action=cvs.VERIFIED_ACTION, target_id=self.key).count(), 1
        )
        facts = self.facts()
        # Verified money, but the order stays open: no sale, delivery or recognition is invented.
        self.assertEqual(facts["financial_class"], "open")
        self.assertFalse(facts["is_historical_recognition"])
        self.assertFalse(HistoryRecognition.objects.exists())
        self.assertEqual(self.queue("shopify")["count"], before - 1)
        rows_ = bsel.payments(
            channel="shopify", source="all", date_from=None, date_to=None, basis="collected"
        )["results"]
        mine = [r for r in rows_ if r["sale_key"] == self.key]
        self.assertEqual({r["verification"] for r in mine}, {"staff_verified"})
        # The imported store records are unchanged.
        self.assertEqual(Transaction.objects.filter(order_key=order_key).count(), transactions)
        # The owner-approved recognition (SH-14) keeps the verification; the figures agree.
        hi.recognise(REF, approval_reference="SH-14 (synthetic)", actor_reference="operator")
        facts = self.facts()
        self.assertEqual(facts["financial_class"], "confirmed")
        self.assertEqual(facts["collection_basis"], "staff_verified")
        report = bsel.payment_figures(channel="shopify", source="all", date_from=None, date_to=None)
        self.assertEqual(Decimal(report["gross_staff_verified_value"]), Decimal("3500.00"))
        self.assertEqual(report["payments_to_verify"], before - 1)


@tag("cloud")
@override_settings(**GATE)
class ClosedStoreManualPaymentVerificationTests(TestCase):
    """SH-16 (owner decision 2027-01-01): staff verification of a manual payment recorded by a
    permanently closed store, through the existing D-A service, as its own basis (never cash on
    delivery). Synthetic exports only: #1005 is a manual payment of 2,400."""

    def setUp(self):
        from apps.shopify.tests.history_fixtures import order_rows, tx

        self.tmp = TempLocal()
        base = self.tmp.__enter__()
        self.addCleanup(self.tmp.__exit__, None, None, None)
        register = base.parent / "register"
        register.mkdir()
        feb_workbook(register)
        run_register_import(register)
        folder = write_exports(
            base.parent / "shopify",
            extra_orders=order_rows(
                "#1005",
                9005,
                created="2025-07-01 10:00:00 +0300",
                total="2400",
                fulfilled_at="2025-07-03 10:00:00 +0300",
                email="manual.buyer@example.com",
                lines=(("Tissue Box Beta", 2, "1200"),),
                method="manual",
            ),
            extra_transactions=(
                tx(9005, "#1005", "sale", "success", "2400", "2025-07-01 10:00:01 +0300", "manual"),
            ),
        )
        plan = hi.plan(folder, store_ref=REF, check_database=True)
        hi.execute(
            folder,
            store_ref=REF,
            expected_digest=plan.digest,
            approval_reference="Owner approval (synthetic)",
            actor_reference="operator",
            shop_domain=DOMAIN,
            **NAMES,
        )
        self.admin = user("admin.manual@example.com", SUPER_ADMIN)
        self.agent = user("agent.manual@example.com", AGENT)
        self.client = APIClient()
        self.key = scalar(
            "SELECT sale_key FROM unified.sale WHERE channel_code = 'shopify'"
            " AND source_reference = '#1005'"
        )

    def facts(self):
        from apps.business import selectors as bsel

        return bsel.one(
            f"SELECT s.* FROM {finance.facts_sql()} s WHERE s.sale_key = %(k)s",  # noqa: S608
            {"k": self.key},
        )

    def queue_keys(self):
        from apps.business import selectors as bsel

        rows_ = bsel.payments(
            channel="shopify",
            source="all",
            date_from=None,
            date_to=None,
            basis="to_verify",
            page_size=200,
        )["results"]
        return [r["sale_key"] for r in rows_]

    def verify(self, request_key, **overrides):
        body = {
            "request_key": str(request_key),
            "amount": "2400.00",
            "collected_at": "2025-07-02T12:00:00+03:00",
            "collected_by_id": str(self.admin.pk),
            "reference": "Bank transfer T-1005 (synthetic)",
            **overrides,
        }
        return self.client.post(
            f"/api/v1/crm/sales/{self.key}/collection-verifications/", body, format="json"
        )

    def state(self):
        detail = self.client.get(f"/api/v1/crm/sales/{self.key}/").json()
        return detail["financial"]["collection_verification"]

    def test_manual_payment_is_offered_with_its_own_basis(self):
        from apps.business import collection_verification as cvs

        facts = self.facts()
        self.assertEqual(facts["payment_method"], "manual")
        self.assertFalse(cvs.is_cash_on_delivery(facts))
        self.assertEqual(cvs.verification_basis(facts), cvs.BASIS_CLOSED_STORE_MANUAL)
        self.assertIn(self.key, self.queue_keys())
        self.client.force_authenticate(self.admin)
        state = self.state()
        self.assertTrue(state["applies"] and state["eligible"] and state["can_verify"])
        self.assertEqual(state["basis"], "closed_store_manual_payment")
        self.assertEqual(Decimal(state["max_amount"]), Decimal("2400.00"))

    def test_agents_cannot_verify(self):
        from uuid import uuid4

        from apps.business.models import CollectionVerification

        self.client.force_authenticate(self.agent)
        self.assertEqual(self.verify(uuid4()).status_code, 403)
        self.assertFalse(CollectionVerification.objects.exists())

    def test_evidence_reference_and_date_are_required(self):
        from uuid import uuid4

        self.client.force_authenticate(self.admin)
        response = self.verify(uuid4(), reference="", collected_at="2025-06-01T10:00:00+03:00")
        self.assertEqual(response.status_code, 400, response.content)
        fields = response.json()["error"]["fields"]
        self.assertIn("reference", fields)
        self.assertEqual(fields["collected_at"], ["before_order"])

    def test_verified_once_audited_corrected_and_never_recognised(self):
        from uuid import uuid4

        from apps.audit.models import AuditEvent
        from apps.business import collection_verification as cvs
        from apps.business import selectors as bsel
        from apps.business.models import CollectionVerification
        from apps.orders import work

        queued = len(self.queue_keys())
        order_key = self.key.partition(":")[2]
        transactions = list(
            Transaction.objects.filter(order_key=order_key).values_list("pk", "payment_method")
        )
        class_before = self.facts()["financial_class"]
        self.client.force_authenticate(self.admin)
        key = uuid4()
        first = self.verify(key)
        self.assertEqual(first.status_code, 201, first.content)
        replay = self.verify(key)
        self.assertEqual(replay.status_code, 200)
        self.assertFalse(replay.json()["created"])
        self.assertEqual(self.verify(uuid4()).status_code, 409)  # already fully verified
        self.assertEqual(CollectionVerification.objects.count(), 1)
        event = AuditEvent.objects.get(action=cvs.VERIFIED_ACTION, target_id=self.key)
        self.assertEqual(event.metadata["verification_basis"], "closed_store_manual_payment")
        self.assertEqual(event.metadata["payment_method"], "manual")
        # The original method and imported records are unchanged; nothing is recognised.
        facts = self.facts()
        self.assertEqual(facts["payment_method"], "manual")
        self.assertEqual(facts["financial_class"], class_before)
        self.assertFalse(HistoryRecognition.objects.exists())
        self.assertEqual(
            list(
                Transaction.objects.filter(order_key=order_key).values_list("pk", "payment_method")
            ),
            transactions,
        )
        # Queue, dashboard figure and My work counter agree.
        self.assertNotIn(self.key, self.queue_keys())
        self.assertEqual(len(self.queue_keys()), queued - 1)
        figures = bsel.payment_figures(
            channel="websites", source="all", date_from=None, date_to=None
        )
        self.assertEqual(work._website_to_verify(), figures["payments_to_verify"])
        self.assertEqual(self.state()["reason"], "fully_verified")
        # Correction with a reason voids it; the payment returns to the queue.
        record = CollectionVerification.objects.get()
        corrected = self.client.post(
            f"/api/v1/crm/sales/{self.key}/collection-verifications/{record.pk}/correct/",
            {"reason": "Evidence belonged to another order (synthetic)"},
            format="json",
        )
        self.assertEqual(corrected.status_code, 200, corrected.content)
        self.assertIn(self.key, self.queue_keys())
        event = AuditEvent.objects.get(action="business.collection_verification_corrected")
        self.assertEqual(event.metadata["verification_basis"], "closed_store_manual_payment")

    def test_manual_payment_of_a_trading_store_stays_unverifiable(self):
        from uuid import uuid4

        from apps.business import collection_verification as cvs

        with connection.cursor() as cur:
            cur.execute("UPDATE public.shopify_store SET status = 'disabled' WHERE ref = %s", [REF])
        facts = self.facts()
        self.assertIsNone(cvs.verification_basis(facts))
        self.assertEqual(cvs.eligibility(facts, ready=True)[1], cvs.MANUAL_NOT_VERIFIABLE)
        self.client.force_authenticate(self.admin)
        self.assertFalse(self.state()["applies"])
        self.assertEqual(self.verify(uuid4()).status_code, 409)
