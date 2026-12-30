"""Store connections managed by Super Admins (B049 §4.1, T037 §5.2). Every change is audited
(metadata without secrets; credentials are never received or stored, only the variable suffix).

A closed store (a former store whose history was imported from its CSV exports) can never be
switched on: its status and switches are refused.

Activation rules: a store can be activated, or its webhooks or synchronisation turned on, only
with the owner's activation approval (apps.shopify.activation). Activating the first store makes
the Shopify channel visible in the channel selector (`crm.source_system.is_active`); the channel
is never hidden again automatically, because Shopify sales stay in the figures.
"""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.errors import Conflict, DomainError, NotFound
from apps.shopify import activation
from apps.shopify import vocabulary as v
from apps.shopify.models import Store

EDITABLE = ("name_ar", "name_en", "currency", "credential_ref")


class ActivationNotApproved(Conflict):
    code = "shopify_activation_not_approved"
    default_message = "Shopify cannot be switched on before the owner's activation approval."


class StoreClosed(Conflict):
    code = "shopify_store_closed"
    default_message = "A closed store keeps its history only and cannot be switched on."


class StoreExists(Conflict):
    code = "shopify_store_exists"
    default_message = "A store with this reference or address already exists."


def _clean(data: dict) -> dict:
    out = {}
    errors = {}
    if "ref" in data:
        out["ref"] = (data.get("ref") or "").strip().lower()
        if not v.STORE_REF_RE.match(out["ref"]):
            errors["ref"] = ["invalid"]
    if "shop_domain" in data:
        out["shop_domain"] = (data.get("shop_domain") or "").strip().lower()
        if not v.SHOP_DOMAIN_RE.match(out["shop_domain"]):
            errors["shop_domain"] = ["invalid"]
    for name in ("name_ar", "name_en"):
        if name in data:
            out[name] = (data.get(name) or "").strip()[:120]
            if not out[name]:
                errors[name] = ["required"]
    if "currency" in data:
        out["currency"] = (data.get("currency") or "").strip().upper()
        if len(out["currency"]) != 3 or not out["currency"].isalpha():
            errors["currency"] = ["invalid"]
    if "credential_ref" in data:
        out["credential_ref"] = (data.get("credential_ref") or "").strip().upper()
        if not v.CREDENTIAL_REF_RE.match(out["credential_ref"]):
            errors["credential_ref"] = ["invalid"]
    if errors:
        raise DomainError(code="validation_error", fields=errors)
    return out


def create_store(data: dict, *, actor, context=None) -> Store:
    values = _clean({k: data.get(k) for k in ("ref", "shop_domain", *EDITABLE)})
    try:
        with transaction.atomic():
            store = Store.objects.create(**values, created_by=actor)
    except IntegrityError:
        raise StoreExists() from None
    audit.record(
        v.AUDIT_STORE_CREATED,
        actor=actor,
        target_type="shopify_store",
        target_id=str(store.pk),
        metadata={"ref": store.ref},
        context=context,
    )
    return store


def update_store(store_id, data: dict, *, actor, context=None) -> Store:
    values = _clean({k: data[k] for k in EDITABLE if k in data})
    with transaction.atomic():
        store = Store.objects.select_for_update().filter(pk=store_id).first()
        if store is None:
            raise NotFound()
        changed = sorted(k for k, value in values.items() if getattr(store, k) != value)
        for name, value in values.items():
            setattr(store, name, value)
        store.updated_at = timezone.now()
        store.save()
        audit.record(
            v.AUDIT_STORE_UPDATED,
            actor=actor,
            target_type="shopify_store",
            target_id=str(store.pk),
            metadata={"fields": changed},
            context=context,
        )
    return store


def _show_channel() -> None:
    from apps.crm.models import SourceSystem

    SourceSystem.objects.filter(code=v.SOURCE, is_active=False).update(is_active=True)
    # A live store: the channel is no longer only the former store's history.
    SourceSystem.objects.filter(code=v.SOURCE, name_en=v.HISTORICAL_CHANNEL_NAME_EN).update(
        name_en=v.LIVE_CHANNEL_NAME, name_ar=v.LIVE_CHANNEL_NAME
    )


def set_switches(
    store_id, *, status=None, webhooks_enabled=None, sync_enabled=None, actor, context=None
) -> Store:
    """Change a store's status and switches. Turning anything on needs the activation approval;
    turning things off never does."""
    if status is not None and status not in (v.STORE_DISABLED, v.STORE_ACTIVE, v.STORE_PAUSED):
        raise DomainError(code="validation_error", fields={"status": ["invalid"]})
    turning_on = status == v.STORE_ACTIVE or webhooks_enabled is True or sync_enabled is True
    if turning_on and not activation.approved():
        raise ActivationNotApproved()
    with transaction.atomic():
        store = Store.objects.select_for_update().filter(pk=store_id).first()
        if store is None:
            raise NotFound()
        if store.status == v.STORE_CLOSED:
            raise StoreClosed()
        before = {
            "status": store.status,
            "webhooks": store.webhooks_enabled,
            "sync": store.sync_enabled,
        }
        if status is not None:
            store.status = status
            if status == v.STORE_ACTIVE:
                store.uninstalled_at = None
        if webhooks_enabled is not None:
            store.webhooks_enabled = webhooks_enabled
        if sync_enabled is not None:
            store.sync_enabled = sync_enabled
        if store.status == v.STORE_DISABLED:
            store.webhooks_enabled = store.sync_enabled = False
        store.updated_at = timezone.now()
        store.save()
        if store.status == v.STORE_ACTIVE:
            _show_channel()
        audit.record(
            v.AUDIT_STORE_STATUS,
            actor=actor,
            target_type="shopify_store",
            target_id=str(store.pk),
            metadata={
                "before": before,
                "after": {
                    "status": store.status,
                    "webhooks": store.webhooks_enabled,
                    "sync": store.sync_enabled,
                },
            },
            context=context,
        )
    return store


class ChangeAlreadyReviewed(Conflict):
    code = "shopify_identity_change_reviewed"
    default_message = "This change has already been reviewed."


def review_identity_change(change_id, outcome: str, *, actor, context=None):
    """Record a staff review of a Shopify identity change (SH-9). The review changes nothing in
    the CRM customer: when staff decide the CRM details must change, they edit the customer
    through the existing customer screens (audited there) and record `crm_updated` here."""
    from apps.shopify.models import IdentityChange

    if outcome not in v.CHANGE_OUTCOMES:
        raise DomainError(code="validation_error", fields={"outcome": ["invalid"]})
    with transaction.atomic():
        change = IdentityChange.objects.select_for_update().filter(pk=change_id).first()
        if change is None:
            raise NotFound()
        if change.status != v.CHANGE_OPEN:
            raise ChangeAlreadyReviewed()
        change.status = v.CHANGE_REVIEWED
        change.outcome = outcome
        change.reviewed_by = actor
        change.reviewed_at = timezone.now()
        change.save(update_fields=["status", "outcome", "reviewed_by", "reviewed_at"])
        audit.record(
            v.AUDIT_IDENTITY_CHANGE_REVIEWED,
            actor=actor,
            target_type="shopify_identity_change",
            target_id=str(change.pk),
            metadata={"rule": change.rule, "outcome": outcome, "customer": str(change.customer_id)},
            context=context,
        )
    return change
