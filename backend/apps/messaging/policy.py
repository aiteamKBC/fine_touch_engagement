"""Reply policy (T034). Pure: decides what an employee may send in a conversation right now.

`evaluate(conversation, now, settings)` takes any object with the attributes of `PolicyInput`
(a conversation adapted by `selectors.policy_input`, or a test double) and returns:
  {can_reply, modes, window_ends_at, reason, max_length, length_unit,
   private_reply_available, private_reply_deadline, needs_template}

Platform rules (Meta, documented in T034):
- Messenger / Instagram DM: free-form replies within 24 h of the customer's last message (7 days
  after a click-to-message ad referral). Up to 7 days with the HUMAN_AGENT tag, only if the tag
  is approved for the app (FTEC_META_HUMAN_AGENT_TAG_APPROVED).
- WhatsApp: free-form within 24 h; afterwards only an approved template. A marketing template
  needs marketing consent; a utility template needs order-update or service consent.
- Comments: a public reply is always possible; one private reply per comment within 7 days.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from apps.messaging import vocabulary as v

R_EMPTY = "empty_message"


@dataclass
class PolicyInput:
    channel: str
    status: str = v.OPEN
    thread_owner: str = v.OWNER_CRM
    last_inbound_at: datetime | None = None
    window_basis: str = v.WINDOW_STANDARD
    sending_available: bool = False
    consents: frozenset = field(default_factory=frozenset)  # purposes currently granted
    # Comment threads: the latest inbound comment (target of a private reply) and whether it
    # already received one.
    private_reply_target_at: datetime | None = None
    private_reply_used: bool = False


@dataclass(frozen=True)
class PolicySettings:
    human_agent_tag_approved: bool = False
    click_to_message_window = v.CLICK_TO_MESSAGE_WINDOW


def text_limit(channel: str, mode: str = "") -> tuple[int, str]:
    if mode == v.M_PRIVATE_REPLY and channel in v.PRIVATE_REPLY_LIMIT_OF:
        return v.TEXT_LIMITS[v.PRIVATE_REPLY_LIMIT_OF[channel]]
    return v.TEXT_LIMITS[channel]


def text_length(body: str, unit: str) -> int:
    return len(body.encode("utf-8")) if unit == v.BYTES else len(body)


def text_fits(channel: str, body: str, mode: str = "") -> bool:
    maximum, unit = text_limit(channel, mode)
    return text_length(body or "", unit) <= maximum


def has_utility_consent(consents) -> bool:
    return v.P_ORDER_UPDATES in consents or v.P_SERVICE in consents


def _result(conv, **values) -> dict:
    maximum, unit = text_limit(conv.channel)
    base = {
        "can_reply": False,
        "modes": [],
        "window_ends_at": None,
        "reason": None,
        "max_length": maximum,
        "length_unit": unit,
        "private_reply_available": False,
        "private_reply_deadline": None,
        "needs_template": False,
    }
    base.update(values)
    return base


def _comment_policy(conv, now) -> dict:
    deadline = (
        conv.private_reply_target_at + v.PRIVATE_REPLY_WINDOW
        if conv.private_reply_target_at
        else None
    )
    private_ok = bool(deadline and not conv.private_reply_used and now <= deadline)
    modes = [v.M_COMMENT_REPLY] + ([v.M_PRIVATE_REPLY] if private_ok else [])
    return _result(
        conv,
        can_reply=True,
        modes=modes,
        private_reply_available=private_ok,
        private_reply_deadline=deadline,
    )


def evaluate(conv, now: datetime, settings: PolicySettings | None = None) -> dict:
    settings = settings or PolicySettings()
    if not conv.sending_available:
        return _result(conv, reason=v.R_SENDING_UNAVAILABLE)
    if conv.thread_owner == v.OWNER_OTHER_APP:
        return _result(conv, reason=v.R_OTHER_APP)
    if conv.status == v.CLOSED:
        return _result(conv, reason=v.R_CLOSED)
    if conv.channel in v.COMMENT_CHANNELS:
        return _comment_policy(conv, now)
    if conv.channel == v.WHATSAPP_CHANNEL:
        return _whatsapp_policy(conv, now)
    return _dm_policy(conv, now, settings)


def _dm_policy(conv, now, settings) -> dict:
    if conv.last_inbound_at is None:
        return _result(conv, reason=v.R_NO_INBOUND)
    window = (
        settings.click_to_message_window
        if conv.window_basis == v.WINDOW_CLICK_TO_MESSAGE
        else v.STANDARD_WINDOW
    )
    ends = conv.last_inbound_at + window
    if now <= ends:
        return _result(conv, can_reply=True, modes=[v.M_REPLY], window_ends_at=ends)
    tag_ends = conv.last_inbound_at + v.HUMAN_AGENT_WINDOW
    if now <= tag_ends:
        if settings.human_agent_tag_approved:
            return _result(conv, can_reply=True, modes=[v.M_HUMAN_AGENT], window_ends_at=tag_ends)
        return _result(conv, reason=v.R_HUMAN_AGENT_NOT_APPROVED, window_ends_at=ends)
    return _result(conv, reason=v.R_WINDOW_EXPIRED, window_ends_at=ends)


def _whatsapp_policy(conv, now) -> dict:
    consents = frozenset(conv.consents or ())
    template_ok = v.P_MARKETING in consents or has_utility_consent(consents)
    if conv.last_inbound_at is not None:
        ends = conv.last_inbound_at + v.STANDARD_WINDOW
        if now <= ends:
            modes = [v.M_REPLY] + ([v.M_TEMPLATE] if template_ok else [])
            return _result(conv, can_reply=True, modes=modes, window_ends_at=ends)
    else:
        ends = None
    if template_ok:
        return _result(
            conv,
            can_reply=True,
            modes=[v.M_TEMPLATE],
            window_ends_at=ends,
            reason=v.R_TEMPLATE_REQUIRED,
            needs_template=True,
        )
    return _result(conv, reason=v.R_CONSENT_REQUIRED, window_ends_at=ends, needs_template=True)


def check_send(
    conv, policy: dict, *, mode: str, body: str = "", template_category: str | None = None
) -> str | None:
    """Why this send must be refused (a reason code), or None when it is allowed."""
    if not policy["can_reply"]:
        return policy["reason"] or v.R_MODE_NOT_ALLOWED
    if mode not in policy["modes"]:
        if mode == v.M_PRIVATE_REPLY and conv.channel in v.COMMENT_CHANNELS:
            return v.R_PRIVATE_REPLY_USED if conv.private_reply_used else v.R_PRIVATE_REPLY_EXPIRED
        if mode in (v.M_REPLY, v.M_HUMAN_AGENT) and policy["needs_template"]:
            return v.R_TEMPLATE_REQUIRED
        return v.R_MODE_NOT_ALLOWED
    if mode == v.M_TEMPLATE:
        consents = frozenset(conv.consents or ())
        if template_category == v.T_MARKETING and v.P_MARKETING not in consents:
            return v.R_CONSENT_REQUIRED
        if template_category in (v.T_UTILITY, v.T_AUTHENTICATION) and not has_utility_consent(
            consents
        ):
            return v.R_CONSENT_REQUIRED
        return None
    if not (body or "").strip():
        return R_EMPTY
    if not text_fits(conv.channel, body, mode):
        return v.R_TEXT_TOO_LONG
    return None
