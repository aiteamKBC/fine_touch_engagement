"""Shopify API (/api/v1/shopify/...; T008 envelope; responses not cached). Views handle HTTP only:
permissions, input shape and delegation to services and selectors (T003).

Permissions (codenames, shopify.0002; Super Admin only by default):
- stores, switches, synchronisation runs (queued for the background worker: 202), webhook
  events and reprocessing, privacy requests, identity changes and their review, abandoned
  checkouts list: shopify.manage_stores;
- follow-up from an abandoned checkout: shopify.manage_stores and orders.supervise_work (it
  assigns work to an employee);
- store report and store options: shopify.view_reports;
- historical data of closed stores (history/: stores, overview, orders and order detail,
  customers, products, transactions, abandoned checkouts, discounts; read-only, independent
  of the live switches): shopify.view_reports;
- abandoned checkouts on a customer profile: business.view_customers.
Public machine endpoint (no session, CSRF exempt, throttled): Shopify webhooks.
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import require
from apps.core.errors import NotFound
from apps.core.request_context import RequestContext
from apps.shopify import checkouts, history, intake, privacy, selectors, services, sync
from apps.shopify import vocabulary as v
from apps.shopify.api import serializers as s

MANAGE = "shopify.manage_stores"
REPORTS = "shopify.view_reports"
SUPERVISE_WORK = "orders.supervise_work"
VIEW_CUSTOMERS = "business.view_customers"

CanManage = require(MANAGE)
CanViewReports = require(REPORTS)
CanViewCustomers = require(VIEW_CUSTOMERS)


def may_assign_follow_up(user) -> bool:
    return bool(
        user
        and user.is_authenticated
        and not user.is_superuser
        and not user.is_staff
        and user.has_perm(MANAGE)
        and user.has_perm(SUPERVISE_WORK)
    )


class CanAssignFollowUp(BasePermission):
    def has_permission(self, request, view):
        return may_assign_follow_up(request.user)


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


class WebhookView(APIView):
    """POST: signed Shopify events (see intake)."""

    authentication_classes: list = []  # the HMAC authenticates; no session, no CSRF
    permission_classes = [AllowAny]
    throttle_scope = "shopify_webhook"

    def post(self, request):
        try:
            declared = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            declared = 0
        if not intake.endpoint_enabled():  # checked before the body is read
            raise NotFound()
        if declared > v.MAX_BODY_BYTES:
            raise intake.WebhookTooLarge()
        intake.receive(request.headers, request.body, declared_length=declared)
        return _ok({"received": True})


class OverviewView(APIView):
    permission_classes = [CanManage]

    def get(self, request):
        return _ok(selectors.overview())


class StoresView(APIView):
    permission_classes = [CanManage]

    def post(self, request):
        store = services.create_store(
            _data(s.StoreCreate, request.data), actor=request.user, context=_ctx(request)
        )
        return _ok(selectors.store_detail(store.pk), status.HTTP_201_CREATED)


class StoreDetailView(APIView):
    permission_classes = [CanManage]

    def get(self, request, store_id):
        detail = selectors.store_detail(store_id)
        if detail is None:
            raise NotFound()
        return _ok({**detail, "runs": selectors.runs(store_id)})

    def patch(self, request, store_id):
        services.update_store(
            store_id, _data(s.StoreUpdate, request.data), actor=request.user, context=_ctx(request)
        )
        return _ok(selectors.store_detail(store_id))


class StoreSwitchesView(APIView):
    permission_classes = [CanManage]

    def post(self, request, store_id):
        data = _data(s.Switches, request.data)
        services.set_switches(store_id, **data, actor=request.user, context=_ctx(request))
        return _ok(selectors.store_detail(store_id))


class StoreSyncView(APIView):
    permission_classes = [CanManage]

    def post(self, request, store_id):
        data = _data(s.SyncRequest, request.data)
        record = sync.request(store_id, data["kind"], actor=request.user, context=_ctx(request))
        record.refresh_from_db()  # the worker may already have picked it up (eager in tests)
        return _ok(
            {
                "id": str(record.pk),
                "status": record.status,
                "error_code": record.error_code,
                "counts": record.counts,
            },
            status.HTTP_202_ACCEPTED,
        )


class IdentityChangesView(APIView):
    permission_classes = [CanManage]

    def get(self, request):
        q = _data(s.IdentityChangeQuery, request.query_params)
        return _ok(
            selectors.identity_changes(
                store_id=q.get("store"),
                status=q.get("status"),
                page=q["page"],
                page_size=q["page_size"],
            )
        )


class IdentityChangeReviewView(APIView):
    permission_classes = [CanManage]

    def post(self, request, change_id):
        data = _data(s.IdentityChangeReview, request.data)
        change = services.review_identity_change(
            change_id, data["outcome"], actor=request.user, context=_ctx(request)
        )
        return _ok({"id": str(change.pk), "status": change.status, "outcome": change.outcome})


class EventsView(APIView):
    permission_classes = [CanManage]

    def get(self, request):
        q = _data(s.EventQuery, request.query_params)
        return _ok(
            selectors.events(
                store_id=q.get("store"),
                status=q.get("status"),
                page=q["page"],
                page_size=q["page_size"],
            )
        )


class EventReprocessView(APIView):
    permission_classes = [CanManage]

    def post(self, request, event_id):
        result = intake.reprocess(event_id, actor=request.user, context=_ctx(request))
        return _ok({"status": result})


class PrivacyRequestsView(APIView):
    permission_classes = [CanManage]

    def get(self, request):
        q = _data(s.PrivacyQuery, request.query_params)
        return _ok(
            selectors.privacy_requests(
                status=q.get("status"), page=q["page"], page_size=q["page_size"]
            )
        )


class PrivacyCompleteView(APIView):
    permission_classes = [CanManage]

    def post(self, request, request_id):
        record = privacy.complete(request_id, actor=request.user, context=_ctx(request))
        return _ok({"id": str(record.pk), "status": record.status})


class CheckoutsView(APIView):
    """The unified abandoned-checkout workspace (every source that provides them; today Shopify
    only). `sources`: the sources that hold abandoned checkouts, for the source selector."""

    permission_classes = [CanManage]

    def get(self, request):
        from apps.business.selectors import validate_channel

        q = _data(s.CheckoutQuery, request.query_params)
        source = validate_channel(q.get("source"))
        result = selectors.checkouts(
            source=source,
            store_ref=q.get("store"),
            state=q.get("state"),
            date_from=q.get("date_from"),
            date_to=q.get("date_to"),
            page=q["page"],
            page_size=q["page_size"],
        )
        result["sources"] = selectors.checkout_sources()
        return _ok(result)


class CheckoutDetailView(APIView):
    """One abandoned checkout (read only: opening it changes nothing), with its follow-up."""

    permission_classes = [CanManage]

    def get(self, request, checkout_key):
        detail = selectors.checkout_detail(checkout_key)
        if detail is None:
            raise NotFound()
        detail["follow_up"] = checkouts.follow_up_state(detail.get("opportunity_id"))
        detail["can_follow_up"] = may_assign_follow_up(request.user)
        return _ok(detail)


class CheckoutFollowUpView(APIView):
    permission_classes = [CanAssignFollowUp]

    def post(self, request, checkout_key):
        data = _data(s.FollowUp, request.data)
        opportunity, created = checkouts.follow_up(
            checkout_key,
            owner_id=data["owner_id"],
            due_at=data.get("due_at"),
            expected_owner_id=data.get("expected_owner_id"),
            reason=data.get("reason", ""),
            actor=request.user,
            context=_ctx(request),
        )
        return _ok(
            {
                "opportunity_id": str(opportunity.pk),
                "created": created,
                "follow_up": checkouts.follow_up_state(opportunity.pk),
            },
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class ReportView(APIView):
    permission_classes = [CanViewReports]

    def get(self, request):
        q = _data(s.ReportQuery, request.query_params)
        return _ok(
            selectors.store_report(
                store_ref=q.get("store"), date_from=q.get("date_from"), date_to=q.get("date_to")
            )
        )


class StoreOptionsView(APIView):
    permission_classes = [CanViewReports]

    def get(self, request):
        return _ok({"stores": selectors.store_options()})


class CustomerCheckoutsView(APIView):
    permission_classes = [CanViewCustomers]

    def get(self, request, customer_id):
        results = selectors.customer_checkouts(customer_id)
        if not request.user.has_perm("business.view_sales"):
            # Amounts and line prices stay with staff who may see sales (agents never do).
            for row in results:
                row["total_price"] = None
                row["lines"] = [
                    {k: x.get(k) for k in ("title", "quantity")} for x in row.get("lines") or []
                ]
        return _ok({"results": results})


# --- historical data of closed stores (read-only business dashboard) --------------------------
class HistoryStoresView(APIView):
    permission_classes = [CanViewReports]

    def get(self, request):
        return _ok({"stores": history.stores()})


class HistoryOverviewView(APIView):
    permission_classes = [CanViewReports]

    def get(self, request):
        q = _data(s.ReportQuery, request.query_params)
        return _ok(
            history.overview(
                store_ref=q.get("store"), date_from=q.get("date_from"), date_to=q.get("date_to")
            )
        )


class HistoryOrdersView(APIView):
    permission_classes = [CanViewReports]

    def get(self, request):
        q = _data(s.HistoryOrderQuery, request.query_params)
        return _ok(
            history.orders(
                store_ref=q.get("store"),
                q=q.get("q"),
                financial_class=q.get("financial_class"),
                payment_status=q.get("payment_status"),
                fulfilment_status=q.get("fulfilment_status"),
                recognised=q.get("recognised"),
                date_from=q.get("date_from"),
                date_to=q.get("date_to"),
                page=q["page"],
                page_size=q["page_size"],
            )
        )


class HistoryOrderDetailView(APIView):
    permission_classes = [CanViewReports]

    def get(self, request, order_key):
        row = history.order_detail(order_key)
        if row is None:
            raise NotFound()
        return _ok(row)


class HistoryCustomersView(APIView):
    permission_classes = [CanViewReports]

    def get(self, request):
        q = _data(s.HistoryCustomerQuery, request.query_params)
        return _ok(
            history.customers(
                store_ref=q.get("store"),
                q=q.get("q"),
                linked=q.get("linked"),
                page=q["page"],
                page_size=q["page_size"],
            )
        )


class HistoryProductsView(APIView):
    permission_classes = [CanViewReports]

    def get(self, request):
        q = _data(s.HistoryProductQuery, request.query_params)
        return _ok(
            history.products(
                store_ref=q.get("store"),
                q=q.get("q"),
                status=q.get("status"),
                page=q["page"],
                page_size=q["page_size"],
            )
        )


class HistoryTransactionsView(APIView):
    permission_classes = [CanViewReports]

    def get(self, request):
        q = _data(s.HistoryTransactionQuery, request.query_params)
        return _ok(
            history.transactions(
                store_ref=q.get("store"),
                q=q.get("q"),
                kind=q.get("kind"),
                status=q.get("status"),
                date_from=q.get("date_from"),
                date_to=q.get("date_to"),
                page=q["page"],
                page_size=q["page_size"],
            )
        )


class HistoryCheckoutsView(APIView):
    permission_classes = [CanViewReports]

    def get(self, request):
        q = _data(s.HistoryQuery, request.query_params)
        return _ok(
            history.checkouts(
                store_ref=q.get("store"),
                q=q.get("q"),
                date_from=q.get("date_from"),
                date_to=q.get("date_to"),
                page=q["page"],
                page_size=q["page_size"],
            )
        )


class HistoryDiscountsView(APIView):
    permission_classes = [CanViewReports]

    def get(self, request):
        q = _data(s.HistoryQuery, request.query_params)
        return _ok(
            history.discounts(store_ref=q.get("store"), page=q["page"], page_size=q["page_size"])
        )
