"""Read side of native sales: lists, details and payloads (B041 / T029).

Visibility: holders of `orders.view_orders` or `orders.supervise_work` see every document; other
employees see the documents they are responsible for or created (cases: owned or created).
Amounts of native documents are shown to everyone who may see the document (BD-9 default: an
agent sees the prices of the sales they handle). Website sales amounts keep their D13 rule.
"""

from __future__ import annotations

from django.db.models import Q, QuerySet, Sum

from apps.core.errors import NotFound
from apps.crm.selectors import customer_group
from apps.orders import common as c
from apps.orders import payments
from apps.orders import permissions as p
from apps.orders import vocabulary as v
from apps.orders.models import Order, Quotation, Reservation, ServiceCase

MAX_PAGE = 100


def _money(value) -> str | None:
    return None if value is None else f"{value:.2f}"


def _scope(qs: QuerySet, user, *, owner_field: str = "responsible") -> QuerySet:
    if p.sees_all(user):
        return qs
    return qs.filter(Q(**{owner_field: user}) | Q(created_by=user))


def _customer(customer) -> dict:
    name = (
        customer.organization_name if customer.customer_type == "business" else customer.full_name
    )
    return {"id": str(customer.pk), "display_name": name or None, "status": customer.status}


def _line(line) -> dict:
    return {
        "id": str(line.pk),
        "position": line.position,
        "product_key": line.product_key or None,
        "variant_key": line.variant_key or None,
        "master_product_id": None
        if line.master_product_id is None
        else str(line.master_product_id),
        "is_custom": line.is_custom,
        "title": line.title,
        "title_en": line.title_en or None,
        "sku": line.sku or None,
        "description": line.description or None,
        "catalogue_unit_price": _money(line.catalogue_unit_price),
        "unit_price": _money(line.unit_price),
        "quantity": line.quantity,
        "discount_amount": _money(line.discount_amount),
        "line_total": _money(line.line_total),
        "price_overridden": line.catalogue_unit_price is None
        or line.unit_price != line.catalogue_unit_price,
    }


def _base(doc) -> dict:
    return {
        "id": str(doc.pk),
        "number": doc.number,
        "status": doc.status,
        "customer": _customer(doc.customer),
        "opportunity_id": None if doc.opportunity_id is None else str(doc.opportunity_id),
        "sales_channel": doc.sales_channel,
        "responsible": c.person(doc.responsible),
        "created_by": c.person(doc.created_by),
        "currency": doc.currency,
        "notes": doc.notes or None,
        "version": doc.version,
        "created_at": doc.created_at,
        "updated_at": doc.updated_at,
    }


def _totals(doc) -> dict:
    return {
        "subtotal": _money(doc.subtotal),
        "discount_total": _money(doc.discount_total),
        "delivery_charge": _money(doc.delivery_charge),
        "total": _money(doc.total),
    }


def _page(qs: QuerySet, page: int, page_size: int, payload) -> dict:
    page_size = max(1, min(page_size, MAX_PAGE))
    page = max(1, page)
    count = qs.count()
    items = qs[(page - 1) * page_size : page * page_size]
    return {
        "count": count,
        "page": page,
        "page_size": page_size,
        "items": [payload(item) for item in items],
    }


def _filter(
    qs,
    *,
    status=None,
    customer_id=None,
    responsible_id=None,
    mine=False,
    user=None,
    q=None,
    owner_field="responsible",
):
    if status:
        qs = qs.filter(status__in=status.split(",")) if "," in status else qs.filter(status=status)
    if customer_id:
        # Documents of a merged customer are read under the survivor (B042 §5).
        qs = qs.filter(customer_id__in=customer_group(customer_id))
    if responsible_id:
        qs = qs.filter(**{f"{owner_field}_id": responsible_id})
    if mine and user is not None:
        qs = qs.filter(**{owner_field: user})
    if q:
        qs = qs.filter(
            Q(number__icontains=q)
            | Q(customer__full_name__icontains=q)
            | Q(customer__organization_name__icontains=q)
        )
    return qs


# --- quotations -----------------------------------------------------------------------------------
def quotation_summary(qt: Quotation) -> dict:
    return {
        **_base(qt),
        **_totals(qt),
        "revision": qt.revision,
        "valid_until": qt.valid_until,
        "sent_at": qt.sent_at,
        "decided_at": qt.decided_at,
    }


def quotation_detail(qt: Quotation) -> dict:
    order = Order.objects.filter(quotation=qt).only("id", "number").first()
    revised_by = Quotation.objects.filter(revises=qt).only("id", "number").first()
    return {
        **quotation_summary(qt),
        "decision_reason": qt.decision_reason or None,
        "revises": None
        if qt.revises_id is None
        else {"id": str(qt.revises_id), "number": qt.revises.number},
        "revised_by": None
        if revised_by is None
        else {"id": str(revised_by.pk), "number": revised_by.number},
        "order": None if order is None else {"id": str(order.pk), "number": order.number},
        "lines": [_line(line) for line in qt.lines.all()],
        "allowed_transitions": list(v.QUOTATION_TRANSITIONS.get(qt.status, ())),
    }


def quotations(user, *, page=1, page_size=25, **filters) -> dict:
    qs = _scope(Quotation.objects.select_related("customer", "responsible", "created_by"), user)
    return _page(_filter(qs, user=user, **filters), page, page_size, quotation_summary)


def quotation(user, pk) -> Quotation:
    obj = (
        Quotation.objects.select_related("customer", "responsible", "created_by", "revises")
        .filter(pk=pk)
        .first()
    )
    return c.require_readable(obj, user)


# --- reservations ---------------------------------------------------------------------------------
def reservation_summary(rs: Reservation) -> dict:
    return {
        **_base(rs),
        "reserved_until": rs.reserved_until,
        "closed_at": rs.closed_at,
        "quotation_id": None if rs.quotation_id is None else str(rs.quotation_id),
    }


def reservation_detail(rs: Reservation) -> dict:
    order = Order.objects.filter(reservation=rs).only("id", "number").first()
    lines = [_line(line) for line in rs.lines.all()]
    return {
        **reservation_summary(rs),
        "close_reason": rs.close_reason or None,
        "order": None if order is None else {"id": str(order.pk), "number": order.number},
        "lines": lines,
        "estimated_total": _money(sum((line.line_total for line in rs.lines.all()), 0)),
        "allowed_transitions": list(v.RESERVATION_TRANSITIONS.get(rs.status, ())),
        "stock_reserved": False,  # BD-4: the website stock is never reserved
    }


def reservations(user, *, page=1, page_size=25, **filters) -> dict:
    qs = _scope(Reservation.objects.select_related("customer", "responsible", "created_by"), user)
    return _page(_filter(qs, user=user, **filters), page, page_size, reservation_summary)


def reservation(user, pk) -> Reservation:
    obj = (
        Reservation.objects.select_related("customer", "responsible", "created_by")
        .filter(pk=pk)
        .first()
    )
    return c.require_readable(obj, user)


# --- orders ---------------------------------------------------------------------------------------
def _balances(order: Order) -> dict:
    return {k: _money(val) for k, val in payments.balances(order).items()}


def order_summary(order: Order) -> dict:
    if hasattr(order, "paid_sum"):  # list queries annotate the sums (no query per order)
        paid, verified = order.paid_sum or 0, order.verified_sum or 0
    else:
        facts = payments.balances(order)
        paid, verified = facts["paid"], facts["verified"]
    due = 0 if order.status == v.O_CANCELLED else max(order.total - paid, 0)
    return {
        **_base(order),
        **_totals(order),
        "sale_key": order.sale_key,
        "paid": _money(paid),
        "verified": _money(verified),
        "balance_due": _money(due),
        "scheduled_delivery_date": order.scheduled_delivery_date,
        "delivered_at": order.delivered_at,
    }


def _payment(payment) -> dict:
    return {
        "id": str(payment.pk),
        "amount": _money(payment.amount),
        "currency": payment.currency,
        "method": payment.method,
        "received_at": payment.received_at,
        "reference": payment.reference or None,
        "note": payment.note or None,
        "state": payment.state,
        "recorded_by": c.person(payment.recorded_by),
        "recorded_at": payment.recorded_at,
        "verified_by": c.person(payment.verified_by),
        "verified_at": payment.verified_at,
        "verification_note": payment.verification_note or None,
        "voided_by": c.person(payment.voided_by),
        "voided_at": payment.voided_at,
        "void_reason": payment.void_reason or None,
        "replaces_id": None if payment.replaces_id is None else str(payment.replaces_id),
    }


def _refund(refund) -> dict:
    return {
        "id": str(refund.pk),
        "amount": _money(refund.amount),
        "currency": refund.currency,
        "method": refund.method,
        "reason": refund.reason,
        "status": refund.status,
        "reference": refund.reference or None,
        "requested_by": c.person(refund.requested_by),
        "requested_at": refund.requested_at,
        "initiated_by": c.person(refund.initiated_by),
        "initiated_at": refund.initiated_at,
        "completed_by": c.person(refund.completed_by),
        "completed_at": refund.completed_at,
        "cancelled_by": c.person(refund.cancelled_by),
        "cancelled_at": refund.cancelled_at,
        "cancel_reason": refund.cancel_reason or None,
        "allowed_transitions": list(v.REFUND_TRANSITIONS.get(refund.status, ())),
    }


def _event(event) -> dict:
    return {
        "id": event.pk,
        "kind": event.kind,
        "from_status": event.from_status or None,
        "to_status": event.to_status or None,
        "reason": event.reason or None,
        "actor": c.person(event.actor),
        "occurred_at": event.occurred_at,
    }


def order_detail(order: Order, user) -> dict:
    return {
        **order_summary(order),
        "quotation": None
        if order.quotation_id is None
        else {"id": str(order.quotation_id), "number": order.quotation.number},
        "reservation": None
        if order.reservation_id is None
        else {"id": str(order.reservation_id), "number": order.reservation.number},
        "delivery_address": order.delivery_address or None,
        "completed_at": order.completed_at,
        "cancelled_at": order.cancelled_at,
        "cancel_reason": order.cancel_reason or None,
        "lines": [_line(line) for line in order.lines.all()],
        "financial": _balances(order),
        "payments": [
            _payment(x)
            for x in order.payments.select_related(
                "recorded_by", "verified_by", "voided_by"
            ).order_by("received_at", "id")
        ],
        "refunds": [
            _refund(x)
            for x in order.refunds.select_related(
                "requested_by", "initiated_by", "completed_by", "cancelled_by"
            )
        ],
        "events": [_event(x) for x in order.events.select_related("actor")],
        "cases": [
            {"id": str(x.pk), "number": x.number, "status": x.status, "subject": x.subject}
            for x in order.cases.all()
        ],
        "allowed_transitions": [
            s
            for s in v.ORDER_TRANSITIONS.get(order.status, ())
            if s != v.O_CANCELLED or user.has_perm(p.CANCEL_ORDERS)
        ],
        "editable": order.status in v.ORDER_EDITABLE,
        "actions": {
            "record_payment": user.has_perm(p.RECORD_PAYMENTS) and order.status != v.O_CANCELLED,
            "verify_payments": user.has_perm(p.VERIFY_PAYMENTS),
            "request_refund": user.has_perm(p.RECORD_PAYMENTS),
            "manage_refunds": user.has_perm(p.MANAGE_REFUNDS),
            "reassign": user.has_perm(p.SUPERVISE_WORK),
        },
    }


def orders(user, *, page=1, page_size=25, awaiting_fulfilment=False, **filters) -> dict:
    active = Q(payments__voided_at__isnull=True)
    qs = _scope(
        Order.objects.select_related("customer", "responsible", "created_by").annotate(
            paid_sum=Sum("payments__amount", filter=active),
            verified_sum=Sum(
                "payments__amount", filter=active & Q(payments__verified_at__isnull=False)
            ),
        ),
        user,
    )
    if awaiting_fulfilment:
        qs = qs.filter(status__in=v.ORDER_AWAITING_FULFILMENT)
    return _page(_filter(qs, user=user, **filters), page, page_size, order_summary)


def order(user, pk) -> Order:
    obj = (
        Order.objects.select_related(
            "customer", "responsible", "created_by", "quotation", "reservation"
        )
        .filter(pk=pk)
        .first()
    )
    return c.require_readable(obj, user)


def order_by_sale_key(user, sale_key: str) -> Order:
    if not sale_key.startswith(v.SALE_KEY_PREFIX):
        raise NotFound()
    return order(user, sale_key.removeprefix(v.SALE_KEY_PREFIX))


# --- cases ----------------------------------------------------------------------------------------
def case_summary(case: ServiceCase) -> dict:
    return {
        "id": str(case.pk),
        "number": case.number,
        "customer": _customer(case.customer),
        "order_id": None if case.order_id is None else str(case.order_id),
        "sale_key": case.sale_key or None,
        "category": case.category,
        "priority": case.priority,
        "status": case.status,
        "subject": case.subject,
        "owner": c.person(case.owner),
        "created_by": c.person(case.created_by),
        "due_at": case.due_at,
        "resolved_at": case.resolved_at,
        "closed_at": case.closed_at,
        "version": case.version,
        "created_at": case.created_at,
        "updated_at": case.updated_at,
    }


def case_detail(case: ServiceCase) -> dict:
    return {
        **case_summary(case),
        "description": case.description or None,
        "resolution": case.resolution or None,
        "allowed_transitions": list(v.CASE_TRANSITIONS.get(case.status, ())),
        "activities": [
            {
                "id": a.pk,
                "kind": a.kind,
                "body": a.body or None,
                "from_value": a.from_value or None,
                "to_value": a.to_value or None,
                "actor": c.person(a.actor),
                "occurred_at": a.occurred_at,
            }
            for a in case.activities.select_related("actor")
        ],
    }


def cases(user, *, page=1, page_size=25, priority=None, overdue=False, **filters) -> dict:
    from django.utils import timezone

    qs = _scope(
        ServiceCase.objects.select_related("customer", "owner", "created_by"),
        user,
        owner_field="owner",
    )
    if priority:
        qs = qs.filter(priority=priority)
    if overdue:
        qs = qs.filter(status__in=v.CASE_UNRESOLVED, due_at__lt=timezone.now())
    return _page(
        _filter(qs, user=user, owner_field="owner", **filters), page, page_size, case_summary
    )


def case(user, pk) -> ServiceCase:
    obj = (
        ServiceCase.objects.select_related("customer", "owner", "created_by").filter(pk=pk).first()
    )
    return c.require_readable(obj, user, owner_field="owner_id")


# --- Customer 360 ---------------------------------------------------------------------------------
def customer_documents(user, customer_id) -> dict:
    """One customer's native quotations, reservations, orders and cases visible to the user
    (with those of customers merged into it, B042 §5)."""
    group = customer_group(customer_id)

    def scoped(model, owner="responsible"):
        qs = model.objects.filter(customer_id__in=group).select_related(
            "customer", owner, "created_by"
        )
        return _scope(qs, user, owner_field=owner)[:50]

    return {
        "quotations": [quotation_summary(x) for x in scoped(Quotation)],
        "reservations": [reservation_summary(x) for x in scoped(Reservation)],
        "orders": [order_summary(x) for x in scoped(Order)],
        "cases": [case_summary(x) for x in scoped(ServiceCase, "owner")],
    }
