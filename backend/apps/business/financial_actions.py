"""Order financial summary and staff financial actions (owner prompt "Implement Payment & Collection
Workflow", 2026-12-17; B038 / B040 §15c; API_CONTRACTS §6.3).

The websites stay authoritative for live orders and payments (B038). The Engagement Center never
keeps its own record of a collection or refund and never edits mirrored website rows: a staff
action is a request to the website's financial API, which records the event; the change then
reaches the CRM through inbound synchronisation like any other website change. Until a website
exposes that API (`channel_port` returns None) every action is reported as unavailable, nothing
is queued, nothing is recorded, and no figure changes.

Actions (Super Admin permission `business.confirm_payments`):
- confirm_delivery_and_collection: a cash-on-delivery order still in progress was delivered and
  its money received.
- confirm_collection: money was received for a delivered order with an amount outstanding.
- confirm_manual_refund: money collected by hand was paid back. Electronic payments are refunded
  through the payment gateway only, never from the CRM.

Refund protection (owner decision D-D, 2026-12-27): a manual (cash) refund needs a verified cash
collection (staff verification, D-A) and never exceeds the verified cash less the refunds already
confirmed; online payments are refunded through the gateway and their refunds are recognised
automatically from the website's refund records. Collection actions apply to cash-on-delivery
orders only: online payments are verified by gateway evidence, never confirmed by staff. Staff cash
verification itself is recorded in the CRM (apps.business.collection_verification), not here.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol

from django.utils import timezone

from apps.audit.services import record as audit_record
from apps.business import finance
from apps.core.errors import Conflict, DomainError
from apps.crm import vocabulary as cv

CONFIRM_DELIVERY_AND_COLLECTION = "confirm_delivery_and_collection"
CONFIRM_COLLECTION = "confirm_collection"
CONFIRM_MANUAL_REFUND = "confirm_manual_refund"
ACTIONS = (CONFIRM_DELIVERY_AND_COLLECTION, CONFIRM_COLLECTION, CONFIRM_MANUAL_REFUND)

COLLECTION_METHODS = ("cash", "bank_transfer", "card_on_delivery", "mobile_wallet", "other")
REFUND_METHODS = ("cash", "bank_transfer", "mobile_wallet", "other")

# Shopify cash-on-delivery orders are eligible too (owner decision 2026-12-30, B049 4.5).
WEBSITE_CHANNELS = (cv.SOURCE_KENT_WNL, cv.SOURCE_KENT_FINE_TOUCH, cv.SOURCE_SHOPIFY)
CASH_ON_DELIVERY = ("cod",)  # source payment-method values, compared lower-case

# Eligibility reasons (stable codes; the interface translates them).
NOT_WEBSITE_ORDER = "not_website_order"
NOT_CASH_ON_DELIVERY = "not_cash_on_delivery"
NOT_IN_PROGRESS = "not_in_progress"
NOT_COMPLETED = "not_completed"
NOTHING_OUTSTANDING = "nothing_outstanding"
PAYMENT_EVIDENCE_MISSING = "payment_evidence_missing"
NOTHING_TO_REFUND = "nothing_to_refund"
COLLECTION_NOT_VERIFIED = "collection_not_verified"
REFUND_THROUGH_GATEWAY = "online_refund_through_gateway"
INTEGRATION_UNAVAILABLE = "website_integration_unavailable"


# --- website integration port ---
@dataclass(frozen=True)
class FinancialCommand:
    """What the CRM sends to a website's financial API (contract: API_CONTRACTS §6.3)."""

    idempotency_key: str
    action: str
    channel: str
    order_id: str
    order_reference: str | None
    amount: str
    currency: str | None
    occurred_on: str
    method: str
    reference: str
    note: str
    employee_id: str
    employee_name: str
    expected_payment_status: str | None
    expected_collected_amount: str | None
    requested_at: str


class FinancialChannelPort(Protocol):
    def submit(self, command: FinancialCommand) -> str:
        """Record the event on the website; return the website's reference for it.

        Must be idempotent on `command.idempotency_key` and refuse (raise) when the order no longer
        matches the expected state, the amount exceeds what is outstanding or refundable, or the
        action is not allowed for the order."""


def channel_port(channel: str | None) -> FinancialChannelPort | None:
    """The financial API adapter of a website. Neither website exposes one (2026-12-17), so there
    is none: actions stay unavailable until the website team delivers API_CONTRACTS §6.3."""
    return None


# --- read side: the order's financial summary ---
def _dec(value) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _money(value: Decimal | None) -> str | None:
    return None if value is None else str(value.quantize(Decimal("0.01")))


def financial_summary(
    sale: dict, payments: list[dict], verification_records: list[dict] | None = None
) -> dict:
    """The drawer's financial section: amounts, evidence basis, verification, refund status and
    the eligibility and availability of each action (eligibility only; the caller removes the
    actions and the verification controls for users without the permission)."""
    from apps.business import collection_verification as cvs

    website = sale.get("source_system") in WEBSITE_CHANNELS
    net = _dec(sale.get("net_amount"))
    collected = _dec(sale.get("collected_amount"))
    verified = _dec(sale.get("verified_collected_amount")) or Decimal(0)
    refunded = sum(
        (
            abs(_dec(p["amount"]))
            for p in payments
            if p.get("refund_confirmed") and p.get("amount") is not None
        ),
        Decimal(0),
    )
    refunds_without_amount = sum(
        1 for p in payments if p.get("kind") == "refund" and p.get("amount") is None
    )
    to_verify = [p for p in payments if p.get("needs_verification")]
    financial_class = sale.get("financial_class")

    outstanding: Decimal | None
    if financial_class == finance.CONFIRMED:
        outstanding = _dec(sale.get("receivable_amount"))
    elif financial_class == finance.OPEN and website and net is not None and collected is not None:
        outstanding = max(net - collected, Decimal(0))
    else:
        outstanding = None

    # D-D: cash that can still be paid back by hand = verified cash less confirmed refunds.
    staff_verified = _dec(sale.get("staff_verified_amount")) or Decimal(0)
    cash = cvs.is_cash_on_delivery(sale)
    manual_refundable: Decimal | None = None
    if website and cash:
        manual_refundable = max(staff_verified - refunded, Decimal(0))

    if refunds_without_amount:
        refund_status = "amount_missing"
    elif refunded > 0:
        refund_status = (
            "refunded" if collected is not None and refunded >= collected else "partly_refunded"
        )
    elif (
        financial_class == finance.RETURNED
        and (collected or 0) > 0
        and not sale.get("has_refund_record")
    ):
        refund_status = "review_needed"
    else:
        refund_status = "none"

    method = (sale.get("payment_method") or "").lower()
    eligibility = {
        CONFIRM_DELIVERY_AND_COLLECTION: _eligible_delivery(
            website, method, financial_class, outstanding
        ),
        CONFIRM_COLLECTION: _eligible_collection(website, method, financial_class, outstanding),
        CONFIRM_MANUAL_REFUND: _eligible_refund(
            website, cash, staff_verified, manual_refundable, recorded=(collected or 0) > 0
        ),
    }
    port = channel_port(sale.get("channel_code")) if website else None
    actions = {}
    for name, (eligible, reason, limit) in eligibility.items():
        actions[name] = {
            "eligible": eligible,
            "reason": reason,
            "max_amount": _money(limit) if eligible else None,
            "available": eligible and port is not None,
            "unavailable_reason": None if port is not None else INTEGRATION_UNAVAILABLE,
        }
    return {
        "order_amount": _money(net),
        "currency": sale.get("currency"),
        "financial_class": financial_class,
        "order_status": sale.get("order_status"),
        "source_order_status": sale.get("source_order_status"),
        "payment_method": sale.get("payment_method"),
        "payment_status": sale.get("payment_status"),
        "source_payment_status": sale.get("source_payment_status"),
        "recorded_paid_amount": _money(collected),
        "paid_without_verified_amount": website
        and sale.get("payment_status") == "paid"
        and collected is None,
        "verified_collected_amount": _money(verified) if website else None,
        "gateway_verified_amount": _money(_dec(sale.get("gateway_verified_amount"))),
        "staff_verified_amount": _money(_dec(sale.get("staff_verified_amount"))),
        # SH-17: recorded money accepted from a closed Shopify store's records (never verified).
        "accepted_amount": _money(_dec(sale.get("accepted_amount"))),
        "verification_status": sale.get("verification_status"),
        "unverified_amount": _money(_dec(sale.get("unverified_amount"))),
        "verified_not_recorded_amount": _money(_dec(sale.get("verified_not_recorded_amount"))),
        "collection_basis": sale.get("collection_basis"),
        "outstanding_amount": _money(outstanding),
        "refunded_amount": _money(refunded),
        "refund_status": refund_status,
        "manual_refundable_amount": _money(manual_refundable),
        "payments_to_verify": len(to_verify),
        "is_suspected_test": bool(sale.get("is_suspected_test")),
        "integration_available": port is not None,
        "collection_methods": list(COLLECTION_METHODS),
        "refund_methods": list(REFUND_METHODS),
        "actions": actions,
        "collection_verification": _verification_block(sale, verification_records),
    }


def _verification_block(sale: dict, records: list[dict] | None) -> dict:
    """Staff verification (D-A; SH-16 for closed-store manual payments): eligibility and the
    permanent history of the order."""
    from apps.business import collection_verification as cvs

    ready = cvs.available()
    eligible, reason, remaining = cvs.eligibility(sale, ready=ready)
    basis = cvs.verification_basis(sale)
    return {
        "available": ready,
        # Cash on delivery, or a manual payment of a closed Shopify store (SH-16, 2027-01-01).
        "applies": basis is not None,
        "basis": basis,
        "eligible": eligible,
        "reason": reason,
        "max_amount": _money(remaining) if eligible else None,
        "expected_verified_amount": _money(_dec(sale.get("staff_verified_amount")) or Decimal(0)),
        "records": records or [],
        "can_verify": False,  # set by the view for authorised staff
    }


def _eligible_delivery(website, method, financial_class, outstanding):
    if not website:
        return False, NOT_WEBSITE_ORDER, None
    if method not in CASH_ON_DELIVERY:
        return False, NOT_CASH_ON_DELIVERY, None
    if financial_class != finance.OPEN:
        return False, NOT_IN_PROGRESS, None
    if outstanding is None:
        return False, PAYMENT_EVIDENCE_MISSING, None
    if outstanding <= 0:
        return False, NOTHING_OUTSTANDING, None
    return True, None, outstanding


def _eligible_collection(website, method, financial_class, outstanding):
    if not website:
        return False, NOT_WEBSITE_ORDER, None
    if method not in CASH_ON_DELIVERY:
        return False, NOT_CASH_ON_DELIVERY, None  # online payments: gateway evidence only
    if financial_class != finance.CONFIRMED:
        return False, NOT_COMPLETED, None
    if outstanding is None:
        return False, PAYMENT_EVIDENCE_MISSING, None
    if outstanding <= 0:
        return False, NOTHING_OUTSTANDING, None
    return True, None, outstanding


def _eligible_refund(website, cash, staff_verified, manual_refundable, *, recorded=False):
    if not website:
        return False, NOT_WEBSITE_ORDER, None
    if not cash:
        return False, REFUND_THROUGH_GATEWAY, None
    if staff_verified <= 0:
        # Waiting for verification only when the website records money for the order; an order
        # with nothing collected and nothing verified simply has nothing to refund.
        return False, COLLECTION_NOT_VERIFIED if recorded else NOTHING_TO_REFUND, None
    if manual_refundable is None or manual_refundable <= 0:
        return False, NOTHING_TO_REFUND, None
    return True, None, manual_refundable


# --- write side: validate, then hand to the website ---
class IntegrationUnavailable(Conflict):
    status_code = 503
    code = INTEGRATION_UNAVAILABLE


def validate(
    action: str, summary: dict, data: dict, *, sale_date: date | None, today: date
) -> None:
    """Business validation (the backend is authoritative). Raises DomainError with field codes."""
    if action not in ACTIONS:
        raise DomainError(code="unknown_action")
    state = summary["actions"][action]
    if not state["eligible"]:
        raise Conflict(code="action_not_eligible", fields={"action": [state["reason"]]})
    fields: dict[str, list[str]] = {}
    amount = Decimal(str(data["amount"]))
    if amount <= 0:
        fields["amount"] = ["must_be_positive"]
    elif amount > Decimal(state["max_amount"]):
        fields["amount"] = [
            "exceeds_refundable" if action == CONFIRM_MANUAL_REFUND else "exceeds_outstanding"
        ]
    occurred = data["occurred_on"]
    if occurred > today:
        fields["occurred_on"] = ["in_future"]
    elif sale_date and occurred < sale_date:
        fields["occurred_on"] = ["before_order"]
    methods = REFUND_METHODS if action == CONFIRM_MANUAL_REFUND else COLLECTION_METHODS
    if data["method"] not in methods:
        fields["method"] = ["invalid_choice"]
    if not (data.get("reference") or "").strip() and not (data.get("note") or "").strip():
        fields["reference"] = ["reference_or_note_required"]
    if fields:
        raise DomainError(code="invalid_financial_action", fields=fields)


def submit(sale_key: str, action: str, data: dict, *, actor, context=None) -> dict:
    """Validate a staff financial action and hand it to the website. Never records money in the
    CRM: the website's own record reaches the CRM through synchronisation."""
    from apps.business import selectors  # read side; imported here to keep the modules acyclic

    detail = selectors.sale_detail(sale_key, with_contact=False)
    sale, summary = detail["sale"], detail["financial"]
    validate(action, summary, data, sale_date=sale.get("sale_date"), today=timezone.localdate())
    port = channel_port(sale.get("channel_code"))
    if port is None:
        # Nothing is queued, recorded or counted: the website cannot receive the action yet.
        raise IntegrationUnavailable(code=INTEGRATION_UNAVAILABLE)
    command = FinancialCommand(
        idempotency_key=data["idempotency_key"],
        action=action,
        channel=sale["channel_code"],
        order_id=sale_key.split(":", 1)[1],
        order_reference=sale.get("source_reference"),
        amount=str(Decimal(str(data["amount"])).quantize(Decimal("0.01"))),
        currency=sale.get("currency"),
        occurred_on=data["occurred_on"].isoformat(),
        method=data["method"],
        reference=(data.get("reference") or "").strip(),
        note=(data.get("note") or "").strip(),
        employee_id=str(actor.pk),
        employee_name=actor.get_full_name() or actor.get_username(),
        expected_payment_status=sale.get("source_payment_status"),
        expected_collected_amount=summary["recorded_paid_amount"],
        requested_at=timezone.now().isoformat(),
    )
    website_reference = port.submit(command)
    audit_record(
        "business.financial_action",
        actor=actor,
        target_type="business.sale",
        target_id=sale_key,
        context=context,
        metadata={
            "action": action,
            "amount": command.amount,
            "occurred_on": command.occurred_on,
            "method": command.method,
            "idempotency_key": command.idempotency_key,
            "website_reference": website_reference,
        },
    )
    return {
        "status": "accepted_by_website",
        "website_reference": website_reference,
        "command": {k: v for k, v in asdict(command).items() if k not in ("employee_name",)},
    }
