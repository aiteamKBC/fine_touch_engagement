"""Shopify identities → CRM customers (B049 §4.3, T037 §5.6).

Shopify customers and guest-order contacts are resolved by the existing channel identity rules
(`apps.channel_sync.identity`, B040 D3 as revised by B042): same decisions, same review queue,
same staff screens. Shopify is an explicit-only source there, so website cycles never touch it.

Later changes (SH-9, decided 2026-12-30): once linked, a Shopify identity is observed on every
run against its baseline (`shopify_identity_baseline`, keyed hashes only). A changed name, phone
or email opens one `shopify_identity_change` per field and observed value, with the website
channels' rules (`channel_<field>_changed`, or `..._on_other_customer` when the new phone or email
belongs to another active customer). A Shopify customer deleted at Shopify is recorded once.
Nothing is applied: the CRM customer, its contacts, its links and the historical records are never
rewritten, and no customer is created. Staff review each change.

After changes the existing lifecycle evaluation runs for Shopify purchases (inactive until the
lifecycle is activated). Failures are logged and retried on the next change or reconciliation.
"""

from __future__ import annotations

import logging
from collections import Counter

from django.db import connection, transaction
from django.utils import timezone

from apps.shopify import vocabulary as v

logger = logging.getLogger(__name__)
CUSTOMER = "customer_account"


def resolve() -> Counter:
    from apps.channel_sync import identity

    return identity.resolve(v.SOURCE)


def preview() -> Counter:
    from apps.channel_sync import identity

    return identity.preview(v.SOURCE)


def _store_ids() -> dict[str, object]:
    from apps.shopify.models import Store

    return dict(Store.objects.values_list("ref", "pk"))


def _customer_states(keys: list[str]) -> dict[str, str]:
    """`removed`, `redacted` or `live` for Shopify customer rows (absent keys are omitted)."""
    if not keys:
        return {}
    with connection.cursor() as cur:
        cur.execute(
            "SELECT key, CASE WHEN redacted_at IS NOT NULL THEN 'redacted'"
            " WHEN removed_at IS NOT NULL THEN 'removed' ELSE 'live' END"
            " FROM src_shopify.customer WHERE key = ANY(%s)",
            [keys],
        )
        return dict(cur.fetchall())


def _record_change(*, store_id, ref_type, external_id, customer_id, fact) -> bool:
    from apps.shopify.models import IdentityChange

    _, created = IdentityChange.objects.get_or_create(
        reference_type=ref_type,
        external_id=external_id,
        field_name=fact["field_name"],
        source_value_hash=fact["source_hash"],
        status=v.CHANGE_OPEN,
        defaults={
            "store_id": store_id,
            "customer_id": customer_id,
            "rule": fact["rule"],
            "crm_value_hash": fact["crm_hash"],
        },
    )
    return created


def _save_baseline(identity, customer_id, store_id) -> None:
    from apps.channel_sync.identity import identity_hashes
    from apps.shopify.models import IdentityBaseline

    hashes = identity_hashes(identity)
    IdentityBaseline.objects.update_or_create(
        reference_type=identity.reference_type,
        external_id=identity.external_id,
        defaults={
            "store_id": store_id,
            "customer_id": customer_id,
            "name_hash": hashes["name"],
            "phone_hash": hashes["phone"],
            "email_hash": hashes["email"],
            "observed_at": timezone.now(),
        },
    )


def _record_deletion(*, store_id, ext_id, customer_id) -> bool:
    from apps.shopify.models import IdentityChange

    if IdentityChange.objects.filter(
        reference_type=CUSTOMER, external_id=ext_id, rule=v.CHANGE_RULE_DELETED
    ).exists():
        return False  # recorded once per account, whatever staff later did with it
    fact = {"field_name": "*", "rule": v.CHANGE_RULE_DELETED, "crm_hash": "", "source_hash": ""}
    return _record_change(
        store_id=store_id,
        ref_type=CUSTOMER,
        external_id=ext_id,
        customer_id=customer_id,
        fact=fact,
    )


def detect_changes() -> Counter:
    """Observe every active Shopify link once. Idempotent: an unchanged identity does nothing; a
    change opens one record per field and observed value and is never applied."""
    from apps.channel_sync import identity as rules
    from apps.crm import vocabulary as cv
    from apps.crm.models import ExternalReference
    from apps.shopify.models import IdentityBaseline

    outcome: Counter = Counter()
    stores = _store_ids()
    live = rules.live_identities(v.SOURCE)
    links = list(
        ExternalReference.objects.filter(status=cv.ACTIVE, system=v.SOURCE).values_list(
            "reference_type", "external_id", "customer_id"
        )
    )
    baselines = {(b.reference_type, b.external_id): b for b in IdentityBaseline.objects.all()}
    unseen = [e for (r, e, _) in links if r == CUSTOMER and (v.SOURCE, r, e) not in live]
    states = _customer_states(unseen)
    for ref_type, ext_id, customer_id in links:
        store_id = stores.get(ext_id.split(":", 1)[0])
        if store_id is None:
            outcome["unknown_store"] += 1
            continue
        identity = live.get((v.SOURCE, ref_type, ext_id))
        if identity is None:
            state = states.get(ext_id) if ref_type == CUSTOMER else None
            if state == "removed":
                recorded = _record_deletion(
                    store_id=store_id, ext_id=ext_id, customer_id=customer_id
                )
                outcome["deleted_recorded" if recorded else "deleted_link_kept"] += 1
            elif state == "redacted":
                outcome["redacted_link_kept"] += 1  # privacy redaction: never a conflict
            else:
                outcome["not_observed_link_kept"] += 1  # e.g. a guest order later given an account
            continue
        baseline = baselines.get((ref_type, ext_id))
        if baseline is None or baseline.customer_id != customer_id:
            _save_baseline(identity, customer_id, store_id)  # first observation, or after a merge
            outcome["baseline_recorded"] += 1
            continue
        current = rules.identity_hashes(identity)
        changed = rules.changed_identity_fields(current, baseline)
        if not changed:
            outcome["unchanged"] += 1
            continue
        with transaction.atomic():
            for fact in rules.assess_changes(identity, customer_id, changed):
                if _record_change(
                    store_id=store_id,
                    ref_type=ref_type,
                    external_id=ext_id,
                    customer_id=customer_id,
                    fact=fact,
                ):
                    outcome[f"change:{fact['field_name']}"] += 1
            _save_baseline(identity, customer_id, store_id)
    return outcome


def after_changes() -> Counter:
    from apps.business import lifecycle

    outcome: Counter = Counter()
    try:
        outcome.update(resolve())
    except Exception as exc:  # recomputed next time: nothing is lost
        logger.warning("Shopify identity resolution failed: %s", type(exc).__name__)
        outcome["identity_failed"] += 1
    try:
        outcome.update({f"changes:{k}": n for k, n in detect_changes().items()})
    except Exception as exc:  # observed again on the next run: nothing is lost
        logger.warning("Shopify identity change detection failed: %s", type(exc).__name__)
        outcome["changes_failed"] += 1
    outcome.update(
        {f"lifecycle:{k}": n for k, n in lifecycle.qualify_safely(channel=v.SOURCE).items()}
    )
    return outcome
