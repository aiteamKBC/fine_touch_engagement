"""Conversation routing (T035).

When FTEC_MESSAGING_AUTO_ASSIGN is on, a new or reopened unassigned conversation goes to:
1. the contact's previous assignee, if still active, holding handle_conversations and below the
   open-conversation ceiling (FTEC_MESSAGING_MAX_OPEN_PER_AGENT);
2. otherwise the eligible agent (active, handle_conversations without view_all_conversations,
   presence not offline when a presence row exists, below the ceiling) with the fewest open and
   pending conversations; a tie goes to the agent whose last assignment is the oldest;
3. otherwise nobody: the conversation waits in the Super Admin queue (Unassigned).
A thread controlled by another app is still assigned (the employee observes it); replying needs
a take-over first.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from django.conf import settings
from django.db.models import Count, Max, Q
from django.utils import timezone

from apps.messaging import vocabulary as v

HANDLE_APP, HANDLE_CODENAME = "messaging", "handle_conversations"
OFFLINE = "offline"


@dataclass(frozen=True)
class Candidate:
    user_id: object
    open_count: int
    last_assigned_at: datetime | None
    online: bool = True


def choose(
    candidates: list[Candidate], *, previous_assignee_id=None, max_open: int
) -> object | None:
    """Pure choice of the assignee's user ID (None: leave unassigned)."""
    eligible = [c for c in candidates if c.online and c.open_count < max_open]
    if previous_assignee_id is not None:
        for c in candidates:  # the previous assignee may be offline: continuity wins
            if str(c.user_id) == str(previous_assignee_id) and c.open_count < max_open:
                return c.user_id
    if not eligible:
        return None
    floor = datetime.min.replace(tzinfo=timezone.get_fixed_timezone(0))
    eligible.sort(key=lambda c: (c.open_count, c.last_assigned_at or floor, str(c.user_id)))
    return eligible[0].user_id


def max_open() -> int:
    return max(1, int(getattr(settings, "FTEC_MESSAGING_MAX_OPEN_PER_AGENT", 25)))


def candidates() -> list[Candidate]:
    """Active agents holding handle_conversations, with their open load and presence."""
    from apps.accounts.selectors import active_users_with_permission
    from apps.messaging.models import Conversation
    from apps.presence import selectors as presence

    # Agents only: holders of view_all_conversations (supervisors, Super Admins by default) work
    # the Unassigned queue themselves and are not routed to (permission check, T005).
    supervisors = active_users_with_permission(HANDLE_APP, "view_all_conversations").values("pk")
    users = list(
        active_users_with_permission(HANDLE_APP, HANDLE_CODENAME).exclude(pk__in=supervisors)
    )
    ids = [u.pk for u in users]
    if not ids:
        return []
    load = {
        row["assigned_to_id"]: row
        for row in Conversation.objects.filter(assigned_to_id__in=ids)
        .values("assigned_to_id")
        .annotate(
            open_count=Count("pk", filter=Q(status__in=v.ACTIVE_STATUSES)),
            last_assigned=Max("assigned_at"),
        )
    }
    presences = presence.presences_for(ids)
    result = []
    for user in users:
        row = load.get(user.pk) or {}
        state = getattr(presences.get(user.pk), "state", None)
        result.append(
            Candidate(
                user_id=user.pk,
                open_count=int(row.get("open_count") or 0),
                last_assigned_at=row.get("last_assigned"),
                online=state != OFFLINE,
            )
        )
    return result


def previous_assignee(contact_id, exclude_conversation_id=None):
    from apps.messaging.models import Conversation

    qs = Conversation.objects.filter(contact_id=contact_id, assigned_to__isnull=False)
    if exclude_conversation_id is not None:
        qs = qs.exclude(pk=exclude_conversation_id)
    row = qs.order_by("-assigned_at").values_list("assigned_to_id", flat=True).first()
    return row


def pick_assignee(contact_id=None, exclude_conversation_id=None):
    """The user to assign (a User instance) or None."""
    if not getattr(settings, "FTEC_MESSAGING_AUTO_ASSIGN", True):
        return None
    from django.contrib.auth import get_user_model

    pool = candidates()
    previous = (
        previous_assignee(contact_id, exclude_conversation_id) if contact_id is not None else None
    )
    chosen = choose(pool, previous_assignee_id=previous, max_open=max_open())
    if chosen is None:
        return None
    return get_user_model().objects.filter(pk=chosen).first()
