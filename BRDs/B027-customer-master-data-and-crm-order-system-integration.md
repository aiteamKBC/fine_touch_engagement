# B027 — Customer master data and CRM/order-system integration

| Field | Value |
|---|---|
| **ID** | B027 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Open** |
| **Priority** | P3 |
| **Approval basis** | Not approved |

## 1. Business context
The vision includes customer profiles, interaction history, and CRM/order integration. Fine Touch's existing systems (ERP, accounting, CRM, e-commerce) are not documented yet.

## 2. Problem statement
The system of record for customers and orders is unknown.

## 3. Business objective
Agents see a single, reliable customer view during calls.

## 4. Open question requiring a decision
Which systems hold customer and order data today? Should the Engagement Center be the customer master, or read from an existing system?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. An existing ERP/CRM is the master; the Engagement Center keeps a lightweight customer profile and links to it | No duplicate master data | Needs integration access |
| B. The Engagement Center becomes the customer master | Full control | Duplicates the ERP; reconciliation burden |
| C. No existing system: build basic customer profiles natively | Simple start | Future migration if an ERP is adopted |

## 6. Agent recommendation
Answer the discovery question first. If an ERP exists, choose A. Otherwise choose C, with an integration boundary prepared.

## 7. Reasoning
Duplicate customer masters are a common and costly failure.

## 8. Final owner-approved decision
_Pending owner input._

## 9. Acceptance criteria
- [ ] System-of-record matrix documented.

## 10. Dependencies and related BRDs
- **Depends on:** None
- **Related:** [B029](./B029-automated-follow-ups-and-workflow-engine-n8n.md), [B031](./B031-reporting-kpis-and-export-requirements.md)

## 11. Related technical decisions
[T002](../TDR/T002-modular-monolith-architecture.md)

## 12. Impact on existing requirements
Customer module design.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |

## 14. Implementation and verification status
Not started.
