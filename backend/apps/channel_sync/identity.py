# ruff: noqa: E501
"""Channel identity → CRM customer resolution (B040 D2/D3; T028; master model §6; final B042
owner decisions of 2026-12-28).

For every channel identity in the mirrors that has no active CRM link and no open genuine
conflict review:
- a valid normalised phone owned by exactly one active CRM customer, and no e-mail owned by a
  different customer → link (`crm.external_reference`). A differently spelled name never creates
  a duplicate customer and never holds the record back: the record keeps its own name, the
  customer keeps theirs (`name_differs` is reported as evidence only);
- a valid phone nobody owns and no e-mail owned by another customer → create a CRM customer
  (provenance = the channel) and link it;
- everything else is a genuine identity conflict → `crm.identity_review` for staff: the e-mail
  belongs to a different customer, the phone owner is archived, several candidates, or the phone
  is missing or cannot be normalised. Nothing is ever merged automatically.

No automatic test classification (B042 §1, final owner decision 2026-12-28): every record is an
ordinary business record. Names, e-mail addresses, domains, demo/test/example words and
development-page origins never flag, hold back, reject or exclude a record; staff test marks
(`crm.confirmed_test_record`, D7) no longer skip a record either. UAT records leave the business
figures only through the Super Admin UAT cleanup (apps.business.uat_cleanup).

Identities: Kent Fine Touch customer accounts and order contacts (guest orders, and orders whose
customer account no longer exists or was deleted at the source, so existing unlinked orders are
captured too); Kent WNL order contacts and quotation-request contacts. Orders removed at the
source are included (retention policy 2026-12-18: they stay in every figure). Reviews and
contact messages are never used to create customers. Idempotent: re-running finds nothing new.
An identity with an open review whose reason was retired (`SUPERSEDED_REVIEW_REASONS`) is
pending again: the next cycle links or creates it and closes the review, or turns the review
into the genuine conflict it is.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from apps.channel_sync import vocabulary as sv
from apps.channel_sync.models import Conflict, IdentityBaseline
from apps.core.errors import DomainError
from apps.crm import review_services
from apps.crm import services as crm_services
from apps.crm import vocabulary as cv
from apps.crm.models import (
    ContactPoint,
    Customer,
    ExternalReference,
    IdentityReview,
)
from apps.crm.normalization import InvalidEmail, InvalidPhone, normalize_email, normalize_phone

ACTOR = None  # system actor: the audit trail records "system" and the database login

_EG_MOBILE = re.compile(r"^0?(1[0125]\d{8})$")
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_ARABIC = re.compile(r"[؀-ۿ]")
_LETTERS = re.compile(r"[^\w؀-ۿ]+")


def egyptian_phone(raw: str | None) -> str | None:
    """E.164 for an Egyptian mobile written locally (010…, 2010…, +20 10…) or any valid
    international number; None when it cannot be normalised with certainty."""
    text = (raw or "").strip().translate(_ARABIC_DIGITS)
    if not text:
        return None
    digits = re.sub(r"\D", "", text)
    if text.startswith("+") or text.startswith("00"):
        try:
            return normalize_phone(text)
        except InvalidPhone:
            return None
    match = _EG_MOBILE.match(digits)
    if match:
        return f"+20{match.group(1)}"
    if digits.startswith("20") and _EG_MOBILE.match(digits[2:]):
        return f"+20{_EG_MOBILE.match(digits[2:]).group(1)}"
    return None


def clean_email(raw: str | None) -> str | None:
    try:
        return normalize_email(raw) if (raw or "").strip() else None
    except InvalidEmail:
        return None


def _fold_arabic(text: str) -> str:
    return (
        text.replace("أ", "ا")
        .replace("إ", "ا")
        .replace("آ", "ا")
        .replace("ى", "ي")
        .replace("ة", "ه")
        .replace("ـ", "")
    )


def name_tokens(name: str) -> set[str]:
    text = unicodedata.normalize("NFKC", name or "").lower()
    text = _fold_arabic(text)
    return {t for t in _LETTERS.split(text) if len(t) > 1}


def names_conflict(a: str, b: str) -> bool:
    """Both names present, same script, and not a single shared word."""
    ta, tb = name_tokens(a), name_tokens(b)
    if not ta or not tb:
        return False
    if bool(_ARABIC.search(a or "")) != bool(_ARABIC.search(b or "")):
        return False
    return not (ta & tb)


@dataclass(frozen=True)
class Identity:
    channel: str
    reference_type: str
    external_id: str
    entity: str  # underlying channel record (customer_account, order, quote_request)
    name: str
    phone_raw: str
    email_raw: str


# Mirror queries (schema/table names are constants). Customer accounts and quotation requests:
# live rows only. Orders: every order, including orders removed at the source (they stay in the
# business figures, retention policy 2026-12-18) and Kent Fine Touch orders whose account is gone.
_QUERIES = (
    (
        cv.SOURCE_KENT_FINE_TOUCH,
        "customer_account",
        "customer_account",
        "SELECT id::text, concat_ws(' ', nullif(btrim(first_name), ''), nullif(btrim(last_name), '')),"
        " coalesce(phone, ''), coalesce(email, '') FROM src_kent_fine_touch.customer"
        " WHERE sync_deleted_at IS NULL ORDER BY created_at NULLS LAST, id",
    ),
    (
        cv.SOURCE_KENT_FINE_TOUCH,
        "order_contact",
        "order",
        "SELECT o.id::text, coalesce(o.contact->>'name', ''), coalesce(o.contact->>'phone', ''),"
        " coalesce(o.contact->>'email', '') FROM src_kent_fine_touch.\"order\" o"
        " WHERE o.customer_id IS NULL OR NOT EXISTS (SELECT 1 FROM src_kent_fine_touch.customer a"
        "   WHERE a.id = o.customer_id AND a.sync_deleted_at IS NULL)"
        " ORDER BY o.placed_at NULLS LAST, o.id",
    ),
    (
        cv.SOURCE_KENT_WNL,
        "order_contact",
        "order",
        "SELECT id::text, coalesce(name, ''), coalesce(phone, ''), coalesce(email, '')"
        ' FROM src_kent_wnl."order" ORDER BY created_at NULLS LAST, id',
    ),
    (
        cv.SOURCE_KENT_WNL,
        "quote_contact",
        "quote_request",
        "SELECT id::text, coalesce(name, ''), coalesce(phone, ''), coalesce(email, '')"
        " FROM src_kent_wnl.quote_request WHERE sync_deleted_at IS NULL ORDER BY created_at NULLS LAST, id",
    ),
    # Shopify (B049 / T037 §5.6): customers of every connected store, and the contacts of guest
    # orders or of orders whose customer is not (or no longer) in the copy. Redacted people are
    # never resolved. External IDs are store-qualified ("<store_ref>:<id>").
    (
        "shopify",
        "customer_account",
        "customer_account",
        "SELECT key, concat_ws(' ', nullif(btrim(first_name), ''), nullif(btrim(last_name), '')),"
        " coalesce(phone, ''), coalesce(email, '') FROM src_shopify.customer"
        " WHERE removed_at IS NULL AND redacted_at IS NULL ORDER BY source_created_at NULLS LAST, key",
    ),
    (
        "shopify",
        "order_contact",
        "order",
        "SELECT o.key, coalesce(o.contact_name, ''), coalesce(o.contact_phone, ''),"
        " coalesce(o.contact_email, '') FROM src_shopify.\"order\" o"
        " WHERE o.redacted_at IS NULL AND (o.customer_key = '' OR NOT EXISTS ("
        "   SELECT 1 FROM src_shopify.customer c WHERE c.key = o.customer_key"
        "      AND c.removed_at IS NULL AND c.redacted_at IS NULL))"
        " ORDER BY o.source_created_at NULLS LAST, o.key",
    ),
)
# Sources resolved only when asked for by name (`resolve("shopify")` from apps.shopify): the
# website cycles (channel None) never read them, so their schedules and outcomes are unchanged.
EXPLICIT_ONLY = frozenset({"shopify"})


def _selected(code: str, channel: str | None) -> bool:
    return code == channel if channel else code not in EXPLICIT_ONLY


def pending_identities(channel: str | None = None) -> list[Identity]:
    linked = set(
        ExternalReference.objects.filter(status=cv.ACTIVE).values_list(
            "system", "reference_type", "external_id"
        )
    )
    # A review blocks reprocessing, except an open review whose reason the final B042 rules
    # retired (former test flag, differently spelled name on a known phone): those identities
    # are processed again under the normal identity rules.
    reviewed = set(
        IdentityReview.objects.exclude(
            status=cv.REVIEW_OPEN, reason__in=cv.SUPERSEDED_REVIEW_REASONS
        ).values_list("source_system_id", "reference_type", "external_id")
    )
    result: list[Identity] = []
    with connection.cursor() as cur:
        for code, ref_type, entity, sql in _QUERIES:
            if not _selected(code, channel):
                continue
            cur.execute(sql)
            for ext_id, name, phone, email in cur.fetchall():
                key = (code, ref_type, ext_id)
                if key in linked or key in reviewed:
                    continue
                result.append(Identity(code, ref_type, ext_id, entity, name or "", phone, email))
    return result


@dataclass(frozen=True)
class Decision:
    action: str  # link | create | review
    customer_id: object = None
    reason: str = ""
    candidates: tuple = ()
    evidence: tuple = ()  # signal names only, never values


def _email_owners(email: str | None) -> set:
    if not email:
        return set()
    return set(
        ContactPoint.objects.filter(kind=cv.EMAIL, status=cv.ACTIVE, value=email).values_list(
            "customer_id", flat=True
        )
    )


def decide(identity: Identity) -> Decision:
    """The D3 decision for one identity (reads the CRM only), as revised by B042 (2026-12-28):
    phone first; only genuine conflicts go to staff; no test classification."""
    phone = egyptian_phone(identity.phone_raw)
    email = clean_email(identity.email_raw)
    signals = []
    if identity.email_raw.strip() and email is None:
        signals.append("email_invalid")
    if phone is None:
        reason = "phone_invalid" if identity.phone_raw.strip() else "phone_missing"
        owners = _email_owners(email)
        return Decision(
            "review", reason=reason, candidates=tuple(owners), evidence=(reason, *signals)
        )
    owner_rows = list(
        ContactPoint.objects.filter(kind=cv.PHONE, status=cv.ACTIVE, value=phone).values_list(
            "customer_id", flat=True
        )
    )
    email_owners = _email_owners(email)
    if len(owner_rows) > 1:
        return Decision("review", reason="multiple_candidates", candidates=tuple(owner_rows))
    if not owner_rows:
        if email_owners:
            return Decision(
                "review",
                reason="email_on_other_customer",
                candidates=tuple(email_owners),
                evidence=("email_matches_existing", *signals),
            )
        return Decision("create", evidence=("phone_unmatched", *signals))
    owner = owner_rows[0]
    customer = (
        Customer.objects.filter(pk=owner).only("status", "full_name", "organization_name").first()
    )
    if customer is None or customer.status != cv.ACTIVE:
        return Decision(
            "review",
            reason="conflicting_evidence",
            candidates=(owner,),
            evidence=("owner_not_active",),
        )
    if email_owners - {owner}:
        return Decision(
            "review",
            reason="email_on_other_customer",
            candidates=(owner, *(email_owners - {owner})),
            evidence=("phone_match", "email_on_other_customer"),
        )
    # One customer per normalised phone (B036): a differently spelled name is not a conflict and
    # never creates a duplicate customer (final B042 owner decision, 2026-12-28).
    evidence = ("phone_match",)
    if names_conflict(identity.name, customer.full_name or customer.organization_name):
        evidence = ("phone_match", "name_differs")
    return Decision("link", customer_id=owner, evidence=evidence)


def _idempotency_key(identity: Identity) -> str:
    return f"channel:{identity.channel}:{identity.reference_type}:{identity.external_id}"[:100]


def create_customer_for(identity: Identity, *, actor=ACTOR):
    """Create a CRM customer from a channel identity and link it (CRM operations only)."""
    phone = egyptian_phone(identity.phone_raw)
    email = clean_email(identity.email_raw)
    registration = crm_services.register_customer(
        idempotency_key=_idempotency_key(identity),
        full_name=(identity.name or "").strip()[:200],
        phone=phone,
        email=email,
        source_system=identity.channel,
        source_reference=f"{identity.reference_type}:{identity.external_id}"[:200],
        actor=actor,
    )
    crm_services.link_external_reference(
        registration.customer_id,
        system=identity.channel,
        reference_type=identity.reference_type,
        external_id=identity.external_id,
        actor=actor,
    )
    return registration.customer_id


def _close_superseded(identity: Identity, customer_id, status: str) -> str:
    """After a link or creation: close an open review whose reason was retired. Returns the
    outcome suffix."""
    closed = review_services.close_superseded_review(
        source_system=identity.channel,
        reference_type=identity.reference_type,
        external_id=identity.external_id,
        customer_id=customer_id,
        status=status,
    )
    return ":review_closed" if closed else ""


def _label(decision: Decision) -> str:
    if decision.action == "review":
        return f"review:{decision.reason}"
    if "name_differs" in decision.evidence:
        return f"{decision.action}:name_differs"
    return decision.action


def resolve(channel: str | None = None) -> Counter:
    """Resolve every pending identity. Each identity is its own transaction."""
    outcome: Counter = Counter()
    for identity in pending_identities(channel):
        decision = decide(identity)
        try:
            with transaction.atomic():
                suffix = ""
                if decision.action == "link":
                    crm_services.link_external_reference(
                        decision.customer_id,
                        system=identity.channel,
                        reference_type=identity.reference_type,
                        external_id=identity.external_id,
                        actor=ACTOR,
                    )
                    save_baseline(identity, decision.customer_id)
                    suffix = _close_superseded(identity, decision.customer_id, "linked")
                elif decision.action == "create":
                    customer_id = create_customer_for(identity)
                    save_baseline(identity, customer_id)
                    suffix = _close_superseded(identity, customer_id, "created")
                else:
                    review_services.open_or_update_review(
                        source_system=identity.channel,
                        reference_type=identity.reference_type,
                        external_id=identity.external_id,
                        reason=decision.reason,
                        candidates=[str(c) for c in decision.candidates],
                        evidence={"signals": list(decision.evidence)},
                    )
            outcome[_label(decision) + suffix] += 1
        except DomainError as exc:
            # A CRM rule refused the automatic action: hand it to staff instead.
            review_services.open_or_update_review(
                source_system=identity.channel,
                reference_type=identity.reference_type,
                external_id=identity.external_id,
                reason="conflicting_evidence",
                evidence={"signals": [f"crm_rule:{exc.code}"[:60]]},
            )
            outcome["review:conflicting_evidence"] += 1
    return outcome


def preview(channel: str | None = None) -> Counter:
    """Read-only: what `resolve` would do now (counts per channel, record type and action; no
    write, no identifiers or personal data). Covers existing unlinked records, not only new ones."""
    outcome: Counter = Counter()
    superseded = set(
        IdentityReview.objects.filter(
            status=cv.REVIEW_OPEN, reason__in=cv.SUPERSEDED_REVIEW_REASONS
        ).values_list("source_system_id", "reference_type", "external_id")
    )
    for identity in pending_identities(channel):
        label = _label(decide(identity))
        key = (identity.channel, identity.reference_type, identity.external_id)
        if key in superseded:
            label += ":reprocessed_review"
        outcome[f"{identity.channel}:{identity.reference_type}:{label}"] += 1
    return outcome


def find_identity(channel: str, reference_type: str, external_id: str) -> Identity | None:
    for code, ref_type, entity, sql in _QUERIES:
        if code != channel or ref_type != reference_type:
            continue
        with connection.cursor() as cur:
            cur.execute(f"SELECT * FROM ({sql}) q WHERE q.id = %s", [external_id])  # noqa: S608
            row = cur.fetchone()
        if row:
            return Identity(code, ref_type, row[0], entity, row[1] or "", row[2], row[3])
    return None


def contact_owners(identity: Identity) -> dict:
    """Read-only review evidence: active CRM customers owning this identity's phone number or
    e-mail address (customer id → shared contact kinds). Same normalisation as `decide`; used to
    show staff that a record held for review shares its contact details with an existing
    customer. Nothing is linked, merged or classified here."""
    owners: dict = {}
    phone = egyptian_phone(identity.phone_raw)
    if phone:
        for customer_id in ContactPoint.objects.filter(
            kind=cv.PHONE, status=cv.ACTIVE, value=phone
        ).values_list("customer_id", flat=True):
            owners.setdefault(customer_id, []).append(cv.PHONE)
    for customer_id in _email_owners(clean_email(identity.email_raw)):
        owners.setdefault(customer_id, []).append(cv.EMAIL)
    return owners


def create_from_review(review_id, *, actor):
    """Staff decision: create a new CRM customer for a reviewed identity."""
    review = IdentityReview.objects.filter(pk=review_id).first()
    if review is None:
        raise DomainError(code="review_not_found")
    review_services.refuse_if_linked(review)
    identity = find_identity(review.source_system_id, review.reference_type, review.external_id)
    if identity is None:
        raise DomainError(code="channel_record_unavailable")
    if egyptian_phone(identity.phone_raw) is None:
        raise DomainError(code="phone_required_to_create")
    with transaction.atomic():
        customer_id = create_customer_for(identity, actor=actor)
        save_baseline(identity, customer_id)
        return review_services.complete_review_created(review_id, customer_id, actor=actor)


# --- Linked identity change detection (audit C1, hardening 2026-12-16) ------------------------
# A linked channel identity (customer account, order or quotation contact) is observed on every
# cycle. Its name, phone and e-mail are kept as keyed hashes (`sync.identity_baseline`). When the
# channel changes one of them after the link, the change is recorded as an open `sync.conflict`
# for staff (field name, rule and hashes only) and is **never** applied to the CRM customer
# automatically: the CRM owns the customer record (sync design §2).
#
# Retention policy (owner prompt "CRM Customer Retention and Source Deletion Protection",
# 2026-12-18; replaces the earlier "unlink" rule): a channel customer account deleted at the
# source keeps its link. The link is the evidence that this customer placed those orders, so the
# customer's website purchase history, lifecycle stage and channel listing are preserved; the
# account is shown as "deleted from website" (mirror tombstone). The deletion is recorded once per
# account as a `source_record_deleted` notice for staff; the CRM customer is never deleted,
# archived or downgraded. A later registration is a new source account resolved by the usual
# identity rules (same phone or e-mail → the same CRM customer, never a duplicate).

_MIRROR_TABLE = {
    (cv.SOURCE_KENT_FINE_TOUCH, "customer_account"): "src_kent_fine_touch.customer",
    (cv.SOURCE_KENT_FINE_TOUCH, "order_contact"): 'src_kent_fine_touch."order"',
    (cv.SOURCE_KENT_WNL, "order_contact"): 'src_kent_wnl."order"',
    (cv.SOURCE_KENT_WNL, "quote_contact"): "src_kent_wnl.quote_request",
}


def keyed_hash(value: str) -> str:
    """HMAC-SHA256 with the server secret: comparable, but not reversible by enumerating phone
    numbers. Empty for an empty value."""
    if not value:
        return ""
    return hmac.new(settings.SECRET_KEY.encode(), value.encode(), hashlib.sha256).hexdigest()


def identity_hashes(identity: Identity) -> dict[str, str]:
    name = " ".join(sorted(name_tokens(identity.name)))
    phone = egyptian_phone(identity.phone_raw) or re.sub(r"\D", "", identity.phone_raw or "")
    email = clean_email(identity.email_raw) or (identity.email_raw or "").strip().lower()
    return {"name": keyed_hash(name), "phone": keyed_hash(phone), "email": keyed_hash(email)}


def _live_identities(channel: str | None) -> dict[tuple, Identity]:
    found = {}
    with connection.cursor() as cur:
        for code, ref_type, entity, sql in _QUERIES:
            if not _selected(code, channel):
                continue
            cur.execute(sql)
            # Four columns, as in `pending_identities` (B042 removed the former test-sign column;
            # the five-column unpack left here made every change detection fail, which skipped
            # the lifecycle evaluation after each website cycle; fixed 2026-12-30).
            for ext_id, name, phone, email in cur.fetchall():
                found[(code, ref_type, ext_id)] = Identity(
                    code, ref_type, ext_id, entity, name or "", phone, email
                )
    return found


def live_identities(channel: str) -> dict[tuple, Identity]:
    """Current identities of one source keyed by (source, reference type, external ID), for
    sources that keep their own change baselines (Shopify, B049 SH-9)."""
    return _live_identities(channel)


def assess_changes(identity: Identity, customer_id, fields: list[str]) -> list[dict]:
    """The conflict facts of a changed linked identity under the channel rules (C1): one entry per
    changed field with its rule (`channel_<field>_changed`, or `..._on_other_customer` when the new
    phone or email belongs to another active customer) and the CRM and source value hashes.
    Nothing is applied: the CRM record is never rewritten from a source."""
    current = identity_hashes(identity)
    crm = _crm_hashes(customer_id)
    facts = []
    for field_name in fields:
        other = field_name != "name" and _owned_by_other(identity, field_name, customer_id)
        facts.append(
            {
                "field_name": field_name,
                "rule": change_rule(field_name, other),
                "crm_hash": crm[field_name],
                "source_hash": current[field_name],
            }
        )
    return facts


def _mirror_row_state(system: str, ref_type: str, external_id: str) -> str:
    """`live`, `deleted` (tombstoned) or `absent` for the mirror row behind a reference."""
    table = _MIRROR_TABLE.get((system, ref_type))
    if table is None:
        return "live"
    with connection.cursor() as cur:
        cur.execute(
            f"SELECT sync_deleted_at IS NOT NULL FROM {table} WHERE id::text = %s",  # noqa: S608
            [external_id],
        )
        row = cur.fetchone()
    if row is None:
        return "absent"
    return "deleted" if row[0] else "live"


def _crm_hashes(customer_id) -> dict[str, str]:
    customer = (
        Customer.objects.filter(pk=customer_id).only("full_name", "organization_name").first()
    )
    name = (customer and (customer.full_name or customer.organization_name)) or ""
    values = {"name": " ".join(sorted(name_tokens(name)))}
    for kind, key in ((cv.PHONE, "phone"), (cv.EMAIL, "email")):
        point = (
            ContactPoint.objects.filter(customer_id=customer_id, kind=kind, status=cv.ACTIVE)
            .order_by("-is_primary", "id")
            .values_list("value", flat=True)
            .first()
        )
        values[key] = point or ""
    return {k: keyed_hash(val) for k, val in values.items()}


def change_rule(field_name: str, value_owned_by_other_customer: bool) -> str:
    if field_name == "name":
        return "channel_name_changed"
    if value_owned_by_other_customer:
        return f"channel_{field_name}_on_other_customer"
    return f"channel_{field_name}_changed"


def _owned_by_other(identity: Identity, field_name: str, customer_id) -> bool:
    if field_name == "phone":
        kind, value = cv.PHONE, egyptian_phone(identity.phone_raw)
    else:
        kind, value = cv.EMAIL, clean_email(identity.email_raw)
    if not value:
        return False
    return (
        ContactPoint.objects.filter(kind=kind, status=cv.ACTIVE, value=value)
        .exclude(customer_id=customer_id)
        .exists()
    )


def _open_conflict(
    *, code, ref_type, external_id, customer_id, field_name, rule, crm_hash, src_hash
):
    _, created = Conflict.objects.get_or_create(
        source_id=code,
        entity=ref_type,
        source_pk=external_id,
        field_name=field_name,
        source_value_hash=src_hash,
        status=sv.CONFLICT_OPEN,
        defaults={"customer_id": customer_id, "rule": rule, "crm_value_hash": crm_hash},
    )
    return created


def _deletion_recorded(code, ref_type, external_id) -> bool:
    """A source deletion is recorded once per account, whatever staff later did with it."""
    return Conflict.objects.filter(
        source_id=code,
        entity=ref_type,
        source_pk=external_id,
        rule="source_record_deleted",
    ).exists()


def baselines_installed() -> bool:
    """Whether `sync.identity_baseline` exists (migration `channel_sync.0002_hardening`). Until
    the owner applies it, staff review actions must keep working: no baseline is written, and
    `detect_changes` records it on its first observation after the migration."""
    from django.db.migrations.recorder import MigrationRecorder

    return ("channel_sync", "0002_hardening") in MigrationRecorder(connection).applied_migrations()


def save_baseline(identity: Identity, customer_id) -> None:
    # Baselines belong to the website channels' `sync.source` rows; explicitly resolved sources
    # (Shopify, B049) have none, so they keep no baseline (T037 §5.6).
    if identity.channel in EXPLICIT_ONLY or not baselines_installed():
        return
    hashes = identity_hashes(identity)
    IdentityBaseline.objects.update_or_create(
        source_id=identity.channel,
        reference_type=identity.reference_type,
        external_id=identity.external_id,
        defaults={
            "customer_id": customer_id,
            "name_hash": hashes["name"],
            "phone_hash": hashes["phone"],
            "email_hash": hashes["email"],
            "observed_at": timezone.now(),
        },
    )


def changed_identity_fields(current: dict[str, str], baseline) -> list[str]:
    stored = {
        "name": baseline.name_hash,
        "phone": baseline.phone_hash,
        "email": baseline.email_hash,
    }
    return [f for f in ("name", "phone", "email") if current[f] != stored[f]]


def detect_changes(channel: str | None = None) -> Counter:
    """Observe every active channel link once. Idempotent: an unchanged identity does nothing; a
    change opens one conflict per field and observed value and is never applied."""
    outcome: Counter = Counter()
    systems = [channel] if channel else [cv.SOURCE_KENT_FINE_TOUCH, cv.SOURCE_KENT_WNL]
    live = _live_identities(channel)
    links = ExternalReference.objects.filter(
        status=cv.ACTIVE,
        system__in=systems,
        reference_type__in=sorted({ref for (_, ref) in _MIRROR_TABLE}),
    ).values_list("id", "system", "reference_type", "external_id", "customer_id")
    baselines = {
        (b.source_id, b.reference_type, b.external_id): b
        for b in IdentityBaseline.objects.filter(source_id__in=systems)
    }
    for _link_id, code, ref_type, ext_id, customer_id in links:
        identity = live.get((code, ref_type, ext_id))
        if identity is None:
            state = _mirror_row_state(code, ref_type, ext_id)
            if state == "live":
                outcome["not_an_identity_now"] += 1  # e.g. a guest order later given an account
                continue
            if ref_type != "customer_account":
                outcome["source_record_removed_link_kept"] += 1  # sales show "removed at source"
                continue
            if state != "deleted" or _deletion_recorded(code, ref_type, ext_id):
                outcome["source_account_deleted_link_kept"] += 1
                continue
            _open_conflict(
                code=code,
                ref_type=ref_type,
                external_id=ext_id,
                customer_id=customer_id,
                field_name="*",
                rule="source_record_deleted",
                crm_hash="",
                src_hash="",
            )
            outcome["source_account_deleted_recorded"] += 1
            continue
        baseline = baselines.get((code, ref_type, ext_id))
        if baseline is None or baseline.customer_id != customer_id:
            save_baseline(identity, customer_id)  # first observation of this link
            outcome["baseline_recorded"] += 1
            continue
        current = identity_hashes(identity)
        changed = changed_identity_fields(current, baseline)
        if not changed:
            outcome["unchanged"] += 1
            continue
        crm = _crm_hashes(customer_id)
        with transaction.atomic():
            for field_name in changed:
                other = field_name != "name" and _owned_by_other(identity, field_name, customer_id)
                if _open_conflict(
                    code=code,
                    ref_type=ref_type,
                    external_id=ext_id,
                    customer_id=customer_id,
                    field_name=field_name,
                    rule=change_rule(field_name, other),
                    crm_hash=crm[field_name],
                    src_hash=current[field_name],
                ):
                    outcome[f"conflict:{field_name}"] += 1
            save_baseline(identity, customer_id)
    return outcome
