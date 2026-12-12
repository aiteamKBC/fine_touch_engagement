# T010 — Background processing (Celery)

| Field | Value |
|---|---|
| **ID** | T010 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Accepted** |
| **Approved by owner** | Yes — 2026-12-12 (Final Owner Authorization: Execute Phase 2) |

## 1. Technical context
Future transcription, AI, exports, retention purges and follow-ups are asynchronous.

## 2. Problem being addressed
Reliable async execution.

## 3. Architectural constraints
Owner baseline: Celery + Redis.

## 4. Available alternatives
- Celery + Redis broker (**chosen**) vs Django 6 built-in Tasks framework (simple, but needs a backend) vs RQ.

## 5. Recommended solution
Celery 5.7 with a Redis broker and result backend. Tasks are thin and call services; tasks are idempotent and receive IDs, not objects; `acks_late` for long jobs; `celery beat` with a static schedule.
**Worker runtime (added 2026-12-12):** Celery does not officially support Windows. Proposal: when the first feature needs a real worker, add a compose profile `worker` that runs the backend image (python:3.14-slim, the same `requirements/base.txt`) as `celery worker` + `celery beat` on Linux, using the same localhost-only Redis/Postgres. The worker is not run natively on Windows. Until then, tests run tasks eagerly.

#### Revision 2026-12-12 — cloud-first infrastructure ([B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md))
| Item | Detail |
|---|---|
| Previous decision | Celery with local Redis broker (db 1) and results (db 2); a worker would run in a local Linux container. |
| New decision | Proposed: Celery workers and Beat run **on Linux on the cloud server**, broker and results on the same remote TLS Redis (`global_keyprefix` `ftec:`, default queue `ftec`). Without `FTEC_REDIS_URL`, publishing a task raises `ImproperlyConfigured` (`GuardedTask`) and worker/beat start-up is refused; Celery never falls back to its AMQP-on-localhost default. Transaction rules for tasks: [T020](./T020-transactional-integrity-idempotency-and-asynchronous-processing.md). |
| Date | 2026-12-12 |
| Reason | Owner message of 2026-12-12, “Cloud-First Infrastructure, Neon Integration, Database Engineering & Architecture Review”: cloud-first replaces local-first; developer machines are for editing, documentation, Git and review only. |
| Affected components | `config/celery.py`, `config/settings/base.py`. |
| Related BRDs / TDRs | [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md), B017; T009, T016, [T020](./T020-transactional-integrity-idempotency-and-asynchronous-processing.md). |
| Migration / implementation implications | Worker process manager (systemd vs container) depends on the cloud server (Batch 2 decision 14). |
| Approval status | Proposed (TDR still awaiting owner approval). |

## 6. Reasoning and trade-offs
Mature; matches the baseline.

## 7. Approved technical decision
**Accepted 2026-12-12** (source: Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”). Redis and the Celery worker and Beat run on the existing Linux server (Batch 2 decision 10, option B). Not provisioned yet; until then the feature is disabled and reported (no local fallback). Phase 2 does not depend on it.

## 8. Security implications
Broker not internet-exposed; no sensitive data in task args.

## 9. Performance implications
Scales by adding workers.

## 10. Maintainability and scalability implications
Monitoring (e.g. Flower) proposed later.

## 11. Related BRDs
[B023](../BRDs/B023-missed-call-and-callback-policy.md), [B025](../BRDs/B025-data-retention-and-deletion-periods.md), [B029](../BRDs/B029-automated-follow-ups-and-workflow-engine-n8n.md), [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md)

## 12. Related TDRs
[T009](./T009-real-time-communication-django-channels.md)

## 13. Impacted components
config/celery.py, tasks.py per module.

## 14. Risks and limitations
Redis is a single point of failure (acceptable at this scale).

## 15. Implementation and verification considerations
**Stage B (2026-12-12):** Celery app configured (`config/celery.py`, broker db 1, results db 2, JSON only); `core.ping` task tested eagerly; real broker connection to Redis verified from Windows. No worker run (see the worker-runtime proposal).

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Note | Channels/Celery technologies were approved under T001. Stage B implements only the foundation-level Celery application configuration and a `ping` task, needed to verify compatibility. The feature-level design remains Proposed. | Proposed |
| 2026-12-12 | Worker-runtime proposal added (Linux container via compose profile) | Proposed |
| 2026-12-12 | Cloud-first proposal added: Linux workers on the server, remote TLS Redis, broker guard (B034). | Proposed |
| 2026-12-12 | Accepted: Redis/Celery worker and Beat on the existing Linux server | Accepted (not provisioned) |

