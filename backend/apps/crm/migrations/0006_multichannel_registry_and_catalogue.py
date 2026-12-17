# ruff: noqa: E501, S608  -- SQL is built only from module constants, never input.
"""M1: central CRM contract 2.2.0 (B040 / T028, approved by the owner 2026-12-15, prompt "Phase 3 —
Central CRM Database Implementation"; design: Engineering/schema/central-crm-master-model.md).

Additive. In schema `crm` only:
- `crm.source_system` registry, seeded with the two sales channels (Kent WNL, Kent Fine Touch),
  the Engagement Center, the historical import and the legacy `ecommerce` integration code.
- The five `source_system` CHECK lists (customer, contact_point, address, external_reference,
  idempotency_record) are replaced by foreign keys to the registry. Every existing value
  (`historical_import` on all 524 customers and their contact points) is a registry row, so the
  foreign keys validate against the existing data; no row is changed.
- New tables: identity_review (D3), master_product and channel_product_link (D11, D15),
  channel_status_map (D6, D12; seeded with the statuses observed on 2026-12-15), and
  confirmed_test_record (D7).
- Triggers: `updated_at` maintenance and no-delete protection on the new business tables.
- `crm.contract_version()` → 2.2.0. No function signature of the website contract changes.

Privileges: EXECUTE revoked from PUBLIC on every `crm` function again; nothing is granted.
Reverse: drops the foreign keys and the new objects and restores the CHECK lists (state
operations) and contract 2.1.0; it fails safely (PROTECT/RESTRICT) if new data references them.
"""

import importlib

import django.db.models.deletion
import django.db.models.functions.datetime
import uuid
from django.db import migrations, models

M2 = importlib.import_module("apps.crm.migrations.0002_integrity_and_operations")
M5 = importlib.import_module("apps.crm.migrations.0005_historical_import_operations")

CONTRACT_VERSION = "2.2.0"
_PATH = "SET search_path = pg_catalog, pg_temp"

# (code, kind, name_ar, name_en, sort_order). Frozen copy of apps.crm.vocabulary.SOURCE_REGISTRY.
REGISTRY = (
    ("kent_wnl", "sales_channel", "كنت WNL", "Kent WNL", 10),
    ("kent_fine_touch", "sales_channel", "كنت فاين تاتش", "Kent Fine Touch", 20),
    ("engagement_center", "internal", "مركز خدمة العملاء", "Engagement Center", 30),
    ("historical_import", "import", "المبيعات السابقة", "Historical sales", 40),
    ("ecommerce", "integration", "تكامل الموقع (قديم)", "Website integration (legacy)", 90),
)

# Initial status mapping (D6). Values observed read-only on 2026-12-15; values not listed report
# as `unknown` until mapped. `counts_as_confirmed_sale` (D12) is set only where unambiguous
# (delivered/completed = true; cancelled/returned = false); NULL = not decided by the owner.
# (source_system, domain, source_value, unified_value, counts_as_confirmed_sale, note)
STATUS_MAP = (
    # Historical sales: every imported row is an invoiced sale; returns are marked by status.
    ("historical_import", "order", "invoiced", "completed", True, "Imported invoiced sale"),
    ("historical_import", "order", "returned", "returned", False, ""),
    ("historical_import", "payment", "paid", "paid", None, ""),
    ("historical_import", "payment", "not_paid", "unpaid", None, ""),
    ("historical_import", "payment", "returned", "refunded", None, ""),
    ("historical_import", "payment", "unknown", "unknown", None, ""),
    # Kent Fine Touch: commerce_order.status / payment_status; commerce_payment.status.
    ("kent_fine_touch", "order", "pending", "open", None, ""),
    ("kent_fine_touch", "order", "confirmed", "open", None, ""),
    ("kent_fine_touch", "order", "preparing", "open", None, ""),
    ("kent_fine_touch", "order", "shipped", "open", None, ""),
    ("kent_fine_touch", "order", "delivered", "completed", True, ""),
    ("kent_fine_touch", "order", "cancelled", "cancelled", False, ""),
    ("kent_fine_touch", "order", "returned", "returned", False, ""),
    ("kent_fine_touch", "payment", "paid", "paid", None, "Order payment status"),
    ("kent_fine_touch", "payment", "unpaid", "unpaid", None, "Order payment status"),
    ("kent_fine_touch", "payment", "succeeded", "paid", None, "Payment record status"),
    ("kent_fine_touch", "payment", "pending", "unpaid", None, "Payment record status"),
    ("kent_fine_touch", "payment", "failed", "failed", None, "Payment record status"),
    # Kent WNL: order status derived from refunded_at / cancelled_at, else fulfillment_status.
    ("kent_wnl", "order", "delivered", "completed", True, ""),
    ("kent_wnl", "order", "cancelled", "cancelled", False, "cancelled_at is set"),
    ("kent_wnl", "order", "refunded", "returned", False, "refunded_at is set"),
    ("kent_wnl", "payment", "paid", "paid", None, ""),
    ("kent_wnl", "payment", "pending", "unpaid", None, ""),
    ("kent_wnl", "payment", "failed", "failed", None, ""),
)


def _literal(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


SEED_REGISTRY = (
    "INSERT INTO crm.source_system (code, kind, name_ar, name_en, sort_order) VALUES "
    + ", ".join("(" + ", ".join(_literal(x) for x in row) + ")" for row in REGISTRY)
)
SEED_STATUS_MAP = (
    "INSERT INTO crm.channel_status_map (source_system, domain, source_value, unified_value, "
    "counts_as_confirmed_sale, note) VALUES "
    + ", ".join("(" + ", ".join(_literal(x) for x in row) + ")" for row in STATUS_MAP)
)

# The CHECK lists are replaced by foreign keys (RESTRICT: a registry row in use is never deleted
# or renamed). ADD CONSTRAINT validates every existing row inside this transaction.
SOURCE_FK_TABLES = (
    ("customer", "crm_customer_source_fk"),
    ("contact_point", "crm_contact_source_fk"),
    ("address", "crm_address_source_fk"),
    ("external_reference", "crm_extref_source_fk"),
    ("idempotency_record", "crm_idem_source_fk"),
)
ADD_SOURCE_FKS = [
    f"ALTER TABLE crm.{table} ADD CONSTRAINT {name} FOREIGN KEY (source_system) "
    "REFERENCES crm.source_system (code) ON UPDATE RESTRICT ON DELETE RESTRICT"
    for table, name in SOURCE_FK_TABLES
]
DROP_SOURCE_FKS = [
    f"ALTER TABLE crm.{table} DROP CONSTRAINT {name}" for table, name in SOURCE_FK_TABLES
]

TRIGGER_FUNCTIONS = [
    rf"""
CREATE FUNCTION crm.tg_set_updated_at()
RETURNS trigger LANGUAGE plpgsql {_PATH} AS $$
BEGIN
  IF NEW IS NOT DISTINCT FROM OLD THEN
    RETURN NEW;
  END IF;
  NEW.updated_at := now();
  RETURN NEW;
END
$$""",
]
NEW_TABLES = (
    "source_system",
    "identity_review",
    "master_product",
    "channel_product_link",
    "channel_status_map",
    "confirmed_test_record",
)
NO_DELETE_TABLES = (
    "source_system",
    "identity_review",
    "master_product",
    "channel_product_link",
    "confirmed_test_record",
)
TRIGGERS = [
    f"CREATE TRIGGER {t}_touch BEFORE UPDATE ON crm.{t} FOR EACH ROW EXECUTE FUNCTION crm.tg_set_updated_at()"
    for t in NEW_TABLES
] + [
    f"CREATE TRIGGER {t}_no_delete BEFORE DELETE ON crm.{t} FOR EACH ROW EXECUTE FUNCTION crm.tg_forbid('delete_not_allowed')"
    for t in NO_DELETE_TABLES
]
DROP_TRIGGERS = [f"DROP TRIGGER IF EXISTS {t}_touch ON crm.{t}" for t in NEW_TABLES] + [
    f"DROP TRIGGER IF EXISTS {t}_no_delete ON crm.{t}" for t in NO_DELETE_TABLES
]

CONTRACT = rf"""
CREATE OR REPLACE FUNCTION crm.contract_version()
RETURNS text LANGUAGE sql IMMUTABLE {_PATH} AS $$ SELECT '{CONTRACT_VERSION}'::text $$"""

TABLE_COMMENTS = [
    "COMMENT ON TABLE crm.source_system IS 'Registry of CRM data sources; kind=sales_channel rows are the sales channels (B040/T028).'",
    "COMMENT ON TABLE crm.identity_review IS 'Channel identities awaiting staff review; never merged automatically (B040 D3).'",
    "COMMENT ON TABLE crm.master_product IS 'Master Product Catalogue entries; channel values stay on channel listings (B040 D11).'",
    "COMMENT ON TABLE crm.channel_product_link IS 'Suggested/confirmed/rejected links between channel listings and master products (B040 D11).'",
    "COMMENT ON TABLE crm.channel_status_map IS 'Channel status to unified status mapping; original status always kept (B040 D6, D12).'",
    "COMMENT ON TABLE crm.confirmed_test_record IS 'Channel records confirmed as tests; excluded from business reporting (B040 D7).'",
]


class Migration(migrations.Migration):

    dependencies = [
        ('crm', '0005_historical_import_operations'),
    ]

    operations = [
        migrations.CreateModel(
            name='ChannelProductLink',
            fields=[
                ('id', models.UUIDField(db_default=models.Func(function='uuidv7', output_field=models.UUIDField()), default=uuid.uuid7, editable=False, primary_key=True, serialize=False)),
                ('source_product_pk', models.CharField(max_length=200)),
                ('source_variant_pk', models.CharField(blank=True, db_default='', max_length=200)),
                ('link_status', models.CharField(db_default='suggested', max_length=20)),
                ('configuration_note', models.CharField(blank=True, db_default='', max_length=500)),
                ('match_score', models.DecimalField(blank=True, decimal_places=4, max_digits=5, null=True)),
                ('match_evidence', models.JSONField(db_default=models.Value({}, models.JSONField()))),
                ('decided_by_reference', models.CharField(blank=True, db_default='', max_length=200)),
                ('decided_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
            options={
                'db_table': 'crm"."channel_product_link',
                'ordering': ('channel', 'source_product_pk', 'id'),
                'default_permissions': (),
            },
        ),
        migrations.CreateModel(
            name='ChannelStatusMap',
            fields=[
                ('id', models.BigAutoField(primary_key=True, serialize=False)),
                ('domain', models.CharField(max_length=10)),
                ('source_value', models.CharField(max_length=60)),
                ('unified_value', models.CharField(max_length=20)),
                ('counts_as_confirmed_sale', models.BooleanField(blank=True, null=True)),
                ('note', models.CharField(blank=True, db_default='', max_length=300)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
            options={
                'db_table': 'crm"."channel_status_map',
                'ordering': ('source_system', 'domain', 'source_value'),
                'default_permissions': (),
            },
        ),
        migrations.CreateModel(
            name='ConfirmedTestRecord',
            fields=[
                ('id', models.UUIDField(db_default=models.Func(function='uuidv7', output_field=models.UUIDField()), default=uuid.uuid7, editable=False, primary_key=True, serialize=False)),
                ('entity', models.CharField(max_length=30)),
                ('source_pk', models.CharField(max_length=200)),
                ('status', models.CharField(db_default='active', max_length=20)),
                ('reason', models.CharField(blank=True, db_default='', max_length=300)),
                ('marked_by_reference', models.CharField(blank=True, db_default='', max_length=200)),
                ('withdrawn_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
            options={
                'db_table': 'crm"."confirmed_test_record',
                'ordering': ('channel', 'entity', 'source_pk'),
                'default_permissions': (),
            },
        ),
        migrations.CreateModel(
            name='IdentityReview',
            fields=[
                ('id', models.UUIDField(db_default=models.Func(function='uuidv7', output_field=models.UUIDField()), default=uuid.uuid7, editable=False, primary_key=True, serialize=False)),
                ('reference_type', models.CharField(max_length=30)),
                ('external_id', models.CharField(max_length=200)),
                ('reason', models.CharField(max_length=40)),
                ('candidates', models.JSONField(db_default=models.Value([], models.JSONField()))),
                ('evidence', models.JSONField(db_default=models.Value({}, models.JSONField()))),
                ('status', models.CharField(db_default='open', max_length=20)),
                ('resolved_by_reference', models.CharField(blank=True, db_default='', max_length=200)),
                ('resolved_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
            options={
                'db_table': 'crm"."identity_review',
                'ordering': ('created_at', 'id'),
                'default_permissions': (),
            },
        ),
        migrations.CreateModel(
            name='MasterProduct',
            fields=[
                ('id', models.UUIDField(db_default=models.Func(function='uuidv7', output_field=models.UUIDField()), default=uuid.uuid7, editable=False, primary_key=True, serialize=False)),
                ('kind', models.CharField(db_default='item', max_length=10)),
                ('name_ar', models.CharField(blank=True, db_default='', max_length=300)),
                ('name_en', models.CharField(blank=True, db_default='', max_length=300)),
                ('product_code', models.CharField(blank=True, max_length=40, null=True)),
                ('status', models.CharField(db_default='proposed', max_length=20)),
                ('notes', models.CharField(blank=True, db_default='', max_length=1000)),
                ('created_by_reference', models.CharField(blank=True, db_default='', max_length=200)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
            options={
                'db_table': 'crm"."master_product',
                'ordering': ('id',),
                'default_permissions': (),
            },
        ),
        migrations.CreateModel(
            name='SourceSystem',
            fields=[
                ('code', models.CharField(max_length=30, primary_key=True, serialize=False)),
                ('kind', models.CharField(max_length=20)),
                ('name_ar', models.CharField(max_length=100)),
                ('name_en', models.CharField(max_length=100)),
                ('is_active', models.BooleanField(db_default=True)),
                ('sort_order', models.SmallIntegerField(db_default=100)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
            options={
                'db_table': 'crm"."source_system',
                'ordering': ('sort_order', 'code'),
                'default_permissions': (),
            },
        ),
        migrations.RemoveConstraint(
            model_name='address',
            name='crm_address_source_valid',
        ),
        migrations.RemoveConstraint(
            model_name='contactpoint',
            name='crm_contact_source_valid',
        ),
        migrations.RemoveConstraint(
            model_name='customer',
            name='crm_customer_source_valid',
        ),
        migrations.RemoveConstraint(
            model_name='externalreference',
            name='crm_extref_source_valid',
        ),
        migrations.RemoveConstraint(
            model_name='idempotencyrecord',
            name='crm_idem_source_valid',
        ),
        migrations.AddField(
            model_name='identityreview',
            name='customer',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='crm.customer'),
        ),
        migrations.AddConstraint(
            model_name='masterproduct',
            constraint=models.CheckConstraint(condition=models.Q(('kind__in', ('item', 'set'))), name='crm_mp_kind_valid'),
        ),
        migrations.AddConstraint(
            model_name='masterproduct',
            constraint=models.CheckConstraint(condition=models.Q(('status__in', ('proposed', 'active', 'retired'))), name='crm_mp_status_valid'),
        ),
        migrations.AddConstraint(
            model_name='masterproduct',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('name_ar', ''), _negated=True), models.Q(('name_en', ''), _negated=True), _connector='OR'), name='crm_mp_name_present'),
        ),
        migrations.AddConstraint(
            model_name='masterproduct',
            constraint=models.CheckConstraint(condition=models.Q(('product_code__isnull', True), ('product_code__regex', '^[A-Z0-9][A-Z0-9._-]{0,39}$'), _connector='OR'), name='crm_mp_code_format'),
        ),
        migrations.AddConstraint(
            model_name='masterproduct',
            constraint=models.UniqueConstraint(condition=models.Q(('product_code__isnull', False)), fields=('product_code',), name='crm_mp_code_unique'),
        ),
        migrations.AddField(
            model_name='channelproductlink',
            name='master_product',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='channel_links', to='crm.masterproduct'),
        ),
        migrations.AddConstraint(
            model_name='sourcesystem',
            constraint=models.CheckConstraint(condition=models.Q(('code__regex', '^[a-z][a-z0-9_]{1,29}$')), name='crm_src_code_format'),
        ),
        migrations.AddConstraint(
            model_name='sourcesystem',
            constraint=models.CheckConstraint(condition=models.Q(('kind__in', ('internal', 'import', 'sales_channel', 'integration'))), name='crm_src_kind_valid'),
        ),
        migrations.AddConstraint(
            model_name='sourcesystem',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('name_ar', ''), _negated=True), models.Q(('name_en', ''), _negated=True)), name='crm_src_names_present'),
        ),
        migrations.AddField(
            model_name='identityreview',
            name='source_system',
            field=models.ForeignKey(db_column='source_system', on_delete=django.db.models.deletion.PROTECT, related_name='+', to='crm.sourcesystem'),
        ),
        migrations.AddField(
            model_name='confirmedtestrecord',
            name='channel',
            field=models.ForeignKey(db_column='channel_code', on_delete=django.db.models.deletion.PROTECT, related_name='+', to='crm.sourcesystem'),
        ),
        migrations.AddField(
            model_name='channelstatusmap',
            name='source_system',
            field=models.ForeignKey(db_column='source_system', on_delete=django.db.models.deletion.PROTECT, related_name='+', to='crm.sourcesystem'),
        ),
        migrations.AddField(
            model_name='channelproductlink',
            name='channel',
            field=models.ForeignKey(db_column='channel_code', on_delete=django.db.models.deletion.PROTECT, related_name='+', to='crm.sourcesystem'),
        ),
        migrations.AddConstraint(
            model_name='identityreview',
            constraint=models.CheckConstraint(condition=models.Q(('reference_type__in', ('customer_account', 'order_contact', 'quote_contact', 'review_contact', 'contact_message'))), name='crm_review_reftype_valid'),
        ),
        migrations.AddConstraint(
            model_name='identityreview',
            constraint=models.CheckConstraint(condition=models.Q(('reason__in', ('name_conflict_for_phone', 'phone_invalid', 'phone_missing', 'email_on_other_customer', 'multiple_candidates', 'conflicting_evidence'))), name='crm_review_reason_valid'),
        ),
        migrations.AddConstraint(
            model_name='identityreview',
            constraint=models.CheckConstraint(condition=models.Q(('status__in', ('open', 'linked', 'created', 'dismissed'))), name='crm_review_status_valid'),
        ),
        migrations.AddConstraint(
            model_name='identityreview',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('external_id', ''), _negated=True), ('external_id__regex', '^(\\S(.*\\S)?)?$')), name='crm_review_extid_present'),
        ),
        migrations.AddConstraint(
            model_name='identityreview',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('status', 'open'), ('resolved_at__isnull', True)), models.Q(models.Q(('status', 'open'), _negated=True), ('resolved_at__isnull', False)), _connector='OR'), name='crm_review_resolution_consistent'),
        ),
        migrations.AddConstraint(
            model_name='identityreview',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('status__in', ('linked', 'created')), _negated=True), ('customer__isnull', False), _connector='OR'), name='crm_review_resolved_has_customer'),
        ),
        migrations.AddConstraint(
            model_name='identityreview',
            constraint=models.UniqueConstraint(condition=models.Q(('status', 'open')), fields=('source_system', 'reference_type', 'external_id'), name='crm_review_one_open'),
        ),
        migrations.AddConstraint(
            model_name='confirmedtestrecord',
            constraint=models.CheckConstraint(condition=models.Q(('entity__in', ('order', 'quote_request', 'customer_account', 'payment'))), name='crm_test_entity_valid'),
        ),
        migrations.AddConstraint(
            model_name='confirmedtestrecord',
            constraint=models.CheckConstraint(condition=models.Q(('status__in', ('active', 'withdrawn'))), name='crm_test_status_valid'),
        ),
        migrations.AddConstraint(
            model_name='confirmedtestrecord',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('status', 'active'), ('withdrawn_at__isnull', True)), models.Q(('status', 'withdrawn'), ('withdrawn_at__isnull', False)), _connector='OR'), name='crm_test_withdrawn_consistent'),
        ),
        migrations.AddConstraint(
            model_name='confirmedtestrecord',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('source_pk', ''), _negated=True), ('source_pk__regex', '^(\\S(.*\\S)?)?$')), name='crm_test_pk_present'),
        ),
        migrations.AddConstraint(
            model_name='confirmedtestrecord',
            constraint=models.UniqueConstraint(condition=models.Q(('status', 'active')), fields=('channel', 'entity', 'source_pk'), name='crm_test_one_active'),
        ),
        migrations.AddConstraint(
            model_name='channelstatusmap',
            constraint=models.CheckConstraint(condition=models.Q(('domain__in', ('order', 'payment'))), name='crm_csm_domain_valid'),
        ),
        migrations.AddConstraint(
            model_name='channelstatusmap',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('domain', 'order'), ('unified_value__in', ('open', 'completed', 'cancelled', 'returned', 'unknown'))), models.Q(('domain', 'payment'), ('unified_value__in', ('paid', 'unpaid', 'refunded', 'failed', 'unknown')), ('counts_as_confirmed_sale__isnull', True)), _connector='OR'), name='crm_csm_unified_valid'),
        ),
        migrations.AddConstraint(
            model_name='channelstatusmap',
            constraint=models.CheckConstraint(condition=models.Q(('source_value__regex', '^[a-z0-9][a-z0-9_ -]{0,59}$')), name='crm_csm_source_value_format'),
        ),
        migrations.AddConstraint(
            model_name='channelstatusmap',
            constraint=models.UniqueConstraint(fields=('source_system', 'domain', 'source_value'), name='crm_csm_unique'),
        ),
        migrations.AddIndex(
            model_name='channelproductlink',
            index=models.Index(fields=['channel', 'source_product_pk'], name='crm_cpl_listing_idx'),
        ),
        migrations.AddConstraint(
            model_name='channelproductlink',
            constraint=models.CheckConstraint(condition=models.Q(('link_status__in', ('suggested', 'confirmed', 'rejected'))), name='crm_cpl_status_valid'),
        ),
        migrations.AddConstraint(
            model_name='channelproductlink',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('source_product_pk', ''), _negated=True), ('source_product_pk__regex', '^(\\S(.*\\S)?)?$')), name='crm_cpl_product_present'),
        ),
        migrations.AddConstraint(
            model_name='channelproductlink',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('link_status', 'suggested'), ('decided_at__isnull', True)), models.Q(models.Q(('link_status', 'suggested'), _negated=True), ('decided_at__isnull', False)), _connector='OR'), name='crm_cpl_decision_consistent'),
        ),
        migrations.AddConstraint(
            model_name='channelproductlink',
            constraint=models.CheckConstraint(condition=models.Q(('match_score__isnull', True), models.Q(('match_score__gte', 0), ('match_score__lte', 1)), _connector='OR'), name='crm_cpl_score_range'),
        ),
        migrations.AddConstraint(
            model_name='channelproductlink',
            constraint=models.UniqueConstraint(condition=models.Q(('link_status', 'confirmed')), fields=('channel', 'source_product_pk', 'source_variant_pk'), name='crm_cpl_one_confirmed'),
        ),
        migrations.AddConstraint(
            model_name='channelproductlink',
            constraint=models.UniqueConstraint(condition=models.Q(('link_status__in', ('suggested', 'confirmed'))), fields=('master_product', 'channel', 'source_product_pk', 'source_variant_pk'), name='crm_cpl_pair_unique_live'),
        ),
        # --- Hand-written (M1): registry seed, CHECK -> FK, seed, triggers, contract ---------
        migrations.RunSQL(
            sql=[SEED_REGISTRY, *ADD_SOURCE_FKS, SEED_STATUS_MAP, *TRIGGER_FUNCTIONS, *TRIGGERS,
                 *TABLE_COMMENTS, CONTRACT, M2.REVOKE_PUBLIC],
            reverse_sql=[*DROP_TRIGGERS, "DROP FUNCTION IF EXISTS crm.tg_set_updated_at()",
                         *DROP_SOURCE_FKS, M5.CONTRACT, M2.REVOKE_PUBLIC],
        ),
    ]
