# B013 — Session and login policy

| Field | Value |
|---|---|
| **ID** | B013 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-31 |
| **Status** | **Implemented** |
| **Priority** | P2 |
| **Approval basis** | Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”: “One active authenticated session per user. Approved session expiration and login-lockout policies.” |

## 1. Business context
Sessions are cookie-based and stored in the database (T004 proposal). Timeouts and lockout thresholds are business policy.

## 2. Problem statement
A timeout that is too short interrupts agents mid-shift. One that is too long increases the risk from an unattended device.

## 3. Business objective
Balance security and agent productivity.

## 4. Open question requiring a decision
Which idle timeout, absolute lifetime, concurrent-session rule and lockout thresholds apply?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Idle timeout 30 min (Super Admin) / 8 h shift-bounded (Agent, extended while on a call), absolute lifetime 12 h, one active session per user (new login revokes the old), lockout after 5 failed attempts for 15 min | Shift-friendly; limits credential sharing | Agents re-login daily |
| B. Uniform 2 h idle timeout, multiple sessions allowed | Simple | Allows credential sharing; weaker |

## 6. Agent recommendation
Option A.

## 7. Reasoning
One session per user discourages account sharing, which matters for call attribution and QA. A call in progress must never be cut off by a timeout.

## 8. Final owner-approved decision
**Approved 2026-12-12** (source: Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”). Option **A**: Super Admin idle timeout 30 min; Agent idle timeout 8 h (an 8-hour shift; “never cut during a call” applies once telephony exists); absolute limit 12 h for all; ~~one active session per user (the newest sign-in wins)~~ (revised 2026-12-31, below); lockout after **5** consecutive failures for **15 minutes**; Super Admin can sign a user out everywhere and unlock an account.

**Revision approved 2026-12-31** (source: owner prompt “Allow Concurrent Web and Mobile Sessions”, 2026-12-31). The single-session rule is replaced by **up to two concurrent sessions per user**, for every role, so an employee can stay signed in on the web application and the mobile application at the same time:
- signing in on one device never ends the session on the other;
- each session has its own MFA verification, idle limit, absolute limit and activity tracking; signing out ends only that session;
- a third sign-in is **refused** with the clear error `session_limit_reached` (409) and never ends an existing session. A session that has passed its limits, or whose browser or app no longer holds it, frees its place automatically; signing in again on the same browser or app replaces that device's own session;
- account-wide revocation is unchanged: a Super Admin signing a user out everywhere, suspension, a role change, an MFA reset and a password reset end **every** session; changing one's own password keeps the current session and ends the other;
- MFA, permissions, CSRF, throttling, lockout, timeouts and lifetimes are unchanged.

The previous rule (“one active session per user, the newest sign-in wins”) is kept in the revision history below.

## 9. Acceptance criteria
- [ ] Policy values are configurable.
- [ ] Server-side session revocation is available to Super Admin.
- [ ] Lockout events are audited.

## 10. Dependencies and related BRDs
- **Depends on:** [B011](./B011-user-account-provisioning-and-onboarding.md)
- **Related:** [B014](./B014-remote-access-restrictions.md)

## 11. Related technical decisions
[T004](../TDR/T004-authentication-session-cookies-email-login-argon2.md), [T014](../TDR/T014-security-baseline.md)

## 12. Impact on existing requirements
T004, T014.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-12 | Approved (option A) and Implemented | Previous: Open. Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”. |
| 2026-12-31 | Revised: up to two concurrent sessions per user; a third sign-in is refused | Previous: one active session per user, the newest sign-in revoking the older one. Reason: the native mobile application must be usable alongside the web application. Source: owner prompt “Allow Concurrent Web and Mobile Sessions”, 2026-12-31. |

## 14. Implementation and verification status
Not started.

**Implemented 2026-12-12 (Phase 2).** `accounts_usersession` + `SessionEnforcementMiddleware` (apps/accounts/policy.py holds the values); DB-backed lockout counter on `accounts_user`; per-IP throttle 10/min on sign-in endpoints (in-process cache until server Redis exists). Database-backed tests are written (tag `cloud`) but **not run**: the owner decided on 2026-12-12 not to create an isolated test database, and tests never run against the primary Neon database.

**Revision of 2026-12-31: migration applied in production on 2026-12-31; code not yet committed or deployed.** `policy.MAX_ACTIVE_SESSIONS = 2`; each live session holds a numbered slot (`accounts_usersession.slot`), and the partial unique constraint on (user, slot) replaces the one-per-user constraint (migration `accounts.0004_concurrent_sessions`, **applied to the central CRM database on 2026-12-31** (owner prompt approving `accounts.0004_concurrent_sessions`; guarded procedure, after a verified backup): backup `.local/backups/pre-accounts-0004-20261231T100629Z.dump`, SHA-256 `c7e3b544…a2fae8d9f05`, verified against the live database; applied 10:08 UTC; the 46 existing session rows, including the 4 active ones, unchanged and given slot 1; reporting views and dashboard figures identical. Until the code is deployed, production keeps the previous one-session behaviour, which the deployed code still enforces on the new schema). Sign-in checks the limit under the user row lock at the password step and again before the MFA code is accepted. Offline tests pass. **Validated on 2026-12-31 on a disposable isolated PostgreSQL database with synthetic data** (owner-approved one-off exception, removed afterwards): the 11 database journeys of `test_phase2_db.py` and a real multi-threaded race test (6 devices signing in at once, repeated; always exactly two sessions, the others refused with 409) pass; `accounts.0004` was applied under the deployed code (`5345a8a`), keeping existing sessions (slot 1) and the deployed code working on the new schema, and reversed (refused while any user has two live sessions; clean once the second is ended). The authentication regression run shows no new failure against the deployed code (the remaining failures are pre-existing test-harness issues). The validation also found that signing in again on an already signed-in browser or app kept the same session key and failed (also in the deployed code); sign-in now always rotates the session key. Deployment order: apply `accounts.0004` first (the column has a database default, so the deployed code keeps working with it), then deploy the code; the new code without the migration would make a second sign-in fail.

