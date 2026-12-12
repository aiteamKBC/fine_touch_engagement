# B018 — Telephony carrier and connectivity model (Orange)

| Field | Value |
|---|---|
| **ID** | B018 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Blocked** |
| **Priority** | P2 |
| **Approval basis** | Not approved |

## 1. Business context
The owner intends to use Orange (Egypt) telecommunications. The integration method (SIP trunk, hosted PBX/cloud contact centre, API) and the regulatory constraints on VoIP/WebRTC in Egypt are not confirmed.

## 2. Problem statement
Browser calling, recording, routing and remote work all depend on this decision.

## 3. Business objective
Choose a lawful, reliable carrier connection that supports browser-based calling.

## 4. Open question requiring a decision
Which Orange business product will be used, and what does it allow?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Orange SIP trunk to a self-hosted PBX/media server (e.g. Asterisk or FreeSWITCH) with WebRTC to browsers | Full control; recording on our side | Operational complexity; NTRA/Orange approval of the setup needed |
| B. Orange hosted PBX / cloud contact centre with an API or WebRTC SDK | Carrier operates the media | Depends on API capabilities; possible vendor lock-in |
| C. Third-party licensed CPaaS with Egyptian numbers | Rich APIs | Availability and legality in Egypt uncertain |

## 6. Agent recommendation
Blocked. Gather from Orange: product name, interconnect type (SIP/API), codecs, number of channels, authentication method, recording support, WebRTC/remote-agent policy, and written regulatory approval for remote agents.

## 7. Reasoning
We must not assume an Orange API or SIP configuration (brief §9). A wrong assumption would cause major rework.

## 8. Final owner-approved decision
_Blocked pending Orange technical and regulatory information._

## 9. Acceptance criteria
- [ ] Written technical specification from Orange on file.
- [ ] Regulatory confirmation for browser/remote calling.

## 10. Dependencies and related BRDs
- **Depends on:** [B016](./B016-hosting-location-data-residency-and-regulatory-compliance.md)
- **Related:** [B004](./B004-office-based-and-remote-working.md), [B005](./B005-browser-based-calling-without-physical-desk-phones.md), [B019](./B019-phone-numbers-lines-and-concurrent-call-capacity.md), [B021](./B021-outbound-dialing-modes-and-compliance.md)

## 11. Related technical decisions
[T011](../TDR/T011-telephony-integration-boundary-provider-neutral.md)

## 12. Impact on existing requirements
Blocks B019–B024 implementation and T011's provider adapter.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |

## 14. Implementation and verification status
Blocked.
