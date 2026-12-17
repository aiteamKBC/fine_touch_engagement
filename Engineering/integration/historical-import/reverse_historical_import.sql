-- Reverse the historical import (B039 / T027). OWNER APPROVAL REQUIRED BEFORE USE.
--
-- Removes every row written by the historical import: the whole `sales_history` content and the
-- CRM customers the import created (source_system 'historical_import', source_reference
-- 'sales_history:…') with their contact points, lifecycle history, audit events and idempotency
-- records. Run as the schema owner, in ONE transaction. The delete guards are disabled only inside
-- this transaction and re-enabled before COMMIT.
--
-- Stops by itself (foreign-key error, nothing changed) if an imported customer has since been
-- used by a call outcome or an opportunity: such a customer is no longer import-only and must be
-- decided case by case.
--
-- Afterwards the schema can be removed with "migrate sales_history zero", then "migrate crm 0004".
-- Rehearsed inside a rolled-back transaction on 2026-12-15 (.local/phase1-import/rehearsal.json).

BEGIN;

-- Check foreign keys per statement: an imported customer still referenced elsewhere stops the
-- script at that DELETE, and no deferred check is left pending before the triggers are altered.
SET CONSTRAINTS ALL IMMEDIATE;

ALTER TABLE sales_history.sale DISABLE TRIGGER USER;
ALTER TABLE sales_history.source_row DISABLE TRIGGER USER;
ALTER TABLE crm.customer DISABLE TRIGGER USER;
ALTER TABLE crm.contact_point DISABLE TRIGGER USER;
ALTER TABLE crm.lifecycle_transition DISABLE TRIGGER USER;
ALTER TABLE crm.customer_event DISABLE TRIGGER USER;

CREATE TEMP TABLE ftec_imported_customer ON COMMIT DROP AS
  SELECT id FROM crm.customer
   WHERE source_system = 'historical_import' AND source_reference LIKE 'sales_history:%';

DELETE FROM sales_history.reconciliation_line;
DELETE FROM sales_history.sale;
DELETE FROM sales_history.source_row;
DELETE FROM sales_history.source_file;
DELETE FROM sales_history.import_batch;

DELETE FROM crm.customer_event WHERE customer_id IN (SELECT id FROM ftec_imported_customer)
   OR entity_id IN (SELECT id FROM ftec_imported_customer)
   OR entity_id IN (SELECT id FROM crm.contact_point
                     WHERE customer_id IN (SELECT id FROM ftec_imported_customer));
DELETE FROM crm.lifecycle_transition WHERE customer_id IN (SELECT id FROM ftec_imported_customer);
DELETE FROM crm.idempotency_record WHERE customer_id IN (SELECT id FROM ftec_imported_customer);
DELETE FROM crm.contact_point WHERE customer_id IN (SELECT id FROM ftec_imported_customer);
DELETE FROM crm.customer WHERE id IN (SELECT id FROM ftec_imported_customer);

ALTER TABLE crm.customer_event ENABLE TRIGGER USER;
ALTER TABLE crm.lifecycle_transition ENABLE TRIGGER USER;
ALTER TABLE crm.contact_point ENABLE TRIGGER USER;
ALTER TABLE crm.customer ENABLE TRIGGER USER;
ALTER TABLE sales_history.source_row ENABLE TRIGGER USER;
ALTER TABLE sales_history.sale ENABLE TRIGGER USER;

COMMIT;
