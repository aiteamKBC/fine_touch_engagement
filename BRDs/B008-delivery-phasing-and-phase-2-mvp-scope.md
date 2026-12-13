# B008 — Delivery phasing and Phase 2 MVP scope

| Field | Value |
|---|---|
| **ID** | B008 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Approved** |
| **Priority** | P1 |
| **Approval basis** | Owner approval: 'Batch 1 Approval & Stage B Authorization' (2026-12-12) |

## 1. Business context
The B001 catalogue is large. Phase 1 covers governance and the foundation only.

## 2. Problem statement
The scope and order of the phases after the foundation are undecided. That leaves backlog planning, and which decisions are urgent, unclear.

## 3. Business objective
Agree the phase order so decisions are taken just in time and value is delivered early.

## 4. Open question requiring a decision
In what order should capabilities be delivered after the foundation?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Identity first: Phase 2 = full auth lifecycle, user management, audit, bilingual app shell and dashboards skeleton; Phase 3 = telephony pilot; Phase 4 = recording + AI; Phase 5 = CRM/WhatsApp/analytics | Builds a secure base every later feature needs; telephony waits for Orange details anyway | No calls handled until Phase 3 |
| B. Telephony first: a calling pilot directly after the foundation | Early proof of the hardest risk | Blocked on Orange/regulatory answers (B018), and needs auth anyway |
| C. CRM/customer profiles first | Useful without telephony | Less aligned with the core call-centre purpose |

## 6. Agent recommendation
Option A, while running Orange discovery (B018) in parallel so Phase 3 is not delayed.

## 7. Reasoning
Every capability depends on authentication, roles and audit. Telephony cannot start until carrier and regulatory facts are known, so building identity first uses that waiting time productively.

## 8. Final owner-approved decision
**Approved 2026-12-12.** Foundation first (Phase 1 Stage B), then **authentication and access management** (Phase 2), then the **telephony pilot** (Phase 3).
Unresolved Orange integration details must **not** block unrelated local foundation work.
The order *after* the telephony pilot (recording/AI, then CRM/WhatsApp/analytics) is still only a proposal and is **not** part of this approval.

## 9. Acceptance criteria
- [x] Phase order recorded in README.md.
- [ ] Each phase lists the BRDs it delivers (prepared at each phase checkpoint).

## 10. Dependencies and related BRDs
- **Depends on:** [B001](./B001-product-vision-and-long-term-capability-catalogue.md)
- **Related:** [B011](./B011-user-account-provisioning-and-onboarding.md), [B018](./B018-telephony-carrier-and-connectivity-model-orange.md)

## 11. Related technical decisions
[T002](../TDR/T002-modular-monolith-architecture.md)

## 12. Impact on existing requirements
Sets the priority of every open BRD.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-12 | Approved | Owner approved Option A for Phases 1–3 only. Later phases remain proposals. |
| 2026-12-12 | Phase 3A defined by owner | Owner prompt "Phase 3A — Engagement Center Operations & Simulated Telephony": the operations overview, agent workspace, presence, call history and a **simulated** telephony provider, ahead of the Orange-dependent telephony pilot. Phase 3B and real telecom integration are not started. |

## 14. Implementation and verification status
Approved. Phase 1 Stage B (foundation) completed 2026-12-12. Phase 2 (identity and access) implemented 2026-12-12. **Phase 3A (simulated operations and telephony) implemented 2026-12-12** ([T021](../TDR/T021-simulated-telephony-presence-and-call-operations.md)). The telephony pilot with real calls stays blocked on B018/B019.

