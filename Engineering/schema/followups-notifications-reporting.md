# Schema — Follow-ups, Notifications and Reporting Exports

Scope: follow-up tasks (manual and automated), in-app notifications, and audited, expiring report exports.

Governing: [B029](../../BRDs/B029-automated-follow-ups-and-workflow-engine-n8n.md), [B032](../../BRDs/B032-notification-channels.md), [B031](../../BRDs/B031-reporting-kpis-and-export-requirements.md), [B015](../../BRDs/B015-audit-log-scope-retention-and-access.md), [B025](../../BRDs/B025-data-retention-and-deletion-periods.md), [B023](../../BRDs/B023-missed-call-and-callback-policy.md), [B033](../../BRDs/B033-business-working-hours-and-holiday-calendar.md) (all Open) · [T009](../../TDR/T009-real-time-communication-django-channels.md), [T010](../../TDR/T010-background-processing-celery.md), [T020](../../TDR/T020-transactional-integrity-idempotency-and-asynchronous-processing.md) (Proposed). Conventions: [database.md](../database.md).

Last updated: 2026-12-12 · Status legend: 🟢 Implemented · 🔵 Approved requirement · 🟡 Proposed · 🔴 Blocked

> **Design proposal. No table in this document exists or may be created until it is approved (later batches).** All three entities are 🟡 **Proposed**: their governing BRDs are Open. They can be designed reliably but must not be built before approval.

## ERD

```mermaid
erDiagram
  CUSTOMER ||--o{ FOLLOW_UP_TASK : "follow-up [PROP B029]"
  USER ||--o{ FOLLOW_UP_TASK : "assigned to [PROP B029]"
  CALL |o--o{ FOLLOW_UP_TASK : "originating call [PROP]"
  USER ||--o{ NOTIFICATION : "receives [PROP B032]"
  USER ||--o{ EXPORT_JOB : "requests [PROP B031]"

  CUSTOMER {
    uuid id PK "external: customers module"
  }
  CALL {
    uuid id PK "external: calls module"
  }
  USER {
    uuid id PK "external: accounts module"
  }
  FOLLOW_UP_TASK {
    uuid id PK
    uuid customer_id FK
    uuid assignee_id FK
    uuid source_call_id FK
    varchar source
    varchar status
    timestamptz due_at
    timestamptz completed_at
  }
  NOTIFICATION {
    uuid id PK
    uuid recipient_id FK
    varchar kind
    varchar dedupe_key
    jsonb payload
    timestamptz read_at
  }
  EXPORT_JOB {
    uuid id PK
    uuid requested_by_id FK
    varchar report
    jsonb parameters
    varchar status
    varchar storage_key
    timestamptz expires_at
  }
```

---

### 1. FollowUpTask — `followups_followuptask` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `followups` |
| Business purpose | A dated action owed to a customer (call back, send quote, check delivery). Created by an agent or by an in-app automation rule. Distinct from CallbackTask (missed-call policy, B023, owned by `calls`). |
| BRDs / TDRs | B029 (in-app automations, recommended option A), B023, B033 (working-hours due dates), B032 (overdue alerts) · T010, T020 |
| Data ownership & authorization | Written only by `followups` services. n8n may create tasks only through the API with signed webhooks and never accesses the DB (B029). Agents see and complete their own tasks; Super Admin sees and reassigns all. |
| Lifecycle / state transitions | `open → done`, `open → cancelled`, and reassignment while `open`. `done` and `cancelled` are terminal. Overdue means `open` with `due_at < now()` and is derived, not stored. |
| Sensitive information | Customer reference and free-text notes (may contain personal data). |
| Retention / deletion | B025 (undecided). Closed tasks are kept with the customer record's retention. |
| Transaction boundaries | Creation or completion and its audit event happen in one transaction. Automation rules run in idempotent Celery tasks that create tasks inside short transactions. Notifications are enqueued with `on_commit`. |
| Concurrency concerns | Completion and reassignment use `select_for_update`. Automation idempotency: partial UNIQUE (`rule_key`, `source_call_id`) prevents duplicate tasks from retried rules. |
| Outstanding decisions / blockers | B029 (engine and boundary), B023 (overlap with callbacks), B033 (business-hours due dates), B027 (customer master). |

Fields:
| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | — |
| customer_id | uuid | no | — | FK → `crm.customer.id` (schema `crm`, B035) | `PROTECT` |
| assignee_id | uuid | no | — | FK → `accounts_user.id` | `PROTECT` |
| source_call_id | uuid | yes | — | FK → `calls_call.id` | `PROTECT`; originating call, if any |
| source | varchar(16) | no | — | — | CHECK IN (`manual`,`automation`) |
| rule_key | varchar(64) | no | `''` | — | Automation rule identifier (empty when manual) |
| title | varchar(200) | no | — | — | — |
| notes | text | no | `''` | — | — |
| status | varchar(16) | no | `'open'` | — | CHECK IN (`open`,`done`,`cancelled`) |
| due_at | timestamptz | no | — | — | — |
| completed_at | timestamptz | yes | — | — | — |
| created_by_id | uuid | yes | — | FK → `accounts_user.id` | `PROTECT`; NULL for automation |
| created_at | timestamptz | no | now | — | — |
| updated_at | timestamptz | no | auto | — | — |

Constraints
- `followups_followuptask_status_valid`; `followups_followuptask_source_valid`.
- `followups_followuptask_closed_ts`: `(status = 'open') = (completed_at IS NULL)`.
- `followups_followuptask_rule_uniq`: partial UNIQUE (`rule_key`, `source_call_id`) WHERE `source = 'automation'`.

Indexes and access patterns
| Index | Columns | Serves |
|---|---|---|
| `fut_assignee_open_idx` | `assignee_id, due_at` WHERE `status = 'open'` | Agent's task list, overdue sweep |
| `fut_customer_idx` | `customer_id, created_at` | Customer timeline |

Relationships and cardinality
- Customer 1 — 0..n FollowUpTask.
- User 1 — 0..n FollowUpTask (assignee).
- Call 0..1 — 0..n FollowUpTask.

### 2. Notification — `notifications_notification` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `notifications` |
| Business purpose | In-app notification for one user (missed call, overdue callback or follow-up), pushed in real time over Channels and kept until read. In-app first is B032 option A. |
| BRDs / TDRs | B032 (channels, triggers, per-user preferences), B023, B029 · T009 (WebSocket push), T010 |
| Data ownership & authorization | Created only by `notifications` services, called by other modules' services. A user reads and marks only their own notifications (enforced in selectors: `recipient = request.user`). |
| Lifecycle / state transitions | `unread → read` (`read_at` set). Irreversible. Deleted by retention purge. |
| Sensitive information | Low, as long as the payload carries references and short text only (no customer content beyond a display name). |
| Retention / deletion | Proposal (pending B025): purge read notifications after 90 days in batch jobs. |
| Transaction boundaries | The row is inserted in the same transaction as the triggering business change. The WebSocket push is published with `on_commit`, so no phantom notifications. |
| Concurrency concerns | Duplicate triggers (task retries) are absorbed by partial UNIQUE (`recipient_id`, `dedupe_key`) WHERE `read_at IS NULL`. |
| Outstanding decisions / blockers | B032 (triggers, later email or WhatsApp channels), per-user preference storage (may need a NotificationPreference entity once B032 is decided). |

Fields:
| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | — |
| recipient_id | uuid | no | — | FK → `accounts_user.id` | `PROTECT` |
| kind | varchar(32) | no | — | — | CHECK IN vocabulary from B032 (e.g. `missed_call`, `callback_overdue`, `followup_overdue`) |
| dedupe_key | varchar(128) | no | — | — | e.g. `callback_overdue:<task id>` |
| payload | jsonb | no | `'{}'` | — | References for rendering (IDs, short labels). Bilingual text is rendered client-side. |
| created_at | timestamptz | no | now | — | — |
| read_at | timestamptz | yes | — | — | — |

Constraints
- `notifications_notification_kind_valid`.
- `notifications_notification_dedupe`: partial UNIQUE (`recipient_id`, `dedupe_key`) WHERE `read_at IS NULL`.

Indexes and access patterns
| Index | Columns | Serves |
|---|---|---|
| `ntf_recipient_read_idx` | `recipient_id, read_at` | Unread badge and list |
| `ntf_created_idx` | `created_at` WHERE `read_at IS NOT NULL` | Retention purge |

Relationships and cardinality
- User 1 — 0..n Notification.

### 3. ExportJob — `reporting_exportjob` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `reporting` |
| Business purpose | An asynchronous report export (e.g. the daily XLSX of B031 option A). The file is stored temporarily, downloaded through a permission check, and every download is audited. |
| BRDs / TDRs | B031 (KPIs and exports, "permission-checked and audited"), B015 (audit), B025 · T010, T012 (object storage interface) |
| Data ownership & authorization | Written only by `reporting` services and tasks. Only the requester and Super Admin can download. The export permission is role-based (T005). Each download writes an AuditEvent (B015). |
| Lifecycle / state transitions | `queued → running → ready → expired`, with `failed` from `queued` or `running`. `ready → expired` happens when `expires_at` passes (the file is deleted by a purge job). |
| Sensitive information | The file can contain customer and agent personal data, so it is stored privately, expires quickly, and is never sent by email in this design. |
| Retention / deletion | File deleted at `expires_at` (proposal: 24 hours). Job rows kept per B025 as metadata. |
| Transaction boundaries | Request: insert `queued` with an audit event in one transaction, then enqueue with `on_commit`. Generation: report queries run in a read-only transaction; the file is written to storage outside any transaction; then a short transaction marks it `ready`. |
| Concurrency concerns | A retried task re-checks status and `storage_key`. The claim is `queued → running` under `select_for_update`. Download versus expiry: the download re-checks `status = 'ready' AND expires_at > now()`. |
| Outstanding decisions / blockers | B031 (which reports and formats), storage location for temporary files (B016/T012), expiry period. |

Fields:
| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | — |
| requested_by_id | uuid | no | — | FK → `accounts_user.id` | `PROTECT` |
| report | varchar(64) | no | — | — | CHECK IN report catalogue (B031) |
| format | varchar(8) | no | `'xlsx'` | — | CHECK IN (`xlsx`) |
| parameters | jsonb | no | `'{}'` | — | Validated filters (date range in Africa/Cairo) |
| status | varchar(16) | no | `'queued'` | — | CHECK IN (`queued`,`running`,`ready`,`failed`,`expired`) |
| storage_key | varchar(512) | yes | — | UNIQUE | Set when `ready` |
| row_count | integer | yes | — | — | CHECK `>= 0` |
| error_code | varchar(64) | no | `''` | — | — |
| expires_at | timestamptz | yes | — | — | Set when `ready` |
| created_at | timestamptz | no | now | — | — |
| completed_at | timestamptz | yes | — | — | — |

Constraints
- `reporting_exportjob_status_valid`; `reporting_exportjob_format_valid`.
- `reporting_exportjob_ready_file`: `status <> 'ready' OR (storage_key IS NOT NULL AND expires_at IS NOT NULL)`.
- `reporting_exportjob_expiry_order`: `expires_at IS NULL OR expires_at > created_at`.

Indexes and access patterns
| Index | Columns | Serves |
|---|---|---|
| `exp_requester_idx` | `requested_by_id, created_at` | "My exports" list |
| `exp_ready_expiry_idx` | `expires_at` WHERE `status = 'ready'` | Expiry purge job |

Relationships and cardinality
- User 1 — 0..n ExportJob.
- Downloads are recorded as AuditEvents ([audit.md](./audit.md)), not as a separate table.

## Open questions
1. B029: in-app automation rules (recommended) or n8n? Which follow-up rules come first?
2. B023 vs B029: is a missed-call callback a FollowUpTask, or is it kept separate (CallbackTask in `calls`, as currently proposed)?
3. B032: first notification triggers. Are per-user preferences needed in the first release (a possible NotificationPreference entity)?
4. B031: report catalogue, formats, export expiry period, and who may export.
5. B025: retention for notifications, follow-up tasks and export metadata.
6. B016/T012: where temporary export files are stored.
