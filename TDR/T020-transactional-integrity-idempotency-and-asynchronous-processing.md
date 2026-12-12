# T020 — Transactional integrity, idempotency and asynchronous processing

| Field | Value |
|---|---|
| **ID** | T020 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Implemented** |
| **Approved by owner** | Yes — 2026-12-12 (Final Owner Authorization: Execute Phase 2) |
| **Supersedes / Superseded by** | — |

## 1. Technical context
The product will combine user actions, provider webhooks (telephony, WhatsApp), background jobs (Celery), real-time broadcasts (Channels) and external services (storage, AI, email). All of them change the same PostgreSQL database (Neon, T006). Neon's pooler (PgBouncer, transaction mode) gives a connection to the application only for the duration of a transaction.

## 2. Problem being addressed
Without written rules, a typical design runs into these problems:
- transactions held open during slow provider calls;
- duplicate records from retried webhooks;
- tasks enqueued for data that was rolled back;
- races between agents over the same work.

## 3. Architectural constraints
- Modular monolith with service-layer business logic (T002, T003).
- Single database.
- Small scale (B003).
- No new dependencies.
- Provider-neutral adapters (T011).
- Pooled connections with `CONN_MAX_AGE=0` and no server-side cursors.

## 4. Available alternatives
| Alternative | Assessment |
|---|---|
| A. **Service-level atomic transactions + row locks + unique-constraint idempotency + `on_commit` publication + status-column sweeps** | Simple, uses PostgreSQL and Django only. Fits the scale. |
| B. A as above + transactional outbox table and relay | Guarantees publication. It adds a table, a relay process and operational overhead not justified yet. |
| C. Event sourcing / sagas | Disproportionate for one database and one application. |
| D. `ATOMIC_REQUESTS=True` (a transaction per HTTP request) | Hides boundaries and holds transactions during external calls. It also doesn't cover Celery or WebSockets. |

## 5. Recommended solution
Option A, with B as the documented upgrade path. Rules R1–R9 (full text in [Engineering/schema/transactional-workflows.md](../Engineering/schema/transactional-workflows.md)):
- **R1** One use case = one service function = one `transaction.atomic()`.
- **R2** No external I/O inside a transaction.
- **R3** Side effects are published with `transaction.on_commit`.
- **R4** The audit event is written in the same transaction as the change.
- **R5** Transitions take `select_for_update`, re-read, then validate against the transition table. Lock order is parent before child.
- **R6** Unique constraints are the final arbiter. Duplicates become an idempotent no-op or a domain error.
- **R7** Celery tasks take IDs, re-read state, and skip completed work. They use `acks_late` and bounded retries.
- **R8** Work is claimed with `SKIP LOCKED`, and a stale-claim sweep handles crashed workers.
- **R9** Isolation level is READ COMMITTED.

Inbound provider events are keyed by `UNIQUE (provider, provider_event_id)`. Optimistic `version` columns are used only for long-lived edit forms (customer profile).

## 6. Reasoning and trade-offs
- Database constraints and row locks give correctness without extra infrastructure.
- The lost-commit window (a crash between commit and `on_commit`) is covered by status columns plus periodic sweeps, at the cost of a delay of up to one sweep interval.
- Short transactions keep pooled Neon connections free.

## 7. Approved technical decision
**Accepted 2026-12-12** (source: Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”). Option A: rules R1–R9 (Engineering/schema/transactional-workflows.md).

## 8. Security implications
- The audit trail is atomic with changes, so there are no unlogged changes.
- Duplicate or replayed provider events cannot create duplicate side effects.
- Webhook signatures are verified before the transaction starts (adapter responsibility).

## 9. Performance implications
- Short transactions keep lock contention low.
- Partial indexes support work-queue claims.
- No long-running transactions on the pooler.

## 10. Maintainability and scalability implications
- Boundaries are visible in services and testable.
- The upgrade path to an outbox exists if events must reach external systems with guarantees.

## 11. Related BRDs
[B011](../BRDs/B011-user-account-provisioning-and-onboarding.md), [B015](../BRDs/B015-audit-log-scope-retention-and-access.md), [B018](../BRDs/B018-telephony-carrier-and-connectivity-model-orange.md), [B022](../BRDs/B022-agent-presence-states-and-after-call-work.md), [B023](../BRDs/B023-missed-call-and-callback-policy.md), [B024](../BRDs/B024-call-recording-coverage-and-consent.md), [B026](../BRDs/B026-ai-transcription-summaries-and-qa-processing-location-and-co.md), [B027](../BRDs/B027-customer-master-data-and-crm-order-system-integration.md), [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md)

## 12. Related TDRs
[T002](./T002-modular-monolith-architecture.md), [T003](./T003-layered-architecture-and-dependency-direction.md), [T006](./T006-database-architecture-postgresql.md), [T009](./T009-real-time-communication-django-channels.md), [T010](./T010-background-processing-celery.md), [T011](./T011-telephony-integration-boundary-provider-neutral.md), [T013](./T013-ai-processing-boundary-speech-to-text-llm.md)

## 13. Impacted components
- All future `services` modules and Celery tasks.
- Webhook adapters.
- The schema constraints in Engineering/schema/.

## 14. Risks and limitations
- Developers must remember R2/R3. Code review and tests that assert no external call is made inside `atomic` mitigate this.
- `on_commit` callbacks do not run in `TestCase` unless `captureOnCommitCallbacks` is used.

## 15. Implementation and verification considerations
- Nothing implemented yet; the foundation has no business transactions.
- When features arrive, each service gets tests for:
  - the duplicate-event no-op;
  - the concurrent transition, via two connections (requires the isolated test database, T015);
  - the rollback leaving no audit row.

**Implemented 2026-12-12 (Phase 2).** Applied in apps/accounts/services.py: one atomic block per use case, row locks before transitions, partial unique constraints as final arbiters, audit in the same transaction, failure bookkeeping committed before errors are raised, no external I/O inside transactions. Database-backed tests are written (tag `cloud`) but **not run**: the owner decided on 2026-12-12 not to create an isolated test database, and tests never run against the primary Neon database.

**Added 2026-12-12 (final review, deadlock prevention).** Use cases that change who holds the Super Admin role or is active (role change, suspension, reactivation, bootstrap, break-glass recovery) first take a transaction-scoped advisory lock (`pg_advisory_xact_lock`), then row locks. A single global order means concurrent administrators wait instead of deadlocking. It is released at commit or rollback and works with Neon's transaction pooling.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created during the database and architecture review (owner request §12) | Proposed |
| 2026-12-12 | Approved by owner; implemented | Implemented |
| 2026-12-12 | Advisory lock for privileged changes (deadlock fix, Owner message of 2026-12-12, “Phase 2 Final Fixes, Local Startup & Super Admin Bootstrap”) | Implemented |

