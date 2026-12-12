# B010 — Business time zone, working hours and holiday calendar

| Field | Value |
|---|---|
| **ID** | B010 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Implemented** |
| **Priority** | P1 |
| **Approval basis** | Owner approval: 'Batch 1 Approval & Stage B Authorization' (2026-12-12) |

## 1. Business context
Calls, reports and routing depend on local business time. Egypt observes daylight saving time again (since 2023).

## 2. Problem statement
The foundation configuration needs a time zone. Routing and reporting later need working hours and holidays.

## 3. Business objective
All timestamps are correct, and business-hours logic is reliable.

## 4. Open question requiring a decision
Confirm the time-zone handling. (Working hours and the holiday calendar were moved to [B033](./B033-business-working-hours-and-holiday-calendar.md) on 2026-12-12 so they can be decided independently.)

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Store all timestamps in UTC; display and business logic in `Africa/Cairo` (IANA, handles DST); working hours/holidays configurable later | Correct across DST changes; standard practice | None significant |
| B. Fixed UTC+2 offset | Simple | Wrong during DST periods |

## 6. Agent recommendation
Option A now. Working hours and holidays to be supplied before the telephony phase.

## 7. Reasoning
IANA zones handle Egypt's DST rules automatically. Storing in UTC avoids ambiguous timestamps.

## 8. Final owner-approved decision
**Approved 2026-12-12:** store all timestamps in **UTC**. Display application dates and times in **`Africa/Cairo`** by default. Handle daylight saving time correctly (IANA zone rules).
**Not covered by this approval:** working hours and the holiday calendar. These are tracked as **B033 (Open)**.

## 9. Acceptance criteria
- [x] `USE_TZ=True`, `TIME_ZONE='Africa/Cairo'`.
- [x] DB stores UTC (`timestamptz`); API emits UTC with `Z`.
- [x] Frontend formats dates in `Africa/Cairo`, DST-correct (tests for July = UTC+3, January = UTC+2, date rollover).

## 10. Dependencies and related BRDs
- **Depends on:** None
- **Related:** [B020](./B020-inbound-routing-queues-and-ivr-design.md), [B023](./B023-missed-call-and-callback-policy.md)

## 11. Related technical decisions
[T006](../TDR/T006-database-architecture-postgresql.md)

## 12. Impact on existing requirements
Foundation settings (T006).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-12 | Approved; scope narrowed | Time-zone handling approved (Option A). Working hours/holidays split into new BRD B033 (Open), as the owner did not decide them. |
| 2026-12-12 | Implemented | Stage B foundation; tests passing. |

## 14. Implementation and verification status
**Implemented 2026-12-12.** Verified by `backend/apps/core/tests/test_health.py` and `frontend/src/lib/format.test.ts`. Working hours/holidays: see B033 (Open).

