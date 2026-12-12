# B015 — Audit log scope, retention and access

| Field | Value |
|---|---|
| **ID** | B015 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Implemented** |
| **Priority** | P2 |
| **Approval basis** | Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”: “Append-only security and business audit records through the application.” |

## 1. Business context
Audit logging is part of the vision (B001) and the security principles.

## 2. Problem statement
The events to log, who may read them, and how long to keep them are undecided.

## 3. Business objective
Provide accountability for security- and business-relevant actions.

## 4. Open question requiring a decision
Which events are audited, who can view audit logs, and for how long are they kept?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Security events (login/logout/failure/lockout, password and role changes, user activation/deactivation, session revocation) plus business events (call actions, recording playback/download, exports). Append-only. Super Admin read-only view. Retained 2 years | Comprehensive; supports QA and investigations | Storage growth (small at this scale) |
| B. Security events only | Minimal | Weak accountability for recordings and exports |

## 6. Agent recommendation
Option A, with the retention period confirmed under B025.

## 7. Reasoning
Recording playback and exports involve personal data, so access to them must be traceable.

## 8. Final owner-approved decision
**Approved 2026-12-12** (source: Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”). Option **A**: security events and sensitive business events are audited, append-only through the application, readable by the Super Admin. Retention (proposed 2 years) remains subject to B025.

## 9. Acceptance criteria
- [ ] Audit records cannot be edited or deleted through the application.
- [ ] Each record stores actor, action, target, timestamp, IP and outcome.

## 10. Dependencies and related BRDs
- **Depends on:** [B002](./B002-initial-roles-super-admin-and-agent-supervisor-as-a-future-r.md)
- **Related:** [B025](./B025-data-retention-and-deletion-periods.md)

## 11. Related technical decisions
[T014](../TDR/T014-security-baseline.md), [T006](../TDR/T006-database-architecture-postgresql.md)

## 12. Impact on existing requirements
Adds an AuditEvent entity (Phase 2).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-12 | Approved (option A) and Implemented | Previous: Open. Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”. |

## 14. Implementation and verification status
Not started.

**Implemented 2026-12-12 (Phase 2).** `audit_auditevent` written in the same transaction as each change; ORM update/delete refused; Super Admin audit log page and per-user activity. Database-level append-only (INSERT/SELECT grants) requires least-privilege roles, a production go-live requirement.

