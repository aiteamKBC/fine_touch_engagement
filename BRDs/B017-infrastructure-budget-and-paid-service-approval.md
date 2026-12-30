# B017 — Infrastructure budget and paid-service approval

| Field | Value |
|---|---|
| **ID** | B017 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-29 |
| **Status** | **Open** |
| **Priority** | P2 |
| **Approval basis** | Not approved |

## 1. Business context
Several future capabilities need paid services: carrier lines, hosting, speech-to-text, LLMs, WhatsApp Business messaging.

## 2. Problem statement
Without a budget envelope, vendor recommendations cannot be compared.

## 3. Business objective
Choose sustainable vendors within an approved budget.

## 4. Open question requiring a decision
What monthly budget range applies? Who approves paid services?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Owner states a monthly range per area (hosting, telephony, AI, messaging); every paid service still needs explicit owner approval | Clear guardrails | Requires an estimate effort from the owner |
| B. Decide case-by-case | Flexible | Slower vendor selection; risk of rework |

## 6. Agent recommendation
Option A.

## 7. Reasoning
Enables cost-aware recommendations in later TDRs.

## 8. Final owner-approved decision
_Pending owner decision._

## 9. Acceptance criteria
- [ ] No paid resource is provisioned without recorded approval.

## 10. Dependencies and related BRDs
- **Depends on:** None
- **Related:** [B016](./B016-hosting-location-data-residency-and-regulatory-compliance.md), [B018](./B018-telephony-carrier-and-connectivity-model-orange.md), [B026](./B026-ai-transcription-summaries-and-qa-processing-location-and-co.md), [B028](./B028-whatsapp-channel-scope-and-provider.md)

## 11. Related technical decisions
[T016](../TDR/T016-deployment-environments-and-local-development.md)

## 12. Impact on existing requirements
All vendor TDRs.

**Cloud-first context (2026-12-12, [B034](./B034-cloud-first-infrastructure-and-collaboration-model.md)):** Cloud-first needs a server, remote Redis, a Neon test branch, CI and recording storage. Any paid plan or paid resource among these needs approval under this BRD. The Neon development project was provided by the owner; no resource was provisioned by the agent.

**Omnichannel cost items (2026-12-29, OC-6; not decided).** The omnichannel direction ([B045](./B045-omnichannel-conversations-and-unified-inbox.md)) creates possible paid items, none approved:
- WhatsApp Business Platform per-message charges (marketing, utility and authentication templates; Meta's pricing model changes over time, including a change announced for 2026-10-01 that must be confirmed on Meta's pricing page before any estimate);
- a WhatsApp Solution Partner, if coexistence with the WhatsApp Business app or a partner route is chosen (B028);
- media storage for conversation attachments (T012);
- any AI engine for conversation assistance (B026, B048);
- ad spend is a marketing budget, not an infrastructure item; it is out of scope here.
Messenger, Instagram messaging, Lead Ads retrieval and the Insights API carry no Meta usage fee as far as currently documented (to be confirmed at activation).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-12 | Context note (B034) | Still Open. Lists the cloud resources awaiting budget approval. |
| 2026-12-29 | Omnichannel cost items added (OC-6) | Owner prompt "Omnichannel CRM — Documentation & Local Implementation" (2026-12-29). Still Open; nothing provisioned or purchased. |

## 14. Implementation and verification status
Not started.
