# Database — Master Reference

**Authoritative master document for the Fine Touch Engagement Center database.** It replaces the former `DATABASE_SCHEMA.md` (now a pointer, see §31). Detailed table designs: [schema/](./schema/INDEX.md).

Last updated: 2027-01-01 (`shopify.0006_history_payment_acceptance` and `crm.0012_platform_display_names` applied to the central CRM database after a verified backup; figures unchanged). Earlier: 2027-01-01 (`shopify.0006` prepared; SH-17). Earlier: 2026-12-30 (the 12 B045–B049 migrations applied to the central CRM database). Earlier: 2026-12-30 (final release readiness: `shopify.0005_history_recognition`, SH-14). Earlier: 2026-12-30 (Shopify tables and seven prepared Shopify-related migrations, including the former store historical import; B049/T037). Earlier: 2026-12-29 (omnichannel messaging tables and `leads.0005`, prepared, not applied; B045–B048/T033–T036). Earlier: 2026-12-13 (shared CRM schema `crm`, B035/T022; guest-checkout identity, lifecycle, opportunities and call outcomes, B036/T023) · Governing decisions: [T006](../TDR/T006-database-architecture-postgresql.md) (Accepted; Neon revision 2026-12-12), [T016](../TDR/T016-deployment-environments-and-local-development.md) (cloud-first, Accepted 2026-12-12), [T015](../TDR/T015-testing-strategy.md) (revised 2026-12-12), [T020](../TDR/T020-transactional-integrity-idempotency-and-asynchronous-processing.md) (Proposed), [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md) (Approved).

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
- **Scoped exception: shared CRM [APPROVED] (owner 2026-12-13, B035/T022):** the Fine Touch e-commerce backend may connect, with its own least-privilege role (proposed, not created), **only** to execute the approved operations in schema `crm`. It has no table privileges and no access to schema `public`. The Engagement Center owns schema `crm`, its migrations and the contract ([integration package](./integration/shared-crm/README.md)).
- **Provider neutrality [APPROVED] (T011 principle in T003):** provider identifiers are opaque strings plus a `provider` column. There are no provider-specific tables.

## 5. Database naming conventions
| Object | Convention | Example | Status |
|---|---|---|---|
| Database | Environment-scoped, provider default (`neondb`) | — | [IMPLEMENTED] |
| Schema | `public` for Engagement Center modules; **`crm`** for the shared customer master (B035/T022), tables named `crm.<entity>` via `db_table = 'crm"."<entity>'` | `crm.customer` | [IMPLEMENTED] |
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
- **Schema `crm` (T022) [IMPLEMENTED]:** UUIDv7 from Python for ORM instances **and** `DEFAULT uuidv7()` (PostgreSQL 18 built-in, no extension), because rows are created by the shared SQL operations.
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
- **Exception for schema `crm` (T022) [IMPLEMENTED]:** reviewed `RunSQL` in `crm` migrations creates the schema, PL/pgSQL operations and triggers (immutability, audit, delete guard). They are never edited once applied; changes are new migrations.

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
| Customer personal data | Names, phones, e-mail, addresses (schema `crm`) | Minimum fields; access only through the CRM operations; audit of every change (field names only); no hard delete; retention and erasure per B025 | Schema [IMPLEMENTED] 2026-12-13 (no records); real data [BLOCKED] on B016/B025 |
| Historical customer and sales records | Names, phones, addresses, items, amounts in `sales_history.source_row` (exact cell texts) and `sales_history.sale` snapshots | Engagement Center only; no endpoint; no website grant; outputs aggregate-only; source workbooks kept in git-ignored `.local/`; retention per B025 | Applied and imported 2026-12-15 (B039/T027) |
| Lead and call-outcome text | `leads_opportunity.interest_summary`, `calls_calloutcome.note` (schema `public`, Engagement Center only) | Free text may contain personal data; never exposed to the website role; written only by the owning services; retention per B025 | Schema [IMPLEMENTED] 2026-12-13 (no records); real data [BLOCKED] on B016/B025 |
| Voice and content | Recordings, transcripts, AI output | Stored outside the DB (object storage key only); legal review required | [BLOCKED] B016/B024/B026 |
| Shopify customers and orders | Names, emails, phone numbers, addresses, order contacts, abandoned-checkout contacts and raw webhook payloads (`src_shopify.*`, `shopify_webhook_event`; [schema/shopify-commerce.md](./schema/shopify-commerce.md)) | Written only by `apps.shopify` (inbound only); store-scoped keys; redaction webhooks blank personal fields at once; payloads blanked after `FTEC_SHOPIFY_PAYLOAD_RETENTION_DAYS`; no secret in any table | Schema applied 2026-12-30 (empty); real data [BLOCKED] on owner activation (B049 SH-1 to SH-3, B016, B025). Former store historical import (B049 §4.9) prepared, not run; its real exports stay in `.local/` (SH-11, SH-12) |
| Social conversations and marketing leads | Message bodies, platform identities (PSID, IGSID, WhatsApp id/BSUID), names and usernames, phone numbers, media metadata and captions, consent evidence, lead-form fields, AI suggestions, raw webhook payloads (`messaging_*`, [schema/omnichannel-messaging.md](./schema/omnichannel-messaging.md)) | Written only by `apps.messaging` services; agents see only assigned conversations; message content is never copied to `business_customer_interaction` or the audit log; lead-form fields minimised; no media file stored (T012 open; Instagram story media never); no token in any table; raw payloads blanked by a purge once B025 sets a period; retention per B025 | Schema applied 2026-12-30 (empty); real social data [BLOCKED] on B016/B025 and the governance reconciliation OC-14 (B046) |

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
  | Conversation messages, notes and media metadata | **[OPEN] B025**. No period has been proposed, so content is kept until decided. `FTEC_MESSAGING_MESSAGE_RETENTION_DAYS` (0 = keep) redacts the content of closed conversations in place, without deleting rows (`messaging.0003`). Erasure on request stays off until `FTEC_MESSAGING_ERASURE_ENABLED` (B046) | [omnichannel-messaging](./schema/omnichannel-messaging.md) |
  | Raw webhook payloads | **[OPEN] B025**; `payload` blanked by the daily purge after `FTEC_MESSAGING_RAW_PAYLOAD_RETENTION_DAYS` (0 = keep, the default); the event row is kept | [omnichannel-messaging](./schema/omnichannel-messaging.md) |
  | Lead Ads submissions | **[OPEN] B025** (also bounded by Meta's own lead availability, unconfirmed) | [omnichannel-messaging](./schema/omnichannel-messaging.md) |
  | AI suggestions | **[OPEN] B025, B026** | [omnichannel-messaging](./schema/omnichannel-messaging.md) |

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
| `crm_ecommerce` (NOLOGIN) + `ftec_ecommerce_app` (LOGIN) | Fine Touch e-commerce backend (B035/T022) | `USAGE` on schema `crm`; EXECUTE on 3 guest-checkout functions (`contract_version`, `normalize_phone`, `resolve_customer_by_phone`; narrowed from 18 by B036/T023); **no** table privileges, DDL, DELETE or access to `public`. **[PROPOSED, not created]** — SQL: [proposed-ecommerce-role.sql](./integration/shared-crm/proposed-ecommerce-role.sql) |
| CRM object owner (later) | Owns schema `crm` objects so SECURITY DEFINER operations do not run as `neondb_owner` | NOLOGIN, no other privileges. **[RECOMMENDED before production]** |

  Grants are applied by a reviewed migration (`RunSQL`) plus default privileges.
- **M7 central CRM roles — [DEFERRED] (2026-12-15, Integrated CRM Implementation):** the owner authorised narrowly scoped CRM-side roles "where safe". None was created: no process would use them yet (the synchronisation worker needs Redis and a Linux Celery host, T010), the worker writes through Django services across `crm`, `sync`, `src_*` and audit, so its privilege set cannot be narrowed meaningfully before its deployment is decided, and a LOGIN role needs owner-held credentials. Proposed design for that step: `crm_unified_reader` (NOLOGIN; `USAGE` on `unified`, `SELECT` on its views) for reporting, and a sync worker role with `SELECT, INSERT, UPDATE` (no `DELETE`) on `sync` and the `src_*` mirrors plus the application grants it needs. The new schemas grant nothing to PUBLIC (verified read-only).

## 28. Implemented, proposed and blocked schema status
| Group | Entities | Status |
|---|---|---|
| Foundation | User, Django auth/contenttypes/sessions/migrations tables | 🟢 Implemented (Fine Touch Neon database, 2026-12-12) |
| Identity and access (Phase 2) | Role (Group seeding), Invitation, PasswordReset, UserSession, MfaDevice, MfaRecoveryCode | 🟢 Implemented 2026-12-12 (`accounts.0002`, `accounts.0003`); `accounts.0004_concurrent_sessions` (B013 revision 2026-12-31: `slot` column, two sessions per user) **applied to the central CRM database on 2026-12-31** (owner prompt approving `accounts.0004_concurrent_sessions`; guarded procedure, after a verified backup); matching code not yet deployed |
| Audit | AuditEvent | 🟢 Implemented 2026-12-12 (`audit.0001`) |
| Business calendar | WorkingHours, Holiday | 🟡 B033 |
| Shared customer master (schema `crm`) | Customer, ContactPoint, Address, ExternalReference, IdempotencyRecord, CustomerEvent, LifecycleTransition | 🟢 Implemented 2026-12-13 (`crm.0001`–`crm.0004`; B035/T022, B036/T023) |
| Lead management (schema `public`) | Opportunity | 🟢 Implemented 2026-12-13 (`leads.0001`; B036/T023); directory reference and follow-ups 2026-12-14 (`leads.0002`, T025) |
| Historical sales (schema `sales_history`) | ImportBatch, SourceFile, SourceRow, Sale, ReconciliationLine; SaleCorrection | 🟢 **Implemented** (B039/T027, 2026-12-15): `crm.0005`, `sales_history.0001`, `sales_history.0002` applied; historical import executed. 🟡 SaleCorrection **prepared 2026-12-18, not applied** (`sales_history.0003`; [sales-history.md §14](./schema/sales-history.md)) |
| Central CRM channels (schemas `sync`, `src_kent_wnl`, `src_kent_fine_touch`, `unified`) | Source registry, mirrors, unified views, identity review, master catalogue, business permissions | 🟢 Implemented 2026-12-15 (`crm.0006`/`0007`, `channel_sync.0001`, `channel_mirror.0001`/`0002`, `leads.0003`, `unified.0001`/`0002`, `business.0001`/`0002`); mirrors filled by the one-time snapshot; live synchronisation not started (channel capture not installed) |
| Telephony and calls | Call, CallEvent, CallOutcome, Callback · Queue, QueueMembership, Disposition · PhoneNumber · (CallbackTask, CallLeg superseded) | 🟢 Call, CallEvent (2026-12-12, `calls.0001`/`0002`), CallOutcome (`calls.0003`), queue/legs/transfer/Callback (2026-12-14, `calls.0004`, T025) · 🟡 B020/B031 · 🔴 B018/B019 |
| Presence | AgentPresence, PresenceEvent | 🟢 Implemented 2026-12-12 (`presence.0001`); after-call work and device readiness 2026-12-14 (`presence.0002`, T025); Away still 🟡 B022 |
| Recordings, AI and quality | Recording, ProcessingJob, QualityEvaluation · Transcript, TranscriptSegment, CallAnalysis | 🟢 Switched-off foundation 2026-12-14 (`recordings.0001`/`0002`, `quality.0001`/`0002`, T026) · 🔴 T012/T013, B024/B026 |
| Shopify commerce | Store, WebhookEvent, SyncRun, PrivacyRequest, IdentityBaseline, IdentityChange, HistoryBatch, HistoryRecord (`public.shopify_*`); Customer, Address, Product, Variant, Media, InventoryLevel, Order, OrderLine, Transaction, Refund, Fulfillment, AbandonedCheckout, Discount (`src_shopify`) | 🟢 Applied 2026-12-30 (`shopify.0001`–`0005`, `crm.0011`, `unified.0007`, `unified.0008`; B049/T037); tables empty, every Shopify switch off |
| Messaging (omnichannel) | ChannelAccount, WebhookEvent, Contact, Conversation, Message, ConversationNote, ConversationEvent, ConversationLink, ConsentRecord, MessageTemplate, LeadAdSubmission, Attribution, AdInsightDaily, AiSuggestion, AutomationDelivery, DataDeletionRequest | 🟢 Applied 2026-12-30 (`messaging.0001`/`0002`/`0003`, `leads.0005`; B045–B048/T033–T036); tables empty, every live switch off; the earlier WhatsApp-only design is ⚪ superseded |
| Follow-ups, notifications, reporting | FollowUpTask, Notification, ExportJob | 🟡 B029/B032/B031 |

Totals: 46 domain entities, of which 25 are implemented, 7 superseded, 8 proposed and 6 blocked (count history: [schema/INDEX.md §2](./schema/INDEX.md#2-entity-inventory)).

**Phase 3A migration record (2026-12-12).** Owner authorisation: the prompt "Phase 3A — Engagement Center Operations & Simulated Telephony", limited to the additive Phase 3A schema and its operational reference data. Procedure (ENVIRONMENTS.md §4):
1. `verify_database_target` passed (development; project, branch and endpoint match; `neondb`; PostgreSQL 18.7; TLS).
2. `migrate --plan` listed only `calls.0001_initial`, `calls.0002_seed_operational_permissions` and `presence.0001_initial`.
3. `sqlmigrate` review: CREATE TABLE ×4, constraints and indexes on the new tables only; no DROP, DELETE, TRUNCATE or ALTER of existing tables.
4. A read-only snapshot was taken before and after. Row counts of every existing table were unchanged, except `auth_permission` (+3), `django_content_type` (+4), `auth_group_permissions` (+3) and `django_migrations` (+3). The MD5 fingerprints of `accounts_user`, `auth_group`, `accounts_user_groups` and `audit_auditevent` were identical.
5. `migrate --check` is clean.

No call or presence rows were created. Evidence is in `.local/phase3a/` (git-ignored). Full inventory: [schema/INDEX.md](./schema/INDEX.md).

**Phase 4A shared CRM migration record (2026-12-13).** Owner authorisation: the prompt "Phase 4A — Shared CRM Database Foundation" §12, limited to schema `crm` and strictly necessary additive changes. Procedure (ENVIRONMENTS.md §4):
1. Read-only privilege inspection (schemas, search_path, role attributes, PUBLIC grants, default privileges); `crm` did not exist.
2. `verify_database_target` passed (development; project, branch and endpoint match; `neondb`; PostgreSQL 18.7; TLS with channel binding).
3. `migrate --plan` listed only `crm.0001_initial` and `crm.0002_integrity_and_operations`.
4. `sqlmigrate` review: `CREATE SCHEMA crm`, `REVOKE ALL ON SCHEMA crm FROM PUBLIC`, 6 `CREATE TABLE "crm".…`, constraints and indexes on those tables only, 43 `CREATE FUNCTION crm.…`, 13 triggers on `crm` tables, and a `REVOKE … FROM PUBLIC` on `crm` functions. No DROP, DELETE, TRUNCATE, GRANT, role statement or change to any `public` object.
5. Applied with `FTEC_DATABASE_ACCESS=migration`. Read-only snapshot before and after: every one of the 17 other `public` tables has identical row counts and MD5 fingerprints; only `django_migrations` (+2) and `django_content_type` (+6, Django's registration of the new models) changed. The `search_path`, database ACL, `public` schema ACL and role count (21) are unchanged.
6. Read-only verification: 6 tables in `crm` (0 rows), none in `public`; 17 SECURITY DEFINER operations; all 43 functions pin `search_path = pg_catalog, pg_temp`; no function executable by PUBLIC; no role created. Non-writing operations and 20 invalid-input cases of the write operations were exercised inside READ ONLY transactions with the expected results and error codes.
7. `migrate --check` is clean.

No customer, contact, address, link, idempotency or audit row was created. Evidence is in `.local/phase4a/` (git-ignored).

**Phase 4A identity, guest checkout and lead management migration record (2026-12-13).** Owner authorisation: the prompt "Phase 4A — Shared CRM Identity, Guest Checkout and Lead Management" §12 (global phone uniqueness, atomic phone resolution, lifecycle and lead foundation, call-to-customer relationship and dispositions). Procedure (ENVIRONMENTS.md §4):
1. Read-only pre-check: all `crm` tables empty; **0** active phone numbers shared by two customers (no conflict, so the uniqueness migration could proceed); 3 calls and 6 call events exist (not touched, not backfilled); no `crm_*`/`ftec_*` roles.
2. `verify_database_target` passed (development; project, branch and endpoint match; `neondb`; PostgreSQL 18.7; TLS with channel binding).
3. `migrate --plan` listed only `crm.0003_identity_and_lifecycle`, `crm.0004_guest_checkout_and_lifecycle_operations`, `calls.0003_calloutcome`, `leads.0001_initial`.
4. `sqlmigrate` review: `crm.0003` creates `crm.lifecycle_transition`, adds `lifecycle_stage` (default `lead`) and `lifecycle_changed_at` to `crm.customer`, the partial UNIQUE index `crm_contact_phone_unique` and CHECKs; `crm.0004` creates 7 functions, replaces 3 (`_add_contact`, `get_customer`, `contract_version`; same signatures), 3 triggers, and re-runs the PUBLIC revoke; `calls.0003` and `leads.0001` create one table each in `public` with constraints, FKs and indexes. No DROP, DELETE, TRUNCATE, GRANT, role statement or change to an existing `public` table. Previously applied migration files were not edited.
5. Applied with `FTEC_DATABASE_ACCESS=migration`. Read-only snapshot before and after: every pre-existing table has identical row counts and MD5 fingerprints (including `calls_call`, `calls_callevent`, accounts, audit and presence); only `django_migrations` (+4) and `django_content_type` (+3) changed; 3 new empty tables. `search_path`, database ACL, `public` ACL and role count (21) unchanged.
6. Read-only verification: 7 tables in `crm`; 50 functions, 19 SECURITY DEFINER, all pinned; 16 triggers; no PUBLIC execute; no grants on the new tables; contract version 2.0.0; validation paths of `resolve_customer_by_phone`, `advance_lifecycle_stage` and `get_customer` returned the expected codes in READ ONLY transactions (operations that take row locks before validating cannot be probed read-only).
7. `migrate --check` is clean.

No customer, lead, opportunity, outcome or lifecycle row was created. Evidence is in `.local/phase4b/` (git-ignored).

**Historical import migration record (2026-12-15).** Owner authorisation: prompt "Phase 1: Historical Data Import and Central CRM Database Foundation" and "Final Historical Data Source Confirmation" (B039/T027). Target verified; full rehearsal in rolled-back transactions; `migrate --plan` listed only `crm.0005`, `sales_history.0001`, `sales_history.0002`; applied with `FTEC_DATABASE_ACCESS=migration`; import batch `01a2792b-…` completed. Pre-existing tables compared by row count and checksum before and after. Record: [schema/sales-history.md](./schema/sales-history.md) §8a, §10.

**Central CRM multi-channel migration record (2026-12-15).** Owner authorisation: prompt "Phase 3 — Central CRM Database Implementation" (B040 Approved, T028 Accepted). New schemas: `sync` (synchronisation state, inbox, conflicts, outbound commands), `src_kent_wnl` (17 mirror tables), `src_kent_fine_touch` (10 mirror tables), `unified` (14 read views, 2 functions); `crm` gains 6 tables and FKs to `crm.source_system` replacing five CHECK lists (contract **2.2.0**); `leads_opportunity` gains `channel_code`/`channel_reference`. Procedure (ENVIRONMENTS.md §4): read-only baseline (row counts and content hashes of 16 tables); `sqlmigrate` review; all six migrations applied in one transaction and rolled back with 14 constraint-rejection checks; applied with `FTEC_DATABASE_ACCESS=migration`; read-only verification: baseline unchanged (524 customers, 555 sales, 179 held rows), FKs validated, no PUBLIC privileges on the new schemas, `unified.sale` net total equal to `sales_history.sale`; `migrate --check` and `makemigrations --check` clean. Mirrors empty; no external database contacted. Record: [schema/central-crm-master-model.md](./schema/central-crm-master-model.md) §7. Evidence in `.local/phase3/` (git-ignored).

**Synchronisation hardening (2026-12-16) — migration prepared; APPLIED 2026-12-16** (owner prompt "Central CRM — Controlled Production Synchronization Implementation"; guarded procedure, Neon identity re-verified; pre-checks: it was the only pending migration, the SQL is additive, existing rows satisfy every new constraint, no waiting locks; `migrate --check` clean afterwards; [checkpoint](./integration/central-crm-production-sync-checkpoint.md)). Original note: Owner prompt "Central CRM — Synchronization and Data Quality Hardening" (applying migrations to shared databases not authorised). `channel_sync.0002_hardening` is **additive only** (reviewed with `sqlmigrate`: no drop, delete or update): `sync.source` gains failure counters, pause time, capture verification status/detail; `sync.run` gains `table_counts`, `discrepancies` and latency percentiles; new tables `sync.discrepancy` (differences found by a full comparison, recorded before repair), `sync.value_history` (previous/new financial values of orders, order lines and payments) and `sync.identity_baseline` (keyed hashes of linked channel identities); partial unique index `sync_conflict_one_open`. Until it is applied the engine code must not run against the shared database (it writes the new columns); the monitoring API reports `schema_ready=false`. Record: [hardening checkpoint](./integration/central-crm-sync-hardening-checkpoint.md).

**Integrated CRM migration record (2026-12-15).** Owner authorisation: prompt "Fine Touch Engagement Center — Integrated CRM Implementation" (B040 Approved, T028 Accepted). Migrations `crm.0007_channel_provenance_and_test_review` (a registered sales channel may be the provenance of a customer the Engagement Center creates from channel data; review reason `suspected_test_record`; contract 2.3.0), `unified.0002_detail_views` (`channel_product_detail`, `quote_request_detail`, `sale_contact`, `sale_event`), `business.0001_initial` (permission holder, `managed = False`, no table) and `business.0002_seed_permissions` (seven `business.*` permissions granted to the existing agent and super_admin groups; additive and idempotent). Procedure (ENVIRONMENTS.md §4): target verified; each migration rehearsed inside a rolled-back transaction first; applied with `FTEC_DATABASE_ACCESS=migration`; `migrate --check` clean. Read-only fingerprints before and after: `sales_history` (857 source rows including the 179 held rows, 555 sales), the 524 pre-existing customers with their contact points, events and lifecycle transitions, `leads_opportunity`, `calls_*` and `accounts_user` are byte-identical. The authorised one-time snapshot then filled the mirrors (Kent Fine Touch 2,739 rows, Kent WNL 1,701) in enforced read-only sessions on the channel databases; identity resolution created 1 customer (source `kent_fine_touch`, with 2 channel links) and 6 identity reviews; product matching proposed 6 master products (unconfirmed). No role was created (M7 deferred, §27). Evidence: `.local/phase4/` (git-ignored) and [the implementation checkpoint](./integration/central-crm-integrated-implementation-checkpoint.md).

**Collection verification migration (prepared 2026-12-27; status correction 2026-12-27: found applied in the central CRM database by a read-only check of `django_migrations`).** `business.0006_collection_verification` (T028 M19) creates table `business_collection_verification` (staff confirmations of cash collected for website cash-on-delivery orders; B040 §15c P7) and trigger function `business_collection_verification_guard()` (blocks deletes and changes to the core fields; the void fields can be set once). Additive; no existing table, row, view or permission changes, and no website or mirror table is touched. Columns and rules: [central-crm-financial-reporting.md §3b](./schema/central-crm-financial-reporting.md). Until it is applied, verification answers 409 `verification_unavailable` and the reporting SQL is exactly as before (the table is checked with `to_regclass` at query time). Applying it needs owner authorisation and the guarded procedure (ENVIRONMENTS §4).

**Native sales migrations (prepared 2026-12-27, NOT applied).** Owner prompt "Complete Business Capability Implementation" ([B041](../BRDs/B041-native-engagement-center-sales-quotations-orders-payments-and-service.md), [T029](../TDR/T029-native-sales-documents-ledger-and-unified-integration.md)). Six additive migrations, applied in this order: `crm.0009_native_sale_lifecycle_evidence` (contract 2.5.0; lifecycle still off), `leads.0004_opportunity_pipeline` (opportunity stage, value and loss reason; the new columns have database defaults), `business.0007_customer_profile` (`business_customer_profile`), `orders.0001_initial` (`orders_*` tables), `orders.0002_integrity_and_seed` (no-delete, transition and append-only triggers; number sequences; `crm.channel_status_map` rows for `engagement_center`; role permissions) and `unified.0005_native_sales` (native branch in five `unified` views). No website, mirror or synchronisation object is touched. The SQL has not been executed anywhere (no isolated database). Detail, rules and rollback: [schema/native-sales.md](./schema/native-sales.md). Applying them needs owner authorisation and the guarded procedure (ENVIRONMENTS §4).

**Customer identity, merge and interactions migrations (prepared 2026-12-28, NOT applied).** Owner prompt "Implement Customer Identity, Lifecycle, Historical Reconciliation and Customer Merge" ([B042](../BRDs/B042-customer-identity-lifecycle-reconciliation-and-merge.md), [T030](../TDR/T030-customer-identity-lifecycle-and-merge-architecture.md)). Four additive migrations (revised the same day by the owner's final B042 corrections), applied after the native sales migrations in this order: `crm.0010_customer_merge_and_purchase_evidence` (contract 2.6.0: append-only `crm.customer_merge`, `crm.merge_customers` with copy-and-retire of contacts, addresses and external references, `communication` source kind with five platforms, `platform_identity` review type, historical purchase evidence, append-only `crm.customer_merge_reversal` and `crm.unmerge_customers` for the audited recovery of an incorrect merge; lifecycle still off), `business.0008_merge_and_interactions` (append-only `business_customer_interaction`; `business.merge_customers` granted to the Super Admin role only) `business.0009_uat_cleanup_and_historical_settlement` (append-only `business_uat_cleanup` and `business_historical_settlement`; `business.uat_cleanup` granted to the Super Admin role only) and `unified.0006_merged_customer_read_through` (`unified.sale` and `unified.customer_360` read merged customers as the surviving customer; `is_test` of sales, payments and quotation requests means an active UAT cleanup row). No historical, financial, website, mirror or synchronisation row is changed; a merge never deletes or reassigns a record. The SQL has not been executed anywhere (no isolated database). Detail, rules and rollback (a schema rollback does not undo merges already made; an incorrect merge is reversed with `crm.unmerge_customers`): [schema/customer-identity-and-merge.md](./schema/customer-identity-and-merge.md). Applying them needs owner authorisation and the guarded procedure (ENVIRONMENTS §4).

**Unified sales workspace migration (prepared 2026-12-28, NOT applied).** Owner prompt "Next Phase — Unified Sales Workspace" ([B043](../BRDs/B043-unified-sales-workspace.md), [T031](../TDR/T031-unified-sales-workspace-architecture.md)). One additive migration, applied after the four B042 migrations: `orders.0003_sales_interaction` (append-only `orders_sales_interaction`, one saved workspace outcome linking the customer, the conversation-history row, the opportunity and the document it produced, and `orders_sales_interaction_line`, the products discussed with their catalogue snapshot and quantity; no-update and no-delete triggers reuse the orders.0002 functions). No existing table, view or row changes. The SQL has not been executed anywhere (no isolated database). Detail and rollback: [schema/sales-workspace.md](./schema/sales-workspace.md). Applying it needs owner authorisation and the guarded procedure (ENVIRONMENTS §4).

**Shopify commerce migrations (prepared 2026-12-30; **Applied to the central CRM database on 2026-12-30** (owner prompt "B045–B049 — Approved Production Release"; [final-release-readiness.md §9](./integration/final-release-readiness.md#9-production-release-record-2026-12-30))).** Owner prompt "B049 — Shopify Commerce Integration" ([B049](../BRDs/B049-shopify-commerce-integration.md), [T037](../TDR/T037-shopify-commerce-integration-architecture.md)). Five additive migrations: `shopify.0001_initial` (schema `src_shopify` and the 16 Shopify tables), `shopify.0002_integrity_and_seed` (no-delete trigger on every Shopify table; `shopify.manage_stores` and `shopify.view_reports` for Super Admins), `shopify.0003_identity_changes_and_background_runs` (finalisation 2026-12-30: `shopify_identity_baseline` and `shopify_identity_change` for SH-9, and the `queued` status and progress fields of `shopify_sync_run`), `crm.0011_shopify_channel` (registry row `shopify`, inactive; 18 status-map rows in which only carrier-confirmed delivery counts as a confirmed sale; `record_channel_purchase` accepts `shopify`; contract 2.7.0) and `unified.0007_shopify` (Shopify branches in ten unified views). Website mirrors, `sync`, `sales_history` and historical records are untouched. Validated forward, backward and re-applied on a disposable isolated database ([schema/shopify-commerce.md](./schema/shopify-commerce.md)). Applying them to the shared database needs owner authorisation (ENVIRONMENTS §4).

**Former Shopify store historical import (prepared 2026-12-30, B049 §4.9, T037 §7a; migrations applied 2026-12-30, the import itself NOT run).** Two more additive migrations: `shopify.0004_history_import` (store status `closed`; `shopify_history_batch` and `shopify_history_record` with no-delete triggers; `src_shopify.discount`; `tags`, `discount_codes` and `shipping_method` on `src_shopify.order`) and `unified.0008_closed_shopify_store` (a closed store's products hidden, unpriced and not purchasable; no payment reference for synthetic transaction IDs). With the five above, **seven** Shopify-related migrations are prepared. **Final release readiness (2026-12-30):** an eighth, `shopify.0005_history_recognition` (table `shopify_history_recognition` for the owner-approved historical recognition of the former store's fulfilled orders, SH-14, with a no-delete trigger; hold reason `probable_existing_sale`), prepared, not applied; `business.finance` reads it (closed stores only). All pending migrations of B041–B049 were applied together on a fresh disposable database and rolled back (see [integration/final-release-readiness.md](./integration/final-release-readiness.md)). Validated forward, backward and re-applied on the disposable database; the import itself was run there with synthetic exports only ([integration/shopify-history-import.md](./integration/shopify-history-import.md)).

**Historical payment acceptance (SH-17, 2027-01-01; B049 §4.9 item 4c, T037 §7a item 11).** One additive migration, `shopify.0006_history_payment_acceptance` (table `shopify_history_payment_acceptance`, no-delete trigger), **applied to the central CRM database on 2027-01-01** (guarded procedure, verified backup; the table is empty until the owner-approved run, and every figure was identical before and after). With it, `crm.0012_platform_display_names` (data only: the Arabic display labels of WhatsApp, Facebook and Instagram in `crm.source_system` become English; codes and relationships unchanged; [schema/customer-identity-and-merge.md](./schema/customer-identity-and-merge.md)). `business.finance` reads it (closed stores only) for the evidence basis `historical_acceptance`; no amount, class or receivable changes ([schema/shopify-commerce.md](./schema/shopify-commerce.md), [integration/shopify-history-import.md §12](./integration/shopify-history-import.md)).

**Omnichannel messaging migrations (prepared 2026-12-29; **Applied to the central CRM database on 2026-12-30** (owner prompt "B045–B049 — Approved Production Release"; [final-release-readiness.md §9](./integration/final-release-readiness.md#9-production-release-record-2026-12-30))).** Owner prompt "Omnichannel CRM — Documentation & Local Implementation" ([B045](../BRDs/B045-omnichannel-conversations-and-unified-inbox.md)–[B048](../BRDs/B048-conversation-automation-existing-bots-and-ai-assistance.md), [T033](../TDR/T033-meta-integration-boundary.md)–[T036](../TDR/T036-attribution-and-marketing-data.md)). Three additive migrations, applied after the B042 and B043 migrations in this order: `leads.0005_social_channels` (adds `facebook`, `instagram` and `meta_lead_ad` to the opportunity source channels and re-creates the CHECK constraint), `messaging.0001_initial` (sixteen `messaging_*` tables: channel accounts, raw webhook events, platform contacts, conversations, messages, notes, events, links, consent records, WhatsApp templates, Lead Ads submissions, attribution, daily advertising figures, AI suggestions, the n8n outbox and data-deletion requests) and `messaging.0002_integrity_and_seed` (append-only and no-delete triggers; the raw-event guard, which allows only processing columns to change and the payload to be blanked; permissions `messaging.*` seeded: Agent `handle_conversations`, Super Admin all five). The `crm`, `business`, `unified` and `orders` schemas are unchanged; no website, mirror or synchronisation object is touched.

**Fourth migration (added 2026-12-29 during the release validation): `messaging.0003_privacy_erasure`.** It adds `redacted_at` and `erased_at`, plus handling columns on data-deletion requests. It also lets the triggers redact content in place, but only under the transaction-local flag `messaging.redaction`, so that erasure and retention can be honoured without deleting rows.

**Validation on an isolated database.** The four migrations were validated on 2026-12-29 against a disposable, isolated PostgreSQL 18.7 database. It was owner-approved and held synthetic data only. The validation covered:
- applying everything forward from an empty database;
- rollback and re-apply;
- compatibility with a production-like pre-omnichannel state: existing synthetic rows were byte-identical after applying;
- the `leads.0005` reverse, which is refused atomically once a social opportunity exists.

See the [validation report](./integration/omnichannel-validation-report.md). The SQL has **not** been executed on the shared or production database. Detail and rollback: [schema/omnichannel-messaging.md](./schema/omnichannel-messaging.md). Applying them needs owner authorisation and the guarded procedure (ENVIRONMENTS §4); live activation is separately not authorised.

**Customer notes migration (prepared 2026-12-18; **applied in production 2026-12-26** (status correction 2026-12-27: read-only check of `django_migrations`, applied 2026-12-26 09:14 UTC)).** `business.0005_customer_note` creates table `business_customer_note` (internal staff notes about a customer; append-only, withdrawn notes kept) and trigger function `business_customer_note_guard()`. Additive; no existing table, row or permission changes. Design, columns and rules: [customer-management-and-exports.md](./integration/customer-management-and-exports.md). Until it is applied, the notes endpoints answer 409 `notes_unavailable`. Applying it needs owner authorisation and the guarded procedure (ENVIRONMENTS §4).

**Status correction (2026-12-18, later the same day).** All six migrations listed below are applied in production: `business.0004`, `calls.0005`, `channel_sync.0003`, `sales_history.0003` and `unified.0003` at 11:46 UTC, `unified.0004` at 12:48 UTC (read-only check of `django_migrations` on 2026-12-18 at the owner's request (prompt "Proceed with the remaining approved improvements, including G-2"); production runs commit `3d50801`). No migration in the code base is pending. The follow-up, customer-editing, supervision, audit-label and review-reason changes implemented locally on 2026-12-18 need no migration. The original text follows.

**Remediation migrations (prepared 2026-12-18, NOT applied).** Owner prompt "Master Implementation, Remediation & Operational Readiness", 2026-12-18 (§22 prohibits applying migrations to production). Five migrations (four from that prompt, `unified.0003` from "Final Remediation and Deployment Readiness"); each needs owner authorisation and the guarded procedure (ENVIRONMENTS §4). None inserts, updates or deletes a business row. Framework rows they do write: `business.0004` inserts one `auth_permission` row and one `auth_group_permissions` row; applying any migration records a `django_migrations` row, and `sales_history.0003` lets Django add a `django_content_type` row for the new model.
- `sales_history.0003_sale_correction`: table `sales_history.sale_correction`, the append-only log of historical-sale corrections (field, previous and new value as text with NULL = unknown, required reason, optional evidence reference, actor, request id, time); a trigger refuses UPDATE, DELETE and TRUNCATE. Until it is applied, corrections are refused (`409 corrections_unavailable`) and no correction form is shown; the application detects the table with `to_regclass`, which never aborts a transaction. Detail: [sales-history.md §14](./schema/sales-history.md).
- `business.0004_correct_history_permission`: grants `business.correct_history` to the `super_admin` group (no table, no data).
- `calls.0005_callback_unique_per_kind`: the "one open or reserved callback per number" unique constraint becomes per number **and** `is_test` (`calls_callback_one_active_per_number_kind`), so a test callback can never block or absorb a real one ([telephony-calls.md](./schema/telephony-calls.md)).
- `unified.0003_catalogue_currency_unknown` (prepared 2026-12-18, owner prompt "Final Remediation and Deployment Readiness", F-07): `CREATE OR REPLACE VIEW unified.channel_product` with `price_currency` NULL for Kent Fine Touch (its variant prices carry no currency); Kent WNL keeps `EGP` (source column `price_egp`). Same columns and types; the dependent `unified.master_catalogue` is unchanged; reverse restores the previous definition exactly. No table, row or permission is touched.
- `unified.0004_sale_event_retention` (prepared 2026-12-18, owner prompt "CRM Customer Retention and Source Deletion Protection", 2026-12-18): `CREATE OR REPLACE VIEW unified.sale_event` without the `sync_deleted_at IS NULL` filters, so an order removed at the source keeps its status timeline (paid, cancelled and refunded dates). Same columns and types, no dependent view, no data read or written; reverse restores the previous definition exactly (verified read-only: 0 rows differ from the live view). Depends on `unified.0003`. **Prepared, not applied.**
- `channel_sync.0003_event_identity_with_xid`: `sync.inbound_event` is unique on (`source`, `source_event_id`, `source_xid`) (`sync_event_unique_xid`), so an event id reused after a channel log reset is stored instead of silently dropped ([central-crm-master-model.md](./schema/central-crm-master-model.md)).

**Status correction (2026-12-18).** `business.0003` and `crm.0008` below were documented as prepared and not applied. `django_migrations` records both as applied on 2026-12-17 (read-only check 2026-12-18); the owner confirmed on 2026-12-18 (prompt "Final Remediation and Deployment Readiness") that the production deployment of commit `ab2a362` on `main`, the application of both migrations, the backend restart and the session-endpoint check (HTTP 200) were performed and authorised on 2026-12-17. Read-only evidence: `crm.contract_version()` = 2.4.0, the `super_admin` group holds `business.confirm_payments`, and no lifecycle transition with reason `channel_purchase` exists. `CONTRACT_VERSION` in `apps/crm/vocabulary.py` was raised to 2.4.0 to match.

**Payment confirmation permission migration (prepared 2026-12-17; recorded as applied 2026-12-17, see the status correction above).** Owner prompt "Implement Payment & Collection Workflow and Business Dashboard Improvements" (B040 §15c). `business.0003_confirm_payments_permission` grants the existing-model permission `business.confirm_payments` (declared in `BusinessAccess.Meta.permissions`) to the `super_admin` group; it creates no table and changes no data; reverse is a no-op. **Not applied** (the prompt prohibits production migrations): until it is applied through the guarded procedure no user holds the permission and the order's financial actions are hidden. No other model or view changed: the workflow is read-only SQL plus a port to the websites' future financial APIs ([payment-collection-workflow.md](./integration/payment-collection-workflow.md)).

**Channel-purchase lifecycle migration (prepared 2026-12-16; recorded as applied 2026-12-17, see the status correction above; the original text follows).** Owner prompt "Business Dashboard — Approved Implementation" (B040 §15b G3). `crm.0008_channel_purchase_lifecycle` adds the forward-only function `crm.record_channel_purchase` and raises the contract to 2.4.0; it changes no table and grants nothing. It was **not applied** to the central CRM database (the prompt prohibits applying migrations to production), so `CONTRACT_VERSION` in `apps/crm/vocabulary.py` stays 2.3.0 (the deployed contract). The application detects the function with `to_regprocedure` and writes nothing until it exists **and** `FTEC_CRM_CHANNEL_LIFECYCLE_ENABLED` is on; `manage.py channel_lifecycle` evaluates read-only by default. No production backfill was run. Schema detail: [central-crm-master-model.md §7 (M13)](./schema/central-crm-master-model.md#7-migrations).

**Pre-telecom migration record (2026-12-14).** Owner authorisation: the prompt "Pre-Telecom Integration Implementation" §13 (only directly relevant additive migrations, with the target, plan and record preservation verified first; never the parked historical-sales migrations). Procedure (ENVIRONMENTS.md §4):
1. The historical-sales app and its unapplied migrations (`crm.0005`, `sales_history.0001`) were moved to `backend/parked/historical_sales/` first; `showmigrations` and `migrate --plan` confirmed they are no longer in the graph.
2. Read-only target verification: database `neondb`, with project, branch and endpoint matching the pinned values.
3. Read-only pre-check: no open calls; every existing status, end reason, event type and presence state is inside the new allowed sets; row counts recorded (calls 3, call events 6, outcomes 0, opportunities 0, presence 1, presence events 12, `crm.customer` 0).
4. `sqlmigrate` review of `calls.0004`, `leads.0002`, `presence.0002`, `recordings.0001`/`0002` and `quality.0001`/`0002`: additive columns, new tables, re-created CHECK and unique constraints (each DROP re-created in the same transaction), permission seeding, and two reviewed `RunSQL` back-fills (`customer_reference` from existing local customer links). Each migration runs in one transaction. No DELETE, TRUNCATE, GRANT or role statement; no applied migration edited.
5. Applied with `FTEC_DATABASE_ACCESS=migration` and explicit targets.
6. Read-only verification afterwards: the same row counts; `migrate --plan` empty; the `crm` schema still has 7 tables at `crm.0004`; no `sales_history` schema; the new permissions seeded to the Super Admin role.

No call, customer, lead, callback, recording, job or evaluation row was created. Scripts and outputs are in `.local/pretelecom/` (git-ignored). Database-backed tests remain **BLOCKED** (no isolated test database).

## 29. Links to the detailed schema documents
- [schema/INDEX.md](./schema/INDEX.md): entity inventory, master ERD, traceability matrix
- [schema/foundation.md](./schema/foundation.md): 🟢 implemented foundation, verification evidence
- [schema/identity-access.md](./schema/identity-access.md): roles, invitations, sessions (Phase 2 ERD)
- [schema/audit.md](./schema/audit.md): audit trail
- [schema/business-calendar.md](./schema/business-calendar.md): working hours and holidays
- [schema/sales-history.md](./schema/sales-history.md): historical customers and sales, import, reconciliation and recovery — **implemented and executed 2026-12-15** (B039/T027)
- [schema/customers.md](./schema/customers.md): shared customer master in schema `crm` (implemented), identity rules, commercial lifecycle, lead management (opportunities), future CRM entities, historical-import design
- [schema/central-crm-master-model.md](./schema/central-crm-master-model.md): multi-channel central CRM data model and Master ERD (Kent WNL, Kent Fine Touch) — **implemented 2026-12-15** (B040/T028; mirrors empty, synchronisation not started); actual structures of the source databases in [integration/source-databases.md](./integration/source-databases.md)
- [integration/shared-crm/](./integration/shared-crm/README.md): integration package for the e-commerce backend and the proposed role SQL
- [integration/telephony-provider/](./integration/telephony-provider/README.md): provider handover package (boundary, commands, events, media, security, configuration, acceptance checklist)
- [schema/customer-identity-and-merge.md](./schema/customer-identity-and-merge.md): customer merge record and function, merge reversal, interactions, historical settlement, UAT cleanup, merged-customer read-through (B042/T030; prepared, not applied)
- [schema/sales-workspace.md](./schema/sales-workspace.md): workspace outcomes and products discussed (B043/T031; prepared, not applied)
- [schema/native-sales.md](./schema/native-sales.md): native quotations, reservations, orders, payments, refunds and service cases (B041/T029) — **prepared 2026-12-27, not applied**
- [schema/telephony-calls.md](./schema/telephony-calls.md): queues, numbers, calls, events, legs, dispositions, callbacks
- [schema/presence.md](./schema/presence.md): agent presence
- [schema/recordings-ai.md](./schema/recordings-ai.md): recordings, transcripts, AI analysis
- [schema/omnichannel-messaging.md](./schema/omnichannel-messaging.md): omnichannel conversations, messages, platform identities, consent, Lead Ads, attribution, advertising figures, AI suggestions, automation outbox and raw webhook events (B045–B048/T033–T036; applied 2026-12-30)
- [schema/messaging.md](./schema/messaging.md): WhatsApp-only conversations and messages — ⚪ superseded 2026-12-29 by omnichannel-messaging.md (kept for decision history)
- [schema/followups-notifications-reporting.md](./schema/followups-notifications-reporting.md): follow-ups, notifications, exports
- [schema/transactional-workflows.md](./schema/transactional-workflows.md): transaction boundaries per workflow

## 30. References to relevant BRDs and TDRs
- **BRDs** (statuses as in [BRDs/INDEX.md](../BRDs/INDEX.md), 2026-12-12):
  - Approved: B002, B003, B007, B008, B009, B034, B035 (shared customer master; foundation implemented 2026-12-13; rule 1 revised by B036), B036 (guest-checkout identity, lifecycle, leads, call outcomes; foundation implemented 2026-12-13).
  - Implemented: B010, B011, B012, B013, B015.
  - Open: B020, B021, B022 (interim Phase 3A states implemented), B023, B025, B027 (customer master decided in B035; order integration open), B029, B030, B031, B032, B033.
  - Blocked: B018, B019.
  - Also relevant: B016, B017, B024, B026, B028.
- **TDRs** (statuses as in [TDR/INDEX.md](../TDR/INDEX.md)):
  - Accepted or implemented: T001–T010, T014–T020, T021 (Phase 3A, simulated telephony, presence and calls) T022 (shared CRM schema and contract; e-commerce role proposed) and T023 (guest-checkout resolution, lifecycle, call outcomes; contract 2.0.0).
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
