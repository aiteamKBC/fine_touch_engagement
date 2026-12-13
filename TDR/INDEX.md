# TDR Index — Technical Decision Records

IDs are permanent and never reused. When a decision is replaced, create a new TDR and mark the old one **Superseded** with cross-references.

**Statuses:** Proposed · Blocked · Accepted · Implemented · Deprecated · Superseded · Rejected

Last index update: 2026-12-12

> Batch 1 approved by the project owner on 2026-12-12: T001, T002, T003, T004 (foundation scope), T006, T007, T015, T016, T017, T018.
> Batch 2 decided on 2026-12-12 ("Final Owner Authorization: Execute Phase 2"): T004, T005, T008, T009, T010, T014, T019, T020 accepted; T006, T015, T016 revised (existing Neon database, no test database, existing Linux server). Phase 2 implemented.
> Cloud-first owner decision on 2026-12-12 (B034): T006, T015, T016, T018 and T001 revised; cloud proposals added to T009, T010, T014, T019; T020 created (Proposed).
> Phase 3A (owner prompt "Phase 3A — Engagement Center Operations & Simulated Telephony", 2026-12-12): T021 created and implemented (simulated telephony, presence and call operations). T011 stays Proposed; its boundary pattern is used with the simulated adapter.
> Orange integration, production hosting, recording storage, telephony infrastructure and AI providers remain **undecided**.

| ID | Title | Status | Related BRDs | Related TDRs | Last update | Document |
|---|---|---|---|---|---|---|
| T001 | Technology stack and pinned versions | Implemented | B001, B007, B034 | T002, T009, T010, T015, T017 | 2026-12-12 | [T001](./T001-technology-stack-and-pinned-versions.md) |
| T002 | Modular monolith architecture | Accepted | B001, B003, B008 | T003, T016 | 2026-12-12 | [T002](./T002-modular-monolith-architecture.md) |
| T003 | Layered architecture and dependency direction | Accepted | B001 | T002, T007, T008 | 2026-12-12 | [T003](./T003-layered-architecture-and-dependency-direction.md) |
| T004 | Authentication: session cookies, email login, Argon2 | Implemented | B002, B011, B012, B013 | T005, T014, T018 | 2026-12-12 | [T004](./T004-authentication-session-cookies-email-login-argon2.md) |
| T005 | Authorization and roles | Implemented | B002, B030 | T004, T008 | 2026-12-12 | [T005](./T005-authorization-and-roles.md) |
| T006 | Database architecture (PostgreSQL) | Implemented | B007, B010, B015, B025, B034 | T002, T016 | 2026-12-12 | [T006](./T006-database-architecture-postgresql.md) |
| T007 | Validation strategy | Accepted | B001 | T003, T008 | 2026-12-12 | [T007](./T007-validation-strategy.md) |
| T008 | API design conventions | Implemented | B031 | T003, T005, T007 | 2026-12-12 | [T008](./T008-api-design-conventions.md) |
| T009 | Real-time communication (Django Channels) | Accepted | B022, B032, B034 | T004, T010 | 2026-12-12 | [T009](./T009-real-time-communication-django-channels.md) |
| T010 | Background processing (Celery) | Accepted | B023, B025, B029, B034 | T009 | 2026-12-12 | [T010](./T010-background-processing-celery.md) |
| T011 | Telephony integration boundary (provider-neutral) | Proposed (pattern used by T021 with a simulated adapter) | B004, B005, B018, B019, B020, B021 | T002, T009, T012, T021 | 2026-12-12 | [T011](./T011-telephony-integration-boundary-provider-neutral.md) |
| T012 | Call recording storage | Blocked | B016, B024, B025 | T011, T013 | 2026-12-12 | [T012](./T012-call-recording-storage.md) |
| T013 | AI processing boundary (speech-to-text, LLM) | Proposed | B016, B024, B026 | T010, T012 | 2026-12-12 | [T013](./T013-ai-processing-boundary-speech-to-text-llm.md) |
| T014 | Security baseline | Accepted | B004, B013, B014, B015, B034 | T004, T005, T018 | 2026-12-12 | [T014](./T014-security-baseline.md) |
| T015 | Testing strategy | Implemented | B001, B034 | T001 | 2026-12-12 | [T015](./T015-testing-strategy.md) |
| T016 | Deployment, environments and cloud-first development | Accepted | B003, B014, B016, B017, B034 | T001, T018 | 2026-12-12 | [T016](./T016-deployment-environments-and-local-development.md) |
| T017 | Internationalisation and RTL | Implemented | B006, B009 | T001 | 2026-12-12 | [T017](./T017-internationalisation-and-rtl.md) |
| T018 | Same-origin frontend/backend topology | Implemented | B013, B014, B034 | T004, T009, T016 | 2026-12-12 | [T018](./T018-same-origin-frontend-backend-topology.md) |
| T019 | Django admin and break-glass administration | Implemented | B011, B014, B015, B034 | T004, T005, T014 | 2026-12-12 | [T019](./T019-django-admin-and-break-glass-administration.md) |
| T020 | Transactional integrity, idempotency and asynchronous processing | Implemented | B011, B015, B018, B022, B023, B024, B026, B027, B034 | T002, T003, T006, T009, T010, T011, T013 | 2026-12-12 | [T020](./T020-transactional-integrity-idempotency-and-asynchronous-processing.md) |
| T021 | Simulated telephony, agent presence and call operations (Phase 3A) | Implemented (simulated provider only) | B003, B005, B008, B015, B018, B020, B021, B022, B030, B031 | T002, T003, T005, T008, T009, T010, T011, T020 | 2026-12-12 | [T021](./T021-simulated-telephony-presence-and-call-operations.md) |

The next free ID is **T022**. Template: [_TEMPLATE.md](./_TEMPLATE.md).
