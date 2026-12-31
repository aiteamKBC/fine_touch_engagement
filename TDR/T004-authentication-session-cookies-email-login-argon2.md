# T004 — Authentication: session cookies, email login, Argon2

| Field | Value |
|---|---|
| **ID** | T004 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Implemented** |
| **Approved by owner** | Yes — 2026-12-12 |

## 1. Technical context
The brief (§10) proposes Django's built-in auth with a custom user model, email login, Argon2, DB-backed sessions, secure cookies, CSRF, lockout, and audit.

## 2. Problem being addressed
Define authentication so that the custom user model exists **before the first migration** (Django requirement).

## 3. Architectural constraints
Cookie-based sessions (no JWT in localStorage). The frontend route guard is not a security boundary.

## 4. Available alternatives
- JWT access/refresh tokens: harder to revoke; XSS exposure if stored in JS.
- **Django sessions (DB backend) with HttpOnly cookies** on the same origin (T018).

## 5. Recommended solution
- `accounts.User(AbstractBaseUser, PermissionsMixin)`: `id` (UUIDv7), `email` (unique, case-insensitive), `full_name`, `preferred_language` (per B009), `is_active`, `is_staff`, `date_joined`, `last_login`. `USERNAME_FIELD='email'`. Created in the foundation stage with **no auth endpoints yet**.
- `PASSWORD_HASHERS` with Argon2 first. Django password validators, min length 12.
- `SESSION_ENGINE=db`; cookies `Secure` (prod), `HttpOnly`, `SameSite=Lax`; session key rotated on login.
- CSRF: Django CSRF middleware. The SPA reads the `csrftoken` cookie and sends `X-CSRFToken`.
- Lockout: `django-axes` (**new dependency; approval needed**) or a small custom implementation. DRF throttling on the login endpoint.
- Login, logout, reset and activation flows are implemented in Phase 2 after B011–B013 are decided.

## 6. Reasoning and trade-offs
Sessions can be revoked on the server and fit a same-origin SPA. Using Django's built-in mechanisms is safer than custom auth code.

## 7. Approved technical decision
**Accepted 2026-12-12, for the following scope:** one unified custom user model; email-based authentication; UUIDv7 identifiers; `preferred_language`; Argon2 password hashing; database-backed sessions; HttpOnly cookies + CSRF as proposed; custom user model created before the initial auth migrations.
**Still proposed (not approved):** login/logout/activation/reset endpoints and flows (Phase 2), lockout tooling (`django-axes` deferred), session-policy values (B013), Super Admin bootstrap procedure details (B011 approved the requirement; design in Phase 2).

## 8. Security implications
Argon2id hashing. HttpOnly cookies reduce XSS token theft. Server-side revocation. Lockout plus throttling against brute force.

## 9. Performance implications
One DB session lookup per request. Negligible at this scale; a cached_db backend is possible later.

## 10. Maintainability and scalability implications
Standard Django; well understood.

## 11. Related BRDs
[B002](../BRDs/B002-initial-roles-super-admin-and-agent-supervisor-as-a-future-r.md), [B011](../BRDs/B011-user-account-provisioning-and-onboarding.md), [B012](../BRDs/B012-password-reset-and-outbound-email-channel.md), [B013](../BRDs/B013-session-and-login-policy.md)

## 12. Related TDRs
[T005](./T005-authorization-and-roles.md), [T014](./T014-security-baseline.md), [T018](./T018-same-origin-frontend-backend-topology.md)

## 13. Impacted components
accounts module, settings, frontend http client.

## 14. Risks and limitations
If the user model is created after migrations, migration surgery is painful. Mitigation: create it in Stage B first.

## 15. Implementation and verification considerations
**Stage B (2026-12-12):** Accepted scope implemented: custom user model before auth migrations (`accounts.0001_initial`), email login (case-insensitive), UUIDv7, `preferred_language`, Argon2id, DB sessions, HttpOnly/SameSite cookies with project-prefixed names, CSRF. Auth flows remain Phase 2.

**Implemented 2026-12-12 (Phase 2).** Sign-in, sign-out, session state, MFA step, invitation activation, password recovery and change, single-session enforcement (revised 2026-12-31 by B013 to up to two concurrent sessions per user, same mechanism: database sessions and `accounts_usersession`, no tokens), lockout and throttling. Lockout is a small custom implementation (no `django-axes`).

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Owner approval (Batch 1). User-model, hashing and session-storage scope approved. Auth flows remain proposed. | Accepted |
| 2026-12-12 | Foundation implementation recorded | Accepted |
| 2026-12-12 | Phase 2 authentication implemented (Final Owner Authorization: Execute Phase 2) | Implemented |
| 2026-12-31 | B013 revised: up to two concurrent sessions per user (web and mobile) on the same session mechanism; no token authentication. Owner prompt “Allow Concurrent Web and Mobile Sessions”. Previous: single-session enforcement. | Accepted (unchanged) |

