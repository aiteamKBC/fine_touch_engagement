-- =============================================================================================
-- Fine Touch shared CRM — PROPOSED e-commerce database role and privileges
-- Status: PROPOSED, NOT APPLIED. Requires explicit project-owner approval (B035, B036, T022 §8,
-- T023). Revised 2026-12-13 for guest checkout (B036): the website receives customer resolution
-- by phone number only; the previous profile/contact/address/link grants were withdrawn.
-- Contract: crm.contract_version() = 2.4.0 (migrations crm.0002, crm.0004; crm.0005 adds
-- Engagement Center-only historical-import operations and crm.0006 the multi-channel registry,
-- identity review and product catalogue tables (B040/T028), crm.0007 channel provenance, crm.0008 the channel-purchase lifecycle; none of them granted here).
-- ON HOLD since 2026-12-14 (B038): the e-commerce platform becomes the customer system of record;
-- this role is not to be created unless the owner revives the shared-CRM integration.
--
-- Run only after approval, as the CRM schema owner, on the direct (non-pooled) endpoint of the
-- Fine Touch Neon database, in one transaction. No password appears in this file or in Git:
-- the password is set out of band (Part B, last step) and delivered through the secret store.
--
-- Design (least privilege):
--   * crm_ecommerce       NOLOGIN group role that holds the permitted privileges. The CRM
--                         operations recognise callers by membership of this role
--                         (crm._caller_system) and record their writes as source "ecommerce".
--   * ftec_ecommerce_app  LOGIN role used by the e-commerce backend; inherits crm_ecommerce only.
--   * No table, view or sequence privilege anywhere: every read and write goes through the
--     SECURITY DEFINER operations, which validate, normalise, prevent duplicates and audit.
--   * Guest checkout needs exactly one operation: crm.resolve_customer_by_phone, which returns
--     only (customer_id, created) and never reveals or changes an existing customer's profile.
--   * No profile reads, profile updates, contact, address or identity-link operations, lifecycle
--     changes or lead data: those are private CRM information (B036 §11) and need a separate,
--     owner-approved requirement before any grant.
--   * No DELETE, no TRUNCATE, no DDL (no CREATE on any schema), no ownership, no role management,
--     no access to the Engagement Center tables in schema public (employees, MFA, sessions,
--     calls, call outcomes, opportunities, presence, audit) or to any future recordings,
--     transcripts, AI, notes or follow-ups.
-- =============================================================================================

BEGIN;

-- Part A. Group role holding the privileges ---------------------------------------------------
CREATE ROLE crm_ecommerce NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
COMMENT ON ROLE crm_ecommerce IS 'Fine Touch e-commerce access to the shared CRM operations (B035/T022).';

-- Resolve names inside schema crm (no object privilege is implied by USAGE).
GRANT USAGE ON SCHEMA crm TO crm_ecommerce;

-- Guest-checkout operations only: contract check, phone normalisation (to validate input before
-- submitting) and customer resolution. Everything else in schema crm stays Engagement Center
-- only: profile reads (crm.get_customer refuses the website even if granted), contact matching,
-- registration, updates, contacts, addresses, identity links, archive/restore, the lifecycle,
-- internal helpers crm._* and trigger functions crm.tg_*.
GRANT EXECUTE ON FUNCTION
  crm.contract_version(),
  crm.normalize_phone(text),
  crm.resolve_customer_by_phone(text, text, text, text, text, text, text)
TO crm_ecommerce;

-- Part B. Login role for the e-commerce backend -----------------------------------------------
CREATE ROLE ftec_ecommerce_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
  CONNECTION LIMIT 10 PASSWORD NULL;
COMMENT ON ROLE ftec_ecommerce_app IS 'Fine Touch e-commerce backend (shared CRM integration).';
-- Inherit the group's privileges, but never act as the group (SET FALSE) or manage it.
GRANT crm_ecommerce TO ftec_ecommerce_app WITH INHERIT TRUE, SET FALSE, ADMIN FALSE;
-- Safety limits for every session of this role.
ALTER ROLE ftec_ecommerce_app SET search_path = pg_catalog, crm;
ALTER ROLE ftec_ecommerce_app SET statement_timeout = '5s';
ALTER ROLE ftec_ecommerce_app SET lock_timeout = '3s';
ALTER ROLE ftec_ecommerce_app SET idle_in_transaction_session_timeout = '30s';

COMMIT;

-- Last step of Part B (out of band, never committed): set a generated password of at least
-- 32 random characters, e.g. in psql `\password ftec_ecommerce_app`, or create/reset the
-- password in the Neon Console if Neon requires console-managed roles for pooled access
-- (to be confirmed at approval time). Deliver the connection string through the secret store.

-- Part C. OPTIONAL hardening of EXISTING database-wide defaults (separate owner approval) ------
-- These change permissions that exist today for every role, so they are not part of Part A/B.
--   PUBLIC currently has TEMPORARY on the database: any role can create temporary objects. The
--   CRM operations are safe regardless (search_path pins pg_temp last), but removing it is
--   defence in depth. neondb_owner keeps TEMPORARY through its explicit grant.
-- REVOKE TEMPORARY ON DATABASE neondb FROM PUBLIC;
--   PUBLIC currently has USAGE on schema public: object NAMES (not data) of the Engagement Center
--   are visible to any role. Removing it hides them from the e-commerce role.
-- REVOKE USAGE ON SCHEMA public FROM PUBLIC;

-- Part D. Read-only verification after Part A/B (expected results in the comments) -------------
-- SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, rolreplication, rolconnlimit
--   FROM pg_roles WHERE rolname = 'ftec_ecommerce_app';               -- f, f, f, f, f, 10
-- SELECT count(*) FROM information_schema.role_table_grants
--  WHERE grantee IN ('crm_ecommerce', 'ftec_ecommerce_app');           -- 0
-- SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
--  WHERE n.nspname IN ('public', 'crm') AND c.relkind IN ('r', 'v', 'm', 'S', 'p')
--    AND has_table_privilege('ftec_ecommerce_app', c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE');
--                                                                       -- 0 rows
-- SELECT has_schema_privilege('ftec_ecommerce_app', 'crm', 'CREATE');  -- f
-- SELECT has_schema_privilege('ftec_ecommerce_app', 'public', 'CREATE'); -- f
-- SELECT has_function_privilege('ftec_ecommerce_app', 'crm.get_customer(uuid)', 'EXECUTE');  -- f
-- SELECT has_function_privilege('ftec_ecommerce_app', 'crm.advance_lifecycle_stage(uuid, text, text, text, text)', 'EXECUTE'); -- f
-- SELECT has_function_privilege('ftec_ecommerce_app',
--   'crm.resolve_customer_by_phone(text, text, text, text, text, text, text)', 'EXECUTE'); -- t
-- SELECT count(*) FROM pg_proc p WHERE p.pronamespace = 'crm'::regnamespace
--    AND has_function_privilege('ftec_ecommerce_app', p.oid, 'EXECUTE');                -- 3
-- Then, connected AS ftec_ecommerce_app (live login test, only after approval):
-- SELECT crm.contract_version();                                       -- 2.4.0
-- SELECT crm.get_customer('00000000-0000-0000-0000-000000000000');      -- ERROR: permission denied
-- SELECT * FROM crm.customer LIMIT 1;                                  -- ERROR: permission denied
-- SELECT * FROM public.accounts_user LIMIT 1;                          -- ERROR: permission denied
-- SELECT * FROM public.leads_opportunity LIMIT 1;                      -- ERROR: permission denied

-- Part E. Rollback (removes the roles and their privileges; no CRM data is affected) ----------
-- BEGIN;
-- REVOKE crm_ecommerce FROM ftec_ecommerce_app;
-- DROP ROLE ftec_ecommerce_app;
-- REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA crm FROM crm_ecommerce;
-- REVOKE USAGE ON SCHEMA crm FROM crm_ecommerce;
-- DROP ROLE crm_ecommerce;
-- COMMIT;
