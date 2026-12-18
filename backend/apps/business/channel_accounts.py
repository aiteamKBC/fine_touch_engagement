"""CRM → website customer requests (B040 D2; Engineering/integration/central-crm-synchronization.md
"CRM → channel"). Owner prompt "Final Remediation and Deployment Readiness", 2026-12-18, §6.

The staff action writes `sync.outbound_command` in the same CRM transaction (transactional
outbox, apps.channel_sync.outbound); the worker delivers it only through the website team's API
adapter. Nothing here writes to a website database or calls a website.

- Kent Fine Touch has customer accounts: a CRM customer can be *invited* (account creation as an
  invitation; the CRM never sets a password), and a linked account can receive the approved
  contact fields (name, phone, e-mail) with the mirror row hash as the optimistic-concurrency base.
- Kent WNL has no customer accounts (E6): every request is refused.
- No website API exists yet (E3): requests stay `pending`, shown as waiting; no attempt is
  consumed and no success is ever pretended. `delivery_available` says whether one could be sent.
- Duplicates: the customer row is locked, then an open request of the same kind is returned
  instead of a second one. Loop prevention: the command id is echoed by the website as the change
  origin and confirms the command (engine._confirm_origins); inbound changes never create
  commands. A rejected or conflicting change becomes `sync.conflict` in the worker (base hash).
- A pending request can be cancelled by staff before delivery (stale requests are never sent
  silently months later).

Website account status (retention policy, owner prompt "CRM Customer Retention and Source
Deletion Protection", 2026-12-18). Per linked account, only from source evidence:
`active` / `disabled` (the website's `is_active` flag on the mirrored account), `deleted`
(the account no longer exists on the website: mirror tombstone), `unknown` (no mirrored row, or
no flag). A customer without a linked account on a website with accounts has `none`. Accounts
are listed one by one, never collapsed into one status. A deleted account keeps its link (the
evidence of the customer's orders); a customer whose accounts are all deleted can be invited
again, and a new registration is linked by the usual identity rules.
"""

from __future__ import annotations

from uuid import UUID

from django.db import connection, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.channel_sync import outbound
from apps.channel_sync import vocabulary as sv
from apps.channel_sync.models import OutboundCommand, Source
from apps.core.errors import Conflict, DomainError, NotFound
from apps.crm import vocabulary as cv
from apps.crm.models import ContactPoint, Customer, ExternalReference

KENT_FINE_TOUCH = "kent_fine_touch"
KENT_WNL = "kent_wnl"
ACCOUNT_CHANNELS = (KENT_FINE_TOUCH,)  # channels with customer accounts (D2)
ACCOUNT_REFERENCE = "customer_account"
INVITE = "customer.invite"
UPDATE = "customer.update"
# Not final: still to be delivered or retried.
OPEN_STATUSES = (sv.OUTBOUND_PENDING, "sending", "failed")
CONTACT_FIELDS = ("full_name", "phone", "email")
ACCOUNT_ACTIVE, ACCOUNT_DISABLED, ACCOUNT_DELETED = "active", "disabled", "deleted"
ACCOUNT_NONE, ACCOUNT_UNKNOWN = "none", "unknown"
ACCOUNT_STATUSES = (
    ACCOUNT_ACTIVE,
    ACCOUNT_DISABLED,
    ACCOUNT_DELETED,
    ACCOUNT_NONE,
    ACCOUNT_UNKNOWN,
)

# One row per active customer-account link with its source-evidenced status (see module doc).
# Kent Fine Touch is the only website with customer accounts (D2, E6).
ACCOUNT_ROWS_SQL = """SELECT e.id AS link_id, e.customer_id, e.system AS channel_code,
       e.external_id, e.linked_at, m.sync_deleted_at AS removed_at,
       CASE WHEN m.id IS NULL THEN 'unknown'
            WHEN m.sync_deleted_at IS NOT NULL THEN 'deleted'
            WHEN m.is_active IS TRUE THEN 'active'
            WHEN m.is_active IS FALSE THEN 'disabled'
            ELSE 'unknown' END AS account_status
  FROM crm.external_reference e
  LEFT JOIN src_kent_fine_touch.customer m
    ON e.system = 'kent_fine_touch' AND m.id::text = e.external_id
 WHERE e.reference_type = 'customer_account' AND e.status = 'active'
   AND e.system IN ('kent_fine_touch')"""


class ChannelHasNoAccounts(DomainError):
    code = "channel_has_no_accounts"
    default_message = "This website has no customer accounts."


class AlreadyLinked(Conflict):
    code = "channel_account_exists"
    default_message = "This customer already has an account on this website."


class NotLinked(Conflict):
    code = "channel_account_not_linked"
    default_message = "This customer has no linked account on this website."


class NothingToSend(Conflict):
    code = "nothing_to_send"
    default_message = "The website already has these contact details."


def _channel(channel: str) -> Source:
    if channel == KENT_WNL:
        raise ChannelHasNoAccounts()
    if channel not in ACCOUNT_CHANNELS:
        raise DomainError(code="invalid_channel", fields={"channel": ["invalid"]})
    source = Source.objects.filter(pk=channel).first()
    if source is None:
        raise NotFound(code="channel_not_registered")
    return source


def _locked_customer(customer_id: UUID) -> Customer:
    customer = Customer.objects.select_for_update().filter(pk=customer_id).first()
    if customer is None:
        raise NotFound(code="customer_not_found")
    if customer.status != cv.ACTIVE:
        raise Conflict(code="customer_not_active")
    return customer


def _primary(customer_id: UUID, kind: str) -> str | None:
    contact = (
        ContactPoint.objects.filter(customer_id=customer_id, kind=kind, status=cv.ACTIVE)
        .order_by("-is_primary", "created_at", "id")
        .first()
    )
    return contact.value if contact else None


def accounts(customer_id: UUID, channel: str) -> list[dict]:
    """The customer's linked accounts on this website with their source-evidenced status."""
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT * FROM ({ACCOUNT_ROWS_SQL}) a "  # noqa: S608
            "WHERE a.customer_id = %s AND a.channel_code = %s ORDER BY a.linked_at, a.link_id",
            [customer_id, channel],
        )
        names = [c.name for c in cursor.description]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def _account(customer_id: UUID, channel: str) -> ExternalReference | None:
    """The linked account requests go to: the first one not deleted on the website. Deleted
    accounts keep their link (history) but receive nothing; with only deleted accounts the
    customer can be invited again."""
    current = [a for a in accounts(customer_id, channel) if a["account_status"] != ACCOUNT_DELETED]
    if not current:
        return None
    return ExternalReference.objects.filter(pk=current[0]["link_id"]).first()


def _crm_contact(customer: Customer) -> dict:
    return {
        "full_name": (customer.full_name or customer.organization_name or "").strip(),
        "phone": _primary(customer.pk, cv.PHONE),
        "email": _primary(customer.pk, cv.EMAIL),
    }


def _mirror_account(external_id: str) -> dict | None:
    """The website's current copy of the account (mirror, read-only)."""
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT first_name, last_name, phone, email, sync_row_hash
                 FROM src_kent_fine_touch.customer
                WHERE id = %s AND sync_deleted_at IS NULL""",
            [external_id],
        )
        row = cursor.fetchone()
    if row is None:
        return None
    first, last, phone, email, row_hash = row
    return {
        "full_name": " ".join(p for p in ((first or "").strip(), (last or "").strip()) if p),
        "phone": (phone or "").strip() or None,
        "email": (email or "").strip().lower() or None,
        "row_hash": row_hash,
    }


def _same_phone(crm_value: str | None, site_value: str | None) -> bool:
    if not crm_value or not site_value:
        return crm_value == site_value
    from apps.channel_sync import identity

    return (identity.egyptian_phone(site_value) or site_value) == crm_value


def _open_request(customer_id: UUID, source: Source, operation: str) -> OutboundCommand | None:
    return (
        OutboundCommand.objects.filter(
            customer_id=customer_id,
            target=source,
            operation=operation,
            status__in=OPEN_STATUSES,
        )
        .order_by("created_at", "id")
        .first()
    )


def request_invitation(customer_id: UUID, *, channel: str, actor, context) -> dict:
    """Queue a website account invitation for a CRM customer (idempotent while one is open)."""
    source = _channel(channel)
    with transaction.atomic():
        customer = _locked_customer(customer_id)
        if _account(customer.pk, channel) is not None:
            raise AlreadyLinked()
        existing = _open_request(customer.pk, source, INVITE)
        if existing is not None:
            return {"request": _row(existing), "created": False}
        contact = _crm_contact(customer)
        if not (contact["phone"] or contact["email"]):
            raise DomainError(code="contact_required")
        payload = {
            **contact,
            "preferred_language": customer.preferred_language or "",
            "customer_type": customer.customer_type,
        }
        command = outbound.queue_customer_command(
            target=channel,
            operation=INVITE,
            customer_id=customer.pk,
            payload=payload,
            actor=actor,
        )
        audit.record(
            "business.channel_invitation_requested",
            actor=actor,
            target=customer,
            context=context,
            metadata={"channel": channel, "request_id": str(command.pk)},
        )
    return {"request": _row(command), "created": True}


def request_contact_update(customer_id: UUID, *, channel: str, actor, context) -> dict:
    """Queue the CRM's current approved contact fields for the linked website account, only the
    fields that differ from the website's copy, with that copy's row hash as the base."""
    source = _channel(channel)
    with transaction.atomic():
        customer = _locked_customer(customer_id)
        account = _account(customer.pk, channel)
        if account is None:
            raise NotLinked()
        site = _mirror_account(account.external_id)
        if site is None:
            raise Conflict(code="channel_account_not_found")
        crm_contact = _crm_contact(customer)
        changes = {}
        if crm_contact["full_name"] and crm_contact["full_name"] != site["full_name"]:
            changes["full_name"] = crm_contact["full_name"]
        if crm_contact["phone"] and not _same_phone(crm_contact["phone"], site["phone"]):
            changes["phone"] = crm_contact["phone"]
        if crm_contact["email"] and crm_contact["email"] != site["email"]:
            changes["email"] = crm_contact["email"]
        if not changes:
            raise NothingToSend()
        existing = _open_request(customer.pk, source, UPDATE)
        if existing is not None and existing.payload.get("changes") == changes:
            return {"request": _row(existing), "created": False}
        if existing is not None:
            # A newer request replaces an undelivered one: never two competing updates.
            existing.status = "cancelled"
            existing.last_error_code = "superseded"
            existing.updated_at = timezone.now()
            existing.save(update_fields=["status", "last_error_code", "updated_at"])
        command = outbound.queue_customer_command(
            target=channel,
            operation=UPDATE,
            customer_id=customer.pk,
            payload={"account_id": account.external_id, "changes": changes},
            base_row_hash=site["row_hash"] or "",
            actor=actor,
        )
        audit.record(
            "business.channel_update_requested",
            actor=actor,
            target=customer,
            context=context,
            metadata={
                "channel": channel,
                "request_id": str(command.pk),
                "fields": sorted(changes),
            },
        )
    return {"request": _row(command), "created": True}


def cancel_request(customer_id: UUID, request_id: UUID, *, actor, context) -> dict:
    """Cancel a request that has not been delivered (pending, or failed and waiting to retry)."""
    with transaction.atomic():
        command = (
            OutboundCommand.objects.select_for_update()
            .filter(pk=request_id, customer_id=customer_id)
            .first()
        )
        if command is None:
            raise NotFound(code="request_not_found")
        if command.status not in (sv.OUTBOUND_PENDING, "failed"):
            raise Conflict(code="request_not_cancellable")
        command.status = "cancelled"
        command.last_error_code = "cancelled_by_staff"
        command.updated_at = timezone.now()
        command.save(update_fields=["status", "last_error_code", "updated_at"])
        audit.record(
            "business.channel_request_cancelled",
            actor=actor,
            target_type="sync.outbound_command",
            target_id=str(command.pk),
            context=context,
            metadata={"channel": command.target_id, "customer_id": str(customer_id)},
        )
    return {"request": _row(command)}


def _row(command: OutboundCommand) -> dict:
    return {
        "id": str(command.pk),
        "channel": command.target_id,
        "operation": command.operation,
        "status": command.status,
        "fields": sorted(
            (command.payload or {}).get("changes", {}).keys()
            if command.operation == UPDATE
            else [k for k in CONTACT_FIELDS if (command.payload or {}).get(k)]
        ),
        "attempts": command.attempts,
        "last_error_code": command.last_error_code,
        "created_at": command.created_at,
        "sent_at": command.sent_at,
        "confirmed_at": command.confirmed_at,
    }


def delivery_available(channel: str) -> bool:
    """True only when the website API adapter exists AND automatic synchronisation is enabled."""
    if channel not in outbound.ADAPTERS:
        return False
    return Source.objects.filter(pk=channel, enabled=True).exists()


def account_status(customer_id: UUID) -> dict:
    """Per website: whether it has accounts, the linked account, open/past requests and which
    requests can be made now. Used by Customer 360."""
    if not Customer.objects.filter(pk=customer_id).exists():
        raise NotFound(code="customer_not_found")
    channels = []
    for code in (KENT_FINE_TOUCH, KENT_WNL):
        if code not in ACCOUNT_CHANNELS:
            channels.append({"channel": code, "accounts_supported": False})
            continue
        account = _account(customer_id, code)
        requests = [
            _row(c)
            for c in OutboundCommand.objects.filter(
                customer_id=customer_id, target_id=code
            ).order_by("-created_at", "-id")[:10]
        ]
        open_invite = any(
            r["operation"] == INVITE and r["status"] in OPEN_STATUSES for r in requests
        )
        linked = accounts(customer_id, code)
        channels.append(
            {
                "channel": code,
                "accounts_supported": True,
                # Each linked account separately (never collapsed); no website identifiers.
                "accounts": [
                    {
                        "status": a["account_status"],
                        "linked_at": a["linked_at"],
                        "removed_at": a["removed_at"],
                    }
                    for a in linked
                ],
                "linked": account is not None,
                "can_invite": account is None and not open_invite,
                "can_send_update": account is not None,
                "delivery_available": delivery_available(code),
                "requests": requests,
            }
        )
    return {"channels": channels}
