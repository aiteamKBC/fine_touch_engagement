# ruff: noqa: E501, S608  -- SQL text is built from module constants only.
"""Customer merge (B042 §5 / T030 §4, owner prompt "Implement Customer Identity, Lifecycle,
Historical Reconciliation and Customer Merge", 2026-12-28).

Super Admin only (`business.merge_customers`), with a mandatory reason and a preview of both
customers and every affected relationship before confirmation.

What a merge does (all in one transaction):
1. `crm.merge_customers` (crm.0010): copies the merged customer's contact points, addresses and
   external references (website accounts, order and quotation contacts, platform identities) to
   the surviving customer and retires them on the merged one; moves the surviving customer's
   stage forward when the merged one was later; marks the merged customer `merged` (never
   deleted) and writes the append-only `crm.customer_merge` record with both customer IDs.
2. Engagement Center facts with a single row per customer: the acquisition source
   (`business_customer_profile`) is copied to the survivor when the survivor has none.
3. An audit event `business.customer_merged` with both customer IDs, the reason and the counts.

Recovery of an incorrect merge (final B042 owner decision, 2026-12-28) — `reversal_preview` and
`reverse`, Super Admin only, with a mandatory reason, without a database restore:
`crm.unmerge_customers` (crm.0010) makes the merged customer active again, retires the copies the
merge created on the survivor and adds the values back to the restored customer, moves the
external references back (so website sales and quotation requests follow), steps the survivor's
stage back when the merge's own stage change is still its latest one, and writes the append-only
`crm.customer_merge_reversal` record; an audit event `business.customer_merge_reversed` holds both
customer IDs, the merge, the reason and what was restored. Records the read-through showed under
the survivor return to the restored customer by themselves (their customer ID never changed).
Records created on the survivor after the merge stay with the survivor (shown in the preview).

What a merge never does: delete or rewrite a financial or historical record. Historical sales,
native orders, payments, refunds, quotations, reservations, service cases, notes, follow-ups,
call outcomes and interactions keep their original customer ID; every per-customer read
(Customer 360, lists, reports, lifecycle, dashboards through unified.0006) reads the merged
customer's records under the survivor (`apps.crm.selectors.customer_group`). Payment states,
verifications and amounts are untouched.
"""

from __future__ import annotations

import json
from uuid import UUID

from django.db import connection, transaction

from apps.audit import services as audit
from apps.business.models import CustomerProfile
from apps.core.errors import DomainError, NotFound
from apps.core.request_context import RequestContext
from apps.crm import services as crm
from apps.crm import vocabulary as cv
from apps.crm.models import Customer

# Relationship counts shown in the preview and stored in the merge record. Every query takes one
# customer ID (%(id)s). Tables created by migrations not yet applied are skipped (to_regclass).
RELATIONSHIPS: tuple[tuple[str, str, str], ...] = (
    (
        "contact_points",
        "crm.contact_point",
        "SELECT count(*) FROM crm.contact_point WHERE customer_id = %(id)s AND status = 'active'",
    ),
    (
        "addresses",
        "crm.address",
        "SELECT count(*) FROM crm.address WHERE customer_id = %(id)s AND status = 'active'",
    ),
    (
        "website_links",
        "crm.external_reference",
        "SELECT count(*) FROM crm.external_reference WHERE customer_id = %(id)s AND status = 'active'",
    ),
    (
        "historical_sales",
        "sales_history.sale",
        "SELECT count(*) FROM sales_history.sale WHERE customer_id = %(id)s",
    ),
    (
        "website_sales",
        "unified.sale",
        "SELECT count(*) FROM unified.sale WHERE customer_id = %(id)s"
        " AND source_system NOT IN ('historical_import', 'engagement_center')",
    ),
    (
        "native_orders",
        "public.orders_order",
        "SELECT count(*) FROM public.orders_order WHERE customer_id = %(id)s",
    ),
    (
        "quotations",
        "public.orders_quotation",
        "SELECT count(*) FROM public.orders_quotation WHERE customer_id = %(id)s",
    ),
    (
        "reservations",
        "public.orders_reservation",
        "SELECT count(*) FROM public.orders_reservation WHERE customer_id = %(id)s",
    ),
    (
        "service_cases",
        "public.orders_service_case",
        "SELECT count(*) FROM public.orders_service_case WHERE customer_id = %(id)s",
    ),
    (
        "native_payments",
        "public.orders_payment",
        "SELECT count(*) FROM public.orders_payment p JOIN public.orders_order o ON o.id = p.order_id"
        " WHERE o.customer_id = %(id)s",
    ),
    (
        "opportunities",
        "public.leads_opportunity",
        "SELECT count(*) FROM public.leads_opportunity WHERE customer_id = %(id)s",
    ),
    (
        "open_follow_ups",
        "public.leads_opportunity",
        "SELECT count(*) FROM public.leads_opportunity WHERE customer_id = %(id)s"
        " AND follow_up_due_at IS NOT NULL AND follow_up_done_at IS NULL",
    ),
    (
        "call_outcomes",
        "public.calls_calloutcome",
        "SELECT count(*) FROM public.calls_calloutcome WHERE customer_id = %(id)s",
    ),
    (
        "notes",
        "public.business_customer_note",
        "SELECT count(*) FROM public.business_customer_note WHERE customer_id = %(id)s"
        " AND deleted_at IS NULL",
    ),
    (
        "interactions",
        "public.business_customer_interaction",
        "SELECT count(*) FROM public.business_customer_interaction WHERE customer_id = %(id)s",
    ),
    (
        "open_identity_reviews",
        "crm.identity_review",
        "SELECT count(*) FROM crm.identity_review WHERE status = 'open'"
        " AND (customer_id = %(id)s OR candidates ? %(id_text)s)",
    ),
)

_CUSTOMER = """
SELECT c.id, c.customer_type, c.full_name, c.organization_name, c.status, c.lifecycle_stage,
       c.version, c.source_system, c.created_at, c.merged_into_id,
       (SELECT p.value FROM crm.contact_point p WHERE p.customer_id = c.id AND p.kind = 'phone'
           AND p.status = 'active' ORDER BY p.is_primary DESC, p.created_at LIMIT 1) AS primary_phone,
       (SELECT p.value FROM crm.contact_point p WHERE p.customer_id = c.id AND p.kind = 'email'
           AND p.status = 'active' ORDER BY p.is_primary DESC, p.created_at LIMIT 1) AS primary_email
  FROM crm.customer c WHERE c.id = %(id)s"""


def _table_exists(cursor, table: str) -> bool:
    cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [table])
    return bool(cursor.fetchone()[0])


def relationship_counts(customer_id: UUID) -> dict[str, int]:
    counts: dict[str, int] = {}
    params = {"id": str(customer_id), "id_text": str(customer_id)}
    with connection.cursor() as cursor:
        for key, table, sql in RELATIONSHIPS:
            if not _table_exists(cursor, table):
                continue
            cursor.execute(sql, params)
            counts[key] = int(cursor.fetchone()[0])
    return counts


def _customer(customer_id: UUID) -> dict:
    with connection.cursor() as cursor:
        cursor.execute(_CUSTOMER, {"id": str(customer_id)})
        row = cursor.fetchone()
        if row is None:
            raise NotFound(code="customer_not_found")
        names = [d.name for d in cursor.description]
    data = dict(zip(names, row, strict=True))
    data["display_name"] = (
        data["organization_name"] if data["customer_type"] == cv.BUSINESS else data["full_name"]
    )
    return data


def _shared_contacts(source_id: UUID, target_id: UUID) -> dict[str, int]:
    """Contact values both customers list (e-mail addresses can be shared; an active phone number
    never is). Counts only."""
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT a.kind, count(*) FROM crm.contact_point a
                 JOIN crm.contact_point b ON b.kind = a.kind AND b.value = a.value
                WHERE a.customer_id = %s AND b.customer_id = %s
                  AND a.status = 'active' AND b.status = 'active' GROUP BY a.kind""",
            [str(source_id), str(target_id)],
        )
        return {kind: int(n) for kind, n in cursor.fetchall()}


def _website_account_overlap(source_id: UUID, target_id: UUID) -> list[str]:
    """Websites where both customers have a linked customer account (allowed: one person with two
    accounts; shown so staff confirm it is the same person)."""
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT DISTINCT a.system FROM crm.external_reference a
                 JOIN crm.external_reference b ON b.system = a.system
                WHERE a.customer_id = %s AND b.customer_id = %s
                  AND a.reference_type = 'customer_account' AND b.reference_type = 'customer_account'
                  AND a.status = 'active' AND b.status = 'active' ORDER BY 1""",
            [str(source_id), str(target_id)],
        )
        return [row[0] for row in cursor.fetchall()]


def _merge_available() -> bool:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT to_regprocedure("
            "'crm.merge_customers(uuid, uuid, integer, integer, text, jsonb, text, text)') IS NOT NULL"
        )
        return bool(cursor.fetchone()[0])


def preview(source_id: UUID, target_id: UUID) -> dict:
    """Read-only: both customers, every affected relationship, the result and what blocks the
    merge. `blockers` empty → the merge can be confirmed with the returned versions."""
    source = _customer(source_id)
    target = _customer(target_id)
    blockers: list[str] = []
    if str(source_id) == str(target_id):
        blockers.append("same_customer")
    for role, data in (("source", source), ("target", target)):
        if data["status"] == cv.MERGED:
            blockers.append(f"{role}_already_merged")
        elif data["status"] != cv.ACTIVE:
            blockers.append(f"{role}_not_active")
    if not _merge_available():
        blockers.append("merge_not_installed")
    warnings: list[str] = []
    if source["customer_type"] != target["customer_type"]:
        warnings.append("different_customer_type")
    overlap = _website_account_overlap(source_id, target_id)
    if overlap:
        warnings.append("both_have_website_accounts")
    source_counts = relationship_counts(source_id)
    target_counts = relationship_counts(target_id)
    if source_counts.get("open_identity_reviews"):
        warnings.append("open_identity_reviews")
    stages = cv.LIFECYCLE_STAGES
    resulting_stage = max((source["lifecycle_stage"], target["lifecycle_stage"]), key=stages.index)
    return {
        "source": {**source, "relationships": source_counts},
        "target": {**target, "relationships": target_counts},
        "shared_contacts": _shared_contacts(source_id, target_id),
        "website_account_overlap": overlap,
        "resulting_stage": resulting_stage,
        "blockers": blockers,
        "warnings": warnings,
    }


def validate_reason(reason: str) -> str:
    reason = (reason or "").strip()
    if len(reason) < cv.MERGE_REASON_MIN:
        raise DomainError(code="reason_required", fields={"reason": ["reason_required"]})
    if len(reason) > cv.MERGE_REASON_MAX:
        raise DomainError(code="too_long", fields={"reason": [str(cv.MERGE_REASON_MAX)]})
    return reason


def merge(
    source_id: UUID,
    target_id: UUID,
    *,
    source_version: int,
    target_version: int,
    reason: str,
    actor,
    context: RequestContext | None = None,
) -> dict:
    """Merge `source` into `target` after the preview (versions guard against changes since)."""
    reason = validate_reason(reason)
    check = preview(source_id, target_id)
    if check["blockers"]:
        raise DomainError(code=check["blockers"][0], fields={"merge": check["blockers"]})
    related = {
        "source": check["source"]["relationships"],
        "target": check["target"]["relationships"],
    }
    with transaction.atomic():
        merge_id = crm.merge_customers(
            source_id,
            target_id,
            source_version=source_version,
            target_version=target_version,
            reason=reason,
            related=related,
            actor=actor,
            context=context,
        )
        profile_copied = _copy_profile(source_id, target_id, actor=actor)
        audit.record(
            "business.customer_merged",
            actor=actor,
            target_type="crm.customer",
            target_id=str(target_id),
            context=context,
            metadata={
                "merge_id": str(merge_id),
                "merged_customer_id": str(source_id),
                "surviving_customer_id": str(target_id),
                "reason": reason,
                "relationships": related,
                "acquisition_source_copied": profile_copied,
            },
        )
        transaction.on_commit(lambda: _after_merge(target_id))
    return {
        "merge_id": merge_id,
        "surviving_customer_id": target_id,
        "merged_customer_id": source_id,
    }


def _copy_profile(source_id: UUID, target_id: UUID, *, actor) -> bool:
    """The acquisition source (one row per customer) follows to the survivor when the survivor
    has none; the merged customer's row is kept unchanged."""
    with connection.cursor() as cursor:
        if not _table_exists(cursor, "public.business_customer_profile"):
            return False
    source = CustomerProfile.objects.filter(customer_id=source_id).first()
    if source is None or not source.acquisition_channel:
        return False
    if CustomerProfile.objects.filter(customer_id=target_id).exists():
        return False
    CustomerProfile.objects.create(
        customer_id=target_id,
        acquisition_channel=source.acquisition_channel,
        acquisition_note=source.acquisition_note,
        updated_by=actor,
    )
    return True


def _after_merge(target_id: UUID) -> None:
    """Recompute the survivor's purchase stage from the combined records (forward only; inactive
    until the lifecycle is activated)."""
    from apps.business import lifecycle

    lifecycle.qualify_safely(customer_ids=[target_id])


def merge_history(customer_id: UUID) -> list[dict]:
    """Merges involving this customer (as merged or surviving customer), newest first, with their
    reversal when one exists."""
    with connection.cursor() as cursor:
        if not _table_exists(cursor, "crm.customer_merge"):
            return []
        reversal = _table_exists(cursor, "crm.customer_merge_reversal")
        reversal_columns = (
            "r.reversed_at, r.reason AS reversal_reason"
            if reversal
            else "NULL::timestamptz AS reversed_at, NULL::text AS reversal_reason"
        )
        reversal_join = (
            "LEFT JOIN crm.customer_merge_reversal r ON r.merge_id = m.id" if reversal else ""
        )
        cursor.execute(
            f"""SELECT m.id, m.source_customer_id, m.target_customer_id, m.reason,
                      m.moved - 'contact_pairs' - 'address_pairs' - 'reference_pairs' - 'repointed_ids'
                        AS moved,
                      m.actor_reference, m.merged_at, {reversal_columns},
                      CASE WHEN s.customer_type = 'business' THEN s.organization_name ELSE s.full_name END
                        AS source_name,
                      CASE WHEN t.customer_type = 'business' THEN t.organization_name ELSE t.full_name END
                        AS target_name
                 FROM crm.customer_merge m
                 JOIN crm.customer s ON s.id = m.source_customer_id
                 JOIN crm.customer t ON t.id = m.target_customer_id
                 {reversal_join}
                WHERE m.source_customer_id = %(id)s OR m.target_customer_id = %(id)s
                ORDER BY m.merged_at DESC""",
            {"id": str(customer_id)},
        )
        names = [d.name for d in cursor.description]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def is_merged(customer_id: UUID) -> bool:
    return Customer.objects.filter(pk=customer_id, status=cv.MERGED).exists()


# --- Recovery of an incorrect merge (final B042 owner decision, 2026-12-28) --------------------
UNMERGE_SIGNATURE = "crm.unmerge_customers(uuid, integer, integer, text, text, text)"

_MERGE = """
SELECT m.id, m.source_customer_id, m.target_customer_id, m.reason, m.moved, m.merged_at
  FROM crm.customer_merge m WHERE m.id = %(id)s"""


def _unmerge_available() -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regprocedure(%s) IS NOT NULL", [UNMERGE_SIGNATURE])
        return bool(cursor.fetchone()[0])


def _ids(pairs, key: str) -> list[str]:
    return [str(p[key]) for p in pairs or [] if p.get(key)]


def _merge_record(merge_id: UUID) -> tuple[dict, bool]:
    """The merge row and whether it was already reversed (NotFound when there is none)."""
    with connection.cursor() as cursor:
        if not _table_exists(cursor, "crm.customer_merge"):
            raise NotFound(code="merge_not_found")
        cursor.execute(_MERGE, {"id": str(merge_id)})
        row = cursor.fetchone()
        if row is None:
            raise NotFound(code="merge_not_found")
        names = [d.name for d in cursor.description]
        record = dict(zip(names, row, strict=True))
        # jsonb read through a raw cursor arrives as text: decode it (the reversal preview and
        # the reversal read it as a mapping; final release validation 2026-12-30).
        if isinstance(record.get("moved"), str):
            record["moved"] = json.loads(record["moved"])
        reversed_already = False
        if _table_exists(cursor, "crm.customer_merge_reversal"):
            cursor.execute(
                "SELECT 1 FROM crm.customer_merge_reversal WHERE merge_id = %s", [str(merge_id)]
            )
            reversed_already = cursor.fetchone() is not None
    return record, reversed_already


def _reversal_state(record: dict, source: dict, target: dict) -> dict:
    """Read-only facts the reversal depends on: which copies are still active, phones another
    customer holds by now, links added to the survivor after the merge, and whether the merge's
    own stage change is still the survivor's latest one."""
    moved = record["moved"] or {}
    contact_pairs = moved.get("contact_pairs") or []
    copies = (
        _ids(contact_pairs, "to")
        + _ids(moved.get("address_pairs"), "to")
        + _ids(moved.get("reference_pairs"), "to")
    )
    with connection.cursor() as cursor:
        active_copies: set[str] = set()
        if copies:
            cursor.execute(
                """SELECT id::text FROM crm.contact_point WHERE id::text = ANY(%(ids)s) AND status = 'active'
                   UNION ALL
                   SELECT id::text FROM crm.address WHERE id::text = ANY(%(ids)s) AND status = 'active'
                   UNION ALL
                   SELECT id::text FROM crm.external_reference WHERE id::text = ANY(%(ids)s) AND status = 'active'""",
                {"ids": copies},
            )
            active_copies = {r[0] for r in cursor.fetchall()}
        cursor.execute(
            """SELECT count(*) FROM crm.contact_point o
                JOIN crm.contact_point x ON x.kind = 'phone' AND x.value = o.value AND x.status = 'active'
               WHERE o.id::text = ANY(%(from)s) AND o.kind = 'phone'
                 AND NOT (x.id::text = ANY(%(copies)s))""",
            {"from": _ids(contact_pairs, "from"), "copies": list(active_copies)},
        )
        phones_in_use = int(cursor.fetchone()[0])
        cursor.execute(
            """SELECT count(*) FROM crm.external_reference x
                WHERE x.customer_id = %(t)s AND x.status = 'active' AND x.linked_at > %(at)s
                  AND NOT (x.id::text = ANY(%(copies)s))""",
            {"t": str(target["id"]), "at": record["merged_at"], "copies": copies},
        )
        links_after = int(cursor.fetchone()[0])
        last = None
        if moved.get("lifecycle_from") != moved.get("lifecycle_to"):
            cursor.execute(
                """SELECT reason, evidence_reference, from_stage, to_stage
                     FROM crm.lifecycle_transition WHERE customer_id = %s ORDER BY id DESC LIMIT 1""",
                [str(target["id"])],
            )
            last = cursor.fetchone()
    stage_reverts = bool(
        last
        and last[0] == cv.LIFECYCLE_REASON_MERGE
        and last[1] == f"merge:{source['id']}"
        and last[2] == moved.get("lifecycle_from")
        and last[3] == target["lifecycle_stage"]
    )
    return {
        "active_copies": active_copies,
        "phones_in_use": phones_in_use,
        "links_added_after_merge": links_after,
        "stage_reverts": stage_reverts,
    }


def reversal_preview(merge_id: UUID) -> dict:
    """Read-only: the merge, both customers as they are now, what the reversal restores, what it
    cannot restore, and what blocks it. `blockers` empty → `reverse` accepts the returned
    versions."""
    record, reversed_already = _merge_record(merge_id)
    moved = record["moved"] or {}
    source = _customer(record["source_customer_id"])
    target = _customer(record["target_customer_id"])
    blockers: list[str] = []
    if reversed_already:
        blockers.append("merge_already_reversed")
    if source["status"] != cv.MERGED or str(source["merged_into_id"]) != str(target["id"]):
        blockers.append("merge_not_current")
    if target["status"] != cv.ACTIVE:
        blockers.append("target_not_active")
    if not _unmerge_available():
        blockers.append("unmerge_not_installed")
    state = _reversal_state(record, source, target)
    if state["phones_in_use"]:
        blockers.append("contact_in_use")
    active = state["active_copies"]

    def restorable(pairs, *, without_copy_counts=False):
        return sum(
            1
            for pair in pairs
            if (pair.get("to") is None and without_copy_counts)
            or (pair.get("to") and str(pair["to"]) in active)
        )

    contact_pairs = moved.get("contact_pairs") or []
    address_pairs = moved.get("address_pairs") or []
    reference_pairs = moved.get("reference_pairs") or []
    restores = {
        "contact_points": restorable(contact_pairs, without_copy_counts=True),
        "addresses": restorable(address_pairs),
        "website_links": restorable(reference_pairs),
    }
    not_restored = {
        "contact_points": len(contact_pairs) - restores["contact_points"],
        "addresses": len(address_pairs) - restores["addresses"],
        "website_links": len(reference_pairs) - restores["website_links"],
    }
    warnings: list[str] = []
    if any(not_restored.values()):
        warnings.append("copies_removed_since_merge")
    if state["links_added_after_merge"]:
        warnings.append("links_added_after_merge")
    if moved.get("lifecycle_from") != moved.get("lifecycle_to") and not state["stage_reverts"]:
        warnings.append("stage_kept")
    return {
        "merge": {
            "id": record["id"],
            "reason": record["reason"],
            "merged_at": record["merged_at"],
            "lifecycle_from": moved.get("lifecycle_from"),
            "lifecycle_to": moved.get("lifecycle_to"),
        },
        "source": source,
        "target": target,
        "restores": restores,
        "not_restored": not_restored,
        "links_added_after_merge": state["links_added_after_merge"],
        "stage_reverts": state["stage_reverts"],
        "blockers": blockers,
        "warnings": warnings,
    }


def reverse(
    merge_id: UUID,
    *,
    source_version: int,
    target_version: int,
    reason: str,
    actor,
    context: RequestContext | None = None,
) -> dict:
    """Reverse an incorrect merge after the reversal preview (versions guard against changes)."""
    reason = validate_reason(reason)
    check = reversal_preview(merge_id)
    if check["blockers"]:
        raise DomainError(code=check["blockers"][0], fields={"reversal": check["blockers"]})
    source_id = check["source"]["id"]
    target_id = check["target"]["id"]
    with transaction.atomic():
        reversal_id = crm.unmerge_customers(
            merge_id,
            source_version=source_version,
            target_version=target_version,
            reason=reason,
            actor=actor,
            context=context,
        )
        audit.record(
            "business.customer_merge_reversed",
            actor=actor,
            target_type="crm.customer",
            target_id=str(source_id),
            context=context,
            metadata={
                "merge_id": str(merge_id),
                "reversal_id": str(reversal_id),
                "restored_customer_id": str(source_id),
                "surviving_customer_id": str(target_id),
                "reason": reason,
                "restores": check["restores"],
                "not_restored": check["not_restored"],
                "stage_reverts": check["stage_reverts"],
            },
        )
        transaction.on_commit(lambda: _after_merge(source_id))
        transaction.on_commit(lambda: _after_merge(target_id))
    return {
        "reversal_id": reversal_id,
        "merge_id": merge_id,
        "restored_customer_id": source_id,
        "surviving_customer_id": target_id,
    }
