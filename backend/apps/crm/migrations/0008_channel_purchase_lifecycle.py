# ruff: noqa: S608  -- SQL is built only from module constants (search_path, signatures), never input.
"""Website purchase stages of the commercial lifecycle (owner decision 2026-12-16; B036, B040 §15a).

Recorded as APPLIED to the central CRM on 2026-12-17 (django_migrations; the live
crm.contract_version() returns 2.4.0, checked read-only on 2026-12-18; previously documented as
prepared, not applied). The website lifecycle qualification (`apps.business.lifecycle`) still
writes nothing while FTEC_CRM_CHANNEL_LIFECYCLE_ENABLED is off.

- `crm.record_channel_purchase`: moves a customer forward to `customer` (one qualifying purchase)
  or `repeat_customer` (two or more distinct qualifying purchases), with an evidence reference to
  the latest qualifying website sale (`kent_wnl:` or `kent_fine_touch:` sale key). Like
  `crm.record_historical_purchase` it is the only kind of operation that sets
  `crm.lifecycle_evidence`, which the lifecycle guard (crm.0004) requires for purchase stages.
  Forward only: an earlier or equal stage is a no-op (never a downgrade), so repeated
  synchronisation, replayed events and repeated calls change nothing. The transition history
  (crm.lifecycle_transition, written by trigger) records reason `channel_purchase` and the evidence.
- `crm.contract_version()` → 2.4.0 (additive: the website contract is unchanged).

Privileges: EXECUTE revoked from PUBLIC on every `crm` function again; nothing is granted.
Additive: the reverse drops the function and restores contract 2.3.0.
"""

import importlib

from django.db import migrations

M2 = importlib.import_module("apps.crm.migrations.0002_integrity_and_operations")
M7 = importlib.import_module("apps.crm.migrations.0007_channel_provenance_and_test_review")

CONTRACT_VERSION = "2.4.0"
_PATH = "SET search_path = pg_catalog, pg_temp"
_DEFINER = f"SECURITY DEFINER {_PATH}"
_TAIL = "p_actor_reference text DEFAULT '', p_request_id text DEFAULT ''"

RECORD_CHANNEL_PURCHASE = rf"""
CREATE FUNCTION crm.record_channel_purchase(p_customer_id uuid, p_qualifying_purchases integer,
  p_evidence_reference text, {_TAIL})
RETURNS text LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  r crm.customer;
  v_target text;
  v_ref text;
  v_source text;
BEGIN
  PERFORM crm._require_engagement_center();
  IF p_qualifying_purchases IS NULL OR p_qualifying_purchases < 1 THEN
    PERFORM crm._fail('CRM01', 'invalid_value', 'qualifying_purchases', 'At least one qualifying purchase.');
  END IF;
  v_ref := crm._clean_text(p_evidence_reference, 200, 'evidence_reference');
  IF v_ref !~ '^(kent_wnl|kent_fine_touch):' THEN
    PERFORM crm._fail('CRM01', 'invalid_value', 'evidence_reference', 'Must reference a website sale.');
  END IF;
  v_source := split_part(v_ref, ':', 1);
  v_target := CASE WHEN p_qualifying_purchases >= 2 THEN 'repeat_customer' ELSE 'customer' END;
  PERFORM crm._set_context('record_channel_purchase', v_source, p_actor_reference, p_request_id);
  SELECT * INTO r FROM crm.customer c WHERE c.id = p_customer_id FOR UPDATE;
  IF NOT FOUND THEN
    PERFORM crm._fail('CRM03', 'customer_not_found', 'customer_id');
  END IF;
  IF r.status = 'merged' THEN
    PERFORM crm._fail('CRM05', 'customer_merged', 'customer_id', r.merged_into_id::text);
  END IF;
  IF crm._stage_rank(v_target) <= crm._stage_rank(r.lifecycle_stage) THEN
    RETURN r.lifecycle_stage;  -- never a downgrade; repeated calls are no-ops
  END IF;
  PERFORM set_config('crm.lifecycle_reason', 'channel_purchase', true);
  PERFORM set_config('crm.lifecycle_evidence', v_ref, true);
  UPDATE crm.customer c SET lifecycle_stage = v_target WHERE c.id = r.id;
  -- The evidence applies to this change only, not to later statements of the transaction.
  PERFORM set_config('crm.lifecycle_evidence', '', true);
  RETURN v_target;
END
$$"""

CONTRACT = rf"""
CREATE OR REPLACE FUNCTION crm.contract_version()
RETURNS text LANGUAGE sql IMMUTABLE {_PATH} AS $$ SELECT '{CONTRACT_VERSION}'::text $$"""

DROP_FUNCTIONS = [
    "DROP FUNCTION IF EXISTS crm.record_channel_purchase(uuid, integer, text, text, text)",
]


class Migration(migrations.Migration):
    dependencies = [("crm", "0007_channel_provenance_and_test_review")]

    operations = [
        migrations.RunSQL(
            sql=[RECORD_CHANNEL_PURCHASE, CONTRACT, M2.REVOKE_PUBLIC],
            reverse_sql=[*DROP_FUNCTIONS, M7.CONTRACT, M2.REVOKE_PUBLIC],
        ),
    ]
