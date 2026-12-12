# B011 — User account provisioning and onboarding

| Field | Value |
|---|---|
| **ID** | B011 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Implemented** |
| **Priority** | P1 |
| **Approval basis** | Owner approval: 'Batch 1 Approval & Stage B Authorization' (2026-12-12) |

## 1. Business context
The brief forbids shared default passwords. The way users receive their first credentials is undecided.

## 2. Problem statement
The custom user model and the auth flow depend on how accounts are created and activated.

## 3. Business objective
Create accounts securely, with no shared or default passwords.

## 4. Open question requiring a decision
How are the first Super Admin and later users created and activated?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. First Super Admin is created by a local management command (interactive, strong password required). Later users are created by a Super Admin and activate through a single-use, time-limited invitation link (e.g. 48 h) where they set their own password | No passwords are ever known by anyone except the user; auditable | Needs email (B012), or the admin shares the link out-of-band |
| B. Super Admin sets a temporary password; the user must change it at first login | No email dependency | The admin knows the temporary password; weaker |
| C. Single sign-on (Microsoft 365/Google Workspace) | No passwords to manage | Depends on Fine Touch having such a directory; more integration |

## 6. Agent recommendation
Option A. If email is unavailable at first, the Super Admin can copy the single-use activation link and send it through a trusted channel.

## 7. Reasoning
Meets the no-default-password rule and keeps passwords private to each user. Works with or without email.

## 8. Final owner-approved decision
**Approved 2026-12-12** (owner's final decision, a refinement of recommended Option A):
1. Employees **cannot register themselves** publicly.
2. The Super Admin creates employee accounts from the **application's own Admin Dashboard**.
3. A future **User Management page** lets the Super Admin create accounts and assign authorised roles.
4. Activation uses a **secure invitation link**. The employee sets their own password through it.
5. Invitation links are **unique, time-limited and single-use**.
6. **No shared or default** employee passwords.
7. The **initial Super Admin** account is bootstrapped securely.
8. Routine account management must **not** require Django Administration, direct database access or developer intervention.
**Deferred to [B012](./B012-password-reset-and-outbound-email-channel.md):** the detailed invitation *delivery* mechanism (email vs. other channel).
**Not in Stage B:** the invitation workflow and the User Management dashboard (Phase 2).

## 9. Acceptance criteria
- [ ] No public self-registration endpoint exists.
- [ ] Super Admin can create users and assign roles from the app UI (Phase 2).
- [ ] Invitation tokens are unique, stored hashed, time-limited and single-use (Phase 2).
- [ ] No default or shared password exists in code, fixtures, seeds or docs.
- [ ] The initial Super Admin bootstrap is interactive/secure and documented (Phase 2 design, T004).
- [ ] Routine account management needs no Django admin, DB access or developer action.
- [ ] New accounts are inactive until activated (`is_active=False` default — foundation).

## 10. Dependencies and related BRDs
- **Depends on:** [B002](./B002-initial-roles-super-admin-and-agent-supervisor-as-a-future-r.md)
- **Related:** [B012](./B012-password-reset-and-outbound-email-channel.md), [B013](./B013-session-and-login-policy.md)

## 11. Related technical decisions
[T004](../TDR/T004-authentication-session-cookies-email-login-argon2.md), [T005](../TDR/T005-authorization-and-roles.md)

## 12. Impact on existing requirements
Requires an Invitation entity, a User Management UI and a bootstrap procedure in Phase 2. Makes the Django admin optional, not required (see next decision batch). Affects B012 (delivery), T004, T005.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-12 | Approved | Owner final decision (refined Option A: in-app Admin Dashboard creation, invitation activation, no Django-admin dependency). Delivery mechanism deferred to B012. |
| 2026-12-12 | Implemented | Phase 2 delivered (Final Owner Authorization: Execute Phase 2). |

## 14. Implementation and verification status
Approved. Foundation prepared (2026-12-12): `is_active=False` default, unusable password when none set, no self-registration route, Django admin not installed (tests). Workflow and UI: Phase 2.

**Implemented 2026-12-12 (Phase 2).** Super Admin creates accounts in the application (User Management), assigns roles, generates/reissues/revokes single-use activation links (48 h); the employee sets their own password. First Super Admin via `bootstrap_super_admin`. Database-backed tests are written (tag `cloud`) but **not run**: the owner decided on 2026-12-12 not to create an isolated test database, and tests never run against the primary Neon database.

