# B028 — WhatsApp channel scope and provider

| Field | Value |
|---|---|
| **ID** | B028 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Open** |
| **Priority** | P4 |
| **Approval basis** | Not approved |

## 1. Business context
The vision includes WhatsApp integration. The official route is the WhatsApp Business Platform (Cloud API) or an approved Business Solution Provider.

## 2. Problem statement
Scope (notifications only, or two-way chat) and provider are undecided.

## 3. Business objective
Reach customers on their preferred channel, compliantly.

## 4. Open question requiring a decision
Should WhatsApp be used only for outbound notifications, or for two-way agent conversations? Is there an existing WhatsApp Business account?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Outbound template notifications first (order/follow-up), two-way later | Lower effort | Limited |
| B. Two-way agent chat from the start | Full omnichannel | Large scope |

## 6. Agent recommendation
Option A, in a later phase.

## 7. Reasoning
Follows B008 phasing.

## 8. Final owner-approved decision
_Pending owner decision._

## 9. Acceptance criteria
- [ ] Only official WhatsApp Business Platform APIs are used.

## 10. Dependencies and related BRDs
- **Depends on:** [B017](./B017-infrastructure-budget-and-paid-service-approval.md)
- **Related:** [B029](./B029-automated-follow-ups-and-workflow-engine-n8n.md)

## 11. Related technical decisions
[T002](../TDR/T002-modular-monolith-architecture.md)

## 12. Impact on existing requirements
Integration boundary.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |

## 14. Implementation and verification status
Not started.
