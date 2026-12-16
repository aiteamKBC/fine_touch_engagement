"""Quality scorecard (T026). Versioned: an evaluation keeps the version it was scored with, so
changing the criteria later never rewrites past evaluations. Labels are translated in the UI.

Version "v1" is a proposed starting scorecard (2026-12-14) awaiting owner confirmation of its
criteria and weights (quality policy: B026 and B031). Changes are made by adding a new
version, never by editing an existing one.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from apps.core.errors import DomainError


@dataclass(frozen=True)
class Criterion:
    key: str
    max_score: int
    weight: int


SCORECARDS: dict[str, tuple[Criterion, ...]] = {
    "v1": (
        Criterion("greeting", 5, 1),  # greeting, identification of the company and agent
        Criterion("needs_discovery", 5, 2),  # understood what the customer wanted
        Criterion("product_knowledge", 5, 2),  # accurate information about products and terms
        Criterion("resolution", 5, 2),  # resolved the request or set a clear next step
        Criterion("communication", 5, 1),  # courtesy, clarity, listening, no interruptions
        Criterion("compliance", 5, 2),  # required disclosures, privacy, no promises outside policy
        Criterion("closing", 5, 1),  # summary, follow-up agreed, outcome recorded
    ),
}
CURRENT_VERSION = "v1"
COMMENT_MAX_LENGTH = 2000

# Versions the owner has approved (B026/B031). Evaluations against an unapproved version can be
# drafted but not submitted: a submitted evaluation is final and shown to the agent, so it must
# not rest on an unapproved scoring policy. Approval is recorded here with its date and source.
APPROVED_VERSIONS: frozenset[str] = frozenset()


class ScorecardNotApproved(DomainError):
    status_code = 409
    code = "scorecard_not_approved"
    default_message = (
        "The quality scorecard is awaiting approval: evaluations can be saved as drafts only."
    )


def is_approved(version: str = CURRENT_VERSION) -> bool:
    return version in APPROVED_VERSIONS


class InvalidScores(DomainError):
    code = "invalid_scores"
    default_message = "Score every criterion between 0 and its maximum."


def validate_scores(version: str, scores: dict, *, complete: bool) -> dict[str, int]:
    """Known criteria only, integer scores within range; all criteria when `complete`."""
    criteria = SCORECARDS.get(version)
    if criteria is None:
        raise InvalidScores(fields={"scorecard_version": [version]})
    by_key = {c.key: c for c in criteria}
    if not isinstance(scores, dict) or set(scores) - set(by_key):
        raise InvalidScores(fields={"scores": ["Unknown criteria."]})
    clean: dict[str, int] = {}
    for key, value in scores.items():
        if isinstance(value, bool) or not isinstance(value, int):
            raise InvalidScores(fields={key: ["Whole numbers only."]})
        if not 0 <= value <= by_key[key].max_score:
            raise InvalidScores(fields={key: [f"0–{by_key[key].max_score}"]})
        clean[key] = value
    if complete and set(clean) != set(by_key):
        raise InvalidScores(fields={"scores": ["Every criterion needs a score."]})
    return clean


def weighted_percent(version: str, scores: dict[str, int]) -> Decimal:
    """Weighted score as a percentage with two decimals (complete scores only)."""
    criteria = SCORECARDS[version]
    earned = sum(Decimal(scores[c.key]) / c.max_score * c.weight for c in criteria)
    total = sum(c.weight for c in criteria)
    return (earned / total * 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def describe(version: str = CURRENT_VERSION) -> list[dict]:
    return [
        {"key": c.key, "max_score": c.max_score, "weight": c.weight} for c in SCORECARDS[version]
    ]
