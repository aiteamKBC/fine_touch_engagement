"""Lead management vocabularies (B036 / T023; design: Engineering/schema/customers.md §8).

An opportunity is one sales enquiry or purchase interest of a customer. It is separate from the
customer's commercial lifecycle (crm.customer.lifecycle_stage): an existing customer can open a
new opportunity without being treated as a lead again.
"""

from datetime import timedelta

# What the customer asked about.
KIND_PRODUCT_INTEREST = "product_interest"  # interested in products; may buy later
KIND_ORDER_REQUEST = "order_request"  # wants to place an order
KIND_ENQUIRY = "enquiry"  # needs a follow-up answer or contact
# A sales channel's quotation request (Kent WNL): a lead/opportunity, never a sale (B040).
KIND_QUOTE_REQUEST = "quote_request"
KINDS = (KIND_PRODUCT_INTEREST, KIND_ORDER_REQUEST, KIND_ENQUIRY, KIND_QUOTE_REQUEST)

# Opportunity state. Only `open` is set today. Closing (won / lost) is future work: `won` may be
# set only from a confirmed order of the authoritative order system (approved integration).
OPEN = "open"
WON = "won"
LOST = "lost"
STATUSES = (OPEN, WON, LOST)
CLOSED_STATUSES = (WON, LOST)

# Where the opportunity came from (lead source). Used today: the call channels, "website" (channel
# quotation requests) and "other" (a follow-up scheduled from the customer profile).
CHANNEL_INBOUND_CALL = "inbound_call"
CHANNEL_OUTBOUND_CALL = "outbound_call"
# A follow-up an agent schedules from the customer profile, without a call (2026-12-18).
CHANNEL_OTHER = "other"
CHANNELS = (
    CHANNEL_INBOUND_CALL,
    CHANNEL_OUTBOUND_CALL,
    "website",
    "whatsapp",
    "walk_in",
    "historical_import",
    CHANNEL_OTHER,
    # Social channels and Meta Lead Ads (B045/B047, leads.0005; prepared 2026-12-29).
    "facebook",
    "instagram",
    "meta_lead_ad",
)

# What an agent may record when scheduling a follow-up from the customer profile (quotation
# requests come only from a sales channel).
PROFILE_FOLLOW_UP_KINDS = (KIND_ENQUIRY, KIND_PRODUCT_INTEREST, KIND_ORDER_REQUEST)

# Follow-up due time (2026-12-18): never in the past (a short grace covers the time between
# submitting the form and the server receiving it) and at most a year ahead (a mistyped year).
FOLLOW_UP_PAST_GRACE = timedelta(minutes=2)
FOLLOW_UP_MAX_AHEAD = timedelta(days=366)

INTEREST_MAX_LENGTH = 500
CONTACT_NAME_MAX_LENGTH = 200

# Directory registration of the opportunity's customer (B038; same values as
# apps.customer_directory.ports).
REGISTERED = "registered"
PENDING = "pending"
NOT_REGISTERED_TEST = "not_registered_test"
REGISTRATION_STATES = (REGISTERED, PENDING, NOT_REGISTERED_TEST)

# Supervision of follow-ups by Super Admins (2026-12-18): reason for a reassignment (optional)
# or a cancellation (required).
SUPERVISION_REASON_MAX_LENGTH = 500
# Follow-up list states (operations): due before now / due today (Cairo) / later.
FOLLOW_UP_STATES = ("overdue", "today", "upcoming", "all")

# Pipeline stages of an open opportunity (B041 §5, 2026-12-27). Separate from `status`: a stage
# describes progress while the opportunity is open; closing sets status won or lost.
STAGE_NEW = "new"
STAGE_CONTACTED = "contacted"
STAGE_QUALIFIED = "qualified"
STAGE_PROPOSAL = "proposal"  # a quotation was prepared or sent
STAGE_NEGOTIATION = "negotiation"
STAGES = (STAGE_NEW, STAGE_CONTACTED, STAGE_QUALIFIED, STAGE_PROPOSAL, STAGE_NEGOTIATION)

# Closing (BD-10 default): `won` is set automatically when a native order is created from the
# opportunity (or from its quotation); `lost` is set by staff with one of these reasons.
LOST_REASONS = (
    "price",
    "availability",
    "delivery_time",
    "competitor",
    "no_response",
    "changed_mind",
    "duplicate",
    "other",
)
CLOSE_NOTE_MAX_LENGTH = 500
