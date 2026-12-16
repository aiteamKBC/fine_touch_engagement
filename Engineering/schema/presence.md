# Schema — Agent presence

Scope: each agent's current availability, read by the agent workspace and the operations overview, plus an append-only history of state changes (the basis for future time-in-state KPIs).

Governing: [T021](../../TDR/T021-simulated-telephony-presence-and-call-operations.md) (Implemented, Phase 3A), [B022](../../BRDs/B022-agent-presence-states-and-after-call-work.md) (Open; interim states specified by the owner for Phase 3A), [B020](../../BRDs/B020-inbound-routing-queues-and-ivr-design.md) (Open), [B031](../../BRDs/B031-reporting-kpis-and-export-requirements.md) (Open), [B004](../../BRDs/B004-office-based-and-remote-working.md); [T009](../../TDR/T009-real-time-communication-django-channels.md), [T020](../../TDR/T020-transactional-integrity-idempotency-and-asynchronous-processing.md). Conventions: [database.md](../database.md). Workflow detail: [transactional-workflows.md](./transactional-workflows.md) §3.5.

Last updated: 2026-12-14 ([T025](../../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md): after-call work and device readiness; migration `presence.0002_wrap_up_and_devices` applied)

Status legend: 🟢 Implemented · 🔵 Approved requirement · 🟡 Proposed · 🔴 Blocked

> **Implemented 2026-12-12** (migration `presence.0001_initial`, applied to the Fine Touch Neon database under the guarded procedure). The state list is the owner-specified Phase 3A set. Away and auto-away (B022 option A) are **not** implemented and remain open. **After-call work (`wrap_up`) and device readiness were added on 2026-12-14** (interim B022 defaults set by the owner; see the revision below).

## ERD

```mermaid
erDiagram
  USER ||--o| AGENT_PRESENCE : "current state [IMPL T021]"
  USER ||--o{ PRESENCE_EVENT : "history [IMPL T021]"
  CALL |o--o{ AGENT_PRESENCE : "current call [IMPL]"
  CALL |o--o{ PRESENCE_EVENT : "caused by [IMPL]"
  USER {
    uuid id PK "accounts_user [IMPL]"
  }
  CALL {
    uuid id PK "calls_call [IMPL]"
  }
  AGENT_PRESENCE {
    uuid id PK
    uuid user_id FK "UNIQUE"
    string state
    timestamptz state_since
    uuid current_call_id FK
    string return_state
    timestamptz last_heartbeat_at
    int version
    timestamptz updated_at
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

Module ownership and FK direction (database.md §4): `presence` owns both tables. FKs point `presence → accounts` and `presence → calls`. Only `presence.services` writes them. `calls.services` calls `presence.services` (`begin_call`, `finish_call`, `go_offline`) inside the same transaction as the call change, holding the presence row lock first.

## State model (implemented)
States: `offline`, `available`, `busy`, `break` (shown as "On break"), `on_call`.

```text
agent:  available | busy | break | offline  ⇄  any other of these four     (not while on_call)
system: available | busy → on_call                                          (call placed, or incoming call presented)
system: on_call → return_state (available or busy)                          (call ended)
system: on_call → offline                                                   (sign-out or lost connection; the call is ended first)
system: available | busy | break → offline                                  (sign-out, session ended, lost connection)
```

- Only `available` agents are offered incoming calls. `available` and `busy` agents may place calls.
- Choosing the current state again is a no-op (no event).
- Changing availability during a call is refused (`presence_on_call`, 409).
- **Connected** means a workspace refresh within the last 150 s (`HEARTBEAT_TIMEOUT`). The heartbeat is written at most every 20 s.
- An agent who is not connected is shown as Offline immediately (the effective state). They are recorded Offline, with any open call ended, by:
  - their next workspace refresh;
  - the throttled sweep (at most every 15 s), which runs on workspace and overview refreshes.

**Revision 2026-12-14 ([T025](../../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md); migration `presence.0002_wrap_up_and_devices`, applied)**
- New system state `wrap_up` (after-call work): `on_call → wrap_up` when a connected call ends (`wrap_up_seconds`, default 60; 0 disables it); `wrap_up → return_state` when the timer expires (reason `wrap_up_expired`), the agent chooses Ready or saves the call outcome (reason `wrap_up_done`), or on a manual availability change (reason `agent`).
- No call is routed to an agent in `wrap_up`, and the agent cannot place a call.
- Routing offers calls to the eligible `available` agent with the earliest `state_since` (longest idle).
- Device readiness is reported by the browser after the audio check and stored for routing (optional rule `routing_requires_ready_device`) and the operations overview. No audio is stored or sent.
- New columns:

| Column | PostgreSQL type | Null | Default | Notes |
|---|---|---|---|---|
| wrap_up_call_id | uuid | yes | NULL | FK → `calls_call` PROTECT; the call being wrapped up |
| wrap_up_until | timestamptz | yes | NULL | end of after-call work |
| device_status | varchar(20) | no | `'unknown'` | CHECK IN ('unknown','ready','no_permission','no_microphone','unsupported','error') |
| device_checked_at | timestamptz | yes | NULL | time of the last browser check |

- Constraints: `presence_agentpresence_state_valid` re-created with `wrap_up`; `presence_agentpresence_call_state_v2` (`on_call` has a current call and a return state, and no `wrap_up_until`; `wrap_up` has a return state and `wrap_up_until`, and no current call; other states have none of these); `presence_agentpresence_device_valid`. Index `presence_wrapup_idx` (wrap_up_until) for the expiry sweep. `presence_presenceevent` reasons now include `wrap_up_done` and `wrap_up_expired`.

### 1. AgentPresence — `presence_agentpresence` · 🟢 Implemented
| Attribute | Value |
|---|---|
| Owning module | `presence` |
| Business purpose | Exactly one current-state row per agent. The workspace and the operations overview read it. |
| BRDs / TDRs | T021; B022 (Open), B020, B004; T009, T020 |
| Data ownership & authorization | Changed only by `presence.services`: by the agent's own action (`PUT /api/v1/agent/presence/` always uses `request.user`), by call transitions, and by sign-out or lost-connection handling. Agents read only their own row (workspace). Super Admins (`calls.view_operations`) read all rows through the overview. No one can set another agent's state. |
| Lifecycle | Created at the agent's first workspace refresh or availability change (`offline`). Never deleted while the user exists (FK PROTECT). |
| Sensitive information | Working-time behaviour (employee monitoring; low to moderate). |
| Retention / deletion | Current state only. |
| Transaction boundaries | One change = one transaction: `SELECT … FOR UPDATE` the row, validate, update `state`/`state_since`/`version`, insert a PresenceEvent. No on_commit work in Phase 3A (no WebSocket layer). |
| Concurrency | The row lock serialises an agent's click against a call event or a sign-out. Lock order: presence row first, then the call row. The heartbeat is a single conditional UPDATE, never a lock. |
| Outstanding decisions | B022 (wrap-up, Away, auto-away); B020 (routing in the app or the PBX); B030 (peer visibility); T009 real-time push (Redis not provisioned). |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| user_id | uuid | no | — | FK, UK | → `accounts_user` ON DELETE PROTECT |
| state | varchar(20) | no | `'offline'` (app) | | CHECK IN (states) |
| state_since | timestamptz | no | now (app) | | |
| current_call_id | uuid | yes | NULL | FK | → `calls_call` ON DELETE PROTECT; set only while `on_call` |
| return_state | varchar(20) | no | `''` | | `available`/`busy` while `on_call`, otherwise `''` |
| last_heartbeat_at | timestamptz | yes | NULL | | last workspace refresh (written at most every 20 s) |
| version | integer | no | 1 | | CHECK ≥ 0 (PositiveIntegerField); incremented on every transition |
| updated_at | timestamptz | no | auto | | |

**Constraints (verified on Neon 2026-12-12)**
- PK `presence_agentpresence_pkey`.
- UNIQUE `presence_agentpresence_user_id_key`.
- FKs `user_id` and `current_call_id`, ON DELETE PROTECT.
- CHECK `presence_agentpresence_state_valid`.
- CHECK `presence_agentpresence_call_state`: `state = 'on_call'` ⇔ (`current_call_id IS NOT NULL` and `return_state IN ('available','busy')`); otherwise both are empty.
- CHECK `presence_agentpresence_version_check` (≥ 0).

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| (unique) | user_id | Own state; lock target |
| `presence_heartbeat_idx` | last_heartbeat_at (partial `WHERE NOT state = 'offline'`) | Disconnected-agent sweep |
| `presence_agentpresence_current_call_id_…` | current_call_id | FK |

### 2. PresenceEvent — `presence_presenceevent` · 🟢 Implemented
| Attribute | Value |
|---|---|
| Owning module | `presence` |
| Business purpose | Append-only history of state changes ("presence changes are auditable", B022 acceptance). The basis for future occupancy and break KPIs (B031). |
| Data ownership & authorization | Inserted only by `presence.services`, in the same transaction as the AgentPresence change. Never updated or deleted by the application. No API exposes it in Phase 3A. |
| Retention / deletion | Pending **B025**. |
| Concurrency | None beyond the parent row lock. |
| Audit duplication | Presence changes are **not** copied into AuditEvent (volume, and no security relevance). |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | time-ordered |
| user_id | uuid | no | — | FK | → `accounts_user` ON DELETE PROTECT |
| from_state | varchar(20) | no | — | | CHECK IN (states) |
| to_state | varchar(20) | no | — | | CHECK IN (states); CHECK `from_state <> to_state` |
| reason | varchar(30) | no | — | | CHECK IN (`agent`, `call`, `sign_out`, `connection_lost`) |
| call_id | uuid | yes | NULL | FK | → `calls_call` ON DELETE PROTECT, when caused by a call |
| occurred_at | timestamptz | no | now (app) | | |

**Constraints:** PK; FKs `user_id` and `call_id` (PROTECT); CHECK `presence_presenceevent_states_valid`, `presence_presenceevent_state_changed`, `presence_presenceevent_reason_valid`.

**Indexes:** `presev_user_occ_idx` (user_id, occurred_at), the per-agent timeline; `presev_occ_idx` (occurred_at), for daily reports and the future retention purge.

**Deviation from the earlier proposal (2026-12-12):**
- `wrapup_until`, the `wrap_up`/`away` states, the reasons `wrapup_expired`/`missed_offer`/`admin`, and `PresenceEvent.actor_id` were not implemented: B022 and B030 are open.
- `return_state` and the `busy` state were added at the owner's request.
- The proposed `presence_avail_idx` (routing) was not created; there is no automatic routing (B020).

## Open questions
- **B022:** wrap-up (after-call work) and its duration, Away, auto-away after a missed offer.
- **B020 / B018:** routing in the app or in the PBX (decides whether presence is pushed to the provider).
- **B030 / T005:** whether a future Supervisor sees other agents' presence.
- **B025:** PresenceEvent retention.
- **T009 / T010:** real-time push and a scheduled sweep once cloud Redis and workers exist.
