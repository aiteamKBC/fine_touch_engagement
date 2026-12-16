# B021 — Outbound dialing modes and compliance

| Field | Value |
|---|---|
| **ID** | B021 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-14 |
| **Status** | **Open** (compliance rules undecided) · interim preview dialling only, set by the owner 2026-12-14 |
| **Priority** | P3 |
| **Approval basis** | Not approved |

## 1. Business context
The vision includes click-to-call and automatic dialing.

## 2. Problem statement
Automatic (progressive/predictive) dialing has regulatory, customer-experience and carrier implications.

## 3. Business objective
Make outbound calling efficient and lawful.

## 4. Open question requiring a decision
Which outbound modes are allowed?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Click-to-call and preview dialing first; progressive dialing later; no predictive dialing | Low abandonment risk; compliant | Lower throughput |
| B. Predictive dialing | Highest throughput | Abandoned calls; regulatory risk; needs a larger team to be effective |

## 6. Agent recommendation
Option A.

## 7. Reasoning
Predictive dialing is ineffective with 3 agents and carries compliance risk.

## 8. Final owner-approved decision
_Pending owner decision._

## 9. Acceptance criteria
- [ ] Every outbound call is attributed to an agent and logged.

## 10. Dependencies and related BRDs
- **Depends on:** [B018](./B018-telephony-carrier-and-connectivity-model-orange.md)
- **Related:** [B005](./B005-browser-based-calling-without-physical-desk-phones.md)

## 11. Related technical decisions
[T011](../TDR/T011-telephony-integration-boundary-provider-neutral.md)

## 12. Impact on existing requirements
T011.

## Interim operational defaults (owner, 2026-12-14)
Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §9, set these defaults until this BRD is decided. They are configuration (`FTEC_CC_*`, Engineering/ENVIRONMENTS.md), not a final decision on outbound dialling. Implementation: [T025](../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md).

- Preview dialling only: the agent sees the number and its context and places each call explicitly (manual numbers, callbacks and follow-ups).
- No bulk, predictive, progressive or campaign dialling. Any other `FTEC_CC_DIALING_MODE` value is refused at start-up.
- Do-not-call lists, calling hours and caller-ID rules remain open.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-14 | Interim outbound default recorded: preview dialling only; no bulk, predictive or campaign dialling | Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §9. |

## 14. Implementation and verification status
Not started.
