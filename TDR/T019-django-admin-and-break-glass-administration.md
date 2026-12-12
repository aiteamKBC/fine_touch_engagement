# T019 — Django admin and break-glass administration

| Field | Value |
|---|---|
| **ID** | T019 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Implemented** |
| **Approved by owner** | Yes — 2026-12-12 (Final Owner Authorization: Execute Phase 2) |

## 1. Technical context
B011 (approved 2026-12-12) requires that routine account management needs **no** Django Administration, direct DB access or developer intervention, and that the initial Super Admin is bootstrapped securely. Stage B therefore did **not** install `django.contrib.admin`.

## 2. Problem being addressed
Decide whether any Django admin should exist (for example as a break-glass tool), and how the first Super Admin and emergency recovery work.

## 3. Architectural constraints
Server-side authorization (T005), audit of privileged actions (B015), no default passwords (B011), remote-access policy (B014).

## 4. Available alternatives
- **A. No Django admin at all.** Bootstrap and recovery via audited management commands run on the server (`bootstrap_super_admin`: interactive, refuses if an active Super Admin exists; `recover_super_admin`: issues a new invitation link). Everything routine happens in the app's Admin Dashboard.
- **B. Django admin enabled for `is_superuser` only, at a non-default path, restricted to office/VPN (B014), with MFA.** Convenient for data fixes, but a second admin UI that bypasses service-layer rules and audit unless carefully wrapped.
- **C. Django admin read-only** for diagnostics. Less risk than B; still a second surface.

## 5. Recommended solution
**Option A.** Keep `django.contrib.admin` out. Provide the two audited management commands in Phase 2.

#### Revision 2026-12-12 — cloud-first infrastructure ([B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md))
| Item | Detail |
|---|---|
| Previous decision | Management commands run where the developer runs Django (local). |
| New decision | Proposed: break-glass management commands run **on the cloud server** (or a controlled admin shell with the environment's credentials), never from a workstation against production. Against development, `FTEC_DATABASE_ACCESS` selects pooled (app) vs direct (migration) access. |
| Date | 2026-12-12 |
| Reason | Owner message of 2026-12-12, “Cloud-First Infrastructure, Neon Integration, Database Engineering & Architecture Review”: cloud-first replaces local-first; developer machines are for editing, documentation, Git and review only. |
| Affected components | Future `accounts` management commands. |
| Related BRDs / TDRs | [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md); T016. |
| Migration / implementation implications | Depends on the server and remote-access policy (B014, Batch 2 decisions 6 and 14). |
| Approval status | Proposed (TDR still awaiting owner approval). |

## 6. Reasoning and trade-offs
It keeps one authoritative path through services, audit and permissions, and matches B011's intent. The cost: data fixes need a developer migration or command (rare at this scale).

## 7. Approved technical decision
**Accepted 2026-12-12** (source: Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”). Option A: no Django admin; audited `bootstrap_super_admin` and `recover_super_admin` management commands, run on the server or in a controlled shell.

## 8. Security implications
Smaller attack surface. Every privileged action goes through audited services.

## 9. Performance implications
None.

## 10. Maintainability and scalability implications
Fewer surfaces to secure and translate. Commands are testable.

## 11. Related BRDs
[B011](../BRDs/B011-user-account-provisioning-and-onboarding.md), [B014](../BRDs/B014-remote-access-restrictions.md), [B015](../BRDs/B015-audit-log-scope-retention-and-access.md), [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md)

## 12. Related TDRs
[T004](./T004-authentication-session-cookies-email-login-argon2.md), [T005](./T005-authorization-and-roles.md), [T014](./T014-security-baseline.md)

## 13. Impacted components
`accounts` module (management commands), settings (`INSTALLED_APPS`).

## 14. Risks and limitations
Emergency access depends on server shell access. This must be documented in the operations runbook once production hosting is decided (B016).

## 15. Implementation and verification considerations
Stage B already verifies that `/admin/` returns 404 (`test_no_self_registration_or_admin_routes`). The commands will be implemented in Phase 2 with tests.

**Implemented 2026-12-12 (Phase 2).** Commands in apps/accounts/management/commands/; every step audited as a system action; no password or MFA secret is ever typed or generated for the person.

**Updated 2026-12-12 (final review).** `recover_super_admin` is now the **only** recovery path for Super Admin accounts, including former Super Admins (identified by role, MFA-device history or audit history); the application refuses these recoveries. `createsuperuser` is disabled, so a native superuser cannot be created as a shortcut. The bootstrap and recovery commands take the privileged-change advisory lock.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created at the Stage B review checkpoint | Proposed |
| 2026-12-12 | Cloud-first note: administrative commands run on the server (B034). | Proposed |
| 2026-12-12 | Approved by owner; implemented | Implemented |
| 2026-12-12 | Break-glass is the sole Super Admin recovery path; native superusers disabled (Owner message of 2026-12-12, “Phase 2 Final Fixes, Local Startup & Super Admin Bootstrap”) | Implemented |

