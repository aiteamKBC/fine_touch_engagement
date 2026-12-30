"""Shopify privacy webhooks (T037 §5.4; Shopify's mandatory compliance topics).

- customers/redact: the person's personal fields are blanked in the store's copy at once
  (amounts, statuses and dates of orders are business records and stay), and the request is
  recorded as completed. CRM customers are never deleted or changed here: a linked CRM customer
  is a separate record under the CRM's own rules (B025, SH-3 open).
- shop/redact: every person's details of the store are blanked; recorded as completed.
- customers/data_request: recorded as open for staff, who answer the store owner outside the
  system and then mark it completed (audited).
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.errors import Conflict, NotFound
from apps.shopify import ingest, parsing
from apps.shopify import vocabulary as v
from apps.shopify.models import PrivacyRequest

KIND_OF_TOPIC = {
    v.CUSTOMERS_DATA_REQUEST: "customers_data_request",
    v.CUSTOMERS_REDACT: "customers_redact",
    v.SHOP_REDACT: "shop_redact",
}


class AlreadyCompleted(Conflict):
    code = "privacy_request_completed"
    default_message = "This request is already completed."


def record(store, topic: str, payload: dict, event=None) -> PrivacyRequest:
    kind = KIND_OF_TOPIC[topic]
    customer = payload.get("customer") or {}
    customer_id = parsing.gid_id(customer.get("id"))
    orders = [
        parsing.gid_id(o)
        for o in payload.get("orders_to_redact") or payload.get("orders_requested") or []
    ]
    orders = [o for o in orders if o is not None][:500]
    request = PrivacyRequest.objects.create(
        store=store,
        kind=kind,
        shopify_customer_id=customer_id,
        orders_requested=orders,
        event=event,
    )
    if kind == "customers_redact":
        request.redacted_records = ingest.redact_customer(store, customer_id, orders)
    elif kind == "shop_redact":
        request.redacted_records = ingest.redact_shop(store)
    if kind != "customers_data_request":
        request.status = v.PRIVACY_COMPLETED
        request.completed_at = timezone.now()
    request.save()
    return request


def complete(request_id, *, actor, context=None) -> PrivacyRequest:
    with transaction.atomic():
        request = PrivacyRequest.objects.select_for_update().filter(pk=request_id).first()
        if request is None:
            raise NotFound()
        if request.status == v.PRIVACY_COMPLETED:
            raise AlreadyCompleted()
        request.status = v.PRIVACY_COMPLETED
        request.completed_at = timezone.now()
        request.completed_by = actor
        request.save(update_fields=["status", "completed_at", "completed_by"])
        audit.record(
            v.AUDIT_PRIVACY_COMPLETED,
            actor=actor,
            target_type="shopify_privacy_request",
            target_id=str(request.pk),
            metadata={"kind": request.kind, "store_id": str(request.store_id)},
            context=context,
        )
    return request
