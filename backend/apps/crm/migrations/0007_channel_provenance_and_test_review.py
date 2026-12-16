# ruff: noqa: E501, S608
"""Channel provenance for CRM-created customers and a suspected-test review reason (B040 / T028;
owner prompt "Integrated CRM Implementation", 2026-12-15).

- `crm._resolve_source`: the Engagement Center may now record a registered **sales channel**
  (`crm.source_system.kind = 'sales_channel'`) as the provenance of a customer it creates from
  channel data (central-crm-master-model.md §6 rule 4). The website caller (`ecommerce`) is
  unchanged; any other code is still rejected.
- identity review reason `suspected_test_record` (D7): a channel identity with test signs is
  queued for staff instead of creating a customer.
- `crm.contract_version()` → 2.3.0. No function signature changes.

Reverse: restores the 0002 function body, the 2.2.0 contract and the previous reason list.
"""

import importlib

from django.db import migrations, models

M2 = importlib.import_module("apps.crm.migrations.0002_integrity_and_operations")
M6 = importlib.import_module("apps.crm.migrations.0006_multichannel_registry_and_catalogue")

CONTRACT_VERSION = "2.3.0"
_PATH = "SET search_path = pg_catalog, pg_temp"

RESOLVE_SOURCE = rf"""
CREATE OR REPLACE FUNCTION crm._resolve_source(p_requested text)
RETURNS text LANGUAGE plpgsql STABLE {_PATH} AS $$
DECLARE
  v_caller text := crm._caller_system();
  v text := coalesce(p_requested, '');
BEGIN
  IF v_caller = 'ecommerce' THEN
    IF v NOT IN ('', 'ecommerce') THEN
      PERFORM crm._fail('CRM07', 'source_not_permitted', 'source_system');
    END IF;
    RETURN 'ecommerce';
  END IF;
  IF v = '' THEN
    RETURN 'engagement_center';
  END IF;
  IF v IN ('engagement_center', 'historical_import') THEN
    RETURN v;
  END IF;
  IF EXISTS (SELECT 1 FROM crm.source_system s
              WHERE s.code = v AND s.kind = 'sales_channel' AND s.is_active) THEN
    RETURN v;
  END IF;
  RETURN crm._check_choice(v, ARRAY['engagement_center', 'historical_import'], 'source_system');
END
$$"""

RESTORE_RESOLVE_SOURCE = rf"""
CREATE OR REPLACE FUNCTION crm._resolve_source(p_requested text)
RETURNS text LANGUAGE plpgsql STABLE {_PATH} AS $$
DECLARE
  v_caller text := crm._caller_system();
  v text := coalesce(p_requested, '');
BEGIN
  IF v_caller = 'ecommerce' THEN
    IF v NOT IN ('', 'ecommerce') THEN
      PERFORM crm._fail('CRM07', 'source_not_permitted', 'source_system');
    END IF;
    RETURN 'ecommerce';
  END IF;
  IF v = '' THEN
    RETURN 'engagement_center';
  END IF;
  RETURN crm._check_choice(v, ARRAY['engagement_center', 'historical_import'], 'source_system');
END
$$"""

CONTRACT = rf"""
CREATE OR REPLACE FUNCTION crm.contract_version()
RETURNS text LANGUAGE sql IMMUTABLE {_PATH} AS $$ SELECT '{CONTRACT_VERSION}'::text $$"""

OLD_REASONS = (
    "name_conflict_for_phone",
    "phone_invalid",
    "phone_missing",
    "email_on_other_customer",
    "multiple_candidates",
    "conflicting_evidence",
)
NEW_REASONS = (*OLD_REASONS, "suspected_test_record")


class Migration(migrations.Migration):
    dependencies = [("crm", "0006_multichannel_registry_and_catalogue")]

    operations = [
        migrations.RemoveConstraint(model_name="identityreview", name="crm_review_reason_valid"),
        migrations.AddConstraint(
            model_name="identityreview",
            constraint=models.CheckConstraint(
                condition=models.Q(reason__in=NEW_REASONS), name="crm_review_reason_valid"
            ),
        ),
        migrations.RunSQL(
            sql=[RESOLVE_SOURCE, CONTRACT, M2.REVOKE_PUBLIC],
            reverse_sql=[RESTORE_RESOLVE_SOURCE, M6.CONTRACT, M2.REVOKE_PUBLIC],
        ),
    ]
