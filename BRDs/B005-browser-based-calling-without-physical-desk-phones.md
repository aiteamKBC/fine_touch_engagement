# B005 — Browser-based calling without physical desk phones

| Field | Value |
|---|---|
| **ID** | B005 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Approved** |
| **Priority** | P1 |
| **Approval basis** | Owner-provided Phase 1 brief (2026-12-12) |

## 1. Business context
The brief requires agents to make and receive calls in the browser, with no desk phones.

## 2. Problem statement
Browser calling needs WebRTC media infrastructure and an authorised carrier interconnect, and neither has been chosen yet.

## 3. Business objective
Agents handle calls entirely from the web application.

## 4. Open question requiring a decision
None about the requirement. How it is built is blocked on B018 and T011.

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| Browser softphone (chosen) | No hardware; supports remote work | Requires WebRTC/media design and carrier support |

## 6. Agent recommendation
Approve as recorded.

## 7. Reasoning
Explicit owner requirement.

## 8. Final owner-approved decision
Agents make and receive calls in the browser. **No physical desk phones.** Source: Owner-provided Phase 1 brief (2026-12-12).

## 9. Acceptance criteria
- [ ] An agent can place and receive a call using only a supported browser and headset (validated in the telephony phase).

## 10. Dependencies and related BRDs
- **Depends on:** [B018](./B018-telephony-carrier-and-connectivity-model-orange.md)
- **Related:** [B019](./B019-phone-numbers-lines-and-concurrent-call-capacity.md), [B020](./B020-inbound-routing-queues-and-ivr-design.md), [B021](./B021-outbound-dialing-modes-and-compliance.md)

## 11. Related technical decisions
[T011](../TDR/T011-telephony-integration-boundary-provider-neutral.md)

## 12. Impact on existing requirements
Drives the telephony boundary (T011) and the media-infrastructure decision.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Recorded as Approved: unambiguous owner requirement (Owner-provided Phase 1 brief (2026-12-12)). |

## 14. Implementation and verification status
Documented. Implementation blocked on B018.
