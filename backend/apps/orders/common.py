"""Shared helpers of the native sales services (locking, numbering, access, validation)."""

from __future__ import annotations

from datetime import date, datetime

from django.contrib.auth import get_user_model
from django.db import connection
from django.utils import timezone

from apps.core import idempotency
from apps.core.errors import Conflict, DomainError, Forbidden, NotFound
from apps.crm import vocabulary as cv
from apps.crm.models import Customer
from apps.orders import permissions as p
from apps.orders import vocabulary as v

User = get_user_model()


class VersionChanged(Conflict):
    code = "record_changed"
    default_message = "This record was changed by someone else. Refresh and try again."


class InvalidTransition(Conflict):
    code = "invalid_transition"
    default_message = "This change is not allowed in the record's current state."


class CustomerNotActive(Conflict):
    code = "customer_not_active"
    default_message = "The customer is archived or merged."


IdempotencyConflict = idempotency.IdempotencyConflict  # one definition (apps.core)


def next_number(sequence: str, prefix: str) -> str:
    """Document number, for example SO-2026-000123 (one database sequence per document type)."""
    with connection.cursor() as cur:
        cur.execute("SELECT nextval(%s)", [sequence])
        value = cur.fetchone()[0]
    return f"{prefix}-{timezone.localdate().year}-{value:06d}"


def active_customer(customer_id) -> Customer:
    customer = Customer.objects.filter(pk=customer_id).first()
    if customer is None:
        raise DomainError(code="customer_not_found", fields={"customer_id": ["not_found"]})
    if customer.status != cv.ACTIVE:
        raise CustomerNotActive(fields={"customer_id": ["customer_not_active"]})
    return customer


def eligible_user(user_id, permission: str, field: str = "responsible_id"):
    """An active employee holding `permission` (responsible employee, case owner, transfer
    target). The refusal is reported against `field`."""
    from apps.accounts.selectors import active_users_with_permission

    app_label, codename = permission.split(".", 1)
    user = active_users_with_permission(app_label, codename).filter(pk=user_id).first()
    if user is None:
        raise DomainError(code="employee_not_eligible", fields={field: ["employee_not_eligible"]})
    return user


def responsible_for(actor, responsible_id, permission: str = p.MANAGE_ORDERS):
    """The responsible employee: the actor by default; someone else needs supervise_work."""
    if responsible_id in (None, "") or str(responsible_id) == str(actor.pk):
        return actor
    if not actor.has_perm(p.SUPERVISE_WORK):
        raise Forbidden(code="assignment_not_allowed")
    return eligible_user(responsible_id, permission)


def readable(obj, user, *, owner_field: str = "responsible_id") -> bool:
    if p.sees_all(user):
        return True
    return str(getattr(obj, owner_field)) == str(user.pk) or str(obj.created_by_id) == str(user.pk)


def require_readable(obj, user, *, owner_field: str = "responsible_id"):
    """Documents the user may not see are reported as not found (no existence leak)."""
    if obj is None or not readable(obj, user, owner_field=owner_field):
        raise NotFound()
    return obj


def replay(
    model,
    actor,
    request_key,
    *,
    action: str,
    request_digest: str | None,
    parent_attr: str | None = None,
    parent_id=None,
    actor_field: str = "created_by_id",
):
    """The record already created for (actor, request key), or None.

    A repeated key is accepted only for the same parent record (`parent_attr` = `parent_id`) and,
    when the first request was fingerprinted, the same content; otherwise 409
    `idempotency_conflict`. Call it before the work and again after taking the row lock, so a
    concurrent duplicate returns the first record instead of a misleading error (CORE-08)."""
    existing = model.objects.filter(**{actor_field: actor.pk, "request_key": request_key}).first()
    if existing is None:
        return None
    if parent_attr is not None and str(getattr(existing, parent_attr)) != str(parent_id):
        raise IdempotencyConflict()
    idempotency.ensure_same(existing, action=action, request_digest=request_digest)
    return existing


def check_version(obj, expected_version) -> None:
    if expected_version is None or int(expected_version) != obj.version:
        raise VersionChanged()


def bump(obj) -> None:
    obj.version += 1
    obj.updated_at = timezone.now()


def check_transition(table: dict, current: str, target: str) -> None:
    if target not in table.get(current, ()):
        raise InvalidTransition(fields={"status": [f"{current}->{target}"]})


def text(value, *, field: str, maximum: int, required: bool = False) -> str:
    value = (value or "").strip()
    if required and not value:
        raise DomainError(code="invalid_value", fields={field: ["required"]})
    if len(value) > maximum:
        raise DomainError(code="invalid_value", fields={field: ["too_long"]})
    return value


def choice(value, *, field: str, allowed) -> str:
    if value not in allowed:
        raise DomainError(code="invalid_value", fields={field: ["invalid_choice"]})
    return value


def not_future(value: datetime | None, *, field: str) -> datetime:
    now = timezone.now()
    if value is None:
        return now
    if value > now + v.CLOCK_SKEW:
        raise DomainError(code="invalid_value", fields={field: ["in_future"]})
    return value


def future_date(value: date | None, *, field: str, maximum) -> date | None:
    if value is None:
        return None
    today = timezone.localdate()
    if value < today:
        raise DomainError(code="invalid_value", fields={field: ["in_past"]})
    if value > today + maximum:
        raise DomainError(code="invalid_value", fields={field: ["too_far"]})
    return value


def person(user) -> dict | None:
    return None if user is None else {"id": str(user.pk), "full_name": user.full_name}
