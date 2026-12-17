# T021 — Simulated telephony, agent presence and call operations (Phase 3A)

| Field | Value |
|---|---|
| **ID** | T021 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-14 |
| **Status** | **Implemented** · extended by [T025](./T025-pre-telecom-operations-provider-boundary-and-customer-directory.md): decline now returns the call to the queue, and incoming calls are routed by the queue instead of an agent chosen by the Super Admin |
| **Approved by owner** | Scope approved 2026-12-12 by the project owner's prompt "Phase 3A — Engagement Center Operations & Simulated Telephony", which also authorised the additive schema migrations. The technical design choices below were made within that scope and are open to owner review. |
| **Supersedes / Superseded by** | — |

## 1. Technical context
Orange integration (B018) and phone numbers (B019) are blocked, and routing (B020), outbound modes (B021) and presence rules (B022) are open. The owner asked for the operational side of the Engagement Center now: agent availability, an agent calling workspace, a Super Admin operations overview and call history. All of it runs on a **simulated** telephony provider, with no real calls, SIP, microphone, recordings or paid services. Cloud Redis is not provisioned (T009, T010), so there is no WebSocket channel layer and no Celery worker.

## 2. Problem being addressed
- Build the call and presence model, the lifecycle rules and the screens in a way that a real provider can later be plugged into without rewriting them.
- Keep simulated activity clearly separate from real activity.
- Be safe under concurrent requests and retries, and correct on sign-out, session expiry and lost connectivity, without background workers.

## 3. Architectural constraints
T002 modular monolith, T003 layering, T005 permissions, T008 API conventions, T020 transaction rules (R1–R9), T011 boundary pattern (Proposed), B034 cloud-first (no local Redis/Celery fallback), AGENTS.md §5 (no real calls, no external AI, no Orange-specific code), BRAND.md §4a (business wording only).

## 4. Available alternatives
| Topic | Alternatives | Chosen |
|---|---|---|
| Provider boundary | Code against a provider SDK · **port plus adapters** | Port (`apps.telephony.ports.TelephonyProvider`) with one adapter, `SimulatedProvider` |
| Live updates | WebSockets (T009; needs Redis, not provisioned) · **HTTP polling** | Polling: agent workspace every 4 s (also in background tabs), overview every 10 s |
| Lost connectivity | Celery beat sweep (no worker) · **heartbeat on each workspace refresh plus an opportunistic, throttled sweep** | Heartbeat written at most every 20 s; agent considered disconnected after 150 s; sweep at most every 15 s per process, triggered by workspace and overview refreshes |
| Sign-out handling | `accounts` imports `calls` (wrong dependency direction) · **signal from `accounts`** | `accounts.signals.sessions_ended`; `calls` receives it and ends the agent's call and presence |
| Incoming routing | Automatic distribution (B020 open) · **explicit choice by the Super Admin** | The Super Admin picks an Available agent when starting a simulated incoming call |
| Transfer | Implement now · **defer** | Deferred: needs B018 (PBX model), CallLeg (blocked) and B030 (visibility) |
| Wrap-up / auto-away | Implement B022 option A · **defer** | Deferred: B022 remains Open |

## 5. Recommended solution
- **Modules:**
  - `telephony` has no tables. It holds the port, the simulated adapter and the provider registry (`TELEPHONY_PROVIDER = "simulated"`; any other value fails at start-up).
  - `calls` owns `Call` and `CallEvent`, the lifecycle rules (`calls.lifecycle`), the use cases (`calls.services`), the read models (`calls.selectors`) and the API.
  - `presence` owns `AgentPresence` and `PresenceEvent`, with its own lifecycle and services.
  - `calls.services` calls `presence.services` inside the same transaction.
- **Presence states** (owner-specified for Phase 3A): Available, Busy, On a call, On break, Offline.
  - Agents choose Available, Busy, On break or Offline.
  - On a call is set by the system, from Available or Busy, and returns to the previous state when the call ends.
  - Only Available agents receive incoming calls. Available and Busy agents may place calls.
- **Call lifecycle:**
  - Statuses: `ringing` → `in_progress` → `completed`.
  - Other final statuses: `missed`, `declined`, `no_answer`, `cancelled` and `failed` (interrupted by sign-out or lost connection).
  - Hold and mute are flags valid only while connected.
  - Every change is a `CallEvent`. `applied = false` marks events that were recorded but did not change the call (late, out of order, or repeated).
- **Idempotency** (unique constraints are the final arbiter):

  | Unique key | Guarantees |
  |---|---|
  | (agent, request_key) | One call per "place call" attempt |
  | (provider, provider_call_id) | One call per simulated incoming request key |
  | (provider, provider_event_id) | Each provider event is applied once |
  | Partial unique (agent) WHERE status open | One call at a time per agent |

  Repeating an action that already took effect (double click) is a no-op.
- **Simulation controls** are visible only while the simulated provider is active, and only on simulated calls:
  - Agents (own calls only): customer answers, does not answer, or hangs up.
  - Super Admins (`calls.run_simulation`): start an incoming call; caller or customer hangs up.
  - Nothing is generated automatically.
- **Permissions** (seeded additively by migration `calls.0002`):

  | Permission | Group |
  |---|---|
  | `calls.handle_calls` | Agent |
  | `calls.view_operations` | Super Admin |
  | `calls.run_simulation` | Super Admin |

## 6. Reasoning and trade-offs
- The port keeps every business rule provider-neutral; the real adapter later only translates commands and events.
- Polling costs a few small requests per agent per minute. That is negligible at B003 scale (three agents) and needs no new infrastructure.
- Without Redis, the opportunistic sweep detects lost agents only while someone has the workspace or the overview open. The overview also derives the effective state (disconnected after 150 s) on every read, so figures stay correct even before the sweep writes them.

## 7. Approved technical decision
Scope approved by the owner on 2026-12-12 (Phase 3A prompt). The design choices in §4–§5 are recorded as implemented. Items not decided are listed in §14 and in the decision queue; none of them is marked approved here.

## 8. Security implications
- Every endpoint checks its permission on the backend (`require()` permission classes).
- Agent endpoints use `request.user` only. Another agent's call returns 404, and there is no endpoint to change another agent's availability.
- Operations endpoints require `calls.view_operations`. Simulation endpoints also require `calls.run_simulation`, and return 404 when simulation is disabled.
- Starting a simulated incoming call is audited (`calls.simulated_incoming_call`) with the target agent and `simulated: true`, never the phone number. Call events store no phone numbers in `payload`.
- MFA, CSRF, sessions and audit are unchanged. Sign-out, session revocation, role change and expiry end the agent's open call and set them Offline (`accounts.signals.sessions_ended`).
- Monitoring is read-only. There is no listening in, whispering or barging.

## 9. Performance implications
- The overview runs a fixed number of queries, independent of the number of agents and calls.
- The workspace refresh runs a handful of queries.
- The heartbeat write is a single conditional UPDATE, at most every 20 s per agent.
- Call history uses cursor pagination (25 per page, maximum 100) and the indexes `call_started_idx` and `call_agent_start_idx`.

## 10. Maintainability and scalability implications
- Lifecycle rules are pure functions, unit-tested without a database.
- Replacing the simulated adapter with a real one (after B018) touches only `apps.telephony`, plus a webhook or event-ingestion endpoint that calls `calls.services.apply_provider_event`.

## 11. Related BRDs
[B003](../BRDs/B003-initial-scale-three-agents-and-one-super-admin-with-future-s.md), [B005](../BRDs/B005-browser-based-calling-without-physical-desk-phones.md), [B008](../BRDs/B008-delivery-phasing-and-phase-2-mvp-scope.md), [B015](../BRDs/B015-audit-log-scope-retention-and-access.md), [B018](../BRDs/B018-telephony-carrier-and-connectivity-model-orange.md), [B020](../BRDs/B020-inbound-routing-queues-and-ivr-design.md), [B021](../BRDs/B021-outbound-dialing-modes-and-compliance.md), [B022](../BRDs/B022-agent-presence-states-and-after-call-work.md), [B030](../BRDs/B030-supervisor-role-timing-and-permissions.md), [B031](../BRDs/B031-reporting-kpis-and-export-requirements.md)

## 12. Related TDRs
[T002](./T002-modular-monolith-architecture.md), [T003](./T003-layered-architecture-and-dependency-direction.md), [T005](./T005-authorization-and-roles.md), [T008](./T008-api-design-conventions.md), [T009](./T009-real-time-communication-django-channels.md), [T010](./T010-background-processing-celery.md), [T011](./T011-telephony-integration-boundary-provider-neutral.md), [T020](./T020-transactional-integrity-idempotency-and-asynchronous-processing.md)

## 13. Impacted components
- Backend:
  - new: `apps/telephony`, `apps/calls` (migrations 0001 and 0002), `apps/presence` (migration 0001);
  - changed: `apps/accounts/signals.py` (new), `accounts.services` (sends the signal), `accounts.selectors` (`active_users_with_permission`), `config/settings/base.py`, `config/urls.py`.
- Frontend: `features/calls`, `pages/agent`, `pages/operations`, `pages/calls`, routes, navigation and translations.

## 14. Risks and limitations
- Simulation only. No real call can be placed or received until B018/B019 are decided and a real adapter exists.
- Transfer is not available. Wrap-up and auto-away are not implemented (B022 Open).
- Without background workers, a disconnected agent is set to Offline when the next workspace or overview refresh runs, not at an exact time. The overview always shows the effective state.
- The incoming-call figures are per Cairo business day (B010) and cover simulated calls only. Simulated and real calls stay distinguishable by `provider`.
- The database-backed tests (`apps/calls/tests/test_operations_db.py`, tag `cloud`) are written but **not executed**: there is no isolated test database (owner decision 2026-12-12).

## 15. Implementation and verification considerations
- Offline tests cover lifecycle and presence rules, permissions, ownership (404), simulation gating, payload shapes and the sign-out signal.
- The cloud-tagged tests cover the database workflows, including a threaded test of concurrent "place call" requests. They are BLOCKED.
- Migrations were applied to the primary Neon database under the guarded procedure (ENVIRONMENTS.md §4) on 2026-12-12:
  - the SQL was reviewed: additive only, four new tables;
  - a read-only verification before and after showed users, groups, memberships and audit events unchanged (identical fingerprints);
  - the three permissions were seeded as specified.

## 16. Decision and revision history
| Date | Change | Previous decision | New decision / status | Reason |
|---|---|---|---|---|
| 2026-12-12 | Created and implemented | — | Implemented (simulated provider) | Owner prompt "Phase 3A — Engagement Center Operations & Simulated Telephony" |
| 2026-12-13 | Bug fix found in owner acceptance testing: the frontend rejected `talk_seconds: null` (calls not yet answered) and reported it as a network failure. The client contract now accepts null, and contract mismatches show a distinct "could not be displayed" message. No backend, schema or decision change. | — | Implemented (unchanged) | Owner prompt "Phase 3A — Approve Targeted Frontend Bug Fix" |
| 2026-12-13 | Frontend responsiveness fix from owner acceptance testing: the workspace and overview now show the call returned by each call request at once (then refresh in the background), cancel outdated polls so they cannot overwrite newer call states, show progress and a waiting message on slow requests, and ignore repeat submissions. No backend, schema, API or decision change. | — | Implemented (unchanged) | Owner prompt "Phase 3A — Approve Targeted Frontend Performance Fix" |
| 2026-12-14 | Extended by T025 | Decline ends an inbound call; Super Admin picks the agent | Queue routing, requeue on decline, after-call work, transfer, DTMF | Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §5–§10. |
