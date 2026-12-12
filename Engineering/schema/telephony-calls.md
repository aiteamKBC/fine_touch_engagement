# Schema — Telephony, queues and calls

Scope: inbound queues and membership, published numbers, the provider-neutral call record and its lifecycle events, transfer legs, call outcomes (dispositions) and missed-call callbacks.

Governing: [B001](../../BRDs/B001-product-vision-and-long-term-capability-catalogue.md), [B005](../../BRDs/B005-browser-based-calling-without-physical-desk-phones.md) (Approved), [B018](../../BRDs/B018-telephony-carrier-and-connectivity-model-orange.md) / [B019](../../BRDs/B019-phone-numbers-lines-and-concurrent-call-capacity.md) (Blocked), [B020](../../BRDs/B020-inbound-routing-queues-and-ivr-design.md), [B021](../../BRDs/B021-outbound-dialing-modes-and-compliance.md), [B023](../../BRDs/B023-missed-call-and-callback-policy.md), [B031](../../BRDs/B031-reporting-kpis-and-export-requirements.md), [B033](../../BRDs/B033-business-working-hours-and-holiday-calendar.md) (Open); [T011](../../TDR/T011-telephony-integration-boundary-provider-neutral.md), [T009](../../TDR/T009-real-time-communication-django-channels.md), [T010](../../TDR/T010-background-processing-celery.md), [T020](../../TDR/T020-transactional-integrity-idempotency-and-asynchronous-processing.md) (Proposed). Conventions: [database.md](../database.md). Workflow detail: [transactional-workflows.md](./transactional-workflows.md).

Last updated: 2026-12-12

Status legend: 🟢 Implemented · 🔵 Approved requirement · 🟡 Proposed · 🔴 Blocked

> **Design proposal.** No table in this document exists or may be created until approved (Batch 2 / later batches). The telephony phase is blocked on Orange (B018). Every provider-specific detail is an **opaque string plus a `provider` column** (T011). No Orange-specific schema is assumed.

## ERD

```mermaid
erDiagram
  QUEUE ||--o{ QUEUE_MEMBERSHIP : "has [PROP B020]"
  USER ||--o{ QUEUE_MEMBERSHIP : "serves [PROP B020]"
  PHONE_NUMBER }o--o| QUEUE : "routes to [BLOCKED B018/B019]"
  CUSTOMER |o--o{ CALL : "party [PROP]"
  USER |o--o{ CALL : "handled by [PROP]"
  QUEUE |o--o{ CALL : "via [PROP]"
  PHONE_NUMBER |o--o{ CALL : "dialled/presented [BLOCKED]"
  DISPOSITION |o--o{ CALL : "outcome [PROP B031]"
  CALL ||--o{ CALL_EVENT : "lifecycle [PROP]"
  CALL ||--o{ CALL_LEG : "legs [BLOCKED B018]"
  USER |o--o{ CALL_LEG : "agent on leg [BLOCKED]"
  CALL ||--o| CALLBACK_TASK : "missed -> [PROP B023]"
  CALL |o--o{ CALLBACK_TASK : "resolved by [PROP B023]"
  USER |o--o{ CALLBACK_TASK : "assigned [PROP B023]"
  CUSTOMER |o--o{ CALLBACK_TASK : "for [PROP]"

  USER { uuid id PK "accounts_user [IMPL]" }
  CUSTOMER { uuid id PK "customers_customer [PROP]" }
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
  CALL { uuid id PK
    string direction
    string status
    string from_e164
    string to_e164
    uuid customer_id FK
    uuid agent_id FK
    uuid queue_id FK
    uuid phone_number_id FK
    uuid disposition_id FK
    timestamptz started_at
    timestamptz answered_at
    timestamptz ended_at
    string provider
    string provider_call_id }
  CALL_EVENT { uuid id PK
    uuid call_id FK
    string event_type
    timestamptz occurred_at
    timestamptz received_at
    string provider
    string provider_event_id
    uuid actor_id FK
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
| Outstanding decisions / blockers | B031: the outcome list and whether a disposition is mandatory before wrap-up ends (B022). |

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

### 5. Call — `calls_call` · 🟡 Proposed (provider fields 🔴 B018)
| Attribute | Value |
|---|---|
| Owning module | `calls` |
| Business purpose | One customer call (inbound or outbound): parties, timing, handling agent, queue, outcome. It is the hub that recordings, transcripts and callbacks hang off. |
| BRDs / TDRs | B001, B005 (Approved); B018 (Blocked: provider identifiers/events); B020, B021, B023, B031; T011, T009, T020 |
| Data ownership & authorization | Created and changed only by `calls.services`: from telephony adapter events (inbound) or an agent's click-to-call (outbound, B021). Agents see their own calls plus calls of customers they handle (T005/B030 open). Super Admin sees all. |
| Lifecycle / state transitions | See below. |
| Sensitive information | Phone numbers, linkage to a person, timing. Personal data. |
| Retention / deletion | Pending **B025** (proposed 5 years for metadata). Recording/transcript purge does not delete the call row. |
| Transaction boundaries | Each state transition = one transaction: lock the call (`select_for_update`), validate the transition, update the status/timestamps, insert the CallEvent, and (if approved) an audit event. Real-time broadcast (T009) and Celery tasks are published with `transaction.on_commit`. **Provider API calls (answer, transfer, hang-up commands) happen outside the transaction**; their results arrive as new events. |
| Concurrency concerns | Concurrent events for one call (e.g. "answered" and "hangup" webhooks racing) are serialised by the row lock. Out-of-order events are resolved by the transition table (a late "ringing" after "ended" is ignored, but still recorded as a CallEvent). Duplicate provider call creation is prevented by UNIQUE (provider, provider_call_id). |
| Outstanding decisions / blockers | B018 (provider identifiers, event vocabulary, whether the PBX or our app owns the queue); B021 (outbound modes); B024 (recording flag); B030 (visibility). |

Lifecycle (statuses are proposed; final vocabulary depends on B018):

```text
inbound:  ringing → queued → offered → in_progress → ended
outbound: dialing → ringing → in_progress → ended
any non-final → missed | abandoned | failed   (final)
final statuses: ended, missed, abandoned, failed   (no transition out of a final status)
```

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| direction | varchar(10) | no | — | | CHECK IN ('inbound','outbound') |
| status | varchar(20) | no | — | | CHECK IN (statuses above) |
| from_e164 | varchar(16) | no | `''` | | `''` when withheld; E.164 CHECK when present |
| to_e164 | varchar(16) | no | `''` | | |
| customer_id | uuid | yes | NULL | FK | → `customers_customer`; NULL = unknown caller |
| agent_id | uuid | yes | NULL | FK | → `accounts_user`; the agent who handled it (NULL if missed) |
| queue_id | uuid | yes | NULL | FK | → `telephony_queue` |
| phone_number_id | uuid | yes | NULL | FK | → `telephony_phonenumber` (🔴) |
| disposition_id | uuid | yes | NULL | FK | → `calls_disposition` |
| notes | text | no | `''` | | agent notes |
| started_at | timestamptz | no | — | | first event time |
| answered_at | timestamptz | yes | NULL | | |
| ended_at | timestamptz | yes | NULL | | |
| provider | varchar(30) | no | `''` | | opaque (T011); `''` until the provider is known |
| provider_call_id | varchar(100) | yes | NULL | | opaque; NULL until known (nullable unique) |
| created_at / updated_at | timestamptz | no | now / auto | | |

**Constraints**
- PK `id`.
- FKs `customer_id`, `agent_id`, `queue_id`, `phone_number_id`, `disposition_id`: all ON DELETE PROTECT.
- CHECK `calls_call_direction_valid`.
- CHECK `calls_call_status_valid`.
- CHECK `calls_call_end_after_start` (`ended_at IS NULL OR ended_at >= started_at`).
- CHECK `calls_call_answer_after_start` (`answered_at IS NULL OR answered_at >= started_at`).
- CHECK `calls_call_final_has_end` (final status ⇒ `ended_at IS NOT NULL`).
- CHECK `calls_call_e164_format` (each number `''` or E.164).
- UNIQUE `calls_call_provider_call_unique` (`provider, provider_call_id`). NULLs are distinct, so calls without a provider ID are allowed.

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| `call_started_idx` | started_at | Call history, daily reports (B031) |
| `call_agent_start_idx` | agent_id, started_at | "My calls", per-agent KPIs |
| `call_cust_start_idx` | customer_id, started_at | Customer interaction history during a call |
| `call_open_idx` | status (partial `WHERE status NOT IN final`) | Live board of in-progress calls |
| (unique) | provider, provider_call_id | Mapping provider events to the call (idempotent create) |

**Relationships and cardinality**
- Customer 0..1 — 0..N Call.
- USER (agent) 0..1 — 0..N Call.
- Queue 0..1 — 0..N Call.
- Disposition 0..1 — 0..N Call.
- Call 1 — 0..N CallEvent.
- Call 1 — 0..N CallLeg.
- Call 1 — 0..1 Recording ([recordings-ai.md](./recordings-ai.md)).
- Call 1 — 0..1 CallbackTask (as the missed call).

### 6. CallEvent — `calls_callevent` · 🟡 Proposed (event vocabulary 🔴 B018)
| Attribute | Value |
|---|---|
| Owning module | `calls` |
| Business purpose | Append-only lifecycle log of a call (ringing, queued, offered, answered, hold, transfer, hang-up, …), from provider events and agent actions. Basis for timing KPIs and dispute investigation. |
| BRDs / TDRs | B001, B018 (vocabulary), B031; T011, T020 |
| Data ownership & authorization | Inserted only by `calls.services` (never updated or deleted). Read by call detail views and reporting. |
| Lifecycle / state transitions | Insert-only. |
| Sensitive information | May contain phone numbers in `payload`. Payloads are minimised to what is needed. |
| Retention / deletion | Same as Call (B025). |
| Transaction boundaries | Inserted in the same transaction as the Call status change it causes. A duplicate event is detected by the UNIQUE constraint, and the transaction does nothing (idempotent). |
| Concurrency concerns | **Duplicate telecom events** (provider retries) are absorbed by UNIQUE (provider, provider_event_id): `INSERT … ON CONFLICT DO NOTHING`; when 0 rows are inserted, the Call is not touched again. Ordering uses `occurred_at` (provider clock), with `received_at` (server clock) as a tiebreaker and audit. |
| Outstanding decisions / blockers | B018: event names, whether the provider supplies unique event IDs (if not, a deterministic hash of the payload is the proposed fallback key). |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| call_id | uuid | no | — | FK | → `calls_call` |
| event_type | varchar(30) | no | — | | CHECK IN (vocabulary, proposed; final per B018) |
| source | varchar(10) | no | — | | CHECK IN ('provider','agent','system') |
| occurred_at | timestamptz | no | — | | when it happened (provider/agent clock) |
| received_at | timestamptz | no | now | | when the server stored it |
| actor_id | uuid | yes | NULL | FK | → `accounts_user` for agent actions |
| provider | varchar(30) | no | `''` | | |
| provider_event_id | varchar(150) | yes | NULL | | NULL for agent/system events |
| payload | jsonb | no | `'{}'` | | minimal normalised data, no secrets |

**Constraints**
- PK `id`.
- FK `call_id` ON DELETE PROTECT.
- FK `actor_id` ON DELETE PROTECT.
- CHECK `calls_callevent_type_valid`.
- CHECK `calls_callevent_source_valid`.
- UNIQUE `calls_callevent_provider_event_unique` (`provider, provider_event_id`). NULLs are distinct (agent/system events).
- No UPDATE/DELETE grant for the app role once the role split is approved (database.md §27).

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| `callevent_call_occ_idx` | call_id, occurred_at | The timeline of one call |
| (unique) | provider, provider_event_id | Idempotent ingestion |

**Relationships and cardinality**
- Call 1 — 0..N CallEvent.
- USER 0..1 — 0..N CallEvent (actor).

### 7. CallLeg — `calls_callleg` · 🔴 Blocked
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

### 8. CallbackTask — `calls_callbacktask` · 🟡 Proposed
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
| customer_id | uuid | yes | NULL | FK | → `customers_customer` (copied for listing; NULL if unknown) |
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
- **T020 (Proposed):** transaction, idempotency and on_commit publication rules used above.
