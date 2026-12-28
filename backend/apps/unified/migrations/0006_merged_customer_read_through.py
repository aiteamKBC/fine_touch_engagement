# ruff: noqa: E501, S608  -- SQL is built only from module constants, never input.
"""Customer merge read-through and UAT cleanup in the unified views (B042 §1 and §5 / T030 §4,
owner prompts of 2026-12-28, including the final targeted corrections).

PREPARED, NOT APPLIED. Apply after crm.0010 and business.0009. Four views are redefined in place
(CREATE OR REPLACE VIEW; same columns, names, order and types): `unified.sale`,
`unified.payment`, `unified.quote_request` and `unified.customer_360`. Each keeps its earlier
body unchanged and wraps it:

1. Merge read-through (`sale`, `customer_360`): `customer_id` of a merged customer is mapped to
   the surviving customer (`crm.customer.merged_into`, always one step: crm.merge_customers
   re-points earlier merges). Records of a merged customer keep their original customer ID by
   design — historical sales (never modified), native orders, quotations, reservations and
   service cases (customer is immutable, orders.0002), notes, follow-ups and call outcomes.
   Website sales and quotation requests already follow, because the merge moves the external
   references. Every dashboard figure, report, export, Customer 360 view, lifecycle evaluation
   and drill-down reads these views, so they count a merged customer's history under the
   surviving customer, once. A reversed merge (crm.unmerge_customers) makes the customer active
   again, so the mapping stops by itself.
2. No automatic test classification (final B042 owner decision): `is_test` of a sale, payment
   or quotation request no longer comes from staff test marks (`crm.confirmed_test_record`,
   D7). It is true only for a record a Super Admin explicitly removed from the business figures
   through the UAT cleanup (`public.business_uat_cleanup`, an active row for that sale or
   quotation request). A payment follows its sale. Every consumer that already excludes
   `is_test` (customer channels and directory views, business selectors, lifecycle) therefore
   excludes exactly the cleaned UAT records and nothing else. `customer_360` reads
   `unified.sale` and `unified.quote_request`, so it follows.

Without a merge or a cleanup row the views return the same rows as before, except that records
under an active staff test mark are no longer flagged as tests. Reverse restores the 0005 / 0001
definitions.
"""

import importlib

from django.db import migrations

M1 = importlib.import_module("apps.unified.migrations.0001_views")
M5 = importlib.import_module("apps.unified.migrations.0005_native_sales")

SALE_COLUMNS = (
    "sale_key, channel_code, source_system, source_pk, source_reference, customer_id, sale_at, "
    "sale_date, currency, gross_amount, discount_amount, shipping_amount, net_amount, "
    "cancellation_fee, source_order_status, order_status, source_payment_status, payment_status, "
    "is_confirmed_sale, confirmation_decided, payment_method, fulfilment_stage, linked_sale_key, "
    "is_test, removed_at_source, synced_at"
)
PAYMENT_COLUMNS = (
    "payment_key, sale_key, channel_code, source_system, kind, source_status, payment_status, "
    "is_collected, amount, currency, method, reference, occurred_at, occurred_date, is_test, "
    "removed_at_source"
)
QUOTE_REQUEST_COLUMNS = (
    "quote_key, channel_code, source_pk, source_reference, source_status, request_kind, "
    "customer_id, opportunity_id, product_key, quantity, confidential, requested_at, is_test, "
    "removed_at_source"
)
CUSTOMER_360_COLUMNS = (
    "customer_id, occurred_at, entry_type, channel_code, source_system, entry_key, status, amount, is_test"
)

MERGED_JOIN = "  LEFT JOIN crm.customer mc ON mc.id = x.customer_id AND mc.status = 'merged'"
MERGED_CUSTOMER = "coalesce(mc.merged_into_id, x.customer_id) AS customer_id"


def cleaned(kind: str, key: str) -> str:
    """`is_test` = an active UAT cleanup row for this record (never a staff test mark)."""
    return (
        "EXISTS (SELECT 1 FROM public.business_uat_cleanup u"
        f" WHERE u.record_kind = '{kind}' AND u.record_key = x.{key}"
        " AND u.restored_at IS NULL) AS is_test"
    )


def _body(view_sql: str, view: str) -> str:
    sql = view_sql.lstrip()
    for head in (f"CREATE OR REPLACE VIEW unified.{view} AS", f"CREATE VIEW unified.{view} AS"):
        if sql.startswith(head):
            return sql[len(head) :]
    raise ValueError(f"unexpected definition of unified.{view}")


def wrap(view_sql: str, view: str, columns: str, overrides: dict[str, str], joins: str = "") -> str:
    """The same view with some columns replaced (every other column passed through)."""
    select = ", ".join(
        overrides.get(name.strip(), f"x.{name.strip()}") for name in columns.split(",")
    )
    return (
        f"CREATE OR REPLACE VIEW unified.{view} AS\n"
        f"SELECT {select}\n  FROM ({_body(view_sql, view)}\n) x\n{joins}"
    ).rstrip()


def read_through(view_sql: str, view: str, columns: str) -> str:
    """The same view with customer_id mapped to the surviving customer (kept for callers)."""
    return wrap(view_sql, view, columns, {"customer_id": MERGED_CUSTOMER}, MERGED_JOIN)


def _view(module, name: str) -> str:
    for view, sql in module.VIEWS:
        if view == name:
            return sql
    raise ValueError(name)


SALE_0005 = M5.FORWARD[0]
PAYMENT_0005 = M5.FORWARD[2]
CUSTOMER_360_0005 = M5.FORWARD[3]
QUOTE_REQUEST_0001 = _view(M1, "quote_request").replace("CREATE VIEW", "CREATE OR REPLACE VIEW", 1)

FORWARD = [
    wrap(
        SALE_0005,
        "sale",
        SALE_COLUMNS,
        {"customer_id": MERGED_CUSTOMER, "is_test": cleaned("sale", "sale_key")},
        MERGED_JOIN,
    ),
    wrap(PAYMENT_0005, "payment", PAYMENT_COLUMNS, {"is_test": cleaned("sale", "sale_key")}),
    wrap(
        QUOTE_REQUEST_0001,
        "quote_request",
        QUOTE_REQUEST_COLUMNS,
        {"is_test": cleaned("quote_request", "quote_key")},
    ),
    read_through(CUSTOMER_360_0005, "customer_360", CUSTOMER_360_COLUMNS),
]
REVERSE = [CUSTOMER_360_0005, QUOTE_REQUEST_0001, PAYMENT_0005, SALE_0005]


class Migration(migrations.Migration):
    dependencies = [
        ("unified", "0005_native_sales"),
        ("crm", "0010_customer_merge_and_purchase_evidence"),
        ("business", "0009_uat_cleanup_and_historical_settlement"),
    ]

    operations = [migrations.RunSQL(sql=FORWARD, reverse_sql=REVERSE)]
