# ruff: noqa: E501
"""Channel identity → CRM customer resolution (B040 D2/D3; T028; master model §6).

For every channel identity in the mirrors that has no active CRM link and no review yet:
- a valid normalised phone owned by exactly one active CRM customer, with no conflicting evidence
  → link (`crm.external_reference`);
- a valid phone nobody owns, no e-mail owned by another customer, no test signs → create a CRM
  customer (provenance = the channel) and link it;
- everything else → `crm.identity_review` for staff. Nothing is ever merged automatically.

"Conflicting evidence" (documented in T028 §5): the identity's e-mail belongs to a different CRM
customer; the phone owner is not active; or both names are written in the same script and share
no word. Names in different scripts (Arabic / Latin) are not compared: a transliteration is not
evidence either way.

Identities: Kent Fine Touch customer accounts and guest-order contacts; Kent WNL order contacts
and quotation-request contacts. Reviews and contact messages are never used to create customers.
Records confirmed as tests (D7) are skipped. Idempotent: re-running finds nothing new.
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
    ConfirmedTestRecord,
    ContactPoint,
    Customer,
    ExternalReference,
    IdentityReview,
)
from apps.crm.normalization import InvalidEmail, InvalidPhone, normalize_email, normalize_phone

ACTOR = None  # system actor: the audit trail records "system" and the database login

_EG_MOBILE = re.compile(r"^0?(1[0125]\d{8})$")
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_TEST_SIGNS = re.compile(r"(?<![a-z])(test|testing|dummy|demo)(?![a-z])|تجرب|اختبار", re.IGNORECASE)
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


def has_test_signs(*values: str | None) -> bool:
    return any(_TEST_SIGNS.search(v or "") for v in values)


@dataclass(frozen=True)
class Identity:
    channel: str
    reference_type: str
    external_id: str
    test_entity: str  # crm.confirmed_test_record entity of the underlying record
    name: str
    phone_raw: str
    email_raw: str
    # Submitted from a local development address (e.g. a quote request whose page was
    # 127.0.0.1 or localhost): a test sign, never a customer.
    local_origin: bool = False


# Mirror queries (schema/table names are constants). Only live (not tombstoned) rows.
_QUERIES = (
    (
        cv.SOURCE_KENT_FINE_TOUCH,
        "customer_account",
        "customer_account",
        "SELECT id::text, concat_ws(' ', nullif(btrim(first_name), ''), nullif(btrim(last_name), '')),"
        " coalesce(phone, ''), coalesce(email, ''), false FROM src_kent_fine_touch.customer"
        " WHERE sync_deleted_at IS NULL ORDER BY created_at NULLS LAST, id",
    ),
    (
        cv.SOURCE_KENT_FINE_TOUCH,
        "order_contact",
        "order",
        "SELECT id::text, coalesce(contact->>'name', ''), coalesce(contact->>'phone', ''),"
        " coalesce(contact->>'email', ''), false FROM src_kent_fine_touch.\"order\""
        " WHERE sync_deleted_at IS NULL AND customer_id IS NULL ORDER BY placed_at NULLS LAST, id",
    ),
    (
        cv.SOURCE_KENT_WNL,
        "order_contact",
        "order",
        "SELECT id::text, coalesce(name, ''), coalesce(phone, ''), coalesce(email, ''), false"
        ' FROM src_kent_wnl."order" WHERE sync_deleted_at IS NULL ORDER BY created_at NULLS LAST, id',
    ),
    (
        cv.SOURCE_KENT_WNL,
        "quote_contact",
        "quote_request",
        "SELECT id::text, coalesce(name, ''), coalesce(phone, ''), coalesce(email, ''),"
        r" coalesce(page_url, '') ~* '^https?://(localhost|127\.|0\.0\.0\.0|\[::1\])'"
        " FROM src_kent_wnl.quote_request WHERE sync_deleted_at IS NULL ORDER BY created_at NULLS LAST, id",
    ),
)


def pending_identities(channel: str | None = None) -> list[Identity]:
    linked = set(
        ExternalReference.objects.filter(status=cv.ACTIVE).values_list(
            "system", "reference_type", "external_id"
        )
    )
    reviewed = set(
        IdentityReview.objects.values_list("source_system_id", "reference_type", "external_id")
    )
    tests = set(
        ConfirmedTestRecord.objects.filter(status=cv.TEST_MARK_ACTIVE).values_list(
            "channel_id", "entity", "source_pk"
        )
    )
    result: list[Identity] = []
    with connection.cursor() as cur:
        for code, ref_type, entity, sql in _QUERIES:
            if channel and code != channel:
                continue
            cur.execute(sql)
            for ext_id, name, phone, email, local in cur.fetchall():
                key = (code, ref_type, ext_id)
                if key in linked or key in reviewed or (code, entity, ext_id) in tests:
                    continue
                result.append(
                    Identity(code, ref_type, ext_id, entity, name or "", phone, email, bool(local))
                )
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
    """The D3 decision for one identity (reads the CRM only)."""
    phone = egyptian_phone(identity.phone_raw)
    email = clean_email(identity.email_raw)
    signals = []
    if identity.email_raw.strip() and email is None:
        signals.append("email_invalid")
    if identity.local_origin or has_test_signs(identity.name, identity.email_raw):
        sign = "local_origin" if identity.local_origin else "test_signs"
        return Decision("review", reason="suspected_test_record", evidence=(sign, *signals))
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
    if names_conflict(identity.name, customer.full_name or customer.organization_name):
        return Decision(
            "review",
            reason="name_conflict_for_phone",
            candidates=(owner,),
            evidence=("phone_match", "name_differs"),
        )
    return Decision("link", customer_id=owner, evidence=("phone_match",))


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


def resolve(channel: str | None = None) -> Counter:
    """Resolve every pending identity. Each identity is its own transaction."""
    outcome: Counter = Counter()
    for identity in pending_identities(channel):
        decision = decide(identity)
        try:
            with transaction.atomic():
                if decision.action == "link":
                    crm_services.link_external_reference(
                        decision.customer_id,
                        system=identity.channel,
                        reference_type=identity.reference_type,
                        external_id=identity.external_id,
                        actor=ACTOR,
                    )
                    save_baseline(identity, decision.customer_id)
                elif decision.action == "create":
                    save_baseline(identity, create_customer_for(identity))
                else:
                    review_services.open_identity_review(
                        source_system=identity.channel,
                        reference_type=identity.reference_type,
                        external_id=identity.external_id,
                        reason=decision.reason,
                        candidates=[str(c) for c in decision.candidates],
                        evidence={"signals": list(decision.evidence)},
                    )
            outcome[
                decision.action if decision.action != "review" else f"review:{decision.reason}"
            ] += 1
        except DomainError as exc:
            # A CRM rule refused the automatic action: hand it to staff instead.
            review_services.open_identity_review(
                source_system=identity.channel,
                reference_type=identity.reference_type,
                external_id=identity.external_id,
                reason="conflicting_evidence",
                evidence={"signals": [f"crm_rule:{exc.code}"[:60]]},
            )
            outcome["review:conflicting_evidence"] += 1
    return outcome


def find_identity(channel: str, reference_type: str, external_id: str) -> Identity | None:
    for code, ref_type, entity, sql in _QUERIES:
        if code != channel or ref_type != reference_type:
            continue
        with connection.cursor() as cur:
            cur.execute(f"SELECT * FROM ({sql}) q WHERE q.id = %s", [external_id])  # noqa: S608
            row = cur.fetchone()
        if row:
            return Identity(
                code, ref_type, row[0], entity, row[1] or "", row[2], row[3], bool(row[4])
            )
    return None


def contact_owners(identity: Identity) -> dict:
    """Read-only review evidence: active CRM customers owning this identity's phone number or
    e-mail address (customer id → shared contact kinds). Same normalisation as `decide`; used to
    show staff that a record held for review (for example a suspected test record) shares its
    contact details with an existing customer. Nothing is linked, merged or classified here."""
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
            if channel and code != channel:
                continue
            cur.execute(sql)
            for ext_id, name, phone, email, local in cur.fetchall():
                found[(code, ref_type, ext_id)] = Identity(
                    code, ref_type, ext_id, entity, name or "", phone, email, bool(local)
                )
    return found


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
    if not baselines_installed():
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
