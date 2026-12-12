# Fine Touch Engagement Center

An independent, custom engagement centre (call centre and customer engagement platform) for **Fine Touch**, an Egyptian company selling office furniture and wood products. Initial users are three call-centre agents and one Super Admin, working from the office or remotely, with browser-based calling.

> **Status (2026-12-12):** **Phase 2 (identity and access) is implemented and waiting for owner review.** It covers sign-in, mandatory Super Admin MFA, single active session, lockout, invitations, password recovery, Super Admin user management, the audit log and the agent workspace shell. The schema is migrated on the Fine Touch Neon database. Not deployed. No telephony, CRM, WhatsApp or AI features exist. First Super Admin: [Engineering/ENVIRONMENTS.md §5a](Engineering/ENVIRONMENTS.md).

## Documentation map
| Location | Contents |
|---|---|
| [AGENTS.md](AGENTS.md) | Mandatory operating rules for every coding agent |
| [BRDs/](BRDs/INDEX.md) | Business requirements and decisions (B001…) |
| [BRDs/DECISION_QUEUE.md](BRDs/DECISION_QUEUE.md) | Prioritised decision batches waiting for the owner |
| [TDR/](TDR/INDEX.md) | Technical decision records (T001…) |
| [Engineering/](Engineering/INDEX.md) | Architecture, database design (database.md + schema/), API contracts, security, dependencies, environments |

All documentation is living, version-controlled Markdown. Decisions are never overwritten silently (see AGENTS.md).

## Technology stack (approved 2026-12-12 — T001)
Python 3.14 · Django 6.1 · DRF 3.18 · Channels 4.3 (Daphne) · Celery 5.7 · PostgreSQL 18 · Redis 8 — React 19 · TypeScript 6.0 · Vite 8 · React Router 8 (SPA mode) · Tailwind CSS 4 · Radix UI · Lucide · TanStack Query · Zod · i18next — Neon PostgreSQL (development) and cloud services; Docker optional (server only). Modular monolith with a layered architecture. Arabic-first with English, RTL/LTR. Exact versions: [Engineering/DEPENDENCIES.md](Engineering/DEPENDENCIES.md).

## Phase roadmap
1. **Phase 1:** Governance ✅ → Foundation ✅ (approved B008)
2. **Phase 2:** Identity and access ✅ implemented 2026-12-12 (awaiting owner review)
3. **Phase 3:** Telephony pilot (approved order; blocked on Orange details, B018)
4. Later phases (recording/AI, CRM/WhatsApp/analytics): proposed only

## Repository layout
```
backend/      Django project (config/, apps/core, apps/accounts, requirements/)
frontend/     React SPA (src/app, pages, components, features, lib, i18n)
docker/       superseded local-stack init scripts (kept for reference)
BRDs/ TDR/ Engineering/   governance and engineering documentation
```

## Environments and development
See **[Engineering/ENVIRONMENTS.md](Engineering/ENVIRONMENTS.md)**.

- **Cloud-first:** shared development runs on cloud services (Neon PostgreSQL, remote Redis, a designated cloud server). The server and Redis are not provisioned yet.
- **Workstations** are for editing, documentation, Git and review, plus offline checks (`manage.py test --exclude-tag=cloud`, frontend checks). They do not need Docker or local databases.
- **No silent fallback:** a missing cloud service is reported, not replaced locally.

## Independence
This project shares no code, credentials, databases or infrastructure with LMS V2 or KBC systems (B007).
