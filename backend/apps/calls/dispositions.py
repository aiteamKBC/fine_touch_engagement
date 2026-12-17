"""Agent-selected call outcomes (business dispositions; B036 / T023, design:
Engineering/schema/telephony-calls.md §6a).

A disposition is the business result of a conversation. It is separate from the telephony status
(completed, missed, declined…), which it never changes, and the call record is kept whatever the
outcome. Pure rules: no database, no HTTP. `calls.services.record_call_outcome` applies them.

Customer handling per outcome:
- save the customer (interested, follow-up required, wants to order): the caller's number is
  resolved in the shared CRM; an existing customer keeps its ID and data, an unknown caller is
  created as a lead (the agent supplies the name). An opportunity is opened for the agent.
- link an existing customer only (general enquiry, not interested): the call is associated with
  the customer who owns the number, if any; nobody is created.
- closed without saving: no customer is created or associated, nothing is deleted.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from apps.calls import lifecycle as lc
from apps.core.errors import Conflict, DomainError
from apps.crm import vocabulary as crm_v
from apps.leads import vocabulary as leads_v

INTERESTED = "interested"  # "Interested / Save as Lead"
FOLLOW_UP_REQUIRED = "follow_up_required"
WANTS_TO_ORDER = "wants_to_order"
GENERAL_ENQUIRY = "general_enquiry"
NOT_INTERESTED = "not_interested"
CLOSED_WITHOUT_SAVING = "closed_without_saving"
OUTCOMES = (
    INTERESTED,
    FOLLOW_UP_REQUIRED,
    WANTS_TO_ORDER,
    GENERAL_ENQUIRY,
    NOT_INTERESTED,
    CLOSED_WITHOUT_SAVING,
)
SAVES_CUSTOMER = (INTERESTED, FOLLOW_UP_REQUIRED, WANTS_TO_ORDER)
LINKS_EXISTING_ONLY = (GENERAL_ENQUIRY, NOT_INTERESTED)

# An outcome can be recorded once the call has connected or ended (not while it rings).
CLASSIFIABLE_STATUSES = (lc.IN_PROGRESS, *lc.FINAL_STATUSES)

OPPORTUNITY_KIND = {
    INTERESTED: leads_v.KIND_PRODUCT_INTEREST,
    WANTS_TO_ORDER: leads_v.KIND_ORDER_REQUEST,
    FOLLOW_UP_REQUIRED: leads_v.KIND_ENQUIRY,
}
# Staff qualification only; purchase stages need order-system confirmation (never set here).
ADVANCES_TO = {WANTS_TO_ORDER: crm_v.STAGE_PROSPECT}
LIFECYCLE_REASON = {WANTS_TO_ORDER: "call_wants_to_order"}

NOTE_MAX_LENGTH = 2000


class OutcomeNotAvailable(Conflict):
    code = "outcome_not_available"
    default_message = "An outcome can be recorded after the call has connected or ended."


class OutcomeAlreadyRecorded(Conflict):
    code = "outcome_already_recorded"
    default_message = "A different outcome has already been recorded for this call."


@dataclass(frozen=True)
class Plan:
    outcome: str
    saves_customer: bool
    links_existing: bool
    opportunity_kind: str | None
    advance_to: str | None
    lifecycle_reason: str | None


def plan_outcome(
    outcome: str,
    *,
    full_name: str = "",
    interest_summary: str = "",
    follow_up_due_at: datetime | None = None,
    note: str = "",
) -> Plan:
    """Validate a request against the outcome's rules and return what to do."""
    if outcome not in OUTCOMES:
        raise DomainError(code="invalid_choice", fields={"outcome": [", ".join(OUTCOMES)]})
    saves = outcome in SAVES_CUSTOMER
    if not saves:
        # Customer details are accepted only when the agent saves the customer.
        for field, value in (
            ("full_name", full_name),
            ("interest_summary", interest_summary),
            ("follow_up_due_at", follow_up_due_at),
        ):
            if value:
                raise DomainError(
                    code="not_allowed_for_outcome",
                    fields={field: ["Only for outcomes that save the customer."]},
                )
    if len(note or "") > NOTE_MAX_LENGTH:
        raise DomainError(code="too_long", fields={"note": [str(NOTE_MAX_LENGTH)]})
    return Plan(
        outcome=outcome,
        saves_customer=saves,
        links_existing=outcome in LINKS_EXISTING_ONLY,
        opportunity_kind=OPPORTUNITY_KIND.get(outcome),
        advance_to=ADVANCES_TO.get(outcome),
        lifecycle_reason=LIFECYCLE_REASON.get(outcome),
    )


def check_call(plan: Plan, *, status: str, remote_number: str, leg: str = lc.LEG_CUSTOMER) -> None:
    """The call must have connected or ended; saving a customer needs the caller's number.
    Internal consultations between agents have no customer outcome."""
    if status not in CLASSIFIABLE_STATUSES or leg == lc.LEG_CONSULT:
        raise OutcomeNotAvailable()
    if plan.saves_customer and not remote_number:
        raise DomainError(
            code="number_required",
            fields={"outcome": ["The call has no customer number to save."]},
        )


def source_channel(direction: str) -> str:
    return (
        leads_v.CHANNEL_INBOUND_CALL if direction == lc.INBOUND else leads_v.CHANNEL_OUTBOUND_CALL
    )
