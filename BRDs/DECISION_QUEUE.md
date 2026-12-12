# Decision Queue — Owner Review Batches

These are the decisions waiting for the project owner, grouped by what they block. When a decision is made:
1. Update the BRD/TDR.
2. Update the indexes.
3. Update this file.

Questions the owner has already answered are not repeated here.

Last updated: 2026-12-12

## Batch 1 — Foundation · status: ✅ **Approved 2026-12-12**, foundation implemented
- **Approved:**
  - TDRs T001, T002, T003, T004 (foundation scope), T006, T007, T015, T016 (local only; revised by B034), T017 and T018.
  - B008 (Phases 1–3 order), B009, B010 (time zone; working hours split to B033) and B011.
  - Local `git init` (no commits).
- **Deviations reported:**
  - jsdom 29.1.1 (Node 24.12 constraint).
  - `recharts`, `react-hook-form` and `@hookform/resolvers` are installed at first use (T001 §15).

## Owner decision recorded 2026-12-12 — Cloud-first · ✅ **Approved**
[B034](./B034-cloud-first-infrastructure-and-collaboration-model.md):
- GitHub for collaboration.
- A dedicated Neon project for development.
- Django and React on a designated cloud server.
- Remote Redis.
- Celery on Linux.
- Cloud recording storage.
- An isolated cloud test environment.
- Workstations for editing and review only.
- No silent local fallback.

Implemented so far:
- Neon connected and verified.
- Foundation migrations applied.
- Local containers stopped, with volumes kept.

Production hosting, residency, recording storage, Orange and AI providers remain **open**.

## Batch 2 — Database and architecture review, cloud prerequisites, Phase 2 (identity and access) · status: ✅ **Decided 2026-12-12**, Phase 2 implemented
Source: owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”. The option analysis presented to the owner is preserved in the appendix at the end of this file. Outcome:

| # | Decision | Owner outcome | Records |
|---|---|---|---|
| 1a | Database conventions | Approved (“retain the agreed transaction, concurrency, idempotency, security and architecture principles”) | database.md |
| 1b | Phase 2 entities | Approved and implemented: Role seed, Invitation, UserSession, AuditEvent, plus MFA entities and password recovery (MfaDevice, MfaRecoveryCode, PasswordReset) | schema/identity-access.md, schema/audit.md |
| 1c | Neon least-privilege roles | **Not now.** The existing account is temporarily approved; roles are required **before production go-live** | T006, database.md §27 |
| 2 | T005 roles model | A: Django Groups and Permissions | T005 |
| 3 | B012 delivery | C: manual invitation-link delivery | B012 |
| 4 | B013 sessions and lockout | A: one active session; approved timeouts and lockout | B013 |
| 5 | B015 audit | A: append-only security and business audit | B015 |
| 6 | B014 remote access / MFA | Access from anywhere; **mandatory MFA for Super Admin** (no VPN restriction) | B014 |
| 7 | T019 Django admin | A: no Django admin; audited bootstrap/recovery commands | T019 |
| 8 | T008 API conventions | A (drf-spectacular still deferred) | T008 |
| 9 | T014 security baseline | Accepted (partially implemented; server items at deployment) | T014 |
| 10 | Redis / Celery | Run on the **existing Linux server** (not provisioned yet) | T009, T010 |
| 11 | T020 transactional integrity | A | T020 |
| 12 | Migration governance | A: the owner authorised the Phase 2 migrations; guarded procedure used | ENVIRONMENTS.md §4 |
| 13 | Cloud test environment | **No** additional Neon branches or test database; DB tests blocked | T015, B034 |
| 14 | Server, deployment, CI | Existing Linux server; not accessed or deployed in Phase 2; CI not decided | T016 |
| 15 | Node.js upgrade | Not addressed; remains optional | T001 |
| 16 | Local Docker retirement | “Do not use local Docker infrastructure”; **volume deletion not decided** (still preserved) | B034 |

### Remaining open items after Batch 2
- Confirm the direct use of `cryptography` (already locked) for MFA secret encryption (T001 §15).
- Deployment to the existing Linux server: access authorisation, reverse proxy and TLS, Redis, Celery, secret store.
- CI.
- Deletion of the stopped local Docker volumes.
- Least-privilege database roles before go-live.
- Whether an isolated test database will ever be allowed (database-backed tests remain blocked).

## Batch 3 — Owner discovery and legal input (in parallel; long lead time) · status: ⏳ Awaiting owner
[B016](./B016-hosting-location-data-residency-and-regulatory-compliance.md) · [B017](./B017-infrastructure-budget-and-paid-service-approval.md) · [B018](./B018-telephony-carrier-and-connectivity-model-orange.md) · [B027](./B027-customer-master-data-and-crm-order-system-integration.md).

## Batch 4 — Telephony pilot (Phase 3) · status: Blocked on B018
B019, B020, B021, B022, B023, B024, B033, T009 (feature design), T011, T012.

## Batch 5 — Later phases · status: Queued
B025, B026, B028, B029, B030, B031, B032, T013.

---

## Appendix — Batch 2 option analysis as presented to the owner (2026-12-12; decided above)
Preserved verbatim in substance for decision history (AGENTS.md §2).

| # | Question | Options | Recommendation | Blocked Phase 2? |
|---|---|---|---|---|
| 1a | Approve database.md §5–§27 conventions | A approve · B approve with changes · C defer | A | Yes |
| 1b | Which tables Phase 2 may create | A identity tables only (Role seed, Invitation, UserSession, AuditEvent) · B whole ERD · C changes | A | Yes |
| 1c | Split the Neon owner role | A `ftec_migrator`/`ftec_app`/`ftec_readonly` now · B owner role in dev, split in prod · C one role | A | Recommended |
| 2 | T005 roles model | A Groups + permissions · B role column · C both | A | Yes |
| 3 | B012 link delivery | A email · B manual link · C B now, A later | C | Yes |
| 4 | B013 sessions/lockout | A role-based timeouts (SA 30 min idle, Agent 8 h), 12 h absolute, one session, 5 failures/15 min · B uniform 2 h, multiple sessions | A | Yes |
| 5 | B015 audit scope | A security + sensitive business events, append-only, SA read, 2 years · B security only | A | Yes |
| 6 | B014 remote access/MFA | A internet + strong auth · B VPN/allowlist only · C agents via internet, SA office/VPN + MFA | C | Partly |
| 7 | T019 Django admin | A no admin, audited commands · B restricted admin · C read-only admin | A | Yes |
| 8 | T008 API conventions | A approve (incl. drf-spectacular) · B defer OpenAPI | A | Yes |
| 9 | T014 security baseline | A approve incl. cloud additions · B defer | A | Yes |
| 10 | Remote Redis / Celery | A managed TLS Redis + workers on server · B Redis on the server, private · C defer | B if own VM, else A | Partly |
| 11 | T020 transaction rules R1–R9 | A approve · B A + outbox · C changes | A | Yes |
| 12 | Migration governance | A PR review + named operator + guarded command · B CI applies · C anyone | A | Yes |
| 13 | Test environment | A Neon `test` branch · B separate Neon project · C CI-only PostgreSQL container | A (+C) | Yes |
| 14 | Server, deployment, CI | A owner-designated Linux VM + GitHub Actions · B PaaS · C defer | A | Shared env |
| 15 | Node.js upgrade | A keep 24.12 · B latest Node 24 LTS | A now | No |
| 16 | Local Docker retirement | A keep volumes until Phase 2, then delete · B delete now · C keep | A | No |

Trade-offs, reasoning, dependencies and security notes per decision were presented in full in the owner review package of 2026-12-12 and are reflected in each governing BRD (§5–§7) and TDR (§4–§6).
