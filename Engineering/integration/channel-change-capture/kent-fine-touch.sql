-- =============================================================================================
-- Central CRM change capture for the Kent Fine Touch database (kent_fine_touch)
-- Status: PROPOSED, NOT APPLIED. Generated from apps.channel_mirror.spec by
-- apps.channel_sync.capture_sql (B040 / T028 rev. 2026-12-15, decision D4). Installing it needs
-- separate owner authorisation and the Kent Fine Touch team. Do not edit by hand: regenerate.
--
-- Run as the database owner on the direct (non-pooled) endpoint, in one transaction.
-- The triggers write only to the local table crm_sync.change_event and send a NOTIFY hint;
-- they never connect to another database or make network requests.
-- Set the reader password out of band (ALTER ROLE crm_sync_reader PASSWORD ...); never commit it.
-- =============================================================================================
BEGIN;

CREATE SCHEMA crm_sync;
REVOKE ALL ON SCHEMA crm_sync FROM PUBLIC;
COMMENT ON SCHEMA crm_sync IS 'Change log read by the Fine Touch central CRM (read-only consumer).';

CREATE TABLE crm_sync.change_event (
  event_id    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  txid        xid8 NOT NULL DEFAULT pg_current_xact_id(),
  table_name  text NOT NULL,
  operation   text NOT NULL CHECK (operation IN ('insert', 'update', 'delete', 'truncate')),
  row_pk      text,
  origin      text NOT NULL DEFAULT '',
  captured_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK ((operation = 'truncate') = (row_pk IS NULL))
);
CREATE INDEX change_event_txid_idx ON crm_sync.change_event (txid);
CREATE INDEX change_event_captured_idx ON crm_sync.change_event (captured_at);

CREATE TABLE crm_sync.retention_state (
  id              boolean PRIMARY KEY DEFAULT true CHECK (id),
  max_purged_txid xid8,
  purged_at       timestamptz
);
INSERT INTO crm_sync.retention_state (id) VALUES (true);

-- Row changes: the key of the changed row (old key on DELETE; both keys if an UPDATE changes it).
-- `origin` is set by an application that applies a CRM command (SET LOCAL crm_sync.origin =
-- 'crm:<command id>'), so the CRM recognises its own changes (loop prevention).
CREATE FUNCTION crm_sync.capture_row_change()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  v_origin text := coalesce(current_setting('crm_sync.origin', true), '');
  v_new_pk text;
  v_old_pk text;
BEGIN
  -- jsonb comparison works for every column type (a row comparison fails on types without an
  -- equality operator, such as json, which would break the channel's own writes).
  IF TG_OP = 'UPDATE' AND to_jsonb(NEW) = to_jsonb(OLD) THEN
    RETURN NULL;
  END IF;
  IF TG_OP <> 'INSERT' THEN
    v_old_pk := to_jsonb(OLD) ->> TG_ARGV[0];
  END IF;
  IF TG_OP <> 'DELETE' THEN
    v_new_pk := to_jsonb(NEW) ->> TG_ARGV[0];
  END IF;
  IF TG_OP = 'UPDATE' AND v_old_pk IS DISTINCT FROM v_new_pk THEN
    INSERT INTO crm_sync.change_event (table_name, operation, row_pk, origin)
    VALUES (TG_TABLE_NAME, 'delete', v_old_pk, v_origin);
  END IF;
  INSERT INTO crm_sync.change_event (table_name, operation, row_pk, origin)
  VALUES (TG_TABLE_NAME, lower(TG_OP), coalesce(v_new_pk, v_old_pk), v_origin);
  PERFORM pg_notify('crm_sync', TG_TABLE_NAME);  -- wake-up hint only, delivered at commit
  RETURN NULL;
END
$$;

CREATE FUNCTION crm_sync.capture_truncate()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
  INSERT INTO crm_sync.change_event (table_name, operation, row_pk, origin)
  VALUES (TG_TABLE_NAME, 'truncate', NULL, coalesce(current_setting('crm_sync.origin', true), ''));
  PERFORM pg_notify('crm_sync', TG_TABLE_NAME);
  RETURN NULL;
END
$$;

-- Daily retention job of the channel (e.g. SELECT crm_sync.purge_events('14 days')).
-- Records the highest purged transaction id: if the CRM was offline longer than the retention,
-- it detects the gap and runs a full reconciliation instead of trusting the log.
CREATE FUNCTION crm_sync.purge_events(p_keep interval DEFAULT '14 days')
RETURNS bigint LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
  v_max xid8;
  v_count bigint;
BEGIN
  -- Never shorter than 3 days: a short retention would turn an ordinary CRM outage into a
  -- retention gap (full reconciliation instead of the change log).
  IF p_keep IS NULL OR p_keep < interval '3 days' THEN
    RAISE EXCEPTION 'crm_sync retention must be at least 3 days';
  END IF;
  WITH gone AS (
    DELETE FROM crm_sync.change_event WHERE captured_at < now() - p_keep RETURNING txid)
  SELECT max(txid), count(*) INTO v_max, v_count FROM gone;
  IF v_count > 0 THEN
    UPDATE crm_sync.retention_state
       SET max_purged_txid = greatest(coalesce(max_purged_txid, v_max), v_max), purged_at = now();
  END IF;
  RETURN v_count;
END
$$;

REVOKE ALL ON FUNCTION crm_sync.capture_row_change() FROM PUBLIC;
REVOKE ALL ON FUNCTION crm_sync.capture_truncate() FROM PUBLIC;
REVOKE ALL ON FUNCTION crm_sync.purge_events(interval) FROM PUBLIC;

-- Capture triggers on every mirrored table.
CREATE TRIGGER crm_sync_capture AFTER INSERT OR UPDATE OR DELETE ON public.catalog_product
  FOR EACH ROW EXECUTE FUNCTION crm_sync.capture_row_change('id');
CREATE TRIGGER crm_sync_capture_truncate AFTER TRUNCATE ON public.catalog_product
  FOR EACH STATEMENT EXECUTE FUNCTION crm_sync.capture_truncate();
CREATE TRIGGER crm_sync_capture AFTER INSERT OR UPDATE OR DELETE ON public.catalog_variant
  FOR EACH ROW EXECUTE FUNCTION crm_sync.capture_row_change('id');
CREATE TRIGGER crm_sync_capture_truncate AFTER TRUNCATE ON public.catalog_variant
  FOR EACH STATEMENT EXECUTE FUNCTION crm_sync.capture_truncate();
CREATE TRIGGER crm_sync_capture AFTER INSERT OR UPDATE OR DELETE ON public.catalog_productimage
  FOR EACH ROW EXECUTE FUNCTION crm_sync.capture_row_change('id');
CREATE TRIGGER crm_sync_capture_truncate AFTER TRUNCATE ON public.catalog_productimage
  FOR EACH STATEMENT EXECUTE FUNCTION crm_sync.capture_truncate();
CREATE TRIGGER crm_sync_capture AFTER INSERT OR UPDATE OR DELETE ON public.commerce_customer
  FOR EACH ROW EXECUTE FUNCTION crm_sync.capture_row_change('id');
CREATE TRIGGER crm_sync_capture_truncate AFTER TRUNCATE ON public.commerce_customer
  FOR EACH STATEMENT EXECUTE FUNCTION crm_sync.capture_truncate();
CREATE TRIGGER crm_sync_capture AFTER INSERT OR UPDATE OR DELETE ON public.commerce_address
  FOR EACH ROW EXECUTE FUNCTION crm_sync.capture_row_change('id');
CREATE TRIGGER crm_sync_capture_truncate AFTER TRUNCATE ON public.commerce_address
  FOR EACH STATEMENT EXECUTE FUNCTION crm_sync.capture_truncate();
CREATE TRIGGER crm_sync_capture AFTER INSERT OR UPDATE OR DELETE ON public.commerce_order
  FOR EACH ROW EXECUTE FUNCTION crm_sync.capture_row_change('id');
CREATE TRIGGER crm_sync_capture_truncate AFTER TRUNCATE ON public.commerce_order
  FOR EACH STATEMENT EXECUTE FUNCTION crm_sync.capture_truncate();
CREATE TRIGGER crm_sync_capture AFTER INSERT OR UPDATE OR DELETE ON public.commerce_orderitem
  FOR EACH ROW EXECUTE FUNCTION crm_sync.capture_row_change('id');
CREATE TRIGGER crm_sync_capture_truncate AFTER TRUNCATE ON public.commerce_orderitem
  FOR EACH STATEMENT EXECUTE FUNCTION crm_sync.capture_truncate();
CREATE TRIGGER crm_sync_capture AFTER INSERT OR UPDATE OR DELETE ON public.commerce_payment
  FOR EACH ROW EXECUTE FUNCTION crm_sync.capture_row_change('id');
CREATE TRIGGER crm_sync_capture_truncate AFTER TRUNCATE ON public.commerce_payment
  FOR EACH STATEMENT EXECUTE FUNCTION crm_sync.capture_truncate();
CREATE TRIGGER crm_sync_capture AFTER INSERT OR UPDATE OR DELETE ON public.commerce_orderevent
  FOR EACH ROW EXECUTE FUNCTION crm_sync.capture_row_change('id');
CREATE TRIGGER crm_sync_capture_truncate AFTER TRUNCATE ON public.commerce_orderevent
  FOR EACH STATEMENT EXECUTE FUNCTION crm_sync.capture_truncate();
CREATE TRIGGER crm_sync_capture AFTER INSERT OR UPDATE OR DELETE ON public.commerce_contactmessage
  FOR EACH ROW EXECUTE FUNCTION crm_sync.capture_row_change('id');
CREATE TRIGGER crm_sync_capture_truncate AFTER TRUNCATE ON public.commerce_contactmessage
  FOR EACH STATEMENT EXECUTE FUNCTION crm_sync.capture_truncate();

-- Read-only consumer role for the central CRM (column-level SELECT = the CRM allow-list).
CREATE ROLE crm_sync_reader LOGIN NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION;
ALTER ROLE crm_sync_reader SET default_transaction_read_only = on;
ALTER ROLE crm_sync_reader SET statement_timeout = '60s';
GRANT CONNECT ON DATABASE neondb TO crm_sync_reader;
GRANT USAGE ON SCHEMA crm_sync, public TO crm_sync_reader;
GRANT SELECT ON crm_sync.change_event, crm_sync.retention_state TO crm_sync_reader;
GRANT SELECT ("id", "handle", "title_ar", "title_en", "description_ar", "description_en", "status", "category", "type", "attributes", "tags", "translation", "customization", "extra", "edited", "deleted_at", "created_at", "updated_at") ON public.catalog_product TO crm_sync_reader;
GRANT SELECT ("id", "product_id", "position", "options", "sku", "price", "inventory", "tracker", "policy", "image", "incomplete") ON public.catalog_variant TO crm_sync_reader;
GRANT SELECT ("id", "product_id", "url", "alt", "position", "kind") ON public.catalog_productimage TO crm_sync_reader;
GRANT SELECT ("id", "email", "first_name", "last_name", "phone", "source", "source_id", "accepts_marketing", "email_verified", "is_active", "created_at", "updated_at") ON public.commerce_customer TO crm_sync_reader;
GRANT SELECT ("id", "customer_id", "name", "phone", "line1", "line2", "city", "governorate", "country", "is_default") ON public.commerce_address TO crm_sync_reader;
GRANT SELECT ("id", "number", "customer_id", "status", "payment_status", "payment_method", "currency", "subtotal", "shipping", "customization_total", "total", "contact", "shipping_address", "notes", "source", "source_id", "placed_at", "created_at", "updated_at") ON public.commerce_order TO crm_sync_reader;
GRANT SELECT ("id", "order_id", "product_id", "variant_id", "title_ar", "title_en", "options", "sku", "quantity", "unit_price", "customization", "customization_charge", "line_total") ON public.commerce_orderitem TO crm_sync_reader;
GRANT SELECT ("id", "order_id", "kind", "status", "method", "amount", "reference", "created_at") ON public.commerce_payment TO crm_sync_reader;
GRANT SELECT ("id", "order_id", "kind", "before", "after", "role", "created_at") ON public.commerce_orderevent TO crm_sync_reader;
GRANT SELECT ("id", "name", "email", "phone", "country", "message", "read", "created_at") ON public.commerce_contactmessage TO crm_sync_reader;

COMMIT;

-- Verification after installation (read-only):
-- SELECT count(*) FROM pg_trigger WHERE tgname LIKE 'crm_sync_capture%'; -- 20
-- SELECT has_table_privilege('crm_sync_reader', 'crm_sync.change_event', 'INSERT');  -- f
