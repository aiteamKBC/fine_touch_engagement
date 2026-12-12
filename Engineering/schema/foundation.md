# Foundation Schema — 🟢 Implemented

Custom user model plus the Django framework tables (Phase 1, Stage B). Governing: [B002](../../BRDs/B002-initial-roles-super-admin-and-agent-supervisor-as-a-future-r.md), [B009](../../BRDs/B009-default-ui-language-locale-and-numeral-style.md), [B011](../../BRDs/B011-user-account-provisioning-and-onboarding.md), [T004](../../TDR/T004-authentication-session-cookies-email-login-argon2.md), [T006](../../TDR/T006-database-architecture-postgresql.md). Last updated: 2026-12-12.

Applied to the **Neon development branch** on 2026-12-12 (16 migrations). The tables are empty apart from Django's automatic framework metadata. **No user accounts exist** (none were authorised).

## 1. Tables
| Table | Owner | Origin | Purpose |
|---|---|---|---|
| `accounts_user` | accounts | `accounts.0001_initial` | Unified identity (Super Admin, Agent; Supervisor later) |
| `accounts_user_groups` | accounts (framework M2M) | `accounts.0001_initial` | User ↔ Group membership (future roles, T005) |
| `accounts_user_user_permissions` | accounts (framework M2M) | `accounts.0001_initial` | Direct permissions (not planned for use; roles via groups) |
| `auth_group` | Django auth | `auth.0001` | Roles (seeding proposed, T005) |
| `auth_group_permissions` | Django auth | `auth.0001` | Role → permission |
| `auth_permission` | Django auth | `auth.0001` | Permission catalogue (rows created automatically by `migrate`) |
| `django_content_type` | Django | `contenttypes.0001/0002` | Model registry (rows created automatically) |
| `django_session` | Django sessions | `sessions.0001` | Database-backed sessions (T004) |
| `django_migrations` | Django | (recorder) | Applied-migration history |

## 2. Foundation ERD (implemented)
```mermaid
erDiagram
  ACCOUNTS_USER ||--o{ ACCOUNTS_USER_GROUPS : "member of"
  AUTH_GROUP ||--o{ ACCOUNTS_USER_GROUPS : "has members"
  ACCOUNTS_USER ||--o{ ACCOUNTS_USER_USER_PERMISSIONS : "granted"
  AUTH_PERMISSION ||--o{ ACCOUNTS_USER_USER_PERMISSIONS : "granted to"
  AUTH_GROUP ||--o{ AUTH_GROUP_PERMISSIONS : "grants"
  AUTH_PERMISSION ||--o{ AUTH_GROUP_PERMISSIONS : "granted by"
  DJANGO_CONTENT_TYPE ||--o{ AUTH_PERMISSION : "for model"

  ACCOUNTS_USER {
    uuid id PK "UUIDv7 (app)"
    varchar254 email UK "CHECK email = lower(email)"
    varchar128 password "Argon2id or unusable"
    varchar150 full_name
    varchar5 preferred_language "CHECK IN (ar, en), default ar"
    boolean is_active "default false"
    boolean is_staff "default false"
    boolean is_superuser "default false"
    timestamptz last_login "nullable"
    timestamptz date_joined
    timestamptz updated_at
  }
  ACCOUNTS_USER_GROUPS {
    bigint id PK "identity"
    uuid user_id FK
    int group_id FK
  }
  ACCOUNTS_USER_USER_PERMISSIONS {
    bigint id PK "identity"
    uuid user_id FK
    int permission_id FK
  }
  AUTH_GROUP {
    int id PK
    varchar150 name UK
  }
  AUTH_GROUP_PERMISSIONS {
    bigint id PK
    int group_id FK
    int permission_id FK
  }
  AUTH_PERMISSION {
    int id PK
    int content_type_id FK
    varchar100 codename
    varchar255 name
  }
  DJANGO_CONTENT_TYPE {
    int id PK
    varchar100 app_label
    varchar100 model
  }
  DJANGO_SESSION {
    varchar40 session_key PK
    text session_data
    timestamptz expire_date
  }
```
`django_session` has no FK to the user. The user ID lives inside the signed session data. This is why a `UserSession` link table is proposed for B013 ([identity-access.md](./identity-access.md)).

## 3. `accounts_user` — 🟢 Implemented
| Attribute | Value |
|---|---|
| Owning module | `accounts` (`apps/accounts/models.py`, `managers.py`) |
| Business purpose | One identity for every staff member; email login (T004) |
| BRDs / TDRs | B002, B009, B011 · T004, T006 |
| Data ownership & authorization | Written only by `accounts` services (Phase 2: user management by the Super Admin; B011). Read by other modules through `accounts` selectors. |
| Lifecycle / state transitions | created **inactive** with an unusable password → activated via invitation (Phase 2) → deactivated (`is_active=false`). Never hard-deleted. |
| Sensitive information | Email, full name (staff personal data); password hash (credential) |
| Retention / deletion | Kept for attribution of calls and audit. Anonymisation at end of employment is subject to B025. |
| Transaction boundaries | Creation together with its invitation and audit event in one transaction (Phase 2 proposal, [transactional-workflows.md](./transactional-workflows.md)) |
| Concurrency concerns | Email uniqueness is enforced by the unique constraint. A duplicate create raises `IntegrityError`, which maps to "email already exists". |
| Outstanding decisions | Role assignment (T005), session policy (B013), MFA (B014) |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid.uuid7()` (Python) | PK | — |
| email | varchar(254) | no | — | UK | `accounts_user_email_lowercase`: `CHECK (email = lower(email))`; plus `varchar_pattern_ops` LIKE index |
| password | varchar(128) | no | — | | Argon2id. An unusable marker until the user sets a password (B011; no default passwords) |
| full_name | varchar(150) | no | — | | — |
| preferred_language | varchar(5) | no | `'ar'` (Python) | | `accounts_user_preferred_language_valid`: `CHECK (preferred_language IN ('ar','en'))` (B009) |
| is_active | boolean | no | `false` | | Inactive until activation (B011) |
| is_staff | boolean | no | `false` | | Reserved; Django admin is not installed (T019 proposed) |
| is_superuser | boolean | no | `false` | | Break-glass only; **not** the Super Admin business role (T005 proposal) |
| last_login | timestamptz | yes | — | | Set by Django on login |
| date_joined | timestamptz | no | now (Python) | | Creation instant (UTC) |
| updated_at | timestamptz | no | auto | | `auto_now` |

Indexes and access patterns:

| Index | Columns | Serves |
|---|---|---|
| `accounts_user_pkey` | id | Lookups by ID (sessions, FKs) |
| `accounts_user_email_key` | email | Login by email (unique) |
| `accounts_user_email_…_like` | email `varchar_pattern_ops` | Prefix search (admin user list, Phase 2) |
| M2M join tables | user_id, group_id / permission_id (+ unique pair) | Role checks |

## 4. Django framework tables
| Table | Notes |
|---|---|
| `auth_group`, `auth_group_permissions`, `auth_permission` | Roles via permissions (T005 proposal: seed `super_admin`, `agent`). `auth_permission` holds 20 framework rows created automatically by `migrate`. |
| `django_content_type` | 5 framework rows created automatically by `migrate` |
| `django_session` | Empty. Session lifetime is policy B013 (open). A `clearsessions` job is proposed (T010). |
| `django_migrations` | 16 rows |

## 5. Verification evidence (2026-12-12)
All checks were read-only except `migrate`. Identifiers and credentials are omitted.

| Check | Result |
|---|---|
| Target identity before migrating (`verify_database_target`, direct and pooled) | Neon project, branch and endpoint match the configured expected identity |
| Pre-migration state | 0 user tables in any schema; `public` schema only; extension `plpgsql` only |
| Engine | `PostgreSQL 18.7` |
| Transport | Client-side TLS in use; `sslmode=require`, `channel_binding=require`; libpq 18.4 |
| `migrate --plan` | 16 framework/foundation migrations. The only removal (`contenttypes.0002` "Remove field name") drops a column on a table created moments earlier in the same plan, so no data could be lost |
| `migrate` (`FTEC_DATABASE_ACCESS=migration`, direct endpoint) | 16 × OK |
| Same command with pooled access | Refused by the guard (expected) |
| `showmigrations` | All `[X]` |
| `migrate --check` / `makemigrations --check --dry-run` | Exit 0 / "No changes detected" |
| Tables in `public` | The 9 tables in §1; none outside `public` |
| Row counts | `accounts_user` 0, groups 0, sessions 0; `auth_permission` 20, `django_content_type` 5, `django_migrations` 16 (automatic framework metadata) |
| Model ↔ database comparison | 32 model fields compared: columns, nullability and named constraints all present; no extra columns. **0 differences** |
| `accounts_user` CHECK constraints in the DB | `accounts_user_email_lowercase`, `accounts_user_preferred_language_valid` |
