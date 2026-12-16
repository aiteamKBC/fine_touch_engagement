# B020 — Inbound routing, queues and IVR design

| Field | Value |
|---|---|
| **ID** | B020 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-14 |
| **Status** | **Open** (IVR and multiple queues undecided) · interim single FIFO queue with longest-idle routing set by the owner 2026-12-14 |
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

## Interim operational defaults (owner, 2026-12-14)
Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §9, set these defaults until this BRD is decided. They are configuration (`FTEC_CC_*`, Engineering/ENVIRONMENTS.md), not a final decision on routing, queues and IVR. Implementation: [T025](../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md).

- One queue, first in, first out.
- Each call is offered to the eligible Available agent who has been idle longest.
- An unanswered or declined offer returns the call to the queue for the next agent (`FTEC_CC_OFFER_TIMEOUT_SECONDS`, default 30 s).
- A caller waiting longer than `FTEC_CC_QUEUE_MAX_WAIT_SECONDS` (default 300 s) is recorded as missed and gets a callback.
- No IVR, skills or multiple queues: those remain open.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-14 | Interim routing defaults recorded (one FIFO queue, longest-idle agent, offer timeout, queue timeout) | Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §9. |

## 14. Implementation and verification status
Not started.
