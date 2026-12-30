"""Meta Lead Ads (B047 / T036).

A `leadgen` webhook creates a `LeadAdSubmission` (awaiting retrieval). The provider retrieves the
form data: with the Meta adapter only once Leads Retrieval is approved
(FTEC_META_LEADS_RETRIEVAL_APPROVED; otherwise `retrieval_not_approved`, kept and retried after
approval); the simulated adapter returns synthetic data. Processing keeps only the name, phone,
e-mail and the business's own questions; a single active owner of the phone becomes the customer,
otherwise the opportunity holds the contact name and number unregistered (B036 rules); an
attribution records the ad, ad set, campaign and form. Routing picks the owner and an open
opportunity is created (source `meta_lead_ad`, kind enquiry, follow-up due within the
first-response target); without an eligible owner the submission waits for a Super Admin
(`awaiting_assignment`). A repeated leadgen ID changes nothing.
"""

from __future__ import annotations

from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.errors import Conflict, NotFound
from apps.messaging import identity, registry
from apps.messaging import vocabulary as v


def minimise(field_data: list) -> dict:
    """Pure: keep name, phone, e-mail and the business's own questions; drop the standard
    personal fields Meta offers (date of birth, gender, address, national ID, ...)."""
    kept: dict = {}
    answers: dict = {}
    for row in field_data or []:
        name = str((row or {}).get("name") or "").strip().lower()[:80]
        values = [str(x)[: v.LEAD_ANSWER_MAX] for x in (row or {}).get("values") or []]
        if not name or not values or name in v.LEAD_DROPPED_FIELDS:
            continue
        alias = v.LEAD_FIELD_ALIASES.get(name)
        if alias:
            kept[alias] = values[0]
        else:
            answers[name] = values[0] if len(values) == 1 else values[:10]
    if "full_name" not in kept and ("first_name" in kept or "last_name" in kept):
        kept["full_name"] = " ".join(
            x for x in (kept.pop("first_name", ""), kept.pop("last_name", "")) if x
        )
    kept.pop("first_name", None)
    kept.pop("last_name", None)
    if answers:
        kept["answers"] = answers
    return kept


def receive(account, item) -> str:
    """Store a leadgen event (idempotent on leadgen ID) and process it in the same transaction."""
    from apps.messaging.models import LeadAdSubmission

    if LeadAdSubmission.objects.filter(leadgen_id=item.leadgen_id).exists():
        return "duplicate"
    try:
        with transaction.atomic():
            submission = LeadAdSubmission.objects.create(
                channel_account=account,
                leadgen_id=item.leadgen_id,
                form_id=item.form_id,
                ad_id=item.ad_id,
                adset_id=item.adset_id,
                created_time=item.created_time,
                status=v.L_AWAITING_RETRIEVAL,
            )
    except IntegrityError:
        return "duplicate"
    process(submission)
    return "applied"


def _phone(field_data: dict) -> str:
    return identity.normalised_phone(field_data.get("phone") or "")


def process(submission, *, owner=None) -> str:
    """Retrieve (when needed), match, attribute and open the opportunity. Returns the status."""
    from apps.leads import services as leads
    from apps.leads import vocabulary as lv
    from apps.messaging import attribution, routing
    from apps.messaging.models import Attribution

    now = timezone.now()
    if submission.status in (v.L_PROCESSED, v.L_DUPLICATE):
        return submission.status
    submission.attempts += 1
    if not submission.field_data:
        fetched = registry.get_provider().fetch_lead(
            registry.account_ref(submission.channel_account), submission.leadgen_id
        )
        if not fetched.ok:
            submission.status = v.L_NOT_APPROVED if fetched.not_approved else v.L_FAILED
            if fetched.error_code == "sending_unavailable":  # provider disabled
                submission.status = v.L_AWAITING_RETRIEVAL
            submission.error_code = fetched.error_code[:60]
            submission.save(update_fields=["status", "error_code", "attempts"])
            return submission.status
        submission.field_data = minimise(fetched.field_data)
        submission.campaign_id = submission.campaign_id or fetched.campaign_id[:64]
        submission.adset_id = submission.adset_id or fetched.adset_id[:64]
        submission.ad_id = submission.ad_id or fetched.ad_id[:64]
        submission.form_id = submission.form_id or fetched.form_id[:64]
    if not submission.campaign_id and submission.ad_id:
        campaign, adset = attribution.campaign_of_ad(submission.ad_id)
        submission.campaign_id = campaign
        submission.adset_id = submission.adset_id or adset
    phone = _phone(submission.field_data)
    owners = identity.phone_owners(phone) if phone else []
    customer_id = owners[0] if len(owners) == 1 else None
    submission.customer_id = customer_id
    if submission.attribution_id is None:
        submission.attribution = Attribution.objects.create(
            source=v.A_LEAD_AD,
            campaign_id=submission.campaign_id,
            adset_id=submission.adset_id,
            ad_id=submission.ad_id,
            form_id=submission.form_id,
            customer_id=customer_id,
            captured_at=now,
        )
    if owner is None:
        owner = routing.pick_assignee(None)
    if owner is None:
        submission.status = v.L_AWAITING_ASSIGNMENT
        submission.error_code = ""
        submission.save()
        return submission.status
    target_minutes = int(getattr(settings, "FTEC_MESSAGING_FIRST_RESPONSE_TARGET_MINUTES", 15))
    opportunity = leads.open_opportunity(
        kind=lv.KIND_ENQUIRY,
        source_channel=v.LEAD_SOURCE_LEAD_AD,
        owner=owner,
        created_by=owner,
        registration=lv.REGISTERED if customer_id else lv.PENDING,
        customer_reference=str(customer_id) if customer_id else "",
        customer_id=customer_id,
        contact_e164="" if customer_id else phone,
        contact_name=(submission.field_data.get("full_name") or "")[: lv.CONTACT_NAME_MAX_LENGTH],
        interest_summary=_interest(submission.field_data),
        follow_up_due_at=now + timedelta(minutes=target_minutes),
    )
    submission.opportunity = opportunity
    submission.status = v.L_PROCESSED
    submission.processed_at = now
    submission.error_code = ""
    submission.save()
    Attribution.objects.filter(pk=submission.attribution_id).update(opportunity=opportunity)
    audit.record(
        "messaging.lead_assigned",
        target=submission,
        system=True,
        metadata={
            "opportunity_id": str(opportunity.pk),
            "owner_id": str(owner.pk),
            "customer_matched": customer_id is not None,
            "automatic": True,
        },
    )
    return submission.status


def _interest(field_data: dict) -> str:
    answers = field_data.get("answers") or {}
    parts = [f"{k}: {val}" for k, val in answers.items() if isinstance(val, str)]
    return "; ".join(parts)[:500]


def assign(actor, submission_id, *, user_id, context=None):
    """Super Admin assigns a waiting submission: the opportunity is opened for that employee."""
    from apps.messaging.models import LeadAdSubmission
    from apps.messaging.services import eligible_assignee

    with transaction.atomic():
        submission = (
            LeadAdSubmission.objects.select_for_update(of=("self",))
            .select_related("channel_account")
            .filter(pk=submission_id)
            .first()
        )
        if submission is None:
            raise NotFound()
        if submission.status not in (v.L_AWAITING_ASSIGNMENT, v.L_FAILED):
            raise Conflict(code="lead_not_waiting")
        owner = eligible_assignee(user_id)
        status = process(submission, owner=owner)
        if status != v.L_PROCESSED:
            raise Conflict(code=submission.error_code or "lead_not_processed")
        audit.record(
            "messaging.lead_assigned",
            actor=actor,
            target=submission,
            context=context,
            metadata={"opportunity_id": str(submission.opportunity_id), "owner_id": str(owner.pk)},
        )
        return submission


def retry(actor, submission_id, *, context=None):
    from apps.messaging.models import LeadAdSubmission

    with transaction.atomic():
        submission = (
            LeadAdSubmission.objects.select_for_update(of=("self",))
            .select_related("channel_account")
            .filter(pk=submission_id)
            .first()
        )
        if submission is None:
            raise NotFound()
        if submission.status not in (v.L_FAILED, v.L_NOT_APPROVED, v.L_AWAITING_RETRIEVAL):
            raise Conflict(code="lead_not_retryable")
        process(submission)
        return submission


def retry_waiting() -> int:
    """Scheduled: retry retrievals waiting for approval or a provider (bounded)."""
    from apps.messaging.models import LeadAdSubmission

    ids = list(
        LeadAdSubmission.objects.filter(
            status__in=(v.L_NOT_APPROVED, v.L_AWAITING_RETRIEVAL), attempts__lt=50
        ).values_list("pk", flat=True)[:100]
    )
    for submission_id in ids:
        with transaction.atomic():
            submission = (
                LeadAdSubmission.objects.select_for_update(of=("self",))
                .select_related("channel_account")
                .get(pk=submission_id)
            )
            process(submission)
    return len(ids)


def _campaign_names(campaign_ids: set[str]) -> dict[str, str]:
    """Latest known campaign name from imported ad insights (validation 2026-12-29: the queue
    showed "Unnamed campaign" although the name was known)."""
    from apps.messaging.models import AdInsightDaily

    names: dict[str, str] = {}
    if not campaign_ids:
        return names
    rows = (
        AdInsightDaily.objects.filter(campaign_id__in=campaign_ids)
        .exclude(campaign_name="")
        .order_by("campaign_id", "-day")
        .values_list("campaign_id", "campaign_name")
    )
    for campaign_id, name in rows:
        names.setdefault(campaign_id, name)
    return names


def queue(*, status: str = "", page: int = 1, page_size: int = 25) -> dict:
    from apps.messaging.models import LeadAdSubmission

    qs = LeadAdSubmission.objects.select_related("channel_account").order_by("-created_at", "-id")
    if status:
        qs = qs.filter(status=status)
    page_size = max(1, min(int(page_size or 25), v.PAGE_SIZE_MAX))
    page = max(1, int(page or 1))
    count = qs.count()
    rows = list(qs[(page - 1) * page_size : page * page_size])
    names = _campaign_names({s.campaign_id for s in rows if s.campaign_id})
    return {
        "results": [
            {
                "id": str(s.pk),
                "account": {
                    "id": str(s.channel_account_id),
                    "display_name": s.channel_account.display_name,
                },
                "leadgen_id": s.leadgen_id,
                "form_id": s.form_id,
                "ad_id": s.ad_id,
                "campaign_id": s.campaign_id,
                "campaign_name": names.get(s.campaign_id, ""),
                "status": s.status,
                "full_name": (s.field_data or {}).get("full_name", ""),
                "has_phone": bool((s.field_data or {}).get("phone")),
                "has_email": bool((s.field_data or {}).get("email")),
                "customer_id": str(s.customer_id) if s.customer_id else None,
                "opportunity_id": str(s.opportunity_id) if s.opportunity_id else None,
                "error_code": s.error_code,
                "created_time": s.created_time,
                "created_at": s.created_at,
            }
            for s in rows
        ],
        "count": count,
        "page": page,
        "page_size": page_size,
    }
