"""Database-backed Shopify scenarios (B049 §9, T037 §15). Tagged `cloud`: they create rows and run
only against an isolated database (never the shared Fine Touch database, AGENTS.md §5).

Synthetic stores, people and orders only; the simulated provider stands in for Shopify.
"""

from __future__ import annotations

import json
import os
from decimal import Decimal
from unittest import mock

from django.db import connection
from django.db.utils import IntegrityError, InternalError, ProgrammingError
from django.test import TestCase, override_settings, tag
from rest_framework.test import APIClient

from apps.accounts.roles import AGENT, SUPER_ADMIN
from apps.accounts.tests.test_phase2_db import make_user
from apps.crm.models import ExternalReference
from apps.shopify import ingest, intake, selectors, services, signatures, sync
from apps.shopify import vocabulary as v
from apps.shopify.adapters.simulated import SimulatedProvider
from apps.shopify.models import (
    AbandonedCheckout,
    Order,
    PrivacyRequest,
    Store,
    SyncRun,
    Transaction,
    WebhookEvent,
)

GATE = {
    "FTEC_ENVIRONMENT": "test",
    "FTEC_SHOPIFY_PROVIDER": "simulated",
    "FTEC_SHOPIFY_WEBHOOKS_ENABLED": True,
    "FTEC_SHOPIFY_SYNC_ENABLED": True,
}
SECRETS = {
    "FTEC_SHOPIFY_CLIENT_SECRET_ALPHA": "synthetic-secret-alpha",
    "FTEC_SHOPIFY_CLIENT_SECRET_BETA": "synthetic-secret-beta",
    "FTEC_SHOPIFY_CLIENT_ID_ALPHA": "synthetic-id-alpha",
    "FTEC_SHOPIFY_CLIENT_ID_BETA": "synthetic-id-beta",
}
URL = "/api/v1/shopify/webhooks/"
_counter = iter(range(1, 10_000_000))


def make_store(ref: str, **extra) -> Store:
    return Store.objects.create(
        ref=ref,
        shop_domain=f"{ref}-demo.myshopify.com",
        name_ar=f"متجر {ref}",
        name_en=f"Store {ref}",
        credential_ref=ref.upper(),
        status=extra.pop("status", v.STORE_ACTIVE),
        webhooks_enabled=extra.pop("webhooks_enabled", True),
        sync_enabled=extra.pop("sync_enabled", True),
        **extra,
    )


def order_payload(
    oid,
    *,
    phone="01000000001",
    customer=None,
    gateway="Cash on Delivery (COD)",
    total="250.00",
    updated="2026-12-01T10:00:00Z",
    **extra,
):
    payload = {
        "id": oid,
        "name": f"#{oid}",
        "currency": "EGP",
        "total_price": total,
        "current_total_price": total,
        "subtotal_price": total,
        "financial_status": "pending",
        "fulfillment_status": None,
        "payment_gateway_names": [gateway],
        "created_at": "2026-12-01T10:00:00Z",
        "processed_at": "2026-12-01T10:00:00Z",
        "updated_at": updated,
        "shipping_address": {"name": "Sample Buyer", "phone": phone, "city": "Cairo"},
        "line_items": [{"id": oid * 10, "title": "Sample item", "quantity": 1, "price": total}],
        "fulfillments": [],
        "refunds": [],
    }
    if customer is not None:
        payload["customer"] = customer
    payload.update(extra)
    return payload


class ShopifyCase(TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, SECRETS)
        self.env.start()
        self.addCleanup(self.env.stop)
        SimulatedProvider.reset()
        self.addCleanup(SimulatedProvider.reset)
        self.alpha = make_store("alpha")
        self.beta = make_store("beta")
        # Activating a store shows the channel (services.set_switches); the stores above are
        # created directly, so the channel is shown here the same way.
        from apps.crm.models import SourceSystem

        SourceSystem.objects.filter(code=v.SOURCE).update(is_active=True)
        self.client = APIClient()

    def post(self, store, topic, payload, *, webhook_id=None, secret=None, raw=None):
        body = raw if raw is not None else json.dumps(payload).encode()
        secret = secret or SECRETS[f"FTEC_SHOPIFY_CLIENT_SECRET_{store.credential_ref}"]
        return self.client.generic(
            "POST",
            URL,
            body,
            content_type="application/json",
            HTTP_X_SHOPIFY_HMAC_SHA256=signatures.compute(secret, body),
            HTTP_X_SHOPIFY_SHOP_DOMAIN=store.shop_domain,
            HTTP_X_SHOPIFY_TOPIC=topic,
            HTTP_X_SHOPIFY_WEBHOOK_ID=webhook_id or f"wh-{next(_counter)}",
            HTTP_X_SHOPIFY_API_VERSION="2026-10",
        )

    def deliver(self, store, topic, payload, **kwargs):
        """Post and process at once (the background worker's job)."""
        response = self.post(store, topic, payload, **kwargs)
        self.assertEqual(response.status_code, 200, response.content)
        event = WebhookEvent.objects.filter(store=store).order_by("-received_at", "-id").first()
        return intake.process_event(event.pk)

    def sale(self, store, oid):
        with connection.cursor() as cur:
            cur.execute(
                "SELECT * FROM unified.sale WHERE sale_key = %s", [f"shopify:{store.ref}:{oid}"]
            )
            cols = [c.name for c in cur.description]
            rows = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
        return rows

    def facts(self, store, oid):
        from apps.business import finance
        from apps.business import selectors as bsel

        return bsel.one(
            f"SELECT s.* FROM {finance.facts_sql()} s WHERE s.sale_key = %(k)s",  # noqa: S608
            {"k": f"shopify:{store.ref}:{oid}"},
        )


# --- webhook intake -----------------------------------------------------------------------------
@tag("cloud")
@override_settings(**GATE)
class WebhookIntakeTests(ShopifyCase):
    def test_endpoint_is_closed_while_switched_off(self):
        with override_settings(FTEC_SHOPIFY_WEBHOOKS_ENABLED=False):
            self.assertEqual(
                self.post(self.alpha, "orders/create", order_payload(1)).status_code, 404
            )
        with override_settings(FTEC_ENVIRONMENT="production", FTEC_SHOPIFY_ACTIVATION_APPROVAL=""):
            self.assertEqual(
                self.post(self.alpha, "orders/create", order_payload(1)).status_code, 404
            )
        self.assertFalse(WebhookEvent.objects.exists())

    def test_bad_signature_unknown_store_and_other_stores_secret_are_refused(self):
        bad = self.post(self.alpha, "orders/create", order_payload(1), secret="wrong")
        self.assertEqual(bad.status_code, 401)
        crossed = self.post(
            self.alpha,
            "orders/create",
            order_payload(1),
            secret=SECRETS["FTEC_SHOPIFY_CLIENT_SECRET_BETA"],
        )
        self.assertEqual(crossed.status_code, 401)  # store isolation: one store's secret only
        ghost = Store(ref="ghost", shop_domain="ghost-demo.myshopify.com", credential_ref="ALPHA")
        self.assertEqual(self.post(ghost, "orders/create", order_payload(1)).status_code, 401)
        self.assertFalse(WebhookEvent.objects.exists())

    def test_store_with_webhooks_off_or_disabled_is_refused(self):
        Store.objects.filter(pk=self.alpha.pk).update(webhooks_enabled=False)
        self.assertEqual(self.post(self.alpha, "orders/create", order_payload(1)).status_code, 401)
        Store.objects.filter(pk=self.beta.pk).update(status=v.STORE_DISABLED)
        self.assertEqual(self.post(self.beta, "orders/create", order_payload(1)).status_code, 401)

    def test_rotated_secret_is_accepted(self):
        with mock.patch.dict(
            os.environ, {"FTEC_SHOPIFY_CLIENT_SECRET_PREVIOUS_ALPHA": "old-alpha"}
        ):
            response = self.post(self.alpha, "orders/create", order_payload(1), secret="old-alpha")
        self.assertEqual(response.status_code, 200)

    def test_oversized_and_malformed_bodies(self):
        big = b'{"x": "' + b"a" * (v.MAX_BODY_BYTES + 1) + b'"}'
        self.assertEqual(self.post(self.alpha, "orders/create", None, raw=big).status_code, 413)
        self.assertEqual(
            self.post(self.alpha, "orders/create", None, raw=b"[1, 2]").status_code, 400
        )
        self.assertEqual(
            self.post(self.alpha, "orders/create", None, raw=b"not json").status_code, 400
        )

    def test_duplicate_delivery_is_stored_once(self):
        for _ in range(3):
            self.assertEqual(
                self.post(
                    self.alpha, "orders/create", order_payload(1), webhook_id="same"
                ).status_code,
                200,
            )
        self.assertEqual(WebhookEvent.objects.count(), 1)
        # The same webhook ID from another store is a different event.
        self.post(self.beta, "orders/create", order_payload(1), webhook_id="same")
        self.assertEqual(WebhookEvent.objects.count(), 2)

    def test_failed_event_is_retried_then_reprocessed(self):
        admin = make_user("shop-admin@example.com", SUPER_ADMIN)
        self.post(self.alpha, "orders/create", order_payload(1))
        event = WebhookEvent.objects.get()
        with mock.patch.object(intake.ingest, "order", side_effect=RuntimeError):
            self.assertEqual(intake.process_event(event.pk), v.E_FAILED)
        event.refresh_from_db()
        self.assertEqual((event.attempts, event.last_error), (1, "RuntimeError"))
        self.assertIsNotNone(event.next_attempt_at)
        self.assertEqual(intake.reprocess(event.pk, actor=admin), v.E_PROCESSED)
        self.assertEqual(Order.objects.count(), 1)
        with self.assertRaises(intake.NotReprocessable):
            intake.reprocess(event.pk, actor=admin)

    def test_unsupported_topic_is_ignored(self):
        self.assertEqual(self.deliver(self.alpha, "themes/publish", {"id": 1}), v.E_IGNORED)


# --- orders, payments and financial rules --------------------------------------------------------
@tag("cloud")
@override_settings(**GATE)
class OrderAndFinanceTests(ShopifyCase):
    def test_order_appears_once_and_redelivery_never_duplicates(self):
        payload = order_payload(1001)
        self.deliver(self.alpha, "orders/create", payload)
        self.deliver(self.alpha, "orders/updated", payload)
        self.deliver(self.alpha, "orders/paid", payload)
        rows = self.sale(self.alpha, 1001)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["net_amount"], Decimal("250.00"))
        self.assertEqual(rows[0]["source_system"], "shopify")

    def test_stale_update_is_not_applied(self):
        self.deliver(
            self.alpha,
            "orders/updated",
            order_payload(1, total="300.00", updated="2026-12-02T10:00:00Z"),
        )
        self.deliver(
            self.alpha,
            "orders/updated",
            order_payload(1, total="100.00", updated="2026-12-01T10:00:00Z"),
        )
        self.assertEqual(Order.objects.get().total_price, Decimal("300.00"))

    def test_fulfilled_is_open_and_only_carrier_delivery_is_a_confirmed_sale(self):
        shipped = order_payload(
            1,
            fulfillment_status="fulfilled",
            fulfillments=[
                {
                    "id": 71,
                    "status": "success",
                    "shipment_status": "in_transit",
                    "updated_at": "2026-12-02T10:00:00Z",
                }
            ],
        )
        self.deliver(self.alpha, "orders/fulfilled", shipped)
        self.assertEqual(self.facts(self.alpha, 1)["financial_class"], "open")
        self.deliver(
            self.alpha,
            "fulfillments/update",
            {
                "id": 71,
                "order_id": 1,
                "status": "success",
                "shipment_status": "delivered",
                "updated_at": "2026-12-03T10:00:00Z",
            },
        )
        facts = self.facts(self.alpha, 1)
        self.assertEqual(facts["financial_class"], "confirmed")
        self.assertEqual(facts["net_amount"], Decimal("250.00"))

    def test_cancelled_and_refunded_orders(self):
        self.deliver(
            self.alpha, "orders/cancelled", order_payload(2, cancelled_at="2026-12-02T10:00:00Z")
        )
        self.assertEqual(self.facts(self.alpha, 2)["financial_class"], "cancelled")
        self.deliver(self.alpha, "orders/updated", order_payload(3, financial_status="refunded"))
        self.assertEqual(self.facts(self.alpha, 3)["financial_class"], "returned")

    def test_cod_is_recorded_not_verified_and_staff_can_verify(self):
        from apps.business import collection_verification as cv

        self.deliver(self.alpha, "orders/create", order_payload(5))
        self.deliver(self.alpha, "orders/paid", order_payload(5, financial_status="paid"))
        self.deliver(
            self.alpha,
            "order_transactions/create",
            {
                "id": 51,
                "order_id": 5,
                "kind": "sale",
                "status": "success",
                "gateway": "Cash on Delivery (COD)",
                "amount": "250.00",
                "currency": "EGP",
            },
        )
        facts = self.facts(self.alpha, 5)
        self.assertEqual(Decimal(facts["gateway_verified_amount"] or 0), Decimal(0))
        eligible, reason, remaining = cv.eligibility(facts, ready=True)
        self.assertTrue(eligible, reason)
        self.assertEqual(remaining, Decimal("250.00"))

    def test_gateway_payment_verified_only_after_graphql_confirms_the_gateway(self):
        self.deliver(self.alpha, "orders/create", order_payload(6, gateway="paymob"))
        self.deliver(
            self.alpha,
            "order_transactions/create",
            {
                "id": 61,
                "order_id": 6,
                "kind": "sale",
                "status": "success",
                "gateway": "paymob",
                "amount": "250.00",
                "currency": "EGP",
            },
        )
        self.assertEqual(
            Decimal(self.facts(self.alpha, 6)["gateway_verified_amount"] or 0), Decimal(0)
        )
        SimulatedProvider.pages[("alpha", "orders")] = [
            [
                {
                    "id": "gid://shopify/Order/6",
                    "legacyResourceId": "6",
                    "name": "#6",
                    "currencyCode": "EGP",
                    "displayFinancialStatus": "PAID",
                    "displayFulfillmentStatus": "UNFULFILLED",
                    "paymentGatewayNames": ["paymob"],
                    "totalPriceSet": {"shopMoney": {"amount": "250.00", "currencyCode": "EGP"}},
                    "currentTotalPriceSet": {
                        "shopMoney": {"amount": "250.00", "currencyCode": "EGP"}
                    },
                    "createdAt": "2026-12-01T10:00:00Z",
                    "updatedAt": "2026-12-01T11:00:00Z",
                    "transactions": [
                        {
                            "id": "gid://shopify/OrderTransaction/61",
                            "kind": "SALE",
                            "status": "SUCCESS",
                            "gateway": "paymob",
                            "manualPaymentGateway": False,
                            "amountSet": {"shopMoney": {"amount": "250.00", "currencyCode": "EGP"}},
                        }
                    ],
                }
            ]
        ]
        self.assertEqual(sync.run(self.alpha.pk, v.RUN_IMPORT).status, v.RUN_COMPLETED)
        facts = self.facts(self.alpha, 6)
        self.assertEqual(Decimal(facts["gateway_verified_amount"]), Decimal("250.00"))
        from apps.business import collection_verification as cv

        self.assertFalse(cv.eligibility(facts, ready=True)[0])  # not cash on delivery
        # A later webhook without the flag keeps the confirmation.
        self.deliver(
            self.alpha,
            "order_transactions/create",
            {
                "id": 61,
                "order_id": 6,
                "kind": "sale",
                "status": "success",
                "gateway": "paymob",
                "amount": "250.00",
                "currency": "EGP",
            },
        )
        self.assertTrue(Transaction.objects.get(pk="alpha:61").gateway_verified)

    def test_refund_counted_once(self):
        self.deliver(self.alpha, "orders/create", order_payload(7, gateway="paymob"))
        refund = {
            "id": 701,
            "order_id": 7,
            "created_at": "2026-12-03T10:00:00Z",
            "transactions": [
                {
                    "id": 702,
                    "order_id": 7,
                    "kind": "refund",
                    "status": "success",
                    "gateway": "paymob",
                    "amount": "50.00",
                    "currency": "EGP",
                }
            ],
        }
        self.deliver(self.alpha, "refunds/create", refund)
        self.deliver(self.alpha, "refunds/create", refund, webhook_id="again")
        with connection.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM unified.payment"
                " WHERE sale_key = 'shopify:alpha:7' AND kind = 'refund'"
            )
            self.assertEqual(cur.fetchone()[0], 1)

    def test_deleted_order_is_kept_marked_removed(self):
        self.deliver(self.alpha, "orders/create", order_payload(8))
        self.deliver(self.alpha, "orders/delete", {"id": 8})
        rows = self.sale(self.alpha, 8)
        self.assertEqual(len(rows), 1)
        self.assertIsNotNone(rows[0]["removed_at_source"])
        self.assertTrue(Order.objects.filter(pk="alpha:8").exists())

    def test_rows_cannot_be_deleted(self):
        self.deliver(self.alpha, "orders/create", order_payload(9))
        errors = (IntegrityError, InternalError, ProgrammingError)
        with self.assertRaises(errors), connection.cursor() as cur:
            cur.execute("DELETE FROM src_shopify.\"order\" WHERE key = 'alpha:9'")


# --- identity and multi-store isolation ----------------------------------------------------------
@tag("cloud")
@override_settings(**GATE)
class IdentityTests(ShopifyCase):
    def links(self, ref_type, external_id):
        return list(
            ExternalReference.objects.filter(
                system="shopify", reference_type=ref_type, external_id=external_id, status="active"
            )
        )

    def test_one_customer_across_two_stores(self):
        person = {
            "id": 501,
            "first_name": "Sample",
            "last_name": "Buyer",
            "phone": "01000000011",
            "updated_at": "2026-12-01T10:00:00Z",
        }
        self.deliver(self.alpha, "customers/create", person)
        self.deliver(self.beta, "customers/create", {**person, "id": 901})
        a = self.links("customer_account", "alpha:501")
        b = self.links("customer_account", "beta:901")
        self.assertEqual(len(a), 1)
        self.assertEqual(len(b), 1)
        self.assertEqual(a[0].customer_id, b[0].customer_id)  # same phone, one customer

    def test_website_cycles_never_resolve_shopify_identities(self):
        from apps.channel_sync import identity as ci

        Store.objects.filter(pk=self.alpha.pk).update(webhooks_enabled=True)
        self.post(
            self.alpha,
            "customers/create",
            {
                "id": 510,
                "first_name": "S",
                "phone": "01000000019",
                "updated_at": "2026-12-01T10:00:00Z",
            },
        )
        intake.apply(self.alpha, "customers/create", WebhookEvent.objects.get().payload)
        self.assertFalse([i for i in ci.pending_identities(None) if i.channel == "shopify"])
        self.assertEqual(len(ci.pending_identities("shopify")), 1)

    def test_guest_order_links_by_phone_and_sale_shows_the_customer(self):
        self.deliver(
            self.alpha,
            "customers/create",
            {
                "id": 502,
                "first_name": "Sample",
                "phone": "01000000012",
                "updated_at": "2026-12-01T10:00:00Z",
            },
        )
        customer_id = self.links("customer_account", "alpha:502")[0].customer_id
        self.deliver(self.beta, "orders/create", order_payload(20, phone="01000000012"))
        self.assertEqual(self.links("order_contact", "beta:20")[0].customer_id, customer_id)
        self.assertEqual(self.sale(self.beta, 20)[0]["customer_id"], customer_id)

    def test_email_conflict_goes_to_review(self):
        from apps.crm.models import IdentityReview

        self.deliver(
            self.alpha,
            "customers/create",
            {
                "id": 503,
                "first_name": "First",
                "phone": "01000000013",
                "email": "shared@example.invalid",
                "updated_at": "2026-12-01T10:00:00Z",
            },
        )
        self.deliver(
            self.alpha,
            "customers/create",
            {
                "id": 504,
                "first_name": "Second",
                "phone": "01000000014",
                "email": "shared@example.invalid",
                "updated_at": "2026-12-01T10:00:00Z",
            },
        )
        self.assertEqual(self.links("customer_account", "alpha:504"), [])
        self.assertTrue(
            IdentityReview.objects.filter(
                source_system_id="shopify", external_id="alpha:504"
            ).exists()
        )

    @override_settings(CRM_CHANNEL_LIFECYCLE_ENABLED=True)
    def test_lifecycle_counts_only_carrier_delivered_orders(self):
        from apps.crm.models import Customer as CrmCustomer

        self.deliver(
            self.alpha,
            "customers/create",
            {
                "id": 520,
                "first_name": "Sample",
                "phone": "01000000025",
                "updated_at": "2026-12-01T10:00:00Z",
            },
        )
        customer_id = self.links("customer_account", "alpha:520")[0].customer_id
        shipped = order_payload(
            52,
            customer={"id": 520},
            phone="01000000025",
            fulfillment_status="fulfilled",
            fulfillments=[
                {
                    "id": 521,
                    "status": "success",
                    "shipment_status": "in_transit",
                    "updated_at": "2026-12-02T10:00:00Z",
                }
            ],
        )
        self.deliver(self.alpha, "orders/fulfilled", shipped)
        self.assertEqual(CrmCustomer.objects.get(pk=customer_id).lifecycle_stage, "lead")
        self.deliver(
            self.alpha,
            "fulfillments/update",
            {
                "id": 521,
                "order_id": 52,
                "status": "success",
                "shipment_status": "delivered",
                "updated_at": "2026-12-03T10:00:00Z",
            },
        )
        self.assertEqual(CrmCustomer.objects.get(pk=customer_id).lifecycle_stage, "customer")

    def test_store_report_keeps_stores_apart(self):
        self.deliver(self.alpha, "orders/create", order_payload(30, total="100.00"))
        self.deliver(self.beta, "orders/create", order_payload(30, total="900.00"))
        report = selectors.store_report(store_ref="alpha", date_from=None, date_to=None)
        self.assertEqual([s["store_ref"] for s in report["stores"]], ["alpha"])
        self.assertEqual(Decimal(report["stores"][0]["order_value"]), Decimal("100.00"))
        both = selectors.store_report(store_ref=None, date_from=None, date_to=None)
        self.assertEqual(
            {s["store_ref"]: Decimal(s["order_value"]) for s in both["stores"]},
            {"alpha": Decimal("100.00"), "beta": Decimal("900.00")},
        )


# --- import, reconciliation, privacy, checkouts and administration -------------------------------
@tag("cloud")
@override_settings(**GATE)
class SyncAndAdministrationTests(ShopifyCase):
    def customer_node(self, cid, updated):
        return {
            "id": f"gid://shopify/Customer/{cid}",
            "legacyResourceId": str(cid),
            "firstName": "Sample",
            "defaultPhoneNumber": {"phoneNumber": f"0100000{cid:04d}"},
            "createdAt": "2026-12-01T00:00:00Z",
            "updatedAt": updated,
        }

    def test_import_is_idempotent_and_reconcile_uses_the_cursor(self):
        SimulatedProvider.pages[("alpha", "customers")] = [
            [self.customer_node(1, "2026-12-01T00:00:00Z")],
            [self.customer_node(2, "2026-12-01T00:00:00Z")],
        ]
        first = sync.run(self.alpha.pk, v.RUN_IMPORT)
        self.assertEqual(first.counts.get("customers:applied"), 2)
        sync.run(self.alpha.pk, v.RUN_IMPORT)
        from apps.shopify.models import Customer

        self.assertEqual(Customer.objects.filter(store=self.alpha).count(), 2)
        self.alpha.refresh_from_db()
        self.assertIsNotNone(self.alpha.reconcile_cursor)
        SimulatedProvider.calls.clear()
        run = sync.run(self.alpha.pk, v.RUN_RECONCILE)
        self.assertEqual(run.status, v.RUN_COMPLETED)
        self.assertTrue(all(call[2] is not None for call in SimulatedProvider.calls))  # since used
        self.assertFalse(Customer.objects.filter(store=self.beta).exists())  # other store untouched

    def test_failing_provider_records_a_failed_run_and_keeps_the_cursor(self):
        SimulatedProvider.failing.add("alpha")
        run = sync.run(self.alpha.pk, v.RUN_IMPORT)
        self.assertEqual((run.status, run.error_code), (v.RUN_FAILED, "connection_failed"))
        self.alpha.refresh_from_db()
        self.assertIsNone(self.alpha.reconcile_cursor)
        self.assertEqual(self.alpha.last_error, "connection_failed")

    def test_sync_refused_when_off(self):
        Store.objects.filter(pk=self.beta.pk).update(sync_enabled=False)
        with self.assertRaises(sync.SyncUnavailable):
            sync.run(self.beta.pk, v.RUN_IMPORT)
        with (
            override_settings(FTEC_SHOPIFY_SYNC_ENABLED=False),
            self.assertRaises(sync.SyncUnavailable),
        ):
            sync.run(self.alpha.pk, v.RUN_IMPORT)
        self.assertFalse(SyncRun.objects.exists())

    def test_customer_redaction_blanks_personal_data_but_keeps_amounts(self):
        self.deliver(
            self.alpha,
            "customers/create",
            {
                "id": 601,
                "first_name": "Sample",
                "phone": "01000000021",
                "email": "redact@example.invalid",
                "updated_at": "2026-12-01T10:00:00Z",
            },
        )
        self.deliver(
            self.alpha,
            "orders/create",
            order_payload(60, customer={"id": 601}, phone="01000000021"),
        )
        self.deliver(
            self.alpha,
            "customers/redact",
            {
                "shop_domain": self.alpha.shop_domain,
                "customer": {"id": 601},
                "orders_to_redact": [60],
            },
        )
        order = Order.objects.get(pk="alpha:60")
        self.assertEqual((order.contact_phone, order.contact_name), ("", ""))
        self.assertEqual(order.total_price, Decimal("250.00"))
        request = PrivacyRequest.objects.get()
        self.assertEqual(request.status, v.PRIVACY_COMPLETED)
        # A later order update does not bring the details back.
        self.deliver(
            self.alpha,
            "orders/updated",
            order_payload(
                60, customer={"id": 601}, phone="01000000021", updated="2026-12-05T10:00:00Z"
            ),
        )
        self.assertEqual(Order.objects.get(pk="alpha:60").contact_phone, "")

    def test_app_uninstalled_switches_the_store_off(self):
        self.deliver(self.alpha, "app/uninstalled", {"id": 1})
        self.alpha.refresh_from_db()
        self.assertEqual(self.alpha.status, v.STORE_UNINSTALLED)
        self.assertFalse(self.alpha.webhooks_enabled or self.alpha.sync_enabled)

    def test_abandoned_checkout_follow_up(self):
        admin = make_user("shop-admin2@example.com", SUPER_ADMIN)
        agent = make_user("shop-agent@example.com", AGENT)
        self.deliver(
            self.alpha,
            "customers/create",
            {
                "id": 701,
                "first_name": "Sample",
                "phone": "01000000031",
                "updated_at": "2026-12-01T10:00:00Z",
            },
        )
        self.deliver(
            self.alpha,
            "checkouts/create",
            {
                "id": 77,
                "customer": {"id": 701},
                "total_price": "80.00",
                "line_items": [{"title": "Lamp", "quantity": 1, "price": "80.00"}],
                "updated_at": "2026-12-01T10:00:00Z",
            },
        )
        checkout = AbandonedCheckout.objects.get()
        self.assertIsNone(checkout.opportunity_id)  # never automatic
        client = APIClient()
        client.force_authenticate(agent)
        path = f"/api/v1/shopify/checkouts/{checkout.key}/follow-up/"
        self.assertEqual(
            client.post(path, {"owner_id": str(agent.pk)}, format="json").status_code, 403
        )
        client.force_authenticate(admin)
        first = client.post(path, {"owner_id": str(agent.pk)}, format="json")
        self.assertIn(first.status_code, (200, 201), first.content)
        again = client.post(path, {"owner_id": str(agent.pk)}, format="json")
        self.assertIn(again.status_code, (200, 201))
        checkout.refresh_from_db()
        self.assertIsNotNone(checkout.opportunity_id)
        from apps.leads.models import Opportunity

        self.assertEqual(
            Opportunity.objects.filter(channel_reference=f"checkout:{checkout.key}").count(), 1
        )
        # Customer 360 shows the checkout.
        customer_id = ExternalReference.objects.get(
            system="shopify", external_id="alpha:701"
        ).customer_id
        with connection.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM unified.customer_360 WHERE customer_id = %s"
                " AND entry_type = 'abandoned_checkout'",
                [customer_id],
            )
            self.assertEqual(cur.fetchone()[0], 1)

    def test_checkout_workspace_details_and_scheduled_follow_up(self):
        """Unified abandoned checkouts (2027-01-01): source filter, read-only details, optional
        scheduled follow-up, reassignment with the owner the screen showed, no duplicates."""
        from datetime import timedelta

        from django.utils import timezone

        from apps.audit.models import AuditEvent
        from apps.leads.models import Opportunity

        admin = make_user("shop-admin-w@example.com", SUPER_ADMIN)
        agent = make_user("shop-agent-w1@example.com", AGENT)
        other = make_user("shop-agent-w2@example.com", AGENT)
        self.deliver(
            self.alpha,
            "customers/create",
            {
                "id": 702,
                "first_name": "Sample",
                "phone": "01000000032",
                "updated_at": "2026-12-01T10:00:00Z",
            },
        )
        for checkout_id, title in ((78, "Chair"), (79, "Sofa")):
            self.deliver(
                self.alpha,
                "checkouts/create",
                {
                    "id": checkout_id,
                    "customer": {"id": 702},
                    "email": "visitor@example.invalid",
                    "phone": "01000000032",
                    "currency": "EGP",
                    "total_price": "120.00",
                    "line_items": [{"title": title, "quantity": 2, "price": "60.00"}],
                    "abandoned_checkout_url": "https://example.invalid/recover",
                    "created_at": "2026-12-01T09:00:00Z",
                    "updated_at": "2026-12-01T10:00:00Z",
                },
            )
        first, second = "alpha:78", "alpha:79"
        client = APIClient()
        client.force_authenticate(admin)

        # Source filter: only Shopify provides abandoned checkouts.
        listing = client.get("/api/v1/shopify/checkouts/", {"source": "shopify"}).json()
        self.assertEqual((listing["count"], listing["sources"]), (2, ["shopify"]))
        self.assertEqual(
            client.get("/api/v1/shopify/checkouts/", {"source": "kent_wnl"}).json()["count"], 0
        )
        self.assertEqual(
            client.get("/api/v1/shopify/checkouts/", {"source": "websites"}).json()["count"], 2
        )
        self.assertEqual(
            client.get("/api/v1/shopify/checkouts/", {"source": "nowhere"}).status_code, 400
        )

        # Details: read only, no recovery link, nothing created or audited.
        audits = AuditEvent.objects.count()
        path = f"/api/v1/shopify/checkouts/{first}/"
        client.force_authenticate(agent)
        self.assertEqual(client.get(path).status_code, 403)
        client.force_authenticate(admin)
        detail = client.get(path).json()
        self.assertEqual(detail["reference"], "78")
        self.assertEqual(detail["contact_email"], "visitor@example.invalid")
        self.assertEqual(detail["lines"][0]["price"], "60.00")
        self.assertIsNone(detail["follow_up"])
        self.assertTrue(detail["can_follow_up"])
        self.assertIsNotNone(detail["customer_id"])
        self.assertNotIn("recovery_url", detail)
        self.assertEqual(AuditEvent.objects.count(), audits)
        self.assertFalse(Opportunity.objects.filter(channel_id="shopify").exists())
        self.assertEqual(client.get("/api/v1/shopify/checkouts/alpha:0/").status_code, 404)

        # A scheduled follow-up for an employee who handles calls.
        due = (timezone.now() + timedelta(days=1)).isoformat()
        follow = f"/api/v1/shopify/checkouts/{first}/follow-up/"
        created = client.post(follow, {"owner_id": str(agent.pk), "due_at": due}, format="json")
        self.assertEqual(created.status_code, 201, created.content)
        opportunity = Opportunity.objects.get(channel_reference=f"checkout:{first}")
        self.assertEqual(opportunity.owner_id, agent.pk)
        self.assertIsNotNone(opportunity.follow_up_due_at)
        self.assertEqual(created.json()["follow_up"]["owner"]["id"], str(agent.pk))
        actions = set(AuditEvent.objects.values_list("action", flat=True))
        self.assertIn(v.AUDIT_CHECKOUT_FOLLOW_UP, actions)
        self.assertIn(v.AUDIT_CHECKOUT_FOLLOW_UP_ASSIGNED, actions)

        # A second "first" request is refused: no overwrite, no second opportunity.
        again = client.post(follow, {"owner_id": str(other.pk), "due_at": due}, format="json")
        self.assertEqual(again.status_code, 409)
        self.assertEqual(again.json()["error"]["code"], "checkout_already_followed_up")

        # Reassignment with the owner the screen showed; a stale screen is refused.
        moved = client.post(
            follow,
            {"owner_id": str(other.pk), "due_at": due, "expected_owner_id": str(agent.pk)},
            format="json",
        )
        self.assertEqual(moved.status_code, 200, moved.content)
        opportunity.refresh_from_db()
        self.assertEqual(opportunity.owner_id, other.pk)
        self.assertTrue(
            AuditEvent.objects.filter(action=v.AUDIT_CHECKOUT_FOLLOW_UP_REASSIGNED).exists()
        )
        stale = client.post(
            follow,
            {"owner_id": str(agent.pk), "due_at": due, "expected_owner_id": str(agent.pk)},
            format="json",
        )
        self.assertEqual(stale.status_code, 409)

        # One open follow-up per employee and customer: the second checkout of the same customer
        # cannot be given to the same employee, and nothing is left behind.
        duplicate = client.post(
            f"/api/v1/shopify/checkouts/{second}/follow-up/",
            {"owner_id": str(other.pk), "due_at": due},
            format="json",
        )
        self.assertEqual(duplicate.status_code, 409)
        self.assertEqual(duplicate.json()["error"]["code"], "follow_up_exists")
        self.assertFalse(
            Opportunity.objects.filter(channel_reference=f"checkout:{second}").exists()
        )
        self.assertIsNone(AbandonedCheckout.objects.get(pk=second).opportunity_id)

        # The details and the list show the follow-up; the imported checkout is unchanged.
        detail = client.get(path).json()
        self.assertEqual(detail["follow_up"]["owner"]["id"], str(other.pk))
        rows = client.get("/api/v1/shopify/checkouts/").json()["results"]
        row = next(r for r in rows if r["key"] == first)
        self.assertEqual(row["follow_up_owner_name"], other.full_name)
        checkout = AbandonedCheckout.objects.get(pk=first)
        self.assertEqual(checkout.total_price, Decimal("120.00"))
        self.assertEqual(checkout.recovery_url, "https://example.invalid/recover")
        # Never a sale.
        with connection.cursor() as cur:
            cur.execute("SELECT count(*) FROM unified.sale WHERE source_system = 'shopify'")
            self.assertEqual(cur.fetchone()[0], 0)

    def test_customer_checkouts_hide_amounts_from_agents(self):
        agent = make_user("shop-agent9@example.com", AGENT)
        admin = make_user("shop-admin9@example.com", SUPER_ADMIN)
        self.deliver(
            self.alpha,
            "customers/create",
            {
                "id": 801,
                "first_name": "Sample",
                "phone": "01000000081",
                "updated_at": "2026-12-01T10:00:00Z",
            },
        )
        self.deliver(
            self.alpha,
            "checkouts/create",
            {
                "id": 88,
                "customer": {"id": 801},
                "total_price": "80.00",
                "line_items": [{"title": "Lamp", "quantity": 1, "price": "80.00"}],
                "updated_at": "2026-12-01T10:00:00Z",
            },
        )
        customer_id = ExternalReference.objects.get(
            system="shopify", external_id="alpha:801"
        ).customer_id
        path = f"/api/v1/shopify/customers/{customer_id}/checkouts/"
        client = APIClient()
        client.force_authenticate(agent)
        row = client.get(path).json()["results"][0]
        self.assertIsNone(row["total_price"])
        self.assertEqual(row["lines"], [{"title": "Lamp", "quantity": 1}])
        client.force_authenticate(admin)
        row = client.get(path).json()["results"][0]
        self.assertEqual(Decimal(str(row["total_price"])), Decimal("80.00"))

    def test_activation_needs_approval_outside_test_and_shows_the_channel(self):
        from apps.crm.models import SourceSystem

        admin = make_user("shop-admin3@example.com", SUPER_ADMIN)
        store = make_store(
            "gamma", status=v.STORE_DISABLED, webhooks_enabled=False, sync_enabled=False
        )
        SourceSystem.objects.filter(code="shopify").update(is_active=False)
        with override_settings(FTEC_ENVIRONMENT="production", FTEC_SHOPIFY_ACTIVATION_APPROVAL=""):
            with self.assertRaises(services.ActivationNotApproved):
                services.set_switches(store.pk, status=v.STORE_ACTIVE, actor=admin)
            # Switching off never needs the approval.
            services.set_switches(self.alpha.pk, status=v.STORE_PAUSED, actor=admin)
        self.assertFalse(SourceSystem.objects.get(code="shopify").is_active)
        services.set_switches(store.pk, status=v.STORE_ACTIVE, actor=admin)
        self.assertTrue(SourceSystem.objects.get(code="shopify").is_active)

    def test_management_endpoints_need_the_permission(self):
        agent = make_user("shop-agent2@example.com", AGENT)
        admin = make_user("shop-admin4@example.com", SUPER_ADMIN)
        client = APIClient()
        client.force_authenticate(agent)
        self.assertEqual(client.get("/api/v1/shopify/overview/").status_code, 403)
        self.assertEqual(client.get("/api/v1/shopify/report/").status_code, 403)
        client.force_authenticate(admin)
        self.assertEqual(client.get("/api/v1/shopify/overview/").status_code, 200)
        created = client.post(
            "/api/v1/shopify/stores/",
            {
                "ref": "delta",
                "shop_domain": "delta-demo.myshopify.com",
                "name_ar": "دلتا",
                "name_en": "Delta",
                "currency": "EGP",
                "credential_ref": "DELTA",
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.content)
        self.assertNotIn("secret", json.dumps(created.json()).lower())
        dup = client.post(
            "/api/v1/shopify/stores/",
            {
                "ref": "delta",
                "shop_domain": "delta-demo.myshopify.com",
                "name_ar": "دلتا",
                "name_en": "Delta",
                "currency": "EGP",
                "credential_ref": "DELTA",
            },
            format="json",
        )
        self.assertEqual(dup.status_code, 409)

    def test_payload_purge(self):
        self.deliver(self.alpha, "orders/create", order_payload(90))
        WebhookEvent.objects.update(received_at="2026-01-01T00:00:00Z")
        with override_settings(FTEC_SHOPIFY_PAYLOAD_RETENTION_DAYS=30):
            self.assertEqual(intake.purge_payloads(), 1)
        self.assertEqual(WebhookEvent.objects.get().payload, {})


__all__ = ["ingest"]
