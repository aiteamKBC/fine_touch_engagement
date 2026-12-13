# Database — Master Reference

**Authoritative master document for the Fine Touch Engagement Center database.** It replaces the former `DATABASE_SCHEMA.md` (now a pointer, see §31). Detailed table designs: [schema/](./schema/INDEX.md).

Last updated: 2026-12-12 · Governing decisions: [T006](../TDR/T006-database-architecture-postgresql.md) (Accepted; Neon revision 2026-12-12), [T016](../TDR/T016-deployment-environments-and-local-development.md) (cloud-first, Accepted 2026-12-12), [T015](../TDR/T015-testing-strategy.md) (revised 2026-12-12), [T020](../TDR/T020-transactional-integrity-idempotency-and-asynchronous-processing.md) (Proposed), [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md) (Approved).

## How to read this document
Every statement carries one of these labels:

| Label | Meaning |
|---|---|
| **[APPROVED]** | Decided by the owner (BRD Approved / TDR Accepted). Binding. |
| **[IMPLEMENTED]** | Exists in models and migrations and is verified on the Neon development branch. |
| **[RECOMMENDED]** | Engineering recommendation. **Not binding** until the owner approves it (Batch 2). |
| **[OPEN]** / **[BLOCKED]** | Waits on an owner, legal or vendor decision. Must not be implemented. |

Entity status vocabulary (schema documents): 🟢 **Implemented** · 🔵 **Approved requirement** (business need approved, table design still a proposal) · 🟡 **Proposed** · 🔴 **Blocked**.

---

## 1. Database overview
- PostgreSQL is the **authoritative transactional system of record** (OLTP) for users, access, calls, customers and every business state. It is not an analytics warehouse: reporting reads the OLTP schema at this scale (B003: 3 agents + 1 Super Admin), and a separate analytics store is out of scope until B031 justifies one. **[RECOMMENDED]**
- One database, one migration history, owned by the Django modular monolith (T002). Each table is owned by exactly one module. **[APPROVED]** (T002/T006)
- Current content: the Stage B foundation only (custom user model and Django framework tables). **[IMPLEMENTED]** No Phase 2 or business tables exist.

## 2. PostgreSQL and Neon architecture
| Aspect | Value | Status |
|---|---|---|
| Engine | PostgreSQL **18.7** (Neon managed) | [IMPLEMENTED] verified 2026-12-12 |
| Provider | Neon, **dedicated Fine Touch project** (independent of LMS V2 / KBC, B007) | [APPROVED] owner decision 2026-12-12 (B034) |
| Branch in use | One development branch (IDs pinned in the environment, never in Git) | [IMPLEMENTED] |
| Database / role | `neondb`, owner role `neondb_owner` (member of `neon_superuser`) | [IMPLEMENTED]; least-privilege split [RECOMMENDED] §27 |
| Encoding / collation | UTF8 / `C.UTF-8` | [IMPLEMENTED] |
| Server time zone | GMT; Django stores UTC regardless (`USE_TZ=True`) | [IMPLEMENTED] |
| Connections | **Pooled** endpoint (PgBouncer, transaction mode) for the application; **direct** endpoint for migrations | [IMPLEMENTED] |
| Transport security | TLS (`sslmode=require`) + SCRAM channel binding (`channel_binding=require`); verified client-side | [IMPLEMENTED] |
| Certificate verification | `sslmode=verify-full` + system CA roots **[RECOMMENDED]** on the Linux cloud server (fails on the Windows workstation's bundled libpq) | [RECOMMENDED] |
| Extensions | `plpgsql` only; any extension (e.g. `pg_trgm`, `citext`) needs a TDR | [APPROVED] rule (T001/AGENTS) |

```mermaid
flowchart LR
  subgraph Server["Designated cloud server (not yet provisioned) [BLOCKED B016]"]
    APP["Django ASGI (Daphne)"]
    WK["Celery worker (Linux)"]
    MIG["migrate job (CI/CD or operator)"]
  end
  DEV["Developer workstation<br/>(editing, review; optional tooling)"]
  subgraph Neon["Neon project — Fine Touch (dedicated)"]
    POOL["Pooled endpoint<br/>PgBouncer transaction mode"]
    DIRECT["Direct endpoint"]
    subgraph B1["Branch: development [IMPLEMENTED]"]
      DB1[("neondb<br/>foundation schema")]
    end
    subgraph B2["Branch: test [RECOMMENDED, not created]"]
      DB2[("test_neondb<br/>created/destroyed per run")]
    end
    subgraph B3["Branch: per feature/developer [RECOMMENDED, on demand]"]
      DB3[("copy-on-write")]
    end
  end
  APP -- "FTEC_DATABASE_URL (TLS)" --> POOL --> DB1
  WK -- "FTEC_DATABASE_URL (TLS)" --> POOL
  MIG -- "FTEC_DATABASE_MIGRATION_URL (TLS)" --> DIRECT --> DB1
  DEV -. "verify / migrate (authorised operator only)" .-> DIRECT
```

**Neon behaviours the design accounts for**
- *Transaction-mode pooling:* no session state survives between transactions. The application must not rely on session `SET`, advisory locks held across transactions, `LISTEN/NOTIFY`, temporary tables or server-side cursors (`DISABLE_SERVER_SIDE_CURSORS=True` is set automatically for pooled URLs). **[IMPLEMENTED]**
- *Scale to zero:* an idle compute suspends; the first connection can take longer (`connect_timeout=10` s). **[IMPLEMENTED]**
- *Branching:* copy-on-write branches give cheap isolated databases for tests and features (§26). Creating branches is **not authorised yet** (Batch 2).

## 3. Cloud environment strategy
| Environment | Database | Settings module | Data | Status |
|---|---|---|---|---|
| Primary cloud database (owner decision 2026-12-12) | The existing Fine Touch Neon database | `config.settings.development` | Synthetic only, until B016/B025 | [IMPLEMENTED] |
| Automated database tests | No separate test database (owner decision 2026-12-12) | `config.settings.test` | — | [BLOCKED]: tests never run against the primary database |
| Feature/developer isolation | Extra Neon branches: not created (owner decision 2026-12-12) | — | — | [NOT APPROVED] |
| Production | Not decided (hosting, residency, legal: B016/B017) | does not exist | Real data | [BLOCKED] |

Rules **[IMPLEMENTED]** in code:
- No default environment: `DJANGO_SETTINGS_MODULE` must be explicit (no fallback in `manage.py`, ASGI or Celery).
- No local fallback: base settings define **no** database. Missing variables raise `ImproperlyConfigured`. Missing Redis disables real-time/background features and is reported (system check `core.W001`, health `not_configured`).
- Target pinning: a URL whose Neon endpoint differs from the configured `*_NEON_ENDPOINT_ID` is refused at start-up. Project, branch and endpoint are verified over SQL before any migration.
- Tests refuse to run outside `config.settings.test`, and the test branch must differ from the development branch.

Details and variables: [ENVIRONMENTS.md](./ENVIRONMENTS.md).

## 4. Database ownership and access boundaries
- **Module ownership [APPROVED] (T002):** only the owning module's `services` write its tables. Other modules read through its `selectors`.
- **FK direction [APPROVED] (T002/T006):** a foreign key points from the dependent module to the more fundamental one (`calls → customers`, `calls → accounts`, never the reverse).
- **No DB access outside Django [APPROVED] (T003):** the frontend, n8n and other integrations never connect to PostgreSQL. They use the API or domain events.
- **Provider neutrality [APPROVED] (T011 principle in T003):** provider identifiers are opaque strings plus a `provider` column. There are no provider-specific tables.

## 5. Database naming conventions
| Object | Convention | Example | Status |
|---|---|---|---|
| Database | Environment-scoped, provider default (`neondb`) | — | [IMPLEMENTED] |
| Schema | `public` only | — | [IMPLEMENTED] |
| Table | Django default `<app_label>_<model>` (lowercase, singular) | `accounts_user` | [APPROVED] |
| Column | `snake_case`; FKs `<relation>_id`; booleans `is_`/`has_`; instants `<event>_at`; dates `<name>_on`/`<name>_date` | `created_by_id`, `expires_at` | [RECOMMENDED] (followed by the implemented model) |
| Check / unique constraint | Explicit `<app>_<model>_<purpose>` | `accounts_user_email_lowercase` | [IMPLEMENTED] pattern |
| Index | Explicit `name=` ≤ 30 characters (Django limit), `<abbr>_<cols>_idx` | `call_agent_start_idx` | [RECOMMENDED] |

## 6. Entity and table naming conventions
- Model classes are singular nouns in English (`Invitation`, `CallEvent`). Tables follow automatically. **[RECOMMENDED]**
- Event/history tables are suffixed `Event` and are append-only (`AuditEvent`, `CallEvent`, `PresenceEvent`). **[RECOMMENDED]**
- Bilingual reference data uses `label_ar` + `label_en` columns, not translation tables (small, stable lists). **[RECOMMENDED]**
- Reserved words are avoided (`user` is never a bare table name).

## 7. PostgreSQL data-type conventions
| Data | PostgreSQL type | Django field | Status |
|---|---|---|---|
| Identifiers (domain) | `uuid` | `UUIDField(default=uuid.uuid7)` | [IMPLEMENTED] |
| Short text with a business limit | `varchar(n)` | `CharField(max_length=n)` | [IMPLEMENTED] |
| Free text | `text` | `TextField` | [RECOMMENDED] |
| Enumerations | `varchar(n)` + `CHECK (col IN (...))` | `CharField(choices=…)` + `CheckConstraint` | [IMPLEMENTED] (`preferred_language`) |
| Instants | `timestamptz` (UTC) | `DateTimeField` | [IMPLEMENTED] |
| Calendar dates / local times | `date` / `time` (interpreted in Africa/Cairo) | `DateField` / `TimeField` | [RECOMMENDED] (B033) |
| Durations | `integer` seconds (`CHECK >= 0`) | `PositiveIntegerField` | [RECOMMENDED] |
| Money (if ever needed) | `numeric(12,2)` + currency `char(3)` | `DecimalField` | [RECOMMENDED]; no money in scope |
| Phone numbers | `varchar(16)` E.164 + `CHECK (e164 ~ '^\+[1-9][0-9]{6,14}$')` | `CharField` | [RECOMMENDED] |
| IP addresses | `inet` | `GenericIPAddressField` | [RECOMMENDED] |
| Provider payloads, audit metadata | `jsonb` (never for queried business fields) | `JSONField` | [RECOMMENDED] |
| Secrets/tokens | Never stored raw. SHA-256 digest as `char(64)` hex | `CharField(64)` | [RECOMMENDED] (B011) |
| Floats | Not used for business values | — | [RECOMMENDED] |

## 8. Primary-key strategy
- **Domain entities:** `uuid` primary key generated as **UUIDv7** in Python (`uuid.uuid7`, Python 3.14). It is time-ordered (B-tree friendly) and cannot be enumerated. **[IMPLEMENTED]** (`accounts_user`).
- **Django framework tables** keep their integer/bigint identity keys (`auth_group`, `auth_permission`, `django_content_type`, M2M join tables `bigint GENERATED BY DEFAULT AS IDENTITY`). **[IMPLEMENTED]**
- **Option noted:** PostgreSQL 18 provides a native `uuidv7()`. Keeping generation in Python stays consistent with the implemented model and works with `bulk_create`. Switching to a DB default needs a TDR. **[RECOMMENDED]: keep Python generation.**
- Natural keys (email, E.164, provider IDs) are **unique constraints**, never primary keys.

## 9. Foreign-key strategy
- Every relationship is a real FK constraint (`db_constraint=True`). Django creates FKs `DEFERRABLE INITIALLY DEFERRED` and indexes every FK column. **[IMPLEMENTED]** (M2M tables)
- `on_delete` defaults **[RECOMMENDED]**:
  - `PROTECT` for references to people, customers, calls and other business records. They are deactivated, never deleted (B011).
  - `CASCADE` only for pure composition children whose lifecycle equals the parent's (e.g. `TranscriptSegment → Transcript`).
  - `SET_NULL` only where history must survive the parent's purge (e.g. after a retention purge).
- No generic foreign keys (`content_type` + `object_id`) for business relations. The single exception is the audit trail's descriptive `target_type`/`target_id` (text, no FK; see §21). **[RECOMMENDED]**

## 10. Relationship and cardinality conventions
- Notation in ERDs: Mermaid crow's-foot (`||` exactly one, `|o` zero or one, `}o` zero or many, `}|` one or many).
- **1:1** relationships use a `OneToOneField` (unique FK) on the dependent side (e.g. `Recording.call_id` UNIQUE).
- **M:N** uses an explicit through model whenever the link has attributes or lifecycle (e.g. `QueueMembership`). Django's implicit M2M is used only for framework relations (user ↔ group). **[RECOMMENDED]**
- Optional relationships are nullable FKs. Mandatory ones are `NOT NULL`.

## 11. UUID strategy
- **Version:** UUIDv7 for all new domain tables. **[IMPLEMENTED]** pattern.
- **Exposure:** UUIDs are the public identifiers in API URLs (T008 proposal). Integer IDs are never exposed.
- **Sorting:** UUIDv7 order approximates creation order. Business ordering still uses explicit timestamps.
- **Generation:** Python (`uuid.uuid7`) at model instantiation, so the ID is known before `INSERT` (useful for idempotency keys and `on_commit` publication).

## 12. Timestamp and timezone conventions
- **Storage in UTC [APPROVED] (B010):** `timestamptz`, `USE_TZ=True`. **[IMPLEMENTED]**
- **Display [APPROVED] (B010):** `Africa/Cairo`, including DST. The API emits ISO-8601 with `Z`.
- Standard columns **[RECOMMENDED]**:
  - `created_at` (`NOT NULL`, set on insert);
  - `updated_at` (`NOT NULL`, `auto_now`) on mutable tables;
  - domain instants `occurred_at`, `started_at`, `ended_at`, `expires_at`.
- **Business calendars [OPEN] (B033):** working hours are stored as local `time` and a weekday, plus holiday `date`s, interpreted in Africa/Cairo. They are never stored as UTC instants.
- Event ordering uses `occurred_at` (provider time, when trustworthy) **and** `received_at` (server time) for provider events. **[RECOMMENDED]** (T020)

## 13. Nullability and default-value conventions
- `NOT NULL` by default. `NULL` means "unknown / not applicable", never "empty". **[RECOMMENDED]**
- Text columns use `''` for "empty" when optional (Django convention). The exception is an optional value that must be **unique when present**: it uses `NULL` plus a unique constraint.
- Defaults are explicit and safe: booleans that grant access default to `false` (e.g. `is_active=false`, B011). **[IMPLEMENTED]**
- Defaults that matter for data integrity are also enforced in the database (`db_default`) where Django supports it. **[RECOMMENDED]**

## 14. Database constraints
Invariants are enforced by PostgreSQL, not only in Python. **[APPROVED] (T006)**
- `CHECK` for enumerations, ranges and temporal order (`ended_at >= started_at`, `expires_at > created_at`).
- `UNIQUE` / partial `UNIQUE` for business uniqueness (§15).
- FKs for every relationship (§9).
- Implemented examples: `accounts_user_email_lowercase`, `accounts_user_preferred_language_valid`. **[IMPLEMENTED]**
- Django `CheckConstraint(condition=...)` (Django 6 API) and `UniqueConstraint(fields=..., condition=..., nulls_distinct=...)` are the only mechanisms. No hand-written DDL except reviewed `RunSQL` for grants (§27).

## 15. Unique constraints
- Case-insensitive uniqueness is achieved by normalising plus a CHECK (lowercase email) rather than `citext`, which avoids an extension. **[IMPLEMENTED]**
- **Partial unique** constraints express "only one open X" rules. Examples [RECOMMENDED]:
  - one open invitation per user;
  - one primary phone per customer;
  - one current presence row per agent.
- **Idempotency uniqueness [RECOMMENDED]:** `(provider, provider_event_id)` on provider events, and `(provider, provider_call_id)` on calls (§19).

## 16. Indexing strategy
- Primary keys, uniques and FKs are indexed automatically. **[IMPLEMENTED]**
- Extra indexes only for a **documented access pattern** (each schema document lists them). Composite order is equality columns first, then range (`(agent_id, started_at)`). **[RECOMMENDED]**
- Partial indexes for hot subsets (`WHERE status = 'open'`). **[RECOMMENDED]**
- `jsonb` GIN indexes only when a query needs them. Trigram search (`pg_trgm`) for customer lookup needs a TDR. **[OPEN]**
- On large tables, indexes are built with `AddIndexConcurrently` in a separate non-atomic migration once data exists. **[RECOMMENDED]**

## 17. Transaction boundaries
Full rationale: [T020](../TDR/T020-transactional-integrity-idempotency-and-asynchronous-processing.md) **[RECOMMENDED / Proposed]**. Workflow designs: [schema/transactional-workflows.md](./schema/transactional-workflows.md).
- **One business use case = one service function = one `transaction.atomic()` block.** `ATOMIC_REQUESTS` stays off, so views never own transactions.
- Business change and audit event commit together in the same transaction.
- **No external I/O inside a transaction.** No provider, AI, email, storage or HTTP calls while a transaction is open. External calls happen before (validated inputs) or after commit (`transaction.on_commit` enqueues a Celery task).
- Short transactions only. Neon's pooler allocates a server connection for the duration of a transaction.

## 18. Concurrency control
**[RECOMMENDED]** (T020):
- **Pessimistic row locks** (`select_for_update()`) for state transitions on a single row (call status, invitation acceptance, presence change). Lock order is always parent before child to avoid deadlocks.
- **Unique constraints as the final arbiter** for races that locks cannot see (two concurrent inserts). The loser receives `IntegrityError`, which the service maps to a domain error or an idempotent no-op.
- **`SKIP LOCKED`** for work distribution (claiming callback tasks, queue offers) when multiple agents or workers compete.
- **Optimistic version check** (`version integer`) only where a user edits a record in a form for a long time (customer profile). Not needed elsewhere.
- Isolation level: PostgreSQL default `READ COMMITTED`, plus the explicit locks above. `SERIALIZABLE` is not required at this scale.

## 19. Idempotency strategy
**[RECOMMENDED]** (T020):
- **Inbound provider events** (telephony, WhatsApp, AI callbacks) are stored first with `UNIQUE (provider, provider_event_id)`. A duplicate insert is a no-op (`ON CONFLICT DO NOTHING` via `bulk_create(ignore_conflicts=True)` or `get_or_create`). Processing is driven from the stored row.
- **Celery tasks** receive IDs, re-read state and check whether the work was already done (e.g. `transcript exists for recording+model_version`). That makes retries safe (`acks_late`).
- **Client-initiated POSTs** that create resources (invitations, exports) may carry an `Idempotency-Key` in Phase 2+ (T008 proposal).

## 20. Data integrity
- **Layered validation [APPROVED] (T007):** Zod (UX) → DRF serializers (input shape) → services (business rules) → **database constraints (final authority)**.
- Referential integrity by FKs. Deletion is restricted (`PROTECT`) for business records.
- Status fields are changed only by service functions that validate the transition. The allowed transitions are documented per entity in `schema/`.
- Derived values (call duration) are computed, not stored, unless reporting performance requires it (then documented as denormalised).

## 21. Auditability
- **[OPEN] B015** decides scope, viewers and retention. **[RECOMMENDED]** design:
  - append-only `audit_auditevent` written **in the same transaction** as the change it records;
  - application role limited to `INSERT, SELECT` on it (grants once the role split is approved, §27);
  - `target_type`/`target_id` are text descriptors (no FK), so audit history survives record purges.
- Lifecycle columns (`created_at`, `created_by_id`, `revoked_at`, …) complement the audit trail but do not replace it.
- Detail: [schema/audit.md](./schema/audit.md).

## 22. Sensitive data handling
| Class | Examples | Rule | Status |
|---|---|---|---|
| Credentials | Password hashes, invitation/reset tokens, session keys | Argon2id hashes; tokens stored as SHA-256 digests; never logged | [IMPLEMENTED] (passwords) / [RECOMMENDED] (tokens) |
| Staff personal data | Email, name | Minimum fields; never hard-deleted (attribution) | [IMPLEMENTED] |
| Customer personal data | Names, phone numbers | Minimum fields; access by role; retention per B025 | [BLOCKED] on B025/B027 |
| Voice and content | Recordings, transcripts, AI output | Stored outside the DB (object storage key only); legal review required | [BLOCKED] B016/B024/B026 |

- **Development data is synthetic only. [APPROVED]** (owner, 2026-12-12) No real customer data, recordings or exports in Neon until hosting, privacy and regulatory decisions are approved (B016, B025). Legal basis: Egypt PDPL (Law 151/2020). Legal review is pending.
- Credentials live only in environment variables or the server secret store, never in Git. **[IMPLEMENTED]**

## 23. Retention and deletion strategy
- **[OPEN] B025** sets the periods. Until then nothing is purged, and no real personal data exists.
- **[RECOMMENDED]** mechanism:
  - every class of data has a documented retention rule;
  - purges run as idempotent Celery Beat jobs in batches (`DELETE … WHERE id IN (SELECT … LIMIT n)`), each batch its own transaction;
  - each purge is recorded as an audit event;
  - people and business records are **deactivated**, and personal fields are anonymised at end of retention rather than rows deleted where referential history must survive.
- Proposed defaults awaiting B025/B015 (each detailed in its schema document):

  | Data | Proposed rule | Source |
  |---|---|---|
  | Invitations | purged 90 days after closure | [identity-access](./schema/identity-access.md) |
  | Audit events | kept 2 years | [audit](./schema/audit.md) |
  | Call metadata, call events, callback tasks | 5 years | [telephony-calls](./schema/telephony-calls.md) |
  | Recording audio | 12 months, then the object is deleted and metadata kept | [recordings-ai](./schema/recordings-ai.md) |
  | Transcripts and AI analyses | 24 months (B025 option A) | [recordings-ai](./schema/recordings-ai.md) |
  | Presence events | 24 months, then aggregated KPIs only | [presence](./schema/presence.md) |
  | Read notifications | 90 days | [followups-notifications-reporting](./schema/followups-notifications-reporting.md) |
  | Report export files | 24 hours | [followups-notifications-reporting](./schema/followups-notifications-reporting.md) |
  | Customers | anonymised after the retention period following the last interaction | [customers](./schema/customers.md) |

## 24. Database migration governance
**[APPROVED] (T006):**
- One Django migration history.
- Migrations are generated by Django, reviewed in a pull request and never edited once shared.
- Data migrations are separate and reversible.

**[IMPLEMENTED] guards:**
- `migrate` refuses schema changes unless `FTEC_DATABASE_ACCESS=migration` (direct, non-pooled connection).
- `migrate` verifies the Neon project, branch and endpoint before writing.
- `--plan` and `--check` are read-only and allowed with application access.
- `manage.py verify_database_target` checks the target read-only at any time.

**[RECOMMENDED] workflow** (Batch 2, decision 12):
1. Develop the migration on a feature branch (Git), with `makemigrations --check` in CI.
2. Rehearse it on a Neon branch created from development.
3. After the PR is merged, **one designated operator or CI job** applies it to the shared development branch (`verify_database_target` → `migrate --plan` → `migrate`).
4. Backward-compatible "expand → migrate data → contract" steps for any change that could break running code.
5. Destructive operations (`RemoveField`, `DeleteModel`, type narrowing) need explicit owner sign-off in the PR.

**Stage B foundation applied to Neon:** 16 migrations on 2026-12-12; evidence in [schema/foundation.md](./schema/foundation.md#5-verification-evidence-2026-12-12). **[IMPLEMENTED]**

## 25. Backup and recovery considerations
- **Development branch:** Neon point-in-time restore within the plan's history window. The window depends on the Neon plan and budget (B017), so treat it as **unverified**. Synthetic data makes loss low-impact. The schema can be rebuilt from migrations at any time. **[IMPLEMENTED]** (migrations reproducible)
- **Production [BLOCKED] (B016/B017):** recovery point and time objectives, backup location (data residency), restore tests and retention of backups must be decided with hosting.
- **[RECOMMENDED]:** create a Neon branch before every risky migration as a quick rollback point.

## 26. Testing and environment isolation
- **[APPROVED] (owner 2026-12-12):** automated tests never run against the shared development database or production.
- **[APPROVED] (owner, "Final Owner Authorization: Execute Phase 2", 2026-12-12):** no additional Neon branches and **no separate test database or project**. Consequently database-backed tests (tag `cloud`) **cannot run safely** and are reported as **BLOCKED**.
- **[IMPLEMENTED] guards:**
  - the test runner refuses any settings other than `config.settings.test`;
  - the test settings refuse a database whose Neon branch or endpoint equals the primary one;
  - without `FTEC_TEST_DATABASE_URL`, database tests stop with an explicit **BLOCKED** error, while offline tests still run (`--exclude-tag=cloud`).
- **What is verified instead:**
  - offline unit and API-contract tests (no database);
  - frontend tests;
  - read-only schema verification against Neon (`.local/neon/verify_phase2.py`): tables, constraints, partial indexes and seeds;
  - `migrate --check` and `makemigrations --check`.
- The database test suite (`apps/accounts/tests/test_phase2_db.py`) is ready for the day an isolated database is approved.

## 27. Database access and least privilege
- **[APPROVED, temporary] (owner 2026-12-12):** the existing Neon account (`neondb_owner`) is used for both the application and authorised migrations. It can create roles and databases and bypasses row-level security. No additional roles are created at this stage.
- **[IMPLEMENTED] mitigations:**
  - pooled access for the application and direct access only for `migrate` (`FTEC_DATABASE_ACCESS=migration`);
  - endpoint pinning, plus project, branch and endpoint verification before migrations;
  - application-level append-only audit.
- **[REQUIRED before production go-live]** (owner decision 2026-12-12):

| Role | Used by | Privileges |
|---|---|---|
| `ftec_migrator` (or the owner role) | `migrate` only, direct endpoint | DDL on `public` |
| `ftec_app` | Django runtime, Celery, pooled endpoint | `SELECT, INSERT, UPDATE, DELETE` on application tables; **`INSERT, SELECT` only on `audit_auditevent`**; no DDL; no `CREATEROLE`/`CREATEDB` |
| `ftec_readonly` (later) | Reporting / support queries | `SELECT` on approved views |

  Grants are applied by a reviewed migration (`RunSQL`) plus default privileges.

## 28. Implemented, proposed and blocked schema status
| Group | Entities | Status |
|---|---|---|
| Foundation | User, Django auth/contenttypes/sessions/migrations tables | 🟢 Implemented (Fine Touch Neon database, 2026-12-12) |
| Identity and access (Phase 2) | Role (Group seeding), Invitation, PasswordReset, UserSession, MfaDevice, MfaRecoveryCode | 🟢 Implemented 2026-12-12 (`accounts.0002`, `accounts.0003`) |
| Audit | AuditEvent | 🟢 Implemented 2026-12-12 (`audit.0001`) |
| Business calendar | WorkingHours, Holiday | 🟡 B033 |
| Customers | Customer, CustomerPhone · ExternalReference | 🟡 B027 · 🔴 B027 |
| Telephony and calls | Call, CallEvent · Queue, QueueMembership, Disposition, CallbackTask · PhoneNumber, CallLeg | 🟢 Implemented 2026-12-12, Phase 3A, simulated provider (`calls.0001`, `calls.0002`) · 🟡 · 🔴 B018/B019 |
| Presence | AgentPresence, PresenceEvent | 🟢 Implemented 2026-12-12, Phase 3A (`presence.0001`); wrap-up/Away still 🟡 B022 |
| Recordings and AI | Recording, Transcript, TranscriptSegment, CallAnalysis | 🔴 T012/B024/B026 |
| Messaging | Conversation, Message | 🔴 B028/B017 |
| Follow-ups, notifications, reporting | FollowUpTask, Notification, ExportJob | 🟡 B029/B032/B031 |

Totals: 32 domain entities, of which 12 are implemented, 11 proposed and 9 blocked.

**Phase 3A migration record (2026-12-12).** Owner authorisation: the prompt "Phase 3A — Engagement Center Operations & Simulated Telephony", limited to the additive Phase 3A schema and its operational reference data. Procedure (ENVIRONMENTS.md §4):
1. `verify_database_target` passed (development; project, branch and endpoint match; `neondb`; PostgreSQL 18.7; TLS).
2. `migrate --plan` listed only `calls.0001_initial`, `calls.0002_seed_operational_permissions` and `presence.0001_initial`.
3. `sqlmigrate` review: CREATE TABLE ×4, constraints and indexes on the new tables only; no DROP, DELETE, TRUNCATE or ALTER of existing tables.
4. A read-only snapshot was taken before and after. Row counts of every existing table were unchanged, except `auth_permission` (+3), `django_content_type` (+4), `auth_group_permissions` (+3) and `django_migrations` (+3). The MD5 fingerprints of `accounts_user`, `auth_group`, `accounts_user_groups` and `audit_auditevent` were identical.
5. `migrate --check` is clean.

No call or presence rows were created. Evidence is in `.local/phase3a/` (git-ignored). Full inventory: [schema/INDEX.md](./schema/INDEX.md).

## 29. Links to the detailed schema documents
- [schema/INDEX.md](./schema/INDEX.md): entity inventory, master ERD, traceability matrix
- [schema/foundation.md](./schema/foundation.md): 🟢 implemented foundation, verification evidence
- [schema/identity-access.md](./schema/identity-access.md): roles, invitations, sessions (Phase 2 ERD)
- [schema/audit.md](./schema/audit.md): audit trail
- [schema/business-calendar.md](./schema/business-calendar.md): working hours and holidays
- [schema/customers.md](./schema/customers.md): customers, phones, external references
- [schema/telephony-calls.md](./schema/telephony-calls.md): queues, numbers, calls, events, legs, dispositions, callbacks
- [schema/presence.md](./schema/presence.md): agent presence
- [schema/recordings-ai.md](./schema/recordings-ai.md): recordings, transcripts, AI analysis
- [schema/messaging.md](./schema/messaging.md): WhatsApp conversations and messages
- [schema/followups-notifications-reporting.md](./schema/followups-notifications-reporting.md): follow-ups, notifications, exports
- [schema/transactional-workflows.md](./schema/transactional-workflows.md): transaction boundaries per workflow

## 30. References to relevant BRDs and TDRs
- **BRDs** (statuses as in [BRDs/INDEX.md](../BRDs/INDEX.md), 2026-12-12):
  - Approved: B002, B003, B007, B008, B009, B034.
  - Implemented: B010, B011, B012, B013, B015.
  - Open: B020, B021, B022 (interim Phase 3A states implemented), B023, B025, B027, B029, B030, B031, B032, B033.
  - Blocked: B018, B019.
  - Also relevant: B016, B017, B024, B026, B028.
- **TDRs** (statuses as in [TDR/INDEX.md](../TDR/INDEX.md)):
  - Accepted or implemented: T001–T010, T014–T020, and T021 (Phase 3A, simulated telephony, presence and calls).
  - Proposed: T011 (pattern in use with the simulated adapter), T013.
  - Blocked: T012.
- See [BRDs/INDEX.md](../BRDs/INDEX.md) and [TDR/INDEX.md](../TDR/INDEX.md).

## 31. Reconciliation with the former DATABASE_SCHEMA.md
`DATABASE_SCHEMA.md` (Stage B) mixed implemented schema, proposals and conventions in one file. On 2026-12-12 its content moved here without changing any decision:

| Former section | New location |
|---|---|
| §1 Status legend | This document, "How to read" |
| §2 Conventions | §5–§15 (local Docker/`finetouch_app` statements replaced by the Neon facts in §2 and §27) |
| §3 Implemented schema | [schema/foundation.md](./schema/foundation.md) |
| §4.1 Entity catalogue, §4.2 ERD | [schema/INDEX.md](./schema/INDEX.md) and the domain documents |
| §4.3 Ownership rules | §4 |
| §5 Lifecycle and retention | §22–§23 and the per-entity sections |
| §6 Audit | §21, [schema/audit.md](./schema/audit.md) |
| §7 Migration strategy | §24 |

`DATABASE_SCHEMA.md` now only points here, so there is one specification.
