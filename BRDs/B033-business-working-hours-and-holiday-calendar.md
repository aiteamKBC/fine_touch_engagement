# B033 — Business working hours and holiday calendar

| Field | Value |
|---|---|
| **ID** | B033 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-29 |
| **Status** | **Open** |
| **Priority** | P3 |
| **Approval basis** | Not approved |

## 1. Business context
Split out of [B010](./B010-business-time-zone-working-hours-and-holiday-calendar.md) on 2026-12-12. The owner approved the time-zone handling but did not decide working hours or holidays.

## 2. Problem statement
Inbound routing, after-hours behaviour, missed-call SLAs and reports need the official working hours and public holidays.

## 3. Business objective
Business-hours logic that matches Fine Touch's real operations.

## 4. Open question requiring a decision
What are the working days and hours (including Ramadan hours), and which holidays apply? Who maintains the calendar?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Super Admin maintains weekly hours and a holiday list in the app (Africa/Cairo); Ramadan hours as a dated override | Flexible; no developer needed | Someone must maintain it yearly |
| B. Hard-coded hours in configuration | Simple | Developer change for every update |

## 6. Agent recommendation
Option A, delivered with the telephony phase.

## 7. Reasoning
Egyptian holidays (including religious holidays that follow the lunar calendar) change yearly. B011's principle that routine administration needs no developer applies here too.

## 8. Final owner-approved decision
_Pending owner decision._

## 9. Acceptance criteria
- [ ] Hours and holidays are editable by Super Admin and evaluated in Africa/Cairo.

## 10. Dependencies and related BRDs
- **Depends on:** [B010](./B010-business-time-zone-working-hours-and-holiday-calendar.md)
- **Related:** [B020](./B020-inbound-routing-queues-and-ivr-design.md), [B023](./B023-missed-call-and-callback-policy.md)

## 11. Related technical decisions
[T006](../TDR/T006-database-architecture-postgresql.md)

## 12. Impact on existing requirements
Narrows B010's scope (recorded in B010's history).

**Social channel service hours and targets (2026-12-29, OC-9; not decided).** The omnichannel inbox ([B045](./B045-omnichannel-conversations-and-unified-inbox.md) §4.7, [T035](../TDR/T035-conversation-routing-presence-capacity-and-real-time.md)) measures first response against an interim target of 15 minutes in calendar time, with an interim capacity of 25 open conversations per employee and automatic assignment on (all configurable). Open for the owner:
- service hours for social channels (same as phone hours or different), and whether the target pauses outside them and on holidays;
- the first-response target per channel (WhatsApp may differ from comments);
- an automatic away message outside hours (would be an outbound message; needs consent and template rules);
- the capacity per employee.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Split from B010 after the owner approved only the time-zone handling. |
| 2026-12-29 | Social channel service hours and targets added as an open item (OC-9); interim configurable defaults documented | Owner prompt "Omnichannel CRM — Documentation & Local Implementation" (2026-12-29). Still Open. |

## 14. Implementation and verification status
Not started.
