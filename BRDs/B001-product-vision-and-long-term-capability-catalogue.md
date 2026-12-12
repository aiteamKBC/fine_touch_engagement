# B001 — Product vision and long-term capability catalogue

| Field | Value |
|---|---|
| **ID** | B001 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Approved** |
| **Priority** | P1 |
| **Approval basis** | Owner-provided Phase 1 brief (2026-12-12) |

## 1. Business context
Fine Touch is an Egyptian company that sells office furniture and wood products. It needs its own Engagement Center for customer calls and, later, other channels. The owner supplied a long-term capability list in the Phase 1 brief.

## 2. Problem statement
Without a recorded catalogue, later phases can drift, and individual features can be built without being traced back to the product vision.

## 3. Business objective
Record the owner's long-term capability catalogue as the product vision. Do not authorise building any of it in Phase 1.

## 4. Open question requiring a decision
None. This BRD records an owner-provided requirement. Phasing of the catalogue is decided separately in B008.

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| Record the catalogue verbatim as vision (chosen) | Traceable; nothing lost | Large scope; needs phasing (B008) |

## 6. Agent recommendation
Record the catalogue as the approved vision. Each capability is delivered only after its own BRD/TDR is approved.

## 7. Reasoning
The owner provided the list explicitly and stated that it does not authorise Phase 1 implementation.

## 8. Final owner-approved decision
Approved vision (source: Owner-provided Phase 1 brief (2026-12-12)). Long-term capabilities:
secure login/logout; Super Admin and Agent accounts; future Supervisor role; role-based access control; user management; Admin and Agent dashboards; inbound and outbound calls; browser-based calling without desk phones; click-to-call; automatic dialing; concurrent calls; call queues and IVR; call routing and distribution; agent availability and presence; mute/hold/transfer/hang-up; missed-call management; office and remote working; real-time agent monitoring; call recording and playback; call history and metadata; Arabic (incl. Egyptian Arabic) and English transcription; speaker identification; AI call summaries; AI quality assurance; sentiment analysis; intent and action-item extraction; customer profiles and interaction history; CRM and order integration; WhatsApp integration; automated follow-ups; notifications; sales and operational analytics; reporting and Excel exports; audit logging; security and data privacy; future scalability.
**This catalogue is a vision, not an implementation authorisation.**

## 9. Acceptance criteria
- [ ] Every future feature BRD references B001.
- [ ] No catalogue item is implemented without its own approved BRD and governing TDR.

## 10. Dependencies and related BRDs
- **Depends on:** None
- **Related:** [B008](./B008-delivery-phasing-and-phase-2-mvp-scope.md)

## 11. Related technical decisions
[T001](../TDR/T001-technology-stack-and-pinned-versions.md), [T002](../TDR/T002-modular-monolith-architecture.md)

## 12. Impact on existing requirements
Baseline for all other BRDs.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Recorded as Approved: unambiguous owner requirement (Owner-provided Phase 1 brief (2026-12-12)). |

## 14. Implementation and verification status
Documented. Nothing implemented (by design).
