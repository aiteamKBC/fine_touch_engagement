"""Work handover between employees (B041 §11; BD-11 default): absence, departure, suspension.

A supervisor (`orders.supervise_work`) sees an employee's open work and moves it, all at once or
by kind, to another active employee. Moved: open opportunities with their follow-ups (one open
follow-up per employee and customer is kept: conflicting ones stay and are reported), open
quotations, open reservations, orders awaiting fulfilment, unresolved cases. One transaction:
either everything selected moves or nothing does. Audited with counts per kind; each moved
order also records a `reassigned` event. Suspension itself is unchanged (accounts module): the
screen offers this transfer before or after suspending an employee.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.errors import DomainError, Forbidden
from apps.leads import services as leads
from apps.leads import vocabulary as lv
from apps.leads.models import Opportunity
from apps.orders import common as c
from apps.orders import permissions as p
from apps.orders import vocabulary as v
from apps.orders.models import Order, OrderEvent, Quotation, Reservation, ServiceCase

# "conversations" (omnichannel, B045): moved by apps.messaging.services.transfer_open_conversations
# once migration messaging.0001 is applied; skipped before that.
KINDS = ("opportunities", "quotations", "reservations", "orders", "cases", "conversations")


def _messaging_available() -> bool:
    from apps.messaging import selectors as messaging

    return messaging.available()


def open_work(user_id) -> dict:
    """Counts of an employee's open work (for the handover screen and suspension)."""
    now = timezone.now()
    conversations = 0
    if _messaging_available():
        from apps.messaging import selectors as messaging

        conversations = messaging.open_count_of(user_id)
    follow_ups = Opportunity.objects.filter(
        owner_id=user_id,
        status=lv.OPEN,
        follow_up_due_at__isnull=False,
        follow_up_done_at__isnull=True,
    )
    return {
        "opportunities": Opportunity.objects.filter(owner_id=user_id, status=lv.OPEN).count(),
        "follow_ups": follow_ups.count(),
        "overdue_follow_ups": follow_ups.filter(follow_up_due_at__lt=now).count(),
        "quotations": Quotation.objects.filter(
            responsible_id=user_id, status__in=v.QUOTATION_OPEN
        ).count(),
        "reservations": Reservation.objects.filter(
            responsible_id=user_id, status__in=v.RESERVATION_OPEN
        ).count(),
        "orders": Order.objects.filter(
            responsible_id=user_id, status__in=v.ORDER_AWAITING_FULFILMENT
        ).count(),
        "cases": ServiceCase.objects.filter(owner_id=user_id, status__in=v.CASE_UNRESOLVED).count(),
        "overdue_cases": ServiceCase.objects.filter(
            owner_id=user_id, status__in=v.CASE_UNRESOLVED, due_at__lt=now
        ).count(),
        "conversations": conversations,
    }


def transfer(actor, *, from_user_id, to_user_id, kinds, reason: str, context=None) -> dict:
    if not actor.has_perm(p.SUPERVISE_WORK):
        raise Forbidden(code="assignment_not_allowed")
    if str(from_user_id) == str(to_user_id):
        raise DomainError(code="invalid_value", fields={"to_user_id": ["same_employee"]})
    kinds = list(dict.fromkeys(kinds or KINDS))
    for kind in kinds:
        c.choice(kind, field="kinds", allowed=KINDS)
    reason = c.text(reason, field="reason", maximum=v.SHORT_TEXT_MAX, required=True)
    target = (
        c.eligible_user(to_user_id, p.MANAGE_ORDERS, "to_user_id")
        if any(k in kinds for k in ("quotations", "reservations", "orders"))
        else None
    )
    if "cases" in kinds:
        target = c.eligible_user(to_user_id, p.MANAGE_CASES, "to_user_id")
    result: dict = {}
    now = timezone.now()
    with transaction.atomic():
        if "opportunities" in kinds:
            moved = leads.transfer_open_opportunities(
                actor,
                from_user_id=from_user_id,
                to_user_id=to_user_id,
                reason=reason,
                context=context,
            )
            result["opportunities"] = {"moved": len(moved["moved"]), "skipped": moved["skipped"]}
        for kind, model, field, statuses in (
            ("quotations", Quotation, "responsible_id", v.QUOTATION_OPEN),
            ("reservations", Reservation, "responsible_id", v.RESERVATION_OPEN),
            ("orders", Order, "responsible_id", v.ORDER_AWAITING_FULFILMENT),
            ("cases", ServiceCase, "owner_id", v.CASE_UNRESOLVED),
        ):
            if kind not in kinds:
                continue
            rows = list(
                model.objects.select_for_update().filter(
                    **{field: from_user_id, "status__in": statuses}
                )
            )
            for row in rows:
                setattr(row, field, target.pk)
                row.version += 1
                row.updated_at = now
                row.save(update_fields=[field.removesuffix("_id"), "version", "updated_at"])
                if model is Order:
                    OrderEvent.objects.create(
                        order=row,
                        kind="reassigned",
                        reason=reason,
                        actor=actor,
                        metadata={
                            "from": str(from_user_id),
                            "to": str(to_user_id),
                            "transfer": True,
                        },
                    )
            result[kind] = {"moved": len(rows), "skipped": []}
        if "conversations" in kinds and _messaging_available():
            from apps.messaging import services as messaging

            result["conversations"] = messaging.transfer_open_conversations(
                actor,
                from_user_id=from_user_id,
                to_user_id=to_user_id,
                reason=reason,
                context=context,
            )
        audit.record(
            "orders.work_transferred",
            actor=actor,
            target_type="accounts.user",
            target_id=str(from_user_id),
            context=context,
            metadata={
                "to_user_id": str(to_user_id),
                "reason": reason,
                "moved": {k: r["moved"] for k, r in result.items()},
            },
        )
    return result
