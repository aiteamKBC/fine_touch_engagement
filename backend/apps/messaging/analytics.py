"""Conversation and marketing dashboards (B045/B047 / T036). Read-only.

- overview: per channel, inbound and outbound messages, conversations opened and closed, average
  and median first response, share within the target, awaiting reply now, unassigned now.
- employees: per employee, conversations assigned, conversations replied, messages sent, average
  first response, share within target, closed, leads, linked orders. Agents read only their own.
- marketing (view_marketing): per campaign, leads, conversations, opportunities, won,
  quotations, native orders and revenue (delivered or completed native orders only, linked to a
  conversation or to a customer attributed within FTEC_MESSAGING_ATTRIBUTION_WINDOW_DAYS), spend
  from imported insights, cost per lead and return on spend. Website sales are not attributed.
"""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.messaging import selectors
from apps.messaging import vocabulary as v

REVENUE_STATUSES = ("delivered", "completed")
REVENUE_BASIS = "native_delivered_completed"


def summarise_seconds(values: list[int], target_seconds: int) -> dict:
    """Pure: average, median and share within target of first-response times."""
    if not values:
        return {"avg_seconds": None, "median_seconds": None, "within_target_pct": None}
    within = sum(1 for x in values if x <= target_seconds)
    return {
        "avg_seconds": round(sum(values) / len(values)),
        "median_seconds": round(statistics.median(values)),
        "within_target_pct": round(100 * within / len(values), 1),
    }


def ratios(spend: Decimal, leads: int, revenue: Decimal) -> dict:
    """Pure: cost per lead and return on spend (None when undefined)."""
    return {
        "cost_per_lead": (spend / leads).quantize(Decimal("0.01")) if leads and spend else None,
        "return_on_spend": (revenue / spend).quantize(Decimal("0.01")) if spend else None,
    }


def _range(date_from: datetime | None, date_to: datetime | None) -> tuple[datetime, datetime]:
    now = timezone.now()
    end = date_to or now
    start = date_from or (end - timedelta(days=30))
    return start, end


def _local_day(moment: datetime, *, end: bool = False):
    """Calendar day in local time; an exclusive end (midnight) belongs to the previous day."""
    if end:
        moment = moment - timedelta(microseconds=1)
    return timezone.localtime(moment).date() if timezone.is_aware(moment) else moment.date()


def _first_responses(start, end, **filters):
    from apps.messaging.models import ConversationEvent

    return ConversationEvent.objects.filter(
        kind="first_response",
        created_at__gte=start,
        created_at__lt=end,
        seconds__isnull=False,
        **filters,
    )


def overview(*, date_from=None, date_to=None, channel: str = "") -> dict:
    from apps.messaging.models import Conversation, ConversationEvent, Message

    start, end = _range(date_from, date_to)
    target = selectors.first_response_target_seconds()
    channels = [channel] if channel else list(v.CHANNELS)
    rows = []
    for code in channels:
        messages = Message.objects.filter(
            conversation__channel=code, occurred_at__gte=start, occurred_at__lt=end
        ).aggregate(
            inbound=Count("pk", filter=Q(direction=v.INBOUND)),
            outbound=Count("pk", filter=Q(direction=v.OUTBOUND)),
        )
        events = ConversationEvent.objects.filter(
            conversation__channel=code, created_at__gte=start, created_at__lt=end
        ).aggregate(
            opened=Count("pk", filter=Q(kind__in=("opened", "reopened"))),
            closed=Count("pk", filter=Q(kind="status_changed", to_value=v.CLOSED)),
        )
        seconds = list(
            _first_responses(start, end, conversation__channel=code).values_list(
                "seconds", flat=True
            )
        )
        live = Conversation.objects.filter(channel=code, status__in=v.ACTIVE_STATUSES).aggregate(
            awaiting=Count("pk", filter=Q(awaiting_reply=True)),
            unassigned=Count("pk", filter=Q(assigned_to__isnull=True)),
        )
        stats = summarise_seconds(seconds, target)
        rows.append(
            {
                "channel": code,
                "inbound": messages["inbound"],
                "outbound": messages["outbound"],
                "opened": events["opened"],
                "closed": events["closed"],
                "first_response_avg_seconds": stats["avg_seconds"],
                "first_response_median_seconds": stats["median_seconds"],
                "within_target_pct": stats["within_target_pct"],
                "awaiting_reply_now": live["awaiting"],
                "unassigned_now": live["unassigned"],
            }
        )
    all_seconds = list(
        _first_responses(
            start, end, **({"conversation__channel": channel} if channel else {})
        ).values_list("seconds", flat=True)
    )
    totals = summarise_seconds(all_seconds, target)
    return {
        "from": start,
        "to": end,
        "first_response_target_minutes": target // 60,
        "channels": rows,
        "totals": {
            "inbound": sum(r["inbound"] for r in rows),
            "outbound": sum(r["outbound"] for r in rows),
            "opened": sum(r["opened"] for r in rows),
            "closed": sum(r["closed"] for r in rows),
            "first_response_avg_seconds": totals["avg_seconds"],
            "first_response_median_seconds": totals["median_seconds"],
            "within_target_pct": totals["within_target_pct"],
            "awaiting_reply_now": sum(r["awaiting_reply_now"] for r in rows),
            "unassigned_now": sum(r["unassigned_now"] for r in rows),
        },
    }


def _employee_row(user, start, end, target) -> dict:
    from apps.messaging.models import ConversationEvent, ConversationLink, Message

    events = ConversationEvent.objects.filter(created_at__gte=start, created_at__lt=end)
    assigned = (
        events.filter(kind__in=("assigned", "transferred"), to_value=str(user.pk))
        .values("conversation_id")
        .distinct()
        .count()
    )
    sent = Message.objects.filter(
        sender_user_id=user.pk, direction=v.OUTBOUND, occurred_at__gte=start, occurred_at__lt=end
    )
    seconds = list(_first_responses(start, end, actor_id=user.pk).values_list("seconds", flat=True))
    stats = summarise_seconds(seconds, target)
    links = ConversationLink.objects.filter(
        created_by_id=user.pk, created_at__gte=start, created_at__lt=end
    )
    return {
        "employee": {"id": str(user.pk), "name": user.full_name},
        "assigned": assigned,
        "replied_conversations": sent.values("conversation_id").distinct().count(),
        "messages_sent": sent.count(),
        "first_response_avg_seconds": stats["avg_seconds"],
        "within_target_pct": stats["within_target_pct"],
        "closed": events.filter(actor_id=user.pk, kind="status_changed", to_value=v.CLOSED).count(),
        "leads": links.filter(kind=v.LINK_OPPORTUNITY).count(),
        "orders_linked": links.filter(kind=v.LINK_ORDER).count(),
    }


def employees(*, date_from=None, date_to=None) -> dict:
    from apps.accounts.selectors import active_users_with_permission

    start, end = _range(date_from, date_to)
    target = selectors.first_response_target_seconds()
    people = active_users_with_permission("messaging", "handle_conversations")
    return {
        "from": start,
        "to": end,
        "first_response_target_minutes": target // 60,
        "employees": [_employee_row(u, start, end, target) for u in people],
    }


def mine(user, *, date_from=None, date_to=None) -> dict:
    start, end = _range(date_from, date_to)
    target = selectors.first_response_target_seconds()
    return {
        "from": start,
        "to": end,
        "first_response_target_minutes": target // 60,
        **_employee_row(user, start, end, target),
    }


# --- marketing -----------------------------------------------------------------------------------
def marketing(*, date_from=None, date_to=None) -> dict:
    from apps.leads.models import Opportunity
    from apps.messaging.models import (
        AdInsightDaily,
        Attribution,
        ConversationLink,
        LeadAdSubmission,
    )
    from apps.orders.models import Order

    start, end = _range(date_from, date_to)
    window = timedelta(days=int(getattr(settings, "FTEC_MESSAGING_ATTRIBUTION_WINDOW_DAYS", 30)))
    ad_campaign = {
        ad: (campaign, name)
        for ad, campaign, name in AdInsightDaily.objects.values_list(
            "ad_id", "campaign_id", "campaign_name"
        ).order_by("ad_id", "day")
    }
    campaigns: dict = {}

    def bucket(campaign_id: str) -> dict:
        key = campaign_id or ""
        if key not in campaigns:
            campaigns[key] = {
                "campaign_id": key,
                "campaign_name": "",
                "spend": Decimal("0"),
                "currency": "",
                "leads": 0,
                "conversations": 0,
                "opportunities": set(),
                "won": 0,
                "quotations": set(),
                "orders": set(),
                "revenue": Decimal("0"),
            }
        return campaigns[key]

    for row in (
        AdInsightDaily.objects.filter(
            day__gte=_local_day(start), day__lte=_local_day(end, end=True)
        )
        .values("campaign_id", "campaign_name", "currency")
        .annotate(spend=Sum("spend"))
    ):
        b = bucket(row["campaign_id"])
        b["spend"] += row["spend"] or Decimal("0")
        b["campaign_name"] = b["campaign_name"] or row["campaign_name"]
        b["currency"] = b["currency"] or row["currency"]
    for row in (
        LeadAdSubmission.objects.filter(created_at__gte=start, created_at__lt=end)
        .values("campaign_id")
        .annotate(n=Count("pk"))
    ):
        bucket(row["campaign_id"])["leads"] += row["n"]
    attributions = list(
        Attribution.objects.filter(
            source__in=v.AD_SOURCES, captured_at__gte=start, captured_at__lt=end
        ).values(
            "campaign_id",
            "ad_id",
            "conversation_id",
            "opportunity_id",
            "customer_id",
            "captured_at",
        )
    )
    order_ids_by_campaign: dict = {}
    for attr in attributions:
        campaign_id = attr["campaign_id"] or ad_campaign.get(attr["ad_id"], ("", ""))[0]
        b = bucket(campaign_id)
        if attr["opportunity_id"]:
            b["opportunities"].add(attr["opportunity_id"])
        if attr["conversation_id"]:
            b["conversations"] += 1
            for link in ConversationLink.objects.filter(conversation_id=attr["conversation_id"]):
                if link.kind == v.LINK_OPPORTUNITY:
                    b["opportunities"].add(link.object_id)
                elif link.kind == v.LINK_QUOTATION:
                    b["quotations"].add(link.object_id)
                elif link.kind == v.LINK_ORDER:
                    order_ids_by_campaign.setdefault(campaign_id, set()).add(link.object_id)
        if attr["customer_id"]:
            for order_id in Order.objects.filter(
                customer_id=attr["customer_id"],
                created_at__gte=attr["captured_at"],
                created_at__lte=attr["captured_at"] + window,
            ).values_list("pk", flat=True):
                order_ids_by_campaign.setdefault(campaign_id, set()).add(order_id)
    for campaign_id, order_ids in order_ids_by_campaign.items():
        b = bucket(campaign_id)
        b["orders"] |= order_ids
        revenue = Order.objects.filter(pk__in=order_ids, status__in=REVENUE_STATUSES).aggregate(
            total=Sum("total")
        )["total"]
        b["revenue"] += revenue or Decimal("0")
    rows = []
    for b in campaigns.values():
        won = Opportunity.objects.filter(pk__in=b["opportunities"], status="won").count()
        figures = ratios(b["spend"], b["leads"], b["revenue"])
        rows.append(
            {
                "campaign_id": b["campaign_id"],
                "campaign_name": b["campaign_name"],
                "spend": f"{b['spend']:.2f}",
                "currency": b["currency"] or "EGP",
                "leads": b["leads"],
                "conversations": b["conversations"],
                "opportunities": len(b["opportunities"]),
                "won": won,
                "quotations": len(b["quotations"]),
                "orders": len(b["orders"]),
                "revenue": f"{b['revenue']:.2f}",
                "cost_per_lead": None
                if figures["cost_per_lead"] is None
                else f"{figures['cost_per_lead']:.2f}",
                "return_on_spend": None
                if figures["return_on_spend"] is None
                else f"{figures['return_on_spend']:.2f}",
            }
        )
    rows.sort(key=lambda r: (r["campaign_id"] == "", r["campaign_name"], r["campaign_id"]))
    total_spend = sum((Decimal(r["spend"]) for r in rows), Decimal("0"))
    total_revenue = sum((Decimal(r["revenue"]) for r in rows), Decimal("0"))
    total_leads = sum(r["leads"] for r in rows)
    figures = ratios(total_spend, total_leads, total_revenue)
    # One currency for the total only when every campaign with spend uses it (validation
    # 2026-12-29: the total row had none).
    currencies = {r["currency"] for r in rows if r.get("currency")}
    return {
        "from": start,
        "to": end,
        "campaigns": rows,
        "totals": {
            "currency": currencies.pop() if len(currencies) == 1 else "",
            "spend": f"{total_spend:.2f}",
            "leads": total_leads,
            "conversations": sum(r["conversations"] for r in rows),
            "opportunities": sum(r["opportunities"] for r in rows),
            "won": sum(r["won"] for r in rows),
            "quotations": sum(r["quotations"] for r in rows),
            "orders": sum(r["orders"] for r in rows),
            "revenue": f"{total_revenue:.2f}",
            "cost_per_lead": None
            if figures["cost_per_lead"] is None
            else f"{figures['cost_per_lead']:.2f}",
            "return_on_spend": None
            if figures["return_on_spend"] is None
            else f"{figures['return_on_spend']:.2f}",
        },
        "revenue_basis": REVENUE_BASIS,
    }
