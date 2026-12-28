# ruff: noqa: E501, S608
"""Purchase stages of the customer lifecycle (owner decisions 2026-12-16 and 2026-12-28; B036 item
10, B040 §15a, B042 §2). Approved rules:

B042 §2 (2026-12-28) makes the rule identical for website, native and historical sales: a
purchase is `finance.is_purchase` — a completed and confirmed sale linked to the customer,
whatever its payment status (payment classification is separate and never changes here). The
former historical rule (only *paid* historical sales promoted a customer, crm.0005) is replaced:
historical-only customers are evaluated too, with a historical sale as evidence (crm.0010).
Everything below still applies.

- A qualifying purchase is a confirmed sale (Option A for website orders: delivered and not
  returned, whatever the payment status; B039 for historical sales) linked to a CRM customer, not
  under an open suspected-test review and not a confirmed test record (finance:
  `is_qualifying_purchase`). Cancelled, returned, confirmed-test and unresolved suspected-test
  orders never qualify. A purchase removed at the source still counts (retention policy
  2026-12-18): deleting a website account or order never lowers the purchase count.
- One qualifying purchase → `customer`; two or more distinct purchases (distinct sale records)
  → `repeat_customer`. Historical purchases count towards the total, so a customer with one
  historical purchase and one website purchase is a repeat customer.
- The count is recomputed from the records every time, never incremented: repeated
  synchronisation, replayed events and repeated updates cannot count a purchase twice.
- Forward only (crm.record_channel_purchase, crm.0008): a later cancellation, return or review
  decision never downgrades a stage; the difference is reported (`lifecycle_check`) for staff.
- Lead and prospect rules and the historical (B039) stages are unchanged: only customers with at
  least one qualifying website purchase are processed here.

Activation: the database operations (crm.0008 is applied; crm.0010, which accepts historical
evidence, is prepared) and the setting CRM_CHANNEL_LIFECYCLE_ENABLED. Until all are in place
`qualify` evaluates and writes nothing, so production customer records are untouched. Existing orders are covered automatically once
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
# crm.0010: the same operation also accepts historical evidence; its presence is checked through
# the merge operation created by the same migration.
EVIDENCE_SIGNATURE = "crm.merge_customers(uuid, uuid, integer, integer, text, jsonb, text, text)"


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
     WHERE s.is_purchase AND NOT s.is_test
  )
  SELECT q.customer_id, c.lifecycle_stage, c.status,
         count(DISTINCT q.sale_key)::int AS purchases,
         (count(DISTINCT q.sale_key) FILTER (WHERE q.source_system <> '{finance.HISTORICAL}'))::int AS website_purchases,
         (array_agg(q.sale_key ORDER BY coalesce(q.sale_at, q.sale_date::timestamp AT TIME ZONE 'Africa/Cairo') DESC NULLS LAST,
                    q.sale_key DESC))[1] AS evidence_reference
    FROM q JOIN crm.customer c ON c.id = q.customer_id
   WHERE (%(customers)s::uuid[] IS NULL OR q.customer_id = ANY (%(customers)s::uuid[]))
   GROUP BY q.customer_id, c.lifecycle_stage, c.status
  HAVING %(channel)s::text IS NULL
      OR count(*) FILTER (WHERE q.channel_code = %(channel)s::text) > 0
   ORDER BY q.customer_id"""


def evaluate(*, customer_ids=None, channel: str | None = None) -> list[Evaluation]:
    """Read-only: customers with at least one purchase (website, native or historical; in
    `channel` if given), their distinct purchases and the stage those purchases support.
    `website_purchases` counts the non-historical ones (website and native)."""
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


def evidence_installed() -> bool:
    """crm.0010: historical sales accepted as evidence."""
    with connection.cursor() as cur:
        cur.execute("SELECT to_regprocedure(%s) IS NOT NULL", [EVIDENCE_SIGNATURE])
        return bool(cur.fetchone()[0])


def is_active() -> bool:
    """Every activation requirement: the setting and the database operations (crm.0008 and
    crm.0010)."""
    return (
        bool(getattr(settings, "CRM_CHANNEL_LIFECYCLE_ENABLED", False))
        and operation_installed()
        and evidence_installed()
    )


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
    """`qualify` for automatic callers (synchronisation cycles, review decisions, merges): a failure is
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
                         WHERE s.customer_id = c.id AND s.is_purchase AND NOT s.is_test)::int,
                       (SELECT count(DISTINCT s.sale_key) FROM {finance.facts_sql()} s
                         WHERE s.customer_id = c.id AND s.is_purchase AND NOT s.is_test
                           AND s.source_system <> '{finance.HISTORICAL}')::int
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


# --- Reconciliation report (B042 §3; read-only) -------------------------------------------------
_PURCHASE_TOTALS = f"""
  SELECT s.source_system,
         coalesce(s.source_payment_status, s.payment_status, 'unknown') AS payment_evidence,
         s.financial_class,
         count(*)::int AS sales, coalesce(sum(s.net_amount), 0) AS net_amount,
         coalesce(sum(s.collected_amount), 0) AS collected_amount
    FROM {finance.facts_sql()} s
   WHERE s.is_purchase AND NOT s.is_test
   GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"""

_FINANCIAL_TOTALS = f"""
  SELECT s.financial_class, count(*)::int AS records, coalesce(sum(s.net_amount), 0) AS net_amount,
         coalesce(sum(s.collected_amount), 0) AS collected_amount,
         coalesce(sum(s.receivable_amount), 0) AS receivable_amount
    FROM {finance.facts_sql()} s WHERE NOT s.is_test
   GROUP BY 1 ORDER BY 1"""


def reconciliation_report() -> dict:
    """Read-only before/after of the lifecycle reconciliation (B042 §3): stages today, the stages
    the purchases support, the moves `qualify` would make (forward only), purchases by source and
    payment evidence, and the financial totals by class (unchanged by design: the purchase rule
    never touches payment classification). Counts and amounts only; no identifiers."""
    from collections import defaultdict

    with connection.cursor() as cur:
        cur.execute(
            "SELECT source_system, lifecycle_stage, count(*)::int FROM crm.customer "
            "WHERE status = 'active' GROUP BY 1, 2 ORDER BY 1, 2"
        )
        before = [{"source_system": a, "stage": b, "customers": n} for a, b, n in cur.fetchall()]
        cur.execute(_PURCHASE_TOTALS)
        purchases = [
            {
                "source_system": r[0],
                "payment_evidence": r[1],
                "financial_class": r[2],
                "sales": r[3],
                "net_amount": r[4],
                "collected_amount": r[5],
            }
            for r in cur.fetchall()
        ]
        cur.execute(_FINANCIAL_TOTALS)
        financial = [
            {
                "financial_class": r[0],
                "records": r[1],
                "net_amount": r[2],
                "collected_amount": r[3],
                "receivable_amount": r[4],
            }
            for r in cur.fetchall()
        ]
    evaluations = evaluate()
    moves: Counter = Counter()
    unsupported = 0
    after_by_stage: dict = defaultdict(int)
    evaluated = {str(e.customer_id): e for e in evaluations}
    for item in evaluations:
        if item.action == "advance":
            moves[f"{item.current_stage}->{item.target}"] += 1
        if not supported(item.current_stage, item.target):
            unsupported += 1
    for row in before:
        after_by_stage[(row["source_system"], row["stage"])] += row["customers"]
    with connection.cursor() as cur:
        cur.execute("SELECT id::text, source_system FROM crm.customer WHERE status = 'active'")
        source_of = dict(cur.fetchall())
    for key, item in evaluated.items():
        if item.action != "advance" or key not in source_of:
            continue
        source = source_of[key]
        after_by_stage[(source, item.current_stage)] -= 1
        after_by_stage[(source, item.target)] += 1
    after = [
        {"source_system": src, "stage": stage, "customers": n}
        for (src, stage), n in sorted(after_by_stage.items())
        if n
    ]
    return {
        "customers_before": before,
        "customers_after": after,
        "moves": dict(moves),
        "customers_with_purchases": len(evaluations),
        "customers_to_advance": sum(moves.values()),
        "stages_not_backed_by_purchases": unsupported,
        "purchases_by_source_and_payment": purchases,
        "financial_totals_by_class": financial,
        "active": is_active(),
    }
