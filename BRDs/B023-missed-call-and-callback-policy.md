# B023 — Missed-call and callback policy

| Field | Value |
|---|---|
| **ID** | B023 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Open** |
| **Priority** | P3 |
| **Approval basis** | Not approved |

## 1. Business context
Missed-call management is in the vision.

## 2. Problem statement
Ownership and the target callback time for missed calls are undecided.

## 3. Business objective
No customer call goes unanswered without follow-up.

## 4. Open question requiring a decision
How are missed calls assigned, and within what target time must they be returned?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Missed calls go to a shared callback list, auto-assigned round-robin, target callback within 2 business hours, escalate to Super Admin if overdue | Accountable | Needs SLA tracking |
| B. Shared list, no assignment | Simple | Calls fall through the cracks |

## 6. Agent recommendation
Option A.

## 7. Reasoning
Missed sales calls are lost revenue.

## 8. Final owner-approved decision
_Pending owner decision._

## 9. Acceptance criteria
- [ ] Every missed call has a status and owner.

## 10. Dependencies and related BRDs
- **Depends on:** [B020](./B020-inbound-routing-queues-and-ivr-design.md)
- **Related:** [B029](./B029-automated-follow-ups-and-workflow-engine-n8n.md)

## 11. Related technical decisions
[T010](../TDR/T010-background-processing-celery.md)

## 12. Impact on existing requirements
T010.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |

## 14. Implementation and verification status
Not started.
