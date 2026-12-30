"""Marketing attribution (B047 / T036).

- Click-to-message ads (Messenger referral, WhatsApp referral with ctwa_clid) ->
  `click_to_message_ad` on the conversation, which also switches its window basis.
- Comments on ad posts -> `ad_comment` (the webhook says the post is promoted, or the post is a
  known ad post); other comments -> `organic_comment`.
- Lead Ads -> `lead_ad` with ad, ad set, campaign and form IDs.
Only Engagement Center (native) orders are attributed: website sales have no reliable link.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.utils import timezone

from apps.messaging import vocabulary as v


def known_ad_of_post(post_id: str):
    """The latest ad attribution naming this post (an ad post known from earlier ad traffic)."""
    from apps.messaging.models import Attribution

    if not post_id:
        return None
    return (
        Attribution.objects.filter(post_id=post_id, source__in=v.AD_SOURCES)
        .order_by("-captured_at", "-id")
        .first()
    )


def known_ad_post(post_id: str) -> bool:
    return known_ad_of_post(post_id) is not None


def comment_source(post_id: str, *, promoted: bool) -> str:
    return v.A_AD_COMMENT if promoted or known_ad_post(post_id) else v.A_ORGANIC_COMMENT


def from_referral(referral, *, conversation, customer_id=None):
    from apps.messaging.models import Attribution

    source = v.A_CLICK_TO_MESSAGE if referral.is_ad else v.A_ORGANIC_MESSAGE
    # Meta reports one ad click both as a referral event and on the first message: the same
    # source and ad in one conversation is one attribution (reports count it once).
    existing = Attribution.objects.filter(
        conversation=conversation,
        source=source,
        ad_id=referral.ad_id[:64],
        ctwa_clid=referral.ctwa_clid[:200],
    ).first()
    if existing is not None:
        return existing
    return Attribution.objects.create(
        source=source,
        ad_id=referral.ad_id[:64],
        post_id=referral.post_id[:128],
        ctwa_clid=referral.ctwa_clid[:200],
        source_url=referral.source_url[:500] if referral.source_url.startswith("http") else "",
        headline=referral.headline[: v.HEADLINE_MAX],
        conversation=conversation,
        customer_id=customer_id,
        captured_at=timezone.now(),
    )


def for_comment(*, conversation, post_id: str, promoted: bool, customer_id=None):
    from apps.messaging.models import Attribution

    source = comment_source(post_id, promoted=promoted)
    existing = Attribution.objects.filter(conversation=conversation, source=source).first()
    if existing is not None:
        return existing
    # A comment on a post known as an ad carries that ad's IDs, so campaign reports count it.
    ad_id = campaign_id = adset_id = ""
    known = known_ad_of_post(post_id) if source == v.A_AD_COMMENT else None
    if known is not None:
        ad_id, campaign_id, adset_id = known.ad_id, known.campaign_id, known.adset_id
        if ad_id and not campaign_id:
            campaign_id, adset_id = campaign_of_ad(ad_id)
            adset_id = known.adset_id or adset_id
    return Attribution.objects.create(
        source=source,
        ad_id=ad_id,
        campaign_id=campaign_id,
        adset_id=adset_id,
        post_id=post_id[:128],
        conversation=conversation,
        customer_id=customer_id,
        captured_at=timezone.now(),
    )


def campaign_of_ad(ad_id: str) -> tuple[str, str]:
    """(campaign_id, adset_id) of an ad from imported insights, when known."""
    from apps.messaging.models import AdInsightDaily

    if not ad_id:
        return "", ""
    row = (
        AdInsightDaily.objects.filter(ad_id=ad_id)
        .order_by("-day")
        .values_list("campaign_id", "adset_id")
        .first()
    )
    return row or ("", "")


def record_insight(
    *,
    day: date,
    ad_id: str,
    spend: Decimal,
    campaign_id: str = "",
    campaign_name: str = "",
    adset_id: str = "",
    ad_name: str = "",
    ad_account_id: str = "",
    currency: str = "EGP",
    impressions: int = 0,
    clicks: int = 0,
    leads: int = 0,
):
    """Upsert one day of an ad's figures (an import, never a live Marketing API call)."""
    from apps.messaging.models import AdInsightDaily

    row, _ = AdInsightDaily.objects.update_or_create(
        day=day,
        ad_id=ad_id,
        defaults={
            "ad_account_id": ad_account_id,
            "campaign_id": campaign_id,
            "campaign_name": campaign_name,
            "adset_id": adset_id,
            "ad_name": ad_name,
            "spend": spend,
            "currency": currency,
            "impressions": impressions,
            "clicks": clicks,
            "leads": leads,
            "imported_at": timezone.now(),
        },
    )
    return row
