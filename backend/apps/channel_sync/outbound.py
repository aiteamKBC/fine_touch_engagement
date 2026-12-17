"""CRM → channel customer commands (selective two-way foundation; B040 D2, T028).

Transactional outbox: `queue_customer_command` must be called inside the CRM transaction of the
change it reports, so a command exists if and only if the change committed. A worker delivers
due commands through the channel team's API adapter (port below). No channel API exists yet, so
the only adapter is `NotConfigured`: commands stay `pending` without consuming attempts, and
nothing is ever written to a channel database.

Loop prevention: the command id is the idempotency key the channel must echo as the change-log
`origin` (`crm:<id>`); `engine.consume` confirms the command and never creates a new one from an
inbound change. This module is never imported by the inbound path.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Protocol

from django.db import transaction
from django.utils import timezone

from apps.channel_sync import vocabulary as v
from apps.channel_sync.models import OutboundCommand, Source
from apps.core.errors import DomainError

MAX_ATTEMPTS = 8
BACKOFF_CAP = timedelta(hours=1)


class ChannelApiNotConfigured(Exception):
    """No API adapter exists for this channel (request E5/E6 to the channel team)."""


class TransientDeliveryError(Exception):
    pass


class ChannelCustomerApi(Protocol):
    def send(self, command: OutboundCommand) -> str:
        """Deliver one command idempotently (the command id is the idempotency key); returns
        the channel's reference for the change."""


class NotConfigured:
    def send(self, command: OutboundCommand) -> str:
        raise ChannelApiNotConfigured


ADAPTERS: dict[str, ChannelCustomerApi] = {}


def adapter_for(code: str) -> ChannelCustomerApi:
    return ADAPTERS.get(code) or NotConfigured()


def queue_customer_command(
    *, target: str, operation: str, customer_id, payload: dict, base_row_hash: str = "", actor=None
) -> OutboundCommand:
    if operation not in v.OUTBOUND_OPERATIONS:
        raise DomainError(code="invalid_outbound_operation")
    if not transaction.get_connection().in_atomic_block:
        raise DomainError(code="outbox_requires_transaction")
    reference = f"employee:{actor.pk}" if getattr(actor, "is_authenticated", False) else "system"
    return OutboundCommand.objects.create(
        target_id=target,
        operation=operation,
        customer_id=customer_id,
        payload=payload,
        base_row_hash=base_row_hash,
        created_by_reference=reference,
    )


def backoff(attempts: int) -> timedelta:
    return min(timedelta(seconds=30 * (2 ** max(attempts - 1, 0))), BACKOFF_CAP)


def deliver_due(code: str, *, limit: int = 50) -> dict:
    """Deliver due commands of one channel. Returns counts by outcome."""
    result = {"sent": 0, "retry": 0, "failed": 0, "not_configured": 0}
    source = Source.objects.filter(pk=code, enabled=True).first()
    if source is None:
        return result
    api = adapter_for(code)
    now = timezone.now()
    due = list(
        OutboundCommand.objects.filter(
            target=source, status__in=(v.OUTBOUND_PENDING, "failed"), next_attempt_at__lte=now
        )
        .exclude(status="failed", attempts__gte=MAX_ATTEMPTS)
        .order_by("created_at")[:limit]
    )
    for command in due:
        with transaction.atomic():
            locked = (
                OutboundCommand.objects.select_for_update(skip_locked=True)
                .filter(pk=command.pk)
                .first()
            )
            if locked is None or locked.status not in (v.OUTBOUND_PENDING, "failed"):
                continue
            try:
                reference = api.send(locked)
            except ChannelApiNotConfigured:
                result["not_configured"] += 1
                continue  # stays pending; no attempt consumed
            except TransientDeliveryError:
                locked.attempts += 1
                locked.status = "failed"
                locked.last_error_code = "transient"
                locked.next_attempt_at = now + backoff(locked.attempts)
                locked.save()
                result["retry" if locked.attempts < MAX_ATTEMPTS else "failed"] += 1
                continue
            locked.attempts += 1
            locked.status = "sent"
            locked.sent_at = now
            locked.response_reference = (reference or "")[:200]
            locked.save()
            result["sent"] += 1
    return result
