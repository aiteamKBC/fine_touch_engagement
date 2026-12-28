# ruff: noqa: S608, E501  -- SQL is built only from module constants, never input.
"""Customer merge, consistent purchase evidence and communication platforms (B042 / T030, owner
prompt "Implement Customer Identity, Lifecycle, Historical Reconciliation and Customer Merge",
2026-12-28). Prepared, not applied: apply only through the guarded migration procedure
(Engineering/ENVIRONMENTS.md §4).

1. `crm.customer_merge` (new, append-only) and `crm.merge_customers` (Engagement Center only):
   - both customers must be active (archived or already merged customers are refused) and the
     caller must hold the versions it previewed (CRM04 `version_conflict` otherwise);
   - locks both customers in identifier order (no deadlock between two opposite merges);
   - contact points, addresses and external references of the merged customer are **copied** to
     the surviving customer and **retired** on the merged one (`removed` / `unlinked`): the
     children of a customer never move (crm.tg_touch), so both histories stay intact. A contact
     the survivor already has is not duplicated; one active phone number still belongs to one
     customer (crm_contact_phone_unique). Provenance and verification evidence are kept;
   - the surviving customer's stage moves forward to the merged customer's stage when that is
     later (reason `customer_merge`, evidence `merge:<merged id>`); never a downgrade;
   - the merged customer becomes `merged` with `merged_into` = survivor (its row and every
     record referring to it are kept); customers merged into it earlier are re-pointed to the
     survivor, so `merged_into` is always one step;
   - one `crm.customer_merge` row: both identifiers, reason, snapshots (identifiers, stages,
     versions and counts only, never contact values), what was moved — including the identifier
     pairs (original row → copy) of every contact point, address and external reference and the
     re-pointed earlier merges, so the merge can be reversed exactly — and the relationship counts
     the Engagement Center supplied. The row can never be changed or deleted.
1b. Controlled recovery of an incorrect merge, without a database restore (final B042 owner
   decision, 2026-12-28): `crm.unmerge_customers` and the append-only
   `crm.customer_merge_reversal` (one per merge):
   - refused unless the merge is the current state (merged customer still `merged` into that
     survivor, survivor still active), both versions match the preview and a reason is given;
   - every copy the merge created that is still active on the survivor is retired, and a fresh
     row with the same values is added to the restored customer (children never move; nothing is
     deleted). Copies staff removed after the merge are not brought back (counted). A phone number
     another customer holds by then refuses the reversal (`contact_in_use`), so one active phone
     still belongs to one customer;
   - the survivor's stage returns to its pre-merge stage only when the merge's own stage change
     is still its latest lifecycle change (reason `merge_reversal`; the lifecycle guard allows
     exactly that step back); otherwise it is kept and reported;
   - the merged customer becomes `active` again, the earlier merges re-pointed by this merge point
     back to it, and the reversal row records what was restored. The merge row is unchanged.
2. `crm.record_channel_purchase` also accepts a historical sale (`historical_import:` evidence,
   reason `historical_purchase`): purchase stages follow one rule for website, historical and
   native sales (B042 §2). Same signature; forward only.
3. Registry kind `communication` and its platform rows (WhatsApp, Facebook, Instagram, website
   chat, telephone); identity review type `platform_identity` (B042 §6, readiness only).
4. `crm.contract_version()` → 2.6.0 (additive: the website contract is unchanged).

5. `crm.tg_lifecycle_guard` (crm.0004) redefined: identical, except that it allows the one step
   back a merge reversal makes (see 1b), verified against the lifecycle history.

Privileges: EXECUTE revoked from PUBLIC on every `crm` function again; nothing is granted.
Reverse: drops the merge and reversal functions, triggers and tables (refused by PostgreSQL once
a merge row exists, by design: a merge is never undone by a migration), restores the crm.0004
guard, the crm.0009 function and contract 2.5.0, removes the platform rows (refused if a record
uses them) and the constraint values.
"""

import importlib

from django.db import migrations, models
from django.db.models import F, Q
import django.db.models.deletion
import django.db.models.functions.datetime
import uuid

M2 = importlib.import_module("apps.crm.migrations.0002_integrity_and_operations")
M4 = importlib.import_module("apps.crm.migrations.0004_guest_checkout_and_lifecycle_operations")
M9 = importlib.import_module("apps.crm.migrations.0009_native_sale_lifecycle_evidence")

CONTRACT_VERSION = "2.6.0"
_PATH = "SET search_path = pg_catalog, pg_temp"
_DEFINER = f"SECURITY DEFINER {_PATH}"
_TAIL = "p_actor_reference text DEFAULT '', p_request_id text DEFAULT ''"
_TRIMMED = r"^(\S(.*\S)?)?$"
UUIDV7 = models.Func(function="uuidv7", output_field=models.UUIDField())

# --- 2. purchase evidence ----------------------------------------------------------------------
OLD_CHECK = "IF v_ref !~ '^(kent_wnl|kent_fine_touch|engagement_center):' THEN"
NEW_CHECK = "IF v_ref !~ '^(kent_wnl|kent_fine_touch|engagement_center|historical_import):' THEN"
OLD_REASON = "PERFORM set_config('crm.lifecycle_reason', 'channel_purchase', true);"
NEW_REASON = (
    "PERFORM set_config('crm.lifecycle_reason', CASE WHEN v_source = 'historical_import' "
    "THEN 'historical_purchase' ELSE 'channel_purchase' END, true);"
)
for _marker in (OLD_CHECK, OLD_REASON):
    if _marker not in M9.FORWARD_FUNCTION:
        raise ValueError(f"crm.0009 function changed: {_marker}")
RECORD_CHANNEL_PURCHASE = (
    M9.FORWARD_FUNCTION.replace(OLD_CHECK, NEW_CHECK)
    .replace(OLD_REASON, NEW_REASON)
    .replace(
        "'Must reference a website or native sale.'",
        "'Must reference a website, native or historical sale.'",
    )
)

# --- 1. merge -------------------------------------------------------------------------------
MERGE_APPEND_ONLY = (
    "CREATE TRIGGER customer_merge_append_only BEFORE UPDATE OR DELETE ON crm.customer_merge "
    "FOR EACH ROW EXECUTE FUNCTION crm.tg_forbid('merge_history_is_append_only')"
)

SNAPSHOT = """jsonb_build_object(
    'customer_type', {r}.customer_type, 'status', {r}.status, 'lifecycle_stage', {r}.lifecycle_stage,
    'version', {r}.version, 'source_system', {r}.source_system, 'created_at', {r}.created_at,
    'contact_points', (SELECT count(*) FROM crm.contact_point x WHERE x.customer_id = {r}.id AND x.status = 'active'),
    'addresses', (SELECT count(*) FROM crm.address x WHERE x.customer_id = {r}.id AND x.status = 'active'),
    'external_references', coalesce((SELECT jsonb_agg(jsonb_build_object('system', x.system,
        'reference_type', x.reference_type, 'external_id', x.external_id) ORDER BY x.linked_at, x.id)
      FROM crm.external_reference x WHERE x.customer_id = {r}.id AND x.status = 'active'), '[]'::jsonb))"""

MERGE_CUSTOMERS = rf"""
CREATE FUNCTION crm.merge_customers(p_source_id uuid, p_target_id uuid, p_source_version integer,
  p_target_version integer, p_reason text, p_related jsonb DEFAULT '{{}}'::jsonb, {_TAIL})
RETURNS uuid LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  s crm.customer;
  t crm.customer;
  v_reason text;
  v_source_snapshot jsonb;
  v_target_snapshot jsonb;
  c record;
  a record;
  e record;
  v_contacts integer := 0;
  v_contacts_already integer := 0;
  v_addresses integer := 0;
  v_references integer := 0;
  v_repointed integer := 0;
  v_repointed_ids jsonb := '[]'::jsonb;
  v_contact_pairs jsonb := '[]'::jsonb;
  v_address_pairs jsonb := '[]'::jsonb;
  v_reference_pairs jsonb := '[]'::jsonb;
  v_copy uuid;
  v_stage_from text;
  v_stage_to text;
  v_merge uuid;
BEGIN
  PERFORM crm._require_engagement_center();
  IF p_source_id IS NULL THEN
    PERFORM crm._fail('CRM01', 'required', 'source_customer_id');
  END IF;
  IF p_target_id IS NULL THEN
    PERFORM crm._fail('CRM01', 'required', 'target_customer_id');
  END IF;
  IF p_source_id = p_target_id THEN
    PERFORM crm._fail('CRM01', 'same_customer', 'target_customer_id');
  END IF;
  v_reason := crm._clean_text(p_reason, 500, 'reason');
  IF length(v_reason) < 10 THEN
    PERFORM crm._fail('CRM01', 'reason_required', 'reason', 'At least 10 characters.');
  END IF;
  IF p_related IS NOT NULL AND jsonb_typeof(p_related) <> 'object' THEN
    PERFORM crm._fail('CRM01', 'invalid_value', 'related');
  END IF;
  PERFORM crm._set_context('merge_customers', 'engagement_center', p_actor_reference, p_request_id);
  -- Lock order: lower identifier first (two opposite merges cannot deadlock).
  IF p_source_id < p_target_id THEN
    s := crm._lock_customer(p_source_id);
    t := crm._lock_customer(p_target_id);
  ELSE
    t := crm._lock_customer(p_target_id);
    s := crm._lock_customer(p_source_id);
  END IF;
  IF s.version <> p_source_version THEN
    PERFORM crm._fail('CRM04', 'version_conflict', 'source_version', s.version::text);
  END IF;
  IF t.version <> p_target_version THEN
    PERFORM crm._fail('CRM04', 'version_conflict', 'target_version', t.version::text);
  END IF;
  v_source_snapshot := {SNAPSHOT.format(r="s")};
  v_target_snapshot := {SNAPSHOT.format(r="t")};

  -- Contact points: retire on the merged customer, add to the survivor unless already listed.
  FOR c IN SELECT * FROM crm.contact_point x WHERE x.customer_id = s.id AND x.status = 'active'
            ORDER BY x.kind, x.is_primary DESC, x.created_at, x.id FOR UPDATE LOOP
    IF c.kind = 'phone' THEN
      PERFORM crm._lock_phone(c.value);
    END IF;
    UPDATE crm.contact_point x SET status = 'removed', removed_at = now(), is_primary = false
     WHERE x.id = c.id;
    IF EXISTS (SELECT 1 FROM crm.contact_point x WHERE x.customer_id = t.id AND x.kind = c.kind
                 AND x.value = c.value AND x.status = 'active') THEN
      v_contacts_already := v_contacts_already + 1;
      v_contact_pairs := v_contact_pairs || jsonb_build_array(jsonb_build_object(
        'from', c.id, 'to', NULL, 'primary', c.is_primary));
      CONTINUE;
    END IF;
    INSERT INTO crm.contact_point (customer_id, kind, value, label, is_primary, verified_at,
                                   verification_method, source_system)
    VALUES (t.id, c.kind, c.value, c.label,
            NOT EXISTS (SELECT 1 FROM crm.contact_point x WHERE x.customer_id = t.id
                          AND x.kind = c.kind AND x.status = 'active' AND x.is_primary),
            c.verified_at, c.verification_method, c.source_system)
    RETURNING id INTO v_copy;
    v_contact_pairs := v_contact_pairs || jsonb_build_array(jsonb_build_object(
      'from', c.id, 'to', v_copy, 'primary', c.is_primary));
    v_contacts := v_contacts + 1;
  END LOOP;

  -- Addresses: copied (the survivor keeps its default), retired on the merged customer.
  FOR a IN SELECT * FROM crm.address x WHERE x.customer_id = s.id AND x.status = 'active'
            ORDER BY x.is_default DESC, x.created_at, x.id FOR UPDATE LOOP
    UPDATE crm.address x SET status = 'removed', removed_at = now(), is_default = false
     WHERE x.id = a.id;
    INSERT INTO crm.address (customer_id, label, recipient_name, recipient_phone, country_code,
                             region, city, district, street_line1, street_line2, building, floor,
                             apartment, postal_code, landmark, delivery_instructions, is_default,
                             source_system)
    VALUES (t.id, a.label, a.recipient_name, a.recipient_phone, a.country_code, a.region, a.city,
            a.district, a.street_line1, a.street_line2, a.building, a.floor, a.apartment,
            a.postal_code, a.landmark, a.delivery_instructions,
            a.is_default AND NOT EXISTS (SELECT 1 FROM crm.address x WHERE x.customer_id = t.id
                                           AND x.status = 'active' AND x.is_default),
            a.source_system)
    RETURNING id INTO v_copy;
    v_address_pairs := v_address_pairs || jsonb_build_array(jsonb_build_object(
      'from', a.id, 'to', v_copy, 'default', a.is_default));
    v_addresses := v_addresses + 1;
  END LOOP;

  -- External references (website accounts, order and quotation contacts, platform identities):
  -- unlinked on the merged customer and linked to the survivor, so website sales follow.
  FOR e IN SELECT * FROM crm.external_reference x WHERE x.customer_id = s.id AND x.status = 'active'
            ORDER BY x.linked_at, x.id FOR UPDATE LOOP
    PERFORM crm._lock_external_identity(e.system, e.reference_type, e.external_id);
    UPDATE crm.external_reference x SET status = 'unlinked', unlinked_at = now() WHERE x.id = e.id;
    INSERT INTO crm.external_reference (customer_id, system, reference_type, external_id, source_system)
    VALUES (t.id, e.system, e.reference_type, e.external_id, e.source_system)
    RETURNING id INTO v_copy;
    v_reference_pairs := v_reference_pairs || jsonb_build_array(jsonb_build_object(
      'from', e.id, 'to', v_copy));
    v_references := v_references + 1;
  END LOOP;

  -- Lifecycle: forward only, to the later of the two stages.
  v_stage_from := t.lifecycle_stage;
  v_stage_to := t.lifecycle_stage;
  IF crm._stage_rank(s.lifecycle_stage) > crm._stage_rank(t.lifecycle_stage) THEN
    PERFORM set_config('crm.lifecycle_reason', 'customer_merge', true);
    PERFORM set_config('crm.lifecycle_evidence', 'merge:' || s.id::text, true);
    UPDATE crm.customer x SET lifecycle_stage = s.lifecycle_stage WHERE x.id = t.id;
    PERFORM set_config('crm.lifecycle_evidence', '', true);
    v_stage_to := s.lifecycle_stage;
  END IF;

  UPDATE crm.customer x SET status = 'merged', merged_into_id = t.id WHERE x.id = s.id;
  SELECT coalesce(jsonb_agg(x.id ORDER BY x.id), '[]'::jsonb) INTO v_repointed_ids
    FROM crm.customer x WHERE x.merged_into_id = s.id AND x.status = 'merged' AND x.id <> s.id;
  UPDATE crm.customer x SET merged_into_id = t.id
   WHERE x.merged_into_id = s.id AND x.status = 'merged' AND x.id <> s.id;
  GET DIAGNOSTICS v_repointed = ROW_COUNT;

  INSERT INTO crm.customer_merge (source_customer_id, target_customer_id, reason, source_snapshot,
                                  target_snapshot, moved, related, db_role, actor_reference, request_id)
  VALUES (s.id, t.id, v_reason, v_source_snapshot, v_target_snapshot,
          jsonb_build_object('contact_points', v_contacts,
                             'contact_points_already_on_survivor', v_contacts_already,
                             'addresses', v_addresses, 'external_references', v_references,
                             'earlier_merges_repointed', v_repointed,
                             'lifecycle_from', v_stage_from, 'lifecycle_to', v_stage_to,
                             'contact_pairs', v_contact_pairs, 'address_pairs', v_address_pairs,
                             'reference_pairs', v_reference_pairs,
                             'repointed_ids', v_repointed_ids),
          coalesce(p_related, '{{}}'::jsonb), session_user,
          coalesce(current_setting('crm.actor_reference', true), ''),
          coalesce(current_setting('crm.request_id', true), ''))
  RETURNING id INTO v_merge;
  RETURN v_merge;
END
$$"""

REVERSAL_APPEND_ONLY = (
    "CREATE TRIGGER customer_merge_reversal_append_only BEFORE UPDATE OR DELETE ON "
    "crm.customer_merge_reversal FOR EACH ROW EXECUTE FUNCTION "
    "crm.tg_forbid('merge_history_is_append_only')"
)

UNMERGE_CUSTOMERS = rf"""
CREATE FUNCTION crm.unmerge_customers(p_merge_id uuid, p_source_version integer,
  p_target_version integer, p_reason text, {_TAIL})
RETURNS uuid LANGUAGE plpgsql {_DEFINER} AS $$
DECLARE
  m crm.customer_merge;
  s crm.customer;
  t crm.customer;
  v_reason text;
  p jsonb;
  c crm.contact_point;
  k crm.contact_point;
  a crm.address;
  ac crm.address;
  e crm.external_reference;
  ec crm.external_reference;
  v_restored_contacts integer := 0;
  v_contacts_not_restored integer := 0;
  v_restored_addresses integer := 0;
  v_addresses_not_restored integer := 0;
  v_restored_references integer := 0;
  v_references_not_restored integer := 0;
  v_repointed integer := 0;
  v_stage_reverted boolean := false;
  v_last crm.lifecycle_transition;
  v_reversal uuid;
BEGIN
  PERFORM crm._require_engagement_center();
  IF p_merge_id IS NULL THEN
    PERFORM crm._fail('CRM01', 'required', 'merge_id');
  END IF;
  v_reason := crm._clean_text(p_reason, 500, 'reason');
  IF length(v_reason) < 10 THEN
    PERFORM crm._fail('CRM01', 'reason_required', 'reason', 'At least 10 characters.');
  END IF;
  PERFORM crm._set_context('unmerge_customers', 'engagement_center', p_actor_reference, p_request_id);
  SELECT * INTO m FROM crm.customer_merge x WHERE x.id = p_merge_id;
  IF NOT FOUND THEN
    PERFORM crm._fail('CRM03', 'merge_not_found', 'merge_id');
  END IF;
  -- Same lock order as crm.merge_customers (lower identifier first).
  IF m.source_customer_id < m.target_customer_id THEN
    SELECT * INTO s FROM crm.customer x WHERE x.id = m.source_customer_id FOR UPDATE;
    SELECT * INTO t FROM crm.customer x WHERE x.id = m.target_customer_id FOR UPDATE;
  ELSE
    SELECT * INTO t FROM crm.customer x WHERE x.id = m.target_customer_id FOR UPDATE;
    SELECT * INTO s FROM crm.customer x WHERE x.id = m.source_customer_id FOR UPDATE;
  END IF;
  IF EXISTS (SELECT 1 FROM crm.customer_merge_reversal r WHERE r.merge_id = m.id) THEN
    PERFORM crm._fail('CRM05', 'merge_already_reversed', 'merge_id');
  END IF;
  IF s.status <> 'merged' OR s.merged_into_id IS DISTINCT FROM t.id THEN
    PERFORM crm._fail('CRM05', 'merge_not_current', 'merge_id');
  END IF;
  IF t.status <> 'active' THEN
    PERFORM crm._fail('CRM05', 'target_not_active', 'target_customer_id');
  END IF;
  IF s.version <> p_source_version THEN
    PERFORM crm._fail('CRM04', 'version_conflict', 'source_version', s.version::text);
  END IF;
  IF t.version <> p_target_version THEN
    PERFORM crm._fail('CRM04', 'version_conflict', 'target_version', t.version::text);
  END IF;

  -- The restored customer becomes active first (children are added to an active customer).
  UPDATE crm.customer x SET status = 'active', merged_into_id = NULL WHERE x.id = s.id;

  -- Contact points: retire the survivor's copy (when still active), add the value back.
  FOR p IN SELECT * FROM jsonb_array_elements(coalesce(m.moved -> 'contact_pairs', '[]'::jsonb)) LOOP
    SELECT * INTO c FROM crm.contact_point x WHERE x.id = (p ->> 'from')::uuid;
    IF NOT FOUND THEN
      CONTINUE;
    END IF;
    IF c.kind = 'phone' THEN
      PERFORM crm._lock_phone(c.value);
    END IF;
    IF p ->> 'to' IS NOT NULL THEN
      SELECT * INTO k FROM crm.contact_point x WHERE x.id = (p ->> 'to')::uuid FOR UPDATE;
      IF NOT FOUND OR k.status <> 'active' THEN
        v_contacts_not_restored := v_contacts_not_restored + 1;
        CONTINUE;
      END IF;
      UPDATE crm.contact_point x SET status = 'removed', removed_at = now(), is_primary = false
       WHERE x.id = k.id;
      IF k.is_primary THEN
        UPDATE crm.contact_point x SET is_primary = true
         WHERE x.id = (SELECT y.id FROM crm.contact_point y WHERE y.customer_id = t.id
                         AND y.kind = k.kind AND y.status = 'active'
                       ORDER BY y.created_at, y.id LIMIT 1);
      END IF;
    END IF;
    IF c.kind = 'phone' AND EXISTS (SELECT 1 FROM crm.contact_point x WHERE x.kind = 'phone'
                                      AND x.value = c.value AND x.status = 'active') THEN
      PERFORM crm._fail('CRM05', 'contact_in_use', 'contact_points');
    END IF;
    INSERT INTO crm.contact_point (customer_id, kind, value, label, is_primary, verified_at,
                                   verification_method, source_system)
    VALUES (s.id, c.kind, c.value, c.label,
            coalesce((p ->> 'primary')::boolean, false)
              AND NOT EXISTS (SELECT 1 FROM crm.contact_point x WHERE x.customer_id = s.id
                                AND x.kind = c.kind AND x.status = 'active' AND x.is_primary),
            c.verified_at, c.verification_method, c.source_system);
    v_restored_contacts := v_restored_contacts + 1;
  END LOOP;

  -- Addresses: same rule.
  FOR p IN SELECT * FROM jsonb_array_elements(coalesce(m.moved -> 'address_pairs', '[]'::jsonb)) LOOP
    SELECT * INTO a FROM crm.address x WHERE x.id = (p ->> 'from')::uuid;
    SELECT * INTO ac FROM crm.address x WHERE x.id = (p ->> 'to')::uuid FOR UPDATE;
    IF a.id IS NULL OR ac.id IS NULL OR ac.status <> 'active' THEN
      v_addresses_not_restored := v_addresses_not_restored + 1;
      CONTINUE;
    END IF;
    UPDATE crm.address x SET status = 'removed', removed_at = now(), is_default = false
     WHERE x.id = ac.id;
    INSERT INTO crm.address (customer_id, label, recipient_name, recipient_phone, country_code,
                             region, city, district, street_line1, street_line2, building, floor,
                             apartment, postal_code, landmark, delivery_instructions, is_default,
                             source_system)
    VALUES (s.id, a.label, a.recipient_name, a.recipient_phone, a.country_code, a.region, a.city,
            a.district, a.street_line1, a.street_line2, a.building, a.floor, a.apartment,
            a.postal_code, a.landmark, a.delivery_instructions,
            coalesce((p ->> 'default')::boolean, false)
              AND NOT EXISTS (SELECT 1 FROM crm.address x WHERE x.customer_id = s.id
                                AND x.status = 'active' AND x.is_default),
            a.source_system);
    v_restored_addresses := v_restored_addresses + 1;
  END LOOP;

  -- External references: website sales and quotation requests follow back.
  FOR p IN SELECT * FROM jsonb_array_elements(coalesce(m.moved -> 'reference_pairs', '[]'::jsonb)) LOOP
    SELECT * INTO e FROM crm.external_reference x WHERE x.id = (p ->> 'from')::uuid;
    SELECT * INTO ec FROM crm.external_reference x WHERE x.id = (p ->> 'to')::uuid FOR UPDATE;
    IF e.id IS NULL OR ec.id IS NULL OR ec.status <> 'active' THEN
      v_references_not_restored := v_references_not_restored + 1;
      CONTINUE;
    END IF;
    PERFORM crm._lock_external_identity(e.system, e.reference_type, e.external_id);
    UPDATE crm.external_reference x SET status = 'unlinked', unlinked_at = now() WHERE x.id = ec.id;
    INSERT INTO crm.external_reference (customer_id, system, reference_type, external_id, source_system)
    VALUES (s.id, e.system, e.reference_type, e.external_id, e.source_system);
    v_restored_references := v_restored_references + 1;
  END LOOP;

  -- Lifecycle: one step back, only when the merge's stage change is still the latest one.
  IF m.moved ->> 'lifecycle_from' IS DISTINCT FROM m.moved ->> 'lifecycle_to' THEN
    SELECT * INTO v_last FROM crm.lifecycle_transition x WHERE x.customer_id = t.id
     ORDER BY x.id DESC LIMIT 1;
    IF v_last.reason = 'customer_merge' AND v_last.evidence_reference = 'merge:' || s.id::text
       AND v_last.to_stage = t.lifecycle_stage
       AND v_last.from_stage = m.moved ->> 'lifecycle_from' THEN
      PERFORM set_config('crm.lifecycle_reason', 'merge_reversal', true);
      PERFORM set_config('crm.lifecycle_evidence', 'merge:' || s.id::text, true);
      UPDATE crm.customer x SET lifecycle_stage = v_last.from_stage WHERE x.id = t.id;
      PERFORM set_config('crm.lifecycle_evidence', '', true);
      PERFORM set_config('crm.lifecycle_reason', '', true);
      v_stage_reverted := true;
    END IF;
  END IF;

  UPDATE crm.customer x SET merged_into_id = s.id
   WHERE x.status = 'merged' AND x.merged_into_id = t.id
     AND x.id IN (SELECT (j #>> '{{}}')::uuid
                    FROM jsonb_array_elements(coalesce(m.moved -> 'repointed_ids', '[]'::jsonb)) j);
  GET DIAGNOSTICS v_repointed = ROW_COUNT;

  INSERT INTO crm.customer_merge_reversal (merge_id, reason, restored, db_role, actor_reference, request_id)
  VALUES (m.id, v_reason,
          jsonb_build_object('contact_points', v_restored_contacts,
                             'contact_points_not_restored', v_contacts_not_restored,
                             'addresses', v_restored_addresses,
                             'addresses_not_restored', v_addresses_not_restored,
                             'external_references', v_restored_references,
                             'external_references_not_restored', v_references_not_restored,
                             'earlier_merges_repointed', v_repointed,
                             'stage_reverted', v_stage_reverted),
          session_user, coalesce(current_setting('crm.actor_reference', true), ''),
          coalesce(current_setting('crm.request_id', true), ''))
  RETURNING id INTO v_reversal;
  RETURN v_reversal;
END
$$"""

# 5. The crm.0004 lifecycle guard, allowing only the verified step back of a merge reversal.
GUARD_0004 = M4.TRIGGER_FUNCTIONS[0]
_GUARD_OLD = """    IF crm._stage_rank(NEW.lifecycle_stage) < crm._stage_rank(OLD.lifecycle_stage) THEN
      PERFORM crm._fail('CRM05', 'lifecycle_downgrade_not_allowed', 'lifecycle_stage');
    END IF;"""
_GUARD_NEW = """    IF crm._stage_rank(NEW.lifecycle_stage) < crm._stage_rank(OLD.lifecycle_stage)
       AND NOT (coalesce(current_setting('crm.lifecycle_reason', true), '') = 'merge_reversal'
                AND EXISTS (SELECT 1 FROM crm.lifecycle_transition lt
                             WHERE lt.id = (SELECT y.id FROM crm.lifecycle_transition y
                                             WHERE y.customer_id = OLD.id
                                             ORDER BY y.id DESC LIMIT 1)
                               AND lt.reason = 'customer_merge'
                               AND lt.evidence_reference = v_evidence
                               AND lt.to_stage = OLD.lifecycle_stage
                               AND lt.from_stage = NEW.lifecycle_stage)) THEN
      PERFORM crm._fail('CRM05', 'lifecycle_downgrade_not_allowed', 'lifecycle_stage');
    END IF;"""
if GUARD_0004.count(_GUARD_OLD) != 1 or "CREATE FUNCTION crm.tg_lifecycle_guard()" not in GUARD_0004:
    raise ValueError("crm.0004 lifecycle guard changed")
GUARD_0010 = GUARD_0004.replace(_GUARD_OLD, _GUARD_NEW).replace(
    "CREATE FUNCTION crm.tg_lifecycle_guard()", "CREATE OR REPLACE FUNCTION crm.tg_lifecycle_guard()"
)
GUARD_RESTORE = GUARD_0004.replace(
    "CREATE FUNCTION crm.tg_lifecycle_guard()", "CREATE OR REPLACE FUNCTION crm.tg_lifecycle_guard()"
)

CONTRACT = rf"""
CREATE OR REPLACE FUNCTION crm.contract_version()
RETURNS text LANGUAGE sql IMMUTABLE {_PATH} AS $$ SELECT '{CONTRACT_VERSION}'::text $$"""

# --- 3. communication platforms (frozen copy of apps.crm.vocabulary.COMMUNICATION_PLATFORMS) --
PLATFORMS = (
    ("whatsapp", "communication", "واتساب", "WhatsApp", 60),
    ("facebook", "communication", "فيسبوك", "Facebook", 61),
    ("instagram", "communication", "إنستغرام", "Instagram", 62),
    ("website_chat", "communication", "المحادثة على الموقع", "Website chat", 63),
    ("telephony", "communication", "الهاتف", "Telephone", 64),
)


def _literal(value) -> str:
    if isinstance(value, int):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


SEED_PLATFORMS = (
    "INSERT INTO crm.source_system (code, kind, name_ar, name_en, sort_order) VALUES "
    + ", ".join("(" + ", ".join(_literal(x) for x in row) + ")" for row in PLATFORMS)
    + " ON CONFLICT (code) DO NOTHING"
)
UNSEED_PLATFORMS = "DELETE FROM crm.source_system WHERE kind = 'communication'"

KINDS_OLD = ("internal", "import", "sales_channel", "integration")
KINDS_NEW = (*KINDS_OLD, "communication")
REVIEW_TYPES_OLD = (
    "customer_account",
    "order_contact",
    "quote_contact",
    "review_contact",
    "contact_message",
)
REVIEW_TYPES_NEW = (*REVIEW_TYPES_OLD, "platform_identity")


class Migration(migrations.Migration):
    dependencies = [("crm", "0009_native_sale_lifecycle_evidence")]

    operations = [
        # 3. registry kind and review type (constraints first: the seed rows need them).
        migrations.RemoveConstraint(model_name="sourcesystem", name="crm_src_kind_valid"),
        migrations.AddConstraint(
            model_name="sourcesystem",
            constraint=models.CheckConstraint(
                condition=Q(kind__in=KINDS_NEW), name="crm_src_kind_valid"
            ),
        ),
        migrations.RemoveConstraint(model_name="identityreview", name="crm_review_reftype_valid"),
        migrations.AddConstraint(
            model_name="identityreview",
            constraint=models.CheckConstraint(
                condition=Q(reference_type__in=REVIEW_TYPES_NEW), name="crm_review_reftype_valid"
            ),
        ),
        migrations.RunSQL(sql=SEED_PLATFORMS, reverse_sql=UNSEED_PLATFORMS),
        # 1. merge history table.
        migrations.CreateModel(
            name="CustomerMerge",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        db_default=UUIDV7,
                        default=uuid.uuid7,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("reason", models.CharField(max_length=500)),
                (
                    "source_snapshot",
                    models.JSONField(db_default=models.Value({}, models.JSONField())),
                ),
                (
                    "target_snapshot",
                    models.JSONField(db_default=models.Value({}, models.JSONField())),
                ),
                ("moved", models.JSONField(db_default=models.Value({}, models.JSONField()))),
                ("related", models.JSONField(db_default=models.Value({}, models.JSONField()))),
                ("db_role", models.CharField(max_length=63)),
                (
                    "actor_reference",
                    models.CharField(blank=True, db_default="", max_length=200),
                ),
                ("request_id", models.CharField(blank=True, db_default="", max_length=100)),
                (
                    "merged_at",
                    models.DateTimeField(db_default=django.db.models.functions.datetime.Now()),
                ),
                (
                    "source_customer",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="merge_records",
                        to="crm.customer",
                    ),
                ),
                (
                    "target_customer",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="merges_received",
                        to="crm.customer",
                    ),
                ),
            ],
            options={
                "db_table": 'crm"."customer_merge',
                "ordering": ("-merged_at",),
                "default_permissions": (),
                "indexes": [
                    models.Index(
                        fields=["target_customer", "merged_at"], name="crm_merge_target_idx"
                    ),
                    models.Index(
                        fields=["source_customer", "merged_at"], name="crm_merge_source_idx"
                    ),
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=~Q(source_customer=F("target_customer")),
                        name="crm_merge_distinct_customers",
                    ),
                    models.CheckConstraint(
                        condition=~Q(reason="") & Q(reason__regex=_TRIMMED),
                        name="crm_merge_reason_present",
                    ),
                ],
            },
        ),
        migrations.RunSQL(
            sql=[
                MERGE_APPEND_ONLY,
                "COMMENT ON TABLE crm.customer_merge IS 'Append-only customer merge history (B042 §5); written only by crm.merge_customers.'",
            ],
            reverse_sql=["DROP TRIGGER IF EXISTS customer_merge_append_only ON crm.customer_merge"],
        ),
        # 1b. merge reversal history table.
        migrations.CreateModel(
            name="CustomerMergeReversal",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        db_default=UUIDV7,
                        default=uuid.uuid7,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                ("reason", models.CharField(max_length=500)),
                ("restored", models.JSONField(db_default=models.Value({}, models.JSONField()))),
                ("db_role", models.CharField(max_length=63)),
                (
                    "actor_reference",
                    models.CharField(blank=True, db_default="", max_length=200),
                ),
                ("request_id", models.CharField(blank=True, db_default="", max_length=100)),
                (
                    "reversed_at",
                    models.DateTimeField(db_default=django.db.models.functions.datetime.Now()),
                ),
                (
                    "merge",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="reversal",
                        to="crm.customermerge",
                    ),
                ),
            ],
            options={
                "db_table": 'crm"."customer_merge_reversal',
                "ordering": ("-reversed_at",),
                "default_permissions": (),
                "constraints": [
                    models.CheckConstraint(
                        condition=~Q(reason="") & Q(reason__regex=_TRIMMED),
                        name="crm_unmerge_reason_present",
                    ),
                ],
            },
        ),
        migrations.RunSQL(
            sql=[
                REVERSAL_APPEND_ONLY,
                "COMMENT ON TABLE crm.customer_merge_reversal IS 'Append-only reversals of incorrect customer merges (B042 §5); written only by crm.unmerge_customers.'",
            ],
            reverse_sql=[
                "DROP TRIGGER IF EXISTS customer_merge_reversal_append_only ON crm.customer_merge_reversal"
            ],
        ),
        # 1 + 1b + 2 + 4 + 5. functions, guard and contract.
        migrations.RunSQL(
            sql=[
                MERGE_CUSTOMERS,
                UNMERGE_CUSTOMERS,
                GUARD_0010,
                RECORD_CHANNEL_PURCHASE,
                CONTRACT,
                M2.REVOKE_PUBLIC,
            ],
            reverse_sql=[
                "DROP FUNCTION IF EXISTS crm.unmerge_customers(uuid, integer, integer, text, text, text)",
                "DROP FUNCTION IF EXISTS crm.merge_customers(uuid, uuid, integer, integer, text, jsonb, text, text)",
                GUARD_RESTORE,
                M9.FORWARD_FUNCTION,
                M9.CONTRACT,
                M2.REVOKE_PUBLIC,
            ],
        ),
    ]
