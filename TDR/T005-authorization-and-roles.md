# T005 — Authorization and roles

| Field | Value |
|---|---|
| **ID** | T005 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Implemented** |
| **Approved by owner** | Yes — 2026-12-12 (Final Owner Authorization: Execute Phase 2) |

## 1. Technical context
Two roles now, Supervisor later (B002, B030).

## 2. Problem being addressed
Represent roles so that adding one needs only data changes, and enforce them on the server.

## 3. Architectural constraints
Server-side enforcement. Frontend role checks are for UX only.

## 4. Available alternatives
- `role` enum column on User: simple, but coarse and hard to extend.
- **Django Groups + permissions**, plus DRF permission classes.
- External policy engine: overkill.

## 5. Recommended solution
Seed groups `super_admin` and `agent` with a data migration. Define custom permissions per module (e.g. `accounts.manage_users`). DRF permission classes check permissions, never group names. Object-level rules (e.g. an agent sees only their own calls) live in services/selectors. Django's `is_superuser` is reserved for break-glass and is not the same as the Super Admin role.

## 6. Reasoning and trade-offs
Permissions-based checks make a future Supervisor role a data change only.

## 7. Approved technical decision
**Accepted 2026-12-12** (source: Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”). Option A: Django Groups `super_admin` and `agent` + custom permissions (`accounts.manage_users`, `accounts.access_agent_workspace`, `audit.view_auditevent`); code checks permissions, not group names; `is_superuser` is not the Super Admin role.

## 8. Security implications
Least privilege. Every endpoint declares its permission class (default deny).

## 9. Performance implications
Permission caching per request.

## 10. Maintainability and scalability implications
Roles and permissions documented in SECURITY.md.

## 11. Related BRDs
[B002](../BRDs/B002-initial-roles-super-admin-and-agent-supervisor-as-a-future-r.md), [B030](../BRDs/B030-supervisor-role-timing-and-permissions.md)

## 12. Related TDRs
[T004](./T004-authentication-session-cookies-email-login-argon2.md), [T008](./T008-api-design-conventions.md)

## 13. Impacted components
accounts, all API views.

## 14. Risks and limitations
Permission sprawl. Mitigation: a matrix in SECURITY.md.

## 15. Implementation and verification considerations
Permission-matrix tests per endpoint (Phase 2).

**Implemented 2026-12-12 (Phase 2).** Seed migration accounts.0003; permission classes in apps/accounts/permissions.py; one role per user; privilege-escalation guards (no self role change, last active Super Admin protected).

**Hardened 2026-12-12 (final review).** Django native superuser/staff accounts have no application role: they cannot sign in, keep a session or pass permission checks, and `create_superuser` is disabled. The application refuses password and MFA recovery for current or former Super Admins (break-glass only, refusal audited). Privileged changes take a PostgreSQL advisory lock first, so concurrent administrators cannot deadlock. Offline regression tests: `apps/accounts/tests/test_review_fixes_offline.py`.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Approved by owner; implemented | Implemented |
| 2026-12-12 | Review fixes S2, superuser exclusion, deadlock ordering (Owner message of 2026-12-12, “Phase 2 Final Fixes, Local Startup & Super Admin Bootstrap”) | Implemented |
| 2026-12-12 | System status restricted to MFA-verified Super Admins (role rule `IsMfaVerifiedSuperAdmin`, no new permission or migration); the public health probe reduced to the overall state (Owner message of 2026-12-12, “Restrict System Status Access”) | Implemented |

