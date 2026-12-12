# B004 — Office-based and remote working

| Field | Value |
|---|---|
| **ID** | B004 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Approved** |
| **Priority** | P1 |
| **Approval basis** | Owner-provided Phase 1 brief (2026-12-12) |

## 1. Business context
Agents may work from the office or remotely.

## 2. Problem statement
Remote calling depends on what telecom connectivity is legally and technically authorised. Remote application access also widens the security perimeter.

## 3. Business objective
Support office and remote employees, subject to authorised telecommunications connectivity.

## 4. Open question requiring a decision
None about the requirement itself. Remote-access restrictions are open in B014, and the telecom model in B018.

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| Support both, subject to authorised connectivity (chosen) | Matches brief | Depends on B014 and B018 outcomes |

## 6. Agent recommendation
Approve as recorded.

## 7. Reasoning
Explicit owner requirement, including its condition.

## 8. Final owner-approved decision
The system must support office-based and remote employees, **subject to authorized telecommunications connectivity**. Source: Owner-provided Phase 1 brief (2026-12-12).

## 9. Acceptance criteria
- [ ] Application access works from office and approved remote locations (per B014).
- [ ] Remote calling is enabled only via connectivity approved under B018.

## 10. Dependencies and related BRDs
- **Depends on:** [B018](./B018-telephony-carrier-and-connectivity-model-orange.md)
- **Related:** [B014](./B014-remote-access-restrictions.md)

## 11. Related technical decisions
[T011](../TDR/T011-telephony-integration-boundary-provider-neutral.md), [T014](../TDR/T014-security-baseline.md)

## 12. Impact on existing requirements
Affects the telephony boundary (T011) and the security baseline (T014).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Recorded as Approved: unambiguous owner requirement (Owner-provided Phase 1 brief (2026-12-12)). |

## 14. Implementation and verification status
Documented.
