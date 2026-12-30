"""Vocabularies of omnichannel conversations (B045-B048 / T033-T036).

Pure constants: no Django import, so policy, parsing and their tests stay offline.
"""

from datetime import timedelta

# --- platforms and conversation channels ---------------------------------------------------------
FACEBOOK = "facebook"
INSTAGRAM = "instagram"
WHATSAPP = "whatsapp"
PLATFORMS = (FACEBOOK, INSTAGRAM, WHATSAPP)  # = crm communication platform codes

MESSENGER = "messenger"
FACEBOOK_COMMENT = "facebook_comment"
INSTAGRAM_DM = "instagram_dm"
INSTAGRAM_COMMENT = "instagram_comment"
WHATSAPP_CHANNEL = "whatsapp"
CHANNELS = (MESSENGER, FACEBOOK_COMMENT, INSTAGRAM_DM, INSTAGRAM_COMMENT, WHATSAPP_CHANNEL)
COMMENT_CHANNELS = (FACEBOOK_COMMENT, INSTAGRAM_COMMENT)
DM_CHANNELS = (MESSENGER, INSTAGRAM_DM)

# Conversation channel -> (platform, interaction channel of business_customer_interaction).
CHANNEL_MAP = {
    MESSENGER: (FACEBOOK, "facebook_messenger"),
    FACEBOOK_COMMENT: (FACEBOOK, "facebook_comment"),
    INSTAGRAM_DM: (INSTAGRAM, "instagram"),
    INSTAGRAM_COMMENT: (INSTAGRAM, "instagram"),
    WHATSAPP_CHANNEL: (WHATSAPP, "whatsapp"),
}
# Opportunity lead source (leads.vocabulary.CHANNELS, leads.0005) of a conversation's platform.
LEAD_SOURCE_OF_PLATFORM = {FACEBOOK: "facebook", INSTAGRAM: "instagram", WHATSAPP: "whatsapp"}
LEAD_SOURCE_LEAD_AD = "meta_lead_ad"
# Sales workspace channel (orders.vocabulary.SALES_CHANNELS) of a platform.
SALES_CHANNEL_OF_PLATFORM = {FACEBOOK: "facebook", INSTAGRAM: "instagram", WHATSAPP: "whatsapp"}


def platform_of(channel: str) -> str:
    return CHANNEL_MAP[channel][0]


def interaction_channel_of(channel: str) -> str:
    return CHANNEL_MAP[channel][1]


# --- conversations -------------------------------------------------------------------------------
OPEN = "open"
PENDING = "pending"  # waiting for the customer
CLOSED = "closed"
CONVERSATION_STATUSES = (OPEN, PENDING, CLOSED)
ACTIVE_STATUSES = (OPEN, PENDING)

OWNER_CRM = "crm"
OWNER_OTHER_APP = "other_app"  # another app (an existing bot) controls the thread; CRM observes
THREAD_OWNERS = (OWNER_CRM, OWNER_OTHER_APP)

WINDOW_STANDARD = "standard"
WINDOW_CLICK_TO_MESSAGE = "click_to_message"
WINDOW_BASES = (WINDOW_STANDARD, WINDOW_CLICK_TO_MESSAGE)

VIEWS = ("mine", "unassigned", "all", "closed")

# --- messages ------------------------------------------------------------------------------------
INBOUND = "inbound"
OUTBOUND = "outbound"
MESSAGE_DIRECTIONS = (INBOUND, OUTBOUND)

K_TEXT = "text"
K_IMAGE = "image"
K_AUDIO = "audio"
K_VOICE = "voice"
K_VIDEO = "video"
K_DOCUMENT = "document"
K_STICKER = "sticker"
K_LOCATION = "location"
K_CONTACTS = "contacts"
K_STORY_MENTION = "story_mention"
K_STORY_REPLY = "story_reply"
K_COMMENT = "comment"
K_REACTION = "reaction"
K_TEMPLATE = "template"
K_UNSUPPORTED = "unsupported"
MESSAGE_KINDS = (
    K_TEXT,
    K_IMAGE,
    K_AUDIO,
    K_VOICE,
    K_VIDEO,
    K_DOCUMENT,
    K_STICKER,
    K_LOCATION,
    K_CONTACTS,
    K_STORY_MENTION,
    K_STORY_REPLY,
    K_COMMENT,
    K_REACTION,
    K_TEMPLATE,
    K_UNSUPPORTED,
)
MEDIA_KINDS = (K_IMAGE, K_AUDIO, K_VOICE, K_VIDEO, K_DOCUMENT, K_STICKER, K_STORY_MENTION)

M_REPLY = "reply"
M_HUMAN_AGENT = "human_agent"
M_TEMPLATE = "template"
M_COMMENT_REPLY = "comment_reply"
M_PRIVATE_REPLY = "private_reply"
OUTBOUND_MODES = (M_REPLY, M_HUMAN_AGENT, M_TEMPLATE, M_COMMENT_REPLY, M_PRIVATE_REPLY)

QUEUED = "queued"
SENT = "sent"
DELIVERED = "delivered"
READ = "read"
FAILED = "failed"
DELIVERY_STATUSES = (QUEUED, SENT, DELIVERED, READ, FAILED)
DELIVERY_RANK = {QUEUED: 0, SENT: 1, DELIVERED: 2, READ: 3}


def status_advances(current: str, new: str) -> bool:
    """Whether a delivery status update may replace the current one. A status never moves to a
    lower rank (webhooks arrive out of order); `failed` is terminal except an explicit retry,
    and a failure after `delivered`/`read` is ignored."""
    if current == new:
        return False
    if current == FAILED:
        return False
    if new == FAILED:
        return DELIVERY_RANK.get(current, 0) <= DELIVERY_RANK[SENT]
    if new not in DELIVERY_RANK:
        return False
    return DELIVERY_RANK[new] > DELIVERY_RANK.get(current, -1)


MEDIA_NONE = "none"
MEDIA_PENDING = "pending"
MEDIA_STORED = "stored"
MEDIA_NOT_STORED = "not_stored"  # storage disabled (T012 pending)
MEDIA_NOT_STORED_POLICY = "not_stored_policy"  # Instagram story media: never stored
MEDIA_EXPIRED = "expired"
MEDIA_FAILED = "failed"
MEDIA_STATES = (
    MEDIA_NONE,
    MEDIA_PENDING,
    MEDIA_STORED,
    MEDIA_NOT_STORED,
    MEDIA_NOT_STORED_POLICY,
    MEDIA_EXPIRED,
    MEDIA_FAILED,
)

# --- identity, consent, links --------------------------------------------------------------------
LINK_PHONE_MATCH = "phone_match"
LINK_STAFF_CONFIRMED = "staff_confirmed"
LINK_CREATED = "created_from_conversation"
LINK_LEAD_FORM = "lead_form"
LINK_METHODS = (LINK_PHONE_MATCH, LINK_STAFF_CONFIRMED, LINK_CREATED, LINK_LEAD_FORM)

UNLINKED = "unlinked"
LINKED = "linked"
NEEDS_REVIEW = "needs_review"
IDENTITY_STATES = (UNLINKED, LINKED, NEEDS_REVIEW)

P_SERVICE = "service_messages"
P_ORDER_UPDATES = "order_updates"
P_MARKETING = "marketing"
CONSENT_PURPOSES = (P_SERVICE, P_ORDER_UPDATES, P_MARKETING)
GRANTED = "granted"
WITHDRAWN = "withdrawn"
CONSENT_STATES = (GRANTED, WITHDRAWN)
CONSENT_SOURCES = ("customer_message", "staff_recorded", "lead_form", "website")

LINK_OPPORTUNITY = "opportunity"
LINK_QUOTATION = "quotation"
LINK_RESERVATION = "reservation"
LINK_ORDER = "order"
LINK_CASE = "case"
LINK_KINDS = (LINK_OPPORTUNITY, LINK_QUOTATION, LINK_RESERVATION, LINK_ORDER, LINK_CASE)

# --- lead ads, attribution, templates, accounts, events ------------------------------------------
L_RECEIVED = "received"
L_AWAITING_RETRIEVAL = "awaiting_retrieval"
L_NOT_APPROVED = "retrieval_not_approved"
L_AWAITING_ASSIGNMENT = "awaiting_assignment"
L_PROCESSED = "processed"
L_FAILED = "failed"
L_DUPLICATE = "duplicate"
LEAD_STATES = (
    L_RECEIVED,
    L_AWAITING_RETRIEVAL,
    L_NOT_APPROVED,
    L_AWAITING_ASSIGNMENT,
    L_PROCESSED,
    L_FAILED,
    L_DUPLICATE,
)

A_LEAD_AD = "lead_ad"
A_CLICK_TO_MESSAGE = "click_to_message_ad"
A_AD_COMMENT = "ad_comment"
A_ORGANIC_MESSAGE = "organic_message"
A_ORGANIC_COMMENT = "organic_comment"
ATTRIBUTION_SOURCES = (
    A_LEAD_AD,
    A_CLICK_TO_MESSAGE,
    A_AD_COMMENT,
    A_ORGANIC_MESSAGE,
    A_ORGANIC_COMMENT,
)
AD_SOURCES = (A_LEAD_AD, A_CLICK_TO_MESSAGE, A_AD_COMMENT)

T_UTILITY = "utility"
T_MARKETING = "marketing"
T_AUTHENTICATION = "authentication"
TEMPLATE_CATEGORIES = (T_UTILITY, T_MARKETING, T_AUTHENTICATION)
TEMPLATE_STATES = ("approved", "pending", "rejected", "paused", "disabled")

ACCOUNT_DISABLED = "disabled"
ACCOUNT_ACTIVE = "active"
ACCOUNT_PAUSED = "paused"
ACCOUNT_STATES = (ACCOUNT_DISABLED, ACCOUNT_ACTIVE, ACCOUNT_PAUSED)
HEALTH_STATES = ("unknown", "ok", "stale", "failing")

E_RECEIVED = "received"
E_PROCESSED = "processed"
E_IGNORED = "ignored"
E_FAILED = "failed"
EVENT_STATES = (E_RECEIVED, E_PROCESSED, E_IGNORED, E_FAILED)
EVENT_SOURCES = ("meta", "automation")
# Backoff of failed webhook events, minutes after attempt 1..5; attempt 6 is the last.
EVENT_BACKOFF_MINUTES = (1, 5, 15, 60, 240)
EVENT_MAX_ATTEMPTS = 6
# Transient outbound failures: at most this many delivery attempts, then failed.
OUTBOUND_MAX_ATTEMPTS = 3
OUTBOUND_BACKOFF_MINUTES = (1, 5)

AI_KINDS = ("summary", "classification", "suggested_reply")
AUTOMATION_STATES = ("pending", "sent", "failed")
DELETION_STATES = ("received", "in_review", "completed")

EVENT_KINDS = (
    "opened",
    "reopened",
    "assigned",
    "transferred",
    "unassigned",
    "status_changed",
    "customer_linked",
    "thread_taken",
    "thread_released",
    "first_response",
    "consent",
)

# --- text limits and windows ---------------------------------------------------------------------
CHARS = "chars"
BYTES = "bytes"
TEXT_LIMITS = {
    MESSENGER: (2000, CHARS),
    INSTAGRAM_DM: (1000, BYTES),
    WHATSAPP_CHANNEL: (4096, CHARS),
    FACEBOOK_COMMENT: (8000, CHARS),
    INSTAGRAM_COMMENT: (2200, CHARS),
}
# A private reply to a commenter has the DM limit of the platform.
PRIVATE_REPLY_LIMIT_OF = {FACEBOOK_COMMENT: MESSENGER, INSTAGRAM_COMMENT: INSTAGRAM_DM}

STANDARD_WINDOW = timedelta(hours=24)
HUMAN_AGENT_WINDOW = timedelta(days=7)
CLICK_TO_MESSAGE_WINDOW = timedelta(days=7)  # documented, configurable constant
PRIVATE_REPLY_WINDOW = timedelta(days=7)

BODY_MAX = 8000
PREVIEW_MAX = 140
NOTE_MAX = 2000
REASON_MAX = 500
EVIDENCE_MAX = 500
HEADLINE_MAX = 200
TEMPLATE_PREVIEW_MAX = 1024
MAX_TEMPLATE_PARAMS = 20
TIMELINE_LIMIT_MAX = 200
PAGE_SIZE_MAX = 100

# Policy reason codes (also the 409 error codes of the send endpoint).
R_SENDING_UNAVAILABLE = "sending_unavailable"
R_OTHER_APP = "thread_owned_by_other_app"
R_CLOSED = "conversation_closed"
R_WINDOW_EXPIRED = "window_expired"
R_HUMAN_AGENT_NOT_APPROVED = "human_agent_tag_not_approved"
R_TEMPLATE_REQUIRED = "template_required"
R_CONSENT_REQUIRED = "consent_required"
R_PRIVATE_REPLY_USED = "private_reply_used"
R_PRIVATE_REPLY_EXPIRED = "private_reply_expired"
R_TEXT_TOO_LONG = "text_too_long"
R_NO_INBOUND = "no_inbound_yet"
R_MODE_NOT_ALLOWED = "mode_not_allowed"
POLICY_REASONS = (
    R_SENDING_UNAVAILABLE,
    R_OTHER_APP,
    R_CLOSED,
    R_WINDOW_EXPIRED,
    R_HUMAN_AGENT_NOT_APPROVED,
    R_TEMPLATE_REQUIRED,
    R_CONSENT_REQUIRED,
    R_PRIVATE_REPLY_USED,
    R_PRIVATE_REPLY_EXPIRED,
    R_TEXT_TOO_LONG,
    R_NO_INBOUND,
    R_MODE_NOT_ALLOWED,
)

# Lead form fields never kept (minimisation): only the name, phone, e-mail and the business's
# own form questions are stored.
LEAD_DROPPED_FIELDS = frozenset(
    {
        "date_of_birth",
        "gender",
        "marital_status",
        "relationship_status",
        "military_status",
        "national_id",
        "cpf",
        "dni",
        "street_address",
        "post_code",
        "zip_code",
    }
)
LEAD_FIELD_ALIASES = {
    "full_name": "full_name",
    "first_name": "first_name",
    "last_name": "last_name",
    "phone_number": "phone",
    "phone": "phone",
    "email": "email",
}
LEAD_ANSWER_MAX = 500
