# Audit Trail — AuditEvent

Scope: the append-only accountability record. Governing: [B015](../../BRDs/B015-audit-log-scope-retention-and-access.md) (Approved 2026-12-12, option A), [B025](../../BRDs/B025-data-retention-and-deletion-periods.md), [B013](../../BRDs/B013-session-and-login-policy.md), [T014](../../TDR/T014-security-baseline.md), [T020](../../TDR/T020-transactional-integrity-idempotency-and-asynchronous-processing.md). Last updated: 2026-12-12.

**Status:** 🟢 Implemented.

> **🟢 Implemented 2026-12-12** — `audit.0001_initial` applied to the Fine Touch Neon database. Code: `backend/apps/audit/`. Writes go through `apps.audit.services.record()` inside the same transaction as the change (T020 R4). The ORM refuses updates and deletes (`AppendOnlyError`); keys such as `password`, `token`, `secret` and `code` are stripped from metadata. Database-level append-only (INSERT/SELECT grants for the app role) is a **production go-live requirement**, because no separate roles exist yet (owner decision 2026-12-12). Readers: Super Admin (`audit.view_auditevent`) via `/admin/audit` and the per-user activity panel. Retention: proposed 2 years (B025 open).

```mermaid
erDiagram
  ACCOUNTS_USER |o--o{ AUDIT_AUDITEVENT : "actor (nullable: system/anonymous) [IMPL]"
  AUDIT_AUDITEVENT {
    uuid id PK
    timestamptz occurred_at
    uuid actor_id FK "nullable"
    varchar actor_type "user|system|anonymous"
    varchar action "e.g. auth.login_failed"
    varchar outcome "success|failure|denied"
    varchar target_type "e.g. accounts.user"
    varchar target_id "text, no FK"
    inet ip_address
    varchar request_id
    jsonb metadata "no secrets"
  }
```

### 1. AuditEvent — `audit_auditevent` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `audit`. Other modules call `audit.services.record(...)`; they never write the table directly. |
| Business purpose | Who did what, to what, when, from where, and with which outcome (B015 acceptance criteria) |
| BRDs / TDRs | B015, B013 (lockout events audited), B025 · T014, T020 |
| Data ownership & authorization | Insert-only through `audit.services`. Read-only view for the Super Admin (`audit.view_auditevent`) if B015 option A is approved. No update or delete path in the application. Once roles are split (database.md §27), the application role gets only `INSERT, SELECT` on this table. |
| Lifecycle / state transitions | Immutable after insert. Only removed by the retention purge job. |
| Sensitive information | IP addresses, actor identity, target identifiers. `metadata` must never contain passwords, tokens, session keys, call content or recording URLs. |
| Retention / deletion | Proposed 2 years (B015 option A; confirm under B025). Batched purge job that audits itself. |
| Transaction boundaries | **Written inside the same transaction** as the business change it records, so a rolled-back change leaves no event and a committed change always has one. Failed-login events (no business change) are written in their own short transaction. |
| Concurrency concerns | None. Insert-only, no contention. UUIDv7 keeps inserts append-ordered. |
| Outstanding decisions | B015 scope, viewers and retention (Batch 2 decision 5); whether recording playback and exports are audited (yes if option A) |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | uuid7 (app) | PK | |
| occurred_at | timestamptz | no | now | | |
| actor_id | uuid | yes | — | FK → `accounts_user` | `PROTECT`; NULL for system or anonymous |
| actor_type | varchar(10) | no | — | | `CHECK IN ('user','system','anonymous')`; `CHECK ((actor_type='user') = (actor_id IS NOT NULL))` |
| action | varchar(64) | no | — | | Dotted vocabulary defined in code (`auth.login`, `auth.login_failed`, `accounts.user_created`, `accounts.invitation_issued`, `accounts.role_changed`, `accounts.session_revoked`, …) |
| outcome | varchar(10) | no | — | | `CHECK IN ('success','failure','denied')` |
| target_type | varchar(64) | no | `''` | | `app_label.model`; text, no FK (survives purges) |
| target_id | varchar(64) | no | `''` | | |
| ip_address | inet | yes | — | | From the trusted proxy header only (T014) |
| request_id | varchar(64) | no | `''` | | Correlates with logs |
| metadata | jsonb | no | `'{}'` | | Small, non-sensitive context |

| Index | Columns | Serves |
|---|---|---|
| `audit_time_idx` | occurred_at | Chronological view, retention purge |
| `audit_actor_time_idx` | actor_id, occurred_at | "What did this user do" |
| `audit_target_idx` | target_type, target_id, occurred_at | "What happened to this record" |
| `audit_action_time_idx` | action, occurred_at | Security reviews (failed logins) |

Relationships: User 0..1 — 0..n AuditEvent (actor).

## Open questions
1. B015: option A (security + sensitive business events, Super Admin read-only, 2 years)?
2. B025: confirm the retention period.
3. T014: is a tamper-evident hash chain needed? Not recommended at this scale; DB grants plus off-database log shipping are sufficient.

## Implemented action vocabulary (Phase 2)
| Prefix | Actions |
|---|---|
| `auth.` | `login`, `login_failed` (reason: unknown_email, bad_password, locked, inactive, no_role, native_superuser (2026-12-12); `mfa_attempts_exhausted` was used until 2026-12-12), `account_locked`, `password_verified`, `mfa_failed` (since 2026-12-12 every wrong code also counts toward the account lockout; reason `mfa_code`), `mfa_enrollment_started`, `mfa_enrolled`, `mfa_recovery_code_used`, `mfa_recovery_codes_regenerated`, `logout`, `session_expired` |
| `accounts.` | `user_created`, `user_updated`, `invitation_issued`, `invitation_revoked`, `invitation_accepted`, `user_activated`, `role_changed`, `user_suspended`, `user_reactivated`, `password_reset_issued`, `password_reset_completed`, `password_changed`, `password_change_failed`, `mfa_reset`, `sessions_revoked`, `user_unlocked`, `super_admin_recovered`, `privileged_recovery_denied` (outcome `denied`; added 2026-12-12) |

Implemented constraints: `audit_auditevent_actor_type_valid`, `audit_auditevent_outcome_valid`, and `audit_auditevent_actor_consistent` (`actor_type='user'` ⇔ `actor_id IS NOT NULL`). Indexes: `audit_time_idx`, `audit_actor_time_idx`, `audit_target_idx`, `audit_action_time_idx`.
