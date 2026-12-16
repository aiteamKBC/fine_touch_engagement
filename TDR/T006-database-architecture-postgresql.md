# T006 — Database architecture (PostgreSQL)

| Field | Value |
|---|---|
| **ID** | T006 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Implemented** |
| **Approved by owner** | Yes — 2026-12-12 |

## 1. Technical context
Independent PostgreSQL database (B007). Django-managed migrations.

## 2. Problem being addressed
Choose the version, key strategy, time handling and migration discipline.

## 3. Architectural constraints
Never connect to LMS/KBC databases, unrelated Neon projects or production databases. Only the dedicated Fine Touch Neon project designated for development may be used (B034). No tables for unapproved features.

## 4. Available alternatives
- Integer PKs vs **UUIDv7 PKs** (time-ordered, index-friendly, cannot be guessed; Python 3.14 `uuid.uuid7()`).
- PostgreSQL 17 vs **18**.

## 5. Recommended solution
PostgreSQL 18 (Docker locally) in a dedicated database `finetouch_ec` with a dedicated least-privilege role. UUIDv7 primary keys for domain entities. `USE_TZ=True`, timestamps stored in UTC. Uniqueness and checks enforced by DB constraints. One migration history; data migrations are reviewed; migrations are never edited after they are shared.

## 6. Reasoning and trade-offs
UUIDv7 avoids exposing record counts and IDs that can be enumerated, without the index fragmentation of UUIDv4.

## 7. Approved technical decision
**Original decision (Accepted 2026-12-12, Batch 1) — hosting part superseded by the cloud-first revision below:** PostgreSQL 18, dedicated isolated local database and least-privilege role, UUIDv7 primary keys, UTC storage (`USE_TZ=True`), Django-managed migrations, DB constraints for invariants.

#### Revision 2026-12-12 — cloud-first infrastructure ([B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md))
| Item | Detail |
|---|---|
| Previous decision | PostgreSQL 18 in a dedicated, isolated **local Docker** database (`finetouch_ec`) with a local least-privilege role (`finetouch_app`); “never connect to Neon”. |
| New decision | **Development database = a dedicated Fine Touch Neon PostgreSQL 18 project** (not LMS V2 / KBC; B007 still applies). Application traffic uses the **pooled** endpoint; migrations use the **direct** endpoint with `FTEC_DATABASE_ACCESS=migration`. TLS is mandatory (`sslmode=require` minimum, `channel_binding=require`; `verify-full` on the Linux server). The configured endpoint is pinned and verified (project, branch and endpoint IDs) before any migration. There is no fallback to local PostgreSQL or SQLite. Conventions (UUIDv7, UTC, constraints) are unchanged. Least-privilege role split (`ftec_migrator` / `ftec_app` / `ftec_readonly`) is **recommended, not created** (Batch 2 decision 1c). |
| Date | 2026-12-12 |
| Reason | Owner message of 2026-12-12, “Cloud-First Infrastructure, Neon Integration, Database Engineering & Architecture Review”: cloud-first replaces local-first; developer machines are for editing, documentation, Git and review only. |
| Affected components | `backend/config/env.py`, `config/settings/{base,development,test}.py`, `apps/core/database_target.py`, the `migrate` and `verify_database_target` commands, `.env`/`.env.example`, Engineering/database.md. |
| Related BRDs / TDRs | B007, B016 (Open), B017 (Open), [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md); T014, T015, T016, [T020](./T020-transactional-integrity-idempotency-and-asynchronous-processing.md). |
| Migration / implementation implications | Stage B foundation migrations (16) were applied to the verified Neon development branch on 2026-12-12 (evidence: Engineering/schema/foundation.md §5). Local Docker data was **not** copied. Production database location remains Open (B016). |
| Approval status | Owner decision (cloud-first, Neon development database). Production hosting/residency not approved. |

#### Revision 2026-12-12 — existing Neon database and account (Final Owner Authorization: Execute Phase 2)
| Item | Detail |
|---|---|
| Previous decision | Dedicated development branch; least-privilege roles recommended before Phase 2. |
| New decision | The existing Fine Touch Neon database is the primary cloud database; the existing account is temporarily approved for development and authorised migrations; no additional roles or branches now. **Least-privilege roles (`ftec_migrator`/`ftec_app`/`ftec_readonly`) are required before production go-live.** |
| Date | 2026-12-12 |
| Reason | Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”. |
| Affected components | Database access, migration procedure, audit append-only enforcement (application-level until roles exist). |
| Related | B034, B015, B016; T014, T015. |
| Implications | Phase 2 migrations accounts.0002–0003 and audit.0001 applied 2026-12-12. |
| Approval status | Owner decision (Accepted). |

## 8. Security implications
Separate DB credentials per environment, only in env vars. TLS to the DB in production.

## 9. Performance implications
Time-ordered UUIDs keep B-tree inserts sequential.

## 10. Maintainability and scalability implications
Schema documented in DATABASE_SCHEMA.md and kept in sync with migrations.

## 11. Related BRDs
[B007](../BRDs/B007-independence-from-lms-v2-and-kbc-assets.md), [B010](../BRDs/B010-business-time-zone-working-hours-and-holiday-calendar.md), [B015](../BRDs/B015-audit-log-scope-retention-and-access.md), [B025](../BRDs/B025-data-retention-and-deletion-periods.md), [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md)

## 12. Related TDRs
[T002](./T002-modular-monolith-architecture.md), [T016](./T016-deployment-environments-and-local-development.md)

## 13. Impacted components
All models.

## 14. Risks and limitations
UUIDv7 requires Python ≥3.14 (pinned in T001).

## 15. Implementation and verification considerations
**Implemented 2026-12-12:** PostgreSQL 18.7 container; `finetouch_app` least-privilege role owns `finetouch_ec`; UUIDv7 PK on `accounts_user`; UTC storage; DB constraints (lowercase email, language CHECK); `makemigrations --check` clean. Tests run against a throwaway `test_finetouch_ec` database.

**Cloud-first revision implemented 2026-12-12:** settings read `FTEC_DATABASE_URL` (pooled) / `FTEC_DATABASE_MIGRATION_URL` (direct); host must be `*.neon.tech` and the endpoint must match `FTEC_DATABASE_NEON_ENDPOINT_ID`; `migrate` refuses pooled access and verifies `neon.project_id` / `neon.branch_id` / `neon.endpoint_id` over SQL first. Migrations applied: 16 × OK; `migrate --check` and `makemigrations --check` clean. The local Docker database is retired (stopped, volume preserved).

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Owner approval (Batch 1). Approved as recommended. | Accepted |
| 2026-12-12 | Stage B: foundation conventions implemented | Implemented |
| 2026-12-12 | Revised: cloud-first; Neon development database (B034). Previous: local Docker PostgreSQL. | Implemented |
| 2026-12-12 | Revised: existing database and account approved for development; roles before go-live | Implemented |
| 2026-12-13 | Extended (owner decision B035, recorded in T022): a second schema `crm` for the shared customer master, created by Django migrations; schema-qualified tables; PL/pgSQL operations and triggers allowed there through reviewed `RunSQL`. Previous: schema `public` only. | Implemented |

