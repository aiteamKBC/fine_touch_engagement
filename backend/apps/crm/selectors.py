"""Read access to the shared CRM for other Engagement Center modules (B035 / T022, T002).

Profile, identity and contact lookups use the same SQL operations as the e-commerce backend, so
both applications see one definition of "a customer" and of "a match". The staff directory reads
the tables directly (Engagement Center only; never granted to the e-commerce role) with keyset
pagination, which stays fast on large directories.
"""

import json
from dataclasses import dataclass
from uuid import UUID

from apps.crm import vocabulary as v
from apps.crm.models import ContactPoint, Customer
from apps.crm.normalization import InvalidPhone, normalize_phone
from apps.crm.services import call_operation

DIRECTORY_MAX_PAGE = 100


@dataclass(frozen=True)
class ContactMatch:
    customer_id: UUID
    contact_verified: bool
    is_primary: bool


@dataclass(frozen=True)
class CallerContext:
    """The minimum an agent needs to greet and route an identified caller (B036 §6).

    Deliberately no contact details, addresses, orders or financial data: a matching number is
    not proof of identity, so nothing sensitive is disclosed on the strength of it.
    """

    customer_id: UUID
    display_name: str
    customer_type: str
    lifecycle_stage: str
    status: str
    preferred_language: str


_MERGE_HOPS = 10


def customer_id_for_phone(phone: str) -> UUID | None:
    """The customer who owns this phone number (one at most, B036), following a reviewed merge to
    the surviving customer. None for an unknown or invalid number. Read-only: never creates."""
    try:
        value = normalize_phone(phone)
    except InvalidPhone:
        return None
    customer_id = (
        ContactPoint.objects.filter(kind=v.PHONE, status=v.ACTIVE, value=value)
        .values_list("customer_id", flat=True)
        .first()
    )
    for _ in range(_MERGE_HOPS):
        if customer_id is None:
            return None
        merged_into = (
            Customer.objects.filter(pk=customer_id).values_list("merged_into_id", flat=True).first()
        )
        if merged_into is None:
            return customer_id
        customer_id = merged_into
    return customer_id


def identify_caller(phone: str) -> CallerContext | None:
    """Incoming-call identification: the caller's customer context, or None (unidentified caller).
    Never creates a customer (saving a lead is a deliberate agent action)."""
    customer_id = customer_id_for_phone(phone)
    if customer_id is None:
        return None
    customer = (
        Customer.objects.filter(pk=customer_id)
        .only(
            "id",
            "customer_type",
            "full_name",
            "organization_name",
            "lifecycle_stage",
            "status",
            "preferred_language",
        )
        .first()
    )
    if customer is None:
        return None
    return CallerContext(
        customer_id=customer.pk,
        display_name=customer.display_name,
        customer_type=customer.customer_type,
        lifecycle_stage=customer.lifecycle_stage,
        status=customer.status,
        preferred_language=customer.preferred_language,
    )


def customer_status(customer_id: UUID) -> str | None:
    return Customer.objects.filter(pk=customer_id).values_list("status", flat=True).first()


@dataclass(frozen=True)
class FollowUpTarget:
    """What a follow-up scheduled from the customer profile needs: who to call, and on which
    number (the primary active phone, else the oldest active one; empty when there is none)."""

    customer_id: UUID
    status: str
    display_name: str
    phone_e164: str


def follow_up_target(customer_id: UUID) -> FollowUpTarget | None:
    customer = (
        Customer.objects.filter(pk=customer_id)
        .only("id", "status", "customer_type", "full_name", "organization_name")
        .first()
    )
    if customer is None:
        return None
    phone = (
        ContactPoint.objects.filter(customer_id=customer.pk, kind=v.PHONE, status=v.ACTIVE)
        .order_by("-is_primary", "created_at", "id")
        .values_list("value", flat=True)
        .first()
    )
    return FollowUpTarget(
        customer_id=customer.pk,
        status=customer.status,
        display_name=customer.display_name or customer.full_name or customer.organization_name,
        phone_e164=phone or "",
    )


def get_customer(customer_id: UUID) -> dict:
    """The customer profile with active contacts, addresses and external references."""
    value = call_operation("get_customer", {"p_customer_id": customer_id})[0]
    # Django's psycopg configuration returns jsonb as text on raw cursors.
    return json.loads(value) if isinstance(value, str) else value


def find_customer_by_external_reference(
    system: str, reference_type: str, external_id: str
) -> UUID | None:
    row = call_operation(
        "find_customer_by_external_reference",
        {"p_system": system, "p_reference_type": reference_type, "p_external_id": external_id},
    )
    return row[0]


def match_customers_by_contact(kind: str, value: str) -> list[ContactMatch]:
    """Customers holding a phone number or e-mail address. A phone number has at most one owner
    (B036); an e-mail address may still be shared, so it can return several candidates.

    A match is not proof of identity: show candidates to staff, never merge or reveal a profile
    on an unverified match (B035 §8).
    """
    rows = call_operation(
        "match_customers_by_contact", {"p_kind": kind, "p_value": value}, fetch="all"
    )
    return [ContactMatch(*row) for row in rows]


def customer_directory(*, after: UUID | None = None, limit: int = 50, status: str = v.ACTIVE):
    """One page of the staff customer directory, ordered by ID (UUIDv7, creation order).

    Keyset pagination: pass the last ID of the previous page as `after`.
    """
    limit = max(1, min(limit, DIRECTORY_MAX_PAGE))
    queryset = Customer.objects.filter(status=status).order_by("id")
    if after is not None:
        queryset = queryset.filter(id__gt=after)
    return list(
        queryset.only(
            "id", "customer_type", "full_name", "organization_name", "status", "created_at"
        )[:limit]
    )


# --- Customer merge read-through (B042 §5, T030 §4) --------------------------------------------
def surviving_customer_id(customer_id) -> UUID | None:
    """The customer a record now belongs to: the customer itself, or the customer it was merged
    into (`merged_into` is always one step: crm.merge_customers re-points earlier merges).
    None when the customer does not exist."""
    row = Customer.objects.filter(pk=customer_id).values_list("status", "merged_into_id").first()
    if row is None:
        return None
    status, merged_into = row
    return merged_into if status == v.MERGED and merged_into else customer_id


def customer_group(customer_id) -> list:
    """The customer and every customer merged into it. Records of a merged customer keep their
    original customer ID (native orders, notes, historical sales, follow-ups, call outcomes are
    never rewritten); Customer 360 and every per-customer list read the whole group."""
    merged = list(
        Customer.objects.filter(merged_into_id=customer_id, status=v.MERGED).values_list(
            "pk", flat=True
        )
    )
    return [customer_id, *merged]
