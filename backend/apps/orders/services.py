"""Quotations, reservations and native orders (B041 §6–§8 / T029). Use cases only: validation,
transactions, locking, audit. Views call these; nothing here returns HTTP objects (T003).

Common rules:
- Duplicate submissions: every create carries a request key; one record per (employee, key) is
  enforced by a unique constraint, and a repeated key returns the first record (`created` False).
- Concurrent updates: every update locks the row and requires the version the screen loaded.
- A document is visible to its responsible employee and its creator, and to holders of
  `orders.view_orders` or `orders.supervise_work`; others get "not found".
- Lines keep catalogue snapshots (apps.orders.pricing). Conversions copy the snapshots: an order
  made from a quotation or reservation keeps the agreed prices, never the current catalogue.
- Conversion is exactly once: Order.quotation and Order.reservation are unique.
- An order is never a payment and never a website order: nothing is written to a website.
- Every create, change and transition is audited; order transitions are also kept in OrderEvent.
"""

from __future__ import annotations

from datetime import datetime

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.errors import Conflict, DomainError, Forbidden, NotFound
from apps.core.request_context import RequestContext
from apps.leads import services as leads
from apps.leads import vocabulary as lv
from apps.leads.models import Opportunity
from apps.orders import common as c
from apps.orders import permissions as p
from apps.orders import pricing
from apps.orders import vocabulary as v
from apps.orders.models import (
    Order,
    OrderEvent,
    OrderLine,
    Quotation,
    QuotationLine,
    Reservation,
    ReservationLine,
)


class DocumentConverted(Conflict):
    code = "already_converted"
    default_message = "This document was already converted into an order."


class QuotationExpired(Conflict):
    code = "quotation_expired"
    default_message = "This quotation is past its validity date."


class TotalBelowCollected(Conflict):
    code = "total_below_collected"
    default_message = "The new total is lower than the money already recorded for this order."


# --- shared ---------------------------------------------------------------------------------------
def _existing(model, actor, request_key, *, field: str = "created_by_id"):
    return model.objects.filter(**{field: actor.pk, "request_key": request_key}).first()


def _opportunity(opportunity_id, customer) -> Opportunity | None:
    if opportunity_id in (None, ""):
        return None
    opportunity = Opportunity.objects.filter(pk=opportunity_id).first()
    if opportunity is None or opportunity.customer_id != customer.pk:
        raise DomainError(code="invalid_value", fields={"opportunity_id": ["not_this_customer"]})
    if opportunity.status != lv.OPEN:
        raise DomainError(code="invalid_value", fields={"opportunity_id": ["opportunity_not_open"]})
    return opportunity


def _write_lines(model, parent_field: str, parent, lines: list[dict]) -> None:
    model.objects.filter(**{parent_field: parent}).delete()  # editable documents only (trigger)
    model.objects.bulk_create([model(**{parent_field: parent}, **line) for line in lines])


def _apply_totals(document, priced: pricing.PricedLines) -> None:
    document.subtotal = priced.subtotal
    document.discount_total = priced.discount_total
    document.delivery_charge = priced.delivery_charge
    document.total = priced.total


def _money_meta(document) -> dict:
    return {
        "number": document.number,
        "subtotal": str(document.subtotal),
        "discount_total": str(document.discount_total),
        "delivery_charge": str(document.delivery_charge),
        "total": str(document.total),
    }


def _locked(model, pk, actor):
    obj = model.objects.select_for_update().filter(pk=pk).first()
    return c.require_readable(obj, actor)


def _common_fields(actor, data: dict) -> dict:
    customer = c.active_customer(data.get("customer_id"))
    return {
        "customer": customer,
        "opportunity": _opportunity(data.get("opportunity_id"), customer),
        "sales_channel": c.choice(
            data.get("sales_channel"), field="sales_channel", allowed=v.SALES_CHANNELS
        ),
        "responsible": c.responsible_for(actor, data.get("responsible_id")),
        "notes": c.text(data.get("notes"), field="notes", maximum=v.TEXT_MAX),
    }


def _created(model, actor, data, build):
    """Idempotent create: the first record for (actor, request key) wins."""
    request_key = data["request_key"]
    existing = _existing(model, actor, request_key)
    if existing is not None:
        if str(existing.customer_id) != str(data.get("customer_id")):
            raise c.IdempotencyConflict()
        return existing, False
    try:
        with transaction.atomic():
            return build(), True
    except IntegrityError:
        existing = _existing(model, actor, request_key)
        if existing is None:
            raise
        return existing, False


# --- quotations -----------------------------------------------------------------------------------
def create_quotation(actor, data: dict, *, context: RequestContext | None = None):
    def build():
        fields = _common_fields(actor, data)
        priced = pricing.price_lines(
            data.get("lines") or [],
            user=actor,
            document_discount=data.get("discount_amount"),
            delivery_charge=data.get("delivery_charge"),
        )
        valid_until = c.future_date(
            data.get("valid_until"), field="valid_until", maximum=v.QUOTATION_MAX_VALIDITY
        )
        quotation = Quotation(
            number=c.next_number("orders_quotation_number", "QT"),
            created_by=actor,
            request_key=data["request_key"],
            valid_until=valid_until,
            **fields,
        )
        _apply_totals(quotation, priced)
        quotation.save()
        _write_lines(QuotationLine, "quotation", quotation, priced.lines)
        if quotation.opportunity_id:
            leads.advance_stage(quotation.opportunity_id, lv.STAGE_PROPOSAL)
        audit.record(
            "orders.quotation_created",
            actor=actor,
            target=quotation,
            context=context,
            metadata={
                **_money_meta(quotation),
                "price_overridden": priced.price_overridden,
                "discounted": priced.discounted,
            },
        )
        return quotation

    return _created(Quotation, actor, data, build)


def update_quotation(actor, quotation_id, data: dict, *, context=None) -> Quotation:
    """Replace the lines and terms of a draft quotation (a sent quotation is revised instead)."""
    with transaction.atomic():
        quotation = _locked(Quotation, quotation_id, actor)
        c.check_version(quotation, data.get("expected_version"))
        if quotation.status not in v.QUOTATION_EDITABLE:
            raise c.InvalidTransition(fields={"status": [quotation.status]})
        priced = pricing.price_lines(
            data.get("lines") or [],
            user=actor,
            document_discount=data.get("discount_amount"),
            delivery_charge=data.get("delivery_charge"),
        )
        before = _money_meta(quotation)
        _apply_totals(quotation, priced)
        if "valid_until" in data:
            quotation.valid_until = c.future_date(
                data.get("valid_until"), field="valid_until", maximum=v.QUOTATION_MAX_VALIDITY
            )
        if "notes" in data:
            quotation.notes = c.text(data.get("notes"), field="notes", maximum=v.TEXT_MAX)
        if "sales_channel" in data:
            quotation.sales_channel = c.choice(
                data["sales_channel"], field="sales_channel", allowed=v.SALES_CHANNELS
            )
        c.bump(quotation)
        quotation.save()
        _write_lines(QuotationLine, "quotation", quotation, priced.lines)
        audit.record(
            "orders.quotation_updated",
            actor=actor,
            target=quotation,
            context=context,
            metadata={"before": before, "after": _money_meta(quotation)},
        )
    return quotation


def _expire_if_due(quotation: Quotation) -> bool:
    if (
        quotation.status == v.Q_SENT
        and quotation.valid_until is not None
        and quotation.valid_until < timezone.localdate()
    ):
        quotation.status = v.Q_EXPIRED
        quotation.decided_at = timezone.now()
        c.bump(quotation)
        quotation.save()
        return True
    return False


def transition_quotation(
    actor, quotation_id, *, status: str, expected_version, reason: str = "", context=None
) -> Quotation:
    """send (draft→sent), accept, reject (with reason), cancel (with reason)."""
    allowed = (v.Q_SENT, v.Q_ACCEPTED, v.Q_REJECTED, v.Q_CANCELLED)
    c.choice(status, field="status", allowed=allowed)
    reason = c.text(
        reason,
        field="reason",
        maximum=v.SHORT_TEXT_MAX,
        required=status in (v.Q_REJECTED, v.Q_CANCELLED),
    )
    expired = False
    with transaction.atomic():
        quotation = _locked(Quotation, quotation_id, actor)
        c.check_version(quotation, expected_version)
        if status == v.Q_ACCEPTED and _expire_if_due(quotation):
            expired = True
        else:
            c.check_transition(v.QUOTATION_TRANSITIONS, quotation.status, status)
            previous = quotation.status
            now = timezone.now()
            quotation.status = status
            if status == v.Q_SENT:
                quotation.sent_at = now
                if quotation.valid_until is None:
                    quotation.valid_until = timezone.localdate() + v.QUOTATION_DEFAULT_VALIDITY
            else:
                quotation.decided_at = now
                quotation.decision_reason = reason
            c.bump(quotation)
            quotation.save()
            audit.record(
                f"orders.quotation_{status}",
                actor=actor,
                target=quotation,
                context=context,
                metadata={"number": quotation.number, "from": previous, "reason": reason},
            )
    if expired:
        audit.record(
            "orders.quotation_expired",
            actor=actor,
            target=quotation,
            context=context,
            metadata={"number": quotation.number},
        )
        raise QuotationExpired()
    return quotation


def revise_quotation(actor, quotation_id, data: dict, *, context=None):
    """Create the next revision (a draft copying the lines unless new lines are given); the
    previous revision becomes `superseded`. Idempotent on the request key."""
    request_key = data["request_key"]
    existing = _existing(Quotation, actor, request_key)
    if existing is not None:
        if str(existing.revises_id) != str(quotation_id):
            raise c.IdempotencyConflict()
        return existing, False
    with transaction.atomic():
        source = _locked(Quotation, quotation_id, actor)
        c.check_version(source, data.get("expected_version"))
        if Quotation.objects.filter(revises=source).exists():
            raise c.InvalidTransition(fields={"status": ["already_revised"]})
        c.check_transition(v.QUOTATION_TRANSITIONS, source.status, v.Q_SUPERSEDED)
        if data.get("lines"):
            priced = pricing.price_lines(
                data["lines"],
                user=actor,
                document_discount=data.get("discount_amount"),
                delivery_charge=data.get("delivery_charge"),
            )
            lines, totals = priced.lines, priced
        else:
            lines = pricing.copy_lines(source.lines.all())
            totals = source
        root = source.number.split("-R")[0]
        revision = Quotation(
            number=f"{root}-R{source.revision + 1}",
            customer_id=source.customer_id,
            opportunity_id=source.opportunity_id
            if source.opportunity_id
            and Opportunity.objects.filter(pk=source.opportunity_id, status=lv.OPEN).exists()
            else None,
            sales_channel=source.sales_channel,
            responsible_id=source.responsible_id,
            currency=source.currency,
            notes=source.notes,
            created_by=actor,
            request_key=request_key,
            revision=source.revision + 1,
            revises=source,
            subtotal=totals.subtotal,
            discount_total=totals.discount_total,
            delivery_charge=totals.delivery_charge,
            total=totals.total,
        )
        revision.save()
        _write_lines(QuotationLine, "quotation", revision, lines)
        previous = source.status
        source.status = v.Q_SUPERSEDED
        source.decided_at = source.decided_at or timezone.now()
        c.bump(source)
        source.save()
        audit.record(
            "orders.quotation_revised",
            actor=actor,
            target=revision,
            context=context,
            metadata={
                "number": revision.number,
                "revises": source.number,
                "previous_status": previous,
            },
        )
    return revision, True


# --- orders ---------------------------------------------------------------------------------------
def _event(order, actor, kind, *, from_status="", to_status="", reason="", metadata=None):
    OrderEvent.objects.create(
        order=order,
        kind=kind,
        from_status=from_status,
        to_status=to_status,
        reason=reason,
        metadata=metadata or {},
        actor=actor,
    )


def _after_commit_lifecycle(customer_id) -> None:
    from apps.business import lifecycle

    transaction.on_commit(lambda: lifecycle.qualify_safely(customer_ids=[customer_id]))


def _order_from(
    actor,
    *,
    data,
    customer,
    opportunity,
    sales_channel,
    responsible,
    notes,
    lines,
    totals,
    quotation=None,
    reservation=None,
    context=None,
) -> Order:
    order = Order(
        number=c.next_number("orders_order_number", "SO"),
        customer=customer,
        opportunity=opportunity,
        sales_channel=sales_channel,
        responsible=responsible,
        notes=notes,
        created_by=actor,
        request_key=data["request_key"],
        quotation=quotation,
        reservation=reservation,
        delivery_address=c.text(
            data.get("delivery_address"), field="delivery_address", maximum=v.SHORT_TEXT_MAX
        ),
        scheduled_delivery_date=c.future_date(
            data.get("scheduled_delivery_date"),
            field="scheduled_delivery_date",
            maximum=v.QUOTATION_MAX_VALIDITY,
        ),
        subtotal=totals.subtotal,
        discount_total=totals.discount_total,
        delivery_charge=totals.delivery_charge,
        total=totals.total,
    )
    order.save()
    _write_lines(OrderLine, "order", order, lines)
    _event(
        order,
        actor,
        "created",
        to_status=order.status,
        metadata={
            "quotation": quotation.number if quotation else None,
            "reservation": reservation.number if reservation else None,
        },
    )
    opportunity_id = opportunity.pk if opportunity else None
    if opportunity_id is None and quotation is not None:
        opportunity_id = quotation.opportunity_id
    if opportunity_id is None and reservation is not None:
        opportunity_id = reservation.opportunity_id
    if opportunity_id is not None:
        leads.mark_won(opportunity_id, sale_key=order.sale_key, actor=actor, context=context)
    audit.record(
        "orders.order_created",
        actor=actor,
        target=order,
        context=context,
        metadata={
            **_money_meta(order),
            "sales_channel": order.sales_channel,
            "responsible_id": str(order.responsible_id),
            "quotation": quotation.number if quotation else None,
            "reservation": reservation.number if reservation else None,
        },
    )
    return order


def create_order(actor, data: dict, *, context: RequestContext | None = None):
    def build():
        fields = _common_fields(actor, data)
        priced = pricing.price_lines(
            data.get("lines") or [],
            user=actor,
            document_discount=data.get("discount_amount"),
            delivery_charge=data.get("delivery_charge"),
        )
        return _order_from(
            actor, data=data, lines=priced.lines, totals=priced, context=context, **fields
        )

    return _created(Order, actor, data, build)


def _active_collected(order) -> tuple:
    from django.db.models import Sum

    paid = order.payments.filter(voided_at__isnull=True).aggregate(s=Sum("amount"))["s"] or 0
    refunded = order.refunds.filter(status=v.REFUND_COMPLETED).aggregate(s=Sum("amount"))["s"] or 0
    return paid, refunded


def update_order(actor, order_id, data: dict, *, context=None) -> Order:
    """Change lines, prices and delivery details of an order before preparation starts."""
    with transaction.atomic():
        order = _locked(Order, order_id, actor)
        c.check_version(order, data.get("expected_version"))
        if order.status not in v.ORDER_EDITABLE:
            raise c.InvalidTransition(fields={"status": [order.status]})
        before = {
            **_money_meta(order),
            "lines": [
                {
                    "title": line.title,
                    "quantity": line.quantity,
                    "unit_price": str(line.unit_price),
                    "line_total": str(line.line_total),
                }
                for line in order.lines.all()
            ],
        }
        if "lines" in data:
            priced = pricing.price_lines(
                data.get("lines") or [],
                user=actor,
                document_discount=data.get("discount_amount"),
                delivery_charge=data.get("delivery_charge"),
            )
            paid, refunded = _active_collected(order)
            if priced.total < paid - refunded:
                raise TotalBelowCollected()
            _apply_totals(order, priced)
            _write_lines(OrderLine, "order", order, priced.lines)
        if "delivery_address" in data:
            order.delivery_address = c.text(
                data["delivery_address"], field="delivery_address", maximum=v.SHORT_TEXT_MAX
            )
        if "scheduled_delivery_date" in data:
            order.scheduled_delivery_date = c.future_date(
                data["scheduled_delivery_date"],
                field="scheduled_delivery_date",
                maximum=v.QUOTATION_MAX_VALIDITY,
            )
        if "notes" in data:
            order.notes = c.text(data["notes"], field="notes", maximum=v.TEXT_MAX)
        if "sales_channel" in data:
            order.sales_channel = c.choice(
                data["sales_channel"], field="sales_channel", allowed=v.SALES_CHANNELS
            )
        c.bump(order)
        order.save()
        _event(order, actor, "edited", metadata={"before": before, "after": _money_meta(order)})
        audit.record(
            "orders.order_updated",
            actor=actor,
            target=order,
            context=context,
            metadata={"before": before, "after": _money_meta(order)},
        )
    return order


def change_order_status(
    actor, order_id, *, status: str, expected_version, reason: str = "", context=None
) -> Order:
    c.choice(status, field="status", allowed=v.ORDER_STATUSES)
    if status == v.O_CANCELLED and not actor.has_perm(p.CANCEL_ORDERS):
        raise Forbidden(code="cancel_not_allowed")
    reason = c.text(
        reason, field="reason", maximum=v.SHORT_TEXT_MAX, required=status in v.REASON_REQUIRED
    )
    with transaction.atomic():
        order = _locked(Order, order_id, actor)
        c.check_version(order, expected_version)
        c.check_transition(v.ORDER_TRANSITIONS, order.status, status)
        previous = order.status
        now = timezone.now()
        order.status = status
        if status == v.O_DELIVERED:
            order.delivered_at = now
        elif status == v.O_COMPLETED:
            order.completed_at = now
        elif status == v.O_CANCELLED:
            order.cancelled_at = now
            order.cancel_reason = reason
        c.bump(order)
        order.save()
        _event(order, actor, "status", from_status=previous, to_status=status, reason=reason)
        paid, refunded = _active_collected(order)
        audit.record(
            "orders.order_cancelled" if status == v.O_CANCELLED else "orders.order_status_changed",
            actor=actor,
            target=order,
            context=context,
            metadata={
                "number": order.number,
                "from": previous,
                "to": status,
                "reason": reason,
                "refund_due": str(max(paid - refunded, 0)) if status == v.O_CANCELLED else None,
            },
        )
        if status in (v.O_DELIVERED, v.O_COMPLETED, v.O_CANCELLED):
            _after_commit_lifecycle(order.customer_id)
    return order


def reassign(actor, model, pk, *, responsible_id, expected_version, reason: str = "", context=None):
    """Move a quotation, reservation or order to another responsible employee (supervisors)."""
    if not actor.has_perm(p.SUPERVISE_WORK):
        raise Forbidden(code="assignment_not_allowed")
    reason = c.text(reason, field="reason", maximum=v.SHORT_TEXT_MAX)
    target = c.eligible_user(responsible_id, p.MANAGE_ORDERS)
    with transaction.atomic():
        obj = model.objects.select_for_update().filter(pk=pk).first()
        if obj is None:
            raise NotFound()
        c.check_version(obj, expected_version)
        previous = obj.responsible_id
        if str(previous) == str(target.pk):
            return obj
        obj.responsible = target
        c.bump(obj)
        obj.save()
        if isinstance(obj, Order):
            _event(
                obj,
                actor,
                "reassigned",
                reason=reason,
                metadata={"from": str(previous), "to": str(target.pk)},
            )
        audit.record(
            f"orders.{model._meta.model_name}_reassigned",
            actor=actor,
            target=obj,
            context=context,
            metadata={
                "number": obj.number,
                "from": str(previous),
                "to": str(target.pk),
                "reason": reason,
            },
        )
    return obj


def convert_quotation(actor, quotation_id, data: dict, *, context=None):
    """Accepted quotation → one order (snapshots copied; quotation becomes `converted`)."""
    request_key = data["request_key"]
    existing = _existing(Order, actor, request_key)
    if existing is not None:
        if str(existing.quotation_id) != str(quotation_id):
            raise c.IdempotencyConflict()
        return existing, False
    with transaction.atomic():
        quotation = _locked(Quotation, quotation_id, actor)
        if Order.objects.filter(quotation=quotation).exists():
            raise DocumentConverted()
        c.check_version(quotation, data.get("expected_version"))
        c.check_transition(v.QUOTATION_TRANSITIONS, quotation.status, v.Q_CONVERTED)
        customer = c.active_customer(quotation.customer_id)
        order = _order_from(
            actor,
            data=data,
            customer=customer,
            opportunity=None,
            sales_channel=quotation.sales_channel,
            responsible=quotation.responsible,
            notes=quotation.notes,
            lines=pricing.copy_lines(quotation.lines.all()),
            totals=quotation,
            quotation=quotation,
            context=context,
        )
        quotation.status = v.Q_CONVERTED
        c.bump(quotation)
        quotation.save()
        audit.record(
            "orders.quotation_converted",
            actor=actor,
            target=quotation,
            context=context,
            metadata={"number": quotation.number, "order": order.number},
        )
    return order, True


# --- reservations ---------------------------------------------------------------------------------
def _reserved_until(value: datetime | None, *, required: bool):
    if value is None:
        if required:
            raise DomainError(code="invalid_value", fields={"reserved_until": ["required"]})
        return None
    now = timezone.now()
    if value <= now:
        raise DomainError(code="invalid_value", fields={"reserved_until": ["in_past"]})
    if value > now + v.RESERVATION_MAX_HOLD:
        raise DomainError(code="invalid_value", fields={"reserved_until": ["too_far"]})
    return value


def create_reservation(actor, data: dict, *, context=None):
    def build():
        fields = _common_fields(actor, data)
        status = c.choice(
            data.get("status") or v.R_REQUESTED,
            field="status",
            allowed=(v.R_INQUIRY, v.R_REQUESTED, v.R_CONFIRMED),
        )
        priced = pricing.price_lines(data.get("lines") or [], user=actor)
        quotation = None
        if data.get("quotation_id"):
            quotation = Quotation.objects.filter(
                pk=data["quotation_id"], customer=fields["customer"]
            ).first()
            if quotation is None:
                raise DomainError(
                    code="invalid_value", fields={"quotation_id": ["not_this_customer"]}
                )
        reservation = Reservation(
            number=c.next_number("orders_reservation_number", "RS"),
            created_by=actor,
            request_key=data["request_key"],
            status=status,
            quotation=quotation,
            reserved_until=_reserved_until(
                data.get("reserved_until"), required=status == v.R_CONFIRMED
            ),
            **fields,
        )
        reservation.save()
        _write_lines(ReservationLine, "reservation", reservation, priced.lines)
        audit.record(
            "orders.reservation_created",
            actor=actor,
            target=reservation,
            context=context,
            metadata={"number": reservation.number, "status": status},
        )
        return reservation

    return _created(Reservation, actor, data, build)


def transition_reservation(
    actor,
    reservation_id,
    *,
    status: str,
    expected_version,
    reason: str = "",
    reserved_until=None,
    context=None,
) -> Reservation:
    c.choice(
        status, field="status", allowed=(v.R_REQUESTED, v.R_CONFIRMED, v.R_EXPIRED, v.R_CANCELLED)
    )
    reason = c.text(
        reason, field="reason", maximum=v.SHORT_TEXT_MAX, required=status == v.R_CANCELLED
    )
    with transaction.atomic():
        reservation = _locked(Reservation, reservation_id, actor)
        c.check_version(reservation, expected_version)
        c.check_transition(v.RESERVATION_TRANSITIONS, reservation.status, status)
        previous = reservation.status
        if status == v.R_CONFIRMED:
            reservation.reserved_until = _reserved_until(
                reserved_until or reservation.reserved_until, required=True
            )
        if status not in v.RESERVATION_OPEN:
            reservation.closed_at = timezone.now()
            reservation.close_reason = reason
        reservation.status = status
        c.bump(reservation)
        reservation.save()
        audit.record(
            f"orders.reservation_{status}",
            actor=actor,
            target=reservation,
            context=context,
            metadata={"number": reservation.number, "from": previous, "reason": reason},
        )
    return reservation


def convert_reservation(actor, reservation_id, data: dict, *, context=None):
    request_key = data["request_key"]
    existing = _existing(Order, actor, request_key)
    if existing is not None:
        if str(existing.reservation_id) != str(reservation_id):
            raise c.IdempotencyConflict()
        return existing, False
    with transaction.atomic():
        reservation = _locked(Reservation, reservation_id, actor)
        if Order.objects.filter(reservation=reservation).exists():
            raise DocumentConverted()
        c.check_version(reservation, data.get("expected_version"))
        c.check_transition(v.RESERVATION_TRANSITIONS, reservation.status, v.R_CONVERTED)
        lines = pricing.copy_lines(reservation.lines.all())
        subtotal = sum((line["unit_price"] * line["quantity"] for line in lines), 0)
        discounts = sum((line["discount_amount"] for line in lines), 0)

        class _Totals:  # reservations carry line prices only (no document discount or delivery)
            pass

        totals = _Totals()
        totals.subtotal, totals.discount_total = subtotal, discounts
        totals.delivery_charge, totals.total = 0, subtotal - discounts
        order = _order_from(
            actor,
            data=data,
            customer=c.active_customer(reservation.customer_id),
            opportunity=None,
            sales_channel=reservation.sales_channel,
            responsible=reservation.responsible,
            notes=reservation.notes,
            lines=lines,
            totals=totals,
            reservation=reservation,
            context=context,
        )
        reservation.status = v.R_CONVERTED
        reservation.closed_at = timezone.now()
        c.bump(reservation)
        reservation.save()
        audit.record(
            "orders.reservation_converted",
            actor=actor,
            target=reservation,
            context=context,
            metadata={"number": reservation.number, "order": order.number},
        )
    return order, True


# --- scheduled expiry -----------------------------------------------------------------------------
def expire_due(*, actor=None) -> dict:
    """Expire sent quotations past their validity date and reservations past their end time.
    Idempotent; run daily by Celery Beat (task `orders.expire_due`), by `manage.py orders_expire`
    and from the Sales operations screen."""
    today = timezone.localdate()
    now = timezone.now()
    counts = {"quotations": 0, "reservations": 0}
    with transaction.atomic():
        for quotation in Quotation.objects.select_for_update().filter(
            status=v.Q_SENT, valid_until__lt=today
        ):
            if _expire_if_due(quotation):
                counts["quotations"] += 1
                audit.record(
                    "orders.quotation_expired",
                    actor=actor,
                    target=quotation,
                    system=actor is None,
                    metadata={"number": quotation.number},
                )
        for reservation in Reservation.objects.select_for_update().filter(
            status__in=(v.R_REQUESTED, v.R_CONFIRMED), reserved_until__lt=now
        ):
            reservation.status = v.R_EXPIRED
            reservation.closed_at = now
            c.bump(reservation)
            reservation.save()
            counts["reservations"] += 1
            audit.record(
                "orders.reservation_expired",
                actor=actor,
                target=reservation,
                system=actor is None,
                metadata={"number": reservation.number},
            )
    return counts
