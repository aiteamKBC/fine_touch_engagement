# ruff: noqa: S608  -- SQL is built only from module constants (search_path, signatures), never input.
"""Guest-checkout customer resolution and the commercial lifecycle (B036 / T023, contract 2.0.0).

Creates or replaces, in schema `crm` only:
- `crm.resolve_customer_by_phone`: atomic "find the customer who owns this phone number, or
  create one" for guest checkout (website) and deliberate lead capture (Engagement Center).
  Serialised per normalised number (transaction-scoped advisory lock); the partial UNIQUE index
  `crm_contact_phone_unique` (crm.0003) is the final arbiter. Never changes an existing
  customer's name, addresses or contact verification.
- `crm.advance_lifecycle_stage` (Engagement Center only): forward-only staff qualification;
  purchase stages are refused until the order-system integration is approved.
- lifecycle triggers: a guard (no downgrade, purchase stages need order evidence, maintained
  `lifecycle_changed_at`) and the append-only history in `crm.lifecycle_transition`.
- replaced: `crm._add_contact` (a phone number already owned by another customer is refused with
  CRM06 instead of being shared), `crm.get_customer` (adds the lifecycle; Engagement Center
  only) and `crm.contract_version` (2.0.0).

Privileges: EXECUTE is revoked from PUBLIC on every function in `crm` again (new functions get
the PostgreSQL default). Nothing is granted to any role.

Additive: no table, row or object outside schema `crm` is touched. The reverse drops what this
migration created and restores the crm.0002 definitions of the replaced functions.
"""

import importlib

from django.db import migrations

M2 = importlib.import_module("apps.crm.migrations.0002_integrity_and_operations")

CONTRACT_VERSION = "2.0.0"
_PATH = "SET search_path = pg_catalog, pg_temp"
_DEFINER = f"SECURITY DEFINER {_PATH}"
_TAIL = "p_actor_reference text DEFAULT '', p_request_id text DEFAULT ''"
_STAGES = "ARRAY['lead', 'prospect', 'customer', 'repeat_customer']"

# --- New helpers (SECURITY INVOKER, not granted) ------------------------------------------------
HELPERS = [
    # Serialises all work on one normalised phone number (transaction-scoped: safe with
    # transaction pooling). Lock order everywhere: customer row first, then the number.
    rf"""
CREATE FUNCTION crm._lock_phone(p_phone text)
RETURNS void LANGUAGE sql {_PATH} AS $$
  SELECT pg_advisory_xact_lock(hashtextextended('crm.phone:' || p_phone, 0))
$$""",
    # Follows a reviewed merge to the surviving customer (bounded; merges are never automatic).
    rf"""
CREATE FUNCTION crm._surviving_customer(p_customer_id uuid)
RETURNS uuid LANGUAGE plpgsql {_PATH} AS $$
DECLARE
  v uuid := p_customer_id;
  v_next uuid;
  i integer := 0;
BEGIN
  LOOP
    SELECT c.merged_into_id INTO v_next FROM crm.customer c WHERE c.id = v;
    EXIT WHEN v_next IS NULL OR i >= 10;
    v := v_next;
    i := i + 1;
  END LOOP;
  RETURN v;
END
$$""",
    rf"""
CREATE FUNCTION crm._stage_rank(p_stage text)
RETURNS integer LANGUAGE sql IMMUTABLE {_PATH} AS $$
  SELECT array_position({_STAGES}, p_stage)
$$""",
]

# --- Replaced helper: phone numbers are no longer shared ----------------------------------------
# Same signature and behaviour as crm.0002, plus: a phone number is locked and checked across all
# customers before it is added; a number owned by another customer is refused (CRM06). The owner's
# ID is disclosed only to the Engagement Center, never to the e-commerce caller.
ADD_CONTACT = rf"""
CREATE OR REPLACE FUNCTION crm._add_contact(p_customer_id uuid, p_kind text, p_value text, p_label text,
  p_make_primary boolean, p_method text, p_source text)
RETURNS uuid LANGUAGE plpgsql {_PATH} AS $$
DECLARE
  v_id uuid;
  v_method text;
  v_has_primary boolean;
  v_owner uuid;
BEGIN
  IF p_kind = 'phone' THEN
    PERFORM crm._lock_phone(p_value);
    SELECT c.customer_id INTO v_owner FROM crm.contact_point c
     WHERE c.kind = 'phone' AND c.value = p_value AND c.status = 'active';
    IF v_owner IS NOT NULL AND v_owner <> p_customer_id THEN
      PERFORM crm._fail('CRM06', 'phone_belongs_to_another_customer', 'phone',
                        CASE WHEN p_source = 'ecommerce' THEN '' ELSE v_owner::text END);
    END IF;
  END IF;
  SELECT c.id, c.verification_method INTO v_id, v_method FROM crm.contact_point c
   WHERE c.customer_id = p_customer_id AND c.kind = p_kind AND c.value = p_value AND c.status = 'active'
   FOR UPDATE;
  IF v_id IS NULL THEN
    SELECT EXISTS (SELECT 1 FROM crm.contact_point c WHERE c.customer_id = p_customer_id
                     AND c.kind = p_kind AND c.status = 'active' AND c.is_primary) INTO v_has_primary;
    IF p_make_primary AND v_has_primary THEN
      UPDATE crm.contact_point c SET is_primary = false
       WHERE c.customer_id = p_customer_id AND c.kind = p_kind AND c.status = 'active' AND c.is_primary;
    END IF;
    INSERT INTO crm.contact_point (customer_id, kind, value, label, is_primary, verified_at,
                                   verification_method, source_system)
    VALUES (p_customer_id, p_kind, p_value, p_label, p_make_primary OR NOT v_has_primary,
            CASE WHEN p_method <> '' THEN now() END, p_method, p_source)
    RETURNING id INTO v_id;
    RETURN v_id;
  END IF;
  -- Already listed: a repeated request is a no-op, except that it may add stronger evidence of
  -- verification, a label or the primary flag.
  IF p_method <> '' AND (v_method = '' OR (v_method = 'agent_confirmed' AND p_method <> 'agent_confirmed')) THEN
    UPDATE crm.contact_point c SET verified_at = now(), verification_method = p_method WHERE c.id = v_id;
  END IF;
  IF p_label <> '' THEN
    UPDATE crm.contact_point c SET label = p_label WHERE c.id = v_id;
  END IF;
  IF p_make_primary THEN
    UPDATE crm.contact_point c SET is_primary = false
     WHERE c.customer_id = p_customer_id AND c.kind = p_kind AND c.status = 'active' AND c.is_primary AND c.id <> v_id;
    UPDATE crm.contact_point c SET is_primary = true WHERE c.id = v_id;
  END IF;
  RETURN v_id;
END
$$"""

# --- Lifecycle triggers -------------------------------------------------------------------------
TRIGGER_FUNCTIONS = [
    # BEFORE INSERT OR UPDATE on crm.customer: the stage only moves forward, purchase stages need
    # order-system evidence (transaction setting crm.lifecycle_evidence, set by no operation yet),
    # and lifecycle_changed_at follows the stage.
    rf"""
CREATE FUNCTION crm.tg_lifecycle_guard()
RETURNS trigger LANGUAGE plpgsql {_PATH} AS $$
DECLARE
  v_evidence text := coalesce(current_setting('crm.lifecycle_evidence', true), '');
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.lifecycle_stage IN ('customer', 'repeat_customer') AND v_evidence = '' THEN
      PERFORM crm._fail('CRM07', 'order_confirmation_required', 'lifecycle_stage');
    END IF;
    NEW.lifecycle_changed_at := now();
    RETURN NEW;
  END IF;
  IF NEW.lifecycle_stage IS DISTINCT FROM OLD.lifecycle_stage THEN
    IF crm._stage_rank(NEW.lifecycle_stage) < crm._stage_rank(OLD.lifecycle_stage) THEN
      PERFORM crm._fail('CRM05', 'lifecycle_downgrade_not_allowed', 'lifecycle_stage');
    END IF;
    IF NEW.lifecycle_stage IN ('customer', 'repeat_customer') AND v_evidence = '' THEN
      PERFORM crm._fail('CRM07', 'order_confirmation_required', 'lifecycle_stage');
    END IF;
    NEW.lifecycle_changed_at := now();
  ELSIF NEW.lifecycle_changed_at IS DISTINCT FROM OLD.lifecycle_changed_at THEN
    PERFORM crm._fail('CRM05', 'immutable_field', 'lifecycle_changed_at');
  END IF;
  RETURN NEW;
END
$$""",
    # AFTER INSERT OR UPDATE: one history row per stage change (values, reason, provenance).
    rf"""
CREATE FUNCTION crm.tg_lifecycle_history()
RETURNS trigger LANGUAGE plpgsql {_PATH} AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND NEW.lifecycle_stage IS NOT DISTINCT FROM OLD.lifecycle_stage THEN
    RETURN NULL;
  END IF;
  INSERT INTO crm.lifecycle_transition (customer_id, from_stage, to_stage, reason, evidence_reference,
                                        source_system, db_role, actor_reference, request_id)
  VALUES (NEW.id,
          CASE WHEN TG_OP = 'INSERT' THEN '' ELSE OLD.lifecycle_stage END,
          NEW.lifecycle_stage,
          CASE WHEN TG_OP = 'INSERT' THEN 'created'
               ELSE coalesce(nullif(current_setting('crm.lifecycle_reason', true), ''), 'unspecified') END,
          coalesce(current_setting('crm.lifecycle_evidence', true), ''),
          coalesce(current_setting('crm.source_system', true), ''), session_user,
          coalesce(current_setting('crm.actor_reference', true), ''),
          coalesce(current_setting('crm.request_id', true), ''));
  RETURN NULL;
END
$$""",
]

TRIGGERS = [
    "CREATE TRIGGER customer_lifecycle_guard BEFORE INSERT OR UPDATE ON crm.customer "
    "FOR EACH ROW EXECUTE FUNCTION crm.tg_lifecycle_guard()",
    "CREATE TRIGGER customer_lifecycle_history AFTER INSERT OR UPDATE OF lifecycle_stage ON crm.customer "
    "FOR EACH ROW EXECUTE FUNCTION crm.tg_lifecycle_history()",
    "CREATE TRIGGER lifecycle_transition_append_only BEFORE UPDATE OR DELETE ON crm.lifecycle_transition "
    "FOR EACH ROW EXECUTE FUNCTION crm.tg_forbid('lifecycle_history_is_append_only')",
]
DROP_TRIGGERS = [
    "DROP TRIGGER IF EXISTS lifecycle_transition_append_only ON crm.lifecycle_transition",
    "DROP TRIGGER IF EXISTS customer_lifecycle_history ON crm.customer",
    "DROP TRIGGER IF EXISTS customer_lifecycle_guard ON crm.customer",
]

# --- Controlled operations (SECURITY DEFINER) ---------------------------------------------------
OPERATIONS = [
    # Guest checkout and deliberate lead capture: the customer who owns this phone number, or a
    # new one. Returns only the Customer ID and whether it was created: no profile data. An
    # existing customer is never changed (unverified checkout data does not overwrite names,
    # addresses or verification). The number is stored unverified: possession is not proven.
    # p_full_name is required only when a customer has to be created.
    # Idempotency key (optional): a retry returns the original answer, including `created`.
    rf"""
CREATE FUNCTION crm.resolve_customer_by_phone(
  p_phone text,
  p_full_name text DEFAULT '',
  p_preferred_language text DEFAULT '',
  p_idempotency_key text DEFAULT NULL,
  p_source_reference text DEFAULT '',
  {_TAIL})
RETURNS TABLE (customer_id uuid, created boolean)
LANGUAGE plpgsql {_DEFINER} AS $$
#variable_conflict use_column
DECLARE
  v_source text := crm._resolve_source('');
  v_phone text := crm.normalize_phone(p_phone);
  v_full text := crm._clean_text(p_full_name, 200, 'full_name');
  v_lang text := crm._check_choice(coalesce(p_preferred_language, ''), ARRAY['', 'ar', 'en'], 'preferred_language');
  v_ref text := crm._clean_text(p_source_reference, 200, 'source_reference');
  v_claim record;
  v_customer uuid;
BEGIN
  PERFORM crm._set_context('resolve_customer_by_phone', v_source, p_actor_reference, p_request_id);
  IF p_idempotency_key IS NOT NULL THEN
    SELECT * INTO v_claim FROM crm._claim_key(v_source, p_idempotency_key, 'resolve_customer_by_phone',
      crm._request_hash(jsonb_build_object('phone', v_phone, 'full_name', v_full,
                                           'preferred_language', v_lang, 'source_reference', v_ref)));
    IF NOT v_claim.o_is_new THEN
      RETURN QUERY SELECT crm._surviving_customer(v_claim.o_customer_id), v_claim.o_result_id IS NOT NULL;
      RETURN;
    END IF;
  END IF;

  -- One transaction at a time per number; the loser of a race sees the winner's customer.
  PERFORM crm._lock_phone(v_phone);
  SELECT c.customer_id INTO v_customer FROM crm.contact_point c
   WHERE c.kind = 'phone' AND c.value = v_phone AND c.status = 'active';
  IF v_customer IS NOT NULL THEN
    v_customer := crm._surviving_customer(v_customer);
    IF p_idempotency_key IS NOT NULL THEN
      PERFORM crm._complete_key(v_claim.o_record_id, v_customer, NULL);  -- NULL result: reused
    END IF;
    RETURN QUERY SELECT v_customer, false;
    RETURN;
  END IF;

  IF v_full = '' THEN
    PERFORM crm._fail('CRM01', 'required', 'full_name', 'Needed to create a new customer.');
  END IF;
  INSERT INTO crm.customer (customer_type, full_name, preferred_language, source_system, source_reference)
  VALUES ('individual', v_full, v_lang, v_source, v_ref)
  RETURNING id INTO v_customer;
  PERFORM crm._add_contact(v_customer, 'phone', v_phone, '', true, '', v_source);
  IF p_idempotency_key IS NOT NULL THEN
    PERFORM crm._complete_key(v_claim.o_record_id, v_customer, v_customer);  -- result: created
  END IF;
  RETURN QUERY SELECT v_customer, true;
END
$$""",
    # Engagement Center only. Forward-only staff qualification (today: lead → prospect). A request
    # for the current or an earlier stage is a no-op that returns the current stage, so an
    # existing customer is never downgraded. Purchase stages are refused (order evidence needed).
    rf"""
CREATE FUNCTION crm.advance_lifecycle_stage(p_customer_id uuid, p_to_stage text, p_reason text, {_TAIL})
RETURNS text LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  r crm.customer;
  v_reason text;
BEGIN
  PERFORM crm._require_engagement_center();
  PERFORM crm._check_choice(p_to_stage, {_STAGES}, 'to_stage');
  IF p_to_stage IN ('customer', 'repeat_customer') THEN
    PERFORM crm._fail('CRM07', 'order_confirmation_required', 'to_stage',
                      'Purchase stages are set only from confirmed orders of the order system.');
  END IF;
  v_reason := crm._check_code(p_reason, 'reason');
  PERFORM crm._set_context('advance_lifecycle_stage', 'engagement_center', p_actor_reference, p_request_id);
  PERFORM set_config('crm.lifecycle_reason', v_reason, true);
  r := crm._lock_customer(p_customer_id);
  IF crm._stage_rank(p_to_stage) <= crm._stage_rank(r.lifecycle_stage) THEN
    RETURN r.lifecycle_stage;
  END IF;
  UPDATE crm.customer c SET lifecycle_stage = p_to_stage WHERE c.id = r.id;
  RETURN p_to_stage;
END
$$""",
]

# Replaced read: the full profile is Engagement Center only (private CRM information is never
# exposed to the website, B036 §11), and it now includes the commercial lifecycle.
GET_CUSTOMER = rf"""
CREATE OR REPLACE FUNCTION crm.get_customer(p_customer_id uuid)
RETURNS jsonb LANGUAGE plpgsql STABLE {_DEFINER} AS $$
DECLARE
  r crm.customer;
BEGIN
  PERFORM crm._require_engagement_center();
  SELECT * INTO r FROM crm.customer c WHERE c.id = p_customer_id;
  IF NOT FOUND THEN
    PERFORM crm._fail('CRM03', 'customer_not_found', 'customer_id');
  END IF;
  RETURN jsonb_build_object(
    'id', r.id,
    'customer_type', r.customer_type,
    'display_name', CASE WHEN r.customer_type = 'business' THEN r.organization_name ELSE r.full_name END,
    'full_name', r.full_name,
    'organization_name', r.organization_name,
    'preferred_language', r.preferred_language,
    'status', r.status,
    'merged_into_id', r.merged_into_id,
    'lifecycle_stage', r.lifecycle_stage,
    'lifecycle_changed_at', r.lifecycle_changed_at,
    'version', r.version,
    'source_system', r.source_system,
    'created_at', r.created_at,
    'updated_at', r.updated_at,
    'contact_points', coalesce((
      SELECT jsonb_agg(jsonb_build_object(
               'id', c.id, 'kind', c.kind, 'value', c.value, 'label', c.label,
               'is_primary', c.is_primary, 'verified', c.verified_at IS NOT NULL,
               'verification_method', c.verification_method, 'verified_at', c.verified_at)
             ORDER BY c.kind, c.is_primary DESC, c.id)
        FROM crm.contact_point c WHERE c.customer_id = r.id AND c.status = 'active'), '[]'::jsonb),
    'addresses', coalesce((
      SELECT jsonb_agg(to_jsonb(a) - ARRAY['customer_id', 'status', 'removed_at'] ORDER BY a.is_default DESC, a.id)
        FROM crm.address a WHERE a.customer_id = r.id AND a.status = 'active'), '[]'::jsonb),
    'external_references', coalesce((
      SELECT jsonb_agg(jsonb_build_object(
               'id', e.id, 'system', e.system, 'reference_type', e.reference_type,
               'external_id', e.external_id, 'linked_at', e.linked_at)
             ORDER BY e.system, e.id)
        FROM crm.external_reference e WHERE e.customer_id = r.id AND e.status = 'active'), '[]'::jsonb)
  );
END
$$"""

CONTRACT = rf"""
CREATE OR REPLACE FUNCTION crm.contract_version()
RETURNS text LANGUAGE sql IMMUTABLE {_PATH} AS $$ SELECT '{CONTRACT_VERSION}'::text $$"""

NEW_FUNCTIONS = HELPERS + TRIGGER_FUNCTIONS + OPERATIONS
REPLACED_FUNCTIONS = [ADD_CONTACT, GET_CUSTOMER, CONTRACT]
ALL_FUNCTIONS = NEW_FUNCTIONS + REPLACED_FUNCTIONS

# Reverse: drop what this migration created, then restore the crm.0002 definitions.
DROP_NEW_FUNCTIONS = [
    "DROP FUNCTION IF EXISTS crm.advance_lifecycle_stage(uuid, text, text, text, text)",
    "DROP FUNCTION IF EXISTS crm.resolve_customer_by_phone(text, text, text, text, text, text, text)",
    "DROP FUNCTION IF EXISTS crm.tg_lifecycle_history()",
    "DROP FUNCTION IF EXISTS crm.tg_lifecycle_guard()",
    "DROP FUNCTION IF EXISTS crm._stage_rank(text)",
    "DROP FUNCTION IF EXISTS crm._surviving_customer(uuid)",
    "DROP FUNCTION IF EXISTS crm._lock_phone(text)",
]


def _original(marker: str) -> str:
    sql = next(s for s in M2.ALL_FUNCTIONS if marker in s)
    return sql.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)


RESTORE_FUNCTIONS = [
    _original("CREATE FUNCTION crm._add_contact("),
    _original("CREATE FUNCTION crm.get_customer("),
    _original("CREATE FUNCTION crm.contract_version("),
]


class Migration(migrations.Migration):
    dependencies = [("crm", "0003_identity_and_lifecycle")]

    operations = [
        migrations.RunSQL(
            sql=[*ALL_FUNCTIONS, *TRIGGERS, M2.REVOKE_PUBLIC],
            reverse_sql=[*DROP_TRIGGERS, *DROP_NEW_FUNCTIONS, *RESTORE_FUNCTIONS, M2.REVOKE_PUBLIC],
        ),
    ]
