# T015 — Testing strategy

| Field | Value |
|---|---|
| **ID** | T015 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Implemented** |
| **Approved by owner** | Yes — 2026-12-12 |

## 1. Technical context
Every change must report test results (AGENTS.md).

## 2. Problem being addressed
Choose tools and layers without unnecessary dependencies.

## 3. Architectural constraints
Tests must be isolated: no external services, no real calls or AI, and **never** the shared development or production database (B034).

## 4. Available alternatives
- Backend: Django's built-in test runner vs pytest + pytest-django (pytest-django 4.14 declares support up to Django 6.0 only).
- Frontend: **Vitest + React Testing Library**; Playwright E2E later.

## 5. Recommended solution
Backend: Django test runner (no extra dependency) against a disposable PostgreSQL test DB in Docker. Frontend: Vitest + @testing-library/react + jsdom (**new dev dependencies; approval needed**). E2E (Playwright) proposed from Phase 2. Fakes for all provider ports.

## 6. Reasoning and trade-offs
Minimal dependencies with full coverage of the foundation.

## 7. Approved technical decision
**Original decision (Accepted 2026-12-12, Batch 1) — test-resource part superseded by the cloud-first revision below:** Django's built-in test runner; Vitest + Testing Library; isolated local test resources; linting (Ruff, ESLint), formatting (Ruff format, Prettier), type checking and build validation.

#### Revision 2026-12-12 — cloud-first infrastructure ([B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md))
| Item | Detail |
|---|---|
| Previous decision | Django test runner against a disposable PostgreSQL test database in local Docker; Vitest frontend tests; isolated local test resources. |
| New decision | Tests run **only** in an isolated test environment: settings `config.settings.test`, enforced by `config.test_runner.IsolatedTestRunner`. Database tests need `FTEC_TEST_DATABASE_URL` pointing to a **dedicated Neon test branch/endpoint** that differs from development (checked at settings load). Tests **never** run against the shared development database or a future production database. Until a test branch is authorised, database-dependent tests (tag `cloud`) are reported as **BLOCKED**; the offline subset runs with `--exclude-tag=cloud`. Redis round-trip tests need `FTEC_TEST_REDIS_URL` and are skipped as BLOCKED otherwise. Frontend tests (Vitest) are unaffected. CI (GitHub Actions or equivalent) is proposed, not configured. |
| Date | 2026-12-12 |
| Reason | Owner message of 2026-12-12, “Cloud-First Infrastructure, Neon Integration, Database Engineering & Architecture Review”: cloud-first replaces local-first; developer machines are for editing, documentation, Git and review only. |
| Affected components | `config/settings/test.py`, `config/test_runner.py`, `@tag('cloud')` on DB tests, new `apps/core/tests/test_config.py`. |
| Related BRDs / TDRs | [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md), B017; T006, T016, [T020](./T020-transactional-integrity-idempotency-and-asynchronous-processing.md). |
| Migration / implementation implications | Creating a Neon test branch is a resource decision (Batch 2 decision 13). A test branch should be created from the development branch's schema, have its own credentials, and be reset between runs; Django creates `test_<name>` on it. |
| Approval status | Owner decision (cloud-first; no tests against the shared development DB). Test-branch provisioning not yet authorised. |

#### Revision 2026-12-12 — no isolated test database (Final Owner Authorization: Execute Phase 2)
| Item | Detail |
|---|---|
| Previous decision | Database tests run against a dedicated Neon test branch (to be authorised). |
| New decision | No separate Neon test branch, database or project. Database-backed tests (tag `cloud`) therefore **cannot run safely** and are reported as **BLOCKED**; the runner still refuses the primary database. Offline unit/API tests and frontend tests run. |
| Date | 2026-12-12 |
| Reason | Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”. |
| Implications | Database behaviour (constraints, locking, full flows) is verified by read-only schema checks and code review, not by automated tests, until an isolated database is approved. |

## 8. Security implications
Security tests for authn/authz from Phase 2.

## 9. Performance implications
Fast unit layer.

## 10. Maintainability and scalability implications
CI runs everything.

## 11. Related BRDs
[B001](../BRDs/B001-product-vision-and-long-term-capability-catalogue.md), [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md)

## 12. Related TDRs
[T001](./T001-technology-stack-and-pinned-versions.md)

## 13. Impacted components
backend/**/tests, frontend/src/**/*.test.tsx

## 14. Risks and limitations
None.

## 15. Implementation and verification considerations
**Implemented 2026-12-12:** backend Django test runner (29 tests), frontend Vitest + Testing Library (16 tests), Ruff lint/format, ESLint, Prettier, `tsc --noEmit`, `vite build`, `manage.py check`. Commands: Engineering/ENVIRONMENTS.md §5 (formerly LOCAL_DEVELOPMENT.md §4).

**Cloud-first revision (2026-12-12):** offline subset passes (`--exclude-tag=cloud`); database tests **BLOCKED** pending `FTEC_TEST_DATABASE_URL`; the runner refuses non-test settings. Commands: Engineering/ENVIRONMENTS.md.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Owner approval (Batch 1). Approved as recommended. | Accepted |
| 2026-12-12 | Stage B: test and quality tooling in place | Implemented |
| 2026-12-12 | Revised: isolated cloud test environment; DB tests blocked until a Neon test branch exists (B034). Previous: local Docker test DB. | Implemented (DB tests Blocked) |
| 2026-12-12 | Revised: no isolated test database; DB tests blocked | Implemented (DB tests Blocked) |

