"""Unified sales workspace (B043 / T031): one screen for a whole customer conversation.

The workspace adds no business rule of its own. Saving an outcome runs, in ONE transaction, the
existing use cases the outcome stands for, then writes one append-only link record:

- every outcome: one row of the customer's interaction history (`business.interactions.record`,
  B042 §6) and one `SalesInteraction` with the products discussed;
- lead / follow-up / no sale: `leads.services.workspace_opportunity` (an open opportunity, the
  one-open-follow-up rule, `close_lost` with an approved reason) — never an order or a sale, and
  never a lifecycle change (an existing customer keeps their stage; a new person registered from
  the workspace is a Lead by the CRM's own default);
- quotation / reservation / order: `services.create_quotation`, `create_reservation`,
  `create_order` with the lines entered (catalogue snapshots, price authority, the approved
  discount ceiling and every audit unchanged); an existing quotation or reservation becomes an
  order only through `convert_quotation` / `convert_reservation` (one order per document);
- creating an order never records, verifies or confirms a payment, a collection or a delivery.

Idempotency: one outcome per employee and request key. A repeated submission (double click, a
retried request, a second tab with the same draft) returns the first outcome; the documents use
the same request key, so they are never created twice either. If any step fails nothing is kept.

Permissions are the existing codenames: an opportunity outcome needs `calls.handle_calls` (the
permission that captures leads and follow-ups today); a document outcome needs
`orders.manage_orders`; price changes and discounts keep `orders.override_price` /
`orders.apply_discount`; acquisition source needs `business.manage_customers`.
"""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.business import interactions
from apps.business import permissions as bp
from apps.business import selectors as business_selectors
from apps.business.models import CustomerProfile
from apps.core import idempotency
from apps.core.errors import Conflict, DomainError, Forbidden, NotFound
from apps.core.request_context import RequestContext
from apps.crm import selectors as crm_selectors
from apps.crm import vocabulary as cv
from apps.crm.models import ContactPoint, Customer
from apps.crm.normalization import InvalidPhone, normalize_phone
from apps.leads import services as leads
from apps.leads import vocabulary as lv
from apps.leads.models import Opportunity
from apps.orders import common as c
from apps.orders import permissions as p
from apps.orders import pricing, selectors, services
from apps.orders import vocabulary as v
from apps.orders.models import (
    Quotation,
    Reservation,
    SalesInteraction,
    SalesInteractionLine,
)

HANDLE_CALLS = "calls.handle_calls"
SOURCE_REFERENCE_PREFIX = "sales_workspace:"


class WorkspaceNotReady(Conflict):
    code = "workspace_not_ready"
    default_message = "The sales workspace is not available yet."


def can_use(user) -> bool:
    """Whether the user may open the workspace (any outcome they can record)."""
    return user.has_perm(bp.VIEW_CUSTOMERS) and (
        user.has_perm(HANDLE_CALLS) or user.has_perm(p.MANAGE_ORDERS)
    )


def allowed_outcomes(user) -> list[str]:
    allowed: list[str] = []
    if user.has_perm(HANDLE_CALLS):
        allowed += list(v.OPPORTUNITY_OUTCOMES)
    if user.has_perm(p.MANAGE_ORDERS):
        allowed += list(v.DOCUMENT_OUTCOMES)
    return [o for o in v.WORKSPACE_OUTCOMES if o in allowed]


def _require_outcome(user, outcome: str) -> None:
    if outcome not in allowed_outcomes(user):
        raise Forbidden(code="outcome_not_allowed")


# --- products discussed --------------------------------------------------------------------------
def interest_lines(raw_lines, *, snapshot=None) -> list[dict]:
    """Products the customer is interested in: catalogue snapshot (or a described custom item)
    and quantity. No price is agreed here: agreed prices and discounts belong to a quotation,
    reservation or order and keep their own rules."""
    snapshot = snapshot or pricing.catalogue_snapshot
    raw_lines = raw_lines or []
    if len(raw_lines) > v.MAX_LINES:
        raise DomainError(code="invalid_lines", fields={"lines": ["too_many"]})
    errors: dict[str, list[str]] = {}
    lines: list[dict] = []
    for index, raw in enumerate(raw_lines):
        prefix = f"lines.{index}"
        quantity = raw.get("quantity")
        if (
            not isinstance(quantity, int)
            or isinstance(quantity, bool)
            or not 1 <= quantity <= v.MAX_QUANTITY
        ):
            errors[f"{prefix}.quantity"] = ["invalid_quantity"]
            continue
        product_key = (raw.get("product_key") or "").strip()
        variant_key = (raw.get("variant_key") or "").strip()
        description = (raw.get("description") or "").strip()[: v.SHORT_TEXT_MAX]
        if product_key:
            snap = snapshot(product_key, variant_key)
            if snap is None:
                errors[f"{prefix}.product_key"] = ["product_not_available"]
                continue
            line = {
                "product_key": product_key,
                "variant_key": variant_key,
                "master_product_id": snap["master_product_id"],
                "is_custom": False,
                "title": snap["title"],
                "title_en": snap["title_en"],
                "sku": snap["sku"],
                "catalogue_unit_price": snap["catalogue_unit_price"],
            }
        else:
            title = (raw.get("title") or "").strip()
            if not title:
                errors[f"{prefix}.title"] = ["required"]
                continue
            if len(title) > v.TITLE_MAX:
                errors[f"{prefix}.title"] = ["too_long"]
                continue
            line = {
                "product_key": "",
                "variant_key": "",
                "master_product_id": None,
                "is_custom": True,
                "title": title,
                "title_en": "",
                "sku": "",
                "catalogue_unit_price": None,
            }
        line.update({"position": len(lines) + 1, "quantity": quantity, "description": description})
        lines.append(line)
    if errors:
        raise DomainError(code="invalid_lines", fields=errors)
    return lines


def interest_summary(lines: list[dict], notes: str) -> str:
    """The opportunity's interest text (500 characters): products and quantities, then notes."""
    parts = [f"{line['quantity']} × {line['title']}" for line in lines]
    text = "; ".join(parts)
    if notes:
        text = f"{text} — {notes}" if text else notes
    if len(text) > lv.INTEREST_MAX_LENGTH:
        text = text[: lv.INTEREST_MAX_LENGTH - 1].rstrip() + "…"
    return text


def opportunity_source(sales_channel: str, direction: str) -> str:
    if sales_channel == v.CHANNEL_PHONE:
        return lv.CHANNEL_OUTBOUND_CALL if direction == "outbound" else lv.CHANNEL_INBOUND_CALL
    if sales_channel in v.SOCIAL_OPPORTUNITY_SOURCE_OF:
        # The facebook/instagram lead channels exist only once leads.0005 is applied, which
        # messaging.0001 depends on; before that these outcomes keep the source "other".
        from apps.messaging.selectors import available as messaging_ready

        if messaging_ready():
            return v.SOCIAL_OPPORTUNITY_SOURCE_OF[sales_channel]
    return v.OPPORTUNITY_SOURCE_OF.get(sales_channel, lv.CHANNEL_OTHER)


def _opportunity_kind(outcome: str, lines: list[dict]) -> str:
    if lines:
        return lv.KIND_PRODUCT_INTEREST
    return lv.KIND_ENQUIRY


# --- acquisition source -------------------------------------------------------------------------
def _record_acquisition(actor, customer_id, channel: str, *, context) -> bool:
    """Set the customer's acquisition source when none is recorded yet (never overwrites one;
    changing it stays on the customer profile). Same audit as the profile screen."""
    if not channel:
        return False
    c.choice(channel, field="acquisition_channel", allowed=v.ACQUISITION_CHANNELS)
    if not actor.has_perm(bp.MANAGE_CUSTOMERS):
        raise Forbidden(code="acquisition_not_allowed")
    profile = CustomerProfile.objects.select_for_update().filter(customer_id=customer_id).first()
    if profile is not None and profile.acquisition_channel:
        return False
    CustomerProfile.objects.update_or_create(
        customer_id=customer_id,
        defaults={
            "acquisition_channel": channel,
            "updated_by": actor,
            "updated_at": timezone.now(),
        },
    )
    audit.record(
        "business.customer_acquisition_updated",
        actor=actor,
        target_type="crm.customer",
        target_id=str(customer_id),
        context=context,
        metadata={"from": "", "to": channel, "origin": "sales_workspace"},
    )
    return True


# --- saving an outcome ---------------------------------------------------------------------------
def _documents(actor, outcome: str, data: dict, *, customer, notes, context):
    """Create (or convert into) the sales document of a document outcome. Returns
    (quotation, reservation, order, converted)."""
    request_key = data["request_key"]
    convert = data.get("convert") or None
    if convert is not None:
        if outcome != v.OUTCOME_ORDER:
            raise DomainError(code="invalid_value", fields={"convert": ["order_only"]})
        return _convert(actor, convert, data, customer=customer, context=context)
    common = {
        "request_key": request_key,
        "customer_id": customer.pk,
        "opportunity_id": data.get("opportunity_id"),
        "responsible_id": data.get("responsible_id"),
        "sales_channel": data["sales_channel"],
        "notes": notes,
        "lines": data.get("lines") or [],
    }
    priced = {
        "discount_amount": data.get("discount_amount"),
        "delivery_charge": data.get("delivery_charge"),
    }
    if outcome == v.OUTCOME_QUOTATION:
        quotation, _ = services.create_quotation(
            actor,
            {**common, **priced, "valid_until": data.get("valid_until")},
            context=context,
        )
        return quotation, None, None, False
    if outcome == v.OUTCOME_RESERVATION:
        reservation, _ = services.create_reservation(
            actor,
            {
                **common,
                "status": data.get("reservation_status") or v.R_REQUESTED,
                "reserved_until": data.get("reserved_until"),
            },
            context=context,
        )
        return None, reservation, None, False
    order, _ = services.create_order(
        actor,
        {
            **common,
            **priced,
            "delivery_address": data.get("delivery_address"),
            "scheduled_delivery_date": data.get("scheduled_delivery_date"),
        },
        context=context,
    )
    return None, None, order, False


def _convert(actor, convert: dict, data: dict, *, customer, context):
    kind = c.choice(convert.get("kind"), field="convert.kind", allowed=("quotation", "reservation"))
    model = Quotation if kind == "quotation" else Reservation
    document = model.objects.filter(pk=convert.get("id")).first()
    document = c.require_readable(document, actor)
    group = {str(x) for x in crm_selectors.customer_group(customer.pk)}
    if str(document.customer_id) not in group:
        raise DomainError(code="invalid_value", fields={"convert.id": ["not_this_customer"]})
    expected_version = convert.get("expected_version")
    order_fields = {
        "request_key": data["request_key"],
        "delivery_address": data.get("delivery_address"),
        "scheduled_delivery_date": data.get("scheduled_delivery_date"),
    }
    if kind == "quotation":
        if convert.get("record_acceptance"):
            # The customer accepted a sent quotation during this conversation: the existing
            # transition records it (sent → accepted, audited), then the conversion runs.
            accepted = services.transition_quotation(
                actor,
                document.pk,
                status=v.Q_ACCEPTED,
                expected_version=expected_version,
                context=context,
            )
            expected_version = accepted.version
        order, _ = services.convert_quotation(
            actor,
            document.pk,
            {**order_fields, "expected_version": expected_version},
            context=context,
        )
        return document, None, order, True
    order, _ = services.convert_reservation(
        actor, document.pk, {**order_fields, "expected_version": expected_version}, context=context
    )
    return None, document, order, True


def save_outcome(actor, data: dict, *, context: RequestContext | None = None):
    """Save one workspace outcome. Returns (SalesInteraction, created)."""
    request_key = data["request_key"]
    existing = SalesInteraction.objects.filter(
        created_by_id=actor.pk, request_key=request_key
    ).first()
    if existing is not None:
        return _same_request(existing, data), False
    outcome = c.choice(data.get("outcome"), field="outcome", allowed=v.WORKSPACE_OUTCOMES)
    _require_outcome(actor, outcome)
    sales_channel = c.choice(
        data.get("sales_channel"), field="sales_channel", allowed=v.SALES_CHANNELS
    )
    direction = c.choice(
        data.get("direction") or "inbound", field="direction", allowed=v.WORKSPACE_DIRECTIONS
    )
    notes = c.text(data.get("notes"), field="notes", maximum=v.WORKSPACE_NOTES_MAX)
    if outcome == v.OUTCOME_FOLLOW_UP and data.get("follow_up_due_at") is None:
        raise DomainError(code="required", fields={"follow_up_due_at": ["required"]})
    lost_reason = ""
    if outcome == v.OUTCOME_NO_SALE:
        lost_reason = c.choice(
            data.get("lost_reason"), field="lost_reason", allowed=lv.LOST_REASONS
        )
    if not interactions.available():
        raise WorkspaceNotReady()
    conversation_id = data.get("conversation_id")
    if conversation_id:
        # Omnichannel (B045): the outcome came from a conversation the employee can access.
        from apps.messaging import services as messaging

        messaging.check_workspace_access(actor, conversation_id)
    try:
        with transaction.atomic():
            row = _save(
                actor,
                data,
                outcome=outcome,
                sales_channel=sales_channel,
                direction=direction,
                notes=notes,
                lost_reason=lost_reason,
                context=context,
            )
            if conversation_id:
                messaging.link_workspace_outcome(actor, conversation_id, row)
    except IntegrityError:
        existing = SalesInteraction.objects.filter(
            created_by_id=actor.pk, request_key=request_key
        ).first()
        if existing is None:
            raise
        return _same_request(existing, data), False
    return row, True


INTERACTION_RECORDED = "orders.sales_interaction_recorded"


def _request_digest(data: dict) -> str:
    return idempotency.digest("orders.sales_interaction", data["request_key"], data)


def _same_request(existing: SalesInteraction, data: dict) -> SalesInteraction:
    if str(existing.customer_id) != str(data.get("customer_id")) or existing.outcome != data.get(
        "outcome"
    ):
        raise c.IdempotencyConflict()
    idempotency.ensure_same(
        existing,
        action=INTERACTION_RECORDED,
        request_digest=_request_digest(data),
        target=("crm.customer", str(existing.customer_id)),
        metadata_filter={"sales_interaction_id": str(existing.pk)},
    )
    return existing


def _save(actor, data, *, outcome, sales_channel, direction, notes, lost_reason, context):
    customer = c.active_customer(data.get("customer_id"))
    _record_acquisition(actor, customer.pk, data.get("acquisition_channel") or "", context=context)
    converting = bool(data.get("convert"))
    lines = [] if converting else interest_lines(data.get("lines"))
    opportunity = None
    quotation = reservation = order = None
    converted = False
    if outcome in v.OPPORTUNITY_OUTCOMES:
        opportunity = leads.workspace_opportunity(
            actor,
            customer_id=customer.pk,
            kind=_opportunity_kind(outcome, lines),
            source_channel=opportunity_source(sales_channel, direction),
            interest_summary=interest_summary(lines, notes),
            opportunity_id=data.get("opportunity_id"),
            follow_up_due_at=data.get("follow_up_due_at")
            if outcome == v.OUTCOME_FOLLOW_UP
            else None,
            lost_reason=lost_reason,
            lost_note=(data.get("lost_note") or "").strip(),
            context=context,
        )
    else:
        quotation, reservation, order, converted = _documents(
            actor,
            outcome,
            {**data, "sales_channel": sales_channel},
            customer=customer,
            notes=notes,
            context=context,
        )
        if data.get("opportunity_id"):
            opportunity = Opportunity.objects.filter(pk=data["opportunity_id"]).first()
    now = timezone.now()
    interaction, _ = interactions.record(
        channel=v.INTERACTION_CHANNEL_OF[sales_channel],
        direction=direction,
        occurred_at=now,
        customer_id=customer.pk,
        summary=notes,
        source_reference=f"{SOURCE_REFERENCE_PREFIX}{data['request_key']}",
        recorded_by=actor,
    )
    row = SalesInteraction.objects.create(
        request_key=data["request_key"],
        created_by=actor,
        customer=customer,
        outcome=outcome,
        sales_channel=sales_channel,
        direction=direction,
        notes=notes,
        interaction=interaction,
        opportunity=opportunity,
        quotation=quotation,
        reservation=reservation,
        order=order,
        converted=converted,
        follow_up_due_at=opportunity.follow_up_due_at
        if outcome == v.OUTCOME_FOLLOW_UP and opportunity
        else None,
        lost_reason=lost_reason,
        created_at=now,
    )
    SalesInteractionLine.objects.bulk_create(
        [SalesInteractionLine(interaction_id=row.pk, **line) for line in lines]
    )
    audit.record(
        INTERACTION_RECORDED,
        actor=actor,
        target_type="crm.customer",
        target_id=str(customer.pk),
        context=context,
        metadata={
            "sales_interaction_id": str(row.pk),
            "outcome": outcome,
            "sales_channel": sales_channel,
            "direction": direction,
            "opportunity_id": str(opportunity.pk) if opportunity else None,
            "quotation": quotation.number if quotation else None,
            "reservation": reservation.number if reservation else None,
            "order": order.number if order else None,
            "converted": converted,
            "products": len(lines),
            idempotency.DIGEST_KEY: _request_digest(data),
        },
    )
    return row


# --- reading -------------------------------------------------------------------------------------
def outcome_payload(row: SalesInteraction) -> dict:
    def ref(document):
        return None if document is None else {"id": str(document.pk), "number": document.number}

    return {
        "id": str(row.pk),
        "outcome": row.outcome,
        "customer_id": str(row.customer_id),
        "sales_channel": row.sales_channel,
        "direction": row.direction,
        "notes": row.notes,
        "opportunity_id": str(row.opportunity_id) if row.opportunity_id else None,
        "quotation": ref(row.quotation),
        "reservation": ref(row.reservation),
        "order": ref(row.order),
        "converted": row.converted,
        "follow_up_due_at": row.follow_up_due_at,
        "lost_reason": row.lost_reason,
        "created_at": row.created_at,
        "created_by": c.person(row.created_by),
        "lines": [_line_payload(line) for line in row.lines.all()],
    }


def _line_payload(line: SalesInteractionLine) -> dict:
    return {
        "position": line.position,
        "product_key": line.product_key,
        "variant_key": line.variant_key,
        "is_custom": line.is_custom,
        "title": line.title,
        "title_en": line.title_en,
        "sku": line.sku,
        "description": line.description,
        "catalogue_unit_price": line.catalogue_unit_price,
        "quantity": line.quantity,
    }


def identify(phone: str) -> dict:
    """Who owns this phone number (B042: the normalised number drives identity; one active
    owner at most, following a reviewed merge). Read-only: never creates a customer."""
    try:
        value = normalize_phone(phone)
    except InvalidPhone:
        return {"phone": None, "valid": False, "customer": None}
    customer_id = crm_selectors.customer_id_for_phone(value)
    customer = Customer.objects.filter(pk=customer_id).first() if customer_id else None
    return {"phone": value, "valid": True, "customer": _customer_brief(customer)}


def _customer_brief(customer: Customer | None) -> dict | None:
    if customer is None:
        return None
    return {
        "id": str(customer.pk),
        "display_name": customer.display_name or "",
        "customer_type": customer.customer_type,
        "lifecycle_stage": customer.lifecycle_stage,
        "status": customer.status,
    }


def _sees_opportunity(user, opportunity: Opportunity) -> bool:
    return (
        str(opportunity.owner_id) == str(user.pk)
        or user.has_perm(p.SUPERVISE_WORK)
        or user.has_perm(bp.VIEW_QUOTES)
    )


def _can_continue(user, opportunity: Opportunity) -> bool:
    return str(opportunity.owner_id) == str(user.pk) or user.has_perm(p.SUPERVISE_WORK)


def customer_context(user, customer_id) -> dict:
    """Everything the employee needs to continue with this customer, filtered by the existing
    access rules: open opportunities with their latest products discussed, the employee's
    follow-ups, quotations, reservations and orders they may see, recent interactions and
    workspace outcomes. A merged customer is read through the surviving customer."""
    surviving = crm_selectors.surviving_customer_id(customer_id)
    customer = Customer.objects.filter(pk=surviving).first() if surviving else None
    if customer is None:
        raise NotFound()
    group = crm_selectors.customer_group(customer.pk)
    contacts = list(
        ContactPoint.objects.filter(customer_id=customer.pk, status=cv.ACTIVE)
        .order_by("-is_primary", "created_at", "id")
        .values("kind", "value", "is_primary")
    )
    profile = CustomerProfile.objects.filter(customer_id=customer.pk).first()
    opportunities = [
        o
        for o in Opportunity.objects.filter(customer_id__in=group, status=lv.OPEN)
        .select_related("owner")
        .order_by("-created_at", "-id")[:20]
        if _sees_opportunity(user, o)
    ]
    latest_lines = _latest_lines([o.pk for o in opportunities])
    _attach_images(user, latest_lines)
    outcomes = (
        SalesInteraction.objects.filter(customer_id__in=group)
        .select_related("created_by", "quotation", "reservation", "order")
        .prefetch_related("lines")
        .order_by("-created_at", "-id")
    )
    if not p.sees_all(user):
        outcomes = outcomes.filter(created_by=user)
    return {
        "customer": {
            **_customer_brief(customer),
            "requested_id": str(customer_id),
            "phones": [x["value"] for x in contacts if x["kind"] == cv.PHONE],
            "emails": [x["value"] for x in contacts if x["kind"] == cv.EMAIL],
        },
        "acquisition_channel": profile.acquisition_channel if profile else "",
        "opportunities": [
            {
                "id": str(o.pk),
                "kind": o.kind,
                "stage": o.stage,
                "source_channel": o.source_channel,
                "interest_summary": o.interest_summary,
                "owner": c.person(o.owner),
                "follow_up_due_at": o.follow_up_due_at if o.follow_up_done_at is None else None,
                "created_at": o.created_at,
                "can_continue": _can_continue(user, o),
                "products": latest_lines.get(o.pk, []),
            }
            for o in opportunities
        ],
        "documents": selectors.customer_documents(user, customer.pk)
        if p.can_read_orders(user)
        else None,
        "interactions": interactions.of_customer(customer.pk, limit=10),
        "outcomes": [outcome_payload(row) for row in outcomes[:10]],
        "allowed_outcomes": allowed_outcomes(user),
    }


def _latest_lines(opportunity_ids) -> dict:
    """Products discussed in the latest workspace outcome of each opportunity."""
    if not opportunity_ids:
        return {}
    latest: dict = {}
    rows = (
        SalesInteraction.objects.filter(opportunity_id__in=opportunity_ids)
        .prefetch_related("lines")
        .order_by("opportunity_id", "-created_at", "-id")
    )
    for row in rows:
        if row.opportunity_id in latest:
            continue
        lines = list(row.lines.all())
        if lines:
            latest[row.opportunity_id] = [_line_payload(line) for line in lines]
    return latest


def _attach_images(user, latest_lines: dict) -> None:
    """Catalogue thumbnails of the products discussed, from the existing product media, for
    employees who may browse the catalogue (the same rule as product search); null otherwise."""
    lines = [line for group in latest_lines.values() for line in group]
    images = (
        business_selectors.primary_image_urls(line["product_key"] for line in lines)
        if lines and user.has_perm(bp.VIEW_CATALOGUE)
        else {}
    )
    for line in lines:
        line["image_url"] = images.get(line["product_key"]) if line["product_key"] else None
