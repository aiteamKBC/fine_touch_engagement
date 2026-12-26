# T025 — Pre-telecom call-centre operations, provider boundary v2 and customer directory

| Field | Value |
|---|---|
| **ID** | T025 |
| **Created** | 2026-12-14 |
| **Last updated** | 2026-12-18 |
| **Status** | **Implemented** (offline-verified; database tests blocked, §14) |
| **Approved by owner** | Yes. Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §5–§13, with the clarification "Real Production System, Not a Simulation Product" (2026-12-14) |
| **Supersedes / Superseded by** | Extends T021 and T011; T021's "decline ends an inbound call" and "Super Admin picks the agent" rules are replaced by queue routing (§7.2) |

## 1. Technical context
T021 delivered the call lifecycle, presence and a simulated provider. The readiness audit (2026-12-14) found the following missing:
- queues and routing;
- after-call work;
- DTMF and transfer;
- provider-event ingestion;
- real-time push;
- a background sweep;
- diagnostics;
- the agent's disposition UI and browser audio readiness.

B038 moved customer ownership to the e-commerce platform.

## 2. Problem being addressed
Complete every capability that does not depend on the telecom provider, **in the production application itself**. Provider work must reduce to:
1. writing an adapter;
2. configuring the network and media;
3. running acceptance tests.

## 3. Architectural constraints
- T002/T003: module boundaries and layer direction.
- T020: one use case per transaction; presence row, then call row, lock order; unique constraints as the final arbiter; provider commands only after commit.
- T009/T010: Channels and Celery, cloud Redis only, no local fallback.
- B034: cloud-first.
- No new dependency.
- No provider specification may be invented.
- **One application:** the simulated provider is only a test adapter for capabilities not yet connected. It is never a second implementation of business rules.

## 4. Alternatives considered
1. **Separate demo workflows for queue, transfer and ACW:** rejected, because they would have to be rewritten after integration (owner clarification).
2. **Provider-side ACD (queues inside the provider):** rejected as the baseline, because it is not provider-neutral. An adapter can still disable Engagement Center routing later if a provider requires its own.
3. **Engagement Center routing over a provider-neutral command/event port (chosen).** Provider-specific behaviour lives only in adapters.

## 5. Recommended solution
Option 3, as specified in §7.

## 6. Reasoning and trade-offs
- The routing, queue, ACW, transfer and callback rules are business rules, and they are identical for every provider.
- Adapters translate the Engagement Center's commands (originate, connect_agent, transfer, send_dtmf, hold, …) into provider calls, and translate provider events back into normalised events.
- **Trade-off:** routing state lives in PostgreSQL, so dispatch latency is bounded by request, worker and real-time cadence rather than a telephony switch. That is acceptable at the approved scale (B003: three agents).

## 7. Approved technical decision

### 7.1 Provider boundary v2 (`apps.telephony`)
**Commands:**
- call control: `originate`, `connect_agent`, `answer`, `reject`, `hangup`, `hold`, `resume`, `mute`, `unmute`, `send_dtmf`, `transfer`;
- recording hooks: `start_recording`, `stop_recording`;
- `health()`;
- webhook hooks: `webhooks_enabled`, `verify_webhook`, `parse_webhook`.

**Normalised events:**
- `ringing`, `answered`, `hangup`, `no_answer`, `abandoned`;
- `busy`, `failed`, `recording_available`.

**Adapters:**
- `simulated` (test adapter, no network);
- `none` (telephony not configured: every command fails with `provider_not_configured`, so nothing is pretended).

Any other code is refused at start-up until a real adapter exists. Command failures after commit are caught, logged and stored as a `provider_error` call event, and they appear in the diagnostics counters.

### 7.2 Queue and routing (`calls.dispatch`)
- **Arrival:** an inbound call (provider `ringing` for an unknown call, or the test adapter) enters status `queued`.
- **Capacity:** checked under a PostgreSQL transaction advisory lock against `CALL_CENTER.max_concurrent_calls`. Consult legs do not count. A call over capacity ends `missed` with reason `capacity_exceeded`.
- **Order and choice:** FIFO by arrival. Each call goes to the longest-idle eligible agent, meaning the earliest `state_since` while Available. Eligible means:
  - workspace connected;
  - no open call;
  - not in after-call work;
  - not one of the agents who already declined this call or let its offer time out;
  - optionally, devices ready (`routing_requires_ready_device`).
- **Offer:** sets status `ringing` with an `offered` event, and `connect_agent` is sent after commit.
- **Decline or offer timeout** (`offer_timeout_seconds`): returns the call to the queue (`requeued`, with the agent recorded).
- **Queue timeout** (`queue_max_wait_seconds`): the call ends `missed` (`queue_timeout`).
- **Locking:** each assignment is one transaction. The agent's presence row is locked first, then the call is taken with `FOR UPDATE SKIP LOCKED`.
- **Triggers:** dispatch runs on enqueue, on availability changes, after a call or ACW ends, and in maintenance.

### 7.3 After-call work (presence state `wrap_up`)
- **When:** after a connected call ends, the agent enters `wrap_up` for `wrap_up_seconds` (default 60; 0 disables it).
- **Ends on the first of:**
  1. the timer expiring;
  2. the agent choosing Ready;
  3. the call outcome being saved (`wrap_up_ends_on_outcome`, default on);
  4. a manual availability change.
- **During wrap-up:** no routed calls and no new outbound calls.
- **Who expires it:** maintenance, or the next request (under the presence lock).

### 7.4 DTMF and transfer
- **DTMF:** `[0-9*#]{1,32}` per request, connected and not on hold. Only the **digit count** is stored, never the digits, which may be PINs or card numbers.
- **Transfer:** to another Engagement Center agent. External destinations wait for the provider and a routing decision.
  - **Blind:** the transferring leg ends `completed/transferred`, and a new `transfer` leg (same customer, `parent_call`) is offered to the target. If the target declines or the offer times out, the leg goes to the queue.
  - **Attended:** the customer is put on hold and a `consult` leg rings at the target.
    - The target answering lets the agent complete the transfer; the original leg then ends `transferred` and the consult leg carries the customer.
    - Cancel, decline or timeout ends the consult leg, and the agent resumes.
  - One open transfer per call (unique constraint).

### 7.5 Real-time updates and background processing
**Real-time:**
- WebSocket `/ws/live/` (Channels) sends data-free `refresh` hints to the groups `agent.<id>` and `operations`, after commit.
- Without a channel layer (no cloud Redis), the socket closes with code 4503 and the browser keeps polling: 4 s on the workspace, 10 s on the overview.

**Background processing:**
- `calls.maintenance.run` covers: lost-connection sweep, ACW expiry, offer and queue timeouts, callback reservation expiry, and dispatch.
- It runs on throttled requests, from the Celery beat task `calls.run_maintenance` when cloud Redis exists, or from `manage.py run_call_center_maintenance` on the Linux server.

### 7.6 Customer directory (`apps.customer_directory`, B038)
**Port:** `identify(phone)`, `register_lead(…)`, `qualify(reference, …)`.

**Adapters:**
- `local_crm`: the interim adapter, the existing shared `crm` schema with the B036 rules.
- `none`: directory not configured.
- The future e-commerce adapter.

**Lead capture:**
- **Directory unavailable:** a saved lead is never lost. The opportunity keeps the contact snapshot with registration `pending`.
- **Calls through the test adapter:** these are never registered in any customer directory (registration `not_registered_test`). This preserves the rule of no fictional customers in the shared database.

Calls and leads store the directory reference (`crm:<uuid>` today). The existing foreign keys to `crm.customer` remain for local-CRM references.

### 7.7 Callbacks and preview dialling
**Automatic callbacks:** a missed inbound call with a number creates an open callback (`callback_auto_create`, default on). Missed means abandoned, queue timeout or capacity. There is at most one open callback per number.

**Preview dialling:**
1. The agent reserves a callback, which shows the number and its history.
2. The agent places the call explicitly.
3. If the call connects, the callback is completed; otherwise it reopens with the attempt count increased.

**Limits:**
- Reservations expire after `callback_reservation_seconds`.
- Follow-ups are the agent's open opportunities with a due date. They can be rescheduled, completed or called.
- **Follow-ups without a call (2026-12-18).** An employee who handles calls and can see customers (`calls.handle_calls` and `business.view_customers`) can schedule a follow-up from the customer profile (`POST agent/follow-ups/`). It is an ordinary open opportunity owned by that employee (`source_channel = other`, kind enquiry, product interest or order request, no originating call), so it appears in their follow-up list and preview dialling. The server takes the number from the customer's primary active phone; a customer without a phone can still be followed up. The customer must be active. There is at most one open follow-up per employee and customer: a transaction-level advisory lock per (employee, customer) makes this hold under concurrent requests, and a second request is refused (409 `follow_up_exists`). Scheduling, rescheduling and completing are audited (`calls.follow_up_scheduled`, `calls.follow_up_rescheduled`, `calls.follow_up_completed`).
- **One open follow-up per employee and customer, on every path (2026-12-18).** All paths take the same transaction-level lock per (employee, customer). Profile scheduling refuses a second follow-up (`follow_up_exists`). A call outcome cannot be refused for it: when the outcome sets a follow-up time and the agent already has an open follow-up for the same CRM customer, that earlier follow-up is marked done (the call was the contact it asked for; audited with the call) and the new time is kept on the new opportunity. Nothing is deleted. Retried outcomes and outcomes without a CRM customer supersede nothing. Older data with several open follow-ups stays as it is (each can be completed, moved or cancelled).
- **Supervision by Super Admins (G-2, 2026-12-18; no new role).** `calls.view_operations` (Super Admin) sees every employee's open follow-ups (counts: overdue, due later today on the Cairo calendar day, upcoming; filter by employee) and every open or reserved callback, on the page "Follow-ups and callbacks". A follow-up can be reassigned to another active employee who handles calls (refused if the owner changed meanwhile or if the new owner already has an open follow-up for the customer), rescheduled (same time rules), or cancelled with a required reason (due time cleared; the opportunity stays open; the time, owner and reason stay in the audit trail). A callback can be returned to the open list or cancelled with a reason, never during a call attempt. Every action is audited (`calls.follow_up_reassigned`, `calls.follow_up_rescheduled`, `calls.follow_up_cancelled`, `calls.callback_released`, `calls.callback_cancelled`).
- **Follow-up times (2026-12-18).** Every follow-up time (call outcome, reschedule, profile) must not be in the past (two-minute grace for submission) and at most 366 days ahead (400 `follow_up_in_past`, `follow_up_too_far`). A retried call outcome is never refused for a time that has since passed. Times are instants: the screens convert the entered wall-clock time from Africa/Cairo (summer time included; a repeated October hour is its first occurrence), whatever the computer's own time-zone setting; a time sent without an offset is read in Africa/Cairo.
- Only preview dialling exists (`dialing_mode = "preview"`; any other value is refused). There are no campaigns, predictive or bulk dialling.

### 7.8 Configuration (`settings.CALL_CENTER`, env `FTEC_CC_*`)
| Setting | Default |
|---|---|
| `max_concurrent_calls` | 3 |
| `queue_max_wait_seconds` | 300 |
| `queue_max_length` | 20 |
| `offer_timeout_seconds` | 30 |
| `wrap_up_seconds` | 60 |
| `wrap_up_after_unanswered` | false |
| `wrap_up_ends_on_outcome` | true |
| `routing_requires_ready_device` | false |
| `callback_auto_create` | true |
| `callback_reservation_seconds` | 300 |
| `dialing_mode` | `preview` |

The one-active-call-per-agent rule is a database constraint, not a setting.

### 7.9 Test-call separation
Calls whose provider is `simulated` are **test calls**. They are flagged in every API payload and excluded by default from analytics. Callbacks and opportunities created from them are marked as test records. Business rules are identical for test calls and real calls.

## 8. Security implications
**Provider events:**
- `POST /api/v1/telephony/providers/<code>/events/` returns 404 unless the active adapter supports webhooks **and** `FTEC_TELEPHONY_WEBHOOK_SECRET` is set.
- Verification uses a constant-time HMAC check over a timestamp plus the body, with a 300 s replay window and a one-time signature cache.
- Bodies are limited to 64 KiB, the endpoint is throttled, and a duplicate event id has no effect.
- Rejections return no detail.
- The concrete signature scheme belongs to the provider adapter. The generic HMAC helper is the default, not a claim about any provider.

**WebSocket hints** carry no data. Every refresh goes back through the authorised REST API.

**Diagnostics** are limited to MFA-verified Super Admins and never show secrets, connection strings or customer data.

## 9. Performance implications
- One short transaction per assignment.
- Partial indexes cover queued calls (by arrival), open offers and open callbacks.
- Maintenance is throttled to every 5 s per process.

## 10. Maintainability and scalability implications
- Routing selection and the lifecycle plans are pure functions, unit-tested offline.
- A provider-run ACD can be supported later by an adapter flag without changing agent-facing behaviour.

## 11. Related BRDs
B038, B003, B005, B019, B020, B021, B022, B023, B024, B026, B031, B036.

## 12. Related TDRs
T011, T021, T020, T009, T010, T022, T023, T026.

## 13. Impacted components
`apps/telephony`, `apps/calls` (lifecycle, models, services, dispatch, transfers, callbacks, maintenance, realtime, analytics, diagnostics, API), `apps/presence`, `apps/leads`, `apps/customer_directory` (new), `config` (settings, urls, routing, celery), the frontend (workspace, media, live updates, overview, diagnostics, analytics), and the Engineering documents.

## 14. Risks and limitations
- **Database behaviour is unverified.** Database-backed tests (concurrency, constraints, advisory lock, `SKIP LOCKED`) remain **BLOCKED**: there is no isolated test database, and creating a Neon branch needs approval. Offline tests cover the pure rules and the API layer with mocks only.
- **Real-time and worker paths** need cloud Redis (B017). Without it, the polling and request-triggered fallbacks apply.
- **Interim defaults** (§7.8) were set by the owner and must be confirmed against the provider contract (B019 capacity).

## 15. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-14 | Created and implemented | Owner prompt "Pre-Telecom Integration Implementation" and clarification "Real Production System". |
| 2026-12-14 | Revised: production telephony safety, connection state, preview dialling | Owner prompt "Continue Real Application Development" §1–§2: production requires an explicitly configured real provider (registry rules, check `telephony.E001`; development/test default to the test adapter); cached provider health (`apps.telephony.status`) refuses call operations while unreachable (503 `telephony_unavailable`); failed provider commands correct the call record; preview dialling chooses the next record (`calls.preview`, `POST agent/preview/next/`) and never dials. No migration. |
| 2026-12-14 | Revised: production start-up without a provider | Owner prompt "Final Pre-Deployment Preparation" §1: production starts and operates without a telephone provider. `config.settings.production` defaults `FTEC_TELEPHONY_PROVIDER` to `none`: telephony reports "Not configured", every call operation is refused (503 `telephony_not_configured`), all other functions work. The test adapter stays refused in production (`telephony.E001`). Previous (same day): production required a real provider and refused `none`. Verified against the Neon database with production settings (rolled-back transaction). No migration. |
| 2026-12-18 | Revised: paging of operational lists | Previous: the agent's callbacks and follow-ups, recordings and the quality lists returned at most 50–200 rows with no way to see more. Now: `page`/`page_size` (≤ 100) with `count` on these lists (earlier clients keep working); filters of the operations pages kept in the address. No migration. Source: owner prompt "Proceed with the following explicitly approved remaining improvements" (2026-12-18) |
| 2026-12-18 | Revised: supervision of follow-ups and callbacks (G-2); one open follow-up per employee and customer on every path (§7.7) | Previous (same day): Super Admins saw only a count of open callbacks and could not see, move or cancel follow-ups or callbacks; the one-open-follow-up rule applied to profile scheduling only, so a call outcome could give an agent a second open follow-up for the same customer. Now: the operations page and endpoints above, using the existing Super Admin role (no Supervisor role); the shared lock and the superseding rule for call outcomes. No migration; no record deleted. Source: owner prompt "Proceed with the remaining approved improvements, including G-2" (2026-12-18) |
| 2026-12-18 | Revised: follow-ups without a call; follow-up time rules (§7.7) | Previous: follow-ups were created only from a call outcome; a due time in the past was accepted; the screens converted the entered time with the computer's time zone (wrong on computers not set to Cairo time); reschedule and completion were not audited. Now: follow-ups can be scheduled from the customer profile (one open per employee and customer, number taken by the server, audited); due times are validated (not past, at most 366 days ahead); entry is always Cairo time; reschedule and completion are audited. No migration (the opportunity model already allowed opportunities without a call). Source: owner prompt "Proceed with your suggested fixes: D-01, D-02, D-03, and G-1" (2026-12-18), following the CRM functional acceptance report |
| 2026-12-18 | Revised: analytics definitions (O-04) | `offered` counted consultation legs; averages divided by handled calls still in progress; abandoned transfer legs were counted nowhere | Consultation legs excluded from every agent measure; averages over ended handled calls (`handled_in_progress` shown); `offers_abandoned` per agent and `queue.transfers_abandoned`. No migration | Owner prompt "Final Remediation and Deployment Readiness" |
