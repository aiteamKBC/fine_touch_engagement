"""Vocabularies of the Shopify commerce integration (B049 / T037).

Pure constants: no Django import, so parsing, signatures and their tests stay offline.
"""

import re
from datetime import timedelta

SOURCE = "shopify"  # crm.source_system code and unified channel_code (one channel, many stores)
API_VERSION_DEFAULT = "2026-10"

# Registry row (code, kind, name_ar, name_en, sort_order), seeded inactive by crm.0011.
REGISTRY_ROW = (SOURCE, "sales_channel", "Shopify", "Shopify", 25)

STORE_REF_PATTERN = r"^[a-z][a-z0-9_]{1,19}$"
SHOP_DOMAIN_PATTERN = r"^[a-z0-9][a-z0-9-]{0,98}\.myshopify\.com$"
CREDENTIAL_REF_PATTERN = r"^[A-Z][A-Z0-9_]{0,39}$"
CURRENCY_PATTERN = r"^[A-Z]{3}$"
STORE_REF_RE = re.compile(STORE_REF_PATTERN)
SHOP_DOMAIN_RE = re.compile(SHOP_DOMAIN_PATTERN)
CREDENTIAL_REF_RE = re.compile(CREDENTIAL_REF_PATTERN)

# --- store ------------------------------------------------------------------------------------
STORE_DISABLED = "disabled"
STORE_ACTIVE = "active"
STORE_PAUSED = "paused"
STORE_UNINSTALLED = "uninstalled"
# A former store that has ceased trading: its history is kept from the store's own CSV exports
# (one-time historical import, 2026-12-30) and it can never be activated, imported from the API,
# reconciled or receive webhooks.
STORE_CLOSED = "closed"
STORE_STATES = (STORE_DISABLED, STORE_ACTIVE, STORE_PAUSED, STORE_UNINSTALLED, STORE_CLOSED)

HEALTH_UNKNOWN = "unknown"
HEALTH_HEALTHY = "healthy"
HEALTH_DEGRADED = "degraded"
HEALTH_FAILING = "failing"
HEALTH_STATES = (HEALTH_UNKNOWN, HEALTH_HEALTHY, HEALTH_DEGRADED, HEALTH_FAILING)

# --- webhook events ---------------------------------------------------------------------------
E_RECEIVED = "received"
E_PROCESSED = "processed"
E_IGNORED = "ignored"
E_FAILED = "failed"
EVENT_STATES = (E_RECEIVED, E_PROCESSED, E_IGNORED, E_FAILED)
EVENT_BACKOFF_MINUTES = (1, 5, 15, 60, 240)
EVENT_MAX_ATTEMPTS = 6
MAX_BODY_BYTES = 1024 * 1024

# Topics applied to the local copy (others are stored and marked ignored).
CUSTOMER_TOPICS = (
    "customers/create",
    "customers/update",
    "customers/enable",
    "customers/disable",
)
CUSTOMER_DELETE = "customers/delete"
CUSTOMER_MERGE = "customers/merge"
PRODUCT_TOPICS = ("products/create", "products/update")
PRODUCT_DELETE = "products/delete"
INVENTORY_TOPICS = ("inventory_levels/update", "inventory_levels/connect")
INVENTORY_DISCONNECT = "inventory_levels/disconnect"
ORDER_TOPICS = (
    "orders/create",
    "orders/updated",
    "orders/paid",
    "orders/cancelled",
    "orders/fulfilled",
    "orders/partially_fulfilled",
    "orders/edited",
)
ORDER_DELETE = "orders/delete"
TRANSACTION_CREATE = "order_transactions/create"
REFUND_CREATE = "refunds/create"
FULFILLMENT_TOPICS = ("fulfillments/create", "fulfillments/update")
CHECKOUT_TOPICS = ("checkouts/create", "checkouts/update")
CHECKOUT_DELETE = "checkouts/delete"
APP_UNINSTALLED = "app/uninstalled"
SHOP_UPDATE = "shop/update"
CUSTOMERS_DATA_REQUEST = "customers/data_request"
CUSTOMERS_REDACT = "customers/redact"
SHOP_REDACT = "shop/redact"
PRIVACY_TOPICS = (CUSTOMERS_DATA_REQUEST, CUSTOMERS_REDACT, SHOP_REDACT)

# Webhook subscriptions the setup document lists (GraphQL enum names are the upper-case form).
SUBSCRIBED_TOPICS = (
    *CUSTOMER_TOPICS,
    CUSTOMER_DELETE,
    CUSTOMER_MERGE,
    *PRODUCT_TOPICS,
    PRODUCT_DELETE,
    *INVENTORY_TOPICS,
    INVENTORY_DISCONNECT,
    *ORDER_TOPICS,
    ORDER_DELETE,
    TRANSACTION_CREATE,
    REFUND_CREATE,
    *FULFILLMENT_TOPICS,
    *CHECKOUT_TOPICS,
    CHECKOUT_DELETE,
    APP_UNINSTALLED,
    SHOP_UPDATE,
)

# --- synchronisation runs ---------------------------------------------------------------------
RUN_IMPORT = "initial_import"
RUN_RECONCILE = "reconcile"
RUN_KINDS = (RUN_IMPORT, RUN_RECONCILE)
# A manual run is queued by the request and executed by the worker (B049 finalisation,
# 2026-12-30); scheduled reconciliations already run in the worker and start as `running`.
RUN_QUEUED = "queued"
RUN_RUNNING = "running"
RUN_COMPLETED = "completed"
RUN_FAILED = "failed"
RUN_STATES = (RUN_QUEUED, RUN_RUNNING, RUN_COMPLETED, RUN_FAILED)
RUN_ACTIVE = (RUN_QUEUED, RUN_RUNNING)
# A queued run the worker has not started within this delay, or a running run without progress
# for this long, is closed as failed so a stopped worker never blocks the store for good.
RUN_QUEUE_TIMEOUT = timedelta(minutes=30)
RUN_STALL_TIMEOUT = timedelta(hours=2)
RUN_ERROR_NOT_STARTED = "worker_not_started"
RUN_ERROR_INTERRUPTED = "interrupted"
RUN_ERROR_QUEUE = "queue_unavailable"
RESOURCES = ("customers", "products", "orders", "abandoned_checkouts")
PAGE_SIZE = 100
RECONCILE_OVERLAP = timedelta(minutes=10)  # re-read a margin before the cursor

# --- privacy requests -------------------------------------------------------------------------
PRIVACY_OPEN = "open"
PRIVACY_COMPLETED = "completed"
PRIVACY_STATES = (PRIVACY_OPEN, PRIVACY_COMPLETED)
PRIVACY_KINDS = ("customers_data_request", "customers_redact", "shop_redact")

# --- orders and payments ----------------------------------------------------------------------
# Payment gateways whose "paid" is recorded by store staff, never gateway evidence. Compared on
# the lower-cased gateway name; COD variants map to payment method `cod` (D-A eligible).
COD_GATEWAY_MARKERS = ("cash on delivery", "cash_on_delivery", "cod")
MANUAL_GATEWAYS = ("manual", "bogus", "custom", "bank deposit", "money order", "")
METHOD_COD = "cod"
METHOD_MANUAL = "manual"
PAYMENT_KINDS = ("sale", "capture")  # money in
REFUND_KIND = "refund"
COUNTED_TRANSACTION_KINDS = (*PAYMENT_KINDS, REFUND_KIND)
SUCCESS = "success"

# Derived order statuses (unified.sale source_order_status) and their crm.channel_status_map
# rows (source_system, domain, source_value, unified_value, counts_as_confirmed_sale, note).
DERIVED_CANCELLED = "cancelled"
DERIVED_REFUNDED = "refunded"
DERIVED_DELIVERED = "delivered"
DERIVED_FULFILLED = "fulfilled"
DERIVED_PARTIAL = "partially_fulfilled"
DERIVED_UNFULFILLED = "unfulfilled"
STATUS_NOTE = "Shopify (B049)"
STATUS_MAP = (
    (SOURCE, "order", DERIVED_UNFULFILLED, "open", None, STATUS_NOTE),
    (SOURCE, "order", DERIVED_PARTIAL, "open", None, STATUS_NOTE),
    (SOURCE, "order", DERIVED_FULFILLED, "open", None, "Shipped, delivery not confirmed (B049)"),
    (SOURCE, "order", DERIVED_DELIVERED, "completed", True, "Carrier-confirmed delivery (B049)"),
    (SOURCE, "order", DERIVED_CANCELLED, "cancelled", False, STATUS_NOTE),
    (SOURCE, "order", DERIVED_REFUNDED, "returned", False, "Fully refunded (B049)"),
    # Order financial status (unified.sale source_payment_status).
    (SOURCE, "payment", "paid", "paid", None, "Order financial status (B049)"),
    (SOURCE, "payment", "partially_refunded", "paid", None, "Order financial status (B049)"),
    (SOURCE, "payment", "refunded", "refunded", None, "Order financial status (B049)"),
    (SOURCE, "payment", "partially_paid", "unpaid", None, "Order financial status (B049)"),
    (SOURCE, "payment", "authorized", "unpaid", None, "Order financial status (B049)"),
    (SOURCE, "payment", "pending", "unpaid", None, "Order and transaction status (B049)"),
    (SOURCE, "payment", "voided", "unpaid", None, "Order financial status (B049)"),
    (SOURCE, "payment", "expired", "unpaid", None, "Order financial status (B049)"),
    # Transaction status (unified.payment source_status).
    (SOURCE, "payment", "success", "paid", None, "Transaction status (B049)"),
    (SOURCE, "payment", "failure", "failed", None, "Transaction status (B049)"),
    (SOURCE, "payment", "error", "failed", None, "Transaction status (B049)"),
    (SOURCE, "payment", "awaiting_response", "unpaid", None, "Transaction status (B049)"),
)

# --- identity changes (SH-9) -------------------------------------------------------------------
# Same rules as the website channels (channel_sync.identity.change_rule): a change of name, phone
# or email of a linked Shopify identity, or a deleted Shopify customer, is recorded for review and
# never applied to the CRM customer.
CHANGE_OPEN = "open"
CHANGE_REVIEWED = "reviewed"
CHANGE_STATES = (CHANGE_OPEN, CHANGE_REVIEWED)
CHANGE_OUTCOME_CRM_UPDATED = "crm_updated"
CHANGE_OUTCOME_NO_CHANGE = "no_change"
CHANGE_OUTCOMES = (CHANGE_OUTCOME_CRM_UPDATED, CHANGE_OUTCOME_NO_CHANGE)
CHANGE_RULE_DELETED = "source_record_deleted"
CHANGE_RULES = (
    "channel_name_changed",
    "channel_phone_changed",
    "channel_phone_on_other_customer",
    "channel_email_changed",
    "channel_email_on_other_customer",
    CHANGE_RULE_DELETED,
)
CHANGE_FIELDS = ("name", "phone", "email", "*")

# --- abandoned checkouts ----------------------------------------------------------------------
CHECKOUT_ABANDONED = "abandoned"
CHECKOUT_RECOVERED = "recovered"

# --- audit ------------------------------------------------------------------------------------
AUDIT_STORE_CREATED = "shopify.store_created"
AUDIT_STORE_UPDATED = "shopify.store_updated"
AUDIT_STORE_STATUS = "shopify.store_status_changed"
AUDIT_EVENT_REPROCESSED = "shopify.event_reprocessed"
AUDIT_SYNC_STARTED = "shopify.sync_started"
AUDIT_PRIVACY_COMPLETED = "shopify.privacy_request_completed"
AUDIT_CHECKOUT_FOLLOW_UP = "shopify.checkout_follow_up"
# A follow-up time and responsible employee set on a checkout's opportunity (first time, then any
# change of employee or time); recorded on the opportunity (2027-01-01).
AUDIT_CHECKOUT_FOLLOW_UP_ASSIGNED = "shopify.checkout_follow_up_assigned"
AUDIT_CHECKOUT_FOLLOW_UP_REASSIGNED = "shopify.checkout_follow_up_reassigned"
CHECKOUT_REFERENCE_PREFIX = "checkout:"
AUDIT_IDENTITY_CHANGE_REVIEWED = "shopify.identity_change_reviewed"
AUDIT_HISTORY_IMPORTED = "shopify.history_imported"
AUDIT_HISTORY_REVERTED = "shopify.history_reverted"
AUDIT_HISTORY_RECORD_RESOLVED = "shopify.history_record_resolved"

# --- one-time historical import from Shopify CSV exports (former stores) -----------------------
# The seven standard Shopify admin exports; each file is identified by its content hash.
HISTORY_FILE_KINDS = (
    "orders",
    "transactions",
    "customers",
    "products",
    "inventory",
    "abandoned_checkouts",
    "discounts",
)
HISTORY_PARSER_VERSION = "1"
HISTORY_BATCH_COMPLETED = "completed"
HISTORY_BATCH_REVERTED = "reverted"
HISTORY_BATCH_STATES = (HISTORY_BATCH_COMPLETED, HISTORY_BATCH_REVERTED)
# Entities recorded per source record.
HISTORY_ENTITIES = (
    "customer",
    "product",
    "order",
    "abandoned_checkout",
    "discount",
    "inventory_level",
    "product_link",  # a suggested master-catalogue link created by the import
    "master_product",  # a proposed master product created by the import
)
# What happened to each source record.
H_CREATED = "created"  # written to the store's local copy
H_UNCHANGED = "unchanged"  # already present with identical content (a re-run)
H_UPDATED = "updated"  # present from an earlier batch, content changed in the new export
H_LINKED = "linked_existing"  # the same sale already exists in the CRM: not imported again
H_HELD = "held_for_review"  # possible duplicate: not imported until a Super Admin decides
H_EXCLUDED = "excluded"  # unusable source row (reason recorded)
HISTORY_ACTIONS = (H_CREATED, H_UNCHANGED, H_UPDATED, H_LINKED, H_HELD, H_EXCLUDED)
# Hold and exclusion reasons.
HOLD_SALE_NEAR_MATCH = "possible_existing_sale"  # same customer, near date or near amount
# Same customer, same amount within ±3 days: probably the same sale, but phone, amount and date
# proximity are never proof (owner prompt 2026-12-30, final release readiness): review decides.
HOLD_SALE_PROBABLE = "probable_existing_sale"
HOLD_SALE_SEVERAL = "several_existing_sales"  # more than one existing sale matches exactly
HOLD_HELD_REGISTER_ROW = "matches_held_register_row"  # B039 register row still under review
EXCLUDE_NO_IDENTIFIER = "missing_identifier"
HISTORY_REASONS = (
    "",
    HOLD_SALE_NEAR_MATCH,
    HOLD_SALE_PROBABLE,
    HOLD_SALE_SEVERAL,
    HOLD_HELD_REGISTER_ROW,
    EXCLUDE_NO_IDENTIFIER,
)
# Review decisions on held records.
RESOLVE_IMPORT = "import"  # a separate sale: import it now
RESOLVE_DUPLICATE = "duplicate"  # the existing sale is the same one: never import
HISTORY_RESOLUTIONS = (RESOLVE_IMPORT, RESOLVE_DUPLICATE)
# Owner-approved historical recognition of fulfilled orders of a closed store (SH-14,
# 2026-12-30): a separate, audited basis; never a delivery event, payment or collection.
RECOGNITION_BASIS = "shopify_historical_recognition"
# Source label while the former (closed) store is the only Shopify store: a distinct, identifiable
# source, never folded into the generic historical sales (owner prompt 2026-12-30). The first
# live store activated renames the channel "Shopify"; the former store keeps its own store name.
HISTORICAL_CHANNEL_NAME_EN = "Shopify – Historical"
HISTORICAL_CHANNEL_NAME_AR = "Shopify – السجل التاريخي"
LIVE_CHANNEL_NAME = "Shopify"
AUDIT_HISTORY_RECOGNISED = "shopify.history_recognised"
AUDIT_HISTORY_RECOGNITION_VOIDED = "shopify.history_recognition_voided"
# Owner-approved acceptance of successful payments recorded in a closed store's own historical
# exports (SH-17, 2027-01-01): a separate, audited evidence basis; never gateway- or
# staff-verified, never a new payment, collection or amount.
PAYMENT_ACCEPTANCE_BASIS = "shopify_history_payment_acceptance"
AUDIT_HISTORY_PAYMENTS_ACCEPTED = "shopify.history_payments_accepted"
AUDIT_HISTORY_PAYMENT_ACCEPTANCE_VOIDED = "shopify.history_payment_acceptance_voided"
# Matching windows against an existing sale of the same customer (B039 register, websites,
# direct sales). Only an identifier links automatically: an existing sale of the same customer
# that records this Shopify order number. The same amount within ±3 days is a probable
# duplicate, the same amount within ±31 days or any amount within ±7 days a possible one; both
# go to review (never proof on their own).
SALE_MATCH_EXACT_DAYS = 3
SALE_MATCH_NEAR_DAYS = 31
SALE_MATCH_DATE_ONLY_DAYS = 7
