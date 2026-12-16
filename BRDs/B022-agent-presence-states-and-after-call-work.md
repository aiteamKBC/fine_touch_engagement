# B022 — Agent presence states and after-call work

| Field | Value |
|---|---|
| **ID** | B022 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-14 |
| **Status** | **Open** · interim presence states plus 60 s after-call work set by the owner 2026-12-14 |
| **Priority** | P3 |
| **Approval basis** | Not approved |

## 1. Business context
Presence drives routing and real-time monitoring.

## 2. Problem statement
Status names and rules are undecided.

## 3. Business objective
Give accurate availability for routing and monitoring.

## 4. Open question requiring a decision
Which presence states exist, and is after-call work (wrap-up) timed?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Offline, Available, On Call, Wrap-up (default 30 s, configurable), Break, Away; auto-Away after missed offer | Standard; supports KPIs | Some agent discipline needed |
| B. Available / Busy / Offline only | Simple | Weak reporting |

## 6. Agent recommendation
Option A.

## 7. Reasoning
Supports routing fairness and operational analytics.

## 8. Final owner-approved decision
_Pending owner decision._

## 9. Acceptance criteria
- [ ] Presence changes are real-time and auditable.

## 10. Dependencies and related BRDs
- **Depends on:** None
- **Related:** [B020](./B020-inbound-routing-queues-and-ivr-design.md)

## 11. Related technical decisions
[T009](../TDR/T009-real-time-communication-django-channels.md)

## 12. Impact on existing requirements
T009 real-time.

## Interim operational defaults (owner, 2026-12-14)
Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §9, set these defaults until this BRD is decided. They are configuration (`FTEC_CC_*`, Engineering/ENVIRONMENTS.md), not a final decision on presence and after-call work. Implementation: [T025](../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md).

- After a connected call the agent enters after-call work (`wrap_up`) for 60 s (`FTEC_CC_WRAP_UP_SECONDS`; 0 disables it).
- No call is routed to the agent and the agent cannot place a call during after-call work.
- It ends when the timer expires, when the agent chooses Ready, when the call outcome is saved (`FTEC_CC_WRAP_UP_ENDS_ON_OUTCOME`), or on a manual availability change.
- Unanswered calls do not start after-call work by default (`FTEC_CC_WRAP_UP_AFTER_UNANSWERED`).
- Every presence change is recorded in the presence history.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-12 | Interim states specified for Phase 3A | The owner's Phase 3A prompt specified Available, Busy, On a call, On break and Offline for the simulated operations work (T021). This BRD stays **Open**: wrap-up (after-call work), its duration, an Away state and auto-away after a missed offer are not decided. |
| 2026-12-14 | Interim after-call work recorded: state `wrap_up`, 60 s, no routed calls during it | Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §9. |

## 14. Implementation and verification status
**Partially implemented (interim, Phase 3A, 2026-12-12, [T021](../TDR/T021-simulated-telephony-presence-and-call-operations.md)):**
- States: Available, Busy, On a call (system-set), On break and Offline.
- Server-backed. Each change is a row-locked transaction with an append-only `PresenceEvent` history.
- Sign-out, session expiry and lost connectivity (no workspace refresh for 150 s) set the agent Offline.
- Updates reach screens by polling, not WebSockets.

Not implemented (decision pending): wrap-up, Away, auto-away and real-time push. Acceptance criterion "presence changes are real-time and auditable": auditable yes (PresenceEvent); real-time only by polling (4 s on the agent workspace, 10 s on the overview).
