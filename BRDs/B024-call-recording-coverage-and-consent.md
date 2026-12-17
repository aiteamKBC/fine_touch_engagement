# B024 — Call recording coverage and consent

| Field | Value |
|---|---|
| **ID** | B024 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-14 |
| **Status** | **Open** · recording foundation built switched off (T026) |
| **Priority** | P2 |
| **Approval basis** | Not approved |

## 1. Business context
Recording, playback and AI analysis are in the vision. Recording customers creates personal data subject to Egypt's PDPL.

## 2. Problem statement
Which calls are recorded, how consent or notice is given, and who may listen are undecided.

## 3. Business objective
Record calls lawfully and with transparent notice.

## 4. Open question requiring a decision
Record all calls, or selectively? How is the customer notified? Who can play recordings back?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Record all calls, with a bilingual notice in IVR/outbound greeting; playback limited to Super Admin (and future Supervisor) and the handling agent; every playback is audited | Complete QA data | Storage; legal notice must be validated |
| B. Record on demand only | Less data | Gaps in QA and AI analysis |

## 6. Agent recommendation
Option A, subject to legal confirmation of notice/consent wording.

## 7. Reasoning
AI QA and summaries depend on consistent recording.

## 8. Final owner-approved decision
_Pending owner decision and legal review._

## 9. Acceptance criteria
- [ ] Notice wording approved.
- [ ] Playback is permission-checked and audited.

## 10. Dependencies and related BRDs
- **Depends on:** [B016](./B016-hosting-location-data-residency-and-regulatory-compliance.md), [B018](./B018-telephony-carrier-and-connectivity-model-orange.md)
- **Related:** [B025](./B025-data-retention-and-deletion-periods.md), [B026](./B026-ai-transcription-summaries-and-qa-processing-location-and-co.md)

## 11. Related technical decisions
[T012](../TDR/T012-call-recording-storage.md)

## 12. Impact on existing requirements
T012, T013.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-14 | Foundation built switched off (T026): recording metadata, restricted and audited playback; recording policy accepts only `off`. No decision made. | Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §11. The decision remains Open; the foundation cannot record, store or process anything until it is decided. |

## 14. Implementation and verification status
Not started.
