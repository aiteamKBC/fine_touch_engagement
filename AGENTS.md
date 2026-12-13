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
**Phase 2 (identity and access) implemented on 2026-12-12; final-review fixes applied the same day, and the first Super Admin invitation was issued for owner acceptance testing.** A temporary local preview (Django and Vite dev servers on loopback against the primary Neon database) is owner-authorised for that acceptance testing only (Engineering/ENVIRONMENTS.md §5a); it does not authorise other local infrastructure. Batch 2 is decided ([BRDs/DECISION_QUEUE.md](BRDs/DECISION_QUEUE.md)). **Phase 3A (operations overview, agent workspace, presence, call history and a simulated telephony provider) was implemented on 2026-12-12 at the owner's request** ([TDR/T021](TDR/T021-simulated-telephony-presence-and-call-operations.md)). Do not start Phase 3B or any other feature (real telephony, Orange, recordings, transcription, AI, CRM, WhatsApp, further dashboards). Do not create other tables from the proposed ERD, and do not deploy to the Linux server, until the owner explicitly authorises it.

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
