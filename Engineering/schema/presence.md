# Schema — Agent presence

Scope: each agent's current availability state, which routing and the live board read, plus an append-only history of state changes used for KPIs (time available, wrap-up time, break time).

Governing: [B022](../../BRDs/B022-agent-presence-states-and-after-call-work.md) (Open), [B020](../../BRDs/B020-inbound-routing-queues-and-ivr-design.md) (Open), [B031](../../BRDs/B031-reporting-kpis-and-export-requirements.md) (Open), [B004](../../BRDs/B004-office-based-and-remote-working.md); [T009](../../TDR/T009-real-time-communication-django-channels.md), [T010](../../TDR/T010-background-processing-celery.md), [T020](../../TDR/T020-transactional-integrity-idempotency-and-asynchronous-processing.md) (Proposed). Conventions: [database.md](../database.md). Workflow detail: [transactional-workflows.md](./transactional-workflows.md).

Last updated: 2026-12-12

Status legend: 🟢 Implemented · 🔵 Approved requirement · 🟡 Proposed · 🔴 Blocked

> **Design proposal.** No table in this document exists or may be created until approved (Batch 2 / later batches). The state vocabulary follows the B022 recommendation (option A) and is **not approved**.

## ERD

```mermaid
erDiagram
  USER ||--o| AGENT_PRESENCE : "current state [PROP B022]"
  USER ||--o{ PRESENCE_EVENT : "history [PROP B022]"
  CALL |o--o{ PRESENCE_EVENT : "caused by [PROP]"
  USER {
    uuid id PK "accounts_user [IMPL]"
  }
  CALL {
    uuid id PK "calls_call [PROP]"
  }
  AGENT_PRESENCE {
    uuid id PK
    uuid user_id FK "UNIQUE"
    string state
    timestamptz state_since
    uuid current_call_id FK
    timestamptz wrapup_until
    int version
  }
  PRESENCE_EVENT {
    uuid id PK
    uuid user_id FK
    string from_state
    string to_state
    string reason
    uuid call_id FK
    timestamptz occurred_at
  }
```

Module ownership and FK direction (database.md §4): `presence` owns both tables. FKs point `presence → accounts` and `presence → calls`. `calls` never writes presence rows directly: it calls `presence.services` (for example `start_wrapup(agent, call)`) inside the same transaction as the call transition.

Proposed states (B022 option A): `offline`, `available`, `on_call`, `wrap_up`, `break`, `away`.

```text
offline   → available                      (login / agent action)
available → on_call                        (call answered)
available ↔ break | away                   (agent action)
on_call   → wrap_up                        (call ended; wrap-up timer starts)
wrap_up   → available                      (timer expires or agent finishes)
available → away                           (auto, after a missed offer — B022)
any       → offline                        (logout, session revoked, heartbeat lost)
```

### 1. AgentPresence — `presence_agentpresence` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `presence` |
| Business purpose | Exactly one current-state row per agent. Routing (`presence.selectors.available_agents(queue)`) and the live board read it. |
| BRDs / TDRs | B022 (Open), B020, B004; T009, T020 |
| Data ownership & authorization | Changed only by `presence.services`: by agent actions (own row only), by call transitions, and by system jobs (wrap-up expiry, heartbeat loss). Super Admin reads all and may force `offline`. Agents read their own; peer visibility is pending B030/T005. |
| Lifecycle / state transitions | Created on the first login of an agent account (`offline`). Then the transition table above. Never deleted while the user exists. |
| Sensitive information | Working-time behaviour (monitoring of employees — low to moderate). |
| Retention / deletion | Current state only; nothing to retain. |
| Transaction boundaries | One transition = one transaction: lock the row (`select_for_update`), validate the transition, update `state`/`state_since`, insert a PresenceEvent. The WebSocket broadcast (T009) and any wrap-up expiry task are published with `transaction.on_commit`. |
| Concurrency concerns | Races between an agent click and a call event (e.g. "go on break" while a call is being offered) are serialised by the row lock. Routing that offers a call claims the agent with `SELECT … FOR UPDATE SKIP LOCKED` on `state='available'`, so one agent is never offered two calls at once. A stale wrap-up expiry job checks `wrapup_until` and `version` and does nothing if the state has moved on. |
| Outstanding decisions / blockers | B022: state list, wrap-up length, auto-away rule. B020: whether routing happens in our app or in the carrier/PBX (B018); in the PBX case presence must also be pushed to the provider through the telephony adapter, outside the transaction. |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| user_id | uuid | no | — | FK, UK | → `accounts_user` |
| state | varchar(20) | no | `'offline'` | | CHECK IN (states above) |
| state_since | timestamptz | no | now | | |
| current_call_id | uuid | yes | NULL | FK | → `calls_call`; set while `on_call` / `wrap_up` |
| wrapup_until | timestamptz | yes | NULL | | set only in `wrap_up` |
| last_heartbeat_at | timestamptz | yes | NULL | | updated by the WebSocket consumer at most every 30 s (proposed) |
| version | integer | no | 1 | | incremented on every transition; guards stale jobs |
| updated_at | timestamptz | no | auto | | |

**Constraints**
- PK `id`.
- UNIQUE `presence_agentpresence_user_unique` (`user_id`).
- FK `user_id` ON DELETE PROTECT.
- FK `current_call_id` ON DELETE PROTECT.
- CHECK `presence_agentpresence_state_valid`.
- CHECK `presence_agentpresence_call_state` (`state IN ('on_call','wrap_up')` ⇔ `current_call_id IS NOT NULL`).
- CHECK `presence_agentpresence_wrapup` (`state = 'wrap_up'` ⇔ `wrapup_until IS NOT NULL`).

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| (unique) | user_id | Own state, lock target for transitions |
| `presence_avail_idx` | state_since (partial `WHERE state = 'available'`) | Longest-idle routing (B020 option A) and SKIP LOCKED claiming |
| `presence_heartbeat_idx` | last_heartbeat_at (partial `WHERE state <> 'offline'`) | Heartbeat-loss sweep job |

**Relationships and cardinality**
- USER 1 — 0..1 AgentPresence.
- Call 0..1 — 0..N AgentPresence (current call; normally 0..1 in practice).

### 2. PresenceEvent — `presence_presenceevent` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `presence` |
| Business purpose | Append-only history of state changes, the basis for occupancy, wrap-up and break KPIs (B031) and for "presence changes are auditable" (B022 acceptance criterion). |
| BRDs / TDRs | B022, B031, B015; T020 |
| Data ownership & authorization | Inserted only by `presence.services`, in the same transaction as the AgentPresence change. Never updated or deleted by the application. Read by reporting and Super Admin. |
| Lifecycle / state transitions | Insert-only. |
| Sensitive information | Employee working-time data. |
| Retention / deletion | Pending **B025**. Proposed: 24 months, then aggregated KPIs only. |
| Transaction boundaries | Same transaction as the AgentPresence update (never written alone). |
| Concurrency concerns | None beyond the parent row lock. Volume is low (3 agents, B003). |
| Outstanding decisions / blockers | B022 reason vocabulary; B025 retention; whether presence changes also appear in the AuditEvent log (B015) or only here (proposed: only here, to avoid duplication). |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | time-ordered |
| user_id | uuid | no | — | FK | → `accounts_user` |
| from_state | varchar(20) | no | — | | CHECK IN (states) |
| to_state | varchar(20) | no | — | | CHECK IN (states); CHECK `from_state <> to_state` |
| reason | varchar(30) | no | — | | CHECK IN ('agent','call','wrapup_expired','missed_offer','logout','heartbeat_lost','admin') — proposed |
| call_id | uuid | yes | NULL | FK | → `calls_call` when caused by a call |
| actor_id | uuid | yes | NULL | FK | → `accounts_user` when an admin forced the change |
| occurred_at | timestamptz | no | now | | |

**Constraints**
- PK `id`.
- FKs `user_id`, `call_id`, `actor_id`: ON DELETE PROTECT.
- CHECK `presence_presenceevent_states_valid`.
- CHECK `presence_presenceevent_state_changed`.
- CHECK `presence_presenceevent_reason_valid`.

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| `presev_user_occ_idx` | user_id, occurred_at | Per-agent timeline and KPI windows |
| `presev_occ_idx` | occurred_at | Daily reports and retention purge |

**Relationships and cardinality**
- USER 1 — 0..N PresenceEvent.
- Call 0..1 — 0..N PresenceEvent.

## Open questions
- **B022:** state list, wrap-up duration and whether it is configurable, auto-away after a missed offer.
- **B020 / B018:** routing in the app or in the PBX (decides whether presence is pushed to the provider).
- **B030 / T005:** who may see other agents' presence.
- **B025:** PresenceEvent retention.
- **B015:** whether presence changes are duplicated into the audit log.
