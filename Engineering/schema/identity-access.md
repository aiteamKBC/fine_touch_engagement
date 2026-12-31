# Identity and Access — Roles, Invitations, Password Recovery, Sessions, MFA

**Status: 🟢 Implemented 2026-12-12 (Phase 2).** Migration `accounts.0002_phase2_identity` and the seed `accounts.0003_seed_roles` were applied to the Fine Touch Neon database on 2026-12-12. Evidence is in §7.

Governing:
- BRDs (all approved): [B002](../../BRDs/B002-initial-roles-super-admin-and-agent-supervisor-as-a-future-r.md), [B011](../../BRDs/B011-user-account-provisioning-and-onboarding.md), [B012](../../BRDs/B012-password-reset-and-outbound-email-channel.md), [B013](../../BRDs/B013-session-and-login-policy.md), [B014](../../BRDs/B014-remote-access-restrictions.md), [B015](../../BRDs/B015-audit-log-scope-retention-and-access.md).
- TDRs: [T004](../../TDR/T004-authentication-session-cookies-email-login-argon2.md), [T005](../../TDR/T005-authorization-and-roles.md), [T019](../../TDR/T019-django-admin-and-break-glass-administration.md), [T020](../../TDR/T020-transactional-integrity-idempotency-and-asynchronous-processing.md).

Code: `backend/apps/accounts/`. Last updated: 2026-12-12.

## 1. Phase 2 ERD (as implemented)
```mermaid
erDiagram
  ACCOUNTS_USER ||--o{ ACCOUNTS_USER_GROUPS : "member of"
  AUTH_GROUP ||--o{ ACCOUNTS_USER_GROUPS : "role"
  AUTH_GROUP ||--o{ AUTH_GROUP_PERMISSIONS : "grants"
  AUTH_PERMISSION ||--o{ AUTH_GROUP_PERMISSIONS : "granted by"
  ACCOUNTS_USER ||--o{ ACCOUNTS_INVITATION : "invitee"
  ACCOUNTS_USER |o--o{ ACCOUNTS_INVITATION : "created_by (NULL = bootstrap)"
  ACCOUNTS_USER |o--o{ ACCOUNTS_INVITATION : "revoked_by"
  ACCOUNTS_USER ||--o{ ACCOUNTS_PASSWORDRESET : "for"
  ACCOUNTS_USER |o--o{ ACCOUNTS_PASSWORDRESET : "created_by (NULL = recovery command)"
  ACCOUNTS_USER ||--o{ ACCOUNTS_USERSESSION : "sessions (max 1 active)"
  ACCOUNTS_USER ||--o{ ACCOUNTS_MFADEVICE : "TOTP devices (max 1 active)"
  ACCOUNTS_USER ||--o{ ACCOUNTS_MFARECOVERYCODE : "recovery codes"
  ACCOUNTS_USER |o--o{ AUDIT_AUDITEVENT : "actor"

  ACCOUNTS_USER {
    uuid id PK
    varchar254 email UK "lower-case CHECK"
    varchar128 password "Argon2id or unusable"
    varchar150 full_name
    varchar5 preferred_language "ar|en"
    boolean is_active "default false"
    timestamptz suspended_at "CHECK suspended => inactive"
    smallint failed_login_count "CHECK >= 0"
    timestamptz locked_until
    timestamptz last_login
  }
  AUTH_GROUP {
    int id PK
    varchar150 name UK "super_admin | agent (seeded)"
  }
  ACCOUNTS_INVITATION {
    uuid id PK
    uuid user_id FK
    char64 token_hash UK
    timestamptz created_at
    timestamptz expires_at
    timestamptz accepted_at
    timestamptz revoked_at
    uuid created_by_id FK
    uuid revoked_by_id FK
    varchar20 delivery_channel "manual_link|email"
  }
  ACCOUNTS_PASSWORDRESET {
    uuid id PK
    uuid user_id FK
    char64 token_hash UK
    timestamptz created_at
    timestamptz expires_at
    timestamptz used_at
    timestamptz revoked_at
    uuid created_by_id FK
    varchar20 delivery_channel
  }
  ACCOUNTS_USERSESSION {
    uuid id PK
    uuid user_id FK
    varchar40 session_key UK
    timestamptz created_at
    timestamptz last_seen_at
    timestamptz expires_at "absolute limit"
    boolean mfa_verified
    timestamptz revoked_at
    varchar20 revoked_reason
    inet ip_address
    varchar255 user_agent
  }
  ACCOUNTS_MFADEVICE {
    uuid id PK
    uuid user_id FK
    text secret_encrypted "Fernet"
    timestamptz created_at
    timestamptz confirmed_at
    bigint last_used_counter "replay guard"
    timestamptz revoked_at
  }
  ACCOUNTS_MFARECOVERYCODE {
    uuid id PK
    uuid user_id FK
    char64 code_hash
    timestamptz created_at
    timestamptz used_at
    timestamptz revoked_at
  }
  AUDIT_AUDITEVENT {
    uuid id PK
    uuid actor_id FK
    varchar64 action
    varchar10 outcome
  }
```

## 2. Roles and permissions (T005 option A)
| Group | Permissions | Notes |
|---|---|---|
| `super_admin` | `accounts.manage_users`, `audit.view_auditevent` | MFA mandatory (B014) |
| `agent` | `accounts.access_agent_workspace` | — |

- Seeded by `accounts.0003_seed_roles`, which is additive and idempotent; its reverse is a no-op.
- Code checks permissions, never group names. The exceptions are rules about the role itself: the MFA requirement, the last-Super-Admin guard and the session policy.
- Each user has exactly one role. `is_superuser` and `is_staff` stay False.
- The new tables declare no default add/change/delete permissions (`default_permissions = ()`). The audit table has `view` only.

## 3. Tables

### 3.1 `accounts_user` (extended)
New columns:
- `suspended_at` (timestamptz, null): set when the account is suspended.
- `failed_login_count` (smallint, not null, default 0, CHECK ≥ 0): consecutive failed sign-ins.
- `locked_until` (timestamptz, null): set at 5 consecutive failures, for 15 minutes.

New constraint: `accounts_user_suspended_inactive` CHECK (`suspended_at IS NULL OR is_active = false`).

New model permissions: `manage_users` and `access_agent_workspace`.

Derived account status (selectors):
- `suspended`: `suspended_at` is set.
- `active`: `is_active` is true.
- `invited`: there is an open, unexpired invitation.
- `invitation_expired`: none of the above.

### 3.2 `accounts_invitation`: activation links (B011, B012 option C)
**Columns:** id (uuid7), user_id (FK PROTECT), token_hash (char 64, UNIQUE), created_at, expires_at (created_at + 48 h), accepted_at, revoked_at, created_by_id (FK PROTECT, NULL = bootstrap command), revoked_by_id (FK PROTECT), delivery_channel (`manual_link` by default).

**Constraints:**
- `accounts_invitation_expiry_after_creation`: CHECK `expires_at > created_at`.
- `accounts_invitation_single_terminal_state`: CHECK, accepted and revoked are never both set.
- `accounts_invitation_channel_valid`: CHECK.
- `accounts_invitation_one_open_per_user`: partial UNIQUE (`user_id`) WHERE `accepted_at IS NULL AND revoked_at IS NULL`.

**Lifecycle:**
- `pending` → `accepted`
- `pending` → `revoked` (by the Super Admin, or replaced by a reissue)
- `pending` → `expired` (derived from `expires_at`)

The raw token (256-bit) is shown once, in the URL fragment `/activate#token=…`. It is never stored.

### 3.3 `accounts_passwordreset`: recovery links (B012 option C)
The same shape as the invitation table, with `used_at` instead of `accepted_at` and no `revoked_by`.

- **Expiry:** 24 hours.
- **Who issues it:** the Super Admin (in the app) or the `recover_super_admin` command (`created_by` is NULL).
- **Constraints:** expiry after creation, a single terminal state, a valid delivery channel, and at most one open link per user (partial UNIQUE).
- **Effect of using it:** the user's password is set, the lockout is cleared and every session is revoked.

### 3.4 `accounts_usersession`: up to two active sessions per user (B013, revised 2026-12-31)
**Columns:** id, user_id (FK PROTECT), session_key (varchar 40, UNIQUE; matches `django_session`, no FK), slot (smallint, default 1; added by `accounts.0004_concurrent_sessions`, applied 2026-12-31), created_at, last_seen_at, expires_at (absolute limit), mfa_verified, revoked_at, revoked_reason, ip_address (inet), user_agent.

**Constraints:**
- `accounts_usersession_one_active_per_slot`: partial UNIQUE (`user_id`, `slot`) WHERE `revoked_at IS NULL` (replaces `accounts_usersession_one_active_per_user`, partial UNIQUE (`user_id`), in `accounts.0004`).
- `accounts_usersession_slot_valid`: CHECK `slot` BETWEEN 1 AND 2 (`policy.MAX_ACTIVE_SESSIONS`).
- `accounts_usersession_reason_valid`: CHECK the reason is one of `logout`, `superseded`, `admin`, `deactivated`, `expired`, `password_changed`, `role_changed` or `mfa_reset`.
- `accounts_usersession_revocation_consistent`: CHECK the reason is set exactly when `revoked_at` is set.
- `accounts_usersession_expiry_after_creation`: CHECK.

**Enforcement:** `SessionEnforcementMiddleware` checks every authenticated request:
- the session must be one of the user's registered active sessions;
- the idle limit must not have passed (Super Admin 30 min, Agent 8 h);
- the absolute limit (12 h) must not have passed;
- `mfa_verified` must be set when the role requires MFA.

`last_seen_at` is written at most once a minute.

### 3.5 `accounts_mfadevice`: TOTP (B014)
**Columns:** id, user_id (FK PROTECT), secret_encrypted (Fernet, key `FTEC_MFA_ENCRYPTION_KEY`), created_at, confirmed_at (NULL while setup is in progress), last_used_counter (rejects a reused time step), revoked_at.

**Constraint:** `accounts_mfadevice_one_active_per_user`: partial UNIQUE (`user_id`) WHERE `revoked_at IS NULL`.

Resetting MFA revokes the device (the row is kept). The user sets up MFA again at the next sign-in.

### 3.6 `accounts_mfarecoverycode`
**Columns:** id, user_id (FK PROTECT), code_hash (SHA-256 of the normalised code), created_at, used_at, revoked_at.

**Constraints and indexes:**
- `accounts_mfarecoverycode_unique`: UNIQUE (`user_id`, `code_hash`).
- `mfa_code_usable_idx`: partial index on (`user_id`) WHERE the code is unused and not revoked.

Ten codes are issued at setup, and again when regenerated. Regenerating requires a current TOTP code and revokes the previous set.

## 4. Authentication and MFA lifecycle
```mermaid
stateDiagram-v2
  [*] --> Anonymous
  Anonymous --> Authenticated: password OK, role without MFA (Agent)
  Anonymous --> MfaEnroll: password OK, Super Admin, no device
  Anonymous --> MfaVerify: password OK, Super Admin, device confirmed
  MfaEnroll --> Authenticated: code confirms new device; 10 recovery codes shown once
  MfaVerify --> Authenticated: valid TOTP or unused recovery code
  MfaEnroll --> Anonymous: 5 bad codes or 5 min timeout (counts as a failed sign-in)
  MfaVerify --> Anonymous: 5 bad codes or 5 min timeout (counts as a failed sign-in)
  Authenticated --> Anonymous: logout, idle or absolute timeout, newer sign-in elsewhere, suspension, role change, MFA reset, password change on another session
```
- The pending MFA step is stored in the anonymous session. No authenticated session exists until the second factor succeeds.
- The session key rotates at each step.

## 5. Transaction boundaries (T020)
| Use case | One transaction contains |
|---|---|
| Sign-in (password step) | lock user → check lock and password → record failure or start the MFA step or start the session → audit. Failures are committed, then raised. |
| Start session | revoke the other active sessions (delete their `django_session` rows) → log in → insert `UserSession` → reset the failure counter → audit |
| Create employee | insert user (inactive, unusable password) → set role → audit → revoke the open invitation → insert invitation → audit |
| Accept invitation | lock invitation (by hash) → lock user → validate password → activate → `accepted_at` → audit |
| Change role | lock user → last-Super-Admin check (locks active Super Admins) → set group → revoke sessions → audit |
| Suspend | lock user → last-Super-Admin check → deactivate and set `suspended_at` → revoke sessions, invitations and reset links → audit |
| Reset MFA | lock user → revoke device and codes → revoke sessions → audit |

## 6. Break-glass (T019)
- **`bootstrap_super_admin --email --full-name`:** creates the first Super Admin, inactive, and prints a single-use activation link. It refuses when an active Super Admin exists.
- **`recover_super_admin --email --confirm`:** revokes MFA and sessions, clears the lockout, reactivates the account and prints a recovery link.

Both commands are audited as system actions.

## 7. Verification evidence (read-only, 2026-12-12)
- **Target:** `verify_database_target` returned "match expected", database `neondb`, PostgreSQL 18.7.
- **Plan:** `audit.0001_initial`, `accounts.0002_phase2_identity`, `accounts.0003_seed_roles`. In the reviewed SQL, the only `DROP` is `ALTER COLUMN failed_login_count DROP DEFAULT`, Django's standard step after adding a column with a default. No data was dropped.
- **Applied:** 3 × OK with `FTEC_DATABASE_ACCESS=migration`. `migrate --check` exit 0; `makemigrations --check` reports "No changes detected".
- **Post-state:**
  - 15 tables; `django_migrations` 19 rows.
  - Groups: `agent` → access_agent_workspace; `super_admin` → manage_users, view_auditevent.
  - `auth_permission` 23 rows.
  - All new tables contain 0 rows; `accounts_user` 0 rows.
- **Constraints and indexes:** every constraint and partial unique index named above is present (`.local/neon/verify_phase2.py`).
