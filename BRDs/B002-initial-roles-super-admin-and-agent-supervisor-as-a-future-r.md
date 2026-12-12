# B002 — Initial roles: Super Admin and Agent; Supervisor as a future role

| Field | Value |
|---|---|
| **ID** | B002 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Approved** |
| **Priority** | P1 |
| **Approval basis** | Owner-provided Phase 1 brief (2026-12-12) |

## 1. Business context
The brief defines two initial application roles and one potential future role.

## 2. Problem statement
The authorization model and custom user model must reflect the agreed roles from the very first migration.

## 3. Business objective
Ship with exactly two roles (Super Admin, Agent), and design the model so a Supervisor role can be added without restructuring.

## 4. Open question requiring a decision
None for the initial roles. The scope and timing of the Supervisor role are open in B030.

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| Two roles now, extensible model (chosen) | Matches brief; simple | Supervisor permissions still undefined (B030) |

## 6. Agent recommendation
Approve as recorded.

## 7. Reasoning
Explicit owner requirement.

## 8. Final owner-approved decision
Initial roles: **Super Admin** and **Agent**. **Supervisor** is a potential future role. Source: Owner-provided Phase 1 brief (2026-12-12).

## 9. Acceptance criteria
- [ ] Exactly two roles exist at first release.
- [ ] Adding a Supervisor role needs no schema rewrite of the user model.
- [ ] All authorization is enforced server-side.

## 10. Dependencies and related BRDs
- **Depends on:** None
- **Related:** [B011](./B011-user-account-provisioning-and-onboarding.md), [B030](./B030-supervisor-role-timing-and-permissions.md)

## 11. Related technical decisions
[T004](../TDR/T004-authentication-session-cookies-email-login-argon2.md), [T005](../TDR/T005-authorization-and-roles.md)

## 12. Impact on existing requirements
Constrains T005 and the custom user model (T004/T006).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Recorded as Approved: unambiguous owner requirement (Owner-provided Phase 1 brief (2026-12-12)). |
| 2026-12-12 | Implemented | Roles seeded as Django Groups (Final Owner Authorization: Execute Phase 2). |

## 14. Implementation and verification status
Documented. Not implemented.

**Implemented 2026-12-12 (Phase 2).** Groups `super_admin` and `agent` seeded (migration accounts.0003); the Supervisor role remains future (B030).

