"""Meta webhook payload normaliser (T033). Pure: no Django, no database, no network.

`normalise(payload)` turns one verified webhook body into typed events. Covered shapes (official
Meta Webhooks payloads):
- Messenger (`object: page`, `entry[].messaging[]` and `entry[].standby[]`): messages with text
  and attachments, echoes (`is_echo`: a message the Page sent from another tool, recorded as
  outbound), delivery and read watermarks, referrals (ads, links), reactions, thread control
  (`pass_thread_control`, `take_thread_control`, `request_thread_control`).
- Page feed (`entry[].changes[]`, field `feed`, item `comment`, verb add/edited/remove).
- Lead Ads (`entry[].changes[]`, field `leadgen`).
- Instagram (`object: instagram`): `messaging[]` (messages, story mentions, story replies,
  reactions, echoes) and `changes[]` field `comments`.
- WhatsApp (`object: whatsapp_business_account`, `entry[].changes[].value`): messages of every
  type (a contact may come without `wa_id`: the business-scoped user ID is used), statuses with
  errors, referrals from click-to-WhatsApp ads.
Anything else becomes `Unsupported` (kept in the raw store, never fails the delivery).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from apps.messaging import vocabulary as v


# --- typed events --------------------------------------------------------------------------------
@dataclass(frozen=True)
class Referral:
    source: str = ""  # ADS, SHORTLINK, ad, post, ...
    ref: str = ""
    ad_id: str = ""
    post_id: str = ""
    ctwa_clid: str = ""
    source_url: str = ""
    headline: str = ""

    @property
    def is_ad(self) -> bool:
        return bool(self.ad_id or self.ctwa_clid) or self.source.lower() in ("ads", "ad")


@dataclass(frozen=True)
class Media:
    mime: str = ""
    provider_id: str = ""
    caption: str = ""
    size: int | None = None


@dataclass(frozen=True)
class InboundMessage:
    """A message in a DM thread. `direction` outbound = an echo of a message the business sent
    from another tool (kept so the CRM has the full history)."""

    platform: str
    channel: str
    account_external_id: str
    scoped_id: str
    provider_message_id: str
    kind: str
    occurred_at: datetime
    body: str = ""
    direction: str = v.INBOUND
    phone: str = ""
    display_name: str = ""
    username: str = ""
    media: Media | None = None
    reply_to_provider_id: str = ""
    referral: Referral | None = None
    standby: bool = False
    from_app_id: str = ""


@dataclass(frozen=True)
class StatusUpdate:
    platform: str
    account_external_id: str
    status: str  # sent, delivered, read, failed
    occurred_at: datetime
    provider_message_id: str = ""  # WhatsApp wamid or a Messenger mid
    watermark: datetime | None = None  # Messenger/Instagram: everything up to this time
    scoped_id: str = ""
    error_code: str = ""
    error_title: str = ""


@dataclass(frozen=True)
class CommentEvent:
    platform: str
    channel: str
    account_external_id: str
    comment_id: str
    verb: str  # add, edited, remove
    occurred_at: datetime
    post_id: str = ""
    parent_id: str = ""
    root_id: str = ""
    from_id: str = ""
    from_name: str = ""
    username: str = ""
    body: str = ""
    permalink: str = ""
    from_business: bool = False
    is_ad_post: bool = False


@dataclass(frozen=True)
class LeadgenEvent:
    page_id: str
    leadgen_id: str
    form_id: str = ""
    ad_id: str = ""
    adset_id: str = ""
    created_time: datetime | None = None


@dataclass(frozen=True)
class ReferralEvent:
    platform: str
    channel: str
    account_external_id: str
    scoped_id: str
    referral: Referral
    occurred_at: datetime


@dataclass(frozen=True)
class HandoverEvent:
    platform: str
    channel: str
    account_external_id: str
    scoped_id: str
    action: str  # pass, take, request
    occurred_at: datetime
    new_owner_app_id: str = ""
    previous_owner_app_id: str = ""


@dataclass(frozen=True)
class ReactionEvent:
    platform: str
    channel: str
    account_external_id: str
    scoped_id: str
    provider_message_id: str
    action: str  # react, unreact
    occurred_at: datetime
    emoji: str = ""


@dataclass(frozen=True)
class Unsupported:
    reason: str
    detail: dict = field(default_factory=dict)


# --- helpers -------------------------------------------------------------------------------------
def _ts(value) -> datetime:
    """Meta timestamps: milliseconds (Messenger), seconds (WhatsApp, as string), ISO strings."""
    if value in (None, ""):
        return datetime.now(UTC)
    if isinstance(value, str) and not value.isdigit():
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return datetime.now(UTC)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    number = int(value)
    if number > 10**11:  # milliseconds
        return datetime.fromtimestamp(number / 1000, tz=UTC)
    return datetime.fromtimestamp(number, tz=UTC)


def _s(value, limit: int = 255) -> str:
    return ("" if value is None else str(value))[:limit]


def _phone(raw: str) -> str:
    digits = "".join(ch for ch in (raw or "") if ch.isdigit())
    return f"+{digits}" if 7 <= len(digits) <= 15 else ""


ATTACHMENT_KINDS = {
    "image": v.K_IMAGE,
    "audio": v.K_AUDIO,
    "video": v.K_VIDEO,
    "file": v.K_DOCUMENT,
    "sticker": v.K_STICKER,
    "location": v.K_LOCATION,
    "story_mention": v.K_STORY_MENTION,
    "ig_reel": v.K_VIDEO,
    "reel": v.K_VIDEO,
    "share": v.K_UNSUPPORTED,
    "fallback": v.K_UNSUPPORTED,
    "template": v.K_TEMPLATE,
}


def _referral_from_messenger(raw: dict | None) -> Referral | None:
    if not raw:
        return None
    context = raw.get("ads_context_data") or {}
    return Referral(
        source=_s(raw.get("source"), 40),
        ref=_s(raw.get("ref"), 250),
        ad_id=_s(raw.get("ad_id"), 64),
        post_id=_s(context.get("post_id"), 128),
        headline=_s(context.get("ad_title"), v.HEADLINE_MAX),
        source_url=_s(raw.get("referer_uri") or "", 500),
    )


def _referral_from_whatsapp(raw: dict | None) -> Referral | None:
    if not raw:
        return None
    source_type = _s(raw.get("source_type"), 40)
    return Referral(
        source=source_type,
        ad_id=_s(raw.get("source_id"), 64) if source_type == "ad" else "",
        post_id=_s(raw.get("source_id"), 128) if source_type == "post" else "",
        ctwa_clid=_s(raw.get("ctwa_clid"), 200),
        source_url=_s(raw.get("source_url"), 500),
        headline=_s(raw.get("headline"), v.HEADLINE_MAX),
    )


# --- Messenger and Instagram messaging -----------------------------------------------------------
def _messaging_event(platform: str, entry_id: str, item: dict, *, standby: bool) -> list:
    dm_channel = v.MESSENGER if platform == v.FACEBOOK else v.INSTAGRAM_DM
    sender = _s((item.get("sender") or {}).get("id"), 128)
    recipient = _s((item.get("recipient") or {}).get("id"), 128)
    occurred = _ts(item.get("timestamp"))
    events: list = []

    if "message" in item:
        message = item["message"] or {}
        echo = bool(message.get("is_echo"))
        # An echo is sent by the business: the person is the recipient.
        scoped = recipient if echo else sender
        if message.get("is_deleted"):
            return [Unsupported("message_deleted")]
        if message.get("is_unsupported"):
            kind, body, media = v.K_UNSUPPORTED, "", None
        else:
            kind, body, media = v.K_TEXT, _s(message.get("text"), v.BODY_MAX), None
            attachments = message.get("attachments") or []
            if attachments:
                first = attachments[0] or {}
                kind = ATTACHMENT_KINDS.get(first.get("type"), v.K_UNSUPPORTED)
                payload = first.get("payload") or {}
                if kind in v.MEDIA_KINDS:
                    media = Media(
                        mime=_s(payload.get("mime_type"), 100),
                        provider_id=_s(payload.get("attachment_id") or payload.get("id"), 255),
                    )
                elif kind == v.K_LOCATION:
                    coords = payload.get("coordinates") or {}
                    body = body or f"{coords.get('lat', '')},{coords.get('long', '')}"
        reply_to = message.get("reply_to") or {}
        if reply_to.get("story"):
            kind = v.K_STORY_REPLY if kind == v.K_TEXT else kind
        events.append(
            InboundMessage(
                platform=platform,
                channel=dm_channel,
                account_external_id=entry_id,
                scoped_id=scoped,
                provider_message_id=_s(message.get("mid")),
                kind=kind,
                body=body,
                occurred_at=occurred,
                direction=v.OUTBOUND if echo else v.INBOUND,
                media=media,
                reply_to_provider_id=_s(reply_to.get("mid")),
                referral=_referral_from_messenger(message.get("referral")),
                standby=standby,
                from_app_id=_s(message.get("app_id"), 40) if echo else "",
            )
        )
        return events

    if "delivery" in item:
        delivery = item["delivery"] or {}
        mids = delivery.get("mids") or []
        for mid in mids:
            events.append(
                StatusUpdate(
                    platform=platform,
                    account_external_id=entry_id,
                    status=v.DELIVERED,
                    occurred_at=occurred,
                    provider_message_id=_s(mid),
                    scoped_id=sender,
                )
            )
        if not mids and delivery.get("watermark"):
            events.append(
                StatusUpdate(
                    platform=platform,
                    account_external_id=entry_id,
                    status=v.DELIVERED,
                    occurred_at=occurred,
                    watermark=_ts(delivery["watermark"]),
                    scoped_id=sender,
                )
            )
        return events

    if "read" in item:
        read = item["read"] or {}
        if read.get("mid"):  # Instagram read receipts carry the message ID
            return [
                StatusUpdate(
                    platform=platform,
                    account_external_id=entry_id,
                    status=v.READ,
                    occurred_at=occurred,
                    provider_message_id=_s(read["mid"]),
                    scoped_id=sender,
                )
            ]
        return [
            StatusUpdate(
                platform=platform,
                account_external_id=entry_id,
                status=v.READ,
                occurred_at=occurred,
                watermark=_ts(read.get("watermark") or item.get("timestamp")),
                scoped_id=sender,
            )
        ]

    if "reaction" in item:
        reaction = item["reaction"] or {}
        return [
            ReactionEvent(
                platform=platform,
                channel=dm_channel,
                account_external_id=entry_id,
                scoped_id=sender,
                provider_message_id=_s(reaction.get("mid")),
                action=_s(reaction.get("action") or "react", 20),
                emoji=_s(reaction.get("emoji") or reaction.get("reaction"), 20),
                occurred_at=occurred,
            )
        ]

    referral = item.get("referral") or (item.get("postback") or {}).get("referral")
    if referral:
        return [
            ReferralEvent(
                platform=platform,
                channel=dm_channel,
                account_external_id=entry_id,
                scoped_id=sender,
                referral=_referral_from_messenger(referral),
                occurred_at=occurred,
            )
        ]

    if "postback" in item:
        postback = item["postback"] or {}
        return [
            InboundMessage(
                platform=platform,
                channel=dm_channel,
                account_external_id=entry_id,
                scoped_id=sender,
                provider_message_id=_s(postback.get("mid")),
                kind=v.K_TEXT,
                body=_s(postback.get("title"), v.BODY_MAX),
                occurred_at=occurred,
                standby=standby,
            )
        ]

    for key, action in (
        ("pass_thread_control", "pass"),
        ("take_thread_control", "take"),
        ("request_thread_control", "request"),
    ):
        if key in item:
            control = item[key] or {}
            return [
                HandoverEvent(
                    platform=platform,
                    channel=dm_channel,
                    account_external_id=entry_id,
                    scoped_id=sender,
                    action=action,
                    occurred_at=occurred,
                    new_owner_app_id=_s(control.get("new_owner_app_id"), 40),
                    previous_owner_app_id=_s(control.get("previous_owner_app_id"), 40),
                )
            ]
    return [Unsupported("messaging_event")]


# --- comments ------------------------------------------------------------------------------------
def _facebook_feed(entry_id: str, value: dict) -> list:
    if value.get("item") != "comment":
        return [Unsupported("feed_item")]
    comment_id = _s(value.get("comment_id"), 128)
    post_id = _s(value.get("post_id"), 128)
    parent_id = _s(value.get("parent_id"), 128)
    sender = value.get("from") or {}
    post = value.get("post") or {}
    # Facebook replies are one level deep: a reply's parent is the root comment.
    root = comment_id if not parent_id or parent_id == post_id else parent_id
    promotion = _s(post.get("promotion_status"), 40).lower()
    return [
        CommentEvent(
            platform=v.FACEBOOK,
            channel=v.FACEBOOK_COMMENT,
            account_external_id=entry_id,
            comment_id=comment_id,
            verb=_s(value.get("verb"), 20),
            occurred_at=_ts(value.get("created_time")),
            post_id=post_id,
            parent_id=parent_id,
            root_id=root,
            from_id=_s(sender.get("id"), 128),
            from_name=_s(sender.get("name"), 200),
            body=_s(value.get("message"), v.BODY_MAX),
            permalink=_s(post.get("permalink_url"), 500),
            from_business=_s(sender.get("id"), 128) == entry_id,
            is_ad_post=promotion in ("active", "extendable", "extended", "finished"),
        )
    ]


def _instagram_comment(entry_id: str, value: dict, occurred) -> list:
    comment_id = _s(value.get("id"), 128)
    parent_id = _s(value.get("parent_id"), 128)
    sender = value.get("from") or {}
    media = value.get("media") or {}
    return [
        CommentEvent(
            platform=v.INSTAGRAM,
            channel=v.INSTAGRAM_COMMENT,
            account_external_id=entry_id,
            comment_id=comment_id,
            verb="add",
            occurred_at=occurred,
            post_id=_s(media.get("id"), 128),
            parent_id=parent_id,
            root_id=parent_id or comment_id,
            from_id=_s(sender.get("id"), 128),
            username=_s(sender.get("username"), 100),
            body=_s(value.get("text"), v.BODY_MAX),
            from_business=_s(sender.get("id"), 128) == entry_id,
            is_ad_post=_s(media.get("media_product_type"), 20).upper() == "AD",
        )
    ]


def _leadgen(entry_id: str, value: dict) -> list:
    leadgen_id = _s(value.get("leadgen_id"), 64)
    if not leadgen_id:
        return [Unsupported("leadgen_without_id")]
    return [
        LeadgenEvent(
            page_id=_s(value.get("page_id") or entry_id, 64),
            leadgen_id=leadgen_id,
            form_id=_s(value.get("form_id"), 64),
            ad_id=_s(value.get("ad_id"), 64),
            adset_id=_s(value.get("adgroup_id"), 64),
            created_time=_ts(value.get("created_time")) if value.get("created_time") else None,
        )
    ]


# --- WhatsApp ------------------------------------------------------------------------------------
WA_KINDS = {
    "text": v.K_TEXT,
    "image": v.K_IMAGE,
    "video": v.K_VIDEO,
    "document": v.K_DOCUMENT,
    "sticker": v.K_STICKER,
    "location": v.K_LOCATION,
    "contacts": v.K_CONTACTS,
    "interactive": v.K_TEXT,
    "button": v.K_TEXT,
    "unsupported": v.K_UNSUPPORTED,
    "unknown": v.K_UNSUPPORTED,
}


def _wa_identity(message: dict, contacts: list) -> tuple[str, str, str, str]:
    """(scoped_id, phone, display_name, username). A contact without `wa_id` (WhatsApp
    usernames) is identified by its business-scoped user ID and has no phone number."""
    wa_from = _s(message.get("from"), 32)
    user_id = _s(message.get("from_user_id"), 128)
    contact = {}
    for candidate in contacts:
        if wa_from and candidate.get("wa_id") == wa_from:
            contact = candidate
            break
        if user_id and candidate.get("user_id") == user_id:
            contact = candidate
            break
    if not contact and len(contacts) == 1:
        contact = contacts[0]
    wa_id = _s(contact.get("wa_id"), 32) or wa_from
    user_id = user_id or _s(contact.get("user_id"), 128)
    profile = contact.get("profile") or {}
    scoped = wa_id or user_id
    phone = _phone(wa_id) if wa_id and wa_id.isdigit() else ""
    return scoped, phone, _s(profile.get("name"), 200), _s(profile.get("username"), 100)


def _wa_message(account: str, message: dict, contacts: list) -> list:
    msg_type = message.get("type") or "unknown"
    scoped, phone, name, username = _wa_identity(message, contacts)
    occurred = _ts(message.get("timestamp"))
    if msg_type == "reaction":
        reaction = message.get("reaction") or {}
        return [
            ReactionEvent(
                platform=v.WHATSAPP,
                channel=v.WHATSAPP_CHANNEL,
                account_external_id=account,
                scoped_id=scoped,
                provider_message_id=_s(reaction.get("message_id")),
                action="unreact" if not reaction.get("emoji") else "react",
                emoji=_s(reaction.get("emoji"), 20),
                occurred_at=occurred,
            )
        ]
    kind = WA_KINDS.get(msg_type, v.K_UNSUPPORTED)
    body = ""
    media = None
    if msg_type == "text":
        body = _s((message.get("text") or {}).get("body"), v.BODY_MAX)
    elif msg_type in ("image", "video", "document", "sticker", "audio"):
        raw = message.get(msg_type) or {}
        if msg_type == "audio":
            kind = v.K_VOICE if raw.get("voice") else v.K_AUDIO
        media = Media(
            mime=_s(raw.get("mime_type"), 100),
            provider_id=_s(raw.get("id"), 255),
            caption=_s(raw.get("caption") or raw.get("filename"), 1024),
        )
        body = _s(raw.get("caption"), v.BODY_MAX)
    elif msg_type == "location":
        loc = message.get("location") or {}
        body = _s(
            loc.get("name")
            or loc.get("address")
            or f"{loc.get('latitude')},{loc.get('longitude')}",
            500,
        )
    elif msg_type == "contacts":
        names = [
            _s((c.get("name") or {}).get("formatted_name"), 100)
            for c in message.get("contacts") or []
        ]
        body = ", ".join(n for n in names if n)
    elif msg_type == "interactive":
        interactive = message.get("interactive") or {}
        reply = interactive.get("button_reply") or interactive.get("list_reply") or {}
        body = _s(reply.get("title"), v.BODY_MAX)
    elif msg_type == "button":
        body = _s((message.get("button") or {}).get("text"), v.BODY_MAX)
    context = message.get("context") or {}
    return [
        InboundMessage(
            platform=v.WHATSAPP,
            channel=v.WHATSAPP_CHANNEL,
            account_external_id=account,
            scoped_id=scoped,
            provider_message_id=_s(message.get("id")),
            kind=kind,
            body=body,
            occurred_at=occurred,
            phone=phone,
            display_name=name,
            username=username,
            media=media,
            reply_to_provider_id=_s(context.get("id")),
            referral=_referral_from_whatsapp(message.get("referral")),
        )
    ]


def _wa_status(account: str, status: dict) -> StatusUpdate | Unsupported:
    value = _s(status.get("status"), 20)
    if value not in (v.SENT, v.DELIVERED, v.READ, v.FAILED):
        return Unsupported("whatsapp_status")
    errors = status.get("errors") or []
    first = errors[0] if errors else {}
    recipient = _s(status.get("recipient_id"), 32) or _s(status.get("recipient_user_id"), 128)
    return StatusUpdate(
        platform=v.WHATSAPP,
        account_external_id=account,
        status=value,
        occurred_at=_ts(status.get("timestamp")),
        provider_message_id=_s(status.get("id")),
        scoped_id=recipient,
        error_code=_s(first.get("code"), 60),
        error_title=_s(first.get("title"), 200),
    )


def _whatsapp(entry: dict) -> list:
    events: list = []
    for change in entry.get("changes") or []:
        value = change.get("value") or {}
        if change.get("field") != "messages":
            events.append(Unsupported("whatsapp_field", {"field": _s(change.get("field"), 40)}))
            continue
        account = _s((value.get("metadata") or {}).get("phone_number_id"), 64)
        contacts = value.get("contacts") or []
        for message in value.get("messages") or []:
            events.extend(_wa_message(account, message, contacts))
        for status in value.get("statuses") or []:
            events.append(_wa_status(account, status))
        if not value.get("messages") and not value.get("statuses"):
            events.append(Unsupported("whatsapp_empty"))
    return events


# --- entry point ---------------------------------------------------------------------------------
def normalise(payload) -> list:
    if not isinstance(payload, dict):
        return [Unsupported("not_an_object")]
    obj = payload.get("object")
    entries = payload.get("entry") or []
    if obj == "whatsapp_business_account":
        events: list = []
        for entry in entries:
            events.extend(_whatsapp(entry or {}))
        return events
    if obj not in ("page", "instagram"):
        return [Unsupported("object", {"object": _s(obj, 40)})]
    platform = v.FACEBOOK if obj == "page" else v.INSTAGRAM
    events = []
    for entry in entries:
        entry = entry or {}
        entry_id = _s(entry.get("id"), 64)
        entry_time = _ts(entry.get("time"))
        for item in entry.get("messaging") or []:
            events.extend(_messaging_event(platform, entry_id, item or {}, standby=False))
        for item in entry.get("standby") or []:
            events.extend(_messaging_event(platform, entry_id, item or {}, standby=True))
        for item in entry.get("messaging_handovers") or []:
            events.extend(_messaging_event(platform, entry_id, item or {}, standby=False))
        for change in entry.get("changes") or []:
            fld = change.get("field")
            value = change.get("value") or {}
            if platform == v.FACEBOOK and fld == "feed":
                events.extend(_facebook_feed(entry_id, value))
            elif platform == v.FACEBOOK and fld == "leadgen":
                events.extend(_leadgen(entry_id, value))
            elif platform == v.INSTAGRAM and fld in ("comments", "live_comments"):
                events.extend(_instagram_comment(entry_id, value, entry_time))
            else:
                events.append(Unsupported("change_field", {"field": _s(fld, 40)}))
    return events
