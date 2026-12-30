# B028 — WhatsApp channel scope and provider

| Field | Value |
|---|---|
| **ID** | B028 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-29 |
| **Status** | **Approved (scope)** 2026-12-29: two-way omnichannel conversations (WhatsApp, Messenger, Facebook comments, Instagram), detailed in [B045](./B045-omnichannel-conversations-and-unified-inbox.md); implemented locally with mocked events only. **Still open:** WhatsApp number and account, provider route (Cloud API directly or through a Solution Partner), coexistence with the existing n8n WhatsApp chatbot, budget and live activation |
| **Priority** | P4 → P1 (2026-12-29, part of the omnichannel phase) |
| **Approval basis** | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 ("two-way Facebook Messenger, Facebook comments, Instagram and WhatsApp"; documentation and local implementation only; live integrations disabled until separately authorised) |

## 1. Business context
The vision includes WhatsApp integration. The official route is the WhatsApp Business Platform (Cloud API) or an approved Business Solution Provider.

## 2. Problem statement
Scope (notifications only, or two-way chat) and provider are undecided.

## 3. Business objective
Reach customers on their preferred channel, compliantly.

## 4. Open question requiring a decision
Should WhatsApp be used only for outbound notifications, or for two-way agent conversations? Is there an existing WhatsApp Business account?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Outbound template notifications first (order/follow-up), two-way later | Lower effort | Limited |
| B. Two-way agent chat from the start | Full omnichannel | Large scope |

## 6. Agent recommendation
Option A, in a later phase.

## 7. Reasoning
Follows B008 phasing.

## 8. Final owner-approved decision
**Scope decided 2026-12-29 (owner prompt "Omnichannel CRM — Documentation & Local Implementation"):** option B, two-way agent conversations, extended beyond WhatsApp to Facebook Messenger, Facebook comments and Instagram in one unified inbox, with the CRM as the central system of record. The agent recommendation of 2026-12-12 (option A, outbound templates first) is not followed. Requirements: [B045](./B045-omnichannel-conversations-and-unified-inbox.md) (inbox), [B046](./B046-social-identity-consent-and-messaging-privacy.md) (identity and consent), [B047](./B047-meta-lead-ads-campaign-attribution-and-marketing-analytics.md) (ads), [B048](./B048-conversation-automation-existing-bots-and-ai-assistance.md) (automation and bots).

**Still open (not decided by the 2026-12-29 prompt):**
- the WhatsApp number and WhatsApp Business Account the CRM will use, and whether the number now served by the n8n chatbot moves to the CRM app (OC-1, OC-2);
- provider route: WhatsApp Cloud API directly in Fine Touch's own Meta app, or a Solution Partner (needed for coexistence with the WhatsApp Business app through Embedded Signup);
- budget for per-message charges (B017, OC-6);
- order notifications and templates sent by the CRM (B032, OC-13);
- live activation, gate by gate ([omnichannel-meta-setup.md](../Engineering/integration/omnichannel-meta-setup.md)).

## 9. Acceptance criteria
- [x] Only official WhatsApp Business Platform APIs are used (the Meta adapter targets the Graph API only; T033).

## 10. Dependencies and related BRDs
- **Depends on:** [B017](./B017-infrastructure-budget-and-paid-service-approval.md)
- **Related:** [B029](./B029-automated-follow-ups-and-workflow-engine-n8n.md)

## 11. Related technical decisions
[T002](../TDR/T002-modular-monolith-architecture.md); since 2026-12-29 [T033](../TDR/T033-meta-integration-boundary.md), [T034](../TDR/T034-conversation-and-message-data-model.md), [T035](../TDR/T035-conversation-routing-presence-capacity-and-real-time.md)

## 12. Impact on existing requirements
Integration boundary. The blocked WhatsApp-only schema design ([schema/messaging.md](../Engineering/schema/messaging.md)) is superseded by [schema/omnichannel-messaging.md](../Engineering/schema/omnichannel-messaging.md) (T034).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-29 | Scope decided: two-way omnichannel (option B, extended to Messenger, Facebook comments and Instagram); number, provider route, budget and live activation remain open. Previous state: Open, agent recommendation option A (outbound templates first) | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 |

## 14. Implementation and verification status
Implemented locally on 2026-12-29 under B045 with mocked Meta events and synthetic data; not committed, not deployed, not connected to Meta. Database-backed tests BLOCKED.
