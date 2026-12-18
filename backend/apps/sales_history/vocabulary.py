"""Historical sales vocabularies (B037 / T024, restored by B039 / T027 on 2026-12-15;
design: Engineering/schema/sales-history.md).

Codes are stored next to the original text: the code is an interpretation for reporting, the
original is the evidence. A value outside these tables keeps its original text with code `other`.
"""

# Sheet layouts found in the workbooks.
LAYOUT_STANDARD = "standard"  # A deduction, B net (=D-A), D total … (Feb–Dec)
LAYOUT_NET_FIRST = "net_first"  # A net, B shipping-or-commission checkbox, C total … (January)
# Yearly customer and order register (2019–2023, transcribed from paper records): one sheet per
# year, title in row 1, header in row 2, no financial columns (B039, 2026-12-15).
LAYOUT_CUSTOMER_REGISTER = "customer_register"
LAYOUT_REGISTER_SUMMARY = "register_summary"  # the register's per-year count sheet
LAYOUTS = (LAYOUT_STANDARD, LAYOUT_NET_FIRST, LAYOUT_CUSTOMER_REGISTER, LAYOUT_REGISTER_SUMMARY)

# Row classification (every worksheet row gets exactly one).
ROW_HEADER = "header"
ROW_TRANSACTION = "transaction"
ROW_BLANK_INVOICE_SLOT = "blank_invoice_slot"  # invoice number pre-filled, nothing else entered
ROW_AMOUNT_WITHOUT_CUSTOMER = "amount_without_customer"  # money but no customer or invoice
ROW_TEXT_FRAGMENT = "text_fragment"  # stray text (e.g. an address) with no transaction
ROW_SUMMARY = "summary"  # totals, per-payment-method summaries
ROW_EMPTY = "empty"
ROW_KINDS = (
    ROW_HEADER,
    ROW_TRANSACTION,
    ROW_BLANK_INVOICE_SLOT,
    ROW_AMOUNT_WITHOUT_CUSTOMER,
    ROW_TEXT_FRAGMENT,
    ROW_SUMMARY,
    ROW_EMPTY,
)

# Resolution of a source row after planning/import.
RES_PENDING = "pending"
RES_IMPORTED = "imported"
RES_DUPLICATE = "duplicate"
RES_NEEDS_REVIEW = "needs_review"
RES_EXCLUDED = "excluded"
RESOLUTIONS = (RES_PENDING, RES_IMPORTED, RES_DUPLICATE, RES_NEEDS_REVIEW, RES_EXCLUDED)

# Review reasons (why a transaction could not be imported automatically).
REVIEW_PHONE_INVALID = "phone_invalid"
REVIEW_PHONE_MISSING = "phone_missing"
REVIEW_NAME_MISSING = "customer_name_missing"
REVIEW_NAME_CONFLICT = "name_conflict_for_phone"
# Several telephone numbers in one record: which one identifies the customer is a staff decision.
REVIEW_MULTIPLE_PHONES = "multiple_phone_numbers"
REVIEW_INVOICE_CONFLICT = "invoice_number_conflict"
REVIEW_NO_CUSTOMER = "amount_without_customer"
REVIEW_FRAGMENT = "text_fragment"
# Exclusion reasons (rows that are not transactions).
EXCLUDED_HEADER = "header_row"
EXCLUDED_SUMMARY = "summary_row"
EXCLUDED_EMPTY = "empty_row"
EXCLUDED_BLANK_SLOT = "unused_invoice_number"

# Payment status (column "حالة السداد").
STATUS_PAID = "paid"
STATUS_NOT_PAID = "not_paid"
STATUS_RETURNED = "returned"
STATUS_UNKNOWN = "unknown"
PAYMENT_STATUSES = (STATUS_PAID, STATUS_NOT_PAID, STATUS_RETURNED, STATUS_UNKNOWN)
PAYMENT_STATUS_TEXT = {
    "paid": STATUS_PAID,
    "not-paid": STATUS_NOT_PAID,
    "not paid": STATUS_NOT_PAID,
    "مرتجع": STATUS_RETURNED,
    "returns": STATUS_RETURNED,
    "returned": STATUS_RETURNED,
}

CODE_OTHER = "other"
# Payment method (column "طريقه الدفع"), keyed by normalised lower-case text.
PAYMENT_METHOD_TEXT = {
    "cash": "cash",
    "qnb": "bank_qnb",
    "b.misr": "bank_banque_misr",
    "orange": "wallet_orange",
}
PAYMENT_METHOD_CODES = ("", "cash", "bank_qnb", "bank_banque_misr", "wallet_orange", CODE_OTHER)
# Shipping method (column "طريقه الشحن").
SHIPPING_METHOD_TEXT = {
    "شحن خاص": "private_courier",
    "j and t": "jt_express",
    "jet express": "jet_express",
    "استلام من المكتب": "office_pickup",
    "easy box": "easy_box",
    "amazon": "amazon",
    "حاله خاصه": "special_case",
}
SHIPPING_METHOD_CODES = (
    "",
    "private_courier",
    "jt_express",
    "jet_express",
    "office_pickup",
    "easy_box",
    "amazon",
    "special_case",
    CODE_OTHER,
)

# Phone country policy for numbers stored without a country code (a per-batch owner decision).
COUNTRY_POLICY_NONE = "none"  # only numbers already in international form
COUNTRY_POLICY_EG = "EG"  # Egyptian mobiles 0?1[0125]XXXXXXXX → +201…
COUNTRY_POLICIES = (COUNTRY_POLICY_NONE, COUNTRY_POLICY_EG)

# Batch state.
BATCH_PLANNED = "planned"
BATCH_RUNNING = "running"
BATCH_COMPLETED = "completed"
BATCH_FAILED = "failed"
BATCH_STATUSES = (BATCH_PLANNED, BATCH_RUNNING, BATCH_COMPLETED, BATCH_FAILED)

# Source system recorded on CRM customers created by the import (crm vocabulary).
CRM_SOURCE = "historical_import"

# Fields an authorised employee may complete or correct on a historical sale (owner prompt
# "Master Implementation, Remediation & Operational Readiness", 2026-12-18, section 7). Identity
# (customer, phone, source row, batch, dedup key), provenance, the as-recorded date and the
# original texts are never edited: they are the evidence. Customer details are corrected on the
# CRM customer (Customer 360), not on the sale snapshot.
CORRECTABLE_FIELDS = (
    "invoice_number",
    "sale_date",
    "currency",
    "total_amount",
    "deduction_amount",
    "net_amount",
    "payment_status",
    "payment_method_code",
    "collection_details",
    "items_description",
)
MONEY_CORRECTION_FIELDS = ("total_amount", "deduction_amount", "net_amount")
# Recorded as date_interpretation when staff set a date that differs from the date as recorded
# (keeps the constraint hist_sale_date_correction_explained satisfied and explained).
DATE_MANUAL_CORRECTION = "manual_correction"
