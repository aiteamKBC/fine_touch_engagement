# B020 — Inbound routing, queues and IVR design

| Field | Value |
|---|---|
| **ID** | B020 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Open** |
| **Priority** | P3 |
| **Approval basis** | Not approved |

## 1. Business context
The vision includes queues, IVR, routing and distribution.

## 2. Problem statement
The IVR menu, languages, distribution strategy and after-hours behaviour are undecided.

## 3. Business objective
Callers reach the right agent quickly.

## 4. Open question requiring a decision
What IVR menu (if any), distribution strategy and after-hours handling?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Simple bilingual greeting, a single sales queue, longest-idle-agent distribution, voicemail/missed-call capture after hours | Simple; fits 3 agents | Less segmentation |
| B. Multi-level IVR (sales / orders / complaints), skills-based routing | Segmentation | Overkill for 3 agents now |

## 6. Agent recommendation
Option A first, designed so B can be added later.

## 7. Reasoning
Fits the current team size.

## 8. Final owner-approved decision
_Pending owner decision (needed before the telephony phase)._

## 9. Acceptance criteria
- [ ] Routing rules are configurable by Super Admin.

## 10. Dependencies and related BRDs
- **Depends on:** [B018](./B018-telephony-carrier-and-connectivity-model-orange.md), [B010](./B010-business-time-zone-working-hours-and-holiday-calendar.md)
- **Related:** [B022](./B022-agent-presence-states-and-after-call-work.md), [B023](./B023-missed-call-and-callback-policy.md)

## 11. Related technical decisions
[T011](../TDR/T011-telephony-integration-boundary-provider-neutral.md)

## 12. Impact on existing requirements
T011.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |

## 14. Implementation and verification status
Not started.
