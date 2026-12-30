# T035 — Conversation routing, presence capacity and real-time updates

| Field | Value |
|---|---|
| **ID** | T035 |
| **Created** | 2026-12-29 |
| **Last updated** | 2026-12-29 |
| **Status** | **Accepted for local implementation** (2026-12-29); **implemented locally, not committed, not deployed**; interim capacity and targets configurable pending OC-9; database tests BLOCKED |
| **Approved by owner** | Yes, for local implementation (2026-12-29, owner prompt "Omnichannel CRM — Documentation & Local Implementation": assignment, handover, response tracking; Agents see assigned conversations, Super Admins see all) |
| **Supersedes / Superseded by** | — |

## 1. Technical context
Calls already have queue routing (longest idle, capacity lock, T025), presence (B022 interim states) and data-free real-time hints over `/ws/live/` with a polling fallback (T009, T025). B044 added My work, team workload and work transfer (T032).

## 2. Problem being addressed
Distribute conversations fairly, keep a customer with the same employee, respect capacity and presence, track first response, and refresh screens without exposing data over the socket.

## 3. Architectural constraints
No new role (B044 D1); permissions through Groups (T005); no business hours yet (B033 open); real-time messages carry no data (SECURITY §6b).

## 4. Available alternatives
- Round robin (ignores load and continuity).
- Manual assignment only (slow, leaves customers waiting).
- Reusing the call queue (calls are synchronous and capacity-1; conversations are asynchronous and many per employee).

## 5. Recommended solution
### 5.1 Assignment (`messaging.routing`)
When `FTEC_MESSAGING_AUTO_ASSIGN` is on and the conversation is unassigned:
1. the previous assignee of the same contact, if still active, holding `messaging.handle_conversations`, and below `FTEC_MESSAGING_MAX_OPEN_PER_AGENT` (default 25) open and pending conversations;
2. otherwise the eligible employee (active, `handle_conversations`, **not** holding `view_all_conversations` — Super Admins are excluded from automatic routing but can be chosen manually —, presence not *offline* when a presence row exists) with the fewest open and pending conversations; ties go to the one assigned longest ago;
3. otherwise unassigned (Super Admin queue).
The choice function is pure and tested offline; the assignment runs under a row lock on the conversation with optimistic `version` checks on staff actions.

### 5.2 Thread ownership
A thread owned by another application (`thread_owner = other_app`, e.g. a bot under the handover protocol) is still assigned so the employee can watch it; replies are disabled until *take over*. *Release* returns control. Both call the adapter (refused while the provider is disabled) and record an event and an audit entry.

### 5.3 Transfer and work transfer
- Transfer needs a reason; assignee or `assign_conversations` holders.
- B044 work transfer gains kind `conversations` (`orders.handover.KINDS`), shown on the work-transfer screen; `open_work` returns a `conversations` count; the transfer calls `messaging.services.transfer_open_conversations` (audited) and is skipped before the migration.
- Pickers for assign, transfer and lead assignment use `GET /api/v1/messaging/staff/` (active holders of `handle_conversations`).

### 5.4 Response tracking
`first_response_at` per cycle; a `first_response` event stores the seconds since the cycle opened (or since the waiting customer message). *Over target* = awaiting reply longer than `FTEC_MESSAGING_FIRST_RESPONSE_TARGET_MINUTES` (15). Calendar minutes, not business hours, until OC-9/B033.

### 5.5 Real time
After commit, `apps.calls.realtime.notify((agent_group(assignee), OPERATIONS_GROUP), "conversations")`: a hint without data; the frontend invalidates and refetches. Polling every 30 s when the socket is unavailable.

### 5.6 Work views
`orders.work.my_work` gains `conversations {open, awaiting_reply, over_target}`; `team_workload` gains `conversations_open` per employee and `conversations_unassigned`. Both guarded by `messaging.selectors.available()`.

## 6. Reasoning and trade-offs
Continuity first, then least load, keeps conversations with the employee who knows the customer. Presence is used only as an exclusion (offline), because social conversations do not need an "available" state like calls.

## 7. Approved technical decision
§5 accepted for local implementation; the numeric defaults are interim and configurable.

## 8. Security implications
Visibility: agents see only assigned conversations (404 otherwise); `view_all_conversations` for Super Admins. Hints carry no data.

## 9. Performance implications
Load counts use the (assignee, status) index; routing runs once per new or reopened conversation.

## 10. Maintainability and scalability implications
A future Supervisor role (B030) only needs the existing permissions; skills or team routing can be added to the pure choice function.

## 11. Related BRDs
B045, B047 (lead owner choice), B048, B044, B022, B033.

## 12. Related TDRs
T025, T009, T032, T005, T033, T034.

## 13. Impacted components
`apps.messaging.routing`, `services`, `selectors`; `apps.orders.work`, `apps.orders.handover`; frontend My work, team workload, inbox.

## 14. Risks and limitations
No business hours or holidays; capacity is a count, not a weighted load.

## 15. Implementation and verification considerations
Offline tests of the choice function and permission gating; database routing and work-transfer scenarios **BLOCKED**.

Isolated database validation (2026-12-29): automatic routing, capacity, presence, assignment, transfer, take-over and permission scenarios executed and passed (agents limited to assigned conversations; Super Admins see all). Integration health now evaluates failures per account.

## 16. Decision and revision history
| Date | Change | Previous decision | New decision / status | Reason |
|---|---|---|---|---|
| 2026-12-29 | Reconciled with the implementation: Super Admins excluded from automatic routing; staff list endpoint; work-transfer screen kind | — | Unchanged status | Implementation notes, same owner prompt |
| 2026-12-29 | Created | — | Accepted for local implementation | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 |
| 2026-12-29 | Isolated validation evidence added | Database scenarios BLOCKED | Executed on a disposable isolated database; see §15 | Owner prompt "B045–B048 — Final Validation & Release Readiness", 2026-12-29 |
