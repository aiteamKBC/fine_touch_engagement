# B034 — Cloud-first infrastructure and collaboration model

| Field | Value |
|---|---|
| **ID** | B034 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Approved** |
| **Priority** | P1 |
| **Approval basis** | Owner message of 2026-12-12, “Cloud-First Infrastructure, Neon Integration, Database Engineering & Architecture Review” (development and collaboration model only) |

## 1. Business context
The project started local-first: each developer ran PostgreSQL and Redis in Docker and the application processes on their own machine (T016, Batch 1). Fine Touch wants several people to work on the product together and does not want the system to depend on individual workstations.

## 2. Problem statement
A local-first setup makes every workstation a small server. It needs local Docker, Linux workarounds for Celery on Windows, and per-machine databases that drift apart. It also cannot be shared for review.

## 3. Business objective
- A shared cloud development environment the whole team uses.
- Workstations used only for editing, documentation, Git and review.
- Isolated testing that never touches shared or production data.

## 4. Open question requiring a decision
Should development move from local infrastructure to shared cloud services? *(Answered by the owner on 2026-12-12; see §8.)*

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Local-first (previous model) | No cloud cost; works offline | Each machine is a server; environments drift; Celery unsupported on Windows; nothing shared |
| B. **Cloud-first** (Neon, remote Redis, cloud server, cloud test branch) | Shared, consistent environment; workstations stay simple; closer to production | Needs network; cloud resources and their budget (B017); data-location questions (B016) |
| C. Hybrid (local by default, cloud optional) | Flexible | Two supported setups; silent fallbacks hide misconfiguration |

## 6. Agent recommendation
Not applicable: the owner decided directly (option B).

## 7. Reasoning
Owner decision. It suits a small team (B003) collaborating through GitHub, and removes the Windows/Celery workaround.

## 8. Final owner-approved decision
**Approved 2026-12-12 (source: owner message of that date).** Cloud-first infrastructure supersedes the local-first model:
- **GitHub** is the collaboration platform.
- **Neon PostgreSQL** in a **dedicated Fine Touch project** is the development database. It is not LMS V2 / KBC; B007 is unchanged.
- **Django and the React frontend** run on a **designated cloud server**. **Redis** is remote. **Celery** runs on Linux. **Recording storage** is in the cloud (provider to be decided). **Testing** happens in an isolated cloud environment.
- **Developer machines** are for editing, documentation, Git and review. They are not required to run PostgreSQL, Redis, Celery, Django or frontend dev servers. Docker is acceptable on the server, but not mandatory on workstations.
- **No silent fallback** to local infrastructure when a cloud service is unavailable.
- The approved Django and React technology stack (T001) is **unchanged**.

**Not approved by this decision** (they remain open in their own records): production hosting and data residency (B016), budget and paid resources (B017), recording storage (B024 / T012), Orange connectivity (B018), AI providers (B026 / T013), the cloud server, the remote Redis provider and the Neon test branch (Batch 2).

**Revision 2026-12-12 (source: Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”) — supersedes the conflicting parts above:**
| Item | Detail |
|---|---|
| Previous decision | A dedicated Neon development branch plus a separate isolated Neon test environment; least-privilege roles recommended before Phase 2; cloud server not identified. |
| New decision | The **existing Fine Touch Neon database** is the project's **primary cloud database**. **No additional Neon branches**, no separate test database or project, **no additional PostgreSQL roles** at this stage. The existing database account is **temporarily approved for development and authorised migrations**. Least-privilege roles become a **requirement before production go-live**. The application, Redis and Celery will run on the **existing Fine Touch Linux server** (not accessed or deployed in Phase 2). Local PostgreSQL, SQLite, Redis and Docker are not used. |
| Reason | Owner priority on delivery; avoid additional resources at this stage. |
| Affected components | Test strategy (database tests cannot run in isolation), database access model, deployment plan. |
| Related | T006, T015, T016, T009, T010, T014; Batch 2 decisions 1c, 10, 13, 14. |
| Implications | Database-backed tests stay blocked unless an isolated database is later approved; the shared database is used directly by the application; production go-live requires the role split and a production data decision (B016). |

## 9. Acceptance criteria
- [x] Settings require an explicit environment and refuse to connect to anything but the pinned Neon development endpoint (verified 2026-12-12).
- [x] No local database, Redis or Celery fallback exists in configuration (verified 2026-12-12).
- [x] Foundation migrations applied to the verified Neon development branch (2026-12-12).
- [x] Tests refuse to run against the development database; database tests are reported as blocked until an isolated test branch exists.
- [ ] Cloud server, remote Redis, Neon test branch and CI provisioned (pending Batch 2 / B017).
- [ ] Shared development deployment running on the server.

## 10. Dependencies and related BRDs
- **Depends on:** B007
- **Related:** B003, B014, B016, B017, B024, B026

## 11. Related technical decisions
[T001](../TDR/T001-technology-stack-and-pinned-versions.md), [T006](../TDR/T006-database-architecture-postgresql.md), [T009](../TDR/T009-real-time-communication-django-channels.md), [T010](../TDR/T010-background-processing-celery.md), [T014](../TDR/T014-security-baseline.md), [T015](../TDR/T015-testing-strategy.md), [T016](../TDR/T016-deployment-environments-and-local-development.md), [T018](../TDR/T018-same-origin-frontend-backend-topology.md), [T019](../TDR/T019-django-admin-and-break-glass-administration.md)

## 12. Impact on existing requirements
- Revises T006, T016, T015, T018 and T001 (revision blocks dated 2026-12-12).
- Adds cloud proposals to T009, T010, T014 and T019.
- Adds context notes to B007, B016 and B017.
- Replaces Engineering/LOCAL_DEVELOPMENT.md with Engineering/ENVIRONMENTS.md.
- The local Docker compose stack is superseded (stopped; volumes preserved).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created and Approved | Owner decision recorded from the owner message of 2026-12-12. Supersedes the local-first development model in T016 (Batch 1). |
| 2026-12-12 | Revised | Existing Neon database as primary; no extra branches/roles; existing Linux server (Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”). |

## 14. Implementation and verification status
**Partially implemented (2026-12-12):**
- Done: Neon development database connected and verified; foundation migrations applied; configuration made cloud-only with explicit environment selection; local containers stopped.
- Waiting for prerequisites: the cloud server, remote Redis, Neon test branch, CI and recording storage.
