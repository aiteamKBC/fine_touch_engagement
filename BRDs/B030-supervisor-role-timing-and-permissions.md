# B030 — Supervisor role timing and permissions

| Field | Value |
|---|---|
| **ID** | B030 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Open** |
| **Priority** | P4 |
| **Approval basis** | Not approved |

## 1. Business context
Supervisor is a potential future role (B002).

## 2. Problem statement
Permissions and the timing of the role are undecided.

## 3. Business objective
Prepare for a growing team without over-building now.

## 4. Open question requiring a decision
When is the Supervisor role needed, and what can it do?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Defer until the team grows; expected permissions: live monitoring, recording playback, QA review and agent reports, but no user administration | No premature work | Super Admin covers supervision meanwhile |
| B. Add now | Ready | Unused role |

## 6. Agent recommendation
Option A.

## 7. Reasoning
With 3 agents, the Super Admin can supervise.

## 8. Final owner-approved decision
_Pending owner decision._

## 9. Acceptance criteria
- [ ] Role can be added by permission data, not code restructuring.

## 10. Dependencies and related BRDs
- **Depends on:** [B002](./B002-initial-roles-super-admin-and-agent-supervisor-as-a-future-r.md)
- **Related:** [B015](./B015-audit-log-scope-retention-and-access.md), [B024](./B024-call-recording-coverage-and-consent.md)

## 11. Related technical decisions
[T005](../TDR/T005-authorization-and-roles.md)

## 12. Impact on existing requirements
T005.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |

## 14. Implementation and verification status
Not started.
