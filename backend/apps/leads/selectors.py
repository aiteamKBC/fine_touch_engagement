"""Lead management queries (data-access layer, T003)."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from django.utils import timezone

from apps.leads import vocabulary as v
from apps.leads.models import Opportunity


def opportunity_for_call(call_id: UUID) -> Opportunity | None:
    return Opportunity.objects.filter(origin_call_id=call_id).first()


def _group(customer_id) -> list:
    """The customer and the customers merged into it (B042 §5: opportunities and follow-ups keep
    their original customer and are read under the surviving customer)."""
    from apps.crm.selectors import customer_group

    return customer_group(customer_id)


def opportunities_of_customer(customer_id: UUID, *, limit: int = 50) -> list[Opportunity]:
    limit = max(1, min(limit, 100))
    return list(
        Opportunity.objects.filter(customer_id__in=_group(customer_id)).order_by("-created_at")[
            :limit
        ]
    )


def own_opportunity(opportunity_id: UUID, owner_id) -> Opportunity | None:
    return Opportunity.objects.filter(pk=opportunity_id, owner_id=owner_id).first()


def _open_follow_ups(owner_id):
    return Opportunity.objects.filter(
        owner_id=owner_id,
        status=v.OPEN,
        follow_up_due_at__isnull=False,
        follow_up_done_at__isnull=True,
    ).order_by("follow_up_due_at", "id")


def follow_ups_of(
    owner_id, *, customer_id: UUID | None = None, limit: int = 100, offset: int = 0
) -> list[Opportunity]:
    """The agent's open follow-ups, most urgent first (optionally of one customer)."""
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    return list(_follow_ups(owner_id, customer_id)[offset : offset + limit])


def follow_ups_count(owner_id, *, customer_id: UUID | None = None) -> int:
    return _follow_ups(owner_id, customer_id).count()


def _follow_ups(owner_id, customer_id):
    rows = _open_follow_ups(owner_id)
    if customer_id is not None:
        rows = rows.filter(customer_id__in=_group(customer_id))
    return rows


def open_follow_up_of_customer(owner_id, customer_id: UUID) -> Opportunity | None:
    """The agent's earliest open follow-up of a customer, if any."""
    return _open_follow_ups(owner_id).filter(customer_id__in=_group(customer_id)).first()


def open_follow_ups_of_customer(
    owner_id, customer_id: UUID, *, lock: bool = False
) -> list[Opportunity]:
    """Every open follow-up of one employee for one customer (normally at most one; older data
    may hold more). `lock` takes row locks inside the caller's transaction."""
    rows = _open_follow_ups(owner_id).filter(customer_id__in=_group(customer_id))
    if lock:
        rows = rows.select_for_update()
    return list(rows)


def _team_follow_ups(*, owner_id=None, include_test: bool = False):
    rows = Opportunity.objects.filter(
        status=v.OPEN, follow_up_due_at__isnull=False, follow_up_done_at__isnull=True
    )
    if owner_id is not None:
        rows = rows.filter(owner_id=owner_id)
    if not include_test:
        rows = rows.filter(is_test=False)
    return rows


def team_follow_ups(
    *,
    now: datetime,
    owner_id=None,
    state: str = "all",
    include_test: bool = False,
    page: int = 1,
    page_size: int = 25,
) -> dict:
    """Every employee's open follow-ups for supervision, most urgent first, with the counts per
    state for the same owner filter. States: overdue (due before now), today (due later today,
    Cairo calendar day), upcoming (due on a later day)."""
    if state not in v.FOLLOW_UP_STATES:
        state = "all"
    local = timezone.localtime(now)  # settings.TIME_ZONE (Africa/Cairo)
    tomorrow = (local + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    base = _team_follow_ups(owner_id=owner_id, include_test=include_test)
    windows = {
        "overdue": {"follow_up_due_at__lt": now},
        "today": {"follow_up_due_at__gte": now, "follow_up_due_at__lt": tomorrow},
        "upcoming": {"follow_up_due_at__gte": tomorrow},
        "all": {},
    }
    counts = {name: base.filter(**window).count() for name, window in windows.items()}
    page_size = max(1, min(page_size, 100))
    page = max(1, page)
    rows = (
        base.filter(**windows[state])
        .select_related("owner")
        .order_by("follow_up_due_at", "id")[(page - 1) * page_size : page * page_size]
    )
    return {
        "count": counts[state],
        "page": page,
        "page_size": page_size,
        "results": list(rows),
        "counts": counts,
    }


def opportunity_with_owner(opportunity_id: UUID) -> Opportunity:
    return Opportunity.objects.select_related("owner").get(pk=opportunity_id)


def opportunities_with_owner(opportunity_ids) -> dict:
    """Opportunities by id (as text) with their owner loaded (quotation assignment, D-C)."""
    ids = [i for i in opportunity_ids if i]
    if not ids:
        return {}
    rows = Opportunity.objects.select_related("owner").filter(pk__in=ids)
    return {str(o.pk): o for o in rows}


def channel_opportunity_owned_by(channel_code: str, channel_reference: str, owner_id) -> bool:
    """Whether the opportunity of one sales-channel record is owned by an employee."""
    return Opportunity.objects.filter(
        channel_id=channel_code, channel_reference=channel_reference, owner_id=owner_id
    ).exists()
