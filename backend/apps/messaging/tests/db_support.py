"""Shared helpers of the database-backed omnichannel scenario tests (tag `cloud`).

Synthetic data only: fictional +1555 numbers, example.com addresses, the Meta fixtures in
fixtures/meta. Not a test module (no `test` prefix): imported by test_scenarios_db_full_*.py.
"""

import copy
import json
import uuid
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import Permission
from django.utils import timezone

from apps.crm import services as crm
from apps.messaging import intake, signatures
from apps.messaging import vocabulary as v
from apps.messaging.models import Contact, Conversation
from apps.messaging.tests.test_scenarios_db import FIXTURE_EPOCH, SIMULATED, account, payload

__all__ = [
    "FIXTURE_EPOCH",
    "SIMULATED",
    "account",
    "at",
    "conversation_for",
    "customer",
    "feed_payload",
    "grant",
    "pin",
    "payload",
    "variant",
]


def feed_payload(body: dict):
    """Store and process a payload dict. Returns (status, event, created)."""
    raw = json.dumps(body).encode()
    event, created = intake.store("meta", body, signatures.body_digest(raw))
    return intake.process_event(event.pk), event, created


def variant(name: str, mutate=None, *, salt: str | None = None):
    """A fixture changed by `mutate(payload)`; `salt` makes the body (and its digest) distinct
    without changing any field the processing reads."""
    body = copy.deepcopy(payload(name))
    if mutate is not None:
        mutate(body)
    body["_synthetic_salt"] = salt or uuid.uuid4().hex
    return body


def at(seconds_after_epoch: float):
    return FIXTURE_EPOCH + timedelta(seconds=seconds_after_epoch)


def pin(test, when):
    """Pin django.utils.timezone.now (module attribute lookups) for the rest of the test."""
    patcher = mock.patch("django.utils.timezone.now", return_value=when)
    patcher.start()
    test.addCleanup(patcher.stop)


def customer(phone: str, name: str = "Sample Buyer"):
    return crm.register_customer(
        idempotency_key=f"t-{uuid.uuid4()}", full_name=name, phone=phone
    ).customer_id


def conversation_for(
    channel_account,
    scoped_id: str,
    *,
    assigned_to=None,
    status=v.OPEN,
    channel=None,
    awaiting=False,
    last_inbound_at=None,
):
    """A conversation row created directly (load and visibility set-ups)."""
    contact, _ = Contact.objects.get_or_create(
        channel_account=channel_account,
        scoped_id=scoped_id,
        defaults={"platform": channel_account.platform, "display_name": "Sample Person"},
    )
    default_channel = {
        v.FACEBOOK: v.MESSENGER,
        v.INSTAGRAM: v.INSTAGRAM_DM,
        v.WHATSAPP: v.WHATSAPP_CHANNEL,
    }[channel_account.platform]
    now = timezone.now()
    return Conversation.objects.create(
        channel=channel or default_channel,
        channel_account=channel_account,
        contact=contact,
        thread_key=f"{scoped_id}-{uuid.uuid4().hex[:8]}",
        status=status,
        assigned_to=assigned_to,
        assigned_at=now if assigned_to else None,
        awaiting_reply=awaiting,
        last_inbound_at=last_inbound_at,
        last_message_at=last_inbound_at,
        closed_at=now if status == v.CLOSED else None,
    )


def grant(user, app_label: str, codename: str) -> None:
    user.user_permissions.add(
        Permission.objects.get(content_type__app_label=app_label, codename=codename)
    )
    for cache in ("_perm_cache", "_user_perm_cache", "_group_perm_cache"):
        user.__dict__.pop(cache, None)
