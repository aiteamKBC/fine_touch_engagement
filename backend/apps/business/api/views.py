"""Business CRM API (B040 / T028). Views handle HTTP only: validation, permissions and delegation
to selectors and services (T003). Contracts: Engineering/API_CONTRACTS.md §10.

Authorisation (D13), enforced on every endpoint:
- business.view_customers   customers directory, Customer 360 (agents and Super Admins)
- business.manage_customers create customers, update names and add contacts
- business.view_catalogue   product catalogue and product details
- business.view_sales       sales, orders and payments; sales figures inside other screens
- business.view_quotes      quotation requests and opportunities (with requester contact)
- business.view_reports     business dashboard and reports
- business.review_data      identity review, product links, test records, held historical rows
- business.confirm_payments collection and manual refund confirmations (through the website) and
                            staff verification of cash-on-delivery collections (D-A)
- business.correct_history  completion and correction of historical sales (audited, append-only)
The channel filter narrows data; it never widens access.
"""

from __future__ import annotations

from uuid import UUID

from django.http import HttpResponse
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import BasePermission
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.business import (
    collection_verification,
    exports,
    finance,
    financial_actions,
    merge,
    notes,
    quote_assignment,
    selectors,
    services,
    uat_cleanup,
)
from apps.business import permissions as p
from apps.business.api import serializers as s
from apps.core.errors import DomainError, NotFound
from apps.core.request_context import RequestContext


def _query(serializer_class, request: Request) -> dict:
    serializer = serializer_class(data=request.query_params)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def _body(serializer_class, request: Request) -> dict:
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def _ok(data, code=status.HTTP_200_OK) -> Response:
    response = Response(data, status=code)
    response["Cache-Control"] = "no-store"
    return response


def _can(request: Request, permission: str) -> bool:
    return request.user.has_perm(permission)


class CanAssignQuotes(BasePermission):
    """Quotation assignment is supervision: it also needs `calls.view_operations` (D-C)."""

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.has_perm("calls.view_operations"))


class AnyBusinessAccess(BasePermission):
    def has_permission(self, request, view):
        return any(
            perm().has_permission(request, view)
            for perm in (p.CanViewCustomers, p.CanViewCatalogue, p.CanViewSales, p.CanViewReports)
        )


# --- reference ----------------------------------------------------------------------------------
class ChannelsView(APIView):
    permission_classes = [AnyBusinessAccess]

    def get(self, request):
        return _ok({"channels": selectors.channels()})


# --- dashboard and reports ----------------------------------------------------------------------
class DashboardView(APIView):
    permission_classes = [p.CanViewReports]

    def get(self, request):
        q = _query(s.SalesQuery, request)
        return _ok(
            selectors.dashboard(
                channel=q["channel"],
                source=q["source"],
                date_from=q["date_from"],
                date_to=q["date_to"],
            )
        )


class SalesReportView(APIView):
    permission_classes = [p.CanViewReports]

    def get(self, request):
        q = _query(s.SalesQuery, request)
        return _ok(
            selectors.sales_report(
                channel=q["channel"],
                source=q["source"],
                date_from=q["date_from"],
                date_to=q["date_to"],
                group=q["group"],
            )
        )


# --- sales and payments -------------------------------------------------------------------------
def _sales_filters(q: dict) -> dict:
    """The sales list filters as `selectors.sales` takes them (screen and export alike)."""
    return {
        "channel": q["channel"],
        "source": q["source"],
        "date_from": q["date_from"],
        "date_to": q["date_to"],
        "order_status": q.get("order_status") or None,
        "payment_status": q.get("payment_status") or None,
        "financial_class": q.get("financial_class") or None,
        "financial_classes": q["financial_classes"] or None,
        "orders_only": q["orders_only"],
        "undated": q["undated"],
        "receivable": q.get("receivable") or None,
        "collection": q.get("collection") or None,
        "suspected_test": q["suspected_test"],
        "qualifying_only": q["qualifying_only"],
        "product_ref": q["product_ref"] or None,
        "product_key": q["product"] or None,
        "identified": q["identified"],
        "payment_method": q["payment_method"] or None,
        "source_review": q.get("source_review", False),
        "q": q["q"],
        "include_test": q["include_test"],
        "sort": q["sort"],
    }


class SalesView(APIView):
    permission_classes = [p.CanViewSales]

    def get(self, request):
        q = _query(s.SalesQuery, request)
        return _ok(selectors.sales(**_sales_filters(q), page=q["page"], page_size=q["page_size"]))


# --- exports (2026-12-18) -----------------------------------------------------------------------
def _export_language(request, q: dict) -> str:
    preferred = getattr(request.user, "preferred_language", "") or "ar"
    return q.get("lang") or (preferred if preferred in exports.LANGUAGES else "ar")


def _file(export: exports.ExportFile) -> HttpResponse:
    response = HttpResponse(export.content, content_type=export.content_type)
    response["Content-Disposition"] = f'attachment; filename="{export.filename}"'
    response["Cache-Control"] = "no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


class SalesReportExportView(APIView):
    """GET reports/sales/export/ — the Reports page as XLSX (figures, breakdowns, records) or CSV
    (figures by period). Amounts and records: sales access as well as report access."""

    permission_classes = [p.CanViewReports, p.CanViewSales]

    def get(self, request):
        q = _query(s.SalesExportQuery, request)
        filters = {
            "channel": q["channel"],
            "source": q["source"],
            "date_from": q["date_from"],
            "date_to": q["date_to"],
            "group": q["group"],
        }
        return _file(
            exports.export_sales_report(
                filters,
                fmt=q["export_format"],
                lang=_export_language(request, q),
                actor=request.user,
                context=RequestContext.from_request(request),
            )
        )


class SalesExportView(APIView):
    """GET sales/export/ — the sales list with its filters (XLSX: summary + records; CSV)."""

    permission_classes = [p.CanViewSales]

    def get(self, request):
        q = _query(s.SalesExportQuery, request)
        return _file(
            exports.export_sales(
                _sales_filters(q),
                fmt=q["export_format"],
                lang=_export_language(request, q),
                actor=request.user,
                context=RequestContext.from_request(request),
            )
        )


class PaymentsExportView(APIView):
    """GET payments/export/ — the payments list with its filters."""

    permission_classes = [p.CanViewSales]

    def get(self, request):
        q = _query(s.SalesExportQuery, request)
        filters = {
            "channel": q["channel"],
            "source": q["source"],
            "date_from": q["date_from"],
            "date_to": q["date_to"],
            "kind": q.get("kind") or None,
            "payment_status": q.get("payment_status") or None,
            "basis": q.get("basis") or None,
            "customer_id": q["customer"],
        }
        return _file(
            exports.export_payments(
                filters,
                fmt=q["export_format"],
                lang=_export_language(request, q),
                actor=request.user,
                context=RequestContext.from_request(request),
            )
        )


class CustomersExportView(APIView):
    """GET customers/export/ — the customer list with its filters. A bulk copy of customer
    contact details is a management export: customer access **and** report access (Super Admin);
    purchase columns only with sales access, as on the screen."""

    permission_classes = [p.CanViewCustomers, p.CanViewReports]

    def get(self, request):
        q = _query(s.CustomerExportQuery, request)
        filters = {
            "channel": q["channel"],
            "q": q["q"],
            "stage": q.get("stage") or None,
            "status": q["status"],
            "sort": q["sort"],
            "source": q["source"],
            "account_status": q.get("account_status") or None,
        }
        return _file(
            exports.export_customers(
                filters,
                fmt=q["export_format"],
                lang=_export_language(request, q),
                actor=request.user,
                with_sales=_can(request, p.VIEW_SALES),
                context=RequestContext.from_request(request),
            )
        )


class SaleDetailView(APIView):
    permission_classes = [p.CanViewSales]

    def get(self, request, sale_key: str):
        data = selectors.sale_detail(sale_key, with_contact=True)
        if not _can(request, p.REVIEW_DATA):
            data["identity_review"] = None  # review details belong to data reviewers
        if data.get("financial") and not _can(request, p.CONFIRM_PAYMENTS):
            data["financial"]["actions"] = None  # actions only for authorised staff
        elif data.get("financial"):
            data["financial"]["collection_verification"]["can_verify"] = True
        if data.get("history"):
            data["history"]["can_correct"] = data["history"]["corrections_available"] and _can(
                request, p.CORRECT_HISTORY
            )
        return _ok(data)


class SaleCorrectionView(APIView):
    """Complete or correct a historical sale (owner decision 2026-12-18, section 7). Website
    orders are refused: they are owned and corrected by their website."""

    permission_classes = [p.CanViewSales, p.CanCorrectHistory]

    def post(self, request, sale_key: str):
        system, _, pk = sale_key.partition(":")
        if system != finance.HISTORICAL:
            raise DomainError(code="not_historical_record")
        try:
            sale_id = UUID(pk)
        except ValueError:
            raise DomainError(code="sale_not_found") from None
        data = _body(s.HistoricalCorrection, request)
        from apps.sales_history import corrections

        result = corrections.correct_sale(
            sale_id,
            changes=data["changes"],
            expected=data["expected"],
            reason=data["reason"],
            evidence_reference=data["evidence_reference"],
            actor=request.user,
            context=RequestContext.from_request(request),
        )
        return _ok(result)


class SaleFinancialActionView(APIView):
    """Confirm a collection or a manual refund. Validated here and handed to the website, which
    records it; refused with `website_integration_unavailable` (503) while the website has no
    financial API. Nothing is recorded or counted in the CRM either way."""

    permission_classes = [p.CanViewSales, p.CanConfirmPayments]

    def post(self, request, sale_key: str, action: str):
        data = _body(s.FinancialAction, request)
        result = financial_actions.submit(
            sale_key,
            action,
            data,
            actor=request.user,
            context=RequestContext.from_request(request),
        )
        return _ok(result, status.HTTP_202_ACCEPTED)


class SaleCollectionVerificationView(APIView):
    """Record a staff cash collection for a cash-on-delivery website order (D-A). Recorded in the
    CRM only: the website's order and payment records never change."""

    permission_classes = [p.CanViewSales, p.CanConfirmPayments]

    def post(self, request, sale_key: str):
        data = _body(s.CollectionVerificationCreate, request)
        record, created = collection_verification.verify(
            sale_key, data, actor=request.user, context=RequestContext.from_request(request)
        )
        detail = selectors.sale_detail(sale_key, with_contact=False)
        return _ok(
            {
                "verification": collection_verification.record_payload(record),
                "created": created,
                "financial": {**detail["financial"], "actions": None},
            },
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class SaleCollectionVerificationCorrectView(APIView):
    """Void a wrong verification with a reason, optionally replacing it (D-A)."""

    permission_classes = [p.CanViewSales, p.CanConfirmPayments]

    def post(self, request, sale_key: str, verification_id: UUID):
        serializer = s.CollectionVerificationCorrection(data=request.data)
        if not serializer.is_valid():
            errors = dict(serializer.errors)
            nested = errors.pop("replacement", None)
            if isinstance(nested, dict):
                errors.update({f"replacement.{k}": v for k, v in nested.items()})
            elif nested is not None:
                errors["replacement"] = nested
            raise ValidationError(errors)
        data = serializer.validated_data
        voided, replacement = collection_verification.correct(
            sale_key,
            UUID(str(verification_id)),
            data,
            actor=request.user,
            context=RequestContext.from_request(request),
        )
        return _ok(
            {
                "voided": collection_verification.record_payload(voided),
                "replacement": None
                if replacement is None
                else collection_verification.record_payload(replacement),
            }
        )


class CollectionStaffView(APIView):
    """Active employees who can be named as responsible for a collection (D-A form)."""

    permission_classes = [p.CanConfirmPayments]

    def get(self, request):
        return _ok({"employees": collection_verification.collection_staff()})


class BuyersView(APIView):
    """Customers behind the dashboard Buyers / Repeat buyers figures (names: customer access;
    purchase values: sales access)."""

    permission_classes = [p.CanViewReports, p.CanViewCustomers]

    def get(self, request):
        q = _query(s.BuyersQuery, request)
        return _ok(
            selectors.buyers(
                channel=q["channel"],
                date_from=q["date_from"],
                date_to=q["date_to"],
                min_purchases=q["min_purchases"],
                product_key=q["product"] or None,
                page=q["page"],
                page_size=q["page_size"],
                with_sales=_can(request, p.VIEW_SALES),
                source=q["source"],
            )
        )


class ProductSalesView(APIView):
    """Confirmed sale lines behind one dashboard top-products entry, or of one channel product
    (`product`, Product 360)."""

    permission_classes = [p.CanViewSales]

    def get(self, request):
        q = _query(s.SalesQuery, request)
        if not q["product_ref"] and not q["product"]:
            raise DomainError(code="product_ref_required", fields={"product_ref": ["required"]})
        return _ok(
            selectors.product_sales(
                channel=q["channel"],
                date_from=q["date_from"],
                date_to=q["date_to"],
                product_ref=q["product_ref"] or None,
                product_key=q["product"] or None,
                page=q["page"],
                page_size=q["page_size"],
                source=q["source"],
            )
        )


class PaymentsView(APIView):
    permission_classes = [p.CanViewSales]

    def get(self, request):
        q = _query(s.SalesQuery, request)
        return _ok(
            selectors.payments(
                channel=q["channel"],
                source=q["source"],
                date_from=q["date_from"],
                date_to=q["date_to"],
                kind=q.get("kind") or None,
                status=q.get("payment_status") or None,
                basis=q.get("basis") or None,
                customer_id=q["customer"],
                page=q["page"],
                page_size=q["page_size"],
            )
        )


class PaymentDetailView(APIView):
    """One payment record, its order and the order's other payment records (record drawer)."""

    permission_classes = [p.CanViewSales]

    def get(self, request, payment_key: str):
        return _ok(selectors.payment_detail(payment_key))


# --- customers ----------------------------------------------------------------------------------
class CustomersView(APIView):
    def get_permissions(self):
        return [p.CanManageCustomers()] if self.request.method == "POST" else [p.CanViewCustomers()]

    def get(self, request):
        q = _query(s.CustomerQuery, request)
        return _ok(
            selectors.customers(
                channel=q["channel"],
                q=q["q"],
                stage=q.get("stage") or None,
                status=q["status"],
                sort=q["sort"],
                page=q["page"],
                page_size=q["page_size"],
                with_sales=_can(request, p.VIEW_SALES),
                source=q["source"],
                account_status=q.get("account_status") or None,
            )
        )

    def post(self, request):
        data = _body(s.CustomerCreate, request)
        registration = services.create_customer(
            **data, actor=request.user, context=RequestContext.from_request(request)
        )
        return _ok(
            {"customer_id": registration.customer_id, "created": registration.created},
            status.HTTP_201_CREATED if registration.created else status.HTTP_200_OK,
        )


class CustomerMergePreviewView(APIView):
    """Read-only preview of merging customer `merge` into this customer (B042 §5): both
    customers, every affected relationship, the resulting stage, blockers and warnings.
    Super Admin only (`business.merge_customers`)."""

    permission_classes = [p.CanMergeCustomers]

    def get(self, request, customer_id: UUID):
        q = _query(s.MergePreviewQuery, request)
        return _ok(merge.preview(q["merge"], customer_id))


class CustomerMergeView(APIView):
    """Merge customer `merge` into this customer (B042 §5). Needs the versions shown in the
    preview and a reason; the merged customer is kept (status merged), never deleted."""

    permission_classes = [p.CanMergeCustomers]

    def post(self, request, customer_id: UUID):
        data = _body(s.MergeRequest, request)
        result = merge.merge(
            data["merge"],
            customer_id,
            source_version=data["merge_version"],
            target_version=data["keep_version"],
            reason=data["reason"],
            actor=request.user,
            context=RequestContext.from_request(request),
        )
        return _ok(result)


class MergeReversalPreviewView(APIView):
    """Read-only preview of reversing an incorrect merge (final B042 owner decision): the merge,
    both customers, what is restored and what blocks it. Super Admin only."""

    permission_classes = [p.CanMergeCustomers]

    def get(self, request, merge_id: UUID):
        return _ok(merge.reversal_preview(merge_id))


class MergeReversalView(APIView):
    """Reverse an incorrect merge (versions from the preview and a reason; audited; nothing is
    deleted). Super Admin only."""

    permission_classes = [p.CanMergeCustomers]

    def post(self, request, merge_id: UUID):
        data = _body(s.MergeReversalRequest, request)
        return _ok(
            merge.reverse(
                merge_id,
                source_version=data["source_version"],
                target_version=data["target_version"],
                reason=data["reason"],
                actor=request.user,
                context=RequestContext.from_request(request),
            )
        )


class UatCleanupView(APIView):
    """UAT cleanup batches (GET) and the controlled removal of explicitly selected UAT records
    from the business figures (POST: records, reason, confirmation token from the preview).
    Super Admin only (`business.uat_cleanup`); nothing is deleted."""

    permission_classes = [p.CanCleanUpUat]

    def get(self, request):
        return _ok({"results": uat_cleanup.batches()})

    def post(self, request):
        data = _body(s.UatCleanupRequest, request)
        return _ok(
            uat_cleanup.apply(
                data["records"],
                reason=data["reason"],
                confirmation_token=data["confirmation_token"],
                actor=request.user,
                context=RequestContext.from_request(request),
            )
        )


class UatCleanupPreviewView(APIView):
    """Read-only: dependency checks, warnings, exact impact and the confirmation token."""

    permission_classes = [p.CanCleanUpUat]

    def post(self, request):
        data = _body(s.UatCleanupPreview, request)
        return _ok(uat_cleanup.preview(data["records"]))


class UatCleanupRestoreView(APIView):
    """Bring one cleanup batch back into the business figures (reason required; audited)."""

    permission_classes = [p.CanCleanUpUat]

    def post(self, request, batch_id: UUID):
        data = _body(s.UatRestoreRequest, request)
        return _ok(
            uat_cleanup.restore(
                batch_id,
                reason=data["reason"],
                actor=request.user,
                context=RequestContext.from_request(request),
            )
        )


class CustomerDetailView(APIView):
    def get_permissions(self):
        return (
            [p.CanManageCustomers()] if self.request.method == "PATCH" else [p.CanViewCustomers()]
        )

    def get(self, request, customer_id: UUID):
        q = _query(s.ListQuery, request)
        return _ok(
            selectors.customer_profile(
                customer_id,
                with_sales=_can(request, p.VIEW_SALES),
                with_review=_can(request, p.REVIEW_DATA),
                channel=q["channel"],
                source=q["source"],
            )
        )

    def patch(self, request, customer_id: UUID):
        data = _body(s.CustomerUpdate, request)
        version = data.pop("expected_version")
        new_version = services.update_customer(
            customer_id,
            expected_version=version,
            changes=data,
            actor=request.user,
            context=RequestContext.from_request(request),
        )
        return _ok({"version": new_version})


class CustomerContactsView(APIView):
    permission_classes = [p.CanManageCustomers]

    def post(self, request, customer_id: UUID):
        data = _body(s.ContactCreate, request)
        contact_id = services.add_contact(
            customer_id, **data, actor=request.user, context=RequestContext.from_request(request)
        )
        return _ok({"contact_id": contact_id}, status.HTTP_201_CREATED)


class CustomerWebsiteAccountsView(APIView):
    """Website accounts of a CRM customer and the CRM → website requests (D2). Requests are
    queued for the website API; nothing is sent to a website from here."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [p.CanViewCustomers(), p.CanManageCustomers()]
        return [p.CanViewCustomers()]

    def get(self, request, customer_id: UUID):
        from apps.business import channel_accounts

        return _ok(channel_accounts.account_status(customer_id))

    def post(self, request, customer_id: UUID):
        from apps.business import channel_accounts

        data = _body(s.WebsiteAccountRequest, request)
        request_for = (
            channel_accounts.request_invitation
            if data["action"] == "invite"
            else channel_accounts.request_contact_update
        )
        result = request_for(
            customer_id,
            channel=data["channel"],
            actor=request.user,
            context=RequestContext.from_request(request),
        )
        return _ok(result, status.HTTP_201_CREATED if result["created"] else status.HTTP_200_OK)


class CustomerWebsiteRequestCancelView(APIView):
    permission_classes = [p.CanViewCustomers, p.CanManageCustomers]

    def post(self, request, customer_id: UUID, request_id: UUID):
        from apps.business import channel_accounts

        return _ok(
            channel_accounts.cancel_request(
                customer_id,
                request_id,
                actor=request.user,
                context=RequestContext.from_request(request),
            )
        )


class CustomerTimelineView(APIView):
    permission_classes = [p.CanViewCustomers]

    def get(self, request, customer_id: UUID):
        q = _query(s.TimelineQuery, request)
        # The timeline takes the scope as its channel token (ListQuery maps `websites` to
        # channel None + source channels, which would otherwise list every source).
        scope = {
            selectors.SOURCE_CHANNELS: selectors.WEBSITES_SCOPE,
            selectors.SOURCE_HISTORICAL: selectors.HISTORICAL_SCOPE,
        }.get(q["source"])
        data = selectors.customer_timeline(
            customer_id,
            channel=q["channel"] or scope,
            entry_type=q.get("entry_type") or None,
            page=q["page"],
            page_size=q["page_size"],
        )
        if not _can(request, p.VIEW_SALES):
            for row in data["results"]:
                row["amount"] = None
        return _ok(data)


class CustomerSalesView(APIView):
    """A customer's orders and sales (agents included: work-related, D13)."""

    permission_classes = [p.CanViewCustomers]

    def get(self, request, customer_id: UUID):
        q = _query(s.SalesQuery, request)
        data = selectors.sales(
            channel=q["channel"],
            source=q["source"],
            date_from=None,
            date_to=None,
            customer_id=customer_id,
            include_test=True,
            page=q["page"],
            page_size=q["page_size"],
        )
        if not _can(request, p.VIEW_SALES):
            # Agents see which orders exist and their status, never the amounts (D13).
            for row in data["results"]:
                for field in selectors.SALE_AMOUNT_FIELDS:
                    row[field] = None
            data["summary"] = {
                key: (None if selectors.is_money_key(key) else value)
                for key, value in data["summary"].items()
            }
            data["summary"]["incomplete"] = finance.without_values(
                data["summary"].get("incomplete")
            )
        return _ok(data)


# --- catalogue ----------------------------------------------------------------------------------
class ProductsView(APIView):
    permission_classes = [p.CanViewCatalogue]

    def get(self, request):
        q = _query(s.ProductQuery, request)
        return _ok(
            selectors.products(
                channel=q["channel"],
                q=q["q"],
                status=None if q["status"] == "all" else q["status"],
                product_type=q["product_type"] or None,
                is_set=q["is_set"],
                availability=q.get("availability") or None,
                linked=q["linked"],
                master=q["master"],
                sort=q["sort"],
                page=q["page"],
                page_size=q["page_size"],
            )
        )


class ProductDetailView(APIView):
    permission_classes = [p.CanViewCatalogue]

    def get(self, request, product_key: str):
        return _ok(selectors.product_detail(product_key, with_sales=_can(request, p.VIEW_SALES)))


class MasterCatalogueView(APIView):
    permission_classes = [p.CanViewCatalogue]

    def get(self, request):
        q = _query(s.ListQuery, request)
        return _ok(
            selectors.master_catalogue(
                channel=q["channel"], q=q["q"], page=q["page"], page_size=q["page_size"]
            )
        )


# --- quotation requests, opportunities ------------------------------------------------------------
def _can_assign_quotes(request) -> bool:
    return _can(request, p.VIEW_QUOTES) and _can(request, "calls.view_operations")


class QuotesView(APIView):
    permission_classes = [p.CanViewQuotes]

    def get(self, request):
        q = _query(s.SalesQuery, request)
        data = selectors.quote_requests(
            channel=q["channel"],
            include_test=q["include_test"],
            open_only=q["open_only"],
            customer_id=q["customer"],
            product_key=q["product"] or None,
            q=q["q"] or None,
            date_from=q["date_from"],
            date_to=q["date_to"],
            page=q["page"],
            page_size=q["page_size"],
        )
        quote_assignment.with_assignments(data.get("results") or [])
        data["can_assign"] = _can_assign_quotes(request)
        return _ok(data)


class CanViewQuoteOrIsAssigned(BasePermission):
    """Quotation viewers, or the employee the request is assigned to (D-C: assigned employees
    open their own requests from their follow-up list)."""

    def has_permission(self, request, view):
        if p.CanViewQuotes().has_permission(request, view):
            return True
        user = request.user
        key = view.kwargs.get("quote_key", "")
        return bool(
            user
            and user.is_authenticated
            and user.has_perm("calls.handle_calls")
            and quote_assignment.is_assigned_to(key, user)
        )


class QuoteDetailView(APIView):
    permission_classes = [CanViewQuoteOrIsAssigned]

    def get(self, request, quote_key: str):
        data = selectors.quote_detail(quote_key)
        if not _can(request, p.REVIEW_DATA):
            data["identity_review"] = None
        quote_assignment.with_assignments([data])
        data["can_assign"] = _can_assign_quotes(request)
        return _ok(data)


class QuoteAssignView(APIView):
    """Assign or reassign a quotation request to an employee who handles calls (D-C)."""

    permission_classes = [p.CanViewQuotes, CanAssignQuotes]

    def post(self, request, quote_key: str):
        data = _body(s.QuoteAssignment, request)
        quote_assignment.assign(
            quote_key,
            owner_id=data["owner_id"],
            due_at=data["due_at"],
            expected_owner_id=data["expected_owner_id"],
            reason=data["reason"],
            actor=request.user,
            context=RequestContext.from_request(request),
        )
        detail = selectors.quote_detail(quote_key)
        quote_assignment.with_assignments([detail])
        return _ok({"assignment": detail.get("assignment")})


class OpportunitiesView(APIView):
    permission_classes = [p.CanViewQuotes]

    # B044: optional status filter (open, won, lost); any other value is refused.
    STATUSES = ("open", "won", "lost")

    def get(self, request):
        q = _query(s.ListQuery, request)
        status_value = request.query_params.get("status") or None
        if status_value is not None and status_value not in self.STATUSES:
            raise ValidationError({"status": ["Unknown status."]})
        return _ok(
            selectors.opportunities(
                channel=q["channel"],
                status=status_value,
                customer_id=q["customer"],
                page=q["page"],
                page_size=q["page_size"],
            )
        )


class OpportunityDetailView(APIView):
    """One opportunity with its quotation requests and originating call (record drawer)."""

    permission_classes = [p.CanViewQuotes]

    def get(self, request, opportunity_id: UUID):
        return _ok(selectors.opportunity_detail(opportunity_id))


# --- reviews ------------------------------------------------------------------------------------
class IdentityReviewsView(APIView):
    permission_classes = [p.CanReviewData]

    def get(self, request):
        q = _query(s.ListQuery, request)
        status_value = request.query_params.get("status") or "open"
        if status_value not in ("open", "linked", "created", "dismissed"):
            status_value = "open"
        return _ok(
            selectors.identity_reviews(
                channel=q["channel"], status=status_value, page=q["page"], page_size=q["page_size"]
            )
        )


class IdentityReviewActionView(APIView):
    permission_classes = [p.CanReviewData]

    def post(self, request, review_id: UUID, action: str):
        if action == "link":
            data = _body(s.ReviewLink, request)
            review = services.review_link(
                review_id,
                data["customer_id"],
                actor=request.user,
                context=RequestContext.from_request(request),
            )
        elif action == "create":
            review = services.review_create(review_id, actor=request.user)
        else:
            data = _body(s.ReviewDismiss, request)
            review = services.review_dismiss(
                review_id,
                mark_test=data["mark_test"],
                reason=data["reason"],
                actor=request.user,
                context=RequestContext.from_request(request),
            )
        return _ok({"id": review.pk, "status": review.status, "customer_id": review.customer_id})


class ProductSuggestionsView(APIView):
    permission_classes = [p.CanReviewData]

    def get(self, request):
        q = _query(s.ListQuery, request)
        return _ok(
            selectors.product_suggestions(
                channel=q["channel"], page=q["page"], page_size=q["page_size"]
            )
        )


class MasterDecisionView(APIView):
    permission_classes = [p.CanReviewData]

    def post(self, request, master_id: UUID):
        data = _body(s.Decision, request)
        decided = services.decide_master(master_id, confirm=data["confirm"], actor=request.user)
        return _ok({"decided_links": decided})


class ProductLinkView(APIView):
    """Link a listing to an existing master product, or create one from the listing."""

    permission_classes = [p.CanReviewData]

    def post(self, request, product_key: str):
        if "master_product_id" in request.data:
            data = _body(s.LinkToMaster, request)
            link = services.link_listing_to_master(
                product_key=product_key, master_id=data["master_product_id"], actor=request.user
            )
            return _ok({"master_product_id": link.master_product_id}, status.HTTP_201_CREATED)
        data = _body(s.NewMaster, request)
        master = services.link_listing_to_new_master(
            product_key=product_key,
            kind=data["kind"],
            name_ar=data["name_ar"],
            name_en=data["name_en"],
            product_code=data.get("product_code") or None,
            actor=request.user,
        )
        return _ok({"master_product_id": master.pk}, status.HTTP_201_CREATED)


class TestRecordsView(APIView):
    permission_classes = [p.CanReviewData]

    def get(self, request):
        q = _query(s.ListQuery, request)
        return _ok(
            selectors.test_records(channel=q["channel"], page=q["page"], page_size=q["page_size"])
        )

    def post(self, request):
        from apps.crm import review_services

        data = _body(s.TestMark, request)
        mark = review_services.mark_test_record(**data, actor=request.user)
        return _ok({"id": mark.pk, "status": mark.status}, status.HTTP_201_CREATED)


class TestRecordWithdrawView(APIView):
    permission_classes = [p.CanReviewData]

    def post(self, request, mark_id: UUID):
        from apps.crm import review_services

        mark = review_services.withdraw_test_mark(mark_id, actor=request.user)
        return _ok({"id": mark.pk, "status": mark.status})


class HeldHistoricalRowsView(APIView):
    permission_classes = [p.CanReviewData]

    def get(self, request):
        q = _query(s.ListQuery, request)
        reason = request.query_params.get("reason") or None
        return _ok(
            selectors.held_historical_rows(reason=reason, page=q["page"], page_size=q["page_size"])
        )


# --- customer management (owner approval 2026-12-18) -------------------------------------------
class CustomerContactActionView(APIView):
    """POST customers/<id>/contacts/<contact_id>/primary|remove/."""

    permission_classes = [p.CanManageCustomers]

    def post(self, request, customer_id: UUID, contact_id: UUID, action: str):
        context = RequestContext.from_request(request)
        if action == "primary":
            services.set_primary_contact(
                customer_id, contact_id, actor=request.user, context=context
            )
            return _ok({"primary_contact_id": contact_id})
        if action == "remove":
            result = services.remove_contact(
                customer_id, contact_id, actor=request.user, context=context
            )
            return _ok(result)
        raise NotFound()


class CustomerLifecycleView(APIView):
    """POST customers/<id>/archive|restore/ — a management decision: customer management and
    data review (Super Admin)."""

    permission_classes = [p.CanManageCustomers, p.CanReviewData]

    def post(self, request, customer_id: UUID, action: str):
        data = _body(s.LifecycleChange, request)
        operation = {
            "archive": services.archive_customer,
            "restore": services.restore_customer,
        }.get(action)
        if operation is None:
            raise NotFound()
        version = operation(
            customer_id,
            expected_version=data["expected_version"],
            reason=data["reason"],
            actor=request.user,
            context=RequestContext.from_request(request),
        )
        return _ok({"version": version})


class CustomerNotesView(APIView):
    """GET/POST customers/<id>/notes/ — internal notes (read: customer access; write: customer
    management)."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [p.CanManageCustomers()]
        return [p.CanViewCustomers()]

    def get(self, request, customer_id: UUID):
        q = _query(s.ListQuery, request)
        return _ok(
            notes.list_notes(
                customer_id,
                request.user,
                can_manage=_can(request, p.MANAGE_CUSTOMERS),
                can_withdraw_any=_can(request, p.REVIEW_DATA),
                page=q["page"],
                page_size=q["page_size"],
            )
        )

    def post(self, request, customer_id: UUID):
        data = _body(s.NoteCreate, request)
        note, created = notes.add_note(
            customer_id,
            body=data["body"],
            request_key=data["request_key"],
            actor=request.user,
            context=RequestContext.from_request(request),
        )
        return _ok(
            notes.note_payload(note, request.user, can_withdraw_any=_can(request, p.REVIEW_DATA)),
            status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class CustomerNoteWithdrawView(APIView):
    """POST customers/<id>/notes/<note_id>/withdraw/ — the author, or a data reviewer."""

    permission_classes = [p.CanManageCustomers]

    def post(self, request, customer_id: UUID, note_id: UUID):
        data = _body(s.NoteWithdraw, request)
        notes.withdraw_note(
            customer_id,
            note_id,
            reason=data["reason"],
            actor=request.user,
            can_withdraw_any=_can(request, p.REVIEW_DATA),
            context=RequestContext.from_request(request),
        )
        return _ok({"id": note_id, "withdrawn": True})


class CustomerHistoryView(APIView):
    """GET customers/<id>/history/ — who changed the customer's record and when."""

    permission_classes = [p.CanViewCustomers]

    def get(self, request, customer_id: UUID):
        q = _query(s.ListQuery, request)
        return _ok(
            selectors.customer_history(customer_id, page=q["page"], page_size=q["page_size"])
        )
