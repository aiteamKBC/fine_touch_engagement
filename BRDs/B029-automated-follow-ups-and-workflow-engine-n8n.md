# B029 — Automated follow-ups and workflow engine (n8n)

| Field | Value |
|---|---|
| **ID** | B029 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-29 |
| **Status** | **Open** (partly decided 2026-12-29: n8n is an optional automation layer that reaches the CRM only through secured, signed APIs, never the database; business rules stay in the CRM. Which automations run, and where, remains open) |
| **Priority** | P4 |
| **Approval basis** | Partial: owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 ("n8n optional automation layer via secured APIs only, never DB access"). The rest is not approved |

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
**Partly decided 2026-12-29** (owner prompt "Omnichannel CRM — Documentation & Local Implementation"), consistent with option A:
- n8n is **optional**; the CRM works without it;
- n8n reaches the CRM only through secured APIs (signed requests, replay window, idempotent events) and receives identifier-only events from a CRM outbox; it **never** accesses the database ([B048](./B048-conversation-automation-existing-bots-and-ai-assistance.md) §4.2, [T033](../TDR/T033-meta-integration-boundary.md));
- business-critical rules stay in the CRM services.

**Still open:** which automations (if any) n8n runs, whether follow-up automation runs in-app (Celery) or in n8n, the existing n8n WhatsApp chatbot's future relationship with the CRM (B048 OC-2), and connecting any n8n instance (not authorised).

## 9. Acceptance criteria
- [x] n8n never accesses the database directly (only the signed automation endpoint and the outbox exist; implemented locally 2026-12-29, closed by default).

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
| 2026-12-29 | Boundary decided: n8n optional, secured signed APIs only, no database access. Automation scope still open. Previous state: fully Open | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 |

## 14. Implementation and verification status
Automation boundary implemented locally on 2026-12-29 (`POST /api/v1/messaging/automation/events/`, closed unless `FTEC_MESSAGING_AUTOMATION_SECRET` is set; outbox only when `FTEC_MESSAGING_AUTOMATION_URL` is set). No n8n instance or workflow was contacted or changed. Not committed, not deployed.
