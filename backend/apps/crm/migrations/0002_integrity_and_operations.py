# ruff: noqa: S608  -- SQL is built only from module constants (search_path, signatures), never input.
"""Shared CRM integrity mechanisms and the controlled SQL operations (B035 / T022, contract 1.0.0).

Creates, in schema `crm` only:
- normalisation functions (`crm.normalize_phone`, `crm.normalize_email`), identical for both
  applications;
- triggers: `updated_at`/`version` maintenance, immutable provenance fields, the append-only
  audit trail (`crm.customer_event`) and a guard against hard deletes;
- the controlled operations both applications use to read and change customers (registration
  with idempotency, profile updates with optimistic concurrency, contact points, addresses and
  external identity links). They are SECURITY DEFINER with a pinned `search_path`
  (`pg_catalog, pg_temp`), reference every object schema-qualified, and validate the caller.

Privileges: EXECUTE is revoked from PUBLIC on every function in `crm`. This migration grants
nothing to any role; the e-commerce role and its grants are a separate, owner-approved step
(Engineering/integration/shared-crm/proposed-ecommerce-role.sql).

Additive only: no existing table, row, role or privilege outside schema `crm` is touched. The
reverse drops these functions and their triggers (no data is stored in functions).
"""

from django.db import migrations

CONTRACT_VERSION = "1.0.0"
_PATH = "SET search_path = pg_catalog, pg_temp"

# --- Helpers (not granted to any external role; SECURITY INVOKER) ------------------------------
HELPERS = [
    rf"""
CREATE FUNCTION crm._fail(p_sqlstate text, p_code text, p_field text DEFAULT '', p_detail text DEFAULT '')
RETURNS void LANGUAGE plpgsql {_PATH} AS $$
BEGIN
  RAISE EXCEPTION USING MESSAGE = p_code, ERRCODE = p_sqlstate,
    HINT = coalesce(p_field, ''), DETAIL = coalesce(p_detail, '');
END
$$""",
    rf"""
CREATE FUNCTION crm._clean_text(p_value text, p_max integer, p_field text)
RETURNS text LANGUAGE plpgsql IMMUTABLE {_PATH} AS $$
DECLARE
  v text := regexp_replace(coalesce(p_value, ''), '^[[:space:]]+|[[:space:]]+$', '', 'g');
BEGIN
  IF char_length(v) > p_max THEN
    PERFORM crm._fail('CRM01', 'too_long', p_field, format('At most %s characters.', p_max));
  END IF;
  RETURN v;
END
$$""",
    rf"""
CREATE FUNCTION crm._check_choice(p_value text, p_allowed text[], p_field text)
RETURNS text LANGUAGE plpgsql IMMUTABLE {_PATH} AS $$
BEGIN
  IF p_value IS NULL OR NOT (p_value = ANY (p_allowed)) THEN
    PERFORM crm._fail('CRM01', 'invalid_choice', p_field, array_to_string(p_allowed, ', '));
  END IF;
  RETURN p_value;
END
$$""",
    rf"""
CREATE FUNCTION crm._check_code(p_value text, p_field text)
RETURNS text LANGUAGE plpgsql IMMUTABLE {_PATH} AS $$
BEGIN
  IF p_value IS NULL OR p_value !~ '^[a-z][a-z0-9_]{{1,29}}$' THEN
    PERFORM crm._fail('CRM01', 'invalid_code', p_field, 'Lower-case code: a letter, then letters, digits or _ (2-30 characters).');
  END IF;
  RETURN p_value;
END
$$""",
    rf"""
CREATE FUNCTION crm._request_hash(p_request jsonb)
RETURNS text LANGUAGE sql IMMUTABLE {_PATH} AS $$
  SELECT encode(sha256(convert_to(p_request::text, 'UTF8')), 'hex')
$$""",
    # Who is calling: the schema owner's role (the Engagement Center) or a member of the
    # e-commerce group role `crm_ecommerce` (created only after owner approval). Anyone else is
    # refused. session_user is the login role and cannot be changed by the caller.
    rf"""
CREATE FUNCTION crm._caller_system()
RETURNS text LANGUAGE plpgsql STABLE {_PATH} AS $$
DECLARE
  v_owner oid;
BEGIN
  SELECT n.nspowner INTO v_owner FROM pg_catalog.pg_namespace n WHERE n.nspname = 'crm';
  IF pg_catalog.pg_has_role(session_user, v_owner, 'USAGE') THEN
    RETURN 'engagement_center';
  END IF;
  IF EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname = 'crm_ecommerce') THEN
    IF pg_catalog.pg_has_role(session_user, 'crm_ecommerce', 'USAGE') THEN
      RETURN 'ecommerce';
    END IF;
  END IF;
  PERFORM crm._fail('CRM07', 'caller_not_permitted');
  RETURN NULL;
END
$$""",
    # The provenance recorded for a write. The e-commerce role is always "ecommerce"; the
    # Engagement Center may record its own work or a historical import.
    rf"""
CREATE FUNCTION crm._resolve_source(p_requested text)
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
$$""",
    rf"""
CREATE FUNCTION crm._require_engagement_center()
RETURNS void LANGUAGE plpgsql STABLE {_PATH} AS $$
BEGIN
  IF crm._caller_system() <> 'engagement_center' THEN
    PERFORM crm._fail('CRM07', 'operation_not_permitted');
  END IF;
END
$$""",
    # Transaction-local context read by the audit trigger (safe with transaction pooling).
    rf"""
CREATE FUNCTION crm._set_context(p_operation text, p_source text, p_actor text, p_request text)
RETURNS void LANGUAGE plpgsql {_PATH} AS $$
BEGIN
  PERFORM set_config('crm.operation', p_operation, true);
  PERFORM set_config('crm.source_system', p_source, true);
  PERFORM set_config('crm.actor_reference', crm._clean_text(p_actor, 200, 'actor_reference'), true);
  PERFORM set_config('crm.request_id', crm._clean_text(p_request, 100, 'request_id'), true);
END
$$""",
    rf"""
CREATE FUNCTION crm._check_method(p_method text, p_source text)
RETURNS text LANGUAGE plpgsql IMMUTABLE {_PATH} AS $$
DECLARE
  v text := coalesce(p_method, '');
BEGIN
  PERFORM crm._check_choice(v, ARRAY['', 'otp_sms', 'otp_whatsapp', 'email_link', 'agent_confirmed'], 'verification_method');
  IF v = 'agent_confirmed' AND p_source = 'ecommerce' THEN
    PERFORM crm._fail('CRM07', 'method_not_permitted', 'verification_method');
  END IF;
  RETURN v;
END
$$""",
    # Claims an idempotency key. Concurrent requests with the same key wait on the unique index;
    # the loser then sees the winner's committed record.
    rf"""
CREATE FUNCTION crm._claim_key(p_source text, p_key text, p_operation text, p_hash text,
  OUT o_record_id uuid, OUT o_is_new boolean, OUT o_customer_id uuid, OUT o_result_id uuid)
LANGUAGE plpgsql {_PATH} AS $$
DECLARE
  r crm.idempotency_record;
BEGIN
  IF p_key IS NULL OR p_key !~ '^[A-Za-z0-9._:-]{{8,100}}$' THEN
    PERFORM crm._fail('CRM01', 'invalid_idempotency_key', 'idempotency_key', '8-100 characters: letters, digits, . _ : -');
  END IF;
  INSERT INTO crm.idempotency_record AS i (source_system, idempotency_key, operation, request_hash)
  VALUES (p_source, p_key, p_operation, p_hash)
  ON CONFLICT (source_system, idempotency_key) DO NOTHING
  RETURNING i.id INTO o_record_id;
  IF o_record_id IS NOT NULL THEN
    o_is_new := true;
    RETURN;
  END IF;
  SELECT * INTO r FROM crm.idempotency_record i
   WHERE i.source_system = p_source AND i.idempotency_key = p_key;
  IF r.operation <> p_operation OR r.request_hash <> p_hash THEN
    PERFORM crm._fail('CRM02', 'idempotency_conflict', 'idempotency_key', 'This key was already used for a different request.');
  END IF;
  o_record_id := r.id;
  o_is_new := false;
  o_customer_id := r.customer_id;
  o_result_id := r.result_id;
END
$$""",
    rf"""
CREATE FUNCTION crm._complete_key(p_record_id uuid, p_customer_id uuid, p_result_id uuid)
RETURNS void LANGUAGE sql {_PATH} AS $$
  UPDATE crm.idempotency_record SET customer_id = p_customer_id, result_id = p_result_id
   WHERE id = p_record_id
$$""",
    # Locks an active customer (parent before children: database.md §18).
    rf"""
CREATE FUNCTION crm._lock_customer(p_customer_id uuid)
RETURNS crm.customer LANGUAGE plpgsql {_PATH} AS $$
DECLARE
  r crm.customer;
BEGIN
  IF p_customer_id IS NULL THEN
    PERFORM crm._fail('CRM01', 'required', 'customer_id');
  END IF;
  SELECT * INTO r FROM crm.customer c WHERE c.id = p_customer_id FOR UPDATE;
  IF NOT FOUND THEN
    PERFORM crm._fail('CRM03', 'customer_not_found', 'customer_id');
  END IF;
  IF r.status = 'merged' THEN
    PERFORM crm._fail('CRM05', 'customer_merged', 'customer_id', r.merged_into_id::text);
  END IF;
  IF r.status <> 'active' THEN
    PERFORM crm._fail('CRM05', 'customer_not_active', 'customer_id');
  END IF;
  RETURN r;
END
$$""",
    rf"""
CREATE FUNCTION crm._validate_profile(p_type text, p_full_name text, p_organization_name text, p_language text)
RETURNS void LANGUAGE plpgsql IMMUTABLE {_PATH} AS $$
BEGIN
  PERFORM crm._check_choice(p_type, ARRAY['individual', 'business'], 'customer_type');
  PERFORM crm._check_choice(p_language, ARRAY['', 'ar', 'en'], 'preferred_language');
  IF p_type = 'individual' AND p_full_name = '' THEN
    PERFORM crm._fail('CRM01', 'required', 'full_name');
  END IF;
  IF p_type = 'business' AND p_organization_name = '' THEN
    PERFORM crm._fail('CRM01', 'required', 'organization_name');
  END IF;
END
$$""",
    # Adds (or confirms) a normalised contact point; the customer row must already be locked.
    # The first active contact of a kind becomes primary. Never moves a contact between customers.
    rf"""
CREATE FUNCTION crm._add_contact(p_customer_id uuid, p_kind text, p_value text, p_label text,
  p_make_primary boolean, p_method text, p_source text)
RETURNS uuid LANGUAGE plpgsql {_PATH} AS $$
DECLARE
  v_id uuid;
  v_method text;
  v_has_primary boolean;
BEGIN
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
$$""",
    # Loads a child row for update after locking its customer (parent first).
    rf"""
CREATE FUNCTION crm._lock_contact(p_contact_point_id uuid)
RETURNS crm.contact_point LANGUAGE plpgsql {_PATH} AS $$
DECLARE
  v_customer uuid;
  r crm.contact_point;
BEGIN
  SELECT c.customer_id INTO v_customer FROM crm.contact_point c WHERE c.id = p_contact_point_id;
  IF NOT FOUND THEN
    PERFORM crm._fail('CRM03', 'contact_point_not_found', 'contact_point_id');
  END IF;
  PERFORM crm._lock_customer(v_customer);
  SELECT * INTO r FROM crm.contact_point c WHERE c.id = p_contact_point_id FOR UPDATE;
  RETURN r;
END
$$""",
    rf"""
CREATE FUNCTION crm._lock_address(p_address_id uuid)
RETURNS crm.address LANGUAGE plpgsql {_PATH} AS $$
DECLARE
  v_customer uuid;
  r crm.address;
BEGIN
  SELECT a.customer_id INTO v_customer FROM crm.address a WHERE a.id = p_address_id;
  IF NOT FOUND THEN
    PERFORM crm._fail('CRM03', 'address_not_found', 'address_id');
  END IF;
  PERFORM crm._lock_customer(v_customer);
  SELECT * INTO r FROM crm.address a WHERE a.id = p_address_id FOR UPDATE;
  RETURN r;
END
$$""",
    # Merges validated address fields into a base object (all keys, normalised, trimmed).
    rf"""
CREATE FUNCTION crm._address_fields(p_base jsonb, p_changes jsonb)
RETURNS jsonb LANGUAGE plpgsql IMMUTABLE {_PATH} AS $$
DECLARE
  c_limits CONSTANT jsonb := '{{"label": 50, "recipient_name": 200, "recipient_phone": 32,
    "country_code": 2, "region": 100, "city": 100, "district": 100, "street_line1": 200,
    "street_line2": 200, "building": 50, "floor": 20, "apartment": 20, "postal_code": 20,
    "landmark": 200, "delivery_instructions": 500}}';
  v jsonb := p_base;
  k text;
  t text;
BEGIN
  IF p_changes IS NULL OR jsonb_typeof(p_changes) <> 'object' THEN
    PERFORM crm._fail('CRM01', 'invalid_payload', 'address');
  END IF;
  FOR k IN SELECT jsonb_object_keys(p_changes) LOOP
    IF NOT (c_limits ? k) THEN
      PERFORM crm._fail('CRM01', 'unknown_field', k);
    END IF;
    IF jsonb_typeof(p_changes -> k) NOT IN ('string', 'null') THEN
      PERFORM crm._fail('CRM01', 'invalid_value', k);
    END IF;
    t := crm._clean_text(p_changes ->> k, (c_limits ->> k)::integer, k);
    IF k = 'recipient_phone' AND t <> '' THEN
      t := crm.normalize_phone(t);
    ELSIF k = 'country_code' THEN
      t := upper(t);
    END IF;
    v := v || jsonb_build_object(k, t);
  END LOOP;
  IF (v ->> 'country_code') !~ '^[A-Z]{{2}}$' THEN
    PERFORM crm._fail('CRM01', 'invalid_country_code', 'country_code', 'ISO 3166-1 alpha-2, for example EG.');
  END IF;
  IF (v ->> 'city') = '' THEN
    PERFORM crm._fail('CRM01', 'required', 'city');
  END IF;
  IF (v ->> 'street_line1') = '' THEN
    PERFORM crm._fail('CRM01', 'required', 'street_line1');
  END IF;
  RETURN v;
END
$$""",
    rf"""
CREATE FUNCTION crm._set_default_address(p_customer_id uuid, p_address_id uuid)
RETURNS void LANGUAGE sql {_PATH} AS $$
  UPDATE crm.address SET is_default = false
   WHERE customer_id = p_customer_id AND status = 'active' AND is_default AND id <> p_address_id;
  UPDATE crm.address SET is_default = true WHERE id = p_address_id;
$$""",
    # Serialises work on one external identity across transactions (transaction-scoped lock,
    # safe with transaction pooling); the partial UNIQUE index stays the final arbiter.
    rf"""
CREATE FUNCTION crm._lock_external_identity(p_system text, p_type text, p_external_id text)
RETURNS void LANGUAGE sql {_PATH} AS $$
  SELECT pg_advisory_xact_lock(hashtextextended('crm.external_reference:' || p_system || ':' || p_type || ':' || p_external_id, 0))
$$""",
]

# --- Normalisation (granted to the e-commerce role so both sides normalise identically) --------
NORMALISATION = [
    rf"""
CREATE FUNCTION crm.normalize_phone(p_raw text)
RETURNS text LANGUAGE plpgsql IMMUTABLE {_PATH} AS $$
DECLARE
  v text := regexp_replace(
    translate(coalesce(p_raw, ''), '٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹', '01234567890123456789'),
    '[[:space:].()-]', '', 'g');
BEGIN
  IF left(v, 2) = '00' THEN
    v := '+' || substr(v, 3);
  END IF;
  IF v !~ '^\+[1-9][0-9]{{6,14}}$' THEN
    PERFORM crm._fail('CRM01', 'invalid_phone', 'phone', 'International format, for example +201000000000.');
  END IF;
  RETURN v;
END
$$""",
    rf"""
CREATE FUNCTION crm.normalize_email(p_raw text)
RETURNS text LANGUAGE plpgsql IMMUTABLE {_PATH} AS $$
DECLARE
  v text := lower(regexp_replace(coalesce(p_raw, ''), '^[[:space:]]+|[[:space:]]+$', '', 'g'));
BEGIN
  IF octet_length(v) <> char_length(v) OR char_length(v) > 254
     OR v !~ '^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$' THEN
    PERFORM crm._fail('CRM01', 'invalid_email', 'email');
  END IF;
  RETURN v;
END
$$""",
    rf"""
CREATE FUNCTION crm.contract_version()
RETURNS text LANGUAGE sql IMMUTABLE {_PATH} AS $$ SELECT '{CONTRACT_VERSION}'::text $$""",
]

# --- Trigger functions ------------------------------------------------------------------------
TRIGGER_FUNCTIONS = [
    # BEFORE UPDATE: provenance is immutable, children never move between customers, and
    # updated_at/version change only when something actually changed.
    rf"""
CREATE FUNCTION crm.tg_touch()
RETURNS trigger LANGUAGE plpgsql {_PATH} AS $$
BEGIN
  IF NEW.id IS DISTINCT FROM OLD.id OR NEW.created_at IS DISTINCT FROM OLD.created_at
     OR NEW.source_system IS DISTINCT FROM OLD.source_system
     OR (to_jsonb(NEW) ->> 'customer_id') IS DISTINCT FROM (to_jsonb(OLD) ->> 'customer_id') THEN
    PERFORM crm._fail('CRM05', 'immutable_field');
  END IF;
  IF NEW IS NOT DISTINCT FROM OLD THEN
    RETURN NEW;
  END IF;
  NEW.updated_at := now();
  IF TG_ARGV[0] = 'versioned' THEN
    NEW.version := OLD.version + 1;
  END IF;
  RETURN NEW;
END
$$""",
    # AFTER INSERT/UPDATE: one audit row naming the changed fields (never their values).
    rf"""
CREATE FUNCTION crm.tg_audit()
RETURNS trigger LANGUAGE plpgsql {_PATH} AS $$
DECLARE
  v_new jsonb := to_jsonb(NEW);
  v_old jsonb;
  v_fields jsonb := '[]'::jsonb;
BEGIN
  IF TG_OP = 'UPDATE' THEN
    v_old := to_jsonb(OLD);
    SELECT coalesce(jsonb_agg(k ORDER BY k), '[]'::jsonb) INTO v_fields
      FROM jsonb_object_keys(v_new) AS k
     WHERE k NOT IN ('updated_at', 'version') AND (v_new -> k) IS DISTINCT FROM (v_old -> k);
    IF v_fields = '[]'::jsonb THEN
      RETURN NULL;
    END IF;
  END IF;
  INSERT INTO crm.customer_event (customer_id, entity, entity_id, action, operation, changed_fields,
                                  source_system, db_role, actor_reference, request_id)
  VALUES (CASE WHEN TG_ARGV[0] = 'customer' THEN (v_new ->> 'id')::uuid ELSE (v_new ->> 'customer_id')::uuid END,
          TG_ARGV[0], (v_new ->> 'id')::uuid,
          CASE TG_OP WHEN 'INSERT' THEN 'created' ELSE 'updated' END,
          coalesce(current_setting('crm.operation', true), ''), v_fields,
          coalesce(current_setting('crm.source_system', true), ''), session_user,
          coalesce(current_setting('crm.actor_reference', true), ''),
          coalesce(current_setting('crm.request_id', true), ''));
  RETURN NULL;
END
$$""",
    rf"""
CREATE FUNCTION crm.tg_forbid()
RETURNS trigger LANGUAGE plpgsql {_PATH} AS $$
BEGIN
  PERFORM crm._fail('CRM05', TG_ARGV[0]);
  RETURN NULL;
END
$$""",
]

TRIGGERS = []
for _table, _entity, _mode in (
    ("customer", "customer", "versioned"),
    ("contact_point", "contact_point", "plain"),
    ("address", "address", "plain"),
    ("external_reference", "external_reference", "plain"),
):
    TRIGGERS += [
        f"CREATE TRIGGER {_table}_touch BEFORE UPDATE ON crm.{_table} FOR EACH ROW EXECUTE FUNCTION crm.tg_touch('{_mode}')",
        f"CREATE TRIGGER {_table}_audit AFTER INSERT OR UPDATE ON crm.{_table} FOR EACH ROW EXECUTE FUNCTION crm.tg_audit('{_entity}')",
        f"CREATE TRIGGER {_table}_no_delete BEFORE DELETE ON crm.{_table} FOR EACH ROW EXECUTE FUNCTION crm.tg_forbid('delete_not_allowed')",
    ]
TRIGGERS.append(
    "CREATE TRIGGER customer_event_append_only BEFORE UPDATE OR DELETE ON crm.customer_event "
    "FOR EACH ROW EXECUTE FUNCTION crm.tg_forbid('audit_history_is_append_only')"
)

# --- Controlled operations (SECURITY DEFINER) --------------------------------------------------
_DEFINER = f"SECURITY DEFINER {_PATH}"
_TAIL = "p_actor_reference text DEFAULT '', p_request_id text DEFAULT ''"

OPERATIONS = [
    # Reads ------------------------------------------------------------------------------------
    rf"""
CREATE FUNCTION crm.get_customer(p_customer_id uuid)
RETURNS jsonb LANGUAGE plpgsql STABLE {_DEFINER} AS $$
DECLARE
  v_caller text := crm._caller_system();
  r crm.customer;
BEGIN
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
        FROM crm.external_reference e
       WHERE e.customer_id = r.id AND e.status = 'active'
         AND (v_caller <> 'ecommerce' OR e.system = 'ecommerce')), '[]'::jsonb)
  );
END
$$""",
    rf"""
CREATE FUNCTION crm.find_customer_by_external_reference(p_system text, p_reference_type text, p_external_id text)
RETURNS uuid LANGUAGE plpgsql STABLE {_DEFINER} AS $$
DECLARE
  v_customer uuid;
BEGIN
  IF crm._caller_system() = 'ecommerce' AND p_system IS DISTINCT FROM 'ecommerce' THEN
    PERFORM crm._fail('CRM07', 'system_not_permitted', 'system');
  END IF;
  SELECT e.customer_id INTO v_customer FROM crm.external_reference e
   WHERE e.system = p_system AND e.reference_type = p_reference_type
     AND e.external_id = p_external_id AND e.status = 'active';
  RETURN v_customer;
END
$$""",
    # Returns candidate customer IDs only (no profile data), at most 20. A match is never proof
    # of identity: callers must not reveal or link a customer on an unverified match.
    rf"""
CREATE FUNCTION crm.match_customers_by_contact(p_kind text, p_value text)
RETURNS TABLE (customer_id uuid, contact_verified boolean, is_primary boolean)
LANGUAGE plpgsql STABLE {_DEFINER} AS $$
#variable_conflict use_column
DECLARE
  v_value text;
BEGIN
  PERFORM crm._caller_system();
  PERFORM crm._check_choice(p_kind, ARRAY['phone', 'email'], 'kind');
  IF p_kind = 'phone' THEN
    v_value := crm.normalize_phone(p_value);
  ELSE
    v_value := crm.normalize_email(p_value);
  END IF;
  RETURN QUERY
    SELECT c.customer_id, c.verified_at IS NOT NULL, c.is_primary
      FROM crm.contact_point c
      JOIN crm.customer k ON k.id = c.customer_id
     WHERE c.kind = p_kind AND c.value = v_value AND c.status = 'active' AND k.status = 'active'
     ORDER BY (c.verified_at IS NOT NULL) DESC, c.is_primary DESC, c.customer_id
     LIMIT 20;
END
$$""",
    # Customer registration --------------------------------------------------------------------
    rf"""
CREATE FUNCTION crm.register_customer(
  p_idempotency_key text,
  p_customer_type text DEFAULT 'individual',
  p_full_name text DEFAULT '',
  p_organization_name text DEFAULT '',
  p_preferred_language text DEFAULT '',
  p_phone text DEFAULT NULL,
  p_phone_verification text DEFAULT '',
  p_email text DEFAULT NULL,
  p_email_verification text DEFAULT '',
  p_external_system text DEFAULT NULL,
  p_external_reference_type text DEFAULT NULL,
  p_external_id text DEFAULT NULL,
  p_source_system text DEFAULT '',
  p_source_reference text DEFAULT '',
  {_TAIL})
RETURNS TABLE (customer_id uuid, created boolean)
LANGUAGE plpgsql {_DEFINER} AS $$
#variable_conflict use_column
DECLARE
  v_source text := crm._resolve_source(p_source_system);
  v_type text := coalesce(nullif(p_customer_type, ''), 'individual');
  v_full text := crm._clean_text(p_full_name, 200, 'full_name');
  v_org text := crm._clean_text(p_organization_name, 200, 'organization_name');
  v_lang text := coalesce(p_preferred_language, '');
  v_ref text := crm._clean_text(p_source_reference, 200, 'source_reference');
  v_phone text;
  v_email text;
  v_phone_method text := crm._check_method(p_phone_verification, v_source);
  v_email_method text := crm._check_method(p_email_verification, v_source);
  v_ext_system text;
  v_ext_type text;
  v_ext_id text;
  v_claim record;
  v_customer uuid;
BEGIN
  PERFORM crm._set_context('register_customer', v_source, p_actor_reference, p_request_id);
  PERFORM crm._validate_profile(v_type, v_full, v_org, v_lang);
  IF nullif(btrim(coalesce(p_phone, '')), '') IS NOT NULL THEN
    v_phone := crm.normalize_phone(p_phone);
  ELSIF v_phone_method <> '' THEN
    PERFORM crm._fail('CRM01', 'required', 'phone');
  END IF;
  IF nullif(btrim(coalesce(p_email, '')), '') IS NOT NULL THEN
    v_email := crm.normalize_email(p_email);
  ELSIF v_email_method <> '' THEN
    PERFORM crm._fail('CRM01', 'required', 'email');
  END IF;
  IF p_external_system IS NOT NULL OR p_external_reference_type IS NOT NULL OR p_external_id IS NOT NULL THEN
    v_ext_system := crm._check_code(p_external_system, 'external_system');
    v_ext_type := crm._check_code(p_external_reference_type, 'external_reference_type');
    v_ext_id := crm._clean_text(p_external_id, 200, 'external_id');
    IF v_ext_id = '' THEN
      PERFORM crm._fail('CRM01', 'required', 'external_id');
    END IF;
    IF v_source = 'ecommerce' AND v_ext_system <> 'ecommerce' THEN
      PERFORM crm._fail('CRM07', 'system_not_permitted', 'external_system');
    END IF;
  END IF;

  SELECT * INTO v_claim FROM crm._claim_key(v_source, p_idempotency_key, 'register_customer',
    crm._request_hash(jsonb_build_object(
      'customer_type', v_type, 'full_name', v_full, 'organization_name', v_org,
      'preferred_language', v_lang, 'phone', v_phone, 'phone_verification', v_phone_method,
      'email', v_email, 'email_verification', v_email_method, 'external_system', v_ext_system,
      'external_reference_type', v_ext_type, 'external_id', v_ext_id, 'source_reference', v_ref)));
  IF NOT v_claim.o_is_new THEN
    RETURN QUERY SELECT v_claim.o_customer_id, false;
    RETURN;
  END IF;

  -- An identity that is already linked returns its customer instead of creating a duplicate.
  IF v_ext_id IS NOT NULL THEN
    PERFORM crm._lock_external_identity(v_ext_system, v_ext_type, v_ext_id);
    SELECT e.customer_id INTO v_customer FROM crm.external_reference e
     WHERE e.system = v_ext_system AND e.reference_type = v_ext_type
       AND e.external_id = v_ext_id AND e.status = 'active';
    IF v_customer IS NOT NULL THEN
      PERFORM crm._complete_key(v_claim.o_record_id, v_customer, v_customer);
      RETURN QUERY SELECT v_customer, false;
      RETURN;
    END IF;
  END IF;

  -- No automatic matching on phone or e-mail: a shared number never merges two people.
  INSERT INTO crm.customer (customer_type, full_name, organization_name, preferred_language,
                            source_system, source_reference)
  VALUES (v_type, v_full, v_org, v_lang, v_source, v_ref)
  RETURNING id INTO v_customer;
  IF v_phone IS NOT NULL THEN
    PERFORM crm._add_contact(v_customer, 'phone', v_phone, '', true, v_phone_method, v_source);
  END IF;
  IF v_email IS NOT NULL THEN
    PERFORM crm._add_contact(v_customer, 'email', v_email, '', true, v_email_method, v_source);
  END IF;
  IF v_ext_id IS NOT NULL THEN
    INSERT INTO crm.external_reference (customer_id, system, reference_type, external_id, source_system)
    VALUES (v_customer, v_ext_system, v_ext_type, v_ext_id, v_source);
  END IF;
  PERFORM crm._complete_key(v_claim.o_record_id, v_customer, v_customer);
  RETURN QUERY SELECT v_customer, true;
END
$$""",
    # Profile update with optimistic concurrency. p_changes keys: customer_type, full_name,
    # organization_name, preferred_language. Returns the new version.
    rf"""
CREATE FUNCTION crm.update_customer(p_customer_id uuid, p_expected_version integer, p_changes jsonb, {_TAIL})
RETURNS integer LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  v_source text := crm._resolve_source('');
  r crm.customer;
  k text;
  v_type text;
  v_full text;
  v_org text;
  v_lang text;
  v_version integer;
BEGIN
  PERFORM crm._set_context('update_customer', v_source, p_actor_reference, p_request_id);
  IF p_changes IS NULL OR jsonb_typeof(p_changes) <> 'object' THEN
    PERFORM crm._fail('CRM01', 'invalid_payload', 'changes');
  END IF;
  FOR k IN SELECT jsonb_object_keys(p_changes) LOOP
    IF k NOT IN ('customer_type', 'full_name', 'organization_name', 'preferred_language') THEN
      PERFORM crm._fail('CRM01', 'unknown_field', k);
    END IF;
    IF jsonb_typeof(p_changes -> k) NOT IN ('string', 'null') THEN
      PERFORM crm._fail('CRM01', 'invalid_value', k);
    END IF;
  END LOOP;
  r := crm._lock_customer(p_customer_id);
  IF p_expected_version IS NULL OR r.version <> p_expected_version THEN
    PERFORM crm._fail('CRM04', 'version_conflict', 'version', r.version::text);
  END IF;
  v_type := CASE WHEN p_changes ? 'customer_type' THEN coalesce(p_changes ->> 'customer_type', '') ELSE r.customer_type END;
  v_full := CASE WHEN p_changes ? 'full_name' THEN crm._clean_text(p_changes ->> 'full_name', 200, 'full_name') ELSE r.full_name END;
  v_org := CASE WHEN p_changes ? 'organization_name' THEN crm._clean_text(p_changes ->> 'organization_name', 200, 'organization_name') ELSE r.organization_name END;
  v_lang := CASE WHEN p_changes ? 'preferred_language' THEN coalesce(p_changes ->> 'preferred_language', '') ELSE r.preferred_language END;
  PERFORM crm._validate_profile(v_type, v_full, v_org, v_lang);
  UPDATE crm.customer c
     SET customer_type = v_type, full_name = v_full, organization_name = v_org, preferred_language = v_lang
   WHERE c.id = r.id
  RETURNING c.version INTO v_version;
  RETURN v_version;
END
$$""",
    # Engagement Center only: archive / restore (never granted to the e-commerce role).
    rf"""
CREATE FUNCTION crm.archive_customer(p_customer_id uuid, p_expected_version integer, {_TAIL})
RETURNS integer LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  r crm.customer;
  v_version integer;
BEGIN
  PERFORM crm._require_engagement_center();
  PERFORM crm._set_context('archive_customer', 'engagement_center', p_actor_reference, p_request_id);
  r := crm._lock_customer(p_customer_id);
  IF p_expected_version IS NULL OR r.version <> p_expected_version THEN
    PERFORM crm._fail('CRM04', 'version_conflict', 'version', r.version::text);
  END IF;
  UPDATE crm.customer c SET status = 'archived', archived_at = now() WHERE c.id = r.id
  RETURNING c.version INTO v_version;
  RETURN v_version;
END
$$""",
    rf"""
CREATE FUNCTION crm.restore_customer(p_customer_id uuid, p_expected_version integer, {_TAIL})
RETURNS integer LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  r crm.customer;
  v_version integer;
BEGIN
  PERFORM crm._require_engagement_center();
  PERFORM crm._set_context('restore_customer', 'engagement_center', p_actor_reference, p_request_id);
  SELECT * INTO r FROM crm.customer c WHERE c.id = p_customer_id FOR UPDATE;
  IF NOT FOUND THEN
    PERFORM crm._fail('CRM03', 'customer_not_found', 'customer_id');
  END IF;
  IF r.status <> 'archived' THEN
    PERFORM crm._fail('CRM05', 'customer_not_archived', 'customer_id');
  END IF;
  IF p_expected_version IS NULL OR r.version <> p_expected_version THEN
    PERFORM crm._fail('CRM04', 'version_conflict', 'version', r.version::text);
  END IF;
  UPDATE crm.customer c SET status = 'active', archived_at = NULL WHERE c.id = r.id
  RETURNING c.version INTO v_version;
  RETURN v_version;
END
$$""",
    # Contact points ---------------------------------------------------------------------------
    rf"""
CREATE FUNCTION crm.add_contact_point(p_customer_id uuid, p_kind text, p_value text,
  p_label text DEFAULT '', p_make_primary boolean DEFAULT false,
  p_verification_method text DEFAULT '', {_TAIL})
RETURNS uuid LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  v_source text := crm._resolve_source('');
  v_value text;
  v_label text := crm._check_choice(coalesce(p_label, ''), ARRAY['', 'mobile', 'home', 'work', 'other'], 'label');
  v_method text := crm._check_method(p_verification_method, v_source);
BEGIN
  PERFORM crm._set_context('add_contact_point', v_source, p_actor_reference, p_request_id);
  PERFORM crm._check_choice(p_kind, ARRAY['phone', 'email'], 'kind');
  IF p_kind = 'phone' THEN
    v_value := crm.normalize_phone(p_value);
  ELSE
    v_value := crm.normalize_email(p_value);
  END IF;
  PERFORM crm._lock_customer(p_customer_id);
  RETURN crm._add_contact(p_customer_id, p_kind, v_value, v_label, coalesce(p_make_primary, false), v_method, v_source);
END
$$""",
    rf"""
CREATE FUNCTION crm.remove_contact_point(p_contact_point_id uuid, {_TAIL})
RETURNS void LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  v_source text := crm._resolve_source('');
  r crm.contact_point;
BEGIN
  PERFORM crm._set_context('remove_contact_point', v_source, p_actor_reference, p_request_id);
  r := crm._lock_contact(p_contact_point_id);
  IF r.status = 'removed' THEN
    RETURN;  -- idempotent
  END IF;
  UPDATE crm.contact_point c SET status = 'removed', removed_at = now(), is_primary = false WHERE c.id = r.id;
END
$$""",
    rf"""
CREATE FUNCTION crm.set_primary_contact_point(p_contact_point_id uuid, {_TAIL})
RETURNS void LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  v_source text := crm._resolve_source('');
  r crm.contact_point;
BEGIN
  PERFORM crm._set_context('set_primary_contact_point', v_source, p_actor_reference, p_request_id);
  r := crm._lock_contact(p_contact_point_id);
  IF r.status <> 'active' THEN
    PERFORM crm._fail('CRM05', 'contact_point_removed', 'contact_point_id');
  END IF;
  PERFORM crm._add_contact(r.customer_id, r.kind, r.value, '', true, '', v_source);
END
$$""",
    rf"""
CREATE FUNCTION crm.verify_contact_point(p_contact_point_id uuid, p_verification_method text, {_TAIL})
RETURNS void LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  v_source text := crm._resolve_source('');
  v_method text := crm._check_method(p_verification_method, v_source);
  r crm.contact_point;
BEGIN
  PERFORM crm._set_context('verify_contact_point', v_source, p_actor_reference, p_request_id);
  IF v_method = '' THEN
    PERFORM crm._fail('CRM01', 'required', 'verification_method');
  END IF;
  r := crm._lock_contact(p_contact_point_id);
  IF r.status <> 'active' THEN
    PERFORM crm._fail('CRM05', 'contact_point_removed', 'contact_point_id');
  END IF;
  PERFORM crm._add_contact(r.customer_id, r.kind, r.value, '', false, v_method, v_source);
END
$$""",
    # Addresses --------------------------------------------------------------------------------
    rf"""
CREATE FUNCTION crm.add_address(p_customer_id uuid, p_address jsonb, p_make_default boolean DEFAULT false,
  p_idempotency_key text DEFAULT NULL, {_TAIL})
RETURNS uuid LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  v_source text := crm._resolve_source('');
  v jsonb;
  v_claim record;
  v_id uuid;
  v_has_default boolean;
BEGIN
  PERFORM crm._set_context('add_address', v_source, p_actor_reference, p_request_id);
  v := crm._address_fields(jsonb_build_object(
    'label', '', 'recipient_name', '', 'recipient_phone', '', 'country_code', '', 'region', '',
    'city', '', 'district', '', 'street_line1', '', 'street_line2', '', 'building', '', 'floor', '',
    'apartment', '', 'postal_code', '', 'landmark', '', 'delivery_instructions', ''), p_address);
  IF p_idempotency_key IS NOT NULL THEN
    SELECT * INTO v_claim FROM crm._claim_key(v_source, p_idempotency_key, 'add_address',
      crm._request_hash(jsonb_build_object('customer_id', p_customer_id, 'address', v,
                                           'make_default', coalesce(p_make_default, false))));
    IF NOT v_claim.o_is_new THEN
      RETURN v_claim.o_result_id;
    END IF;
  END IF;
  PERFORM crm._lock_customer(p_customer_id);
  -- An identical active address is not stored twice.
  SELECT a.id INTO v_id FROM crm.address a
   WHERE a.customer_id = p_customer_id AND a.status = 'active'
     AND (a.label, a.recipient_name, a.recipient_phone, a.country_code, a.region, a.city, a.district,
          a.street_line1, a.street_line2, a.building, a.floor, a.apartment, a.postal_code,
          a.landmark, a.delivery_instructions)
       = (v ->> 'label', v ->> 'recipient_name', v ->> 'recipient_phone', v ->> 'country_code',
          v ->> 'region', v ->> 'city', v ->> 'district', v ->> 'street_line1', v ->> 'street_line2',
          v ->> 'building', v ->> 'floor', v ->> 'apartment', v ->> 'postal_code', v ->> 'landmark',
          v ->> 'delivery_instructions')
   LIMIT 1;
  IF v_id IS NULL THEN
    SELECT EXISTS (SELECT 1 FROM crm.address a WHERE a.customer_id = p_customer_id
                     AND a.status = 'active' AND a.is_default) INTO v_has_default;
    INSERT INTO crm.address (customer_id, label, recipient_name, recipient_phone, country_code, region,
                             city, district, street_line1, street_line2, building, floor, apartment,
                             postal_code, landmark, delivery_instructions, is_default, source_system)
    VALUES (p_customer_id, v ->> 'label', v ->> 'recipient_name', v ->> 'recipient_phone',
            v ->> 'country_code', v ->> 'region', v ->> 'city', v ->> 'district', v ->> 'street_line1',
            v ->> 'street_line2', v ->> 'building', v ->> 'floor', v ->> 'apartment', v ->> 'postal_code',
            v ->> 'landmark', v ->> 'delivery_instructions', false, v_source)
    RETURNING id INTO v_id;
    IF coalesce(p_make_default, false) OR NOT v_has_default THEN
      PERFORM crm._set_default_address(p_customer_id, v_id);
    END IF;
  ELSIF coalesce(p_make_default, false) THEN
    PERFORM crm._set_default_address(p_customer_id, v_id);
  END IF;
  IF p_idempotency_key IS NOT NULL THEN
    PERFORM crm._complete_key(v_claim.o_record_id, p_customer_id, v_id);
  END IF;
  RETURN v_id;
END
$$""",
    rf"""
CREATE FUNCTION crm.update_address(p_address_id uuid, p_changes jsonb, {_TAIL})
RETURNS void LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  v_source text := crm._resolve_source('');
  r crm.address;
  v jsonb;
BEGIN
  PERFORM crm._set_context('update_address', v_source, p_actor_reference, p_request_id);
  r := crm._lock_address(p_address_id);
  IF r.status <> 'active' THEN
    PERFORM crm._fail('CRM05', 'address_removed', 'address_id');
  END IF;
  v := crm._address_fields(to_jsonb(r), p_changes);
  UPDATE crm.address a
     SET label = v ->> 'label', recipient_name = v ->> 'recipient_name',
         recipient_phone = v ->> 'recipient_phone', country_code = v ->> 'country_code',
         region = v ->> 'region', city = v ->> 'city', district = v ->> 'district',
         street_line1 = v ->> 'street_line1', street_line2 = v ->> 'street_line2',
         building = v ->> 'building', floor = v ->> 'floor', apartment = v ->> 'apartment',
         postal_code = v ->> 'postal_code', landmark = v ->> 'landmark',
         delivery_instructions = v ->> 'delivery_instructions'
   WHERE a.id = r.id;
END
$$""",
    rf"""
CREATE FUNCTION crm.remove_address(p_address_id uuid, {_TAIL})
RETURNS void LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  v_source text := crm._resolve_source('');
  r crm.address;
BEGIN
  PERFORM crm._set_context('remove_address', v_source, p_actor_reference, p_request_id);
  r := crm._lock_address(p_address_id);
  IF r.status = 'removed' THEN
    RETURN;  -- idempotent
  END IF;
  UPDATE crm.address a SET status = 'removed', removed_at = now(), is_default = false WHERE a.id = r.id;
END
$$""",
    rf"""
CREATE FUNCTION crm.set_default_address(p_address_id uuid, {_TAIL})
RETURNS void LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  v_source text := crm._resolve_source('');
  r crm.address;
BEGIN
  PERFORM crm._set_context('set_default_address', v_source, p_actor_reference, p_request_id);
  r := crm._lock_address(p_address_id);
  IF r.status <> 'active' THEN
    PERFORM crm._fail('CRM05', 'address_removed', 'address_id');
  END IF;
  PERFORM crm._set_default_address(r.customer_id, r.id);
END
$$""",
    # External identity links ------------------------------------------------------------------
    rf"""
CREATE FUNCTION crm.link_external_reference(p_customer_id uuid, p_system text, p_reference_type text,
  p_external_id text, {_TAIL})
RETURNS uuid LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  v_source text := crm._resolve_source('');
  v_system text := crm._check_code(p_system, 'system');
  v_type text := crm._check_code(p_reference_type, 'reference_type');
  v_ext_id text := crm._clean_text(p_external_id, 200, 'external_id');
  v_id uuid;
  v_owner uuid;
BEGIN
  PERFORM crm._set_context('link_external_reference', v_source, p_actor_reference, p_request_id);
  IF v_ext_id = '' THEN
    PERFORM crm._fail('CRM01', 'required', 'external_id');
  END IF;
  IF v_source = 'ecommerce' AND v_system <> 'ecommerce' THEN
    PERFORM crm._fail('CRM07', 'system_not_permitted', 'system');
  END IF;
  PERFORM crm._lock_customer(p_customer_id);
  PERFORM crm._lock_external_identity(v_system, v_type, v_ext_id);
  SELECT e.id, e.customer_id INTO v_id, v_owner FROM crm.external_reference e
   WHERE e.system = v_system AND e.reference_type = v_type AND e.external_id = v_ext_id AND e.status = 'active';
  IF v_id IS NOT NULL THEN
    IF v_owner <> p_customer_id THEN
      PERFORM crm._fail('CRM06', 'external_reference_conflict', 'external_id', v_owner::text);
    END IF;
    RETURN v_id;  -- already linked to this customer: idempotent
  END IF;
  INSERT INTO crm.external_reference (customer_id, system, reference_type, external_id, source_system)
  VALUES (p_customer_id, v_system, v_type, v_ext_id, v_source)
  RETURNING id INTO v_id;
  RETURN v_id;
END
$$""",
    rf"""
CREATE FUNCTION crm.unlink_external_reference(p_external_reference_id uuid, {_TAIL})
RETURNS void LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  v_source text := crm._resolve_source('');
  r crm.external_reference;
BEGIN
  PERFORM crm._set_context('unlink_external_reference', v_source, p_actor_reference, p_request_id);
  SELECT * INTO r FROM crm.external_reference e WHERE e.id = p_external_reference_id;
  IF NOT FOUND THEN
    PERFORM crm._fail('CRM03', 'external_reference_not_found', 'external_reference_id');
  END IF;
  IF v_source = 'ecommerce' AND r.system <> 'ecommerce' THEN
    PERFORM crm._fail('CRM07', 'system_not_permitted', 'system');
  END IF;
  PERFORM crm._lock_customer(r.customer_id);
  UPDATE crm.external_reference e SET status = 'unlinked', unlinked_at = now()
   WHERE e.id = r.id AND e.status = 'active';
END
$$""",
]

# PostgreSQL grants EXECUTE on new functions to PUBLIC by default. Revoke it on every function in
# schema `crm` (a schema-level default privilege cannot revoke the global default).
REVOKE_PUBLIC = r"""
DO $$
DECLARE
  f regprocedure;
BEGIN
  FOR f IN SELECT p.oid::regprocedure FROM pg_catalog.pg_proc p
            WHERE p.pronamespace = 'crm'::regnamespace LOOP
    EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC', f);
  END LOOP;
END
$$"""

DROP_ALL_FUNCTIONS = r"""
DO $$
DECLARE
  f regprocedure;
BEGIN
  FOR f IN SELECT p.oid::regprocedure FROM pg_catalog.pg_proc p
            WHERE p.pronamespace = 'crm'::regnamespace LOOP
    EXECUTE format('DROP FUNCTION IF EXISTS %s CASCADE', f);
  END LOOP;
END
$$"""

ALL_FUNCTIONS = HELPERS + NORMALISATION + TRIGGER_FUNCTIONS + OPERATIONS


class Migration(migrations.Migration):
    dependencies = [("crm", "0001_initial")]

    operations = [
        migrations.RunSQL(
            sql=[*ALL_FUNCTIONS, *TRIGGERS, REVOKE_PUBLIC],
            reverse_sql=[DROP_ALL_FUNCTIONS],
        ),
    ]
