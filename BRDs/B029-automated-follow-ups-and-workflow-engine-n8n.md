# B029 — Automated follow-ups and workflow engine (n8n)

| Field | Value |
|---|---|
| **ID** | B029 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Open** |
| **Priority** | P4 |
| **Approval basis** | Not approved |

## 1. Business context
The brief lists n8n among the integration boundaries, and automated follow-ups are in the vision.

## 2. Problem statement
It is unclear whether follow-up automation runs inside the application (Celery) or in an external n8n instance.

## 3. Business objective
Run reliable, auditable follow-ups.

## 4. Open question requiring a decision
Should business automations run in-app, or in n8n, called through a defined boundary?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Core, business-critical automations in-app (Celery); n8n only for optional integrations, through signed webhooks | Business rules stay testable and versioned | Two automation surfaces |
| B. All automations in n8n | No-code editing | Business logic outside version control and the service layer |

## 6. Agent recommendation
Option A.

## 7. Reasoning
Keeps authoritative business rules in the service layer, as the layered architecture requires.

## 8. Final owner-approved decision
_Pending owner decision._

## 9. Acceptance criteria
- [ ] n8n never accesses the database directly.

## 10. Dependencies and related BRDs
- **Depends on:** [B027](./B027-customer-master-data-and-crm-order-system-integration.md)
- **Related:** [B023](./B023-missed-call-and-callback-policy.md), [B028](./B028-whatsapp-channel-scope-and-provider.md), [B032](./B032-notification-channels.md)

## 11. Related technical decisions
[T010](../TDR/T010-background-processing-celery.md)

## 12. Impact on existing requirements
T010, integration boundary.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |

## 14. Implementation and verification status
Not started.
