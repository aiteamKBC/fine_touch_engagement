# Schema — Telephony, queues and calls

Scope: inbound queues and membership, published numbers, the provider-neutral call record and its lifecycle events, transfer legs, call outcomes (dispositions) and missed-call callbacks.

Governing: [B001](../../BRDs/B001-product-vision-and-long-term-capability-catalogue.md), [B005](../../BRDs/B005-browser-based-calling-without-physical-desk-phones.md) (Approved), [B018](../../BRDs/B018-telephony-carrier-and-connectivity-model-orange.md) / [B019](../../BRDs/B019-phone-numbers-lines-and-concurrent-call-capacity.md) (Blocked), [B020](../../BRDs/B020-inbound-routing-queues-and-ivr-design.md), [B021](../../BRDs/B021-outbound-dialing-modes-and-compliance.md), [B023](../../BRDs/B023-missed-call-and-callback-policy.md), [B031](../../BRDs/B031-reporting-kpis-and-export-requirements.md), [B033](../../BRDs/B033-business-working-hours-and-holiday-calendar.md) (Open); [T011](../../TDR/T011-telephony-integration-boundary-provider-neutral.md), [T009](../../TDR/T009-real-time-communication-django-channels.md), [T010](../../TDR/T010-background-processing-celery.md), [T020](../../TDR/T020-transactional-integrity-idempotency-and-asynchronous-processing.md) (Proposed). Conventions: [database.md](../database.md). Workflow detail: [transactional-workflows.md](./transactional-workflows.md).

Last updated: 2026-12-14 ([T025](../../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md): queue and routing, legs and transfer, callbacks, test calls; migration `calls.0004` applied) · 2026-12-13 (B036: call outcomes, §6a)

Status legend: 🟢 Implemented · 🔵 Approved requirement · 🟡 Proposed · 🔴 Blocked

> **Partly implemented.** `calls_call` and `calls_callevent` were **implemented on 2026-12-12** (Phase 3A, [T021](../../TDR/T021-simulated-telephony-presence-and-call-operations.md); migrations `calls.0001_initial` and `calls.0002_seed_operational_permissions`), with a **simulated** provider only. On 2026-12-14 [T025](../../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md) extended `calls_call` (queue, offers, legs, transfer, links to callbacks and follow-ups) and added `calls_callback` (§9); migration `calls.0004_queue_routing_transfer_callbacks` was applied to the Fine Touch Neon database after a read-only plan check, with row counts unchanged. Queues, queue membership, phone numbers, dispositions-as-a-table and a separate call-leg table remain proposals or blocked and may not be created until approved. Real telephony is blocked on Orange (B018). Every provider-specific detail is an **opaque string plus a `provider` column** (T011). No Orange-specific schema is assumed.

## ERD

```mermaid
erDiagram
  QUEUE ||--o{ QUEUE_MEMBERSHIP : "has [PROP B020]"
  USER ||--o{ QUEUE_MEMBERSHIP : "serves [PROP B020]"
  PHONE_NUMBER }o--o| QUEUE : "routes to [BLOCKED B018/B019]"
  CUSTOMER |o--o{ CALL : "party [PROP]"
  CALL ||--o| CALL_OUTCOME : "business outcome [IMPL B036]"
  CUSTOMER |o--o{ CALL_OUTCOME : "call-to-customer [IMPL B036]"
  USER ||--o{ CALL_OUTCOME : "recorded by [IMPL B036]"
  USER |o--o{ CALL : "handled by / initiated_by [IMPL T021]"
  QUEUE |o--o{ CALL : "via [PROP]"
  PHONE_NUMBER |o--o{ CALL : "dialled/presented [BLOCKED]"
  DISPOSITION |o--o{ CALL : "outcome [PROP B031]"
  CALL ||--o{ CALL_EVENT : "lifecycle [IMPL T021]"
  USER |o--o{ CALL_EVENT : "actor [IMPL T021]"
  CALL ||--o{ CALL_LEG : "legs [BLOCKED B018]"
  USER |o--o{ CALL_LEG : "agent on leg [BLOCKED]"
  CALL ||--o| CALLBACK_TASK : "missed -> [PROP B023]"
  CALL |o--o{ CALLBACK_TASK : "resolved by [PROP B023]"
  USER |o--o{ CALLBACK_TASK : "assigned [PROP B023]"
  CUSTOMER |o--o{ CALLBACK_TASK : "for [PROP]"

  USER { uuid id PK "accounts_user [IMPL]" }
  CUSTOMER { uuid id PK "crm.customer [IMPL B035]" }
  CALL_OUTCOME { uuid id PK "IMPL B036"
    uuid call_id FK "unique"
    string outcome
    uuid customer_id FK "nullable"
    bool customer_created
    string note
    uuid recorded_by_id FK }
  QUEUE { uuid id PK
    string code UK
    string label_ar
    string label_en
    string distribution
    bool is_active }
  QUEUE_MEMBERSHIP { uuid id PK
    uuid queue_id FK
    uuid user_id FK
    smallint priority }
  PHONE_NUMBER { uuid id PK
    string e164 UK
    uuid queue_id FK
    string provider
    string provider_number_id }
  DISPOSITION { uuid id PK
    string code UK
    string label_ar
    string label_en
    bool is_active }
  CALL { uuid id PK "IMPL"
    string direction
    string status
    string from_e164
    string to_e164
    uuid agent_id FK "IMPL"
    uuid initiated_by_id FK "IMPL"
    uuid customer_id FK "PROP"
    uuid queue_id FK "PROP"
    uuid phone_number_id FK "BLOCKED"
    uuid disposition_id FK "PROP"
    timestamptz started_at
    timestamptz answered_at
    timestamptz ended_at
    string end_reason "IMPL"
    bool on_hold "IMPL"
    bool muted "IMPL"
    string provider
    string provider_call_id
    uuid request_key "IMPL" }
  CALL_EVENT { uuid id PK "IMPL"
    uuid call_id FK
    string event_type
    string source
    timestamptz occurred_at
    timestamptz received_at
    string provider
    string provider_event_id
    uuid actor_id FK
    bool applied
    jsonb payload }
  CALL_LEG { uuid id PK
    uuid call_id FK
    uuid agent_id FK
    string leg_type
    timestamptz started_at
    timestamptz ended_at
    string provider_leg_id }
  CALLBACK_TASK { uuid id PK
    uuid missed_call_id FK
    uuid customer_id FK
    uuid assignee_id FK
    string status
    timestamptz due_at
    uuid resolving_call_id FK }
```

Module ownership and FK direction (database.md §4):
- `telephony` owns Queue, QueueMembership and PhoneNumber.
- `calls` owns Disposition, Call, CallEvent, CallLeg and CallbackTask.
- FKs point `calls → telephony`, `calls → customers`, `calls → accounts`, and `telephony → accounts`.

---

### 1. Queue — `telephony_queue` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `telephony` |
| Business purpose | An inbound queue callers wait in before an agent is offered the call (B020 option A: a single sales queue first, extensible to several). |
| BRDs / TDRs | B020 (Open), B003, B033; T011 |
| Data ownership & authorization | Configured by Super Admin via `telephony.services`. Read by routing (`telephony.selectors`) and reporting. Agents read-only. |
| Lifecycle / state transitions | `active ↔ inactive`. Never deleted while calls reference it. |
| Sensitive information | None. |
| Retention / deletion | Configuration; kept for reporting history. |
| Transaction boundaries | One configuration change plus its audit event per transaction. |
| Concurrency concerns | Negligible (admin configuration). |
| Outstanding decisions / blockers | B020: number of queues, IVR, distribution strategy, after-hours behaviour. Whether queue routing is done by our app or by the carrier/PBX (B018) decides whether this table drives routing or only labels calls. |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| code | varchar(50) | no | — | UK | stable slug, e.g. `sales` |
| label_ar | varchar(100) | no | — | | |
| label_en | varchar(100) | no | — | | |
| distribution | varchar(20) | no | `'longest_idle'` | | CHECK IN ('longest_idle','round_robin') — proposed per B020 option A |
| after_hours_action | varchar(20) | no | `'missed_call'` | | proposed; CHECK IN ('missed_call','voicemail') — B020 open |
| is_active | boolean | no | true | | |
| created_at / updated_at | timestamptz | no | now / auto | | |

**Constraints**
- PK `id`.
- UNIQUE `telephony_queue_code_unique` (`code`).
- CHECK `telephony_queue_distribution_valid`.
- CHECK `telephony_queue_after_hours_valid`.

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| (unique) | code | Routing lookup by code from the telephony adapter |

**Relationships and cardinality**
- Queue 1 — 0..N QueueMembership.
- Queue 0..1 — 0..N PhoneNumber.
- Queue 0..1 — 0..N Call.

### 2. QueueMembership — `telephony_queuemembership` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `telephony` |
| Business purpose | Which agents serve which queue, with an optional priority for future skills-based routing (B020 option B later). |
| BRDs / TDRs | B020, B022; T011 |
| Data ownership & authorization | Super Admin via `telephony.services`. Read by routing and the agent's own profile. |
| Lifecycle / state transitions | Added → removed (hard delete is acceptable: the history is in the audit trail and calls keep `queue_id` + `agent_id`). |
| Sensitive information | None. |
| Retention / deletion | Deleted when the membership ends; audited (B015). |
| Transaction boundaries | One membership change plus an audit event. |
| Concurrency concerns | UNIQUE (queue, user) prevents duplicates. |
| Outstanding decisions / blockers | B020 (skills/priority needed?), B030 (supervisor assignment rights). |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| queue_id | uuid | no | — | FK | → `telephony_queue` |
| user_id | uuid | no | — | FK | → `accounts_user` (agent) |
| priority | smallint | no | 0 | | proposed; CHECK `priority >= 0` |
| created_at | timestamptz | no | now | | |

**Constraints**
- PK `id`.
- FK `queue_id` ON DELETE CASCADE (pure link; the queue itself is never deleted in practice).
- FK `user_id` ON DELETE PROTECT.
- UNIQUE `telephony_queuemembership_unique` (`queue_id, user_id`).
- CHECK `telephony_queuemembership_priority_valid`.

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| (unique) | queue_id, user_id | Members of a queue (routing) |
| FK index | user_id | Queues of an agent |

**Relationships and cardinality**
- Queue 1 — 0..N QueueMembership.
- USER 1 — 0..N QueueMembership (Queue ↔ User M:N through this table).

### 3. PhoneNumber — `telephony_phonenumber` · 🔴 Blocked
| Attribute | Value |
|---|---|
| Owning module | `telephony` |
| Business purpose | The published numbers (DIDs) and where each one routes. |
| BRDs / TDRs | B018, B019 (Blocked); T011 |
| Data ownership & authorization | Super Admin via `telephony.services`, provisioned to match the carrier contract. Read by routing, outbound caller-ID selection and reporting. |
| Lifecycle / state transitions | `active ↔ inactive`. Never deleted while calls reference it. |
| Sensitive information | Business numbers (low). |
| Retention / deletion | Configuration; kept for history. |
| Transaction boundaries | One change plus an audit event. Provider provisioning (if any) happens outside the transaction. |
| Concurrency concerns | UNIQUE e164. |
| Outstanding decisions / blockers | **Blocked:** Orange product, the number of numbers and channels, how numbers are identified by the provider (B018/B019). |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| e164 | varchar(16) | no | — | UK | E.164 CHECK |
| label_ar / label_en | varchar(100) | no | `''` | | |
| queue_id | uuid | yes | NULL | FK | → `telephony_queue` (inbound routing target) |
| provider | varchar(30) | no | — | | opaque provider code (T011) |
| provider_number_id | varchar(100) | no | `''` | | opaque; format unknown (B018) |
| is_active | boolean | no | true | | |
| created_at / updated_at | timestamptz | no | now / auto | | |

**Constraints**
- PK `id`.
- UNIQUE `telephony_phonenumber_e164_unique`.
- CHECK `telephony_phonenumber_e164_format`.
- FK `queue_id` ON DELETE PROTECT.

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| (unique) | e164 | Resolve the dialled number on an inbound event |

**Relationships and cardinality**
- Queue 0..1 — 0..N PhoneNumber.
- PhoneNumber 0..1 — 0..N Call.

### 4. Disposition — `calls_disposition` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `calls` |
| Business purpose | Bilingual call-outcome codes chosen by the agent (e.g. sale, quotation, complaint, no answer), the basis of outcome KPIs (B031). |
| BRDs / TDRs | B031 (Open); T006 |
| Data ownership & authorization | Super Admin maintains the list via `calls.services`. Agents select from active codes. |
| Lifecycle / state transitions | `active ↔ inactive`. Never deleted once used (PROTECT). |
| Sensitive information | None. |
| Retention / deletion | Reference data; kept. |
| Transaction boundaries | One change plus an audit event. |
| Concurrency concerns | Negligible. |
| Outstanding decisions / blockers | B031: a configurable, KPI-oriented outcome list and whether a disposition is mandatory before wrap-up ends (B022). **Since 2026-12-13 (B036)** the six business outcomes needed for lead capture are a fixed vocabulary on `calls_calloutcome` (§6a); a configurable list, if B031 approves one, would extend it rather than replace it. |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| code | varchar(50) | no | — | UK | stable slug |
| label_ar | varchar(100) | no | — | | |
| label_en | varchar(100) | no | — | | |
| sort_order | smallint | no | 0 | | display order |
| is_active | boolean | no | true | | |
| created_at / updated_at | timestamptz | no | now / auto | | |

**Constraints**
- PK `id`.
- UNIQUE `calls_disposition_code_unique`.

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| (unique) | code | Lookup / seeding |

**Relationships and cardinality**
- Disposition 0..1 — 0..N Call.

### 5. Call — `calls_call` · 🟢 Implemented (Phase 3A, simulated provider; real-provider fields 🔴 B018)
| Attribute | Value |
|---|---|
| Owning module | `calls` |
| Business purpose | One customer call (inbound or outbound): parties, timing, the handling agent and the outcome. Later, recordings, transcripts and callbacks attach to it. |
| BRDs / TDRs | T021 (Implemented); B001, B005 (Approved); B018 (Blocked: real provider identifiers and events); B020, B021, B023, B031; T011, T020 |
| Data ownership & authorization | Created and changed only by `calls.services`. Agents (`calls.handle_calls`) create outbound calls and act on their **own** calls only; any other call returns 404. Super Admins (`calls.view_operations`) read all calls. Simulated incoming calls are created by a Super Admin with `calls.run_simulation`. |
| Lifecycle / state transitions | See below. |
| Sensitive information | Phone numbers (personal data) and the link to a person and time. Numbers never go into the audit log or into `CallEvent.payload`. |
| Retention / deletion | Pending **B025**. No deletion path exists. |
| Transaction boundaries | One use case = one transaction: lock the agent's presence row, then the call row; validate with `calls.lifecycle`; update; insert the CallEvent; change presence in the same transaction. Provider commands (originate, answer, hold, hang-up) run **after commit** through `transaction.on_commit`; with the simulated provider they are no-ops. |
| Concurrency concerns | Concurrent actions on one call are serialised by the row locks. A late or out-of-order event is recorded with `applied = false` and does not move the state. The partial unique index `calls_call_one_open_per_agent` is the final arbiter for "one call at a time per agent". |
| Outstanding decisions / blockers | B018 (real provider identifiers, events, transfer); B019 (business numbers: `from_e164` for outbound and `to_e164` for inbound stay `''`); B020 (queues); B021 (outbound modes); B023 (callbacks); B024 (recording); B030 (visibility for a future Supervisor). |

Lifecycle (implemented; pure rules in `apps/calls/lifecycle.py`):

```text
outbound: ringing ─(customer answers)→ in_progress ─(agent or customer hangs up)→ completed
          ringing ─(no answer)→ no_answer        ringing ─(agent ends)→ cancelled
inbound:  ringing ─(agent answers)→ in_progress → completed
          ringing ─(agent declines)→ declined     ringing ─(caller hangs up)→ missed
in_progress: hold ⇄ resume, mute ⇄ unmute (flags; only while connected)
sign-out or lost connection: ringing → missed (inbound) | cancelled (outbound); in_progress → failed
final statuses: completed, missed, declined, no_answer, cancelled, failed (no transition out)
```

- Repeating an action that already took effect (double click, retry) is a no-op.
- Ending an already-ended call is a no-op. Any other action on an ended call returns `call_ended` (409).
- An action invalid in the current state returns `invalid_call_state` (409).

**Duration definitions** (consistent in the API, history and overview):
- **Talk time** = `ended_at − answered_at` for answered calls (to the server time while connected). It is empty (API `talk_seconds: null`) until the call is answered, and stays empty for calls never answered. (Corrected 2026-12-13: an earlier version said 0, which did not match the implementation.)
- **Total time** = `ended_at − started_at`.
- Both run live (against the server clock) while the call is open.
- **Average talk time** on the overview = the mean talk time of today's `completed` calls.

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| direction | varchar(10) | no | — | | CHECK IN ('inbound','outbound') |
| status | varchar(20) | no | — | | CHECK IN (statuses above) |
| from_e164 | varchar(16) | no | `''` | | customer number for inbound; `''` for outbound until business numbers exist (B019) |
| to_e164 | varchar(16) | no | `''` | | customer number for outbound; `''` for inbound |
| agent_id | uuid | yes | NULL | FK | → `accounts_user` PROTECT; the handling agent (always set in Phase 3A) |
| initiated_by_id | uuid | yes | NULL | FK | → `accounts_user` PROTECT; the Super Admin who started a simulated incoming call |
| started_at | timestamptz | no | now (app) | | |
| answered_at | timestamptz | yes | NULL | | |
| ended_at | timestamptz | yes | NULL | | |
| end_reason | varchar(30) | no | `''` | | `''` while open; CHECK IN (`agent_hangup`, `remote_hangup`, `declined`, `no_answer`, `caller_abandoned`, `cancelled`, `agent_signed_out`, `agent_disconnected`) |
| on_hold | boolean | no | false | | |
| muted | boolean | no | false | | |
| provider | varchar(30) | no | — | | CHECK not empty; `'simulated'` for every Phase 3A call |
| provider_call_id | varchar(100) | yes | NULL | | opaque; `sim-…` for simulated calls |
| request_key | uuid | yes | NULL | | client idempotency key for "place call" |
| created_at / updated_at | timestamptz | no | now / auto | | |

**Constraints (verified on Neon 2026-12-12)**
- PK; FKs `agent_id` and `initiated_by_id` (ON DELETE PROTECT).
- CHECK `calls_call_direction_valid`, `calls_call_status_valid`, `calls_call_end_reason_valid`.
- CHECK `calls_call_end_after_start` and `calls_call_answer_after_start`.
- CHECK `calls_call_final_has_end`: a final status has `ended_at` and an `end_reason`; an open status has neither.
- CHECK `calls_call_answered_status`: `answered_at` is set only for `in_progress`, `completed` or `failed`.
- CHECK `calls_call_connected_answered`: `in_progress` and `completed` require `answered_at`.
- CHECK `calls_call_controls_connected`: hold and mute only while `in_progress`.
- CHECK `calls_call_e164_format`: each number is `''` or `^\+[1-9][0-9]{6,14}$`.
- CHECK `calls_call_provider_set`.
- UNIQUE `calls_call_provider_call_unique` (provider, provider_call_id).
- UNIQUE `calls_call_request_key_unique` (agent_id, request_key).
- Partial UNIQUE `calls_call_one_open_per_agent` (agent_id) WHERE status IN ('ringing','in_progress').

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| `call_started_idx` | started_at | Organisation call history, today's figures |
| `call_agent_start_idx` | agent_id, started_at | An agent's own history, per-agent figures |
| `call_open_idx` | status (partial `WHERE status IN open`) | Calls in progress on the overview |
| (unique) | provider, provider_call_id | Mapping provider events to the call (idempotent create) |
| (unique, partial) | agent_id WHERE open | One open call per agent |

**Relationships and cardinality**
- USER (agent) 0..1 — 0..N Call; USER (initiated_by) 0..1 — 0..N Call.
- Call 1 — 0..N CallEvent.
- Call 0..1 — 0..N AgentPresence (current call) and PresenceEvent ([presence.md](./presence.md)).
- Customer, Queue, PhoneNumber, Disposition, CallLeg, Recording and CallbackTask links: not implemented (still 🟡/🔴 below).

**Deviation from the earlier proposal (2026-12-12):**
- Statuses: `ringing`, `in_progress` and the final set above, instead of `dialing`/`queued`/`offered`/`ended`/`abandoned`.
- Added: `end_reason`, `on_hold`, `muted`, `request_key` and `initiated_by_id`.
- Not added (their governing decisions are open or blocked): `customer_id`, `queue_id`, `phone_number_id`, `disposition_id`, `notes` and `call_cust_start_idx`.
- 2026-12-13 (B036): the call-to-customer relationship and the agent's business outcome live in the separate table `calls_calloutcome` (§6a), so `calls_call`, its lifecycle and its events are unchanged. Existing calls are not backfilled.
- `provider` is required; Phase 3A always uses `'simulated'`.

**Revision 2026-12-14 ([T025](../../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md); migration `calls.0004_queue_routing_transfer_callbacks`, applied)**

New statuses and lifecycle:
- `queued` is an open status with **no agent**: an inbound call waits in the FIFO queue until it is offered (`ringing` with an agent). Open statuses are `queued`, `ringing`, `in_progress`.
- Declining or not answering an offer returns the call to `queued` (event `requeued`); it no longer ends the call.
- New end reasons: `busy`, `queue_timeout`, `capacity_exceeded`, `transferred`, `transfer_cancelled`, `provider_failure`. The full list is `agent_hangup`, `remote_hangup`, `declined`, `no_answer`, `busy`, `caller_abandoned`, `cancelled`, `agent_signed_out`, `agent_disconnected`, `queue_timeout`, `capacity_exceeded`, `transferred`, `transfer_cancelled`, `provider_failure`.
- Calls whose `provider` is `simulated` are **test calls**: identical rules, flagged in the API and excluded from figures by default.

New columns:

| Column | PostgreSQL type | Null | Default | Constraints / notes |
|---|---|---|---|---|
| leg | varchar(10) | no | `'customer'` | CHECK IN ('customer','transfer','consult') |
| parent_call_id | uuid | yes | NULL | FK → `calls_call` PROTECT; the call a transfer or consultation leg belongs to |
| transfer_mode | varchar(10) | no | `''` | `''` for customer legs; `blind` or `attended` for transfer legs; `attended` for consult legs |
| queued_at | timestamptz | yes | NULL | arrival in the queue (FIFO order) |
| offered_at | timestamptz | yes | NULL | start of the current offer (offer timeout) |
| offer_count | integer (≥ 0) | no | 0 | how many times the call was offered |
| callback_id | uuid | yes | NULL | FK → `calls_callback` PROTECT; the callback this outbound call works |
| follow_up_id | uuid | yes | NULL | FK → `leads_opportunity` PROTECT; the follow-up this outbound call works |

Constraints replaced or added:
- `calls_call_final_has_end_v2` (replaces `calls_call_final_has_end`): a final status has `ended_at` and an `end_reason`; `queued`, `ringing` and `in_progress` have neither.
- `calls_call_agent_by_status`: `queued` has no agent and a `queued_at`; `ringing` and `in_progress` have an agent.
- `calls_call_leg_valid` and `calls_call_leg_parent`: customer legs have no parent and no transfer mode; transfer legs have a parent and `blind`/`attended`; consult legs have a parent and `attended`.
- Partial UNIQUE `calls_call_one_open_transfer` (parent_call_id) WHERE status IN open: one open transfer or consultation per call.
- `calls_call_one_open_per_agent` (agent_id) WHERE status IN (`queued`,`ringing`,`in_progress`) was re-created with `queued`; a queued call has no agent, so only offered and connected calls count.
- The status and end-reason CHECKs were re-created with the new values.

New indexes:

| Index | Columns | Serves |
|---|---|---|
| `call_queue_fifo_idx` | started_at, id WHERE status = 'queued' | Next call to offer (FIFO) |
| `call_offer_idx` | offered_at WHERE status = 'ringing' | Offer-timeout sweep |
| `call_open_idx` | status WHERE status IN ('queued','ringing','in_progress') | Live and waiting calls (re-created with `queued`) |

Concurrency: assignment runs one call per transaction; the agent's presence row is locked first, then the oldest queued call is taken with `FOR UPDATE SKIP LOCKED`. Capacity is checked under a transaction-scoped PostgreSQL advisory lock. These database behaviours are **not yet verified by tests** (no isolated test database).

### 6. CallEvent — `calls_callevent` · 🟢 Implemented (real-provider vocabulary 🔴 B018)
| Attribute | Value |
|---|---|
| Owning module | `calls` |
| Business purpose | Append-only lifecycle log of a call, built from agent actions, provider events and system events. It is the call timeline shown on the call detail screen, and the basis for timing KPIs and dispute investigation. |
| BRDs / TDRs | T021; B001, B018 (vocabulary), B031; T011, T020 |
| Data ownership & authorization | Inserted only by `calls.services`; never updated or deleted. Shown with the call detail, under the same visibility rules as the call. |
| Sensitive information | No phone numbers or secrets in `payload` (Phase 3A writes `{}`). |
| Retention / deletion | Same as Call (B025). |
| Transaction boundaries | Inserted in the same transaction as the Call change it causes. A provider event first inserts its CallEvent in a savepoint. If the UNIQUE (provider, provider_event_id) constraint rejects it, the event is a duplicate and the call is not touched (idempotent). |
| Concurrency concerns | Duplicate provider events (retries) are absorbed by the unique constraint. `occurred_at` (event time) orders the timeline; `received_at` records when the server stored it. |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| call_id | uuid | no | — | FK | → `calls_call` PROTECT |
| event_type | varchar(30) | no | — | | CHECK IN (`initiated`, `ringing`, `answered`, `declined`, `held`, `resumed`, `muted`, `unmuted`, `hangup`, `no_answer`, `abandoned`, `disconnected`, `signed_out`) |
| source | varchar(10) | no | — | | CHECK IN ('provider','agent','system') |
| occurred_at | timestamptz | no | now (app) | | |
| received_at | timestamptz | no | now (app) | | |
| actor_id | uuid | yes | NULL | FK | → `accounts_user` PROTECT; the agent or admin who acted |
| provider | varchar(30) | no | `''` | | set for provider events |
| provider_event_id | varchar(150) | yes | NULL | | NULL for agent/system events; deterministic for simulated events |
| applied | boolean | no | true | | false = recorded but did not change the call (late, out of order or repeated) |
| payload | jsonb | no | `'{}'` | | minimal; no numbers or secrets |

**Constraints (verified on Neon 2026-12-12):** PK; FKs `call_id`, `actor_id` (PROTECT); CHECK `calls_callevent_type_valid`, `calls_callevent_source_valid`; UNIQUE `calls_callevent_provider_event_unique` (provider, provider_event_id).

**Indexes:** `callevent_call_occ_idx` (call_id, occurred_at), for the timeline of one call; the unique key above, for idempotent ingestion.

**Deviation from the earlier proposal:** `applied` added, and the event vocabulary fixed for Phase 3A. The real-provider vocabulary is still to be mapped onto it (B018).

**Operational reference data (migration `calls.0002_seed_operational_permissions`, additive).** Grants `calls.handle_calls` to the `agent` group, and `calls.view_operations` and `calls.run_simulation` to the `super_admin` group. A missing group is skipped; the reverse migration does nothing. No call or presence rows are seeded.

### 6a. CallOutcome — `calls_calloutcome` · 🟢 Implemented (B036 / T023)
| Attribute | Value |
|---|---|
| Owning module | `calls` (rules `apps/calls/dispositions.py`; use case `calls.services.record_call_outcome`) |
| Business purpose | The agent's business result of a call and the call-to-customer relationship in the shared CRM. Separate from the telephony status (completed, missed, declined…), which it never changes. |
| BRDs / TDRs | B036 (Approved); T023, T021 (unchanged lifecycle), T020 |
| Data ownership & authorization | Recorded by the call's own agent (`calls.handle_calls`); another agent's call is reported as not found. Read by the agent for own calls. |
| Lifecycle | Set once per call. Repeating the same outcome returns it (retry); a different outcome is refused (`outcome_already_recorded`, 409). Corrections by supervisors are future work. |
| Sensitive information | `note` may contain personal data (B016/B025 pending). |
| Transaction boundaries | One transaction: lock the call row → resolve the customer in the CRM (lead capture) → optional lifecycle step → opportunity → outcome. All or nothing. |
| Concurrency concerns | Call row lock serialises outcome requests for one call; UNIQUE `call_id` is the final arbiter; CRM resolution serialises per phone number. No presence locks. |

**Outcomes**
| Code | Label (EN) | Customer | Opportunity | Lifecycle |
|---|---|---|---|---|
| `interested` | Interested / Save as lead | resolve by the call's number (existing kept; unknown created as lead with the agent-entered name) | `product_interest` | unchanged |
| `follow_up_required` | Follow-up required | as above | `enquiry` (with optional follow-up time) | unchanged |
| `wants_to_order` | Customer wants to order | as above | `order_request` | → `prospect` if active (never a purchase stage) |
| `general_enquiry` | General enquiry | the number's existing owner, if any; never created | — | unchanged |
| `not_interested` | Not interested | the number's existing owner, if any; never created | — | unchanged |
| `closed_without_saving` | Close without saving customer | none | — | unchanged |

Outcomes can be recorded once the call is `in_progress` or final (not while ringing). Customer details (name, interest, follow-up time) are refused for outcomes that do not save the customer. Existing customers are never changed, downgraded or deleted by an outcome.

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| call_id | uuid | no | — | FK, UK | → `calls_call` (PROTECT); one outcome per call |
| outcome | varchar(30) | no | — | | CHECK `calls_outcome_valid` |
| customer_id | uuid | yes | NULL | FK | → `crm.customer` (PROTECT) |
| customer_created | boolean | no | false | | true when this outcome created the customer |
| note | varchar(2000) | no | `''` | | agent's interaction note |
| recorded_by_id | uuid | no | — | FK | → `accounts_user` (PROTECT) |
| recorded_at | timestamptz | no | now | | |

**Constraints:** `calls_outcome_valid`; `calls_outcome_saved_has_customer` (saving outcomes need a customer); `calls_outcome_closed_no_customer`; `calls_outcome_created_consistent`.
**Indexes:** UNIQUE `call_id`; `calloutcome_customer_idx (customer_id, recorded_at) WHERE customer_id IS NOT NULL` (a customer's related calls); FK indexes.

### 7. CallLeg — `calls_callleg` · ⚪ Superseded 2026-12-14: legs are rows of `calls_call` (`leg`, `parent_call_id`, `transfer_mode`, §5). This separate table will not be created.
| Attribute | Value |
|---|---|
| Owning module | `calls` |
| Business purpose | Individual legs of a call for transfers and consultations (which agent was connected, when). |
| BRDs / TDRs | B018 (Blocked: PBX/media model); T011 |
| Data ownership & authorization | Written by `calls.services` from provider events. Read in the call detail view and handle-time KPIs. |
| Lifecycle / state transitions | `active → ended`. |
| Sensitive information | Linkage of agents to calls (low). |
| Retention / deletion | Same as Call (B025). |
| Transaction boundaries | Same transaction as the CallEvent that opens or closes the leg, under the Call row lock. |
| Concurrency concerns | Serialised by the parent Call lock. |
| Outstanding decisions / blockers | **Blocked on B018**: whether the provider exposes legs at all. It may be dropped if transfers are modelled by events only. |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| call_id | uuid | no | — | FK | → `calls_call` |
| agent_id | uuid | yes | NULL | FK | → `accounts_user` |
| leg_type | varchar(20) | no | — | | CHECK IN ('primary','transfer','consult') — proposed |
| started_at | timestamptz | no | — | | |
| ended_at | timestamptz | yes | NULL | | CHECK `ended_at >= started_at` |
| provider_leg_id | varchar(100) | yes | NULL | | opaque |

**Constraints**
- PK `id`.
- FK `call_id` ON DELETE CASCADE (composition).
- FK `agent_id` ON DELETE PROTECT.
- CHECK `calls_callleg_type_valid`.
- CHECK `calls_callleg_end_after_start`.
- UNIQUE `calls_callleg_provider_leg_unique` (`call_id, provider_leg_id`).

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| FK index | call_id | Legs of a call |
| `callleg_agent_start_idx` | agent_id, started_at | Agent handle time |

**Relationships and cardinality**
- Call 1 — 0..N CallLeg.
- USER 0..1 — 0..N CallLeg.

### 8. CallbackTask — `calls_callbacktask` · ⚪ Superseded 2026-12-14 by `calls_callback` (§9). Kept for history.
| Attribute | Value |
|---|---|
| Owning module | `calls` |
| Business purpose | Every missed call becomes an owned follow-up with a deadline, so no customer call goes unanswered (B023 option A: auto-assignment, target within 2 business hours, escalation if overdue). |
| BRDs / TDRs | B023 (Open), B033 (business hours), B032 (notifications); T010 (escalation job), T020 |
| Data ownership & authorization | Created by `calls.services` when a call ends as `missed`/`abandoned`. Assignee agents update their own tasks. Super Admin reassigns and sees all. |
| Lifecycle / state transitions | `open → assigned → in_progress → done`; `open/assigned → cancelled` (e.g. the customer called back and was served). `due_at` passing raises an escalation (a notification), not a status. |
| Sensitive information | Customer phone/linkage via the missed call. |
| Retention / deletion | Same as Call (B025). |
| Transaction boundaries | Creation happens in the same transaction as the missed-call status transition. Completion links `resolving_call_id` in one transaction. Notifications are sent via `on_commit`. |
| Concurrency concerns | **Claiming:** auto-assignment or "take next callback" uses `SELECT … FOR UPDATE SKIP LOCKED` on `status='open'`, so two agents never get the same task. One task per missed call is guaranteed by UNIQUE (`missed_call_id`). |
| Outstanding decisions / blockers | B023 (assignment rule, SLA, escalation target); B033 (business-hours SLA); B032 (notification channel). |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| missed_call_id | uuid | no | — | FK, UK | → `calls_call` |
| customer_id | uuid | yes | NULL | FK | → `crm.customer` (copied for listing; NULL if unknown) |
| callback_e164 | varchar(16) | no | `''` | | number to call back (E.164 or '') |
| assignee_id | uuid | yes | NULL | FK | → `accounts_user` |
| status | varchar(20) | no | `'open'` | | CHECK IN ('open','assigned','in_progress','done','cancelled') |
| due_at | timestamptz | no | — | | computed from B023 SLA + B033 calendar |
| escalated_at | timestamptz | yes | NULL | | set once by the escalation job |
| resolving_call_id | uuid | yes | NULL | FK | → `calls_call` (the callback call) |
| resolved_at | timestamptz | yes | NULL | | |
| created_at / updated_at | timestamptz | no | now / auto | | |

**Constraints**
- PK `id`.
- FKs `missed_call_id`, `customer_id`, `assignee_id` and `resolving_call_id`: all ON DELETE PROTECT.
- UNIQUE `calls_callbacktask_one_per_call` (`missed_call_id`).
- CHECK `calls_callbacktask_status_valid`.
- CHECK `calls_callbacktask_assigned_has_assignee` (status IN ('assigned','in_progress') ⇒ `assignee_id IS NOT NULL`).
- CHECK `calls_callbacktask_done_resolved` (status = 'done' ⇒ `resolved_at IS NOT NULL`).

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| `cb_assignee_status_idx` | assignee_id, status, due_at | "My callbacks" list sorted by deadline |
| `cb_open_due_idx` | due_at (partial `WHERE status IN ('open','assigned','in_progress')`) | Escalation job (overdue scan), SKIP LOCKED claiming |
| (unique) | missed_call_id | One task per missed call |

**Relationships and cardinality**
- Call (missed) 1 — 0..1 CallbackTask.
- Call (resolving) 0..1 — 0..N CallbackTask.
- USER 0..1 — 0..N CallbackTask.
- Customer 0..1 — 0..N CallbackTask.

### 9. Callback — `calls_callback` · 🟢 Implemented ([T025](../../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md); migration `calls.0004`, applied 2026-12-14)
| Attribute | Value |
|---|---|
| Owning module | `calls` |
| Business purpose | A missed inbound caller to call back (interim B023 defaults). One open callback per number; repeat misses increase its count. |
| Data ownership & authorization | Created by `calls.services` when an inbound call is missed (abandoned, queue timeout or all lines busy) and has a number. Agents with `calls.handle_calls` list, take, release, call and close callbacks. |
| Lifecycle | `open` → `reserved` (an agent takes it for `callback_reservation_seconds`) → `completed` (call connected, or closed as resolved) or `cancelled` (closed as not needed). A failed attempt or an expired reservation returns it to `open`. |
| Sensitive information | The caller's number. |
| Retention / deletion | Pending B025. |

| Column | PostgreSQL type | Null | Default | Constraints / notes |
|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK |
| number_e164 | varchar(16) | no | — | CHECK `^\+[1-9][0-9]{6,14}# Schema — Telephony, queues and calls

Scope: inbound queues and membership, published numbers, the provider-neutral call record and its lifecycle events, transfer legs, call outcomes (dispositions) and missed-call callbacks.

Governing: [B001](../../BRDs/B001-product-vision-and-long-term-capability-catalogue.md), [B005](../../BRDs/B005-browser-based-calling-without-physical-desk-phones.md) (Approved), [B018](../../BRDs/B018-telephony-carrier-and-connectivity-model-orange.md) / [B019](../../BRDs/B019-phone-numbers-lines-and-concurrent-call-capacity.md) (Blocked), [B020](../../BRDs/B020-inbound-routing-queues-and-ivr-design.md), [B021](../../BRDs/B021-outbound-dialing-modes-and-compliance.md), [B023](../../BRDs/B023-missed-call-and-callback-policy.md), [B031](../../BRDs/B031-reporting-kpis-and-export-requirements.md), [B033](../../BRDs/B033-business-working-hours-and-holiday-calendar.md) (Open); [T011](../../TDR/T011-telephony-integration-boundary-provider-neutral.md), [T009](../../TDR/T009-real-time-communication-django-channels.md), [T010](../../TDR/T010-background-processing-celery.md), [T020](../../TDR/T020-transactional-integrity-idempotency-and-asynchronous-processing.md) (Proposed). Conventions: [database.md](../database.md). Workflow detail: [transactional-workflows.md](./transactional-workflows.md).

Last updated: 2026-12-14 ([T025](../../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md): queue and routing, legs and transfer, callbacks, test calls; migration `calls.0004` applied) · 2026-12-13 (B036: call outcomes, §6a)

Status legend: 🟢 Implemented · 🔵 Approved requirement · 🟡 Proposed · 🔴 Blocked

> **Partly implemented.** `calls_call` and `calls_callevent` were **implemented on 2026-12-12** (Phase 3A, [T021](../../TDR/T021-simulated-telephony-presence-and-call-operations.md); migrations `calls.0001_initial` and `calls.0002_seed_operational_permissions`), with a **simulated** provider only. On 2026-12-14 [T025](../../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md) extended `calls_call` (queue, offers, legs, transfer, links to callbacks and follow-ups) and added `calls_callback` (§9); migration `calls.0004_queue_routing_transfer_callbacks` was applied to the Fine Touch Neon database after a read-only plan check, with row counts unchanged. Queues, queue membership, phone numbers, dispositions-as-a-table and a separate call-leg table remain proposals or blocked and may not be created until approved. Real telephony is blocked on Orange (B018). Every provider-specific detail is an **opaque string plus a `provider` column** (T011). No Orange-specific schema is assumed.

## ERD

```mermaid
erDiagram
  QUEUE ||--o{ QUEUE_MEMBERSHIP : "has [PROP B020]"
  USER ||--o{ QUEUE_MEMBERSHIP : "serves [PROP B020]"
  PHONE_NUMBER }o--o| QUEUE : "routes to [BLOCKED B018/B019]"
  CUSTOMER |o--o{ CALL : "party [PROP]"
  CALL ||--o| CALL_OUTCOME : "business outcome [IMPL B036]"
  CUSTOMER |o--o{ CALL_OUTCOME : "call-to-customer [IMPL B036]"
  USER ||--o{ CALL_OUTCOME : "recorded by [IMPL B036]"
  USER |o--o{ CALL : "handled by / initiated_by [IMPL T021]"
  QUEUE |o--o{ CALL : "via [PROP]"
  PHONE_NUMBER |o--o{ CALL : "dialled/presented [BLOCKED]"
  DISPOSITION |o--o{ CALL : "outcome [PROP B031]"
  CALL ||--o{ CALL_EVENT : "lifecycle [IMPL T021]"
  USER |o--o{ CALL_EVENT : "actor [IMPL T021]"
  CALL ||--o{ CALL_LEG : "legs [BLOCKED B018]"
  USER |o--o{ CALL_LEG : "agent on leg [BLOCKED]"
  CALL ||--o| CALLBACK_TASK : "missed -> [PROP B023]"
  CALL |o--o{ CALLBACK_TASK : "resolved by [PROP B023]"
  USER |o--o{ CALLBACK_TASK : "assigned [PROP B023]"
  CUSTOMER |o--o{ CALLBACK_TASK : "for [PROP]"

  USER { uuid id PK "accounts_user [IMPL]" }
  CUSTOMER { uuid id PK "crm.customer [IMPL B035]" }
  CALL_OUTCOME { uuid id PK "IMPL B036"
    uuid call_id FK "unique"
    string outcome
    uuid customer_id FK "nullable"
    bool customer_created
    string note
    uuid recorded_by_id FK }
  QUEUE { uuid id PK
    string code UK
    string label_ar
    string label_en
    string distribution
    bool is_active }
  QUEUE_MEMBERSHIP { uuid id PK
    uuid queue_id FK
    uuid user_id FK
    smallint priority }
  PHONE_NUMBER { uuid id PK
    string e164 UK
    uuid queue_id FK
    string provider
    string provider_number_id }
  DISPOSITION { uuid id PK
    string code UK
    string label_ar
    string label_en
    bool is_active }
  CALL { uuid id PK "IMPL"
    string direction
    string status
    string from_e164
    string to_e164
    uuid agent_id FK "IMPL"
    uuid initiated_by_id FK "IMPL"
    uuid customer_id FK "PROP"
    uuid queue_id FK "PROP"
    uuid phone_number_id FK "BLOCKED"
    uuid disposition_id FK "PROP"
    timestamptz started_at
    timestamptz answered_at
    timestamptz ended_at
    string end_reason "IMPL"
    bool on_hold "IMPL"
    bool muted "IMPL"
    string provider
    string provider_call_id
    uuid request_key "IMPL" }
  CALL_EVENT { uuid id PK "IMPL"
    uuid call_id FK
    string event_type
    string source
    timestamptz occurred_at
    timestamptz received_at
    string provider
    string provider_event_id
    uuid actor_id FK
    bool applied
    jsonb payload }
  CALL_LEG { uuid id PK
    uuid call_id FK
    uuid agent_id FK
    string leg_type
    timestamptz started_at
    timestamptz ended_at
    string provider_leg_id }
  CALLBACK_TASK { uuid id PK
    uuid missed_call_id FK
    uuid customer_id FK
    uuid assignee_id FK
    string status
    timestamptz due_at
    uuid resolving_call_id FK }
```

Module ownership and FK direction (database.md §4):
- `telephony` owns Queue, QueueMembership and PhoneNumber.
- `calls` owns Disposition, Call, CallEvent, CallLeg and CallbackTask.
- FKs point `calls → telephony`, `calls → customers`, `calls → accounts`, and `telephony → accounts`.

---

### 1. Queue — `telephony_queue` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `telephony` |
| Business purpose | An inbound queue callers wait in before an agent is offered the call (B020 option A: a single sales queue first, extensible to several). |
| BRDs / TDRs | B020 (Open), B003, B033; T011 |
| Data ownership & authorization | Configured by Super Admin via `telephony.services`. Read by routing (`telephony.selectors`) and reporting. Agents read-only. |
| Lifecycle / state transitions | `active ↔ inactive`. Never deleted while calls reference it. |
| Sensitive information | None. |
| Retention / deletion | Configuration; kept for reporting history. |
| Transaction boundaries | One configuration change plus its audit event per transaction. |
| Concurrency concerns | Negligible (admin configuration). |
| Outstanding decisions / blockers | B020: number of queues, IVR, distribution strategy, after-hours behaviour. Whether queue routing is done by our app or by the carrier/PBX (B018) decides whether this table drives routing or only labels calls. |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| code | varchar(50) | no | — | UK | stable slug, e.g. `sales` |
| label_ar | varchar(100) | no | — | | |
| label_en | varchar(100) | no | — | | |
| distribution | varchar(20) | no | `'longest_idle'` | | CHECK IN ('longest_idle','round_robin') — proposed per B020 option A |
| after_hours_action | varchar(20) | no | `'missed_call'` | | proposed; CHECK IN ('missed_call','voicemail') — B020 open |
| is_active | boolean | no | true | | |
| created_at / updated_at | timestamptz | no | now / auto | | |

**Constraints**
- PK `id`.
- UNIQUE `telephony_queue_code_unique` (`code`).
- CHECK `telephony_queue_distribution_valid`.
- CHECK `telephony_queue_after_hours_valid`.

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| (unique) | code | Routing lookup by code from the telephony adapter |

**Relationships and cardinality**
- Queue 1 — 0..N QueueMembership.
- Queue 0..1 — 0..N PhoneNumber.
- Queue 0..1 — 0..N Call.

### 2. QueueMembership — `telephony_queuemembership` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `telephony` |
| Business purpose | Which agents serve which queue, with an optional priority for future skills-based routing (B020 option B later). |
| BRDs / TDRs | B020, B022; T011 |
| Data ownership & authorization | Super Admin via `telephony.services`. Read by routing and the agent's own profile. |
| Lifecycle / state transitions | Added → removed (hard delete is acceptable: the history is in the audit trail and calls keep `queue_id` + `agent_id`). |
| Sensitive information | None. |
| Retention / deletion | Deleted when the membership ends; audited (B015). |
| Transaction boundaries | One membership change plus an audit event. |
| Concurrency concerns | UNIQUE (queue, user) prevents duplicates. |
| Outstanding decisions / blockers | B020 (skills/priority needed?), B030 (supervisor assignment rights). |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| queue_id | uuid | no | — | FK | → `telephony_queue` |
| user_id | uuid | no | — | FK | → `accounts_user` (agent) |
| priority | smallint | no | 0 | | proposed; CHECK `priority >= 0` |
| created_at | timestamptz | no | now | | |

**Constraints**
- PK `id`.
- FK `queue_id` ON DELETE CASCADE (pure link; the queue itself is never deleted in practice).
- FK `user_id` ON DELETE PROTECT.
- UNIQUE `telephony_queuemembership_unique` (`queue_id, user_id`).
- CHECK `telephony_queuemembership_priority_valid`.

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| (unique) | queue_id, user_id | Members of a queue (routing) |
| FK index | user_id | Queues of an agent |

**Relationships and cardinality**
- Queue 1 — 0..N QueueMembership.
- USER 1 — 0..N QueueMembership (Queue ↔ User M:N through this table).

### 3. PhoneNumber — `telephony_phonenumber` · 🔴 Blocked
| Attribute | Value |
|---|---|
| Owning module | `telephony` |
| Business purpose | The published numbers (DIDs) and where each one routes. |
| BRDs / TDRs | B018, B019 (Blocked); T011 |
| Data ownership & authorization | Super Admin via `telephony.services`, provisioned to match the carrier contract. Read by routing, outbound caller-ID selection and reporting. |
| Lifecycle / state transitions | `active ↔ inactive`. Never deleted while calls reference it. |
| Sensitive information | Business numbers (low). |
| Retention / deletion | Configuration; kept for history. |
| Transaction boundaries | One change plus an audit event. Provider provisioning (if any) happens outside the transaction. |
| Concurrency concerns | UNIQUE e164. |
| Outstanding decisions / blockers | **Blocked:** Orange product, the number of numbers and channels, how numbers are identified by the provider (B018/B019). |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| e164 | varchar(16) | no | — | UK | E.164 CHECK |
| label_ar / label_en | varchar(100) | no | `''` | | |
| queue_id | uuid | yes | NULL | FK | → `telephony_queue` (inbound routing target) |
| provider | varchar(30) | no | — | | opaque provider code (T011) |
| provider_number_id | varchar(100) | no | `''` | | opaque; format unknown (B018) |
| is_active | boolean | no | true | | |
| created_at / updated_at | timestamptz | no | now / auto | | |

**Constraints**
- PK `id`.
- UNIQUE `telephony_phonenumber_e164_unique`.
- CHECK `telephony_phonenumber_e164_format`.
- FK `queue_id` ON DELETE PROTECT.

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| (unique) | e164 | Resolve the dialled number on an inbound event |

**Relationships and cardinality**
- Queue 0..1 — 0..N PhoneNumber.
- PhoneNumber 0..1 — 0..N Call.

### 4. Disposition — `calls_disposition` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `calls` |
| Business purpose | Bilingual call-outcome codes chosen by the agent (e.g. sale, quotation, complaint, no answer), the basis of outcome KPIs (B031). |
| BRDs / TDRs | B031 (Open); T006 |
| Data ownership & authorization | Super Admin maintains the list via `calls.services`. Agents select from active codes. |
| Lifecycle / state transitions | `active ↔ inactive`. Never deleted once used (PROTECT). |
| Sensitive information | None. |
| Retention / deletion | Reference data; kept. |
| Transaction boundaries | One change plus an audit event. |
| Concurrency concerns | Negligible. |
| Outstanding decisions / blockers | B031: a configurable, KPI-oriented outcome list and whether a disposition is mandatory before wrap-up ends (B022). **Since 2026-12-13 (B036)** the six business outcomes needed for lead capture are a fixed vocabulary on `calls_calloutcome` (§6a); a configurable list, if B031 approves one, would extend it rather than replace it. |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| code | varchar(50) | no | — | UK | stable slug |
| label_ar | varchar(100) | no | — | | |
| label_en | varchar(100) | no | — | | |
| sort_order | smallint | no | 0 | | display order |
| is_active | boolean | no | true | | |
| created_at / updated_at | timestamptz | no | now / auto | | |

**Constraints**
- PK `id`.
- UNIQUE `calls_disposition_code_unique`.

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| (unique) | code | Lookup / seeding |

**Relationships and cardinality**
- Disposition 0..1 — 0..N Call.

### 5. Call — `calls_call` · 🟢 Implemented (Phase 3A, simulated provider; real-provider fields 🔴 B018)
| Attribute | Value |
|---|---|
| Owning module | `calls` |
| Business purpose | One customer call (inbound or outbound): parties, timing, the handling agent and the outcome. Later, recordings, transcripts and callbacks attach to it. |
| BRDs / TDRs | T021 (Implemented); B001, B005 (Approved); B018 (Blocked: real provider identifiers and events); B020, B021, B023, B031; T011, T020 |
| Data ownership & authorization | Created and changed only by `calls.services`. Agents (`calls.handle_calls`) create outbound calls and act on their **own** calls only; any other call returns 404. Super Admins (`calls.view_operations`) read all calls. Simulated incoming calls are created by a Super Admin with `calls.run_simulation`. |
| Lifecycle / state transitions | See below. |
| Sensitive information | Phone numbers (personal data) and the link to a person and time. Numbers never go into the audit log or into `CallEvent.payload`. |
| Retention / deletion | Pending **B025**. No deletion path exists. |
| Transaction boundaries | One use case = one transaction: lock the agent's presence row, then the call row; validate with `calls.lifecycle`; update; insert the CallEvent; change presence in the same transaction. Provider commands (originate, answer, hold, hang-up) run **after commit** through `transaction.on_commit`; with the simulated provider they are no-ops. |
| Concurrency concerns | Concurrent actions on one call are serialised by the row locks. A late or out-of-order event is recorded with `applied = false` and does not move the state. The partial unique index `calls_call_one_open_per_agent` is the final arbiter for "one call at a time per agent". |
| Outstanding decisions / blockers | B018 (real provider identifiers, events, transfer); B019 (business numbers: `from_e164` for outbound and `to_e164` for inbound stay `''`); B020 (queues); B021 (outbound modes); B023 (callbacks); B024 (recording); B030 (visibility for a future Supervisor). |

Lifecycle (implemented; pure rules in `apps/calls/lifecycle.py`):

```text
outbound: ringing ─(customer answers)→ in_progress ─(agent or customer hangs up)→ completed
          ringing ─(no answer)→ no_answer        ringing ─(agent ends)→ cancelled
inbound:  ringing ─(agent answers)→ in_progress → completed
          ringing ─(agent declines)→ declined     ringing ─(caller hangs up)→ missed
in_progress: hold ⇄ resume, mute ⇄ unmute (flags; only while connected)
sign-out or lost connection: ringing → missed (inbound) | cancelled (outbound); in_progress → failed
final statuses: completed, missed, declined, no_answer, cancelled, failed (no transition out)
```

- Repeating an action that already took effect (double click, retry) is a no-op.
- Ending an already-ended call is a no-op. Any other action on an ended call returns `call_ended` (409).
- An action invalid in the current state returns `invalid_call_state` (409).

**Duration definitions** (consistent in the API, history and overview):
- **Talk time** = `ended_at − answered_at` for answered calls (to the server time while connected). It is empty (API `talk_seconds: null`) until the call is answered, and stays empty for calls never answered. (Corrected 2026-12-13: an earlier version said 0, which did not match the implementation.)
- **Total time** = `ended_at − started_at`.
- Both run live (against the server clock) while the call is open.
- **Average talk time** on the overview = the mean talk time of today's `completed` calls.

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| direction | varchar(10) | no | — | | CHECK IN ('inbound','outbound') |
| status | varchar(20) | no | — | | CHECK IN (statuses above) |
| from_e164 | varchar(16) | no | `''` | | customer number for inbound; `''` for outbound until business numbers exist (B019) |
| to_e164 | varchar(16) | no | `''` | | customer number for outbound; `''` for inbound |
| agent_id | uuid | yes | NULL | FK | → `accounts_user` PROTECT; the handling agent (always set in Phase 3A) |
| initiated_by_id | uuid | yes | NULL | FK | → `accounts_user` PROTECT; the Super Admin who started a simulated incoming call |
| started_at | timestamptz | no | now (app) | | |
| answered_at | timestamptz | yes | NULL | | |
| ended_at | timestamptz | yes | NULL | | |
| end_reason | varchar(30) | no | `''` | | `''` while open; CHECK IN (`agent_hangup`, `remote_hangup`, `declined`, `no_answer`, `caller_abandoned`, `cancelled`, `agent_signed_out`, `agent_disconnected`) |
| on_hold | boolean | no | false | | |
| muted | boolean | no | false | | |
| provider | varchar(30) | no | — | | CHECK not empty; `'simulated'` for every Phase 3A call |
| provider_call_id | varchar(100) | yes | NULL | | opaque; `sim-…` for simulated calls |
| request_key | uuid | yes | NULL | | client idempotency key for "place call" |
| created_at / updated_at | timestamptz | no | now / auto | | |

**Constraints (verified on Neon 2026-12-12)**
- PK; FKs `agent_id` and `initiated_by_id` (ON DELETE PROTECT).
- CHECK `calls_call_direction_valid`, `calls_call_status_valid`, `calls_call_end_reason_valid`.
- CHECK `calls_call_end_after_start` and `calls_call_answer_after_start`.
- CHECK `calls_call_final_has_end`: a final status has `ended_at` and an `end_reason`; an open status has neither.
- CHECK `calls_call_answered_status`: `answered_at` is set only for `in_progress`, `completed` or `failed`.
- CHECK `calls_call_connected_answered`: `in_progress` and `completed` require `answered_at`.
- CHECK `calls_call_controls_connected`: hold and mute only while `in_progress`.
- CHECK `calls_call_e164_format`: each number is `''` or `^\+[1-9][0-9]{6,14}$`.
- CHECK `calls_call_provider_set`.
- UNIQUE `calls_call_provider_call_unique` (provider, provider_call_id).
- UNIQUE `calls_call_request_key_unique` (agent_id, request_key).
- Partial UNIQUE `calls_call_one_open_per_agent` (agent_id) WHERE status IN ('ringing','in_progress').

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| `call_started_idx` | started_at | Organisation call history, today's figures |
| `call_agent_start_idx` | agent_id, started_at | An agent's own history, per-agent figures |
| `call_open_idx` | status (partial `WHERE status IN open`) | Calls in progress on the overview |
| (unique) | provider, provider_call_id | Mapping provider events to the call (idempotent create) |
| (unique, partial) | agent_id WHERE open | One open call per agent |

**Relationships and cardinality**
- USER (agent) 0..1 — 0..N Call; USER (initiated_by) 0..1 — 0..N Call.
- Call 1 — 0..N CallEvent.
- Call 0..1 — 0..N AgentPresence (current call) and PresenceEvent ([presence.md](./presence.md)).
- Customer, Queue, PhoneNumber, Disposition, CallLeg, Recording and CallbackTask links: not implemented (still 🟡/🔴 below).

**Deviation from the earlier proposal (2026-12-12):**
- Statuses: `ringing`, `in_progress` and the final set above, instead of `dialing`/`queued`/`offered`/`ended`/`abandoned`.
- Added: `end_reason`, `on_hold`, `muted`, `request_key` and `initiated_by_id`.
- Not added (their governing decisions are open or blocked): `customer_id`, `queue_id`, `phone_number_id`, `disposition_id`, `notes` and `call_cust_start_idx`.
- 2026-12-13 (B036): the call-to-customer relationship and the agent's business outcome live in the separate table `calls_calloutcome` (§6a), so `calls_call`, its lifecycle and its events are unchanged. Existing calls are not backfilled.
- `provider` is required; Phase 3A always uses `'simulated'`.

**Revision 2026-12-14 ([T025](../../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md); migration `calls.0004_queue_routing_transfer_callbacks`, applied)**

New statuses and lifecycle:
- `queued` is an open status with **no agent**: an inbound call waits in the FIFO queue until it is offered (`ringing` with an agent). Open statuses are `queued`, `ringing`, `in_progress`.
- Declining or not answering an offer returns the call to `queued` (event `requeued`); it no longer ends the call.
- New end reasons: `busy`, `queue_timeout`, `capacity_exceeded`, `transferred`, `transfer_cancelled`, `provider_failure`. The full list is `agent_hangup`, `remote_hangup`, `declined`, `no_answer`, `busy`, `caller_abandoned`, `cancelled`, `agent_signed_out`, `agent_disconnected`, `queue_timeout`, `capacity_exceeded`, `transferred`, `transfer_cancelled`, `provider_failure`.
- Calls whose `provider` is `simulated` are **test calls**: identical rules, flagged in the API and excluded from figures by default.

New columns:

| Column | PostgreSQL type | Null | Default | Constraints / notes |
|---|---|---|---|---|
| leg | varchar(10) | no | `'customer'` | CHECK IN ('customer','transfer','consult') |
| parent_call_id | uuid | yes | NULL | FK → `calls_call` PROTECT; the call a transfer or consultation leg belongs to |
| transfer_mode | varchar(10) | no | `''` | `''` for customer legs; `blind` or `attended` for transfer legs; `attended` for consult legs |
| queued_at | timestamptz | yes | NULL | arrival in the queue (FIFO order) |
| offered_at | timestamptz | yes | NULL | start of the current offer (offer timeout) |
| offer_count | integer (≥ 0) | no | 0 | how many times the call was offered |
| callback_id | uuid | yes | NULL | FK → `calls_callback` PROTECT; the callback this outbound call works |
| follow_up_id | uuid | yes | NULL | FK → `leads_opportunity` PROTECT; the follow-up this outbound call works |

Constraints replaced or added:
- `calls_call_final_has_end_v2` (replaces `calls_call_final_has_end`): a final status has `ended_at` and an `end_reason`; `queued`, `ringing` and `in_progress` have neither.
- `calls_call_agent_by_status`: `queued` has no agent and a `queued_at`; `ringing` and `in_progress` have an agent.
- `calls_call_leg_valid` and `calls_call_leg_parent`: customer legs have no parent and no transfer mode; transfer legs have a parent and `blind`/`attended`; consult legs have a parent and `attended`.
- Partial UNIQUE `calls_call_one_open_transfer` (parent_call_id) WHERE status IN open: one open transfer or consultation per call.
- `calls_call_one_open_per_agent` now applies to `ringing` and `in_progress` only (a queued call has no agent).
- The status and end-reason CHECKs were re-created with the new values.

New indexes:

| Index | Columns | Serves |
|---|---|---|
| `call_queue_fifo_idx` | started_at, id WHERE status = 'queued' | Next call to offer (FIFO) |
| `call_offer_idx` | offered_at WHERE status = 'ringing' | Offer-timeout sweep |
| `call_open_idx` | status WHERE status IN ('queued','ringing','in_progress') | Live and waiting calls (re-created with `queued`) |

Concurrency: assignment runs one call per transaction; the agent's presence row is locked first, then the oldest queued call is taken with `FOR UPDATE SKIP LOCKED`. Capacity is checked under a transaction-scoped PostgreSQL advisory lock. These database behaviours are **not yet verified by tests** (no isolated test database).

### 6. CallEvent — `calls_callevent` · 🟢 Implemented (real-provider vocabulary 🔴 B018)
| Attribute | Value |
|---|---|
| Owning module | `calls` |
| Business purpose | Append-only lifecycle log of a call, built from agent actions, provider events and system events. It is the call timeline shown on the call detail screen, and the basis for timing KPIs and dispute investigation. |
| BRDs / TDRs | T021; B001, B018 (vocabulary), B031; T011, T020 |
| Data ownership & authorization | Inserted only by `calls.services`; never updated or deleted. Shown with the call detail, under the same visibility rules as the call. |
| Sensitive information | No phone numbers or secrets in `payload` (Phase 3A writes `{}`). |
| Retention / deletion | Same as Call (B025). |
| Transaction boundaries | Inserted in the same transaction as the Call change it causes. A provider event first inserts its CallEvent in a savepoint. If the UNIQUE (provider, provider_event_id) constraint rejects it, the event is a duplicate and the call is not touched (idempotent). |
| Concurrency concerns | Duplicate provider events (retries) are absorbed by the unique constraint. `occurred_at` (event time) orders the timeline; `received_at` records when the server stored it. |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| call_id | uuid | no | — | FK | → `calls_call` PROTECT |
| event_type | varchar(30) | no | — | | CHECK IN (`initiated`, `ringing`, `answered`, `declined`, `held`, `resumed`, `muted`, `unmuted`, `hangup`, `no_answer`, `abandoned`, `disconnected`, `signed_out`) |
| source | varchar(10) | no | — | | CHECK IN ('provider','agent','system') |
| occurred_at | timestamptz | no | now (app) | | |
| received_at | timestamptz | no | now (app) | | |
| actor_id | uuid | yes | NULL | FK | → `accounts_user` PROTECT; the agent or admin who acted |
| provider | varchar(30) | no | `''` | | set for provider events |
| provider_event_id | varchar(150) | yes | NULL | | NULL for agent/system events; deterministic for simulated events |
| applied | boolean | no | true | | false = recorded but did not change the call (late, out of order or repeated) |
| payload | jsonb | no | `'{}'` | | minimal; no numbers or secrets |

**Constraints (verified on Neon 2026-12-12):** PK; FKs `call_id`, `actor_id` (PROTECT); CHECK `calls_callevent_type_valid`, `calls_callevent_source_valid`; UNIQUE `calls_callevent_provider_event_unique` (provider, provider_event_id).

**Indexes:** `callevent_call_occ_idx` (call_id, occurred_at), for the timeline of one call; the unique key above, for idempotent ingestion.

**Deviation from the earlier proposal:** `applied` added, and the event vocabulary fixed for Phase 3A. The real-provider vocabulary is still to be mapped onto it (B018).

**Operational reference data (migration `calls.0002_seed_operational_permissions`, additive).** Grants `calls.handle_calls` to the `agent` group, and `calls.view_operations` and `calls.run_simulation` to the `super_admin` group. A missing group is skipped; the reverse migration does nothing. No call or presence rows are seeded.

### 6a. CallOutcome — `calls_calloutcome` · 🟢 Implemented (B036 / T023)
| Attribute | Value |
|---|---|
| Owning module | `calls` (rules `apps/calls/dispositions.py`; use case `calls.services.record_call_outcome`) |
| Business purpose | The agent's business result of a call and the call-to-customer relationship in the shared CRM. Separate from the telephony status (completed, missed, declined…), which it never changes. |
| BRDs / TDRs | B036 (Approved); T023, T021 (unchanged lifecycle), T020 |
| Data ownership & authorization | Recorded by the call's own agent (`calls.handle_calls`); another agent's call is reported as not found. Read by the agent for own calls. |
| Lifecycle | Set once per call. Repeating the same outcome returns it (retry); a different outcome is refused (`outcome_already_recorded`, 409). Corrections by supervisors are future work. |
| Sensitive information | `note` may contain personal data (B016/B025 pending). |
| Transaction boundaries | One transaction: lock the call row → resolve the customer in the CRM (lead capture) → optional lifecycle step → opportunity → outcome. All or nothing. |
| Concurrency concerns | Call row lock serialises outcome requests for one call; UNIQUE `call_id` is the final arbiter; CRM resolution serialises per phone number. No presence locks. |

**Outcomes**
| Code | Label (EN) | Customer | Opportunity | Lifecycle |
|---|---|---|---|---|
| `interested` | Interested / Save as lead | resolve by the call's number (existing kept; unknown created as lead with the agent-entered name) | `product_interest` | unchanged |
| `follow_up_required` | Follow-up required | as above | `enquiry` (with optional follow-up time) | unchanged |
| `wants_to_order` | Customer wants to order | as above | `order_request` | → `prospect` if active (never a purchase stage) |
| `general_enquiry` | General enquiry | the number's existing owner, if any; never created | — | unchanged |
| `not_interested` | Not interested | the number's existing owner, if any; never created | — | unchanged |
| `closed_without_saving` | Close without saving customer | none | — | unchanged |

Outcomes can be recorded once the call is `in_progress` or final (not while ringing). Customer details (name, interest, follow-up time) are refused for outcomes that do not save the customer. Existing customers are never changed, downgraded or deleted by an outcome.

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| call_id | uuid | no | — | FK, UK | → `calls_call` (PROTECT); one outcome per call |
| outcome | varchar(30) | no | — | | CHECK `calls_outcome_valid` |
| customer_id | uuid | yes | NULL | FK | → `crm.customer` (PROTECT) |
| customer_created | boolean | no | false | | true when this outcome created the customer |
| note | varchar(2000) | no | `''` | | agent's interaction note |
| recorded_by_id | uuid | no | — | FK | → `accounts_user` (PROTECT) |
| recorded_at | timestamptz | no | now | | |

**Constraints:** `calls_outcome_valid`; `calls_outcome_saved_has_customer` (saving outcomes need a customer); `calls_outcome_closed_no_customer`; `calls_outcome_created_consistent`.
**Indexes:** UNIQUE `call_id`; `calloutcome_customer_idx (customer_id, recorded_at) WHERE customer_id IS NOT NULL` (a customer's related calls); FK indexes.

### 7. CallLeg — `calls_callleg` · ⚪ Superseded 2026-12-14: legs are rows of `calls_call` (`leg`, `parent_call_id`, `transfer_mode`, §5). This separate table will not be created.
| Attribute | Value |
|---|---|
| Owning module | `calls` |
| Business purpose | Individual legs of a call for transfers and consultations (which agent was connected, when). |
| BRDs / TDRs | B018 (Blocked: PBX/media model); T011 |
| Data ownership & authorization | Written by `calls.services` from provider events. Read in the call detail view and handle-time KPIs. |
| Lifecycle / state transitions | `active → ended`. |
| Sensitive information | Linkage of agents to calls (low). |
| Retention / deletion | Same as Call (B025). |
| Transaction boundaries | Same transaction as the CallEvent that opens or closes the leg, under the Call row lock. |
| Concurrency concerns | Serialised by the parent Call lock. |
| Outstanding decisions / blockers | **Blocked on B018**: whether the provider exposes legs at all. It may be dropped if transfers are modelled by events only. |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| call_id | uuid | no | — | FK | → `calls_call` |
| agent_id | uuid | yes | NULL | FK | → `accounts_user` |
| leg_type | varchar(20) | no | — | | CHECK IN ('primary','transfer','consult') — proposed |
| started_at | timestamptz | no | — | | |
| ended_at | timestamptz | yes | NULL | | CHECK `ended_at >= started_at` |
| provider_leg_id | varchar(100) | yes | NULL | | opaque |

**Constraints**
- PK `id`.
- FK `call_id` ON DELETE CASCADE (composition).
- FK `agent_id` ON DELETE PROTECT.
- CHECK `calls_callleg_type_valid`.
- CHECK `calls_callleg_end_after_start`.
- UNIQUE `calls_callleg_provider_leg_unique` (`call_id, provider_leg_id`).

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| FK index | call_id | Legs of a call |
| `callleg_agent_start_idx` | agent_id, started_at | Agent handle time |

**Relationships and cardinality**
- Call 1 — 0..N CallLeg.
- USER 0..1 — 0..N CallLeg.

### 8. CallbackTask — `calls_callbacktask` · ⚪ Superseded 2026-12-14 by `calls_callback` (§9). Kept for history.
| Attribute | Value |
|---|---|
| Owning module | `calls` |
| Business purpose | Every missed call becomes an owned follow-up with a deadline, so no customer call goes unanswered (B023 option A: auto-assignment, target within 2 business hours, escalation if overdue). |
| BRDs / TDRs | B023 (Open), B033 (business hours), B032 (notifications); T010 (escalation job), T020 |
| Data ownership & authorization | Created by `calls.services` when a call ends as `missed`/`abandoned`. Assignee agents update their own tasks. Super Admin reassigns and sees all. |
| Lifecycle / state transitions | `open → assigned → in_progress → done`; `open/assigned → cancelled` (e.g. the customer called back and was served). `due_at` passing raises an escalation (a notification), not a status. |
| Sensitive information | Customer phone/linkage via the missed call. |
| Retention / deletion | Same as Call (B025). |
| Transaction boundaries | Creation happens in the same transaction as the missed-call status transition. Completion links `resolving_call_id` in one transaction. Notifications are sent via `on_commit`. |
| Concurrency concerns | **Claiming:** auto-assignment or "take next callback" uses `SELECT … FOR UPDATE SKIP LOCKED` on `status='open'`, so two agents never get the same task. One task per missed call is guaranteed by UNIQUE (`missed_call_id`). |
| Outstanding decisions / blockers | B023 (assignment rule, SLA, escalation target); B033 (business-hours SLA); B032 (notification channel). |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| missed_call_id | uuid | no | — | FK, UK | → `calls_call` |
| customer_id | uuid | yes | NULL | FK | → `crm.customer` (copied for listing; NULL if unknown) |
| callback_e164 | varchar(16) | no | `''` | | number to call back (E.164 or '') |
| assignee_id | uuid | yes | NULL | FK | → `accounts_user` |
| status | varchar(20) | no | `'open'` | | CHECK IN ('open','assigned','in_progress','done','cancelled') |
| due_at | timestamptz | no | — | | computed from B023 SLA + B033 calendar |
| escalated_at | timestamptz | yes | NULL | | set once by the escalation job |
| resolving_call_id | uuid | yes | NULL | FK | → `calls_call` (the callback call) |
| resolved_at | timestamptz | yes | NULL | | |
| created_at / updated_at | timestamptz | no | now / auto | | |

**Constraints**
- PK `id`.
- FKs `missed_call_id`, `customer_id`, `assignee_id` and `resolving_call_id`: all ON DELETE PROTECT.
- UNIQUE `calls_callbacktask_one_per_call` (`missed_call_id`).
- CHECK `calls_callbacktask_status_valid`.
- CHECK `calls_callbacktask_assigned_has_assignee` (status IN ('assigned','in_progress') ⇒ `assignee_id IS NOT NULL`).
- CHECK `calls_callbacktask_done_resolved` (status = 'done' ⇒ `resolved_at IS NOT NULL`).

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| `cb_assignee_status_idx` | assignee_id, status, due_at | "My callbacks" list sorted by deadline |
| `cb_open_due_idx` | due_at (partial `WHERE status IN ('open','assigned','in_progress')`) | Escalation job (overdue scan), SKIP LOCKED claiming |
| (unique) | missed_call_id | One task per missed call |

**Relationships and cardinality**
- Call (missed) 1 — 0..1 CallbackTask.
- Call (resolving) 0..1 — 0..N CallbackTask.
- USER 0..1 — 0..N CallbackTask.
- Customer 0..1 — 0..N CallbackTask.
 |
| status | varchar(20) | no | `'open'` | CHECK IN ('open','reserved','completed','cancelled') |
| source | varchar(20) | no | `'missed_call'` | CHECK IN ('missed_call') |
| source_call_id | uuid | yes | NULL | FK → `calls_call` PROTECT; the latest missed call |
| is_test | boolean | no | false | created from a test call |
| missed_count | integer | no | 1 | |
| attempt_count | integer | no | 0 | callback attempts made |
| reserved_by_id | uuid | yes | NULL | FK → `accounts_user` PROTECT |
| reserved_until | timestamptz | yes | NULL | |
| closed_by_id | uuid | yes | NULL | FK → `accounts_user` PROTECT |
| closed_at | timestamptz | yes | NULL | |
| created_at / updated_at | timestamptz | no | now / auto | |

Constraints:
- `calls_callback_reservation_consistent`: `reserved` has `reserved_by_id` and `reserved_until`; other statuses have neither.
- `calls_callback_closed_consistent`: `completed`/`cancelled` have `closed_at`; open ones do not.
- Partial UNIQUE `calls_callback_one_active_per_number` (number_e164) WHERE status IN ('open','reserved'). **Prepared 2026-12-18, not applied** (`calls.0005`): replaced by `calls_callback_one_active_per_number_kind` (number_e164, is_test), so test and real callbacks never block or absorb each other. Since 2026-12-18 the dispatcher, callback lists, preview, missed-call registration and open-callback counts also filter by the active provider's kind (`apps/calls/scope.py`).
- Partial UNIQUE `calls_callback_one_reservation_per_agent` (reserved_by_id) WHERE status = 'reserved'.
- Index `callback_open_idx` (created_at) WHERE status IN ('open','reserved').

## Open questions
- **B018 (Blocked):** carrier/PBX model, provider identifiers for calls, events and legs, event vocabulary, whether routing happens in our app or the PBX. Decides PhoneNumber, CallLeg and the Call/CallEvent provider columns.
- **B019 (Blocked):** numbers and channels.
- **B020:** queues, IVR, distribution, after-hours handling.
- **B021:** outbound modes (click-to-call / preview first).
- **B022:** presence and wrap-up (interaction with call status; see [presence.md](./presence.md)).
- **B023:** callback assignment, SLA, escalation.
- **B024/B025:** recording flag on calls; call-metadata retention.
- **B031:** disposition list and KPIs.
- **B030 / T005:** call visibility rules per role.
- **T020:** transaction, idempotency and on_commit publication rules used above (implemented for Call/CallEvent in Phase 3A).
- **Transfer:** not implemented. It depends on B018 (PBX model), CallLeg (blocked) and B030 (who may receive transfers).
- **Real provider:** event-ingestion endpoint, signature verification and the mapping of the provider's vocabulary onto the implemented statuses and events (B018).
