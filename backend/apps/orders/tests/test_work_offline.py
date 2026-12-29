"""Offline checks of the B044 work views (T032). No database is used (SimpleTestCase): querysets
are replaced by mocks, so the tests prove the permission gating, the per-payment segregation of
duties flags, the display states kept apart from financial rules, the telephony guard and the
routes. Database-backed behaviour (counts over real rows) is BLOCKED (no isolated database)."""

import uuid
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase
from django.urls import resolve
from django.utils import timezone

from apps.core.errors import DomainError
from apps.orders import selectors as sel
from apps.orders import vocabulary as v
from apps.orders import work
from apps.orders.api import serializers as s
from apps.orders.api import views


class FakeUser(SimpleNamespace):
    def __init__(self, *perms, pk="u1"):
        super().__init__(
            pk=pk, perms=set(perms), is_superuser=False, is_staff=False, is_authenticated=True
        )

    def has_perm(self, perm):
        return perm in self.perms


def payment(**over):
    base = {
        "pk": uuid.uuid4(),
        "amount": Decimal("100.00"),
        "currency": "EGP",
        "method": "cash",
        "received_at": timezone.now(),
        "reference": "",
        "note": "",
        "state": v.PAY_RECORDED,
        "recorded_by": None,
        "recorded_by_id": "agent",
        "recorded_at": timezone.now(),
        "verified_by": None,
        "verified_at": None,
        "verification_note": "",
        "voided_by": None,
        "voided_at": None,
        "void_reason": "",
        "replaces_id": None,
    }
    base.update(over)
    return SimpleNamespace(**base)


class PaymentVerificationFlagTests(SimpleTestCase):
    """B044 P0: the Verify action is offered only where the server would accept it."""

    def test_a_verifier_can_verify_a_payment_recorded_by_someone_else(self):
        row = sel._payment(payment(), FakeUser("orders.verify_payments", pk="admin"))
        self.assertTrue(row["can_verify"])
        self.assertFalse(row["recorded_by_me"])

    def test_nobody_is_offered_to_verify_their_own_payment(self):
        row = sel._payment(payment(), FakeUser("orders.verify_payments", pk="agent"))
        self.assertFalse(row["can_verify"])
        self.assertTrue(row["recorded_by_me"])

    def test_without_the_permission_nothing_is_offered(self):
        row = sel._payment(payment(), FakeUser("orders.record_payments", pk="other"))
        self.assertFalse(row["can_verify"])
        self.assertFalse(row["can_void"])

    def test_verified_or_voided_payments_cannot_be_verified_again(self):
        verifier = FakeUser("orders.verify_payments", pk="admin")
        self.assertFalse(sel._payment(payment(verified_at=timezone.now()), verifier)["can_verify"])
        voided = sel._payment(payment(voided_at=timezone.now()), verifier)
        self.assertFalse(voided["can_verify"])
        self.assertFalse(voided["can_void"])

    def test_without_a_user_the_payload_never_offers_actions(self):
        row = sel._payment(payment())
        self.assertFalse(row["can_verify"])
        self.assertFalse(row["can_void"])


class PaymentStateTests(SimpleTestCase):
    """B044 D2: payment state comes from the recorded money, never from the order status."""

    def order(self, total="1000.00", status=v.O_CONFIRMED):
        return SimpleNamespace(total=Decimal(total), status=status)

    def test_no_money_is_unpaid(self):
        state = sel._payment_state(self.order(), Decimal("0"), Decimal("0"))
        self.assertEqual(state["payment_state"], "unpaid")
        self.assertEqual(state["awaiting_verification"], "0.00")

    def test_part_payment_is_partly_paid_never_unpaid(self):
        state = sel._payment_state(self.order(), Decimal("400"), Decimal("0"))
        self.assertEqual(state["payment_state"], "partly_paid")
        self.assertEqual(state["awaiting_verification"], "400.00")

    def test_full_payment_is_paid_and_keeps_its_unverified_share_apart(self):
        state = sel._payment_state(self.order(), Decimal("1000"), Decimal("600"))
        self.assertEqual(state["payment_state"], "paid")
        self.assertEqual(state["awaiting_verification"], "400.00")

    def test_delivered_order_without_money_stays_unpaid(self):
        state = sel._payment_state(self.order(status=v.O_DELIVERED), None, None)
        self.assertEqual(state["payment_state"], "unpaid")

    def test_cancelled_order_without_money_has_no_payment_state(self):
        state = sel._payment_state(self.order(status=v.O_CANCELLED), Decimal("0"), Decimal("0"))
        self.assertIsNone(state["payment_state"])


class ValidityTests(SimpleTestCase):
    def quotation(self, status, days):
        return SimpleNamespace(status=status, valid_until=timezone.localdate() + timedelta(days))

    def test_sent_quotation_past_its_date_awaits_expiry_or_decision(self):
        self.assertEqual(sel._validity(self.quotation(v.Q_SENT, -1)), "past")

    def test_draft_past_its_date_is_not_counted_as_past(self):
        # Same definition as the sales operations count (sent quotations only).
        self.assertIsNone(sel._validity(self.quotation(v.Q_DRAFT, -1)))

    def test_open_quotations_within_the_window_are_expiring(self):
        self.assertEqual(sel._validity(self.quotation(v.Q_SENT, 0)), "expiring")
        self.assertEqual(
            sel._validity(self.quotation(v.Q_DRAFT, sel.QUOTATION_EXPIRING_DAYS)), "expiring"
        )
        self.assertIsNone(sel._validity(self.quotation(v.Q_SENT, sel.QUOTATION_EXPIRING_DAYS + 1)))

    def test_decided_quotations_have_no_validity_state(self):
        for status in (v.Q_ACCEPTED, v.Q_REJECTED, v.Q_EXPIRED):
            self.assertIsNone(sel._validity(self.quotation(status, -5)))


class FilterSerializerTests(SimpleTestCase):
    def test_order_filters_accept_the_new_states(self):
        for state in sel.PAYMENT_STATES:
            query = s.OrderListQuery(data={"payment_state": state, "delivery": "overdue"})
            self.assertTrue(query.is_valid(), query.errors)
        self.assertFalse(s.OrderListQuery(data={"payment_state": "settled"}).is_valid())
        self.assertFalse(s.OrderListQuery(data={"delivery": "soon"}).is_valid())

    def test_validity_filter_is_limited_to_known_windows(self):
        self.assertTrue(s.ValidityListQuery(data={"validity": "expiring"}).is_valid())
        self.assertFalse(s.ValidityListQuery(data={"validity": "later"}).is_valid())

    def test_refund_queue_lists_only_open_refund_states(self):
        self.assertTrue(s.RefundQueueQuery(data={"status": v.REFUND_INITIATED}).is_valid())
        self.assertFalse(s.RefundQueueQuery(data={"status": v.REFUND_COMPLETED}).is_valid())

    def test_case_priority_accepts_several_known_values_only(self):
        query = s.CaseListQuery(data={"priority": "high,urgent"})
        self.assertTrue(query.is_valid(), query.errors)
        self.assertEqual(query.validated_data["priority"], "high,urgent")
        self.assertFalse(s.CaseListQuery(data={"priority": "high,critical"}).is_valid())
        blank = s.CaseListQuery(data={"priority": ""})
        self.assertTrue(blank.is_valid(), blank.errors)
        self.assertIsNone(blank.validated_data["priority"])

    def test_case_summary_carries_the_order_number(self):
        order = SimpleNamespace(number="SO-000123")
        case = SimpleNamespace(
            pk=uuid.uuid4(),
            number="SC-1",
            customer=None,
            order_id=uuid.uuid4(),
            order=order,
            sale_key="",
            category="other",
            priority="normal",
            status="open",
            subject="s",
            owner=None,
            created_by=None,
            due_at=None,
            resolved_at=None,
            closed_at=None,
            version=1,
            created_at=None,
            updated_at=None,
        )
        with mock.patch.object(sel, "_customer", return_value=None):
            self.assertEqual(sel.case_summary(case)["order_number"], "SO-000123")
            case.order_id = None
            self.assertIsNone(sel.case_summary(case)["order_number"])


class OpportunityStatusFilterTests(SimpleTestCase):
    """B044: the opportunities list accepts only the known statuses."""

    def _get(self, query):
        from rest_framework.test import APIRequestFactory, force_authenticate

        from apps.business.api import views as business_views

        request = APIRequestFactory().get("/api/v1/crm/opportunities/", query)
        force_authenticate(request, user=SimpleNamespace(is_authenticated=True))
        view = business_views.OpportunitiesView()
        view.request = view.initialize_request(request)
        return view

    def test_unknown_status_is_refused_and_known_status_is_passed(self):
        from rest_framework.exceptions import ValidationError

        from apps.business.api import views as business_views

        with mock.patch.object(business_views.selectors, "opportunities", return_value={}) as call:
            view = self._get({"status": "won"})
            view.get(view.request)
            self.assertEqual(call.call_args.kwargs["status"], "won")
            view = self._get({"status": "maybe"})
            with self.assertRaises(ValidationError):
                view.get(view.request)


class TelephonyGuardTests(SimpleTestCase):
    """B044 D6: a callback is never reserved while no provider can place the call."""

    def test_reserving_a_callback_without_a_provider_is_refused(self):
        from apps.calls import callbacks
        from apps.telephony.unconfigured import PROVIDER_CODE

        provider = SimpleNamespace(code=PROVIDER_CODE)
        with (
            mock.patch("apps.telephony.registry.get_provider", return_value=provider),
            mock.patch.object(callbacks, "_lock") as lock,
            self.assertRaises(DomainError) as raised,
        ):
            callbacks.reserve(SimpleNamespace(pk="a"), uuid.uuid4())
        self.assertEqual(raised.exception.code, "telephony_not_configured")
        lock.assert_not_called()

    def test_a_configured_provider_passes_the_guard(self):
        from apps.calls import callbacks

        provider = SimpleNamespace(code="simulated")
        with mock.patch("apps.telephony.registry.get_provider", return_value=provider):
            callbacks._require_telephony()


class MyWorkGatingTests(SimpleTestCase):
    """Sections appear only for the permissions that own that work (no new permission)."""

    def run_for(self, user, telephony=None):
        telephony = telephony or {"configured": True, "test_mode": False, "available": True}
        with (
            mock.patch.object(work, "follow_up_counts", return_value={"overdue": 1}) as fu,
            mock.patch.object(work, "_sales_counts", return_value={"x": 1}) as sales,
            mock.patch.object(work, "_case_counts", return_value={"unresolved": 2}) as cases,
            mock.patch.object(work, "_website_to_verify", return_value=3),
            mock.patch("apps.telephony.status.summary", return_value=telephony),
            mock.patch("apps.calls.callbacks.count_for_agent", return_value=4),
            mock.patch.object(work, "Payment") as payments,
            mock.patch.object(work, "Refund") as refunds,
            mock.patch(
                "apps.business.selectors.work_counts",
                return_value={
                    "identity_reviews": 5,
                    "product_suggestions": 6,
                    "quote_requests_open": 7,
                },
            ),
            mock.patch("apps.orders.reports.operations", return_value={"payments_to_verify": 8}),
            mock.patch.object(work, "Opportunity") as opportunities,
        ):
            payments.objects.filter.return_value.count.return_value = 9
            payments.objects.filter.return_value.exclude.return_value.count.return_value = 10
            payments.objects.filter.return_value.filter.return_value.count.return_value = 11
            refunds.objects.filter.return_value.count.return_value = 12
            opportunities.objects.filter.return_value.filter.return_value.count.return_value = 13
            return work.my_work(user), fu, sales, cases

    def test_agent_sees_own_work_and_no_company_queues(self):
        agent = FakeUser(
            "calls.handle_calls",
            "orders.manage_orders",
            "orders.record_payments",
            "orders.manage_cases",
            "business.view_customers",
        )
        data, fu, sales, cases = self.run_for(agent)
        self.assertEqual(data["follow_ups"], {"overdue": 1})
        self.assertEqual(data["callbacks"], {"open": 4})
        self.assertEqual(data["payments"], {"recorded_awaiting_verification": 9})
        self.assertEqual(data["cases"], {"unresolved": 2})
        for section in ("finance", "review", "team"):
            self.assertIsNone(data[section])

    def test_no_callbacks_are_offered_without_a_telephone_provider(self):
        agent = FakeUser("calls.handle_calls")
        data, *_ = self.run_for(
            agent, {"configured": False, "test_mode": False, "available": False}
        )
        self.assertIsNone(data["callbacks"])
        self.assertEqual(data["telephony"]["configured"], False)

    def test_super_admin_sees_verification_review_and_team_items(self):
        admin = FakeUser(
            "orders.manage_orders",
            "orders.record_payments",
            "orders.verify_payments",
            "orders.manage_refunds",
            "orders.manage_cases",
            "orders.supervise_work",
            "business.view_sales",
            "business.view_quotes",
            "business.review_data",
        )
        data, fu, *_ = self.run_for(admin)
        fu.assert_not_called()  # no calls.handle_calls: no personal follow-up list
        self.assertEqual(data["finance"]["native_payments"], 10)  # recorded by others
        self.assertEqual(data["finance"]["native_payments_own"], 11)
        self.assertEqual(data["finance"]["refunds"], 12)
        self.assertEqual(data["finance"]["website_payments"], 3)
        self.assertEqual(data["review"]["identity_reviews"], 5)
        self.assertEqual(data["review"]["quote_requests_open"], 7)
        self.assertEqual(data["team"]["payments_to_verify"], 8)
        self.assertEqual(data["team"]["follow_ups_overdue"], 13)


class RouteTests(SimpleTestCase):
    def test_new_routes_resolve_to_read_only_views(self):
        cases = {
            "/api/v1/crm/my-work/": views.MyWorkView,
            "/api/v1/crm/work/team/": views.TeamWorkloadView,
            "/api/v1/crm/order-payments/": views.PaymentQueueView,
            "/api/v1/crm/order-refunds/": views.RefundQueueView,
            f"/api/v1/crm/opportunities/{uuid.uuid4()}/documents/": views.OpportunityDocumentsView,
        }
        for path, view in cases.items():
            match = resolve(path)
            self.assertIs(match.func.view_class, view, path)
            self.assertEqual(set(match.func.view_class.http_method_names) & {"get"}, {"get"}, path)
            self.assertFalse(hasattr(view, "post"), path)

    def test_team_workload_needs_supervision(self):
        perm = views.TeamWorkloadView.permission_classes[0]()
        request = SimpleNamespace(user=FakeUser("orders.manage_orders"))
        self.assertFalse(perm.has_permission(request, None))
        request = SimpleNamespace(user=FakeUser("orders.supervise_work"))
        self.assertTrue(perm.has_permission(request, None))

    def test_telephony_state_route(self):
        from apps.calls.api import views as call_views

        match = resolve("/api/v1/agent/telephony/")
        self.assertIs(match.func.view_class, call_views.TelephonyStateView)


class QueueScopeTests(SimpleTestCase):
    """Queues list ledger rows only; non-verifiers see the payments they recorded."""

    def test_non_verifier_sees_only_own_recorded_payments(self):
        user = FakeUser("orders.record_payments", pk="agent")
        with (
            mock.patch.object(work, "Payment") as model,
            mock.patch.object(work.sel, "_page", return_value={"items": []}),
        ):
            qs = model.objects.filter.return_value.select_related.return_value
            qs.filter.return_value = qs
            qs.values.return_value.annotate.return_value.order_by.return_value = []
            work.payment_queue(user)
        qs.filter.assert_any_call(recorded_by=user)

    def test_verifier_queue_is_not_narrowed_to_own_payments(self):
        user = FakeUser("orders.verify_payments", pk="admin")
        with (
            mock.patch.object(work, "Payment") as model,
            mock.patch.object(work.sel, "_page", return_value={"items": []}),
        ):
            qs = model.objects.filter.return_value.select_related.return_value
            qs.values.return_value.annotate.return_value.order_by.return_value = []
            work.payment_queue(user)
        for call in qs.filter.call_args_list:
            self.assertNotIn("recorded_by", call.kwargs)

    def test_totals_are_kept_per_currency(self):
        user = FakeUser("orders.verify_payments")
        with (
            mock.patch.object(work, "Payment") as model,
            mock.patch.object(work.sel, "_page", return_value={"items": []}),
        ):
            qs = model.objects.filter.return_value.select_related.return_value
            qs.values.return_value.annotate.return_value.order_by.return_value = [
                {"currency": "EGP", "n": 2, "amount": Decimal("300")},
                {"currency": "USD", "n": 1, "amount": Decimal("10")},
            ]
            result = work.payment_queue(user)
        self.assertEqual(
            result["totals_by_currency"],
            [
                {"currency": "EGP", "payments": 2, "amount": "300.00"},
                {"currency": "USD", "payments": 1, "amount": "10.00"},
            ],
        )
