"""Native sales API (B041 / T029; contracts: Engineering/API_CONTRACTS.md §11). Views handle HTTP
only: permissions, input shape and delegation to services and selectors (T003).

Permissions (codenames; seeded by orders.0002):
- read native documents: manage_orders, record_payments, view_orders or supervise_work (own
  documents unless view_orders/supervise_work)
- create and change quotations, reservations, orders: manage_orders
- price override / discount / cancellation: override_price / apply_discount / cancel_orders
- record payments and request refunds: record_payments; verify and void: verify_payments;
  initiate, complete and cancel refunds: manage_refunds
- cases: manage_cases; reassignment and work transfer: supervise_work
- sales operations report: business.view_reports
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.audit import services as audit
from apps.business import permissions as bp
from apps.business.models import CustomerProfile
from apps.core.errors import NotFound
from apps.core.request_context import RequestContext
from apps.leads import services as leads
from apps.leads import vocabulary as lv
from apps.orders import (
    cases,
    handover,
    payments,
    pricing,
    reports,
    selectors,
    services,
    work,
    workspace,
)
from apps.orders import permissions as p
from apps.orders import vocabulary as v
from apps.orders.api import serializers as s
from apps.orders.models import Order, Quotation, Reservation


def _data(serializer_class, source) -> dict:
    serializer = serializer_class(data=source)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _ok(data, code=status.HTTP_200_OK) -> Response:
    response = Response(data, status=code)
    response["Cache-Control"] = "no-store"
    return response


def _ctx(request) -> RequestContext:
    return RequestContext.from_request(request)


def _lines(data: dict) -> dict:
    if "lines" in data:
        data["lines"] = [dict(line) for line in data["lines"]]
    return data


class CanReadOrders(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and not user.is_superuser
            and not user.is_staff
            and p.can_read_orders(user)
        )


class CanReadCases(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and not user.is_superuser
            and not user.is_staff
            and (user.has_perm(p.MANAGE_CASES) or p.sees_all(user))
        )


class VocabularyView(APIView):
    permission_classes = [CanReadOrders | CanReadCases]

    def get(self, request):
        u = request.user
        return _ok(
            {
                "sales_channels": list(v.SALES_CHANNELS),
                "acquisition_channels": list(v.ACQUISITION_CHANNELS),
                "payment_methods": list(v.PAYMENT_METHODS),
                "quotation_statuses": list(v.QUOTATION_STATUSES),
                "reservation_statuses": list(v.RESERVATION_STATUSES),
                "order_statuses": list(v.ORDER_STATUSES),
                "refund_statuses": list(v.REFUND_STATUSES),
                "case_categories": list(v.CASE_CATEGORIES),
                "case_priorities": list(v.CASE_PRIORITIES),
                "case_statuses": list(v.CASE_STATUSES),
                "opportunity_stages": list(lv.STAGES),
                "lost_reasons": list(lv.LOST_REASONS),
                "currency": v.CURRENCY,
                "permissions": {
                    "view_all": p.sees_all(u),
                    "manage_orders": u.has_perm(p.MANAGE_ORDERS),
                    "override_price": u.has_perm(p.OVERRIDE_PRICE),
                    "apply_discount": u.has_perm(p.APPLY_DISCOUNT) and pricing.discount_limit() > 0,
                    "cancel_orders": u.has_perm(p.CANCEL_ORDERS),
                    "record_payments": u.has_perm(p.RECORD_PAYMENTS),
                    "verify_payments": u.has_perm(p.VERIFY_PAYMENTS),
                    "manage_refunds": u.has_perm(p.MANAGE_REFUNDS),
                    "manage_cases": u.has_perm(p.MANAGE_CASES),
                    "supervise_work": u.has_perm(p.SUPERVISE_WORK),
                },
            }
        )


class StaffView(APIView):
    """Active employees who can be made responsible (orders) or own cases."""

    permission_classes = [CanReadOrders | CanReadCases]

    def get(self, request):
        from apps.accounts.selectors import active_users_with_permission

        def people(codename):
            return [
                {"id": str(x.pk), "full_name": x.full_name}
                for x in active_users_with_permission("orders", codename)
                .distinct()
                .order_by("full_name")
            ]

        return _ok({"sales": people("manage_orders"), "cases": people("manage_cases")})


# --- quotations -----------------------------------------------------------------------------------
class QuotationsView(APIView):
    def get_permissions(self):
        return [CanReadOrders()] if self.request.method == "GET" else [p.CanManageOrders()]

    def get(self, request):
        q = _data(s.ValidityListQuery, request.query_params)
        return _ok(selectors.quotations(request.user, **q))

    def post(self, request):
        data = _lines(_data(s.QuotationCreate, request.data))
        quotation, created = services.create_quotation(request.user, data, context=_ctx(request))
        return _ok(
            selectors.quotation_detail(selectors.quotation(request.user, quotation.pk)),
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class QuotationDetailView(APIView):
    def get_permissions(self):
        return [CanReadOrders()] if self.request.method == "GET" else [p.CanManageOrders()]

    def get(self, request, pk):
        return _ok(selectors.quotation_detail(selectors.quotation(request.user, pk)))

    def patch(self, request, pk):
        data = _lines(_data(s.QuotationUpdate, request.data))
        services.update_quotation(request.user, pk, data, context=_ctx(request))
        return _ok(selectors.quotation_detail(selectors.quotation(request.user, pk)))


class QuotationTransitionView(APIView):
    permission_classes = [p.CanManageOrders]

    def post(self, request, pk):
        data = _data(s.Transition, request.data)
        services.transition_quotation(
            request.user,
            pk,
            status=data["status"],
            expected_version=data["expected_version"],
            reason=data.get("reason", ""),
            context=_ctx(request),
        )
        return _ok(selectors.quotation_detail(selectors.quotation(request.user, pk)))


class QuotationReviseView(APIView):
    permission_classes = [p.CanManageOrders]

    def post(self, request, pk):
        data = _lines(_data(s.Revise, request.data))
        revision, created = services.revise_quotation(request.user, pk, data, context=_ctx(request))
        return _ok(
            selectors.quotation_detail(selectors.quotation(request.user, revision.pk)),
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class QuotationConvertView(APIView):
    permission_classes = [p.CanManageOrders]

    def post(self, request, pk):
        data = _data(s.Convert, request.data)
        order, created = services.convert_quotation(request.user, pk, data, context=_ctx(request))
        return _ok(
            selectors.order_detail(selectors.order(request.user, order.pk), request.user),
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class ReassignView(APIView):
    permission_classes = [p.CanSuperviseWork]
    model = None

    def post(self, request, pk):
        data = _data(s.Reassign, request.data)
        services.reassign(
            request.user,
            self.model,
            pk,
            responsible_id=data["responsible_id"],
            expected_version=data["expected_version"],
            reason=data.get("reason", ""),
            context=_ctx(request),
        )
        return _ok({"reassigned": True})


# --- reservations ---------------------------------------------------------------------------------
class ReservationsView(APIView):
    def get_permissions(self):
        return [CanReadOrders()] if self.request.method == "GET" else [p.CanManageOrders()]

    def get(self, request):
        q = _data(s.ValidityListQuery, request.query_params)
        return _ok(selectors.reservations(request.user, **q))

    def post(self, request):
        data = _lines(_data(s.ReservationCreate, request.data))
        reservation, created = services.create_reservation(
            request.user, data, context=_ctx(request)
        )
        return _ok(
            selectors.reservation_detail(selectors.reservation(request.user, reservation.pk)),
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class ReservationDetailView(APIView):
    permission_classes = [CanReadOrders]

    def get(self, request, pk):
        return _ok(selectors.reservation_detail(selectors.reservation(request.user, pk)))


class ReservationTransitionView(APIView):
    permission_classes = [p.CanManageOrders]

    def post(self, request, pk):
        data = _data(s.ReservationTransition, request.data)
        services.transition_reservation(
            request.user,
            pk,
            status=data["status"],
            expected_version=data["expected_version"],
            reason=data.get("reason", ""),
            reserved_until=data.get("reserved_until"),
            context=_ctx(request),
        )
        return _ok(selectors.reservation_detail(selectors.reservation(request.user, pk)))


class ReservationConvertView(APIView):
    permission_classes = [p.CanManageOrders]

    def post(self, request, pk):
        data = _data(s.Convert, request.data)
        order, created = services.convert_reservation(request.user, pk, data, context=_ctx(request))
        return _ok(
            selectors.order_detail(selectors.order(request.user, order.pk), request.user),
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


# --- orders ---------------------------------------------------------------------------------------
class OrdersView(APIView):
    def get_permissions(self):
        return [CanReadOrders()] if self.request.method == "GET" else [p.CanManageOrders()]

    def get(self, request):
        q = _data(s.OrderListQuery, request.query_params)
        return _ok(selectors.orders(request.user, **q))

    def post(self, request):
        data = _lines(_data(s.OrderCreate, request.data))
        order, created = services.create_order(request.user, data, context=_ctx(request))
        return _ok(
            selectors.order_detail(selectors.order(request.user, order.pk), request.user),
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class OrderDetailView(APIView):
    def get_permissions(self):
        return [CanReadOrders()] if self.request.method == "GET" else [p.CanManageOrders()]

    def get(self, request, pk):
        return _ok(selectors.order_detail(selectors.order(request.user, pk), request.user))

    def patch(self, request, pk):
        data = _lines(_data(s.OrderUpdate, request.data))
        services.update_order(request.user, pk, data, context=_ctx(request))
        return _ok(selectors.order_detail(selectors.order(request.user, pk), request.user))


class OrderBySaleKeyView(APIView):
    """Resolve a unified sale key (`engagement_center:<id>`) to the native order (drawers)."""

    permission_classes = [CanReadOrders]

    def get(self, request, sale_key):
        order = selectors.order_by_sale_key(request.user, sale_key)
        return _ok({"id": str(order.pk), "number": order.number})


class OrderStatusView(APIView):
    permission_classes = [p.CanManageOrders]

    def post(self, request, pk):
        data = _data(s.Transition, request.data)
        services.change_order_status(
            request.user,
            pk,
            status=data["status"],
            expected_version=data["expected_version"],
            reason=data.get("reason", ""),
            context=_ctx(request),
        )
        return _ok(selectors.order_detail(selectors.order(request.user, pk), request.user))


class OrderPaymentsView(APIView):
    permission_classes = [p.CanRecordPayments]

    def post(self, request, pk):
        data = _data(s.PaymentIn, request.data)
        payment, created = payments.record_payment(request.user, pk, data, context=_ctx(request))
        return _ok(
            selectors.order_detail(selectors.order(request.user, pk), request.user),
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class PaymentVerifyView(APIView):
    permission_classes = [p.CanVerifyPayments]

    def post(self, request, pk):
        data = _data(s.VerifyIn, request.data)
        payment = payments.verify_payment(
            request.user, pk, note=data.get("note", ""), context=_ctx(request)
        )
        return _ok(
            selectors.order_detail(selectors.order(request.user, payment.order_id), request.user)
        )


class PaymentVoidView(APIView):
    permission_classes = [p.CanVerifyPayments]

    def post(self, request, pk):
        data = _data(s.VoidIn, request.data)
        replacement = data.get("replacement")
        payment, _ = payments.void_payment(
            request.user,
            pk,
            reason=data["reason"],
            replacement=dict(replacement) if replacement else None,
            context=_ctx(request),
        )
        return _ok(
            selectors.order_detail(selectors.order(request.user, payment.order_id), request.user)
        )


class OrderRefundsView(APIView):
    permission_classes = [p.CanRecordPayments]

    def post(self, request, pk):
        data = _data(s.RefundIn, request.data)
        payments.request_refund(request.user, pk, data, context=_ctx(request))
        return _ok(
            selectors.order_detail(selectors.order(request.user, pk), request.user),
            status.HTTP_201_CREATED,
        )


class RefundTransitionView(APIView):
    permission_classes = [p.CanManageRefunds]

    def post(self, request, pk):
        data = _data(s.RefundTransition, request.data)
        refund = payments.transition_refund(
            request.user,
            pk,
            status=data["status"],
            reference=data.get("reference", ""),
            reason=data.get("reason", ""),
            context=_ctx(request),
        )
        return _ok(
            selectors.order_detail(selectors.order(request.user, refund.order_id), request.user)
        )


# --- cases ----------------------------------------------------------------------------------------
class CasesView(APIView):
    def get_permissions(self):
        return [CanReadCases()] if self.request.method == "GET" else [p.CanManageCases()]

    def get(self, request):
        q = _data(s.CaseListQuery, request.query_params)
        return _ok(selectors.cases(request.user, **q))

    def post(self, request):
        data = _data(s.CaseCreate, request.data)
        case, created = cases.create_case(request.user, data, context=_ctx(request))
        return _ok(
            selectors.case_detail(selectors.case(request.user, case.pk)),
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class CaseDetailView(APIView):
    def get_permissions(self):
        return [CanReadCases()] if self.request.method == "GET" else [p.CanManageCases()]

    def get(self, request, pk):
        return _ok(selectors.case_detail(selectors.case(request.user, pk)))

    def patch(self, request, pk):
        data = _data(s.CaseUpdate, request.data)
        cases.update_case(request.user, pk, data, context=_ctx(request))
        return _ok(selectors.case_detail(selectors.case(request.user, pk)))


class CaseStatusView(APIView):
    permission_classes = [p.CanManageCases]

    def post(self, request, pk):
        data = _data(s.CaseStatus, request.data)
        cases.change_case_status(
            request.user,
            pk,
            status=data["status"],
            expected_version=data["expected_version"],
            resolution=data.get("resolution", ""),
            note=data.get("note", ""),
            context=_ctx(request),
        )
        return _ok(selectors.case_detail(selectors.case(request.user, pk)))


class CaseNotesView(APIView):
    permission_classes = [p.CanManageCases]

    def post(self, request, pk):
        data = _data(s.CaseNote, request.data)
        cases.add_case_note(request.user, pk, body=data["body"], context=_ctx(request))
        return _ok(selectors.case_detail(selectors.case(request.user, pk)), status.HTTP_201_CREATED)


# --- customers ------------------------------------------------------------------------------------
class CustomerDocumentsView(APIView):
    permission_classes = [CanReadOrders | CanReadCases]

    def get(self, request, customer_id):
        return _ok(selectors.customer_documents(request.user, customer_id))


class CustomerProfileView(APIView):
    """Acquisition source of a customer (Engagement Center only; audited)."""

    def get_permissions(self):
        if self.request.method == "GET":
            return [bp.CanViewCustomers()]
        return [bp.CanManageCustomers()]

    def get(self, request, customer_id):
        profile = CustomerProfile.objects.filter(customer_id=customer_id).first()
        return _ok(
            {
                "acquisition_channel": profile.acquisition_channel if profile else "",
                "acquisition_note": profile.acquisition_note if profile else "",
                "updated_at": profile.updated_at if profile else None,
            }
        )

    def put(self, request, customer_id):
        from apps.crm.models import Customer

        data = _data(s.Profile, request.data)
        if not Customer.objects.filter(pk=customer_id).exists():
            raise NotFound()
        with transaction.atomic():
            profile = (
                CustomerProfile.objects.select_for_update().filter(customer_id=customer_id).first()
            )
            before = profile.acquisition_channel if profile else ""
            CustomerProfile.objects.update_or_create(
                customer_id=customer_id,
                defaults={
                    "acquisition_channel": data["acquisition_channel"],
                    "acquisition_note": data.get("acquisition_note", "").strip(),
                    "updated_by": request.user,
                    "updated_at": timezone.now(),
                },
            )
            audit.record(
                "business.customer_acquisition_updated",
                actor=request.user,
                target_type="crm.customer",
                target_id=str(customer_id),
                context=_ctx(request),
                metadata={"before": before, "after": data["acquisition_channel"]},
            )
        return self.get(request, customer_id)


# --- pipeline -------------------------------------------------------------------------------------
class OpportunityPipelineView(APIView):
    permission_classes = [p.CanManageOrders]

    def post(self, request, opportunity_id):
        data = _data(s.Pipeline, request.data)
        opportunity = leads.update_pipeline(
            request.user,
            opportunity_id,
            stage=data.get("stage"),
            estimated_value=data.get("estimated_value"),
            clear_estimated_value=data.get("clear_estimated_value", False),
            expected_stage=data["expected_stage"],
            context=_ctx(request),
        )
        return _ok(
            {
                "id": str(opportunity.pk),
                "stage": opportunity.stage,
                "estimated_value": None
                if opportunity.estimated_value is None
                else f"{opportunity.estimated_value:.2f}",
                "status": opportunity.status,
            }
        )


class OpportunityLoseView(APIView):
    permission_classes = [p.CanManageOrders]

    def post(self, request, opportunity_id):
        data = _data(s.Lose, request.data)
        opportunity = leads.close_lost(
            request.user,
            opportunity_id,
            reason=data["reason"],
            note=data.get("note", ""),
            context=_ctx(request),
        )
        return _ok(
            {
                "id": str(opportunity.pk),
                "status": opportunity.status,
                "lost_reason": opportunity.lost_reason,
                "closed_at": opportunity.closed_at,
            }
        )


# --- work handover --------------------------------------------------------------------------------
class OpenWorkView(APIView):
    permission_classes = [p.CanSuperviseWork]

    def get(self, request, user_id):
        return _ok(handover.open_work(user_id))


class WorkTransferView(APIView):
    permission_classes = [p.CanSuperviseWork]

    def post(self, request):
        data = _data(s.Transfer, request.data)
        result = handover.transfer(
            request.user,
            from_user_id=data["from_user_id"],
            to_user_id=data["to_user_id"],
            kinds=data.get("kinds"),
            reason=data["reason"],
            context=_ctx(request),
        )
        return _ok({"result": result, "open_work": handover.open_work(data["from_user_id"])})


# --- reports --------------------------------------------------------------------------------------
class SalesOperationsReportView(APIView):
    permission_classes = [bp.CanViewReports]

    def get(self, request):
        q = _data(s.PeriodQuery, request.query_params)
        period = {"date_from": q["date_from"], "date_to": q["date_to"]}
        return _ok(
            {
                "operations": reports.operations(),
                "direct_sales": reports.direct_totals(**period),
                "by_employee": reports.employee_sales(**period),
                "by_channel": reports.channel_sales(**period),
                "pipeline": reports.pipeline(**period),
                "acquisition": reports.acquisition(**period),
            }
        )


class ExpireDueView(APIView):
    """Run the daily expiry now (supervisors); the same as `manage.py orders_expire`."""

    permission_classes = [p.CanSuperviseWork]

    def post(self, request):
        return _ok(services.expire_due(actor=request.user))


QuotationReassignView = type("QuotationReassignView", (ReassignView,), {"model": Quotation})
ReservationReassignView = type("ReservationReassignView", (ReassignView,), {"model": Reservation})
OrderReassignView = type("OrderReassignView", (ReassignView,), {"model": Order})


# --- unified sales workspace (B043 / T031) --------------------------------------------------------
class CanUseWorkspace(BasePermission):
    """View customers, and capture leads (calls.handle_calls) or sales documents
    (orders.manage_orders). Each outcome is checked again by the service."""

    def has_permission(self, request, view):
        user = request.user
        return bool(
            user
            and user.is_authenticated
            and not user.is_superuser
            and not user.is_staff
            and workspace.can_use(user)
        )


class WorkspaceIdentifyView(APIView):
    """GET crm/sales-workspace/identify/?phone= — the phone's current owner, if any."""

    permission_classes = [CanUseWorkspace]

    def get(self, request):
        q = _data(s.WorkspaceIdentifyQuery, request.query_params)
        return _ok(workspace.identify(q["phone"]))


class WorkspaceCustomerView(APIView):
    """GET crm/sales-workspace/customers/<id>/ — what the employee needs to continue."""

    permission_classes = [CanUseWorkspace]

    def get(self, request, customer_id):
        return _ok(workspace.customer_context(request.user, customer_id))


class WorkspaceOutcomesView(APIView):
    """POST crm/sales-workspace/outcomes/ — save one outcome (idempotent per request key)."""

    permission_classes = [CanUseWorkspace]

    def post(self, request):
        data = _lines(_data(s.WorkspaceOutcomeIn, request.data))
        if data.get("convert"):
            data["convert"] = dict(data["convert"])
        row, created = workspace.save_outcome(request.user, data, context=_ctx(request))
        return _ok(
            workspace.outcome_payload(row),
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


# --- B044 work views (read-only; T032) -----------------------------------------------------------
class SignedInEmployee(BasePermission):
    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and not user.is_superuser and not user.is_staff)


class MyWorkView(APIView):
    """GET crm/my-work/ - counts of the work waiting for the signed-in employee (by permission)."""

    permission_classes = [SignedInEmployee]

    def get(self, request):
        return _ok(work.my_work(request.user))


class TeamWorkloadView(APIView):
    """GET crm/work/team/ - open work per employee (supervision)."""

    permission_classes = [p.CanSuperviseWork]

    def get(self, request):
        return _ok(work.team_workload())


class PaymentQueueView(APIView):
    """GET crm/order-payments/ - native payments recorded and awaiting verification."""

    permission_classes = [p.CanVerifyPayments | p.CanRecordPayments]

    def get(self, request):
        q = _data(s.PaymentQueueQuery, request.query_params)
        return _ok(work.payment_queue(request.user, **q))


class RefundQueueView(APIView):
    """GET crm/order-refunds/ - native refunds requested or handed over for payment."""

    permission_classes = [p.CanManageRefunds | p.CanRecordPayments]

    def get(self, request):
        q = _data(s.RefundQueueQuery, request.query_params)
        return _ok(work.refund_queue(request.user, **q))


class OpportunityDocumentsView(APIView):
    """GET crm/opportunities/<id>/documents/ - native documents created for an opportunity."""

    permission_classes = [CanReadOrders]

    def get(self, request, opportunity_id):
        return _ok(work.opportunity_documents(request.user, opportunity_id))
