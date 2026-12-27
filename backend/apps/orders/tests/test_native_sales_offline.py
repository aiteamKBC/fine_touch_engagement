"""Offline checks of native sales (B041 / T029): vocabulary and database rules agree, migrations
carry the integrity triggers and keep every existing view branch, pricing and permission rules,
financial definitions and the API surface. No database is used (SimpleTestCase)."""

import importlib
import re
from decimal import Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase, override_settings
from django.urls import resolve

from apps.business import finance, selectors
from apps.core.errors import DomainError
from apps.crm import vocabulary as cv
from apps.leads import vocabulary as lv
from apps.orders import common, pricing
from apps.orders import permissions as p
from apps.orders import vocabulary as v
from apps.orders.api import serializers as s
from apps.orders.models import OrdersAccess

M2 = importlib.import_module("apps.orders.migrations.0002_integrity_and_seed")
U5 = importlib.import_module("apps.unified.migrations.0005_native_sales")
U1 = importlib.import_module("apps.unified.migrations.0001_views")
C9 = importlib.import_module("apps.crm.migrations.0009_native_sale_lifecycle_evidence")


def squash(sql: str) -> str:
    return re.sub(r"\s+", " ", sql).strip()


class FakeUser(SimpleNamespace):
    def __init__(self, *perms, pk="u1"):
        super().__init__(
            pk=pk, perms=set(perms), is_superuser=False, is_staff=False, is_authenticated=True
        )

    def has_perm(self, perm):
        return perm in self.perms


def snapshot(product_key, variant_key=""):
    catalogue = {
        "kent_wnl:1": {
            "title": "Sofa",
            "title_en": "Sofa",
            "sku": "S1",
            "master_product_id": None,
            "catalogue_unit_price": Decimal("1000.00"),
        },
        "kent_wnl:2": {
            "title": "Table",
            "title_en": "",
            "sku": "",
            "master_product_id": None,
            "catalogue_unit_price": None,
        },  # price on request
    }
    return catalogue.get(product_key)


class VocabularyTests(SimpleTestCase):
    def test_transition_tables_use_known_states(self):
        for table, states in (
            (v.ORDER_TRANSITIONS, v.ORDER_STATUSES),
            (v.QUOTATION_TRANSITIONS, v.QUOTATION_STATUSES),
            (v.RESERVATION_TRANSITIONS, v.RESERVATION_STATUSES),
            (v.REFUND_TRANSITIONS, v.REFUND_STATUSES),
            (v.CASE_TRANSITIONS, v.CASE_STATUSES),
        ):
            self.assertEqual(set(table), set(states))
            for targets in table.values():
                self.assertTrue(set(targets) <= set(states))

    def test_delivered_orders_cannot_be_cancelled(self):
        # Returns are deferred (D-B): no path from delivered or completed to cancelled.
        self.assertNotIn(v.O_CANCELLED, v.ORDER_TRANSITIONS[v.O_DELIVERED])
        self.assertEqual(v.ORDER_TRANSITIONS[v.O_COMPLETED], ())
        self.assertEqual(v.ORDER_TRANSITIONS[v.O_CANCELLED], ())

    def test_status_map_follows_option_a(self):
        self.assertEqual(set(v.ORDER_STATUS_MAP), set(v.ORDER_STATUSES))
        confirmed = {s for s, (_, c) in v.ORDER_STATUS_MAP.items() if c}
        self.assertEqual(confirmed, {v.O_DELIVERED, v.O_COMPLETED})
        for unified, _ in v.ORDER_STATUS_MAP.values():
            self.assertIn(unified, cv.UNIFIED_ORDER_STATUSES)
        for unified in (*v.PAYMENT_STATUS_MAP.values(), *v.REFUND_STATUS_MAP.values()):
            self.assertIn(unified, cv.UNIFIED_PAYMENT_STATUSES)

    def test_only_completed_refunds_are_confirmed_and_voided_payments_never_collected(self):
        self.assertEqual(v.REFUND_STATUS_MAP[v.REFUND_COMPLETED], "paid")
        self.assertEqual(v.REFUND_STATUS_MAP[v.REFUND_CANCELLED], "failed")
        self.assertNotEqual(v.REFUND_STATUS_MAP[v.REFUND_REQUESTED], "paid")
        self.assertEqual(v.PAYMENT_STATUS_MAP[v.PAY_VOIDED], "failed")
        self.assertEqual(v.PAYMENT_STATUS_MAP[v.SUMMARY_PARTIAL], "unpaid")

    def test_status_values_fit_the_status_map_format(self):
        for _, value, _, _ in M2.STATUS_ROWS:
            self.assertRegex(value, r"^[a-z0-9][a-z0-9_ -]{0,59}$")

    def test_acquisition_channels_match_the_customer_profile(self):
        from apps.business.models import ACQUISITION_CHANNELS

        self.assertEqual(tuple(ACQUISITION_CHANNELS), tuple(v.ACQUISITION_CHANNELS))


class MigrationTests(SimpleTestCase):
    def test_every_table_is_protected_from_deletion(self):
        sql = "\n".join(M2._forward_sql())
        for table in M2.TABLES:
            if table in M2.LINE_TABLES:
                self.assertIn(
                    f"CREATE TRIGGER {table}_guard BEFORE INSERT OR UPDATE OR DELETE", sql
                )
            else:
                self.assertIn(f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table}", sql)
        for table in ("orders_order_event", "orders_case_activity"):
            self.assertIn(f"{table}_append_only BEFORE UPDATE", sql)

    def test_database_transitions_equal_the_service_tables(self):
        guard = squash(M2.ORDER_GUARD)
        for current, targets in v.ORDER_TRANSITIONS.items():
            for target in targets:
                self.assertIn(f"('{current}','{target}')", guard)
        self.assertNotIn("('delivered','cancelled')", guard)
        self.assertIn("payments are append-only", M2.PAYMENT_GUARD)
        self.assertIn("a completed or cancelled refund is final", M2.REFUND_GUARD)

    def test_role_defaults(self):
        codenames = {c for c, _ in OrdersAccess._meta.permissions}
        self.assertEqual(set(M2.ROLE_PERMISSIONS["super_admin"]), codenames)
        agent = set(M2.ROLE_PERMISSIONS["agent"])
        self.assertEqual(agent, {"manage_orders", "record_payments", "manage_cases"})
        for restricted in (
            "verify_payments",
            "override_price",
            "apply_discount",
            "cancel_orders",
            "manage_refunds",
            "supervise_work",
            "view_orders",
        ):
            self.assertNotIn(restricted, agent)

    def test_unified_views_keep_every_existing_branch(self):
        original = dict(U1.VIEWS)
        forward = dict(
            zip(
                ["sale", "sale_line", "payment", "customer_360", "sale_event"],
                U5.FORWARD,
                strict=True,
            )
        )
        for name in ("sale_line", "customer_360"):
            body = original[name].replace("CREATE VIEW", "CREATE OR REPLACE VIEW", 1)
            self.assertTrue(forward[name].startswith(body))
        for name, marker in (
            ("sale", "\n)\nSELECT b.sale_key"),
            ("payment", "\n)\nSELECT b.payment_key"),
        ):
            head = (
                original[name].split(marker)[0].replace("CREATE VIEW", "CREATE OR REPLACE VIEW", 1)
            )
            self.assertTrue(forward[name].startswith(head))
            tail = original[name].split(marker)[1]
            self.assertTrue(forward[name].endswith(tail))
        self.assertEqual(len(U5.REVERSE), 5)

    def test_native_branches_cast_to_the_live_column_types(self):
        sale = U5.SALE_BRANCH
        self.assertIn("o.total::numeric(14,2)", sale)
        self.assertIn("END)::varchar,", sale)  # source_payment_status is varchar
        self.assertIn("'engagement_center'::text", sale)
        payment = U5.PAYMENT_BRANCH
        self.assertIn("ELSE 'recorded' END)::varchar", payment)
        self.assertIn("('refund_' || r.status)::varchar", payment)
        self.assertIn("q.status::varchar", U5.CUSTOMER_360_BRANCH)

    def test_order_creation_is_never_a_payment(self):
        # The payment summary of a native sale comes only from active payment records.
        self.assertIn("FROM public.orders_payment p WHERE p.order_id = o.id", U5.SALE_BRANCH)
        self.assertIn("FILTER (WHERE p.voided_at IS NULL)", U5.SALE_BRANCH)

    def test_lifecycle_evidence_accepts_native_sales(self):
        self.assertIn("engagement_center", C9.FORWARD_FUNCTION)
        self.assertIn("CREATE OR REPLACE FUNCTION crm.record_channel_purchase", C9.FORWARD_FUNCTION)
        self.assertEqual(C9.CONTRACT_VERSION, "2.5.0")
        self.assertIn(C9.OLD_CHECK, C9.REVERSE_FUNCTION)
        self.assertNotIn(C9.NEW_CHECK, C9.REVERSE_FUNCTION)


class PricingTests(SimpleTestCase):
    def price(self, lines, *perms, **kw):
        return pricing.price_lines(lines, user=FakeUser(*perms), snapshot=snapshot, **kw)

    def test_catalogue_price_is_the_default_and_totals_add_up(self):
        priced = self.price([{"product_key": "kent_wnl:1", "quantity": 2}], delivery_charge="150")
        line = priced.lines[0]
        self.assertEqual(line["unit_price"], Decimal("1000.00"))
        self.assertEqual(line["catalogue_unit_price"], Decimal("1000.00"))
        self.assertEqual(line["title"], "Sofa")
        self.assertEqual(priced.subtotal, Decimal("2000.00"))
        self.assertEqual(priced.total, Decimal("2150.00"))
        self.assertFalse(priced.price_overridden)

    @override_settings(FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT=20)
    def test_a_different_price_needs_override_permission(self):
        lines = [{"product_key": "kent_wnl:1", "quantity": 1, "unit_price": "900"}]
        with self.assertRaises(DomainError) as ctx:
            self.price(lines)
        self.assertEqual(ctx.exception.code, "price_override_not_allowed")
        priced = self.price(lines, p.OVERRIDE_PRICE)
        self.assertTrue(priced.price_overridden)
        self.assertEqual(priced.total, Decimal("900.00"))

    def test_custom_lines_and_price_on_request_need_override(self):
        with self.assertRaises(DomainError):
            self.price([{"title": "Made to order", "quantity": 1, "unit_price": "5000"}])
        with self.assertRaises(DomainError) as ctx:
            self.price([{"product_key": "kent_wnl:2", "quantity": 1}], p.OVERRIDE_PRICE)
        self.assertEqual(ctx.exception.fields, {"lines.0.unit_price": ["price_required"]})
        priced = self.price(
            [{"title": "Made to order", "quantity": 1, "unit_price": "5000"}], p.OVERRIDE_PRICE
        )
        self.assertTrue(priced.lines[0]["is_custom"])
        self.assertIsNone(priced.lines[0]["catalogue_unit_price"])

    @override_settings(FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT=100)
    def test_discounts_need_permission_and_cannot_exceed_value(self):
        line = {"product_key": "kent_wnl:1", "quantity": 1, "discount_amount": "100"}
        with self.assertRaises(DomainError) as ctx:
            self.price([line])
        self.assertEqual(ctx.exception.code, "discount_not_allowed")
        priced = self.price([line], p.APPLY_DISCOUNT, document_discount="50")
        self.assertEqual(priced.discount_total, Decimal("150.00"))
        self.assertEqual(priced.total, Decimal("850.00"))
        with self.assertRaises(DomainError):
            self.price([{**line, "discount_amount": "1000.01"}], p.APPLY_DISCOUNT)
        with self.assertRaises(DomainError):
            self.price([line], p.APPLY_DISCOUNT, document_discount="901")

    def test_no_reduction_is_allowed_until_a_limit_is_approved(self):
        all_perms = (p.APPLY_DISCOUNT, p.OVERRIDE_PRICE)
        for lines, kw in (
            ([{"product_key": "kent_wnl:1", "quantity": 1, "discount_amount": "1"}], {}),
            ([{"product_key": "kent_wnl:1", "quantity": 1}], {"document_discount": "1"}),
            ([{"product_key": "kent_wnl:1", "quantity": 1, "unit_price": "999.99"}], {}),
        ):
            with self.subTest(lines=lines, kw=kw), self.assertRaises(DomainError) as ctx:
                self.price(lines, *all_perms, **kw)
            self.assertEqual(ctx.exception.code, "discount_limit_exceeded")
        # A higher agreed price, a custom line or a price on request is not a reduction.
        self.price([{"product_key": "kent_wnl:1", "quantity": 1, "unit_price": "1100"}], *all_perms)
        self.price([{"title": "Made to order", "quantity": 1, "unit_price": "5"}], *all_perms)

    @override_settings(FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT=10)
    def test_discounts_and_lower_prices_share_one_ceiling(self):
        all_perms = (p.APPLY_DISCOUNT, p.OVERRIDE_PRICE)
        # List value 2000 (catalogue 1000 x 2): at most 200 may be removed in total.
        lowered = {"product_key": "kent_wnl:1", "quantity": 2, "unit_price": "950"}
        priced = self.price([lowered], *all_perms, document_discount="100")
        self.assertEqual(priced.total, Decimal("1800.00"))
        with self.assertRaises(DomainError) as ctx:
            self.price([lowered], *all_perms, document_discount="100.01")
        self.assertEqual(ctx.exception.code, "discount_limit_exceeded")
        with self.assertRaises(DomainError) as ctx:
            self.price([{**lowered, "unit_price": "899.99"}], *all_perms)
        self.assertEqual(ctx.exception.code, "discount_limit_exceeded")

    def test_the_desk_offers_discounts_only_under_an_approved_limit(self):
        from rest_framework.test import APIRequestFactory, force_authenticate

        from apps.orders.api.views import VocabularyView

        user = FakeUser(p.MANAGE_ORDERS, p.APPLY_DISCOUNT)

        def offered():
            request = APIRequestFactory().get("/")
            force_authenticate(request, user=user)
            response = VocabularyView.as_view()(request)
            self.assertEqual(response.status_code, 200)
            return response.data["permissions"]["apply_discount"]

        self.assertFalse(offered())
        with override_settings(FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT=5):
            self.assertTrue(offered())

    def test_invalid_input_is_refused(self):
        for lines, field in (
            ([], "lines"),
            ([{"product_key": "kent_wnl:1", "quantity": 0}], "lines.0.quantity"),
            ([{"product_key": "kent_wnl:9", "quantity": 1}], "lines.0.product_key"),
            (
                [{"product_key": "kent_wnl:1", "quantity": 1, "unit_price": "-1"}],
                "lines.0.unit_price",
            ),
            (
                [{"product_key": "kent_wnl:1", "quantity": 1, "unit_price": "1.001"}],
                "lines.0.unit_price",
            ),
            ([{"title": " ", "quantity": 1, "unit_price": "1"}], "lines.0.title"),
        ):
            with self.subTest(field=field), self.assertRaises(DomainError) as ctx:
                self.price(lines, p.OVERRIDE_PRICE)
            self.assertIn(field, ctx.exception.fields)
        with self.assertRaises(DomainError):
            self.price([{"product_key": "kent_wnl:1", "quantity": 1}] * (v.MAX_LINES + 1))


class AccessTests(SimpleTestCase):
    def test_visibility(self):
        agent = FakeUser(p.MANAGE_ORDERS, pk="a")
        admin = FakeUser(p.VIEW_ORDERS, pk="b")
        doc = SimpleNamespace(responsible_id="x", created_by_id="a")
        self.assertTrue(common.readable(doc, agent))
        self.assertFalse(
            common.readable(SimpleNamespace(responsible_id="x", created_by_id="y"), agent)
        )
        self.assertTrue(
            common.readable(SimpleNamespace(responsible_id="x", created_by_id="y"), admin)
        )
        self.assertTrue(p.can_read_orders(agent))
        self.assertFalse(p.can_read_orders(FakeUser(p.MANAGE_CASES)))

    def test_transitions_are_checked(self):
        with self.assertRaises(common.InvalidTransition):
            common.check_transition(v.ORDER_TRANSITIONS, v.O_DELIVERED, v.O_CANCELLED)
        common.check_transition(v.ORDER_TRANSITIONS, v.O_CONFIRMED, v.O_DELIVERED)

    def test_versions_are_required(self):
        with self.assertRaises(common.VersionChanged):
            common.check_version(SimpleNamespace(version=2), 1)
        with self.assertRaises(common.VersionChanged):
            common.check_version(SimpleNamespace(version=1), None)


class FinanceIntegrationTests(SimpleTestCase):
    def test_verified_native_payments_are_staff_verified(self):
        for flag in (True, False):
            facts = squash(finance.facts_sql(flag))
            self.assertIn(
                "p.source_system = 'engagement_center' AND p.kind = 'payment' "
                "AND p.source_status = 'verified'",
                facts,
            )
            payment_facts = squash(finance.payment_facts_sql(flag))
            self.assertIn(finance.NATIVE_VERIFIED_ROW, payment_facts)

    def test_direct_sales_are_counted_apart_from_websites(self):
        figures = squash(finance.figures_sql())
        self.assertIn(
            "NOT IN ('historical_import', 'engagement_center')))::int AS website_orders", figures
        )
        self.assertIn("AS direct_confirmed_sales_value", figures)

    def test_direct_scope(self):
        where, _ = selectors.sale_filter(channel=selectors.DIRECT_SCOPE)
        self.assertIn("s.source_system = 'engagement_center'", where)
        where, _ = selectors.sale_filter(channel=selectors.WEBSITES_SCOPE)
        self.assertIn("s.channel_code IS NOT NULL", where)  # native sales have no channel
        self.assertEqual(selectors.validate_channel("direct"), "direct")
        self.assertIn("'direct'", selectors.SOURCE_KEY)


class ApiSurfaceTests(SimpleTestCase):
    def test_routes_resolve(self):
        uid = "0190d3c4-5b6a-7c8d-9e0f-112233445566"
        for path in (
            "/api/v1/crm/sales-desk/vocabulary/",
            "/api/v1/crm/quotations/",
            f"/api/v1/crm/quotations/{uid}/convert/",
            f"/api/v1/crm/quotations/{uid}/revise/",
            f"/api/v1/crm/reservations/{uid}/convert/",
            "/api/v1/crm/orders/",
            f"/api/v1/crm/orders/{uid}/status/",
            f"/api/v1/crm/orders/{uid}/payments/",
            f"/api/v1/crm/order-payments/{uid}/verify/",
            f"/api/v1/crm/order-payments/{uid}/void/",
            f"/api/v1/crm/order-refunds/{uid}/transition/",
            f"/api/v1/crm/orders/by-sale/engagement_center:{uid}/",
            "/api/v1/crm/cases/",
            f"/api/v1/crm/cases/{uid}/status/",
            f"/api/v1/crm/customers/{uid}/documents/",
            f"/api/v1/crm/customers/{uid}/profile/",
            f"/api/v1/crm/opportunities/{uid}/pipeline/",
            f"/api/v1/crm/opportunities/{uid}/lose/",
            f"/api/v1/crm/work/{uid}/",
            "/api/v1/crm/work/transfer/",
            "/api/v1/crm/reports/sales-operations/",
        ):
            with self.subTest(path=path):
                resolve(path)

    def test_existing_routes_are_unchanged(self):
        resolve("/api/v1/crm/quotes/")
        resolve("/api/v1/crm/opportunities/0190d3c4-5b6a-7c8d-9e0f-112233445566/")

    def test_create_requires_request_key_lines_and_channel(self):
        serializer = s.OrderCreate(data={"customer_id": "0190d3c4-5b6a-7c8d-9e0f-112233445566"})
        self.assertFalse(serializer.is_valid())
        self.assertTrue({"request_key", "lines", "sales_channel"} <= set(serializer.errors))

    def test_lose_reasons_and_stages(self):
        self.assertFalse(s.Lose(data={"reason": "bad"}).is_valid())
        self.assertTrue(s.Lose(data={"reason": "price"}).is_valid())
        self.assertTrue(s.Pipeline(data={"expected_stage": "new", "stage": "qualified"}).is_valid())
        self.assertIn("other", lv.LOST_REASONS)


class LeadsPipelineModelTests(SimpleTestCase):
    def test_lost_needs_a_reason_and_stages_are_checked(self):
        from apps.leads.models import Opportunity

        names = {c.name for c in Opportunity._meta.constraints}
        self.assertTrue({"leads_opp_stage_valid", "leads_opp_lost_reason_consistent"} <= names)
        field = Opportunity._meta.get_field("stage")
        self.assertEqual(field.db_default, lv.STAGE_NEW)  # old code paths keep working


class ExpirySchedulingTests(SimpleTestCase):
    def test_expiry_runs_daily_on_the_existing_beat(self):
        from celery.schedules import crontab
        from django.conf import settings

        entry = settings.CELERY_BEAT_SCHEDULE["orders-expire"]
        self.assertEqual(entry["task"], "orders.expire_due")
        self.assertEqual(entry["schedule"], crontab(hour=0, minute=15))
        self.assertLess(entry["options"]["expires"], 24 * 3600)
        self.assertEqual(settings.CELERY_TIMEZONE, "Africa/Cairo")

    def test_the_task_runs_the_expiry_service_as_a_system_action(self):
        from unittest import mock

        from apps.orders import tasks

        self.assertEqual(tasks.expire_due.name, "orders.expire_due")
        with mock.patch.object(
            tasks.services, "expire_due", return_value={"quotations": 1, "reservations": 0}
        ) as run:
            self.assertEqual(tasks.expire_due(), {"quotations": 1, "reservations": 0})
        run.assert_called_once_with()
