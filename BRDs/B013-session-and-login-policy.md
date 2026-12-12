# B013 — Session and login policy

| Field | Value |
|---|---|
| **ID** | B013 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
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
**Approved 2026-12-12** (source: Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”). Option **A**: Super Admin idle timeout 30 min; Agent idle timeout 8 h (an 8-hour shift; “never cut during a call” applies once telephony exists); absolute limit 12 h for all; **one active session per user** (the newest sign-in wins); lockout after **5** consecutive failures for **15 minutes**; Super Admin can sign a user out everywhere and unlock an account.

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

## 14. Implementation and verification status
Not started.

**Implemented 2026-12-12 (Phase 2).** `accounts_usersession` + `SessionEnforcementMiddleware` (apps/accounts/policy.py holds the values); DB-backed lockout counter on `accounts_user`; per-IP throttle 10/min on sign-in endpoints (in-process cache until server Redis exists). Database-backed tests are written (tag `cloud`) but **not run**: the owner decided on 2026-12-12 not to create an isolated test database, and tests never run against the primary Neon database.

