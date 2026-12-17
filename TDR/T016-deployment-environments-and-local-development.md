# T016 — Deployment, environments and cloud-first development

| Field | Value |
|---|---|
| **ID** | T016 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Accepted** |
| **Approved by owner** | Yes — 2026-12-12 |

## 1. Technical context
Owner adopted a cloud-first strategy on 2026-12-12 (B034), superseding the local-first development model approved in Batch 1. Production hosting is **undecided** (B016).

## 2. Problem being addressed
Reproducible local development now; production later.

## 3. Architectural constraints
No paid resources; no deployment; no production connections.

## 4. Available alternatives
- Everything in Docker Compose vs **services in Docker, apps native with hot reload** vs everything native.

## 5. Recommended solution
**Local (proposed):** Docker Compose for PostgreSQL 18 and Redis 8 only, bound to `127.0.0.1`. Backend (Daphne/`runserver`), Celery and Vite run natively for fast reload. Optional full-stack compose profile. **Production: blocked** on B016/B017. Preliminary shape: one host, reverse proxy (TLS) → Daphne + Celery worker/beat + PostgreSQL + Redis, all containerised.

## 6. Reasoning and trade-offs
Fast developer loop and isolated services.

## 7. Approved technical decision
**Original decision (Accepted 2026-12-12, Batch 1) — superseded for development by the cloud-first revision below:** local development only: isolated PostgreSQL and Redis in Docker, bound to localhost, with a project-specific compose project/volumes/network; application processes run locally with fast reload; any Celery worker must use a supported runtime (Celery does not officially support Windows), so a worker would run in a Linux container.
**Production deployment remains Blocked** on B016/B017.

#### Revision 2026-12-12 — cloud-first infrastructure ([B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md))
| Item | Detail |
|---|---|
| Previous decision | Local development only: PostgreSQL and Redis in Docker bound to localhost (compose project `finetouch-ec`); backend, Celery and Vite run natively on the workstation; production Blocked. |
| New decision | **Cloud-first.** Shared cloud services are the normal workflow: Neon PostgreSQL (development project), remote Redis (provider Open), Celery workers on Linux, Django (Daphne) and the built React app on a **designated cloud server** (not yet identified), cloud recording storage (provider Open), and an **isolated cloud test environment** (Neon test branch, not yet created). Developer machines are used for editing, documentation, Git and review only; they are **not required** to run PostgreSQL, Redis, Celery, Django or a frontend dev server. Docker is allowed on the server, not required on workstations. GitHub is the collaboration platform. Environment selection is explicit (`DJANGO_SETTINGS_MODULE` must be set; no default). Unavailable cloud services fail loudly; nothing falls back to local infrastructure. **Production hosting, data residency, recording storage, Orange connectivity and AI providers remain undecided** (B016, B017, B018, B024, B026). |
| Date | 2026-12-12 |
| Reason | Owner message of 2026-12-12, “Cloud-First Infrastructure, Neon Integration, Database Engineering & Architecture Review”: cloud-first replaces local-first; developer machines are for editing, documentation, Git and review only. |
| Affected components | Settings modules (`local.py` removed, `development.py` added), `manage.py`, `config/asgi.py`, `config/celery.py`, `vite.config.ts`, `docker-compose.yml` (marked superseded), `.env.example`, Engineering/ENVIRONMENTS.md (replaces LOCAL_DEVELOPMENT.md). |
| Related BRDs / TDRs | [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md), B003, B014, B016, B017; T001, T006, T009, T010, T014, T015, T018. |
| Migration / implementation implications | Local containers `finetouch-ec-postgres-1` / `finetouch-ec-redis-1` stopped 2026-12-12; volumes `finetouch-ec_pgdata` / `finetouch-ec_redisdata` preserved until the owner decides (Batch 2 decision 16). Prerequisites not yet available: cloud server, remote Redis, Neon test branch, CI, deployment pipeline (Batch 2 decisions 10, 13, 14). No deployment performed. |
| Approval status | Owner decision for the development and collaboration model (Accepted). Production deployment remains **Blocked** (B016/B017). |

#### Revision 2026-12-12 — existing Linux server (Final Owner Authorization: Execute Phase 2)
| Item | Detail |
|---|---|
| Previous decision | A designated cloud server, not yet identified. |
| New decision | The application, Redis and Celery will be hosted on Fine Touch's **existing Linux server**. It was not accessed and nothing was deployed in Phase 2. |
| Date | 2026-12-12 |
| Reason | Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”. |
| Implications | Deployment design (reverse proxy, processes, secrets) is the next infrastructure step and needs server access authorisation. |

## 8. Security implications
Services not exposed beyond localhost; dev credentials local only.

## 9. Performance implications
N/A.

## 10. Maintainability and scalability implications
Compose file documents dependencies.

## 11. Related BRDs
[B003](../BRDs/B003-initial-scale-three-agents-and-one-super-admin-with-future-s.md), [B014](../BRDs/B014-remote-access-restrictions.md), [B016](../BRDs/B016-hosting-location-data-residency-and-regulatory-compliance.md), [B017](../BRDs/B017-infrastructure-budget-and-paid-service-approval.md), [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md)

## 12. Related TDRs
[T001](./T001-technology-stack-and-pinned-versions.md), [T018](./T018-same-origin-frontend-backend-topology.md)

## 13. Impacted components
docker-compose.yml, docs.

## 14. Risks and limitations
Redis 8 licence (AGPLv3/SSPL/RSAL tri-licence) is fine for internal unmodified use. Valkey (BSD) is a drop-in alternative if legal prefers it.

## 15. Implementation and verification considerations
**Stage B (2026-12-12):** Local scope implemented: compose project `finetouch-ec` (postgres:18.7, redis:8.12.2-alpine), localhost-only ports 54318/63790, `restart: "no"`, init script for least-privilege role. Production remains Blocked.

**Cloud-first revision (2026-12-12):** Neon development database connected and migrated; Redis/Celery/Channels disabled with warning `core.W001` until `FTEC_REDIS_URL` is provisioned; tests requiring a database are **blocked** until `FTEC_TEST_DATABASE_URL` points to an isolated Neon branch; the Vite dev server refuses to start without an explicit `FTEC_DEV_BACKEND_URL`. Local compose stack stopped; volumes kept. See Engineering/ENVIRONMENTS.md.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Owner approval (Batch 1). Local-development scope approved. Production still blocked. | Accepted |
| 2026-12-12 | Foundation implementation recorded | Accepted |
| 2026-12-12 | Revised: cloud-first development and collaboration model (B034). Previous: local Docker services + native app processes. Title updated. | Accepted (production Blocked) |
| 2026-12-12 | Revised: existing Linux server designated | Accepted (deployment pending) |
| 2026-12-14 | Revised: production settings module `config.settings.production` and VPS deployment configuration (`deploy/`: nginx, Daphne, Celery worker and beat, Redis on the VPS, read-only pre-flight). Owner prompt "Final Pre-Deployment Preparation": deployment by the designated engineer to the existing VPS against the existing Neon database; Redis, WebSockets and workers on the VPS. Previous: production settings not created (B016/B017). The VPS is not approved for telephone media or recordings. Not deployed. | Accepted (deployment pending) |

