"""Engagement Center write path to the shared CRM (B035 / T022).

Every change calls the same SQL operations the e-commerce backend uses (schema `crm`, contract
`crm.contract_version()`), so validation, normalisation, duplicate prevention, idempotency and
the audit trail are identical for both applications. Services never write the CRM tables
through the ORM.

Database errors raised by the operations carry SQLSTATE `CRM01`–`CRM07`; they are translated
into the project's domain errors (T008 envelope) here.
"""

from dataclasses import dataclass
from uuid import UUID

from django.db import DatabaseError, connection, transaction
from psycopg.types.json import Jsonb

from apps.core.errors import Conflict, DomainError, Forbidden, NotFound
from apps.core.request_context import RequestContext
from apps.crm import vocabulary as v


@dataclass(frozen=True)
class Registration:
    customer_id: UUID
    created: bool


@dataclass(frozen=True)
class Resolution:
    """Outcome of phone-based resolution: the authoritative Customer ID, and whether this request
    created the customer (False: an existing customer owns the number)."""

    customer_id: UUID
    created: bool


def _actor_reference(actor) -> str:
    """Informational attribution stored in the CRM audit trail (the DB login is recorded too)."""
    if actor is not None and getattr(actor, "is_authenticated", False):
        return f"employee:{actor.pk}"
    return "system"


def translate_error(exc: Exception) -> Exception:
    """Map a CRM SQLSTATE to a domain error; anything else is returned unchanged."""
    cause = exc.__cause__ or exc
    sqlstate = getattr(cause, "sqlstate", None)
    diag = getattr(cause, "diag", None)
    code = (getattr(diag, "message_primary", None) or "").strip() or None
    field = (getattr(diag, "message_hint", None) or "").strip()
    detail = (getattr(diag, "message_detail", None) or "").strip()
    fields = {field: [detail or code or ""]} if field else {}
    if sqlstate == v.SQLSTATE_VALIDATION:
        return DomainError(code=code or "invalid_request", fields=fields)
    if sqlstate == v.SQLSTATE_NOT_FOUND:
        return NotFound(code=code or "not_found")
    if sqlstate in (
        v.SQLSTATE_IDEMPOTENCY_CONFLICT,
        v.SQLSTATE_VERSION_CONFLICT,
        v.SQLSTATE_INVALID_STATE,
        v.SQLSTATE_REFERENCE_CONFLICT,
    ):
        return Conflict(code=code or "conflict", fields=fields)
    if sqlstate == v.SQLSTATE_NOT_PERMITTED:
        return Forbidden(code=code or "forbidden")
    return exc


def call_operation(function: str, arguments: dict, *, fetch: str = "one"):
    """Run one CRM operation in its own transaction, using named-argument notation so new
    optional parameters never break existing calls (T022 §7)."""
    if not function.isidentifier():
        raise ValueError("Invalid CRM operation name.")
    placeholders = ", ".join(f"{name} => %s" for name in arguments)
    sql = f"SELECT * FROM crm.{function}({placeholders})"  # noqa: S608 (identifier checked)
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, list(arguments.values()))
            return cursor.fetchall() if fetch == "all" else cursor.fetchone()
    except DatabaseError as exc:
        translated = translate_error(exc)
        if translated is exc:
            raise
        raise translated from exc


def _tail(actor, context: RequestContext | None) -> dict:
    context = context or RequestContext()
    return {
        "p_actor_reference": _actor_reference(actor),
        "p_request_id": context.request_id or "",
    }


def _json(value: dict) -> Jsonb:
    """A jsonb parameter (typed explicitly, so PostgreSQL never guesses)."""
    return Jsonb(value)


def register_customer(
    *,
    idempotency_key: str,
    customer_type: str = v.INDIVIDUAL,
    full_name: str = "",
    organization_name: str = "",
    preferred_language: str = "",
    phone: str | None = None,
    phone_verification: str = "",
    email: str | None = None,
    email_verification: str = "",
    source_system: str = v.SOURCE_ENGAGEMENT_CENTER,
    source_reference: str = "",
    external_system: str | None = None,
    external_reference_type: str | None = None,
    external_id: str | None = None,
    actor=None,
    context: RequestContext | None = None,
) -> Registration:
    row = call_operation(
        "register_customer",
        {
            "p_idempotency_key": idempotency_key,
            "p_customer_type": customer_type,
            "p_full_name": full_name,
            "p_organization_name": organization_name,
            "p_preferred_language": preferred_language,
            "p_phone": phone,
            "p_phone_verification": phone_verification,
            "p_email": email,
            "p_email_verification": email_verification,
            "p_source_system": source_system,
            "p_source_reference": source_reference,
            # Optional external identity created and linked in the same operation (crm.0002).
            **(
                {
                    "p_external_system": external_system,
                    "p_external_reference_type": external_reference_type,
                    "p_external_id": external_id,
                }
                if external_system
                else {}
            ),
            **_tail(actor, context),
        },
    )
    return Registration(customer_id=row[0], created=row[1])


def update_customer(
    customer_id: UUID, *, expected_version: int, changes: dict, actor=None, context=None
) -> int:
    row = call_operation(
        "update_customer",
        {
            "p_customer_id": customer_id,
            "p_expected_version": expected_version,
            "p_changes": _json(changes),
            **_tail(actor, context),
        },
    )
    return row[0]


def archive_customer(customer_id: UUID, *, expected_version: int, actor=None, context=None) -> int:
    row = call_operation(
        "archive_customer",
        {
            "p_customer_id": customer_id,
            "p_expected_version": expected_version,
            **_tail(actor, context),
        },
    )
    return row[0]


def restore_customer(customer_id: UUID, *, expected_version: int, actor=None, context=None) -> int:
    row = call_operation(
        "restore_customer",
        {
            "p_customer_id": customer_id,
            "p_expected_version": expected_version,
            **_tail(actor, context),
        },
    )
    return row[0]


def add_contact_point(
    customer_id: UUID,
    *,
    kind: str,
    value: str,
    label: str = "",
    make_primary: bool = False,
    verification_method: str = "",
    actor=None,
    context=None,
) -> UUID:
    row = call_operation(
        "add_contact_point",
        {
            "p_customer_id": customer_id,
            "p_kind": kind,
            "p_value": value,
            "p_label": label,
            "p_make_primary": make_primary,
            "p_verification_method": verification_method,
            **_tail(actor, context),
        },
    )
    return row[0]


def remove_contact_point(contact_point_id: UUID, *, actor=None, context=None) -> None:
    call_operation(
        "remove_contact_point",
        {"p_contact_point_id": contact_point_id, **_tail(actor, context)},
    )


def set_primary_contact_point(contact_point_id: UUID, *, actor=None, context=None) -> None:
    call_operation(
        "set_primary_contact_point",
        {"p_contact_point_id": contact_point_id, **_tail(actor, context)},
    )


def verify_contact_point(
    contact_point_id: UUID, *, verification_method: str, actor=None, context=None
) -> None:
    call_operation(
        "verify_contact_point",
        {
            "p_contact_point_id": contact_point_id,
            "p_verification_method": verification_method,
            **_tail(actor, context),
        },
    )


def add_address(
    customer_id: UUID,
    *,
    address: dict,
    make_default: bool = False,
    idempotency_key: str | None = None,
    actor=None,
    context=None,
) -> UUID:
    row = call_operation(
        "add_address",
        {
            "p_customer_id": customer_id,
            "p_address": _json(address),
            "p_make_default": make_default,
            "p_idempotency_key": idempotency_key,
            **_tail(actor, context),
        },
    )
    return row[0]


def update_address(address_id: UUID, *, changes: dict, actor=None, context=None) -> None:
    call_operation(
        "update_address",
        {"p_address_id": address_id, "p_changes": _json(changes), **_tail(actor, context)},
    )


def remove_address(address_id: UUID, *, actor=None, context=None) -> None:
    call_operation("remove_address", {"p_address_id": address_id, **_tail(actor, context)})


def set_default_address(address_id: UUID, *, actor=None, context=None) -> None:
    call_operation("set_default_address", {"p_address_id": address_id, **_tail(actor, context)})


def link_external_reference(
    customer_id: UUID,
    *,
    system: str,
    reference_type: str,
    external_id: str,
    actor=None,
    context=None,
) -> UUID:
    row = call_operation(
        "link_external_reference",
        {
            "p_customer_id": customer_id,
            "p_system": system,
            "p_reference_type": reference_type,
            "p_external_id": external_id,
            **_tail(actor, context),
        },
    )
    return row[0]


def unlink_external_reference(external_reference_id: UUID, *, actor=None, context=None) -> None:
    call_operation(
        "unlink_external_reference",
        {"p_external_reference_id": external_reference_id, **_tail(actor, context)},
    )


def resolve_customer_by_phone(
    *,
    phone: str,
    full_name: str = "",
    preferred_language: str = "",
    idempotency_key: str | None = None,
    source_reference: str = "",
    actor=None,
    context: RequestContext | None = None,
) -> Resolution:
    """The customer who owns this phone number, or a new one (B036). The same operation serves
    website guest checkout and deliberate lead capture, so neither can create a duplicate.

    Never changes an existing customer; `full_name` is used only when a customer is created.
    """
    row = call_operation(
        "resolve_customer_by_phone",
        {
            "p_phone": phone,
            "p_full_name": full_name,
            "p_preferred_language": preferred_language,
            "p_idempotency_key": idempotency_key,
            "p_source_reference": source_reference,
            **_tail(actor, context),
        },
    )
    return Resolution(customer_id=row[0], created=row[1])


def advance_lifecycle_stage(
    customer_id: UUID, *, to_stage: str, reason: str, actor=None, context=None
) -> str:
    """Move a customer forward in the commercial lifecycle (staff qualification). Returns the
    resulting stage; an earlier or equal stage is a no-op (never a downgrade)."""
    row = call_operation(
        "advance_lifecycle_stage",
        {
            "p_customer_id": customer_id,
            "p_to_stage": to_stage,
            "p_reason": reason,
            **_tail(actor, context),
        },
    )
    return row[0]


# --- Historical import (B039 / T027; contract 2.1.0, crm.0005) ---------------------------------
def resolve_historical_customer(
    *,
    phone: str,
    full_name: str,
    customer_type: str = v.INDIVIDUAL,
    source_reference: str = "",
    actor=None,
    context: RequestContext | None = None,
) -> Resolution:
    """Historical import (B037): the owner of this phone number, or a new customer with
    provenance `historical_import`. Same B036 rules as checkout resolution; never overwrites."""
    row = call_operation(
        "resolve_historical_customer",
        {
            "p_phone": phone,
            "p_full_name": full_name,
            "p_customer_type": customer_type,
            "p_source_reference": source_reference,
            **_tail(actor, context),
        },
    )
    return Resolution(customer_id=row[0], created=row[1])


def record_historical_purchase(
    customer_id: UUID,
    *,
    paid_purchases: int,
    evidence_reference: str,
    actor=None,
    context: RequestContext | None = None,
) -> str:
    """Purchase stage from confirmed paid historical sales (1 → customer, 2+ → repeat_customer).
    Forward only; returns the resulting stage."""
    row = call_operation(
        "record_historical_purchase",
        {
            "p_customer_id": customer_id,
            "p_paid_purchases": paid_purchases,
            "p_evidence_reference": evidence_reference,
            **_tail(actor, context),
        },
    )
    return row[0]


# --- Website purchase stages (owner decision 2026-12-16; crm.0008, prepared) --------------------
def record_channel_purchase(
    customer_id: UUID,
    *,
    qualifying_purchases: int,
    evidence_reference: str,
    actor=None,
    context: RequestContext | None = None,
) -> str:
    """Purchase stage from qualifying website purchases (1 → customer, 2+ → repeat_customer).
    Forward only and idempotent; returns the resulting stage. Needs crm.0008."""
    row = call_operation(
        "record_channel_purchase",
        {
            "p_customer_id": customer_id,
            "p_qualifying_purchases": qualifying_purchases,
            "p_evidence_reference": evidence_reference,
            **_tail(actor, context),
        },
    )
    return row[0]


# --- Customer merge and platform identities (B042 / T030; crm.0010, prepared) ------------------
def merge_customers(
    source_customer_id: UUID,
    target_customer_id: UUID,
    *,
    source_version: int,
    target_version: int,
    reason: str,
    related: dict | None = None,
    actor=None,
    context: RequestContext | None = None,
) -> UUID:
    """Merge `source` into `target` (Engagement Center only; needs crm.0010). Contacts,
    addresses and external references are copied to the target and retired on the source; the
    source becomes `merged` and is never deleted. Returns the `crm.customer_merge` record ID.
    `related` is a count summary of the Engagement Center records that now read through to the
    surviving customer (stored in the append-only merge record)."""
    row = call_operation(
        "merge_customers",
        {
            "p_source_id": source_customer_id,
            "p_target_id": target_customer_id,
            "p_source_version": source_version,
            "p_target_version": target_version,
            "p_reason": reason,
            "p_related": _json(related or {}),
            **_tail(actor, context),
        },
    )
    return row[0]


def unmerge_customers(
    merge_id: UUID,
    *,
    source_version: int,
    target_version: int,
    reason: str,
    actor=None,
    context: RequestContext | None = None,
) -> UUID:
    """Reverse one incorrect merge (Engagement Center only; needs crm.0010): the merged customer
    becomes active again with its contact points, addresses and external references, the
    survivor's copies are retired, and the append-only reversal record is written. Returns the
    `crm.customer_merge_reversal` record ID. Refused when the merge is no longer the current
    state, a version changed since the preview, or a phone number is held by another customer."""
    row = call_operation(
        "unmerge_customers",
        {
            "p_merge_id": merge_id,
            "p_source_version": source_version,
            "p_target_version": target_version,
            "p_reason": reason,
            **_tail(actor, context),
        },
    )
    return row[0]


def register_platform_customer(
    *,
    platform: str,
    platform_user_id: str,
    display_name: str,
    idempotency_key: str,
    actor=None,
    context: RequestContext | None = None,
) -> Registration:
    """Readiness for communication platforms (B042 §6; no adapter is implemented): a person known
    only by a platform identity (for example a Messenger or Instagram user ID) becomes a customer
    with no phone or e-mail, linked to that identity (`crm.external_reference`, reference type
    `platform_user`). No contact detail is invented. Repeating the call with the same idempotency
    key returns the same customer. Matching such a person to an existing customer is a staff
    decision (identity review or customer merge), never automatic."""
    codes = {code for code, kind, *_ in v.COMMUNICATION_PLATFORMS}
    if platform not in codes:
        raise DomainError(code="unknown_platform", fields={"platform": ["unknown_platform"]})
    platform_user_id = (platform_user_id or "").strip()
    name = (display_name or "").strip()[:200]
    if not platform_user_id or not name:
        raise DomainError(code="required", fields={"platform_user_id": ["required"]})
    return register_customer(
        idempotency_key=idempotency_key,
        full_name=name,
        source_system=v.SOURCE_ENGAGEMENT_CENTER,
        source_reference=f"{platform}:{platform_user_id}"[:200],
        external_system=platform,
        external_reference_type=v.PLATFORM_USER,
        external_id=platform_user_id[:200],
        actor=actor,
        context=context,
    )
