"""Business CRM API (B040 / T028): permissions per role (D13), the channel parameter, input
validation and the removal of sales amounts for users without `business.view_sales`.

Offline: selectors and services are mocked, so no query reaches any database. The live checks
against the central CRM data run as read-only, rolled-back scripts (see the implementation
checkpoint), never as tests.
"""

import uuid
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase
from django.urls import resolve
from rest_framework.test import APIRequestFactory, force_authenticate

from apps.business import permissions as p
from apps.business import selectors

AGENT_PERMS = {p.VIEW_CUSTOMERS, p.MANAGE_CUSTOMERS, p.VIEW_CATALOGUE}
ADMIN_PERMS = {*AGENT_PERMS, p.VIEW_SALES, p.VIEW_QUOTES, p.VIEW_REPORTS, p.REVIEW_DATA}
CUSTOMER_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000c1")
MASTER_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000d1")
REVIEW_ID = uuid.UUID("0190c0de-0000-7000-8000-0000000000e1")
CHANNELS = [
    {"code": "kent_wnl", "name_ar": "كنت", "name_en": "Kent WNL"},
    {"code": "kent_fine_touch", "name_ar": "كنت فاين تاتش", "name_en": "Kent Fine Touch"},
]
FIGURES = {
    "orders": 2,
    "order_value": "100.00",
    "confirmed_sales": 1,
    "confirmed_sales_value": "60.00",
    "returns": 0,
    "returns_value": "0",
    "cancelled": 1,
    "cancelled_value": "40.00",
}


def person(perms, **extra):
    values = {
        "pk": 1,
        "id": 1,
        "is_authenticated": True,
        "is_superuser": False,
        "is_staff": False,
        "has_perm": lambda perm: perm in perms,
    }
    values.update(extra)
    return SimpleNamespace(**values)


AGENT = person(AGENT_PERMS)
ADMIN = person(ADMIN_PERMS)
NOBODY = person(set())


def call(user, method, path, data=None):
    match = resolve(path.split("?")[0])
    request = getattr(APIRequestFactory(), method)(path, data or {}, format="json")
    if user is not None:
        force_authenticate(request, user=user)
    response = match.func(request, *match.args, **match.kwargs)
    response.render()
    return response


def page(rows, **extra):
    return {"results": rows, "count": len(rows), "page": 1, "page_size": 25, **extra}


@mock.patch.object(selectors, "channels", return_value=CHANNELS)
class PermissionTests(SimpleTestCase):
    """Agents: customers (view, manage) and the catalogue only. Super Admins: everything."""

    ADMIN_ONLY_GETS = (
        ("/api/v1/crm/dashboard/", "dashboard"),
        ("/api/v1/crm/reports/sales/", "sales_report"),
        ("/api/v1/crm/sales/", "sales"),
        ("/api/v1/crm/sales/kent_wnl:1/", "sale_detail"),
        ("/api/v1/crm/payments/", "payments"),
        ("/api/v1/crm/quotes/", "quote_requests"),
        ("/api/v1/crm/quotes/kent_wnl:1/", "quote_detail"),
        ("/api/v1/crm/opportunities/", "opportunities"),
        ("/api/v1/crm/review/identities/", "identity_reviews"),
        ("/api/v1/crm/review/products/", "product_suggestions"),
        ("/api/v1/crm/review/test-records/", "test_records"),
        ("/api/v1/crm/review/historical/", "held_historical_rows"),
    )
    SHARED_GETS = (
        ("/api/v1/crm/customers/", "customers"),
        ("/api/v1/crm/products/", "products"),
        ("/api/v1/crm/catalogue/", "master_catalogue"),
    )

    def test_agent_is_refused_admin_screens_without_reading_data(self, _channels):
        for path, name in self.ADMIN_ONLY_GETS:
            with self.subTest(path=path), mock.patch.object(selectors, name) as selector:
                self.assertEqual(call(AGENT, "get", path).status_code, 403)
                selector.assert_not_called()

    def test_super_admin_reaches_every_screen(self, _channels):
        for path, name in self.ADMIN_ONLY_GETS + self.SHARED_GETS:
            with self.subTest(path=path), mock.patch.object(selectors, name, return_value={}):
                self.assertEqual(call(ADMIN, "get", path).status_code, 200)

    def test_agent_reaches_customers_and_catalogue(self, _channels):
        for path, name in self.SHARED_GETS:
            with self.subTest(path=path), mock.patch.object(selectors, name, return_value={}):
                self.assertEqual(call(AGENT, "get", path).status_code, 200)

    def test_users_without_a_business_permission_are_refused(self, _channels):
        for path in ("/api/v1/crm/channels/", "/api/v1/crm/customers/", "/api/v1/crm/products/"):
            with self.subTest(path=path):
                self.assertEqual(call(NOBODY, "get", path).status_code, 403)

    def test_anonymous_and_superuser_accounts_are_refused(self, _channels):
        root = person(ADMIN_PERMS, is_superuser=True)
        with mock.patch.object(selectors, "customers") as selector:
            self.assertIn(call(None, "get", "/api/v1/crm/customers/").status_code, (401, 403))
            self.assertEqual(call(root, "get", "/api/v1/crm/customers/").status_code, 403)
            selector.assert_not_called()

    def test_agent_cannot_take_review_or_catalogue_decisions(self, _channels):
        posts = (
            (f"/api/v1/crm/review/products/{MASTER_ID}/decide/", {"confirm": True}),
            (f"/api/v1/crm/review/identities/{REVIEW_ID}/dismiss/", {"mark_test": True}),
            (f"/api/v1/crm/review/identities/{REVIEW_ID}/create/", {}),
            ("/api/v1/crm/products/kent_wnl:1/link/", {"kind": "item", "name_en": "x"}),
            (
                "/api/v1/crm/review/test-records/",
                {"channel": "kent_wnl", "entity": "order", "source_pk": "1"},
            ),
        )
        with mock.patch("apps.business.services.decide_master") as decide:
            for path, body in posts:
                with self.subTest(path=path):
                    self.assertEqual(call(AGENT, "post", path, body).status_code, 403)
            decide.assert_not_called()

    def test_channel_list_is_open_to_any_business_role(self, _channels):
        response = call(AGENT, "get", "/api/v1/crm/channels/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [c["code"] for c in response.data["channels"]], ["kent_wnl", "kent_fine_touch"]
        )


@mock.patch.object(selectors, "channels", return_value=CHANNELS)
class ChannelParameterTests(SimpleTestCase):
    """The Global Channel Selector sends `channel`; the server validates and applies it."""

    def test_all_and_empty_mean_every_channel(self, _channels):
        for value in ("", "all"):
            with (
                self.subTest(value=value),
                mock.patch.object(selectors, "dashboard", return_value={}) as dashboard,
            ):
                call(ADMIN, "get", f"/api/v1/crm/dashboard/?channel={value}")
                self.assertIsNone(dashboard.call_args.kwargs["channel"])

    def test_a_known_channel_is_passed_to_the_selector(self, _channels):
        for code in ("kent_wnl", "kent_fine_touch"):
            with (
                self.subTest(code=code),
                mock.patch.object(selectors, "sales", return_value=page([], summary={})) as sales,
            ):
                self.assertEqual(
                    call(ADMIN, "get", f"/api/v1/crm/sales/?channel={code}").status_code, 200
                )
                self.assertEqual(sales.call_args.kwargs["channel"], code)

    def test_an_unknown_channel_is_rejected(self, _channels):
        with mock.patch.object(selectors, "customers") as customers:
            response = call(AGENT, "get", "/api/v1/crm/customers/?channel=other_shop")
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.data["error"]["code"], "invalid_channel")
            customers.assert_not_called()

    def test_reversed_date_range_and_oversized_pages_are_rejected(self, _channels):
        with mock.patch.object(selectors, "sales") as sales:
            bad = (
                "/api/v1/crm/sales/?date_from=2026-12-31&date_to=2026-01-01",
                "/api/v1/crm/sales/?page_size=500",
                "/api/v1/crm/sales/?order_status=shipped_somewhere",
            )
            for path in bad:
                with self.subTest(path=path):
                    self.assertEqual(call(ADMIN, "get", path).status_code, 400)
            sales.assert_not_called()


@mock.patch.object(selectors, "channels", return_value=CHANNELS)
class SalesAmountRedactionTests(SimpleTestCase):
    """Agents see work-related customer activity but never sales or payment amounts (D13)."""

    def _sales_page(self):
        return page(
            [{"sale_key": "kent_wnl:1", "net_amount": "100.00", "order_status": "completed"}],
            summary=dict(FIGURES),
        )

    def test_customer_orders_lose_amounts_for_agents(self, _channels):
        path = f"/api/v1/crm/customers/{CUSTOMER_ID}/sales/"
        with mock.patch.object(selectors, "sales", return_value=self._sales_page()):
            data = call(AGENT, "get", path).data
        self.assertIsNone(data["results"][0]["net_amount"])
        self.assertEqual(data["results"][0]["order_status"], "completed")
        self.assertEqual(data["summary"]["orders"], 2)
        self.assertTrue(all(v is None for k, v in data["summary"].items() if k.endswith("_value")))

    def test_customer_orders_keep_amounts_for_super_admins(self, _channels):
        path = f"/api/v1/crm/customers/{CUSTOMER_ID}/sales/"
        with mock.patch.object(selectors, "sales", return_value=self._sales_page()):
            data = call(ADMIN, "get", path).data
        self.assertEqual(data["results"][0]["net_amount"], "100.00")
        self.assertEqual(data["summary"]["confirmed_sales_value"], "60.00")

    def test_timeline_amounts_are_removed_for_agents(self, _channels):
        rows = [{"entry_type": "sale", "amount": "100.00"}, {"entry_type": "call", "amount": None}]
        path = f"/api/v1/crm/customers/{CUSTOMER_ID}/timeline/"
        for user, expected in ((AGENT, None), (ADMIN, "100.00")):
            with (
                self.subTest(admin=user is ADMIN),
                mock.patch.object(
                    selectors, "customer_timeline", return_value=page([dict(r) for r in rows])
                ),
            ):
                self.assertEqual(call(user, "get", path).data["results"][0]["amount"], expected)

    def test_profile_and_product_ask_for_sales_only_with_permission(self, _channels):
        for user, expected in ((AGENT, False), (ADMIN, True)):
            with self.subTest(admin=expected):
                with mock.patch.object(selectors, "customer_profile", return_value={}) as profile:
                    call(user, "get", f"/api/v1/crm/customers/{CUSTOMER_ID}/")
                    self.assertIs(profile.call_args.kwargs["with_sales"], expected)
                with mock.patch.object(selectors, "product_detail", return_value={}) as product:
                    call(user, "get", "/api/v1/crm/products/kent_wnl:1/")
                    self.assertIs(product.call_args.kwargs["with_sales"], expected)
                with mock.patch.object(selectors, "customers", return_value=page([])) as listing:
                    call(user, "get", "/api/v1/crm/customers/")
                    self.assertIs(listing.call_args.kwargs["with_sales"], expected)


class CustomerProfileSelectorTests(SimpleTestCase):
    """customer_profile itself drops every sales value when with_sales is False."""

    def _run(self, with_sales):
        customer = {"id": CUSTOMER_ID, "full_name": "Sample"}
        summary = {**FIGURES, "first_sale_date": None, "last_sale_date": None}
        activity = [
            {"channel_code": "kent_wnl", "orders": 1, "confirmed_sales_value": "60.00"},
            {"channel_code": "kent_fine_touch", "orders": 1, "confirmed_sales_value": "0"},
        ]
        answers = {"customer": [customer, dict(summary)], "rows": [[], [], [], activity]}
        with (
            mock.patch.object(selectors, "one", side_effect=answers["customer"]),
            mock.patch.object(selectors, "rows", side_effect=answers["rows"]),
            mock.patch("apps.business.lifecycle.lifecycle_check", return_value={}),
            mock.patch.object(selectors, "payment_figures", return_value={}),
            mock.patch("apps.business.merge.merge_history", return_value=[]),
            mock.patch("apps.business.interactions.of_customer", return_value=[]),
        ):
            return selectors.customer_profile(CUSTOMER_ID, with_sales=with_sales)

    def test_values_are_removed_without_view_sales(self):
        data = self._run(with_sales=False)
        self.assertFalse(any(k.endswith("_value") for k in data["summary"]))
        self.assertEqual(data["summary"]["orders"], 2)
        for activity in data["channel_activity"]:
            self.assertNotIn("confirmed_sales_value", activity)
            self.assertEqual(activity["orders"], 1)

    def test_values_are_kept_with_view_sales(self):
        data = self._run(with_sales=True)
        self.assertEqual(data["summary"]["order_value"], "100.00")
        self.assertEqual(data["channel_activity"][0]["confirmed_sales_value"], "60.00")


@mock.patch.object(selectors, "channels", return_value=CHANNELS)
class CustomerWriteTests(SimpleTestCase):
    """Agents may create and update customers (manage_customers); the backend validates input."""

    def test_agent_creates_a_customer_through_the_service(self, _channels):
        registration = SimpleNamespace(customer_id=CUSTOMER_ID, created=True)
        body = {"idempotency_key": "ui-0001-abcd", "full_name": "Sample", "phone": "01000000000"}
        with mock.patch(
            "apps.business.services.create_customer", return_value=registration
        ) as create:
            response = call(AGENT, "post", "/api/v1/crm/customers/", body)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(create.call_args.kwargs["phone"], "01000000000")

    def test_invalid_input_never_reaches_the_service(self, _channels):
        bad = (
            {"full_name": "No key"},
            {"idempotency_key": "short", "full_name": "x"},
            {"idempotency_key": "ui-0001-abcd", "customer_type": "robot"},
        )
        with mock.patch("apps.business.services.create_customer") as create:
            for body in bad:
                with self.subTest(body=body):
                    self.assertEqual(
                        call(AGENT, "post", "/api/v1/crm/customers/", body).status_code, 400
                    )
            create.assert_not_called()

    def test_update_requires_the_expected_version(self, _channels):
        path = f"/api/v1/crm/customers/{CUSTOMER_ID}/"
        with mock.patch("apps.business.services.update_customer", return_value=3) as update:
            self.assertEqual(call(AGENT, "patch", path, {"full_name": "x"}).status_code, 400)
            update.assert_not_called()
            response = call(AGENT, "patch", path, {"expected_version": 2, "full_name": "x"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, {"version": 3})
        self.assertEqual(update.call_args.kwargs["expected_version"], 2)

    def test_viewers_without_manage_permission_cannot_write(self, _channels):
        viewer = person({p.VIEW_CUSTOMERS})
        with mock.patch("apps.business.services.create_customer") as create:
            body = {"idempotency_key": "ui-0001-abcd", "full_name": "x", "phone": "01000000000"}
            self.assertEqual(call(viewer, "post", "/api/v1/crm/customers/", body).status_code, 403)
            create.assert_not_called()
