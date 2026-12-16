"""Lead management queries (data-access layer, T003)."""

from __future__ import annotations

from uuid import UUID

from apps.leads import vocabulary as v
from apps.leads.models import Opportunity


def opportunity_for_call(call_id: UUID) -> Opportunity | None:
    return Opportunity.objects.filter(origin_call_id=call_id).first()


def opportunities_of_customer(customer_id: UUID, *, limit: int = 50) -> list[Opportunity]:
    limit = max(1, min(limit, 100))
    return list(Opportunity.objects.filter(customer_id=customer_id).order_by("-created_at")[:limit])


def own_opportunity(opportunity_id: UUID, owner_id) -> Opportunity | None:
    return Opportunity.objects.filter(pk=opportunity_id, owner_id=owner_id).first()


def follow_ups_of(owner_id, *, limit: int = 100) -> list[Opportunity]:
    """The agent's open follow-ups, most urgent first."""
    limit = max(1, min(limit, 200))
    return list(
        Opportunity.objects.filter(
            owner_id=owner_id,
            status=v.OPEN,
            follow_up_due_at__isnull=False,
            follow_up_done_at__isnull=True,
        ).order_by("follow_up_due_at", "id")[:limit]
    )
