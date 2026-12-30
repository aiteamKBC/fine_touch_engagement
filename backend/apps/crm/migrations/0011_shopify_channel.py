# ruff: noqa: E501
"""Shopify as a sales channel (B049 / T037 §5.8, owner prompt "B049 - Shopify Commerce
Integration" and owner answers, 2026-12-30). PREPARED, NOT APPLIED. Apply after crm.0010.

1. Registry: `crm.source_system` row `shopify` (sales channel, **inactive**: hidden from the
   channel selector until a Super Admin activates a store with the owner's activation approval).
2. Status map: the derived Shopify order statuses and the Shopify payment statuses
   (`crm.channel_status_map`). Only carrier-confirmed delivery counts as a confirmed sale (owner
   decision 2026-12-30); fulfilled but not delivered is open.
3. `crm.record_channel_purchase` also accepts Shopify purchase evidence (`shopify:<store>:<order>`);
   nothing else in the function changes.
4. `crm.contract_version()` -> 2.7.0. No function signature of the website contract changes.

No customer, sale or other business row is created or changed. Reverse restores the crm.0010
function and contract, removes the status map rows and leaves the registry row inactive (registry
rows are permanent and never deleted).
"""

import importlib

from django.db import migrations

M2 = importlib.import_module("apps.crm.migrations.0002_integrity_and_operations")
M10 = importlib.import_module("apps.crm.migrations.0010_customer_merge_and_purchase_evidence")

CONTRACT_VERSION = "2.7.0"
OLD_CHECK = M10.NEW_CHECK
NEW_CHECK = (
    "IF v_ref !~ '^(kent_wnl|kent_fine_touch|engagement_center|historical_import|shopify):' THEN"
)
if OLD_CHECK not in M10.RECORD_CHANNEL_PURCHASE:
    raise ValueError("crm.0010 evidence check not found")
RECORD_CHANNEL_PURCHASE = M10.RECORD_CHANNEL_PURCHASE.replace(OLD_CHECK, NEW_CHECK)
CONTRACT = M10.CONTRACT.replace(f"'{M10.CONTRACT_VERSION}'", f"'{CONTRACT_VERSION}'")

# Frozen copies of apps.shopify.vocabulary.REGISTRY_ROW and STATUS_MAP (2026-12-30).
REGISTRY_ROW = ("shopify", "sales_channel", "Shopify", "Shopify", 25)
STATUS_NOTE = "Shopify (B049)"
STATUS_MAP = (
    ("shopify", "order", "unfulfilled", "open", None, STATUS_NOTE),
    ("shopify", "order", "partially_fulfilled", "open", None, STATUS_NOTE),
    ("shopify", "order", "fulfilled", "open", None, "Shipped, delivery not confirmed (B049)"),
    ("shopify", "order", "delivered", "completed", True, "Carrier-confirmed delivery (B049)"),
    ("shopify", "order", "cancelled", "cancelled", False, STATUS_NOTE),
    ("shopify", "order", "refunded", "returned", False, "Fully refunded (B049)"),
    ("shopify", "payment", "paid", "paid", None, "Order financial status (B049)"),
    ("shopify", "payment", "partially_refunded", "paid", None, "Order financial status (B049)"),
    ("shopify", "payment", "refunded", "refunded", None, "Order financial status (B049)"),
    ("shopify", "payment", "partially_paid", "unpaid", None, "Order financial status (B049)"),
    ("shopify", "payment", "authorized", "unpaid", None, "Order financial status (B049)"),
    ("shopify", "payment", "pending", "unpaid", None, "Order and transaction status (B049)"),
    ("shopify", "payment", "voided", "unpaid", None, "Order financial status (B049)"),
    ("shopify", "payment", "expired", "unpaid", None, "Order financial status (B049)"),
    ("shopify", "payment", "success", "paid", None, "Transaction status (B049)"),
    ("shopify", "payment", "failure", "failed", None, "Transaction status (B049)"),
    ("shopify", "payment", "error", "failed", None, "Transaction status (B049)"),
    ("shopify", "payment", "awaiting_response", "unpaid", None, "Transaction status (B049)"),
)


def _literal(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


SEED_REGISTRY = (  # constant vocabulary values, quoted by _literal
    "INSERT INTO crm.source_system (code, kind, name_ar, name_en, sort_order, is_active) VALUES ("  # noqa: S608
    + ", ".join(_literal(x) for x in REGISTRY_ROW)
    + ", false) ON CONFLICT (code) DO NOTHING"
)
SEED_STATUS_MAP = (  # constant vocabulary values, quoted by _literal
    "INSERT INTO crm.channel_status_map (source_system, domain, source_value, unified_value, "  # noqa: S608
    "counts_as_confirmed_sale, note) VALUES "
    + ", ".join("(" + ", ".join(_literal(x) for x in row) + ")" for row in STATUS_MAP)
    + " ON CONFLICT DO NOTHING"
)
# Reverse: registry rows are permanent (deletes are forbidden by trigger source_system_no_delete,
# crm.0006, and codes are never reused), so the `shopify` row is kept and made inactive again; it
# then shows nowhere. Re-applying the migration finds it (ON CONFLICT DO NOTHING).
UNSEED_STATUS_MAP = "DELETE FROM crm.channel_status_map WHERE source_system = 'shopify'"
UNSEED_REGISTRY = "UPDATE crm.source_system SET is_active = false WHERE code = 'shopify'"


class Migration(migrations.Migration):
    dependencies = [("crm", "0010_customer_merge_and_purchase_evidence")]

    operations = [
        migrations.RunSQL(
            sql=[SEED_REGISTRY, SEED_STATUS_MAP],
            reverse_sql=[UNSEED_STATUS_MAP, UNSEED_REGISTRY],
        ),
        migrations.RunSQL(
            sql=[RECORD_CHANNEL_PURCHASE, CONTRACT, M2.REVOKE_PUBLIC],
            reverse_sql=[M10.RECORD_CHANNEL_PURCHASE, M10.CONTRACT, M2.REVOKE_PUBLIC],
        ),
    ]
