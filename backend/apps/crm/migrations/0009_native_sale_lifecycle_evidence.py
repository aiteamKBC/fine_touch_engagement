# ruff: noqa: S608  -- SQL is built only from module constants, never input.
"""Native Engagement Center sales as lifecycle evidence (B041 §8, owner prompt "Complete Business
Capability Implementation", 2026-12-27).

`crm.record_channel_purchase` also accepts an evidence reference to a native order delivered or
completed in the Engagement Center (`engagement_center:` sale key), so a customer's purchase stage
counts direct sales exactly like website sales (qualifying purchases, apps.business.lifecycle).
Nothing else changes: same signature, forward only, same lifecycle guard and history. The
automatic qualification still writes nothing while FTEC_CRM_CHANNEL_LIFECYCLE_ENABLED is off.

`crm.contract_version()` → 2.5.0 (additive: the website contract is unchanged).
Privileges: EXECUTE revoked from PUBLIC on every `crm` function again; nothing is granted.
Reverse restores the 0008 function body and contract 2.4.0.
"""

import importlib

from django.db import migrations

M2 = importlib.import_module("apps.crm.migrations.0002_integrity_and_operations")
M8 = importlib.import_module("apps.crm.migrations.0008_channel_purchase_lifecycle")

OLD_CHECK = "IF v_ref !~ '^(kent_wnl|kent_fine_touch):' THEN"
NEW_CHECK = "IF v_ref !~ '^(kent_wnl|kent_fine_touch|engagement_center):' THEN"
if OLD_CHECK not in M8.RECORD_CHANNEL_PURCHASE:
    raise ValueError("crm.0008 evidence check not found")

FORWARD_FUNCTION = (
    M8.RECORD_CHANNEL_PURCHASE.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    .replace(OLD_CHECK, NEW_CHECK)
    .replace("'Must reference a website sale.'", "'Must reference a website or native sale.'")
)
REVERSE_FUNCTION = M8.RECORD_CHANNEL_PURCHASE.replace(
    "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1
)
CONTRACT_VERSION = "2.5.0"
CONTRACT = M8.CONTRACT.replace(f"'{M8.CONTRACT_VERSION}'", f"'{CONTRACT_VERSION}'")


class Migration(migrations.Migration):
    dependencies = [("crm", "0008_channel_purchase_lifecycle")]

    operations = [
        migrations.RunSQL(
            sql=[FORWARD_FUNCTION, CONTRACT, M2.REVOKE_PUBLIC],
            reverse_sql=[REVERSE_FUNCTION, M8.CONTRACT, M2.REVOKE_PUBLIC],
        ),
    ]
