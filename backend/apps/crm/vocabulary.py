"""Controlled vocabularies of the shared CRM (B035 / T022).

These values are part of the cross-application contract: the database CHECK constraints, the
SQL operations (migration crm.0002) and the integration package
(Engineering/integration/shared-crm/README.md) use exactly these strings. Adding a value is a
backward-compatible contract change; removing or renaming one is a breaking change (T022 §7).
"""

# Customer kinds (B035: individual and business customers).
INDIVIDUAL = "individual"
BUSINESS = "business"
CUSTOMER_TYPES = (INDIVIDUAL, BUSINESS)

# Customer lifecycle. `merged` is reserved for a future, reviewed merge workflow (no automatic
# merging, B035 §8); `archived` hides a customer from new activity without deleting history.
ACTIVE = "active"
ARCHIVED = "archived"
MERGED = "merged"
CUSTOMER_STATUSES = (ACTIVE, ARCHIVED, MERGED)

# Commercial lifecycle (B036). Separate from the technical record state above: an archived
# customer keeps its stage, and a stage never changes the record state. Ordered: a customer only
# moves forward (enforced by trigger), so an existing customer is never downgraded to a lead.
# Purchase stages require confirmation from the authoritative order system (a future, approved
# integration); no operation sets them yet.
STAGE_LEAD = "lead"
STAGE_PROSPECT = "prospect"
STAGE_CUSTOMER = "customer"
STAGE_REPEAT_CUSTOMER = "repeat_customer"
LIFECYCLE_STAGES = (STAGE_LEAD, STAGE_PROSPECT, STAGE_CUSTOMER, STAGE_REPEAT_CUSTOMER)
PURCHASE_STAGES = (STAGE_CUSTOMER, STAGE_REPEAT_CUSTOMER)
# Stages the Engagement Center may set today (staff qualification of a potential customer).
STAFF_SETTABLE_STAGES = (STAGE_PROSPECT,)

# Interface language preference; "" = unknown.
LANGUAGES = ("", "ar", "en")

# The system that created or last changed a record (data provenance).
SOURCE_ENGAGEMENT_CENTER = "engagement_center"
SOURCE_ECOMMERCE = "ecommerce"
SOURCE_HISTORICAL_IMPORT = "historical_import"
SOURCE_SYSTEMS = (SOURCE_ENGAGEMENT_CENTER, SOURCE_ECOMMERCE, SOURCE_HISTORICAL_IMPORT)

# Sales channels (B040 / T028, owner-confirmed names 2026-12-15). Since contract 2.2.0 every
# `source_system` column references the registry `crm.source_system` (FK) instead of a fixed
# CHECK list: a future channel is one registry row, not a schema change. The tuple above lists
# the systems the existing SQL operations accept as callers; it is not the registry.
SOURCE_KENT_WNL = "kent_wnl"  # Kent WNL, 3D storefront (FTEC_ECOMMERCE_DATABASE_URL)
SOURCE_KENT_FINE_TOUCH = "kent_fine_touch"  # Kent Fine Touch, 2D storefront (FTEC_PRODUCTS_…)
SALES_CHANNELS = (SOURCE_KENT_WNL, SOURCE_KENT_FINE_TOUCH)
# Shopify stores (B049 / T037): one sales channel registered by crm.0011 (inactive until a store
# is activated). Not part of SOURCE_REGISTRY (the frozen crm.0006 seed).
SOURCE_SHOPIFY = "shopify"

# Registry kinds. Only `sales_channel` rows appear in the Global Channel Selector.
KIND_INTERNAL = "internal"
KIND_IMPORT = "import"
KIND_SALES_CHANNEL = "sales_channel"
KIND_INTEGRATION = "integration"  # legacy B035 website-caller code `ecommerce` (0 rows use it)
# Communication platforms (B042 §6, crm.0010): channels through which a person talks to the
# company. They hold platform identities (`crm.external_reference`, reference type
# `platform_user`) and never appear in the Global Channel Selector: a communication channel is
# not a sales channel, an acquisition source or a lifecycle stage.
KIND_COMMUNICATION = "communication"
SOURCE_KINDS = (
    KIND_INTERNAL,
    KIND_IMPORT,
    KIND_SALES_CHANNEL,
    KIND_INTEGRATION,
    KIND_COMMUNICATION,
)
# Registry seed (code, kind, name_ar, name_en, sort_order), written by migration crm.0006.
SOURCE_REGISTRY = (
    (SOURCE_KENT_WNL, KIND_SALES_CHANNEL, "كنت WNL", "Kent WNL", 10),
    (SOURCE_KENT_FINE_TOUCH, KIND_SALES_CHANNEL, "كنت فاين تاتش", "Kent Fine Touch", 20),
    (SOURCE_ENGAGEMENT_CENTER, KIND_INTERNAL, "مركز خدمة العملاء", "Engagement Center", 30),
    (SOURCE_HISTORICAL_IMPORT, KIND_IMPORT, "المبيعات السابقة", "Historical sales", 40),
    (SOURCE_ECOMMERCE, KIND_INTEGRATION, "تكامل الموقع (قديم)", "Website integration (legacy)", 90),
)

# Identity review (D3, 2026-12-15): automatic linking only on a valid, unique normalised phone
# with no conflicting evidence; everything else is queued here. Never merged automatically.
REVIEW_REASONS = (
    "name_conflict_for_phone",
    "phone_invalid",
    "phone_missing",
    "email_on_other_customer",
    "multiple_candidates",
    "conflicting_evidence",
    # Former D7 test flag (retired by B042, 2026-12-28: no automatic test classification).
    "suspected_test_record",
)
REVIEW_SUSPECTED_TEST = "suspected_test_record"
REVIEW_NAME_CONFLICT = "name_conflict_for_phone"
# Reasons retired by the final B042 owner decisions (2026-12-28): no record is classified as a
# test automatically, and a normalised phone owned by one active customer links the record even
# when the name is spelled differently. The values stay valid for the existing rows (history);
# nothing opens a review with them any more, and an open one is reprocessed under the normal
# identity rules (closed when the record is linked or created, replaced by a genuine conflict
# otherwise).
SUPERSEDED_REVIEW_REASONS = (REVIEW_SUSPECTED_TEST, REVIEW_NAME_CONFLICT)
REVIEW_OPEN = "open"
REVIEW_STATUSES = (REVIEW_OPEN, "linked", "created", "dismissed")
REVIEW_REFERENCE_TYPES = (
    "customer_account",
    "order_contact",
    "quote_contact",
    "review_contact",
    "contact_message",
    # A person known only by a communication-platform identity (B042 §6; no adapter yet).
    "platform_identity",
)

# Master Product Catalogue (D11, D15). A master product is `proposed` by the matcher and becomes
# `active` only when staff confirm a link; links are suggested → confirmed | rejected.
MASTER_PROPOSED = "proposed"
MASTER_ACTIVE = "active"
MASTER_RETIRED = "retired"
MASTER_STATUSES = (MASTER_PROPOSED, MASTER_ACTIVE, MASTER_RETIRED)
MASTER_KINDS = ("item", "set")
LINK_SUGGESTED = "suggested"
LINK_CONFIRMED = "confirmed"
LINK_REJECTED = "rejected"
PRODUCT_LINK_STATUSES = (LINK_SUGGESTED, LINK_CONFIRMED, LINK_REJECTED)
# Shared Fine Touch product code (D15): optional, never required for synchronisation.
PRODUCT_CODE_PATTERN = r"^[A-Z0-9][A-Z0-9._-]{0,39}$"

# Unified statuses (D6): channel statuses are mapped by data (crm.channel_status_map); the
# original value is always kept. Unmapped values report as `unknown`.
STATUS_DOMAIN_ORDER = "order"
STATUS_DOMAIN_PAYMENT = "payment"
STATUS_DOMAINS = (STATUS_DOMAIN_ORDER, STATUS_DOMAIN_PAYMENT)
UNIFIED_ORDER_STATUSES = ("open", "completed", "cancelled", "returned", "unknown")
UNIFIED_PAYMENT_STATUSES = ("paid", "unpaid", "refunded", "failed", "unknown")

# Confirmed test records (D7): excluded from business reporting, never deleted.
TEST_RECORD_ENTITIES = ("order", "quote_request", "customer_account", "payment")
TEST_MARK_ACTIVE = "active"
TEST_MARK_WITHDRAWN = "withdrawn"
TEST_MARK_STATUSES = (TEST_MARK_ACTIVE, TEST_MARK_WITHDRAWN)

# Contact points (phone numbers and e-mail addresses share one table).
PHONE = "phone"
EMAIL = "email"
CONTACT_KINDS = (PHONE, EMAIL)
CONTACT_LABELS = ("", "mobile", "home", "work", "other")
# How a contact point was verified. "" = unverified. `agent_confirmed` is weaker evidence than a
# one-time code and is recorded separately so consumers can decide how much to trust it.
VERIFICATION_METHODS = ("", "otp_sms", "otp_whatsapp", "email_link", "agent_confirmed")

# Child-record state (contact points and addresses are removed softly, never deleted).
REMOVED = "removed"
RECORD_STATUSES = (ACTIVE, REMOVED)

# External references (identity links to records in other systems).
UNLINKED = "unlinked"
LINK_STATUSES = (ACTIVE, UNLINKED)
# Opaque identifiers of other systems and reference types: lowercase codes, validated by format
# rather than a fixed list so a new system needs no schema change (T022 §7).
CODE_PATTERN = r"^[a-z][a-z0-9_]{1,29}$"

# Audit (crm.customer_event) entity and action names, written by the database triggers.
AUDITED_ENTITIES = ("customer", "contact_point", "address", "external_reference")
AUDIT_ACTIONS = ("created", "updated")

# Machine-readable error codes raised by the SQL operations (SQLSTATE → meaning).
SQLSTATE_VALIDATION = "CRM01"
SQLSTATE_IDEMPOTENCY_CONFLICT = "CRM02"
SQLSTATE_NOT_FOUND = "CRM03"
SQLSTATE_VERSION_CONFLICT = "CRM04"
SQLSTATE_INVALID_STATE = "CRM05"
SQLSTATE_REFERENCE_CONFLICT = "CRM06"
SQLSTATE_NOT_PERMITTED = "CRM07"

# Idempotency keys supplied by callers.
IDEMPOTENCY_KEY_PATTERN = r"^[A-Za-z0-9._:-]{8,100}$"

# Upper bound of candidate rows a contact match returns (no directory enumeration).
MATCH_LIMIT = 20

# Contract version reported by crm.contract_version() (T022 §7). 2.0.0: a normalised phone
# number belongs to one customer only (B036); guest-checkout resolution; commercial lifecycle.
# 2.1.0 (crm.0005, additive): Engagement Center operations for the historical import
# (resolve_historical_customer, record_historical_purchase). Built for B037, parked by B038 on
# 2026-12-14, restored by B039 on 2026-12-15. The website contract is unchanged.
# 2.2.0 (crm.0006, additive; B040/T028 approved 2026-12-15): source-system registry (FK instead
# of CHECK lists), identity review, master products, channel product links, channel status map,
# confirmed test records. No function signature changed; the website contract is unchanged.
# 2.3.0 (crm.0007): channel provenance and test review. 2.4.0 (crm.0008): forward-only channel
# purchase lifecycle function. crm.0008 is recorded as applied to the central CRM on 2026-12-17
# (django_migrations; the live crm.contract_version() returns 2.4.0, checked read-only on
# 2026-12-18), so the deployed contract is 2.4.0.
# 2.5.0 (crm.0009, prepared 2026-12-27, not applied): native Engagement Center sales accepted as
# lifecycle evidence. This constant stays the deployed contract until crm.0009 is applied.
# 2.6.0 (crm.0010, prepared 2026-12-28, not applied; B042/T030): customer merge
# (`crm.merge_customers`, append-only `crm.customer_merge`), historical sales accepted as purchase
# evidence by `crm.record_channel_purchase`, communication-platform registry rows.
CONTRACT_VERSION = "2.4.0"

# Lifecycle history reason recorded for a newly created customer.
LIFECYCLE_REASON_CREATED = "created"


# --- Customer merge and communication platforms (B042 / T030, crm.0010) ------------------------
# Communication-platform registry seed (code, kind, name_ar, name_en, sort_order). Platform names
# are English in both languages (owner decision 2027-01-01, crm.0012).
COMMUNICATION_PLATFORMS = (
    ("whatsapp", KIND_COMMUNICATION, "WhatsApp", "WhatsApp", 60),
    ("facebook", KIND_COMMUNICATION, "Facebook", "Facebook", 61),
    ("instagram", KIND_COMMUNICATION, "Instagram", "Instagram", 62),
    ("website_chat", KIND_COMMUNICATION, "المحادثة على الموقع", "Website chat", 63),
    ("telephony", KIND_COMMUNICATION, "الهاتف", "Telephone", 64),
)
PLATFORM_USER = "platform_user"  # external_reference.reference_type of a platform identity
MERGE_REASON_MIN = 10
MERGE_REASON_MAX = 500
LIFECYCLE_REASON_MERGE = "customer_merge"
