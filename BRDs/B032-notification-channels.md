# B032 — Notification channels

| Field | Value |
|---|---|
| **ID** | B032 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-29 |
| **Status** | **Open** |
| **Priority** | P4 |
| **Approval basis** | Not approved |

## 1. Business context
The vision lists notifications, for internal users and customers.

## 2. Problem statement
Channels (in-app, email, WhatsApp, SMS) and triggers are undecided.

## 3. Business objective
Timely alerts without noise.

## 4. Open question requiring a decision
Which internal notifications are needed first, and through which channels?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. In-app real-time notifications first (missed calls, overdue callbacks); email/WhatsApp later | No external dependency | Users must be logged in |
| B. Email + in-app from the start | Reach offline users | Needs B012 email |

## 6. Agent recommendation
Option A.

## 7. Reasoning
No external services needed.

## 8. Final owner-approved decision
_Pending owner decision._

## 9. Acceptance criteria
- [ ] Notification preferences are per user.

## 10. Dependencies and related BRDs
- **Depends on:** [B012](./B012-password-reset-and-outbound-email-channel.md)
- **Related:** [B023](./B023-missed-call-and-callback-policy.md), [B028](./B028-whatsapp-channel-scope-and-provider.md), [B029](./B029-automated-follow-ups-and-workflow-engine-n8n.md)

## 11. Related technical decisions
[T009](../TDR/T009-real-time-communication-django-channels.md), [T010](../TDR/T010-background-processing-celery.md)

## 12. Impact on existing requirements
T009, T010.

**Customer order notifications and WhatsApp templates (2026-12-29, OC-13; not decided).** The omnichannel inbox ([B045](./B045-omnichannel-conversations-and-unified-inbox.md)) can send approved WhatsApp templates **when an employee chooses one** inside a conversation (with the consent rule of [B046](./B046-social-identity-consent-and-messaging-privacy.md) §4.4). Not decided and not implemented:
- automatic customer notifications on order events (confirmation, delivery scheduling, delivery, payment received) for native orders;
- which templates to submit to Meta, their wording in Arabic and English, and their category (utility or marketing), which drives cost (B017);
- whether such notifications are sent by the CRM or by an automation (B029);
- interaction with the websites' own notifications for website orders (out of scope: websites are not changed).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-29 | Customer order notifications and WhatsApp templates added as an open item (OC-13) | Owner prompt "Omnichannel CRM — Documentation & Local Implementation" (2026-12-29). Still Open. |

## 14. Implementation and verification status
Not started.
