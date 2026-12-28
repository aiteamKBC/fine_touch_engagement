"""Staff decisions on channel data in the central CRM (B040 D3, D7, D11, D15; T028).

Identity review, the Master Product Catalogue and confirmed test records are CRM-only tables
(crm.0006) that no external system writes, so they are maintained here through the ORM with row
locks. Customer records themselves still change only through the CRM SQL operations
(`apps.crm.services`). Nothing here merges customers or products automatically: every link is a
recorded staff decision with an actor reference.
"""

from __future__ import annotations

from uuid import UUID

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.errors import Conflict, DomainError, NotFound
from apps.crm import services as crm_services
from apps.crm import vocabulary as v
from apps.crm.models import (
    ChannelProductLink,
    ConfirmedTestRecord,
    Customer,
    ExternalReference,
    IdentityReview,
    MasterProduct,
    SourceSystem,
)


def actor_reference(actor) -> str:
    return crm_services._actor_reference(actor)  # noqa: SLF001 (same module family)


def _sales_channel(code: str) -> SourceSystem:
    channel = SourceSystem.objects.filter(
        code=code, kind=v.KIND_SALES_CHANNEL, is_active=True
    ).first()
    if channel is None:
        raise DomainError(code="unknown_channel", fields={"channel": ["unknown_channel"]})
    return channel


# --- identity review (D3) ----------------------------------------------------------------------
def open_identity_review(
    *,
    source_system: str,
    reference_type: str,
    external_id: str,
    reason: str,
    candidates: list[str] | None = None,
    evidence: dict | None = None,
) -> IdentityReview:
    """The open review for this channel identity, created if needed (one open per identity)."""
    if reason not in v.REVIEW_REASONS or reference_type not in v.REVIEW_REFERENCE_TYPES:
        raise DomainError(code="invalid_review")
    with transaction.atomic():
        existing = (
            IdentityReview.objects.select_for_update()
            .filter(
                source_system_id=source_system,
                reference_type=reference_type,
                external_id=external_id,
                status=v.REVIEW_OPEN,
            )
            .first()
        )
        if existing:
            return existing
        return IdentityReview.objects.create(
            source_system_id=source_system,
            reference_type=reference_type,
            external_id=external_id,
            reason=reason,
            candidates=[str(c) for c in (candidates or [])],
            evidence=evidence or {},
        )


def open_or_update_review(
    *,
    source_system: str,
    reference_type: str,
    external_id: str,
    reason: str,
    candidates: list[str] | None = None,
    evidence: dict | None = None,
) -> IdentityReview:
    """A genuine identity conflict for staff. When the identity already has an open review whose
    reason the final B042 rules retired (a suspected-test flag, or a phone owner with a
    differently spelled name), that review becomes the conflict review: its reason, candidates
    and evidence are replaced, so one open review per identity still holds."""
    with transaction.atomic():
        existing = (
            IdentityReview.objects.select_for_update()
            .filter(
                source_system_id=source_system,
                reference_type=reference_type,
                external_id=external_id,
                status=v.REVIEW_OPEN,
                reason__in=v.SUPERSEDED_REVIEW_REASONS,
            )
            .first()
        )
        if existing is None:
            return open_identity_review(
                source_system=source_system,
                reference_type=reference_type,
                external_id=external_id,
                reason=reason,
                candidates=candidates,
                evidence=evidence,
            )
        if reason not in v.REVIEW_REASONS or reason in v.SUPERSEDED_REVIEW_REASONS:
            raise DomainError(code="invalid_review")
        existing.reason = reason
        existing.candidates = [str(c) for c in (candidates or [])]
        existing.evidence = evidence or {}
        existing.save()
        return existing


def close_superseded_review(
    *, source_system: str, reference_type: str, external_id: str, customer_id, status: str
) -> bool:
    """Close an open review whose reason the final B042 rules retired, once the system has linked
    the record (`linked`) or created its customer (`created`) under the normal identity rules.
    Resolved by the system; the review row is kept. True when one was closed."""
    if status not in ("linked", "created"):
        raise DomainError(code="invalid_review")
    with transaction.atomic():
        review = (
            IdentityReview.objects.select_for_update()
            .filter(
                source_system_id=source_system,
                reference_type=reference_type,
                external_id=external_id,
                status=v.REVIEW_OPEN,
                reason__in=v.SUPERSEDED_REVIEW_REASONS,
            )
            .first()
        )
        if review is None:
            return False
        review.status = status
        review.customer_id = customer_id
        review.resolved_by_reference = actor_reference(None)
        review.resolved_at = timezone.now()
        review.save()
        return True


def is_linked(review: IdentityReview) -> bool:
    return ExternalReference.objects.filter(
        system=review.source_system_id,
        reference_type=review.reference_type,
        external_id=review.external_id,
        status=v.ACTIVE,
    ).exists()


def refuse_if_linked(review: IdentityReview) -> None:
    """A record already captured and linked (for example a former suspected-test flag) is never
    linked or created again: the open review is only closed (B042 §1)."""
    if is_linked(review):
        raise Conflict(code="record_already_linked")


def _lock_open_review(review_id: UUID) -> IdentityReview:
    review = IdentityReview.objects.select_for_update().filter(pk=review_id).first()
    if review is None:
        raise NotFound(code="review_not_found")
    if review.status != v.REVIEW_OPEN:
        raise Conflict(code="review_already_resolved")
    return review


def resolve_review_link(
    review_id: UUID, customer_id: UUID, *, actor, context=None
) -> IdentityReview:
    """Staff confirm that the channel identity is this existing CRM customer."""
    with transaction.atomic():
        review = _lock_open_review(review_id)
        refuse_if_linked(review)
        # A candidate merged since the review was opened is represented by the survivor.
        merged_into = (
            Customer.objects.filter(pk=customer_id, status=v.MERGED)
            .values_list("merged_into_id", flat=True)
            .first()
        )
        customer_id = merged_into or customer_id
        if not Customer.objects.filter(pk=customer_id, status=v.ACTIVE).exists():
            raise DomainError(code="customer_not_active", fields={"customer_id": ["inactive"]})
        crm_services.link_external_reference(
            customer_id,
            system=review.source_system_id,
            reference_type=review.reference_type,
            external_id=review.external_id,
            actor=actor,
            context=context,
        )
        review.status = "linked"
        review.customer_id = customer_id
        review.resolved_by_reference = actor_reference(actor)
        review.resolved_at = timezone.now()
        review.save()
        return review


def complete_review_created(review_id: UUID, customer_id: UUID, *, actor) -> IdentityReview:
    """Record that staff created a new customer for this identity (creation and linking were
    done by the caller through the CRM operations in the same transaction)."""
    review = _lock_open_review(review_id)
    review.status = "created"
    review.customer_id = customer_id
    review.resolved_by_reference = actor_reference(actor)
    review.resolved_at = timezone.now()
    review.save()
    return review


def dismiss_review(review_id: UUID, *, actor) -> IdentityReview:
    """Staff decide not to link the identity to any customer (for example a test record)."""
    with transaction.atomic():
        review = _lock_open_review(review_id)
        review.status = "dismissed"
        review.resolved_by_reference = actor_reference(actor)
        review.resolved_at = timezone.now()
        review.save()
        return review


# --- Master Product Catalogue (D11, D15) -------------------------------------------------------
def create_master_product(
    *, kind: str, name_ar: str, name_en: str, product_code: str | None, notes: str = "", actor
) -> MasterProduct:
    name_ar, name_en = (name_ar or "").strip(), (name_en or "").strip()
    if kind not in v.MASTER_KINDS:
        raise DomainError(code="invalid_kind", fields={"kind": ["invalid"]})
    if not (name_ar or name_en):
        raise DomainError(code="name_required", fields={"name_ar": ["required"]})
    code = (product_code or "").strip() or None
    try:
        with transaction.atomic():
            return MasterProduct.objects.create(
                kind=kind,
                name_ar=name_ar[:300],
                name_en=name_en[:300],
                product_code=code,
                notes=(notes or "")[:1000],
                created_by_reference=actor_reference(actor),
            )
    except IntegrityError as exc:
        raise Conflict(code="product_code_in_use", fields={"product_code": ["in_use"]}) from exc


def _activate(master: MasterProduct) -> None:
    if master.status == v.MASTER_PROPOSED:
        master.status = v.MASTER_ACTIVE
        master.save(update_fields=["status"])


def link_listing(
    master_id: UUID,
    *,
    channel: str,
    product_pk: str,
    variant_pk: str = "",
    configuration_note: str = "",
    actor,
) -> ChannelProductLink:
    """Staff link a channel listing (product, or one variant) to a master product: confirmed."""
    _sales_channel(channel)
    product_pk = (product_pk or "").strip()
    if not product_pk:
        raise DomainError(code="product_required", fields={"product_pk": ["required"]})
    try:
        with transaction.atomic():
            master = MasterProduct.objects.select_for_update().filter(pk=master_id).first()
            if master is None or master.status == v.MASTER_RETIRED:
                raise NotFound(code="master_product_not_found")
            now = timezone.now()
            link = (
                ChannelProductLink.objects.select_for_update()
                .filter(
                    master_product=master,
                    channel_id=channel,
                    source_product_pk=product_pk,
                    source_variant_pk=variant_pk,
                    link_status__in=(v.LINK_SUGGESTED, v.LINK_CONFIRMED),
                )
                .first()
            )
            if link is None:
                link = ChannelProductLink(
                    master_product=master,
                    channel_id=channel,
                    source_product_pk=product_pk,
                    source_variant_pk=variant_pk,
                )
            link.link_status = v.LINK_CONFIRMED
            link.configuration_note = (configuration_note or "")[:500]
            link.decided_by_reference = actor_reference(actor)
            link.decided_at = now
            link.save()
            _activate(master)
            return link
    except IntegrityError as exc:
        raise Conflict(code="listing_already_linked") from exc


def decide_link(link_id: UUID, *, confirm: bool, actor) -> ChannelProductLink:
    """Confirm or reject a suggested link."""
    try:
        with transaction.atomic():
            link = ChannelProductLink.objects.select_for_update().filter(pk=link_id).first()
            if link is None:
                raise NotFound(code="link_not_found")
            if link.link_status != v.LINK_SUGGESTED:
                raise Conflict(code="link_already_decided")
            link.link_status = v.LINK_CONFIRMED if confirm else v.LINK_REJECTED
            link.decided_by_reference = actor_reference(actor)
            link.decided_at = timezone.now()
            link.save()
            if confirm:
                _activate(MasterProduct.objects.select_for_update().get(pk=link.master_product_id))
            return link
    except IntegrityError as exc:
        raise Conflict(code="listing_already_linked") from exc


def suggest_link(
    master: MasterProduct,
    *,
    channel: str,
    product_pk: str,
    score: float,
    evidence: dict,
) -> ChannelProductLink | None:
    """A matcher suggestion (never confirmed automatically). Skips listings that already have a
    confirmed link or a live/rejected link to this master product."""
    if ChannelProductLink.objects.filter(
        channel_id=channel, source_product_pk=product_pk, link_status=v.LINK_CONFIRMED
    ).exists():
        return None
    if ChannelProductLink.objects.filter(
        master_product=master, channel_id=channel, source_product_pk=product_pk
    ).exists():
        return None
    return ChannelProductLink.objects.create(
        master_product=master,
        channel_id=channel,
        source_product_pk=product_pk,
        source_variant_pk="",
        match_score=round(score, 4),
        match_evidence=evidence,
    )


# --- confirmed test records (D7, retired for new marks by B042, 2026-12-28) ----------------------
def mark_test_record(
    *, channel: str, entity: str, source_pk: str, reason: str, actor
) -> ConfirmedTestRecord:
    """Retired (final B042 owner decision, 2026-12-28): records are never classified as tests,
    automatically or by a review decision, and a test mark no longer excludes anything. UAT
    records are removed from business figures only through the controlled Super Admin UAT
    cleanup (`apps.business.uat_cleanup`). Existing marks stay readable and can be withdrawn."""
    raise DomainError(code="test_classification_retired")


def withdraw_test_mark(mark_id: UUID, *, actor) -> ConfirmedTestRecord:
    with transaction.atomic():
        mark = ConfirmedTestRecord.objects.select_for_update().filter(pk=mark_id).first()
        if mark is None:
            raise NotFound(code="test_mark_not_found")
        if mark.status != v.TEST_MARK_ACTIVE:
            raise Conflict(code="test_mark_not_active")
        mark.status = v.TEST_MARK_WITHDRAWN
        mark.withdrawn_at = timezone.now()
        mark.save()
        return mark
