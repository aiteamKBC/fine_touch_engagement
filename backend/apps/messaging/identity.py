"""Platform identities and customer linking (B045 / T034; B036/B042 identity rules).

- A contact is a platform identity on one channel account (PSID, IGSID, WhatsApp ID/BSUID).
- Automatic linking happens only for WhatsApp contacts with a phone number: exactly one active
  customer owns the normalised number -> linked (`phone_match`); several -> needs_review (staff
  decides); none -> unlinked. Facebook and Instagram identities are never matched automatically.
- Staff confirm a link or create a customer from the conversation (services). Interactions
  recorded under the platform identity are attached once when the person is identified
  (apps.business.interactions.attach_platform_identity). Nothing is ever merged automatically.
"""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.messaging import vocabulary as v


def platform_identity(contact) -> str:
    """Page/account-scoped identity string used in business interactions."""
    return f"{contact.channel_account.external_id}:{contact.scoped_id}"[:200]


def normalised_phone(raw: str) -> str:
    from apps.crm.normalization import InvalidPhone, normalize_phone

    if not raw:
        return ""
    try:
        return normalize_phone(raw)
    except InvalidPhone:
        return ""


def get_or_create_contact(
    account, *, scoped_id: str, phone: str = "", display_name: str = "", username: str = ""
):
    """(contact, created). Profile fields fill in when missing; never overwritten with blanks."""
    from apps.messaging.models import Contact

    phone = normalised_phone(phone)
    contact = Contact.objects.filter(channel_account=account, scoped_id=scoped_id).first()
    if contact is None:
        try:
            with transaction.atomic():
                contact = Contact.objects.create(
                    channel_account=account,
                    platform=account.platform,
                    scoped_id=scoped_id,
                    phone_e164=phone,
                    display_name=(display_name or "")[:200],
                    username=(username or "")[:100],
                )
                return contact, True
        except IntegrityError:
            contact = Contact.objects.get(channel_account=account, scoped_id=scoped_id)
    changed = []
    if phone and not contact.phone_e164:
        contact.phone_e164 = phone
        changed.append("phone_e164")
    if display_name and contact.display_name != display_name[:200]:
        contact.display_name = display_name[:200]
        changed.append("display_name")
    if username and not contact.username:
        contact.username = username[:100]
        changed.append("username")
    if changed:
        contact.save(update_fields=changed)
    return contact, False


def phone_owners(e164: str) -> list:
    """Active customers holding this number (B036: at most one owner; shared → review)."""
    from apps.crm import selectors as crm_selectors
    from apps.crm import vocabulary as cv
    from apps.crm.models import Customer

    ids = [m.customer_id for m in crm_selectors.match_customers_by_contact("phone", e164)]
    if not ids:
        return []
    return list(Customer.objects.filter(pk__in=ids, status=cv.ACTIVE).values_list("pk", flat=True))


def decide_auto_link(platform: str, phone_e164: str, owners: list) -> tuple[str, object | None]:
    """Pure rule: (identity_state, customer_id)."""
    if platform != v.WHATSAPP or not phone_e164:
        return v.UNLINKED, None
    if len(owners) == 1:
        return v.LINKED, owners[0]
    if len(owners) > 1:
        return v.NEEDS_REVIEW, None
    return v.UNLINKED, None


def auto_link(contact) -> bool:
    """Apply the automatic rule to an unlinked contact. True when a customer was linked."""
    if contact.customer_id or contact.identity_state == v.LINKED:
        return False
    if contact.platform != v.WHATSAPP or not contact.phone_e164:
        return False
    owners = phone_owners(contact.phone_e164)
    state, customer_id = decide_auto_link(contact.platform, contact.phone_e164, owners)
    if state == v.LINKED:
        set_link(contact, customer_id, method=v.LINK_PHONE_MATCH, actor=None)
        return True
    if state != contact.identity_state:
        contact.identity_state = state
        contact.version += 1
        contact.save(update_fields=["identity_state", "version"])
    return False


def set_link(contact, customer_id, *, method: str, actor) -> int:
    """Link the contact and attach its earlier unattached interactions. Returns how many
    interactions were attached."""
    from apps.business import interactions

    contact.customer_id = customer_id
    contact.identity_state = v.LINKED
    contact.link_method = method
    contact.linked_by = actor
    contact.linked_at = timezone.now()
    contact.version += 1
    contact.save(
        update_fields=[
            "customer",
            "identity_state",
            "link_method",
            "linked_by",
            "linked_at",
            "version",
        ]
    )
    if not interactions.available():
        return 0
    return interactions.attach_platform_identity(
        platform_system=contact.platform,
        platform_identity=platform_identity(contact),
        customer_id=customer_id,
    )
