"""Controlled vocabularies of native Engagement Center sales (B041 / T029).

Native records are created by employees in the Engagement Center. They never write to a website
and never represent a website order: the websites stay authoritative for their own orders,
payments and refunds (B038, B040 §15c), and the Engagement Center is authoritative for the
records below (B041 §3, owner prompt "Complete Business Capability Implementation", 2026-12-27).

Every value here is stored in a CHECK constraint (migration orders.0001); the interface translates
the codes. Adding a value is a migration; removing one is not allowed while rows use it.
"""

from datetime import timedelta

# `crm.source_system` code of every native record in the unified views (sale_key prefix).
SOURCE = "engagement_center"
SALE_KEY_PREFIX = f"{SOURCE}:"

# Where the employee made the sale (BD-14 default list; separate from the website channels of the
# Global Channel Selector).
CHANNEL_PHONE = "phone"
CHANNEL_WHATSAPP = "whatsapp"
CHANNEL_FACEBOOK = "facebook"
CHANNEL_INSTAGRAM = "instagram"
CHANNEL_SHOWROOM = "showroom"
CHANNEL_WEBSITE_ASSISTED = "website_assisted"
CHANNEL_CORPORATE = "corporate"
CHANNEL_OTHER = "other"
SALES_CHANNELS = (
    CHANNEL_PHONE,
    CHANNEL_WHATSAPP,
    CHANNEL_FACEBOOK,
    CHANNEL_INSTAGRAM,
    CHANNEL_SHOWROOM,
    CHANNEL_WEBSITE_ASSISTED,
    CHANNEL_CORPORATE,
    CHANNEL_OTHER,
)

# Customer acquisition source (how the customer first reached the company). Same list plus the
# websites and referrals; recorded on the Engagement Center customer profile.
ACQUISITION_CHANNELS = (*SALES_CHANNELS, "website", "referral", "returning")

CURRENCY = "EGP"  # every catalogue price is EGP (unified.channel_product.price_currency)

# --- quotations ---------------------------------------------------------------------------------
Q_DRAFT = "draft"
Q_SENT = "sent"
Q_ACCEPTED = "accepted"
Q_REJECTED = "rejected"
Q_EXPIRED = "expired"
Q_SUPERSEDED = "superseded"  # replaced by a newer revision
Q_CONVERTED = "converted"  # became an order (exactly one)
Q_CANCELLED = "cancelled"
QUOTATION_STATUSES = (
    Q_DRAFT,
    Q_SENT,
    Q_ACCEPTED,
    Q_REJECTED,
    Q_EXPIRED,
    Q_SUPERSEDED,
    Q_CONVERTED,
    Q_CANCELLED,
)
QUOTATION_EDITABLE = (Q_DRAFT,)
QUOTATION_OPEN = (Q_DRAFT, Q_SENT, Q_ACCEPTED)
QUOTATION_TRANSITIONS = {
    Q_DRAFT: (Q_SENT, Q_CANCELLED),
    Q_SENT: (Q_ACCEPTED, Q_REJECTED, Q_EXPIRED, Q_SUPERSEDED, Q_CANCELLED),
    Q_ACCEPTED: (Q_CONVERTED, Q_SUPERSEDED, Q_CANCELLED),
    Q_REJECTED: (Q_SUPERSEDED,),
    Q_EXPIRED: (Q_SUPERSEDED,),
    Q_SUPERSEDED: (),
    Q_CONVERTED: (),
    Q_CANCELLED: (),
}
QUOTATION_DEFAULT_VALIDITY = timedelta(days=14)
QUOTATION_MAX_VALIDITY = timedelta(days=366)

# --- reservations (no deposit and no website stock is reserved: BD-3, BD-4) -----------------------
R_INQUIRY = "inquiry"
R_REQUESTED = "requested"
R_CONFIRMED = "confirmed"
R_EXPIRED = "expired"
R_CONVERTED = "converted"
R_CANCELLED = "cancelled"
RESERVATION_STATUSES = (R_INQUIRY, R_REQUESTED, R_CONFIRMED, R_EXPIRED, R_CONVERTED, R_CANCELLED)
RESERVATION_OPEN = (R_INQUIRY, R_REQUESTED, R_CONFIRMED)
RESERVATION_TRANSITIONS = {
    R_INQUIRY: (R_REQUESTED, R_CONFIRMED, R_CANCELLED),
    R_REQUESTED: (R_CONFIRMED, R_EXPIRED, R_CANCELLED),
    R_CONFIRMED: (R_EXPIRED, R_CONVERTED, R_CANCELLED),
    R_EXPIRED: (),
    R_CONVERTED: (),
    R_CANCELLED: (),
}
RESERVATION_MAX_HOLD = timedelta(days=90)

# --- orders ---------------------------------------------------------------------------------------
O_CONFIRMED = "confirmed"
O_PREPARING = "preparing"
O_READY = "ready_for_dispatch"
O_SHIPPED = "shipped"
O_DELIVERY_FAILED = "delivery_failed"
O_DELIVERY_POSTPONED = "delivery_postponed"
O_DELIVERED = "delivered"
O_COMPLETED = "completed"
O_CANCELLED = "cancelled"
ORDER_STATUSES = (
    O_CONFIRMED,
    O_PREPARING,
    O_READY,
    O_SHIPPED,
    O_DELIVERY_FAILED,
    O_DELIVERY_POSTPONED,
    O_DELIVERED,
    O_COMPLETED,
    O_CANCELLED,
)
# Server-side transition table (also enforced by the database trigger, orders.0001). Returns and
# exchanges after delivery are deferred (D-B): a delivered order cannot be cancelled.
ORDER_TRANSITIONS = {
    O_CONFIRMED: (O_PREPARING, O_READY, O_DELIVERED, O_CANCELLED),
    O_PREPARING: (O_READY, O_DELIVERED, O_CANCELLED),
    O_READY: (O_SHIPPED, O_DELIVERED, O_CANCELLED),
    O_SHIPPED: (O_DELIVERED, O_DELIVERY_FAILED, O_DELIVERY_POSTPONED),
    O_DELIVERY_FAILED: (O_SHIPPED, O_DELIVERY_POSTPONED, O_CANCELLED),
    O_DELIVERY_POSTPONED: (O_SHIPPED, O_READY, O_CANCELLED),
    O_DELIVERED: (O_COMPLETED,),
    O_COMPLETED: (),
    O_CANCELLED: (),
}
ORDER_EDITABLE = (O_CONFIRMED,)  # lines and prices change only before preparation starts
ORDER_AWAITING_FULFILMENT = (
    O_CONFIRMED,
    O_PREPARING,
    O_READY,
    O_SHIPPED,
    O_DELIVERY_FAILED,
    O_DELIVERY_POSTPONED,
)
# Unified mapping (crm.channel_status_map rows for source `engagement_center`, orders.0002):
# delivered and completed orders are confirmed sales, as for website orders (Option A, B040 §15).
ORDER_STATUS_MAP = {
    O_CONFIRMED: ("open", False),
    O_PREPARING: ("open", False),
    O_READY: ("open", False),
    O_SHIPPED: ("open", False),
    O_DELIVERY_FAILED: ("open", False),
    O_DELIVERY_POSTPONED: ("open", False),
    O_DELIVERED: ("completed", True),
    O_COMPLETED: ("completed", True),
    O_CANCELLED: ("cancelled", False),
}
# Statuses whose change needs a reason.
REASON_REQUIRED = (O_CANCELLED, O_DELIVERY_FAILED, O_DELIVERY_POSTPONED)

# --- payments, verification and refunds (append-only ledger) ------------------------------------
METHOD_CASH = "cash"
PAYMENT_METHODS = (
    METHOD_CASH,
    "card",
    "bank_transfer",
    "mobile_wallet",
    "instapay",
    "cheque",
    "other",
)

# Payment record state as the unified views read it (unified.payment.source_status).
PAY_RECORDED = "recorded"  # received, entered by an employee, not yet verified
PAY_VERIFIED = "verified"  # confirmed by a second, authorised employee (finance)
PAY_VOIDED = "voided"  # entered by mistake; kept for the audit trail, never counted
# Order payment summary (unified.sale.source_payment_status).
SUMMARY_PAID = "paid"
SUMMARY_PARTIAL = "partially_paid"
SUMMARY_UNPAID = "unpaid"
SUMMARY_REFUNDED = "refunded"
PAYMENT_STATUS_MAP = {
    PAY_RECORDED: "paid",  # money recorded as received (collected, unverified)
    PAY_VERIFIED: "paid",
    PAY_VOIDED: "failed",
    SUMMARY_PAID: "paid",
    SUMMARY_PARTIAL: "unpaid",  # amount still due: receivable = total - collected
    SUMMARY_UNPAID: "unpaid",
    SUMMARY_REFUNDED: "refunded",
}

REFUND_REQUESTED = "requested"
REFUND_INITIATED = "initiated"  # approved and handed over for payment to the customer
REFUND_COMPLETED = "completed"  # the money was returned (counts as a confirmed refund)
REFUND_CANCELLED = "cancelled"
REFUND_STATUSES = (REFUND_REQUESTED, REFUND_INITIATED, REFUND_COMPLETED, REFUND_CANCELLED)
REFUND_TRANSITIONS = {
    REFUND_REQUESTED: (REFUND_INITIATED, REFUND_COMPLETED, REFUND_CANCELLED),
    REFUND_INITIATED: (REFUND_COMPLETED, REFUND_CANCELLED),
    REFUND_COMPLETED: (),
    REFUND_CANCELLED: (),
}
# Refund rows in unified.payment (kind = refund): only completed refunds are confirmed refunds;
# a cancelled request is not a refund record (`failed`, as F-02 treats failed website refunds).
REFUND_STATUS_MAP = {
    REFUND_REQUESTED: "unpaid",
    REFUND_INITIATED: "unpaid",
    REFUND_COMPLETED: "paid",
    REFUND_CANCELLED: "failed",
}

# --- customer service cases ---------------------------------------------------------------------
CASE_CATEGORIES = (
    "complaint",
    "damaged_product",
    "wrong_product",
    "delivery_issue",
    "after_sales",
    "inquiry",
    "other",
)
CASE_PRIORITIES = ("low", "normal", "high", "urgent")
C_OPEN = "open"
C_IN_PROGRESS = "in_progress"
C_WAITING = "waiting_customer"
C_RESOLVED = "resolved"
C_CLOSED = "closed"
C_CANCELLED = "cancelled"
CASE_STATUSES = (C_OPEN, C_IN_PROGRESS, C_WAITING, C_RESOLVED, C_CLOSED, C_CANCELLED)
CASE_UNRESOLVED = (C_OPEN, C_IN_PROGRESS, C_WAITING)
CASE_TRANSITIONS = {
    C_OPEN: (C_IN_PROGRESS, C_WAITING, C_RESOLVED, C_CANCELLED),
    C_IN_PROGRESS: (C_WAITING, C_RESOLVED, C_CANCELLED),
    C_WAITING: (C_IN_PROGRESS, C_RESOLVED, C_CANCELLED),
    C_RESOLVED: (C_CLOSED, C_IN_PROGRESS),  # reopened when the customer is not satisfied
    C_CLOSED: (),
    C_CANCELLED: (),
}
CASE_ACTIVITY_KINDS = ("created", "note", "status", "assignment", "priority")

# --- limits ---------------------------------------------------------------------------------------
TEXT_MAX = 2000
SHORT_TEXT_MAX = 500
TITLE_MAX = 300
REFERENCE_MAX = 200
MAX_LINES = 100
MAX_QUANTITY = 10000
MAX_AMOUNT = 99_999_999  # numeric(12, 2)
CLOCK_SKEW = timedelta(minutes=5)

# --- unified sales workspace (B043 / T031) --------------------------------------------------------
# One outcome per saved workspace interaction. Each outcome reuses the existing record it stands
# for: an opportunity (lead, follow-up, no sale), a quotation, a reservation or an order.
OUTCOME_LEAD = "lead"
OUTCOME_FOLLOW_UP = "follow_up"
OUTCOME_QUOTATION = "quotation"
OUTCOME_RESERVATION = "reservation"
OUTCOME_ORDER = "order"
OUTCOME_NO_SALE = "no_sale"
WORKSPACE_OUTCOMES = (
    OUTCOME_LEAD,
    OUTCOME_FOLLOW_UP,
    OUTCOME_QUOTATION,
    OUTCOME_RESERVATION,
    OUTCOME_ORDER,
    OUTCOME_NO_SALE,
)
# Outcomes recorded on an opportunity (no sales document).
OPPORTUNITY_OUTCOMES = (OUTCOME_LEAD, OUTCOME_FOLLOW_UP, OUTCOME_NO_SALE)
# Outcomes that create or convert a sales document (orders.manage_orders).
DOCUMENT_OUTCOMES = (OUTCOME_QUOTATION, OUTCOME_RESERVATION, OUTCOME_ORDER)
WORKSPACE_DIRECTIONS = ("inbound", "outbound")
WORKSPACE_NOTES_MAX = 1000  # business_customer_interaction.summary
# The workspace channel is the sales channel above; the interaction history and the opportunity
# keep their own vocabularies, so each channel maps to one value of each.
INTERACTION_CHANNEL_OF = {
    CHANNEL_PHONE: "phone",
    CHANNEL_WHATSAPP: "whatsapp",
    CHANNEL_FACEBOOK: "facebook_messenger",
    CHANNEL_INSTAGRAM: "instagram",
    CHANNEL_SHOWROOM: "in_person",
    CHANNEL_WEBSITE_ASSISTED: "website_chat",
    CHANNEL_CORPORATE: "other",
    CHANNEL_OTHER: "other",
}
OPPORTUNITY_SOURCE_OF = {
    CHANNEL_WHATSAPP: "whatsapp",
    CHANNEL_SHOWROOM: "walk_in",
    CHANNEL_WEBSITE_ASSISTED: "website",
}

# Lead channels added by leads.0005 (B045); used only once that migration is applied.
SOCIAL_OPPORTUNITY_SOURCE_OF = {CHANNEL_FACEBOOK: "facebook", CHANNEL_INSTAGRAM: "instagram"}
