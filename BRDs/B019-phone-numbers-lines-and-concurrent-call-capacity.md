# B019 — Phone numbers, lines and concurrent-call capacity

| Field | Value |
|---|---|
| **ID** | B019 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-14 |
| **Status** | **Blocked** (carrier and lines, B018) · interim capacity defaults set by the owner 2026-12-14 |
| **Priority** | P3 |
| **Approval basis** | Not approved |

## 1. Business context
Concurrent calls are part of the vision. Capacity depends on carrier channels.

## 2. Problem statement
Number of DIDs and simultaneous channels is unknown.

## 3. Business objective
Provide enough capacity for peak load without paying for unused channels.

## 4. Open question requiring a decision
How many published numbers, and how many simultaneous inbound and outbound calls are needed?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Start with 1 main number and channels = agents + 2 (queue/IVR overflow) | Right-sized for 3 agents | Must scale with team |
| B. Larger channel pool | Headroom | Cost |

## 6. Agent recommendation
Option A, re-evaluated as the team grows.

## 7. Reasoning
Matches B003 scale.

## 8. Final owner-approved decision
_Blocked on B018._

## 9. Acceptance criteria
- [ ] Capacity documented and load-tested.

## 10. Dependencies and related BRDs
- **Depends on:** [B018](./B018-telephony-carrier-and-connectivity-model-orange.md)
- **Related:** [B003](./B003-initial-scale-three-agents-and-one-super-admin-with-future-s.md)

## 11. Related technical decisions
[T011](../TDR/T011-telephony-integration-boundary-provider-neutral.md)

## 12. Impact on existing requirements
T011.

## Interim operational defaults (owner, 2026-12-14)
Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §9, set these defaults until this BRD is decided. They are configuration (`FTEC_CC_*`, Engineering/ENVIRONMENTS.md), not a final decision on numbers, lines and capacity. Implementation: [T025](../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md).

- Initial team: 3 agents and 1 Super Admin (B003).
- One active call per agent, enforced by the database.
- Simultaneous calls: 3 by default (`FTEC_CC_MAX_CONCURRENT_CALLS`); waiting callers: up to 20 (`FTEC_CC_QUEUE_MAX_LENGTH`). A call above capacity is recorded as missed and gets a callback.
- Numbers, trunks and the provider's real channel capacity remain undecided (B018); the setting must be aligned with the provider contract.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-14 | Interim capacity defaults recorded (3 agents and 1 Super Admin; 1 active call per agent; 3 simultaneous calls, configurable) | Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §9. The BRD stays Blocked on B018. |

## 14. Implementation and verification status
Blocked.
