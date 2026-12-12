# B003 — Initial scale: three agents and one Super Admin, with future scalability

| Field | Value |
|---|---|
| **ID** | B003 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Approved** |
| **Priority** | P1 |
| **Approval basis** | Owner-provided Phase 1 brief (2026-12-12) |

## 1. Business context
Initial usage is three call-centre agents and one Super Admin, and the system must be able to grow.

## 2. Problem statement
Over-engineering for scale adds cost and complexity. Under-engineering blocks growth.

## 3. Business objective
Size the architecture for a small team now, without design choices that block horizontal growth later.

## 4. Open question requiring a decision
None. Concurrent-call capacity is a separate open question (B019).

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| Modular monolith sized for small team (chosen in T002 proposal) | Low cost, simple ops | Requires discipline on module boundaries |

## 6. Agent recommendation
Approve as recorded.

## 7. Reasoning
Explicit owner requirement.

## 8. Final owner-approved decision
Initial users: **3 Agents + 1 Super Admin**. The design must allow future growth. Source: Owner-provided Phase 1 brief (2026-12-12).

## 9. Acceptance criteria
- [ ] Foundation runs on a single host.
- [ ] No design choice prevents adding application workers or users later.

## 10. Dependencies and related BRDs
- **Depends on:** None
- **Related:** [B019](./B019-phone-numbers-lines-and-concurrent-call-capacity.md)

## 11. Related technical decisions
[T002](../TDR/T002-modular-monolith-architecture.md), [T016](../TDR/T016-deployment-environments-and-local-development.md)

## 12. Impact on existing requirements
Supports the modular monolith (T002) and a single-host deployment (T016).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Recorded as Approved: unambiguous owner requirement (Owner-provided Phase 1 brief (2026-12-12)). |

## 14. Implementation and verification status
Documented.
