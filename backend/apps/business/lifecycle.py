# ruff: noqa: E501, S608
"""Website purchase stages of the customer lifecycle (owner decision 2026-12-16; B036 item 10,
B040 §15a). Approved rules:

- A qualifying purchase is a confirmed sale (Option A for website orders: delivered and not
  returned, whatever the payment status; B039 for historical sales) linked to a CRM customer, not
  under an open suspected-test review, not a confirmed test record and not removed at the source
  (finance: `is_qualifying_purchase`). Cancelled, returned, confirmed-test and unresolved
  suspected-test orders never qualify.
- One qualifying purchase → `customer`; two or more distinct purchases (distinct sale records)
  → `repeat_customer`. Historical purchases count towards the total, so a customer with one
  historical purchase and one website purchase is a repeat customer.
- The count is recomputed from the records every time, never incremented: repeated
  synchronisation, replayed events and repeated updates cannot count a purchase twice.
- Forward only (crm.record_channel_purchase, crm.0008): a later cancellation, return or review
  decision never downgrades a stage; the difference is reported (`lifecycle_check`) for staff.
- Lead and prospect rules and the historical (B039) stages are unchanged: only customers with at
  least one qualifying website purchase are processed here.

Activation: the database operation (migration crm.0008, prepared, not applied) and the setting
CRM_CHANNEL_LIFECYCLE_ENABLED. Until both are in place `qualify` evaluates and writes nothing,
so production customer records are untouched. Existing orders are covered automatically once
their identity and test-record reviews are resolved (the next evaluation counts them); a
one-time evaluation of all customers is `manage.py channel_lifecycle --apply` (owner-approved run).
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass

from django.conf import settings
from django.db import connection

from apps.business import finance
from apps.crm import services as crm_services
from apps.crm import vocabulary as cv

logger = logging.getLogger(__name__)

STAGE_RANK = {stage: rank for rank, stage in enumerate(cv.LIFECYCLE_STAGES)}
OPERATION_SIGNATURE = "crm.record_channel_purchase(uuid, integer, text, text, text)"


def target_stage(purchases: int) -> str | None:
    """The purchase stage supported by this many distinct qualifying purchases."""
    if purchases >= 2:
        return cv.STAGE_REPEAT_CUSTOMER
    if purchases == 1:
        return cv.STAGE_CUSTOMER
    return None


def needs_advance(current: str, target: str | None) -> bool:
    """Forward only: a stage is set only when it is later than the current one."""
    return target is not None and STAGE_RANK[target] > STAGE_RANK.get(current, 0)


def supported(current: str, target: str | None) -> bool:
    """False when the current purchase stage is no longer backed by qualifying purchases (for
    example after a cancellation or return): reported, never downgraded."""
    if current not in cv.PURCHASE_STAGES:
        return True
    return target is not None and STAGE_RANK[target] >= STAGE_RANK[current]


@dataclass(frozen=True)
class Evaluation:
    customer_id: object
    current_stage: str
    status: str
    purchases: int
    website_purchases: int
    evidence_reference: str | None

    @property
    def target(self) -> str | None:
        return target_stage(self.purchases)

    @property
    def action(self) -> str:
        if self.status == cv.MERGED:
            return "skip_merged"
        return "advance" if needs_advance(self.current_stage, self.target) else "none"


_QUALIFYING = f"""
  WITH q AS (
    SELECT s.customer_id, s.sale_key, s.source_system, s.channel_code, s.sale_at, s.sale_date
      FROM {finance.facts_sql()} s
     WHERE s.is_qualifying_purchase AND NOT s.is_test AND s.removed_at_source IS NULL
  )
  SELECT q.customer_id, c.lifecycle_stage, c.status,
         count(DISTINCT q.sale_key)::int AS purchases,
         (count(DISTINCT q.sale_key) FILTER (WHERE q.source_system <> '{finance.HISTORICAL}'))::int AS website_purchases,
         (array_agg(q.sale_key ORDER BY q.sale_at DESC NULLS LAST, q.sale_date DESC NULLS LAST, q.sale_key DESC)
            FILTER (WHERE q.source_system <> '{finance.HISTORICAL}'))[1] AS evidence_reference
    FROM q JOIN crm.customer c ON c.id = q.customer_id
   WHERE (%(customers)s::uuid[] IS NULL OR q.customer_id = ANY (%(customers)s::uuid[]))
   GROUP BY q.customer_id, c.lifecycle_stage, c.status
  HAVING count(*) FILTER (WHERE q.source_system <> '{finance.HISTORICAL}'
                            AND (%(channel)s::text IS NULL OR q.channel_code = %(channel)s::text)) > 0
   ORDER BY q.customer_id"""


def evaluate(*, customer_ids=None, channel: str | None = None) -> list[Evaluation]:
    """Read-only: customers with at least one qualifying website purchase (in `channel` if given),
    their distinct qualifying purchases and the stage those purchases support."""
    ids = [str(c) for c in customer_ids] if customer_ids is not None else None
    if ids == []:
        return []
    with connection.cursor() as cur:
        cur.execute(_QUALIFYING, {"customers": ids, "channel": channel})
        return [
            Evaluation(
                customer_id=row[0],
                current_stage=row[1],
                status=row[2],
                purchases=row[3],
                website_purchases=row[4],
                evidence_reference=row[5],
            )
            for row in cur.fetchall()
        ]


def operation_installed() -> bool:
    with connection.cursor() as cur:
        cur.execute("SELECT to_regprocedure(%s) IS NOT NULL", [OPERATION_SIGNATURE])
        return bool(cur.fetchone()[0])


def is_active() -> bool:
    """Both activation requirements: the setting and the database operation (crm.0008)."""
    return bool(getattr(settings, "CRM_CHANNEL_LIFECYCLE_ENABLED", False)) and operation_installed()


def qualify(*, customer_ids=None, channel: str | None = None, actor=None) -> Counter:
    """Advance the customers whose qualifying website purchases support a later stage.

    Idempotent (recomputed from the records; the operation is forward only). Inactive until both
    activation requirements are met: then it only counts what it would do (`inactive:<action>`)."""
    outcome: Counter = Counter()
    evaluations = evaluate(customer_ids=customer_ids, channel=channel)
    if not is_active():
        for item in evaluations:
            outcome[f"inactive:{item.action}"] += 1
        return outcome
    for item in evaluations:
        if item.action != "advance":
            outcome[item.action] += 1
            continue
        crm_services.record_channel_purchase(
            item.customer_id,
            qualifying_purchases=item.purchases,
            evidence_reference=item.evidence_reference,
            actor=actor,
        )
        outcome[f"advanced:{item.target}"] += 1
    return outcome


def qualify_safely(**kwargs) -> Counter:
    """`qualify` for automatic callers (synchronisation cycles, review decisions): a failure is
    logged and retried by the next evaluation, never raised into the caller's work."""
    try:
        return qualify(**kwargs)
    except Exception as exc:  # recomputed next time: nothing is lost
        logger.warning("Website lifecycle qualification failed: %s", type(exc).__name__)
        return Counter({"failed": 1})


def lifecycle_check(customer_id) -> dict:
    """Read-only, for the customer profile: qualifying purchases (all sources), the stage they
    support and whether the current stage is still backed by them (never downgraded)."""
    with connection.cursor() as cur:
        cur.execute(
            f"""SELECT c.lifecycle_stage,
                       (SELECT count(DISTINCT s.sale_key) FROM {finance.facts_sql()} s
                         WHERE s.customer_id = c.id AND s.is_qualifying_purchase AND NOT s.is_test
                           AND s.removed_at_source IS NULL)::int,
                       (SELECT count(DISTINCT s.sale_key) FROM {finance.facts_sql()} s
                         WHERE s.customer_id = c.id AND s.is_qualifying_purchase AND NOT s.is_test
                           AND s.removed_at_source IS NULL AND s.source_system <> '{finance.HISTORICAL}')::int
                  FROM crm.customer c WHERE c.id = %s""",
            [customer_id],
        )
        row = cur.fetchone()
    if row is None:
        return {}
    current, purchases, website = row
    target = target_stage(purchases)
    return {
        "qualifying_purchases": purchases,
        "website_qualifying_purchases": website,
        "supported_stage": target,
        "consistent": supported(current, target),
        "pending_stage": target if needs_advance(current, target) else None,
        "automatic_updates_active": is_active(),
    }
