# AGENTS.md — Operating Contract for Coding Agents

These rules apply to **every** human or AI agent working in this repository. They are mandatory. Changes to this file need project-owner approval.

## 1. Before any task
1. Read [BRDs/INDEX.md](BRDs/INDEX.md) and [TDR/INDEX.md](TDR/INDEX.md).
2. Read the relevant documents in [Engineering/](Engineering/INDEX.md): at least ARCHITECTURE.md and ENVIRONMENTS.md, and database.md (with the relevant `schema/` document), API_CONTRACTS.md or SECURITY.md when the task touches those areas.
3. List the **Approved** BRDs and **Accepted** TDRs that govern the task.
4. Identify conflicts, open or blocked dependencies, and missing decisions **before editing code**. If the task depends on anything not Approved/Accepted, stop and ask.

## 2. Decisions
- Never implement a decision that is Open, Blocked, Proposed, Rejected or unapproved.
- Never mark a BRD Approved or a TDR Accepted without explicit project-owner approval. Record the date and source.
- Never silently change an approved decision. Report the impact and request a decision first.
- To make an architectural change, document it as a new or revised TDR **before** implementing it.
- IDs are permanent and never reused. A replaced decision becomes **Superseded**, with cross-references in both directions.
- Revisions keep the previous decision in the revision history, with an ISO date (YYYY-MM-DD) and the reason.
- A new dependency (Python or npm) needs a TDR entry and owner approval. Do not substitute technologies. Next.js, Prisma, Node.js backend services and Server Actions are prohibited unless a TDR explicitly approves them.

## 3. Architecture boundaries
- Modular monolith (T002) and layered direction (T003): Presentation → API client → API/Server → Services → Data access → Database.
- No business logic in DRF views or React components. No DB access from the frontend.
- Modules interact only through each other's `services` and `selectors`.
- Provider-specific code (telephony, AI, storage, WhatsApp, n8n, email) lives only in adapters behind ports.
- Backend validation is authoritative, even when Zod has already validated the input.

## 4. Keep documentation in sync
In the **same change** as the code:
- Update Engineering/database.md and the relevant Engineering/schema/ document for any model or migration change, and API_CONTRACTS.md for any endpoint change. DATABASE_SCHEMA.md is a pointer only.
- Update the implementation/verification status of the governing BRDs and TDRs and their indexes.
- Keep the "Proposed / Approved / Implemented" labels accurate.

## 5. Safety and scope
- Work only inside this workspace. Preserve existing and unrelated files.
- Do not access or modify LMS V2. Do not reuse KBC code, credentials, infrastructure or databases.
- Do not connect to production databases, unrelated Neon projects, or LMS V2 / KBC databases.
- The only permitted database is the **existing Fine Touch Neon database**, the project's primary cloud database (B034, revised 2026-12-12). Its connection is pinned in `.env`, and the existing account is temporarily approved for development and authorised migrations. Write to it only when the task authorises it: schema changes only through the guarded migration procedure (Engineering/ENVIRONMENTS.md §4). Never introduce real customer data. **Never run tests that can create, flush or delete data against it.** Do not create Neon branches or database roles without owner approval.
- Cloud-first (B034): do not start local replacements (local PostgreSQL, Redis, Celery or servers) when a cloud service is missing, and never add a silent fallback. Report the missing prerequisite instead.
- Do not provision paid resources, place real phone calls, or call external AI APIs.
- Do not implement unverified Orange-specific integrations.
- Do not change system-wide configuration or unrelated services.
- Never commit secrets. `.env` is git-ignored.
- Do not commit, push, merge, rebase, switch branches, publish or deploy unless the owner explicitly instructs it for that task.
- If a task needs more permissions, external resources or scope, **stop and request approval**.

## 6. Reporting (every task)
End every task with:
1. The governing BRDs/TDRs.
2. Files created, modified or deleted.
3. Tests run, with actual results (failures reported as failures).
4. Documentation and index updates made.
5. A scope-compliance statement, plus any deviations or new open questions.

## 7. Current phase
**Phase 2 (identity and access) implemented on 2026-12-12; final-review fixes applied the same day, and the first Super Admin invitation was issued for owner acceptance testing.** A temporary local preview (Django and Vite dev servers on loopback against the primary Neon database) is owner-authorised for that acceptance testing only (Engineering/ENVIRONMENTS.md §5a); it does not authorise other local infrastructure. Batch 2 is decided ([BRDs/DECISION_QUEUE.md](BRDs/DECISION_QUEUE.md)). **Phase 3A (operations overview, agent workspace, presence, call history and a simulated telephony provider) was implemented on 2026-12-12 at the owner's request** ([TDR/T021](TDR/T021-simulated-telephony-presence-and-call-operations.md)). **Phase 4A (shared CRM database and backend foundation) was implemented on 2026-12-13 at the owner's request:** the shared customer master in schema `crm` ([B035](BRDs/B035-shared-customer-master-crm-for-engagement-center-and-e-commerce.md), [T022](TDR/T022-shared-crm-schema-and-database-integration-contract.md)), then one customer per phone number, guest-checkout resolution, the commercial lifecycle, lead opportunities and agent call outcomes ([B036](BRDs/B036-guest-checkout-identity-customer-lifecycle-and-lead-capture.md), [T023](TDR/T023-guest-checkout-resolution-customer-lifecycle-and-call-outcomes.md)); this AGENTS.md update was owner-authorised for that scope. The external website database role and its credentials are **Proposed only**: do not create them without separate owner approval. **Pre-telecom implementation (2026-12-14, owner prompt "Pre-Telecom Integration Implementation" with the clarification "Real Production System, Not a Simulation Product"):** customer and sales ownership moved to the e-commerce platform ([B038](BRDs/B038-e-commerce-platform-as-customer-and-sales-system-of-record.md)); the historical-sales import (B037, T024) was superseded and parked that day (the parked copy in `backend/parked/historical_sales/` stays reference-only: never apply or run anything from it). Queue and routing, after-call work, DTMF, transfer, callbacks and follow-ups, the provider boundary v2 with signed event intake, real-time hints, maintenance, diagnostics, browser audio readiness and the customer-directory boundary were implemented ([T025](TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md)); recording, processing and quality evaluation exist as a **switched-off foundation** ([T026](TDR/T026-recording-processing-and-quality-evaluation-foundation.md)). The simulated provider is a test adapter only, never a second implementation. Do not build a real provider adapter, enable recording, storage or any transcription/AI engine, or expose the provider event endpoint in production until the owner approves the provider contract, B024, B025, B026 and B016. Do not start the CRM frontend or any other feature (real telephony, Orange or other carriers, WhatsApp, order/product/payment/invoice management, OTP or website authentication, further historical imports, the e-commerce integration). Do not create test or real customers, leads, calls or recordings in the shared database (the historical import below is the only authorised exception). Do not create other tables from the proposed ERD, and do not deploy to the Linux server, until the owner explicitly authorises it.

**Phase 1 central CRM — historical import (completed 2026-12-15, owner prompts "Phase 1: Historical Data Import and Central CRM Database Foundation", "Final Historical Data Source Confirmation" and "Phase 1 — Final Closeout"; this AGENTS.md update owner-authorised by the closeout):** the Engagement Center database is the **central CRM** ([B039](BRDs/B039-central-crm-database-and-historical-customer-and-sales-import.md), [T027](TDR/T027-central-crm-historical-import-and-synchronisation-architecture.md); B038 superseded for historical data only). `apps.sales_history` is installed; migrations `crm.0005`, `sales_history.0001` and `sales_history.0002` are applied; import batch `01a2792b-…` created 524 customers and 555 historical sales and holds 179 rows for review ([Engineering/schema/sales-history.md](Engineering/schema/sales-history.md)). Do not repeat the import, run another rehearsal, or modify or delete imported records or the 179 held rows (kept for a future Super Admin review); the reversal script needs explicit owner approval. Synchronisation with the e-commerce and product-catalogue databases is **direction only** (selective two-way, decided in Phase 2 after investigating the three databases; [Engineering/integration/central-crm-synchronization.md](Engineering/integration/central-crm-synchronization.md)): the Phase 2 investigation was completed on 2026-12-15 (B040, T028).

**Phase 3 central CRM — database implementation (2026-12-15, owner prompt "Phase 3 — Central CRM Database Implementation"; this AGENTS.md update owner-authorised by that prompt):** [B040](BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md) is **Approved** and [T028](TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md) **Accepted**, with the owner's decisions D2–D16 recorded in B040. Both sales channels (**Kent WNL** `kent_wnl`, **Kent Fine Touch** `kent_fine_touch`) are permanent. Migrations `crm.0006` (source registry, identity review, master catalogue, status map, confirmed test records; contract 2.2.0), `channel_sync.0001` (schema `sync`), `channel_mirror.0001`/`0002` (schemas `src_kent_fine_touch`, `src_kent_wnl`), `leads.0003` and `unified.0001` (schema `unified`, 14 views) are applied to the central CRM database only; the imported records and the 179 held rows are unchanged ([Engineering/schema/central-crm-master-model.md](Engineering/schema/central-crm-master-model.md)). Migration M7 (database roles and grants) is deferred pending owner approval of roles. The channel mirrors are **empty** and synchronisation is **not started**. Synchronisation uses channel-side triggers writing to a durable change log ([Engineering/integration/channel-change-capture/](Engineering/integration/channel-change-capture/README.md)); the capture SQL is **prepared only**. External databases remain **read-only**: do not install triggers, functions, schemas or roles in either channel database, modify their records, start synchronisation, perform the initial snapshot/import, build the synchronisation worker or the CRM frontend, or repeat the historical import, until the owner separately authorises each step.

**Integrated CRM implementation (2026-12-15, owner prompt "Fine Touch Engagement Center — Integrated CRM Implementation" and its continuation; this AGENTS.md update owner-authorised by that prompt):** this supersedes the Phase 3 paragraph above only where it forbade the initial snapshot, the synchronisation worker and the CRM frontend. Migrations `crm.0007`, `unified.0002`, `business.0001` and `business.0002` are applied to the central CRM database. The **one-time** initial snapshot of both channels was taken through the existing connections in enforced read-only transactions (Kent Fine Touch 2,739 rows, Kent WNL 1,701); identity resolution created 1 customer and queued 6 reviews; 6 product suggestions await staff confirmation. The synchronisation engine (`apps.channel_sync`), the business API (`/api/v1/crm/`, permissions `business.*`: agents customers and catalogue without sales amounts, Super Admins everything) and the bilingual CRM screens with the Global Channel Selector are implemented ([checkpoint](Engineering/integration/central-crm-integrated-implementation-checkpoint.md)). Still **not authorised**: any write to either channel database, installing change capture, functions, schemas or roles there, recurring synchronisation (it refuses owner credentials and needs the reader roles, E1), outbound customer delivery, repeating the snapshot through the owner connections or the historical import, modifying historical records or the 179 held rows, and destructive or data-creating tests against the shared database. M7 CRM roles are deferred (no consumer yet). Assignment of quotation requests waits for an approved rule; retention of mirrored personal data (D9, B025) is open.

**Production status (owner confirmation 2026-12-18, prompt "Final Remediation and Deployment Readiness"; factual update authorised by that prompt):** the installation of channel-side change capture recorded on 2026-12-16 was owner-authorised. On 2026-12-17 the owner deployed commit `ab2a362` on `main` to production, applied `business.0003` and `crm.0008`, restarted the backend and verified `auth/session/` (HTTP 200). Redis and a Celery worker run on the production server. This changes no restriction above: continuous synchronisation, processing pending channel events, outbound delivery, lifecycle activation, further migrations and any production write still need separate owner authorisation.

## 8. Project mechanics
- Environments, setup, migration procedure and quality commands: [Engineering/ENVIRONMENTS.md](Engineering/ENVIRONMENTS.md). Run all checks that can run before reporting.
- Workstations are for editing, documentation, Git and review. Environment selection is explicit (`DJANGO_SETTINGS_MODULE`). Use `FTEC_DATABASE_ACCESS=migration` only for `migrate`.
- Tests: `config.settings.test` only. There is no isolated test database (owner decision 2026-12-12), so run `--exclude-tag=cloud` and report the database tests as **BLOCKED**, not passed. Use read-only schema verification for database changes.
- Local tooling, scratch files and verification artifacts go in `.local/` (git-ignored), never outside the workspace.
- The local Docker stack (compose project `finetouch-ec`) is superseded and stopped. Do not restart it as a workaround, and do not delete its volumes without owner approval. Never touch other Docker resources.
- Celery workers must not run natively on Windows (unsupported). See T010.

## 9. User-facing language
- All user-facing text (current and future) uses professional business terminology, in matching Arabic and English translations. Legitimate business and security terms are fine.
- Never put development phases, milestones, BRD/TDR IDs, roadmap promises, implementation notes or internal engineering jargon in the application interface. These belong in `Engineering/` documents and code comments.
- Technical diagnostics stay on the System status page, which is restricted to MFA-verified Super Admins, and out of employee-facing screens. Copy shown to a role must not advertise features that role cannot use.
- Rules and examples: [Engineering/BRAND.md](Engineering/BRAND.md) §4a. (Added 2026-12-12 at the owner's request.)
