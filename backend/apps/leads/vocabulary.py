"""Lead management vocabularies (B036 / T023; design: Engineering/schema/customers.md §8).

An opportunity is one sales enquiry or purchase interest of a customer. It is separate from the
customer's commercial lifecycle (crm.customer.lifecycle_stage): an existing customer can open a
new opportunity without being treated as a lead again.
"""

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

# Where the opportunity came from (lead source). Only the call channels are used today.
CHANNEL_INBOUND_CALL = "inbound_call"
CHANNEL_OUTBOUND_CALL = "outbound_call"
CHANNELS = (
    CHANNEL_INBOUND_CALL,
    CHANNEL_OUTBOUND_CALL,
    "website",
    "whatsapp",
    "walk_in",
    "historical_import",
    "other",
)

INTEREST_MAX_LENGTH = 500
CONTACT_NAME_MAX_LENGTH = 200

# Directory registration of the opportunity's customer (B038; same values as
# apps.customer_directory.ports).
REGISTERED = "registered"
PENDING = "pending"
NOT_REGISTERED_TEST = "not_registered_test"
REGISTRATION_STATES = (REGISTERED, PENDING, NOT_REGISTERED_TEST)
