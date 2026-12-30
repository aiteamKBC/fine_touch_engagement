"""Offline tests for the Shopify integration (B049, T037): no database, no network.

Synthetic payloads only; nothing here resembles a real store or person.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from apps.shopify import activation, parsing, registry, signatures
from apps.shopify import vocabulary as v
from apps.shopify.adapters.base import ProviderUnavailable, StoreRef
from apps.shopify.adapters.simulated import SimulatedProvider


class SignatureTests(SimpleTestCase):
    def test_valid_signature_is_accepted(self):
        body = b'{"id": 1}'
        header = signatures.compute("secret-a", body)
        self.assertTrue(signatures.verify(["secret-a"], body, header))

    def test_previous_secret_is_accepted_during_rotation(self):
        body = b'{"id": 1}'
        header = signatures.compute("old-secret", body)
        self.assertTrue(signatures.verify(["new-secret", "old-secret"], body, header))

    def test_wrong_secret_missing_header_or_changed_body_is_refused(self):
        body = b'{"id": 1}'
        header = signatures.compute("secret-a", body)
        self.assertFalse(signatures.verify(["secret-b"], body, header))
        self.assertFalse(signatures.verify(["secret-a"], body, None))
        self.assertFalse(signatures.verify(["secret-a"], body, ""))
        self.assertFalse(signatures.verify(["secret-a"], b'{"id": 2}', header))
        self.assertFalse(signatures.verify([], body, header))

    def test_signature_is_base64_hmac_sha256(self):
        # Fixed vector: base64(HMAC-SHA256("key", "body")).
        self.assertEqual(
            signatures.compute("key", b"body"), "UVquEztDXUAAlWcx9orlz164XU8NxqVG0r/NNZXsGuE="
        )


class PrimitiveTests(SimpleTestCase):
    def test_gid_and_money(self):
        self.assertEqual(parsing.gid_id("gid://shopify/Order/1234?x=1"), 1234)
        self.assertEqual(parsing.gid_id(55), 55)
        self.assertIsNone(parsing.gid_id("abc"))
        self.assertEqual(parsing.money("10.5"), Decimal("10.50"))
        self.assertEqual(
            parsing.money({"shopMoney": {"amount": "7.25", "currencyCode": "EGP"}}), Decimal("7.25")
        )
        self.assertIsNone(parsing.money("x"))

    def test_when_requires_timezone(self):
        self.assertEqual(
            parsing.when("2026-12-01T10:00:00Z"), datetime(2026, 12, 1, 10, tzinfo=UTC)
        )
        self.assertIsNone(parsing.when("2026-12-01T10:00:00"))
        self.assertIsNone(parsing.when("not a date"))

    def test_payment_method(self):
        self.assertEqual(parsing.payment_method(["Cash on Delivery (COD)"]), v.METHOD_COD)
        self.assertEqual(parsing.payment_method(["manual"]), v.METHOD_MANUAL)
        self.assertEqual(parsing.payment_method([]), v.METHOD_MANUAL)
        self.assertEqual(parsing.payment_method(["paymob"]), "paymob")

    def test_utm_from_landing_page(self):
        result = parsing.utm("/products/x?utm_source=facebook&utm_medium=cpc&utm_campaign=winter")
        self.assertEqual(
            result, {"utm_source": "facebook", "utm_medium": "cpc", "utm_campaign": "winter"}
        )
        self.assertEqual(parsing.utm("")["utm_source"], "")


class GatewayVerificationTests(SimpleTestCase):
    base = {
        "kind": "sale",
        "status": "success",
        "test": False,
        "manual_gateway": False,
        "payment_method": "paymob",
    }

    def test_confirmed_gateway_sale_is_verified(self):
        self.assertTrue(parsing.gateway_verified(self.base))

    def test_cod_manual_test_failed_or_unconfirmed_is_not_verified(self):
        for change in (
            {"payment_method": v.METHOD_COD},
            {"payment_method": v.METHOD_MANUAL},
            {"test": True},
            {"status": "failure"},
            {"kind": "refund"},
            {"manual_gateway": None},
            {"manual_gateway": True},
        ):
            with self.subTest(change=change):
                self.assertFalse(parsing.gateway_verified({**self.base, **change}))

    def test_webhook_transaction_waits_for_graphql_confirmation(self):
        item = parsing.transaction_from_webhook(
            {
                "id": 9,
                "order_id": 1,
                "kind": "sale",
                "status": "success",
                "gateway": "paymob",
                "amount": "100.00",
                "currency": "USD",
                "amount_set": {"shop_money": {"amount": "5000.00", "currency_code": "EGP"}},
            }
        )
        self.assertIsNone(item["manual_gateway"])
        self.assertFalse(item["gateway_verified"])
        self.assertEqual(item["amount"], Decimal("5000.00"))  # shop currency preferred
        self.assertEqual(item["currency"], "EGP")

    def test_graphql_manual_flag(self):
        node = {
            "id": "gid://shopify/OrderTransaction/9",
            "kind": "SALE",
            "status": "SUCCESS",
            "gateway": "paymob",
            "manualPaymentGateway": False,
            "amountSet": {"shopMoney": {"amount": "100.00", "currencyCode": "EGP"}},
        }
        self.assertTrue(parsing.transaction_from_graphql(node, 1)["gateway_verified"])
        manual = parsing.transaction_from_graphql({**node, "manualPaymentGateway": True}, 1)
        self.assertEqual(manual["payment_method"], v.METHOD_MANUAL)
        self.assertFalse(manual["gateway_verified"])


class ParsingTests(SimpleTestCase):
    def test_order_webhook(self):
        data = parsing.order_from_webhook(
            {
                "id": 1001,
                "name": "#1001",
                "currency": "EGP",
                "total_price": "250.00",
                "current_total_price": "250.00",
                "financial_status": "pending",
                "fulfillment_status": None,
                "payment_gateway_names": ["Cash on Delivery (COD)"],
                "created_at": "2026-12-01T10:00:00Z",
                "updated_at": "2026-12-01T10:00:00Z",
                "customer": {"id": 501, "first_name": "Sample", "last_name": "Buyer"},
                "shipping_address": {"phone": "01000000001", "city": "Cairo"},
                "landing_site": "/?utm_source=instagram&utm_campaign=launch",
                "line_items": [{"id": 1, "title": "Item", "quantity": 2, "price": "125.00"}],
                "fulfillments": [{"id": 7, "status": "success", "shipment_status": "delivered"}],
                "refunds": [],
            }
        )
        self.assertEqual(data["payment_method"], v.METHOD_COD)
        self.assertEqual(data["customer_id"], 501)
        self.assertEqual(data["contact_phone"], "01000000001")
        self.assertEqual(data["utm_source"], "instagram")
        self.assertIsNone(data["transactions"])
        self.assertEqual(data["fulfillments"][0]["order_id"], 1001)
        self.assertEqual(data["lines"][0]["quantity"], 2)

    def test_order_graphql(self):
        data = parsing.order_from_graphql(
            {
                "id": "gid://shopify/Order/1001",
                "legacyResourceId": "1001",
                "name": "#1001",
                "currencyCode": "EGP",
                "displayFinancialStatus": "PAID",
                "displayFulfillmentStatus": "FULFILLED",
                "paymentGatewayNames": ["paymob"],
                "totalPriceSet": {"shopMoney": {"amount": "300.00", "currencyCode": "EGP"}},
                "createdAt": "2026-12-01T10:00:00Z",
                "updatedAt": "2026-12-02T10:00:00Z",
                "transactions": [
                    {
                        "id": "gid://shopify/OrderTransaction/9",
                        "kind": "SALE",
                        "status": "SUCCESS",
                        "gateway": "paymob",
                        "manualPaymentGateway": False,
                        "amountSet": {"shopMoney": {"amount": "300.00", "currencyCode": "EGP"}},
                    }
                ],
                "fulfillments": [
                    {
                        "id": "gid://shopify/Fulfillment/7",
                        "status": "SUCCESS",
                        "displayStatus": "DELIVERED",
                    }
                ],
            }
        )
        self.assertEqual(data["id"], 1001)
        self.assertEqual(data["fulfillment_status"], "fulfilled")
        self.assertEqual(data["financial_status"], "paid")
        self.assertTrue(data["transactions"][0]["gateway_verified"])
        self.assertEqual(data["fulfillments"][0]["shipment_status"], "delivered")

    def test_customer_and_product(self):
        customer = parsing.customer_from_webhook(
            {
                "id": 501,
                "first_name": "Sample",
                "phone": "+201000000001",
                "addresses": [{"id": 11, "city": "Giza", "default": True}, {"city": "no id"}],
            }
        )
        self.assertEqual(len(customer["addresses"]), 1)
        self.assertTrue(customer["addresses"][0]["is_default"])
        product = parsing.product_from_webhook(
            {
                "id": 3,
                "title": "Chair",
                "body_html": "<p>Soft &amp; strong</p>",
                "options": [{"name": "Colour"}],
                "variants": [{"id": 31, "price": "99.90", "option1": "Red", "sku": "CH-R"}],
                "images": [{"id": 1, "src": "https://cdn.example.invalid/a.jpg", "position": 1}],
            }
        )
        self.assertEqual(product["description"], "Soft & strong")
        self.assertEqual(product["variants"][0]["options"], {"Colour": "Red"})
        self.assertEqual(product["media"][0]["position"], 1)

    def test_checkout(self):
        data = parsing.checkout_from_webhook(
            {
                "id": 77,
                "email": "shopper@example.invalid",
                "total_price": "80.00",
                "line_items": [{"title": "Lamp", "quantity": 1, "price": "80.00"}],
            }
        )
        self.assertEqual(data["total_price"], Decimal("80.00"))
        self.assertEqual(data["lines"][0]["title"], "Lamp")


class ActivationAndRegistryTests(SimpleTestCase):
    @override_settings(FTEC_ENVIRONMENT="production", FTEC_SHOPIFY_ACTIVATION_APPROVAL="")
    def test_production_without_approval_is_closed(self):
        self.assertFalse(activation.approved())
        self.assertIsNotNone(registry.configuration_error("graphql", "production"))
        self.assertIsNotNone(registry.configuration_error("simulated", "production"))

    @override_settings(
        FTEC_ENVIRONMENT="production", FTEC_SHOPIFY_ACTIVATION_APPROVAL="owner 2027-01-01"
    )
    def test_approval_opens_graphql_but_never_the_simulator(self):
        self.assertTrue(activation.approved())
        self.assertIsNone(registry.configuration_error("graphql", "production"))
        self.assertIsNotNone(registry.configuration_error("simulated", "production"))

    @override_settings(FTEC_ENVIRONMENT="test", FTEC_SHOPIFY_PROVIDER="disabled")
    def test_disabled_provider_is_not_live(self):
        self.assertFalse(registry.live())

    @override_settings(FTEC_ENVIRONMENT="production", FTEC_SHOPIFY_PROVIDER="simulated")
    def test_simulator_refused_outside_test(self):
        with self.assertRaises(ImproperlyConfigured):
            registry.get_provider()

    def test_unknown_provider(self):
        self.assertIsNotNone(registry.configuration_error("nope", "test"))

    def test_defaults_are_off(self):
        from django.conf import settings

        self.assertFalse(getattr(settings, "FTEC_SHOPIFY_WEBHOOKS_ENABLED", False))
        self.assertFalse(getattr(settings, "FTEC_SHOPIFY_SYNC_ENABLED", False))


class SimulatedProviderTests(SimpleTestCase):
    def tearDown(self):
        SimulatedProvider.reset()

    def test_pages_and_since_filter(self):
        ref = StoreRef(ref="alpha", shop_domain="alpha.myshopify.com", credential_ref="ALPHA")
        SimulatedProvider.pages[("alpha", "orders")] = [
            [{"id": "1", "updatedAt": "2026-12-01T00:00:00Z"}],
            [{"id": "2", "updatedAt": "2026-12-05T00:00:00Z"}],
        ]
        provider = SimulatedProvider()
        first = provider.fetch_page(ref, "orders", since=None, cursor=None)
        self.assertEqual(first.next_cursor, "1")
        second = provider.fetch_page(
            ref, "orders", since=datetime(2026, 12, 3, tzinfo=UTC), cursor="1"
        )
        self.assertEqual([n["id"] for n in second.nodes], ["2"])
        self.assertIsNone(second.next_cursor)


class StatusMapTests(SimpleTestCase):
    def test_only_carrier_delivery_is_a_confirmed_sale(self):
        confirmed = [row for row in v.STATUS_MAP if row[4] is True]
        self.assertEqual([row[2] for row in confirmed], [v.DERIVED_DELIVERED])
        fulfilled = next(row for row in v.STATUS_MAP if row[2] == v.DERIVED_FULFILLED)
        self.assertEqual(fulfilled[3], "open")


class GraphqlAdapterTests(SimpleTestCase):
    """The real adapter with the network mocked (no Shopify call): token request shape and the
    handling of withheld protected fields (B049 finalisation, official documentation checked
    2026-12-30)."""

    def setUp(self):
        from apps.shopify.adapters import graphql

        self.graphql = graphql
        graphql._TOKENS.clear()
        self.addCleanup(graphql._TOKENS.clear)
        self.store = SimpleNamespace(
            ref="alpha", shop_domain="alpha-demo.myshopify.com", credential_ref="ALPHA"
        )
        env = mock.patch.dict(
            "os.environ",
            {"FTEC_SHOPIFY_CLIENT_ID_ALPHA": "id", "FTEC_SHOPIFY_CLIENT_SECRET_ALPHA": "secret"},
        )
        env.start()
        self.addCleanup(env.stop)

    def _responses(self, *bodies):
        calls = []

        def urlopen(request, timeout=None):
            calls.append(request)
            response = mock.MagicMock()
            response.read.return_value = json.dumps(bodies[len(calls) - 1]).encode()
            response.__enter__.return_value = response
            return response

        return calls, mock.patch.object(self.graphql.urllib.request, "urlopen", urlopen)

    def test_token_request_is_form_encoded_client_credentials(self):
        page = {"customers": {"nodes": [], "pageInfo": {"hasNextPage": False}}}
        calls, patch = self._responses(
            {"access_token": "t", "scope": "read_customers", "expires_in": 86399}, {"data": page}
        )
        with patch:
            self.graphql.GraphqlProvider().fetch_page(
                self.store, "customers", since=None, cursor=None
            )
        token = calls[0]
        self.assertTrue(token.full_url.endswith("/admin/oauth/access_token"))
        self.assertEqual(token.headers["Content-type"], "application/x-www-form-urlencoded")
        self.assertIn(b"grant_type=client_credentials", token.data)
        self.assertNotIn(b"scope", token.data)
        self.assertEqual(calls[1].headers["X-shopify-access-token"], "t")

    def test_withheld_protected_fields_keep_the_page(self):
        node = {"id": "gid://shopify/Customer/1", "firstName": None}
        body = {
            "data": {"customers": {"nodes": [node], "pageInfo": {"hasNextPage": False}}},
            "errors": [
                {
                    "message": "This app is not approved to use the firstName field.",
                    "path": ["customers", "nodes", 0, "firstName"],
                }
            ],
        }
        _, patch = self._responses({"access_token": "t", "expires_in": 86399}, body)
        with patch:
            page = self.graphql.GraphqlProvider().fetch_page(
                self.store, "customers", since=None, cursor=None
            )
        self.assertEqual((len(page.nodes), page.withheld), (1, 1))

    def test_query_level_errors_fail_the_run(self):
        body = {"errors": [{"message": "Access denied", "extensions": {"code": "ACCESS_DENIED"}}]}
        _, patch = self._responses({"access_token": "t", "expires_in": 86399}, body)
        with patch, self.assertRaises(ProviderUnavailable) as raised:
            self.graphql.GraphqlProvider().fetch_page(
                self.store, "customers", since=None, cursor=None
            )
        self.assertEqual(raised.exception.code, "query_refused")
