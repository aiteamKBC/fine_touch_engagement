"""Shopify webhook intake and processing (T037 §5.4; the T025/T033 intake pattern).

`POST /api/v1/shopify/webhooks/`. Checks in order: endpoint enabled (404), size (413), store
known by `X-Shopify-Shop-Domain` with webhooks on and a configured secret (401), HMAC (401), JSON
object (400). Each verified delivery is stored once per (store, `X-Shopify-Webhook-Id`) and
processed after commit; a retry with the same ID answers 200 without a new row. Nothing from the
request is logged.

Processing applies the topic to the store's local copy idempotently (apps.shopify.ingest). A
failure is recorded with an error code and retried (1, 5, 15, 60, 240 minutes; 6 attempts), after
which a Super Admin may reprocess it (audited). Unhandled topics are kept and marked ignored.
"""

from __future__ import annotations

import json
import logging
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.errors import Conflict, DomainError, NotFound
from apps.shopify import activation, ingest, parsing, signatures
from apps.shopify import vocabulary as v
from apps.shopify.adapters.graphql import credential
from apps.shopify.models import (
    Customer,
    Order,
    PrivacyRequest,
    Product,
    Store,
    WebhookEvent,
)

logger = logging.getLogger(__name__)


class WebhookUnauthorized(DomainError):
    status_code = 401
    code = "webhook_rejected"
    default_message = "The event could not be verified."


class WebhookTooLarge(DomainError):
    status_code = 413
    code = "payload_too_large"
    default_message = "The event body is too large."


class WebhookMalformed(DomainError):
    status_code = 400
    code = "webhook_malformed"
    default_message = "The event body could not be read."


class NotReprocessable(Conflict):
    code = "event_not_reprocessable"
    default_message = "Only a failed event can be processed again."


def endpoint_enabled() -> bool:
    return activation.approved() and activation.webhooks_switch()


def store_secrets(store) -> list[str]:
    return [
        s
        for s in (
            credential(store.credential_ref, "CLIENT_SECRET"),
            credential(store.credential_ref, "CLIENT_SECRET_PREVIOUS"),
        )
        if s
    ]


def _header(headers, name: str) -> str:
    return (headers.get(name) or "").strip()


def authenticate(headers, body: bytes, *, declared_length: int = 0):
    """(store, payload) of a verified delivery, or the matching error."""
    if not endpoint_enabled():
        raise NotFound()
    if declared_length > v.MAX_BODY_BYTES or len(body) > v.MAX_BODY_BYTES:
        raise WebhookTooLarge()
    domain = _header(headers, "X-Shopify-Shop-Domain").lower()
    store = Store.objects.filter(shop_domain=domain).first() if domain else None
    # Same answer for an unknown store, a store whose webhooks are off and a bad signature.
    secrets = store_secrets(store) if store is not None else []
    allowed = (
        store is not None
        and store.webhooks_enabled
        and store.status in (v.STORE_ACTIVE, v.STORE_PAUSED)
        and secrets
    )
    verified = signatures.verify(secrets or ["-"], body, headers.get("X-Shopify-Hmac-Sha256"))
    if not (allowed and verified):
        raise WebhookUnauthorized()
    if not _header(headers, "X-Shopify-Webhook-Id") or not _header(headers, "X-Shopify-Topic"):
        raise WebhookMalformed()
    try:
        payload = json.loads(body)
    except ValueError, UnicodeDecodeError:
        raise WebhookMalformed() from None
    if not isinstance(payload, dict):
        raise WebhookMalformed()
    return store, payload


def store_event(store, headers, payload: dict, body: bytes):
    """(event, created): one row per (store, webhook ID)."""
    webhook_id = _header(headers, "X-Shopify-Webhook-Id")[:100]
    existing = WebhookEvent.objects.filter(store=store, webhook_id=webhook_id).first()
    if existing is not None:
        return existing, False
    try:
        with transaction.atomic():
            event = WebhookEvent.objects.create(
                store=store,
                webhook_id=webhook_id,
                topic=_header(headers, "X-Shopify-Topic").lower()[:60],
                api_version=_header(headers, "X-Shopify-API-Version")[:20],
                triggered_at=parsing.when(_header(headers, "X-Shopify-Triggered-At")),
                shopify_event_id=_header(headers, "X-Shopify-Event-Id")[:100],
                payload=payload,
                payload_sha256=signatures.body_digest(body),
                next_attempt_at=timezone.now() + timedelta(minutes=1),
            )
    except IntegrityError:
        return WebhookEvent.objects.get(store=store, webhook_id=webhook_id), False
    Store.objects.filter(pk=store.pk).update(last_event_at=event.received_at)
    return event, True


def receive(headers, body: bytes, *, declared_length: int = 0):
    store, payload = authenticate(headers, body, declared_length=declared_length)
    with transaction.atomic():
        event, created = store_event(store, headers, payload, body)
        if created:
            schedule(event.pk)
    return event, created


def schedule(event_id) -> None:
    def _enqueue():
        from apps.shopify import tasks

        try:
            tasks.process_event.delay(str(event_id))
        except Exception:  # no broker: the retry job processes it later
            logger.warning("Shopify event processing could not be scheduled (no background worker)")

    transaction.on_commit(_enqueue)


# --- processing ----------------------------------------------------------------------------------
def backoff(attempts: int) -> timedelta | None:
    if attempts >= v.EVENT_MAX_ATTEMPTS:
        return None
    index = min(attempts, len(v.EVENT_BACKOFF_MINUTES)) - 1
    return timedelta(minutes=v.EVENT_BACKOFF_MINUTES[max(index, 0)])


def apply(store, topic: str, payload: dict, event=None) -> str:
    """Apply one topic to the store's copy. Returns the ingest outcome, or `unsupported`."""
    if topic in v.CUSTOMER_TOPICS:
        return ingest.customer(store, parsing.customer_from_webhook(payload))
    if topic == v.CUSTOMER_DELETE:
        return (
            "applied"
            if ingest.tombstone(Customer, store, parsing.gid_id(payload.get("id")))
            else "skipped"
        )
    if topic == v.CUSTOMER_MERGE:
        source = payload.get("customer_merge_source") or payload.get("source") or {}
        target = payload.get("customer_merge_target") or payload.get("target") or {}
        ingest.customer_merged(
            store, parsing.gid_id(source.get("id")), parsing.gid_id(target.get("id"))
        )
        return "applied"
    if topic in v.PRODUCT_TOPICS:
        return ingest.product(store, parsing.product_from_webhook(payload))
    if topic == v.PRODUCT_DELETE:
        return (
            "applied"
            if ingest.product_removed(store, parsing.gid_id(payload.get("id")))
            else "skipped"
        )
    if topic in v.INVENTORY_TOPICS:
        return ingest.inventory_level(store, parsing.inventory_level_from_webhook(payload))
    if topic == v.INVENTORY_DISCONNECT:
        return ingest.inventory_level(
            store, parsing.inventory_level_from_webhook(payload), disconnected=True
        )
    if topic in v.ORDER_TOPICS:
        return ingest.order(store, parsing.order_from_webhook(payload))
    if topic == v.ORDER_DELETE:
        return (
            "applied"
            if ingest.order_removed(store, parsing.gid_id(payload.get("id")))
            else "skipped"
        )
    if topic == v.TRANSACTION_CREATE:
        return ingest.transaction(store, parsing.transaction_from_webhook(payload))
    if topic == v.REFUND_CREATE:
        return ingest.refund(store, parsing.refund_from_webhook(payload))
    if topic in v.FULFILLMENT_TOPICS:
        return ingest.fulfillment(store, parsing.fulfillment_from_webhook(payload))
    if topic in v.CHECKOUT_TOPICS:
        return ingest.checkout(store, parsing.checkout_from_webhook(payload))
    if topic == v.CHECKOUT_DELETE:
        from apps.shopify.models import AbandonedCheckout

        return (
            "applied"
            if ingest.tombstone(AbandonedCheckout, store, parsing.gid_id(payload.get("id")))
            else "skipped"
        )
    if topic == v.APP_UNINSTALLED:
        now = timezone.now()
        Store.objects.filter(pk=store.pk).update(
            status=v.STORE_UNINSTALLED,
            uninstalled_at=now,
            webhooks_enabled=False,
            sync_enabled=False,
            updated_at=now,
        )
        return "applied"
    if topic == v.SHOP_UPDATE:
        currency = parsing.text(payload.get("currency"), 3).upper()
        if len(currency) == 3 and currency.isalpha():
            Store.objects.filter(pk=store.pk).update(currency=currency, updated_at=timezone.now())
        return "applied"
    if topic in v.PRIVACY_TOPICS:
        from apps.shopify import privacy

        privacy.record(store, topic, payload, event)
        return "applied"
    return "unsupported"


IDENTITY_TOPICS = (*v.CUSTOMER_TOPICS, v.CUSTOMER_MERGE, *v.ORDER_TOPICS, v.CUSTOMERS_REDACT)
FINANCIAL_TOPICS = (
    *v.ORDER_TOPICS,
    v.ORDER_DELETE,
    v.TRANSACTION_CREATE,
    v.REFUND_CREATE,
    *v.FULFILLMENT_TOPICS,
)


def process_event(event_id) -> str:
    """Process one stored event. Returns its final status."""
    with transaction.atomic():
        event = (
            WebhookEvent.objects.select_for_update()
            .select_related("store")
            .filter(pk=event_id)
            .first()
        )
        if event is None:
            return ""
        if event.status in (v.E_PROCESSED, v.E_IGNORED):
            return event.status
        now = timezone.now()
        try:
            with transaction.atomic():
                outcome = apply(event.store, event.topic, event.payload or {}, event)
        except Exception as exc:  # recorded with a code; never the payload or a message
            event.attempts += 1
            delay = backoff(event.attempts)
            event.status = v.E_FAILED
            event.last_error = type(exc).__name__[:60]
            event.next_attempt_at = now + delay if delay else None
            event.save(update_fields=["attempts", "status", "last_error", "next_attempt_at"])
            Store.objects.filter(pk=event.store_id).update(
                last_error=event.last_error, last_error_at=now
            )
            logger.warning("Shopify event processing failed (%s)", event.last_error)
            return event.status
        event.attempts += 1
        event.processed_at = now
        event.next_attempt_at = None
        event.last_error = ""
        event.status = v.E_IGNORED if outcome == "unsupported" else v.E_PROCESSED
        event.save(
            update_fields=["attempts", "processed_at", "next_attempt_at", "last_error", "status"]
        )
        topic, status = event.topic, event.status
    if status == v.E_PROCESSED and (topic in IDENTITY_TOPICS or topic in FINANCIAL_TOPICS):
        from apps.shopify import identity

        identity.after_changes()
    return status


def due_events(limit: int = 200):
    return list(
        WebhookEvent.objects.filter(
            status__in=(v.E_RECEIVED, v.E_FAILED), next_attempt_at__lte=timezone.now()
        )
        .order_by("next_attempt_at")
        .values_list("pk", flat=True)[:limit]
    )


def retry_due() -> int:
    count = 0
    for event_id in due_events():
        process_event(event_id)
        count += 1
    return count


def reprocess(event_id, *, actor, context=None) -> str:
    """Super Admin: process a failed event again (its attempts are reset)."""
    with transaction.atomic():
        event = WebhookEvent.objects.select_for_update().filter(pk=event_id).first()
        if event is None:
            raise NotFound()
        if event.status != v.E_FAILED:
            raise NotReprocessable()
        event.attempts = 0
        event.next_attempt_at = timezone.now()
        event.save(update_fields=["attempts", "next_attempt_at"])
        audit.record(
            v.AUDIT_EVENT_REPROCESSED,
            actor=actor,
            target_type="shopify_webhook_event",
            target_id=str(event.pk),
            metadata={"topic": event.topic, "store_id": str(event.store_id)},
            context=context,
        )
    return process_event(event_id)


def purge_payloads() -> int:
    days = activation.payload_retention_days()
    if not days:
        return 0
    cutoff = timezone.now() - timedelta(days=days)
    return WebhookEvent.objects.filter(
        status__in=(v.E_PROCESSED, v.E_IGNORED),
        received_at__lt=cutoff,
        payload_purged_at__isnull=True,
    ).update(payload={}, payload_purged_at=timezone.now())


__all__ = ["Order", "Product", "PrivacyRequest", "receive", "process_event", "reprocess"]
