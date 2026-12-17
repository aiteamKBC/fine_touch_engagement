# B023 — Missed-call and callback policy

| Field | Value |
|---|---|
| **ID** | B023 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-14 |
| **Status** | **Open** · interim missed-call history and automatic callbacks set by the owner 2026-12-14 |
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

## Interim operational defaults (owner, 2026-12-14)
Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §9, set these defaults until this BRD is decided. They are configuration (`FTEC_CC_*`, Engineering/ENVIRONMENTS.md), not a final decision on missed calls and callbacks. Implementation: [T025](../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md).

- Every missed inbound call stays in the call history (abandoned, queue timeout, all lines busy).
- A missed call with a caller number creates an open callback (`FTEC_CC_CALLBACK_AUTO_CREATE`); there is at most one open callback per number, and repeat misses increase its count.
- An agent takes a callback (reserved for `FTEC_CC_CALLBACK_RESERVATION_SECONDS`, default 300 s), calls back with preview dialling, and closes it as resolved or not needed; an unsuccessful attempt reopens it.
- Service-level targets and callback deadlines remain open.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-14 | Interim callback defaults recorded: missed calls kept in history; automatic callback per number; preview callback with reservation | Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §9. |

## 14. Implementation and verification status
Not started.
