# ruff: noqa: S608  -- SQL is built only from module constants (search_path, signatures), never input.
"""Historical-import operations of the shared CRM (B037 / T024, contract 2.1.0).

Creates, in schema `crm` only (Engagement Center only; never granted to the website):
- `crm.resolve_historical_customer`: the B036 phone-based resolution for digitised historical
  records. Same rules as `resolve_customer_by_phone` (per-number advisory lock, existing customer
  returned unchanged, no profile overwrite, number stored unverified), but the provenance is
  `historical_import` and a business customer may be created from a business name.
- `crm.record_historical_purchase`: moves a customer forward to `customer` (one confirmed paid
  historical sale) or `repeat_customer` (two or more), with an evidence reference to the
  historical sales records. It is the only operation that sets `crm.lifecycle_evidence`, which
  the lifecycle guard (crm.0004) requires for purchase stages. Forward only: never a downgrade.
- `crm.contract_version()` → 2.1.0 (additive: the website contract is unchanged).

Privileges: EXECUTE revoked from PUBLIC on every `crm` function again; nothing is granted.
Additive: the reverse drops the two functions and restores contract 2.0.0.
"""

import importlib

from django.db import migrations

M2 = importlib.import_module("apps.crm.migrations.0002_integrity_and_operations")
M4 = importlib.import_module("apps.crm.migrations.0004_guest_checkout_and_lifecycle_operations")

CONTRACT_VERSION = "2.1.0"
_PATH = "SET search_path = pg_catalog, pg_temp"
_DEFINER = f"SECURITY DEFINER {_PATH}"
_TAIL = "p_actor_reference text DEFAULT '', p_request_id text DEFAULT ''"

OPERATIONS = [
    rf"""
CREATE FUNCTION crm.resolve_historical_customer(
  p_phone text,
  p_full_name text,
  p_customer_type text DEFAULT 'individual',
  p_source_reference text DEFAULT '',
  {_TAIL})
RETURNS TABLE (customer_id uuid, created boolean)
LANGUAGE plpgsql {_DEFINER} AS $$
#variable_conflict use_column
DECLARE
  v_phone text;
  v_name text;
  v_type text;
  v_ref text;
  v_customer uuid;
BEGIN
  PERFORM crm._require_engagement_center();
  v_phone := crm.normalize_phone(p_phone);
  v_name := crm._clean_text(p_full_name, 200, 'full_name');
  v_type := crm._check_choice(coalesce(nullif(p_customer_type, ''), 'individual'), ARRAY['individual', 'business'], 'customer_type');
  v_ref := crm._clean_text(p_source_reference, 200, 'source_reference');
  PERFORM crm._set_context('resolve_historical_customer', 'historical_import', p_actor_reference, p_request_id);

  -- One transaction at a time per number; the owner of the number is returned unchanged.
  PERFORM crm._lock_phone(v_phone);
  SELECT c.customer_id INTO v_customer FROM crm.contact_point c
   WHERE c.kind = 'phone' AND c.value = v_phone AND c.status = 'active';
  IF v_customer IS NOT NULL THEN
    RETURN QUERY SELECT crm._surviving_customer(v_customer), false;
    RETURN;
  END IF;

  IF v_name = '' THEN
    PERFORM crm._fail('CRM01', 'required', 'full_name', 'Needed to create a new customer.');
  END IF;
  INSERT INTO crm.customer (customer_type, full_name, organization_name, preferred_language,
                            source_system, source_reference)
  VALUES (v_type,
          CASE WHEN v_type = 'individual' THEN v_name ELSE '' END,
          CASE WHEN v_type = 'business' THEN v_name ELSE '' END,
          '', 'historical_import', v_ref)
  RETURNING id INTO v_customer;
  PERFORM crm._add_contact(v_customer, 'phone', v_phone, '', true, '', 'historical_import');
  RETURN QUERY SELECT v_customer, true;
END
$$""",
    rf"""
CREATE FUNCTION crm.record_historical_purchase(p_customer_id uuid, p_paid_purchases integer,
  p_evidence_reference text, {_TAIL})
RETURNS text LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  r crm.customer;
  v_target text;
  v_ref text;
BEGIN
  PERFORM crm._require_engagement_center();
  IF p_paid_purchases IS NULL OR p_paid_purchases < 1 THEN
    PERFORM crm._fail('CRM01', 'invalid_value', 'paid_purchases', 'At least one confirmed paid purchase.');
  END IF;
  v_ref := crm._clean_text(p_evidence_reference, 200, 'evidence_reference');
  IF v_ref !~ '^sales_history:' THEN
    PERFORM crm._fail('CRM01', 'invalid_value', 'evidence_reference', 'Must reference historical sales records.');
  END IF;
  v_target := CASE WHEN p_paid_purchases >= 2 THEN 'repeat_customer' ELSE 'customer' END;
  PERFORM crm._set_context('record_historical_purchase', 'historical_import', p_actor_reference, p_request_id);
  SELECT * INTO r FROM crm.customer c WHERE c.id = p_customer_id FOR UPDATE;
  IF NOT FOUND THEN
    PERFORM crm._fail('CRM03', 'customer_not_found', 'customer_id');
  END IF;
  IF r.status = 'merged' THEN
    PERFORM crm._fail('CRM05', 'customer_merged', 'customer_id', r.merged_into_id::text);
  END IF;
  IF crm._stage_rank(v_target) <= crm._stage_rank(r.lifecycle_stage) THEN
    RETURN r.lifecycle_stage;  -- never a downgrade; repeated imports are no-ops
  END IF;
  PERFORM set_config('crm.lifecycle_reason', 'historical_purchase', true);
  PERFORM set_config('crm.lifecycle_evidence', v_ref, true);
  UPDATE crm.customer c SET lifecycle_stage = v_target WHERE c.id = r.id;
  -- The evidence applies to this change only, not to later statements of the transaction.
  PERFORM set_config('crm.lifecycle_evidence', '', true);
  RETURN v_target;
END
$$""",
]

CONTRACT = rf"""
CREATE OR REPLACE FUNCTION crm.contract_version()
RETURNS text LANGUAGE sql IMMUTABLE {_PATH} AS $$ SELECT '{CONTRACT_VERSION}'::text $$"""

DROP_FUNCTIONS = [
    "DROP FUNCTION IF EXISTS crm.record_historical_purchase(uuid, integer, text, text, text)",
    "DROP FUNCTION IF EXISTS crm.resolve_historical_customer(text, text, text, text, text, text)",
]


class Migration(migrations.Migration):
    dependencies = [("crm", "0004_guest_checkout_and_lifecycle_operations")]

    operations = [
        migrations.RunSQL(
            sql=[*OPERATIONS, CONTRACT, M2.REVOKE_PUBLIC],
            reverse_sql=[*DROP_FUNCTIONS, M4.CONTRACT, M2.REVOKE_PUBLIC],
        ),
    ]
