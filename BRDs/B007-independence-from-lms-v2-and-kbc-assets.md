# B007 — Independence from LMS V2 and KBC assets

| Field | Value |
|---|---|
| **ID** | B007 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Approved** |
| **Priority** | P1 |
| **Approval basis** | Owner-provided Phase 1 brief (2026-12-12) |

## 1. Business context
The project takes inspiration from the technology choices of LMS V2 but must be fully independent of it.

## 2. Problem statement
Reusing proprietary code, credentials, databases or infrastructure would create legal, security and coupling risks.

## 3. Business objective
Fine Touch Engagement Center is a separate codebase, database, credential set and infrastructure.

## 4. Open question requiring a decision
None.

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| Full independence (chosen) | Clean IP and security boundary | No shortcuts from existing code |

## 6. Agent recommendation
Approve as recorded.

## 7. Reasoning
Explicit owner requirement.

## 8. Final owner-approved decision
Do **not** copy or reuse LMS V2 / KBC source code, credentials, databases (including Neon), infrastructure or business logic. Source: Owner-provided Phase 1 brief (2026-12-12).

## 9. Acceptance criteria
- [ ] No LMS/KBC code, credentials or connection strings appear in the repository.
- [ ] There is a separate PostgreSQL database for this project.

## 10. Dependencies and related BRDs
- **Depends on:** None
- **Related:** None

## 11. Related technical decisions
[T001](../TDR/T001-technology-stack-and-pinned-versions.md), [T006](../TDR/T006-database-architecture-postgresql.md), [T016](../TDR/T016-deployment-environments-and-local-development.md)

## 12. Impact on existing requirements
Applies to all work, and is enforced in AGENTS.md.

**Cloud-first context (2026-12-12, [B034](./B034-cloud-first-infrastructure-and-collaboration-model.md)):** The owner designated a **dedicated Fine Touch Neon project** for development. It is not an LMS V2 or KBC database, so this requirement is unchanged: “databases (including Neon)” means LMS V2 / KBC Neon databases. Connections are pinned to the Fine Touch project/endpoint IDs to prevent use of any other Neon project.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Recorded as Approved: unambiguous owner requirement (Owner-provided Phase 1 brief (2026-12-12)). |
| 2026-12-12 | Clarified (B034) | Dedicated Fine Touch Neon project is permitted; LMS/KBC Neon databases remain prohibited. Decision unchanged. |

## 14. Implementation and verification status
Enforced as an operating rule.
