# B025 — Data retention and deletion periods

| Field | Value |
|---|---|
| **ID** | B025 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-14 |
| **Status** | **Open** · no retention period applied yet |
| **Priority** | P3 |
| **Approval basis** | Not approved |

## 1. Business context
Recordings, transcripts, customer data and audit logs need defined lifecycles under PDPL.

## 2. Problem statement
No retention periods are defined.

## 3. Business objective
Keep data only as long as there is a lawful business need.

## 4. Open question requiring a decision
How long is each data class retained?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Recordings 12 months; transcripts and summaries 24 months; call metadata 5 years; audit logs 2 years; customer profiles while the customer is active plus 3 years; automated purge jobs | Clear lifecycle | Needs legal confirmation |
| B. Keep everything indefinitely | Simple | Non-compliant with data-minimisation principles; growing cost |

## 6. Agent recommendation
Option A as the starting proposal, to be validated by counsel.

## 7. Reasoning
Balances QA/sales value with privacy obligations.

## 8. Final owner-approved decision
_Pending owner decision and legal review._

## 9. Acceptance criteria
- [ ] Purge jobs are documented and audited.

## 10. Dependencies and related BRDs
- **Depends on:** [B016](./B016-hosting-location-data-residency-and-regulatory-compliance.md)
- **Related:** [B015](./B015-audit-log-scope-retention-and-access.md), [B024](./B024-call-recording-coverage-and-consent.md)

## 11. Related technical decisions
[T006](../TDR/T006-database-architecture-postgresql.md), [T012](../TDR/T012-call-recording-storage.md)

## 12. Impact on existing requirements
T006, T010, T012.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-14 | Foundation built switched off (T026): calls, events, outcomes, recordings, processing jobs and evaluations are kept without a retention period until this BRD is decided. No decision made. | Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §11. The decision remains Open; the foundation cannot record, store or process anything until it is decided. |

## 14. Implementation and verification status
Not started.
