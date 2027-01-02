"""Platform display names in English in both languages (owner decision "Platform naming",
2027-01-01, and the owner's approval of this data migration the same day; B044 revision).

Only the Arabic display label `crm.source_system.name_ar` of the three communication-platform rows
changes (WhatsApp, Facebook, Instagram). Codes, kinds, sort order, activity, relationships,
permissions and the API are unchanged; `name_en` already holds the English name. A row is changed
only while it still holds the original seeded label, so a label edited since is never overwritten.
Reverse restores the original labels, again only where this migration's value is still present.
No schema change and no other row is touched.
"""

from django.db import migrations

# (code, original Arabic label seeded by crm.0010, new label). Frozen copy, 2027-01-01.
RENAMES = (
    ("whatsapp", "واتساب", "WhatsApp"),
    ("facebook", "فيسبوك", "Facebook"),
    ("instagram", "إنستغرام", "Instagram"),
)

UPDATE = (
    "UPDATE crm.source_system SET name_ar = %s "
    "WHERE code = %s AND kind = 'communication' AND name_ar = %s"
)


def _forward(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        for code, old, new in RENAMES:
            cursor.execute(UPDATE, [new, code, old])


def _reverse(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        for code, old, new in RENAMES:
            cursor.execute(UPDATE, [old, code, new])


class Migration(migrations.Migration):
    dependencies = [("crm", "0011_shopify_channel")]

    operations = [migrations.RunPython(_forward, _reverse, elidable=False)]
