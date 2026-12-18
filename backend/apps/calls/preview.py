"""Preview dialling: the system chooses the next record, the agent confirms each call (T025 §7.7).

`next_preview` never places a call. It returns the next record for the agent to review, in
this order:
1. the callback this agent already holds;
2. the oldest open callback, which is reserved for this agent (`callback_reservation_seconds`);
3. the agent's most overdue follow-up (due now or earlier).
Records the agent skipped in this session are passed back and left out. The agent then places
the call with `services.place_call(callback_id=…)` or `(follow_up_id=…)`, which takes the number
from the record, or skips it (a skipped callback is released for colleagues).

Only preview dialling is approved (B021 interim default): there is no automatic placing of
calls, no predictive, progressive, bulk or campaign dialling.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING

from django.db.models import Q
from django.utils import timezone

from apps.calls import callbacks, scope
from apps.calls.models import Call, Callback
from apps.leads.selectors import follow_ups_of

if TYPE_CHECKING:
    from apps.leads.models import Opportunity

MAX_CANDIDATES = 10
HISTORY_LIMIT = 5


@dataclass(frozen=True)
class Preview:
    kind: str | None  # "callback", "follow_up" or None (nothing to call)
    callback: Callback | None = None
    follow_up: Opportunity | None = None
    history: list[Call] = field(default_factory=list)


def _history(number: str) -> list[Call]:
    if not number:
        return []
    return list(
        Call.objects.filter(Q(from_e164=number) | Q(to_e164=number))
        .select_related("agent")
        .order_by("-started_at", "-id")[:HISTORY_LIMIT]
    )


def next_preview(
    agent,
    *,
    skip_callbacks: frozenset[str] = frozenset(),
    skip_follow_ups: frozenset[str] = frozenset(),
    now: datetime | None = None,
) -> Preview:
    now = now or timezone.now()

    held = (
        Callback.objects.filter(
            status=Callback.RESERVED, reserved_by=agent, **scope.callback_filter()
        )
        .exclude(pk__in=skip_callbacks)
        .first()
    )
    if held is not None:
        held = callbacks.reserve(agent, held.pk, now)  # extends the reservation
        return Preview("callback", callback=held, history=_history(held.number_e164))

    if not Callback.objects.filter(status=Callback.RESERVED, reserved_by=agent).exists():
        candidates = (
            Callback.objects.filter(status=Callback.OPEN, **scope.callback_filter())
            .exclude(pk__in=skip_callbacks)
            .order_by("created_at", "id")
            .values_list("pk", flat=True)[:MAX_CANDIDATES]
        )
        for callback_id in candidates:
            try:
                callback = callbacks.reserve(agent, callback_id, now)
            except callbacks.CallbackUnavailable:
                continue  # a colleague took it first: try the next one
            return Preview("callback", callback=callback, history=_history(callback.number_e164))

    for follow_up in follow_ups_of(agent.pk, limit=MAX_CANDIDATES * 2):
        if str(follow_up.pk) in skip_follow_ups or not follow_up.contact_e164:
            continue
        if follow_up.follow_up_due_at and follow_up.follow_up_due_at <= now:
            return Preview(
                "follow_up", follow_up=follow_up, history=_history(follow_up.contact_e164)
            )
    return Preview(None)
