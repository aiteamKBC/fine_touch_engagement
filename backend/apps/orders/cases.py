"""Customer service cases (B041 §10 / T029): complaints, damaged or wrong products, delivery
issues and after-sales requests, linked to a customer and optionally to a native order or any
sale record (website orders included, by sale key).

A case never creates a return, exchange or refund (D-B deferred; refunds of native orders are a
separate, permissioned record). Rules: `orders.manage_cases` to create and work on cases; the
case owner, its creator and supervisors (`orders.supervise_work`) see and change it; status
changes follow the transition table; resolving needs a resolution text; every change is kept in
the append-only case activity and audited; updates require the version the screen loaded.
"""

from __future__ import annotations

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core import idempotency
from apps.core.errors import DomainError, Forbidden
from apps.crm.selectors import customer_group
from apps.orders import common as c
from apps.orders import permissions as p
from apps.orders import vocabulary as v
from apps.orders.models import CaseActivity, Order, ServiceCase


def _activity(case, actor, kind, *, body="", from_value="", to_value=""):
    CaseActivity.objects.create(
        case=case, kind=kind, body=body, from_value=from_value, to_value=to_value, actor=actor
    )


def _sale_exists(sale_key: str, customer_id) -> bool:
    with connection.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM unified.sale WHERE sale_key = %s AND customer_id = %s",
            [sale_key, customer_id],
        )
        return cur.fetchone() is not None


CASE_CREATED = "orders.case_created"


def create_case(actor, data: dict, *, context=None) -> tuple[ServiceCase, bool]:
    request_key = data["request_key"]
    request_digest = idempotency.digest("orders.case", request_key, data)

    def replay():
        return c.replay(
            ServiceCase,
            actor,
            request_key,
            action=CASE_CREATED,
            request_digest=request_digest,
            parent_attr="customer_id",
            parent_id=data.get("customer_id"),
        )

    existing = replay()
    if existing is not None:
        return existing, False
    customer = c.active_customer(data.get("customer_id"))
    order = None
    if data.get("order_id"):
        # An order of a customer merged into this one belongs to it too (B042 §5).
        order = Order.objects.filter(
            pk=data["order_id"], customer_id__in=customer_group(customer.pk)
        ).first()
        if order is None:
            raise DomainError(code="invalid_value", fields={"order_id": ["not_this_customer"]})
    sale_key = (data.get("sale_key") or "").strip()
    if order is not None:
        sale_key = order.sale_key
    elif sale_key and not _sale_exists(sale_key, customer.pk):
        raise DomainError(code="invalid_value", fields={"sale_key": ["not_this_customer"]})
    owner = actor
    if data.get("owner_id") and str(data["owner_id"]) != str(actor.pk):
        if not actor.has_perm(p.SUPERVISE_WORK):
            raise Forbidden(code="assignment_not_allowed")
        owner = c.eligible_user(data["owner_id"], p.MANAGE_CASES, "owner_id")
    values = {
        "category": c.choice(data.get("category"), field="category", allowed=v.CASE_CATEGORIES),
        "priority": c.choice(
            data.get("priority") or "normal", field="priority", allowed=v.CASE_PRIORITIES
        ),
        "subject": c.text(data.get("subject"), field="subject", maximum=v.TITLE_MAX, required=True),
        "description": c.text(data.get("description"), field="description", maximum=v.TEXT_MAX),
        "due_at": data.get("due_at"),
    }
    try:
        with transaction.atomic():
            case = ServiceCase.objects.create(
                number=c.next_number("orders_case_number", "CS"),
                customer=customer,
                order=order,
                sale_key=sale_key,
                owner=owner,
                created_by=actor,
                request_key=request_key,
                **values,
            )
            _activity(case, actor, "created", body=values["description"], to_value=case.status)
            audit.record(
                CASE_CREATED,
                actor=actor,
                target=case,
                context=context,
                metadata={
                    "number": case.number,
                    "category": case.category,
                    "priority": case.priority,
                    "sale_key": sale_key,
                    "owner_id": str(owner.pk),
                    idempotency.DIGEST_KEY: request_digest,
                },
            )
    except IntegrityError:
        existing = replay()
        if existing is None:
            raise
        return existing, False
    return case, True


def _locked(actor, case_id) -> ServiceCase:
    case = ServiceCase.objects.select_for_update().filter(pk=case_id).first()
    return c.require_readable(case, actor, owner_field="owner_id")


def update_case(actor, case_id, data: dict, *, context=None) -> ServiceCase:
    """Priority, owner (supervisors), due time, subject and description."""
    with transaction.atomic():
        case = _locked(actor, case_id)
        c.check_version(case, data.get("expected_version"))
        if case.status not in v.CASE_UNRESOLVED:
            raise c.InvalidTransition(fields={"status": [case.status]})
        changes = {}
        if "priority" in data and data["priority"] != case.priority:
            new = c.choice(data["priority"], field="priority", allowed=v.CASE_PRIORITIES)
            _activity(case, actor, "priority", from_value=case.priority, to_value=new)
            changes["priority"] = [case.priority, new]
            case.priority = new
        if data.get("owner_id") and str(data["owner_id"]) != str(case.owner_id):
            if not actor.has_perm(p.SUPERVISE_WORK):
                raise Forbidden(code="assignment_not_allowed")
            owner = c.eligible_user(data["owner_id"], p.MANAGE_CASES, "owner_id")
            _activity(
                case, actor, "assignment", from_value=str(case.owner_id), to_value=str(owner.pk)
            )
            changes["owner_id"] = [str(case.owner_id), str(owner.pk)]
            case.owner = owner
        if "due_at" in data:
            case.due_at = data["due_at"]
            changes["due_at"] = True
        if "subject" in data:
            case.subject = c.text(
                data["subject"], field="subject", maximum=v.TITLE_MAX, required=True
            )
            changes["subject"] = True
        if "description" in data:
            case.description = c.text(data["description"], field="description", maximum=v.TEXT_MAX)
            changes["description"] = True
        c.bump(case)
        case.save()
        audit.record(
            "orders.case_updated",
            actor=actor,
            target=case,
            context=context,
            metadata={"number": case.number, "changes": changes},
        )
    return case


def change_case_status(
    actor,
    case_id,
    *,
    status: str,
    expected_version,
    resolution: str = "",
    note: str = "",
    context=None,
) -> ServiceCase:
    c.choice(status, field="status", allowed=v.CASE_STATUSES)
    resolution = c.text(
        resolution, field="resolution", maximum=v.TEXT_MAX, required=status == v.C_RESOLVED
    )
    note = c.text(note, field="note", maximum=v.TEXT_MAX, required=status == v.C_CANCELLED)
    with transaction.atomic():
        case = _locked(actor, case_id)
        c.check_version(case, expected_version)
        c.check_transition(v.CASE_TRANSITIONS, case.status, status)
        previous = case.status
        now = timezone.now()
        if status == v.C_RESOLVED:
            case.resolution, case.resolved_at = resolution, now
        elif status == v.C_CLOSED:
            case.closed_at = now
        elif status == v.C_IN_PROGRESS and previous == v.C_RESOLVED:
            case.resolved_at, case.resolution = None, ""  # reopened
        case.status = status
        c.bump(case)
        case.save()
        _activity(
            case, actor, "status", body=resolution or note, from_value=previous, to_value=status
        )
        audit.record(
            f"orders.case_{status}",
            actor=actor,
            target=case,
            context=context,
            metadata={"number": case.number, "from": previous, "to": status},
        )
    return case


def add_case_note(actor, case_id, *, body: str, context=None) -> CaseActivity:
    body = c.text(body, field="body", maximum=v.TEXT_MAX, required=True)
    with transaction.atomic():
        case = _locked(actor, case_id)
        activity = CaseActivity.objects.create(case=case, kind="note", body=body, actor=actor)
        case.updated_at = timezone.now()
        case.save(update_fields=["updated_at"])
        audit.record(
            "orders.case_note_added",
            actor=actor,
            target=case,
            context=context,
            metadata={"number": case.number, "activity_id": activity.pk},
        )
    return activity
