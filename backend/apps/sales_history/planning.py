"""Import planning (B037 / T024): pure decisions, no database.

`build_plan` turns parsed SourceRecords into one decision per row (import, duplicate, needs
review, excluded — each with a reason), customer groups keyed by normalised phone number, the
lifecycle evidence per customer, and a digest. The dry run prints the plan; execution refuses to
run unless it is given the digest of the plan it is about to apply (what was reviewed is what is
written).

Identity rules (B036, unchanged): a normalised phone number identifies one customer; transactions
without a valid number are never given an arbitrary identity; names that are not compatible for
one number are never merged automatically — the whole number group waits for staff review.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

from apps.sales_history import vocabulary as v
from apps.sales_history.parsing import (
    PARSER_VERSION,
    SourceRecord,
    clean_customer_name,
    dedup_key,
    normalise_text,
)

PLAN_VERSION = "2"  # 2: register rows, multiple phones, name tags (2026-12-15)

_TITLES = re.compile(
    r"^(الاستاذه|الاستاذ|استاذه|استاذ|الدكتوره|الدكتور|دكتوره|دكتور|المهندسه|المهندس|"
    r"المستشاره|المستشار|الحاجه|الحاج|السيده|السيد|كابتن|مدام|ا|د|م)\s*[./]?\s*"
)


def name_tokens(name: str) -> frozenset[str]:
    """Comparable tokens of a person's name: Arabic letter variants unified, honorifics
    (Mr/Dr/Eng./Captain/Counsellor …) removed, punctuation ignored."""
    text = normalise_text(clean_customer_name(name)).lower()
    text = re.sub(r"[إأآا]", "ا", text).replace("ى", "ي").replace("ة", "ه")
    previous = None
    while previous != text:
        previous, text = text, _TITLES.sub("", text).strip()
    return frozenset(t for t in re.split(r"[\s/\-.,()]+", text) if t)


_BUSINESS = re.compile(
    r"(^|\s)(شركه|الشركه|شركة|الشركة|مؤسسه|مؤسسة|مصنع|company|co\.|ltd|llc)(\s|$)", re.I
)


def is_business_name(name: str) -> bool:
    """A registered business ("شركة …", "مؤسسة …", "… Company"): created as a business customer
    (organization name) instead of a person. Evidence-based on the recorded name only."""
    return bool(_BUSINESS.search(normalise_text(name)))


def names_compatible(names: list[str]) -> bool:
    """True when every pair of names is equal or one contains the other's words
    ("عميل تجريبي" and "الأستاذ عميل" are compatible; "عميل تجريبي" and "مثال آخر" are not)."""
    sets = [s for s in {name_tokens(n) for n in names if n.strip()} if s]
    return all(a <= b or b <= a for a in sets for b in sets)


@dataclass
class Decision:
    record: SourceRecord
    resolution: str
    reason: str = ""
    dedup_key: str = ""
    phone_e164: str = ""
    duplicate_of: str = ""  # reference of the first occurrence


@dataclass
class CustomerGroup:
    phone_e164: str
    decisions: list[Decision] = field(default_factory=list)
    creation_name: str = ""
    customer_type: str = "individual"
    conflict: bool = False

    @property
    def importable(self) -> list[Decision]:
        return [d for d in self.decisions if d.resolution == v.RES_PENDING]

    @property
    def paid_sale_count(self) -> int:
        """Confirmed purchases: paid status and a positive total (returned, not paid, unknown
        status and zero-value rows are not purchases)."""
        return sum(
            1
            for d in self.importable
            if d.record.values.get("payment_status") == v.STATUS_PAID
            and (d.record.values.get("total_amount") or Decimal(0)) > 0
        )


@dataclass
class Plan:
    country_policy: str
    files: dict[str, str]  # workbook name → sha256
    decisions: list[Decision]
    groups: dict[str, CustomerGroup]
    digest: str = ""

    def by_resolution(self) -> Counter:
        return Counter((d.resolution, d.reason) for d in self.decisions)


def _sort_key(decision: Decision):
    values = decision.record.values
    return (
        str(values.get("sale_date") or "9999"),
        decision.record.workbook,
        decision.record.row_number,
    )


def build_plan(records: list[SourceRecord], *, country_policy: str) -> Plan:
    files = {r.workbook: r.workbook_sha256 for r in records}
    decisions: list[Decision] = []
    seen: dict[str, Decision] = {}
    for record in sorted(records, key=lambda r: (r.workbook, r.sheet, r.row_number)):
        decision = Decision(record=record, resolution=v.RES_PENDING)
        kind = record.kind
        if kind == v.ROW_HEADER:
            decision.resolution, decision.reason = v.RES_EXCLUDED, v.EXCLUDED_HEADER
        elif kind == v.ROW_SUMMARY:
            decision.resolution, decision.reason = v.RES_EXCLUDED, v.EXCLUDED_SUMMARY
        elif kind == v.ROW_EMPTY:
            decision.resolution, decision.reason = v.RES_EXCLUDED, v.EXCLUDED_EMPTY
        elif kind == v.ROW_BLANK_INVOICE_SLOT:
            decision.resolution, decision.reason = v.RES_EXCLUDED, v.EXCLUDED_BLANK_SLOT
        elif kind == v.ROW_AMOUNT_WITHOUT_CUSTOMER:
            decision.resolution, decision.reason = v.RES_NEEDS_REVIEW, v.REVIEW_NO_CUSTOMER
        elif kind == v.ROW_TEXT_FRAGMENT:
            decision.resolution, decision.reason = v.RES_NEEDS_REVIEW, v.REVIEW_FRAGMENT
        else:  # transaction
            decision.dedup_key = dedup_key(record)
            first = seen.get(decision.dedup_key)
            if first is not None:
                decision.resolution, decision.reason = v.RES_DUPLICATE, "same_content"
                decision.duplicate_of = first.record.reference
            else:
                seen[decision.dedup_key] = decision
                phone = record.values.get("phone_e164")
                if not phone:
                    decision.resolution = v.RES_NEEDS_REVIEW
                    if "multiple_phone_numbers" in record.issues:
                        decision.reason = v.REVIEW_MULTIPLE_PHONES
                    elif "phone_missing" in record.issues:
                        decision.reason = v.REVIEW_PHONE_MISSING
                    else:
                        decision.reason = v.REVIEW_PHONE_INVALID
                else:
                    decision.phone_e164 = phone
        decisions.append(decision)

    groups: dict[str, CustomerGroup] = {}
    for decision in decisions:
        if decision.resolution == v.RES_PENDING and decision.phone_e164:
            groups.setdefault(
                decision.phone_e164, CustomerGroup(decision.phone_e164)
            ).decisions.append(decision)
    for group in groups.values():
        group.decisions.sort(key=_sort_key)
        names = [d.record.values.get("customer_name", "") for d in group.decisions]
        if not names_compatible(names):
            group.conflict = True
            for d in group.decisions:
                d.resolution, d.reason = v.RES_NEEDS_REVIEW, v.REVIEW_NAME_CONFLICT
            continue
        # The earliest transaction's name creates the customer; an existing customer is reused
        # unchanged (crm resolution never overwrites).
        # Channel tags and bracketed reference numbers are not part of the name (B039).
        group.creation_name = next(
            (clean_customer_name(n) for n in names if clean_customer_name(n)), ""
        )
        group.customer_type = "business" if is_business_name(group.creation_name) else "individual"
        if not group.creation_name:
            for d in group.decisions:
                d.resolution, d.reason = v.RES_NEEDS_REVIEW, v.REVIEW_NAME_MISSING

    plan = Plan(country_policy=country_policy, files=files, decisions=decisions, groups=groups)
    plan.digest = plan_digest(plan)
    return plan


def plan_digest(plan: Plan) -> str:
    payload = {
        "parser": PARSER_VERSION,
        "plan": PLAN_VERSION,
        "country_policy": plan.country_policy,
        "files": sorted(plan.files.values()),
        "rows": [
            [d.record.reference, d.record.kind, d.resolution, d.reason, d.dedup_key, d.phone_e164]
            for d in plan.decisions
        ],
        # How each customer will be created (name hashed: the digest is printed).
        "groups": [
            [
                phone,
                g.customer_type,
                g.conflict,
                hashlib.sha256(g.creation_name.encode("utf-8")).hexdigest(),
            ]
            for phone, g in sorted(plan.groups.items())
        ],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


MONEY_FIELDS = ("total_amount", "deduction_amount", "net_amount")


def money_totals(decisions: list[Decision]) -> dict[str, Decimal]:
    totals = {name: Decimal("0.00") for name in MONEY_FIELDS}
    for d in decisions:
        for name in MONEY_FIELDS:
            amount = d.record.values.get(name)
            if amount is not None:
                totals[name] += amount
    return totals


def statistics(plan: Plan) -> dict:
    """Aggregates only (no personal data): suitable for terminal output and reports."""
    money_rows = [
        d
        for d in plan.decisions
        if d.record.kind in (v.ROW_TRANSACTION, v.ROW_AMOUNT_WITHOUT_CUSTOMER)
    ]
    importable = [d for d in plan.decisions if d.resolution == v.RES_PENDING]
    review = [d for d in money_rows if d.resolution == v.RES_NEEDS_REVIEW]
    duplicates = [d for d in plan.decisions if d.resolution == v.RES_DUPLICATE]
    groups_ok = [g for g in plan.groups.values() if not g.conflict and g.creation_name]
    invoice_use = Counter(
        d.record.values.get("invoice_number")
        for d in importable
        if d.record.values.get("invoice_number")
    )
    return {
        "rows_total": len(plan.decisions),
        "rows_by_kind": dict(Counter(d.record.kind for d in plan.decisions)),
        "rows_by_resolution": {
            f"{r}:{why}" if why else r: n for (r, why), n in sorted(plan.by_resolution().items())
        },
        "transactions_to_import": len(importable),
        "customers_to_resolve": len(groups_ok),
        "customers_with_multiple_sales": sum(1 for g in groups_ok if len(g.importable) > 1),
        "customers_with_paid_purchase": sum(1 for g in groups_ok if g.paid_sale_count >= 1),
        "customers_with_repeat_paid_purchases": sum(1 for g in groups_ok if g.paid_sale_count >= 2),
        "phone_groups_in_name_conflict": sum(1 for g in plan.groups.values() if g.conflict),
        "business_customers_to_resolve": sum(1 for g in groups_ok if g.customer_type == "business"),
        "duplicates_prevented": len(duplicates),
        "invoice_numbers_reused_within_import": sum(1 for n in invoice_use.values() if n > 1),
        "payment_status_to_import": dict(
            Counter(d.record.values.get("payment_status") for d in importable)
        ),
        "payment_method_to_import": dict(
            Counter(d.record.values.get("payment_method_code") for d in importable)
        ),
        "shipping_method_to_import": dict(
            Counter(d.record.values.get("shipping_method_code") for d in importable)
        ),
        "with_waybill_to_import": sum(1 for d in importable if d.record.values.get("waybill")),
        "money_all_source_rows": {k: str(x) for k, x in money_totals(money_rows).items()},
        "money_to_import": {k: str(x) for k, x in money_totals(importable).items()},
        "money_needs_review": {k: str(x) for k, x in money_totals(review).items()},
        "money_duplicates": {k: str(x) for k, x in money_totals(duplicates).items()},
        "review_by_reason": dict(
            Counter(d.reason for d in plan.decisions if d.resolution == v.RES_NEEDS_REVIEW)
        ),
        "issues_to_import": dict(Counter(i for d in importable for i in d.record.issues)),
    }
