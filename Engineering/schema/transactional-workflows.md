# Transactional workflows

The transaction boundaries, locks, idempotency keys and post-commit work for every workflow in the database design. These are rules for later phases, written down now so the schema supports them.

Governing: [T020](../../TDR/T020-transactional-integrity-idempotency-and-asynchronous-processing.md) (**Accepted and implemented 2026-12-12**), [T006](../../TDR/T006-database-architecture-postgresql.md), [T010](../../TDR/T010-background-processing-celery.md), [T009](../../TDR/T009-real-time-communication-django-channels.md), [T011](../../TDR/T011-telephony-integration-boundary-provider-neutral.md), [T013](../../TDR/T013-ai-processing-boundary-speech-to-text-llm.md). Conventions: [database.md §17–§21](../database.md#17-transaction-boundaries).

Last updated: 2026-12-12

> **Status (2026-12-12):** T020 was **accepted** and is in force.
> - Workflows 3.1–3.4 (account creation and invitation, activation, role change, suspension and reactivation) and 3.12 (audit) are **🟢 implemented** in `backend/apps/accounts/services.py`.
> - Differences from the design: delivery is manual (B012 option C), so no Celery task runs after an invitation. The raw link is returned to the Super Admin once. Session revocation deletes `django_session` rows inside the same transaction.
> - Workflows 3.5–3.11 remain 🟡/🔴 with their phases.

## 1. Rules applied by every workflow
| # | Rule | Why |
|---|---|---|
| R1 | One use case = one `services` function = one `transaction.atomic()` block. `ATOMIC_REQUESTS` stays off. | Views stay thin (T003); the boundary is visible in one place. |
| R2 | **No external I/O inside a transaction**: no telephony, AI, email, storage or HTTP calls. | A slow provider would hold row locks and a pooled Neon connection. A rollback cannot undo an email or a provider command. |
| R3 | Side effects (Celery tasks, WebSocket broadcasts, emails) are published with `transaction.on_commit`. | Nothing is announced that was then rolled back. |
| R4 | The audit event is written in the **same** transaction as the change. | No change without its audit entry, and no audit entry for a change that did not happen. |
| R5 | State transitions lock the row (`select_for_update`), re-read it, validate against the transition table, then write. Lock order: parent before child (Call → CallEvent/Leg; Customer → CustomerPhone). | Serialises concurrent events; avoids deadlocks. |
| R6 | Unique constraints are the final arbiter of duplicates. An `IntegrityError` maps to a domain error or an idempotent no-op. | Locks cannot see rows that do not exist yet. |
| R7 | Celery tasks receive IDs only, re-read state, and exit early if the work is done. `acks_late=True`, bounded retries with backoff. | Retries and duplicate deliveries are safe. |
| R8 | Work queues are claimed with `select_for_update(skip_locked=True)`. A sweep job resets claims older than a timeout. | Several workers or agents never take the same item; crashed workers do not block work forever. |
| R9 | Isolation level `READ COMMITTED` (PostgreSQL default). | Sufficient with R5/R6 at this scale (B003). |

**Lost-commit window.** If the process dies after commit but before an `on_commit` callback runs, the task is not enqueued. Every asynchronous workflow therefore keeps its state in a status column (`pending`), and a periodic sweep re-enqueues stale `pending` rows. A transactional outbox table is **not** proposed at this scale (T020 records it as the upgrade path).

## 2. Typical shape

```mermaid
sequenceDiagram
  autonumber
  participant C as Client / provider webhook
  participant V as DRF view
  participant S as Service (transaction.atomic)
  participant DB as Neon PostgreSQL
  participant Q as Celery broker (Redis)
  participant W as Celery worker
  participant X as External provider
  C->>V: request / event
  V->>S: validated input
  S->>DB: BEGIN; SELECT … FOR UPDATE
  S->>DB: validate transition; UPDATE / INSERT (UNIQUE guards)
  S->>DB: INSERT audit_auditevent
  S->>DB: COMMIT
  S-->>Q: on_commit: enqueue task(id)
  V-->>C: 2xx (or 200 no-op for a duplicate)
  Q->>W: deliver task(id)
  W->>DB: short txn: claim row (SKIP LOCKED), mark processing
  W->>X: external call (no transaction open)
  X-->>W: result
  W->>DB: short txn: store result, mark completed, audit
```

## 3. Workflows

### 3.1 Account creation and invitation · Phase 2 · depends on B011 (fixed parts), B012, T005
| Step | Transaction | Detail |
|---|---|---|
| 1 | **T1** | Super Admin creates the user: INSERT `accounts_user` (`is_active=false`, unusable password), INSERT a group membership (role), INSERT an `accounts_invitation` (`token_hash` only; the raw token stays in memory), INSERT an audit event `user.created` + `invitation.issued`. |
| 2 | on_commit | Enqueue `send_invitation(invitation_id, raw_token)`. Because the raw token must reach the worker, the proposal is to pass it in the task message over TLS (`rediss`) and never store it. The alternative, generating the token in the worker, is in Batch 2 decision 3. |
| 3 | outside | Worker sends the email (B012 channel). Failure → bounded retries; a final failure is logged (without the token) and raises an admin notification. The invitation stays pending, and the Super Admin can resend. |

Guards: `UNIQUE(email)` (case-insensitive, implemented) stops duplicate users from a double click. A partial UNIQUE allows one open invitation per user. **Resend** = one transaction: revoke the open invitation, insert a new one, audit.

### 3.2 Account activation (accept invitation)
One transaction:
1. Hash the presented token and `SELECT … FOR UPDATE` the invitation by `token_hash`.
2. Reject it if it is accepted, revoked or expired. The response is the same generic error in every case (no state disclosure).
3. Set the password (Argon2, T004; hashing happens before the transaction opens, because it is CPU-bound).
4. Set `user.is_active=true` and `invitation.accepted_at=now()`.
5. Write the audit event `user.activated`.

A double submit: the second request finds `accepted_at` set under the lock and fails cleanly.

### 3.3 Role change · depends on T005
One transaction:
1. Lock the user row.
2. Replace the group membership.
3. Write the audit event `user.role_changed` (from, to).

on_commit: revoke the user's other sessions (B013), so the new permissions apply at the next request. Guard: the last active Super Admin cannot be demoted. The service counts active Super Admins under the same lock (lock all Super Admin rows in id order).

### 3.4 Suspension / deactivation and reactivation
One transaction:
1. Lock the user.
2. Set `is_active=false`.
3. Revoke open invitations.
4. Mark the user's `UserSession` rows revoked.
5. Force the agent's presence to `offline` (via `presence.services`, same transaction).
6. Reassign or unassign open callback tasks per the B023 rule.
7. Write the audit event.

on_commit: delete the Django session rows and close WebSockets through a channel-layer group message. Same last-Super-Admin guard as 3.3. Reactivation is the reverse, without restoring sessions.

### 3.5 Agent availability (presence) · 🟢 Implemented (Phase 3A, T021) · B022 Open for wrap-up/Away
One transaction per transition (`presence.services`):
1. `SELECT … FOR UPDATE` the `presence_agentpresence` row (created on first use).
2. Validate with `presence.lifecycle`. During a call, a change is refused (`presence_on_call`). Choosing the same state is a no-op.
3. Update `state`, `state_since` and `version`.
4. Insert a `presence_presenceevent`.

The heartbeat (each workspace refresh) is a single conditional UPDATE of `last_heartbeat_at`, at most every 20 s, without a lock. **Lost connectivity**: no refresh for 150 s. The agent's next refresh, or the throttled sweep (at most every 15 s, triggered by workspace and overview refreshes), re-checks under the lock, ends any open call (3.6, reason `agent_disconnected`) and sets Offline (reason `connection_lost`), one agent per transaction. **Sign-out, session revocation, expiry and role change**: `accounts.signals.sessions_ended` → `calls.services.on_sessions_ended`, inside the sign-out transaction in a savepoint (a failure is logged and never blocks the sign-out; the sweep repairs it). It ends the call (`agent_signed_out`) and sets Offline (`sign_out`).

No on_commit work in Phase 3A: there is no WebSocket layer (T009, Redis not provisioned); screens poll. *Still proposed:* on_commit broadcast, a wrap-up expiry task keyed by `(agent_id, version)`, and routing that claims an available agent with `SKIP LOCKED` (B020/B022).

### 3.6 Call state changes · 🟢 Implemented for agent actions and simulated provider events (Phase 3A, T021) · real provider B018 Blocked
**Implemented (`calls.services`).** One transaction per use case:
- *Place call:*
  1. Lock presence.
  2. If `(agent, request_key)` already exists, return that call (idempotent retry).
  3. Check the agent is Available or Busy.
  4. Insert a `ringing` outbound call in a savepoint. An IntegrityError on `calls_call_one_open_per_agent` returns `call_in_progress`.
  5. Insert `initiated`; set presence On a call.
  6. on_commit: `provider.originate` (no-op when simulated).
- *Agent action* (answer, decline, hold, resume, mute, unmute, hang up):
  1. Ownership check: not your call → 404.
  2. Lock presence, then the call.
  3. Plan with `calls.lifecycle`. A repeat is a no-op; an invalid action returns `invalid_call_state` or `call_ended`.
  4. Insert the CallEvent and update the call.
  5. When the call ends, return presence to its previous state in the same transaction.
  6. on_commit: the provider command.
- *Simulated incoming call* (Super Admin):
  1. Lock the chosen agent's presence.
  2. Map the request key to a deterministic `provider_call_id`. A repeat returns the same call.
  3. Require the agent to be connected and Available (`agent_unavailable` otherwise).
  4. Insert a `ringing` inbound call and a `ringing` event; set presence On a call.
  5. Record the audit event (no phone number).
- *Provider event* (simulated customer actions) → `apply_provider_event`, as in 3.7.

*Proposed for the real provider*, per provider event or agent action, one transaction:
1. Upsert the Call by `(provider, provider_call_id)`. This is `get_or_create`; the UNIQUE constraint makes concurrent creation safe.
2. `SELECT … FOR UPDATE` the Call.
3. Insert the CallEvent (3.7).
4. If the transition table allows it, update the status and timestamps. A late or out-of-order event is stored but does not move the state.
5. If the call ended `missed`/`abandoned`, insert a CallbackTask (UNIQUE `missed_call_id`).
6. On a presence effect (answered → `on_call`, ended → `wrap_up`), call `presence.services` in the same transaction.

on_commit: WebSocket broadcast, recording ingest task, and callback notification.

Provider commands (answer, transfer, hang-up) are sent by the adapter **outside** any transaction. Their outcome arrives as a new event.

### 3.7 Duplicate telecom events
Webhook handler:
1. Verify the provider signature (adapter).
2. Normalise the event.
3. Run the 3.6 transaction with `INSERT … ON CONFLICT (provider, provider_event_id) DO NOTHING`. If 0 rows were inserted, **return 200 and stop**, leaving the Call untouched.

Retries from the provider are therefore harmless. If the provider supplies no event ID (B018 unknown), the fallback key is `sha256(provider_call_id + event_type + occurred_at)`.

**Implemented (Phase 3A).** `calls.services.apply_provider_event(event)`:
1. Look up the call by `(provider, provider_call_id)`.
2. Lock presence, then the call.
3. Insert the CallEvent in a savepoint. If UNIQUE `(provider, provider_event_id)` rejects it, return the call unchanged (duplicate).
4. Plan with `plan_provider_event`. A late or out-of-order event is kept with `applied = false` and changes nothing.

Simulated events use deterministic IDs, so a repeated simulation request is also absorbed. The webhook endpoint and signature verification are not built (B018).

### 3.8 Recording metadata · B024 and T012 (storage) Open
1. **T1:** on call end, insert `recordings_recording` (`pending_upload`). UNIQUE `call_id`, so a duplicate is a no-op.
2. on_commit: enqueue `ingest_recording(recording_id)`.
3. **Worker, outside a transaction:** fetch the audio from the provider and upload it to object storage under a deterministic key (`calls/<call_id>/<recording_id>`). Re-uploading after a retry overwrites the same object, which keeps it idempotent.
4. **T2:** lock the row; if it is still `pending_upload`, set `stored` with `storage_key`, checksum and duration.
5. on_commit: enqueue transcription if B026 allows it.

Purge job: T(lock, mark `purged`), then delete the object after commit. A leftover orphan object is found by the reconciliation job.

### 3.9 Transcription · B026 Open (no external AI calls until approved)
1. Worker claim transaction: `SKIP LOCKED` on `status='pending'`, set `processing`, `attempts += 1`.
2. Commit, then call the speech-to-text provider (no transaction open).
3. Result transaction: insert segments (UNIQUE `transcript_id, sequence`), set `completed`.

On error: set `failed` with `error_code`, and retry while `attempts` < max. UNIQUE `(recording_id, model_version)` prevents duplicate transcripts. The stale-`processing` sweep resets crashed claims.

### 3.10 AI analysis · B026 Open
The same pattern as 3.9, keyed by UNIQUE `transcript_id`. The prompt and model versions are stored on the row. No customer data is sent anywhere until B026/B016 are approved.

### 3.11 Shared customer master · 🟢 B035/T022 (2026-12-13)
Implemented as SQL operations in schema `crm` (migration `crm.0002`), used by both the Engagement Center (`apps.crm.services`) and the e-commerce backend; each operation is one short transaction.
- **Registration:** claim the idempotency key (`INSERT … ON CONFLICT DO NOTHING`; concurrent duplicates wait on the unique index, then return the winner's result) → if a website identity is given, take a transaction-scoped advisory lock on it and return its customer if already linked → insert customer, first contacts and link. Never matches on phone or e-mail.
- **Profile edit:** lock the customer (`FOR UPDATE`), compare `version` with the caller's (`CRM04` on mismatch), update; the trigger increments `version` only when something changed.
- **Contacts and addresses:** lock the customer first (parent before child), then clear and set the primary/default flag in the same transaction; partial UNIQUE indexes are the final arbiter. Repeated adds return the existing row.
- **Audit:** triggers write `crm.customer_event` in the same transaction (rolled back together).
- No external I/O inside these transactions; callers store the returned `customer_id` in their own databases afterwards and retry with the same key if that fails.
- **Phone ownership (B036/T023, `crm.0004`):** every phone addition takes a transaction-scoped advisory lock on the normalised number after the customer row lock, and refuses a number owned by another customer (`CRM06`); the partial UNIQUE `crm_contact_phone_unique` is the final arbiter.
- **Guest-checkout resolution (`resolve_customer_by_phone`):** optional idempotency claim → advisory lock on the normalised number → read the owner (return it unchanged) → otherwise insert the customer (stage `lead`) and its unverified primary phone. One short transaction under READ COMMITTED; concurrent requests for one number wait on the lock and then see the winner's customer.
- **Lifecycle:** `advance_lifecycle_stage` locks the customer, moves forward only, and the triggers write `crm.lifecycle_transition` in the same transaction.

### 3.11a Call outcome and lead capture · 🟢 B036/T023 (2026-12-13)
`calls.services.record_call_outcome`, one `transaction.atomic()` block:
1. Validate the request against the outcome rules (pure, before any query); check ownership (another agent's call → 404).
2. Lock the call row (`FOR UPDATE`). An existing outcome: same code → return it (retry); different → `409 outcome_already_recorded`. A ringing call → `409 outcome_not_available`.
3. Saving outcomes: `crm.resolve_customer_by_phone` on the call's own number (savepoint; key `call:<id>:lead`) → for `wants_to_order`, `crm.advance_lifecycle_stage(prospect)` if the customer is active → `leads.services.open_opportunity` (one per call; partial UNIQUE) → insert the outcome.
   Linking outcomes (general enquiry, not interested): read-only lookup of the number's owner, no creation.
   Close without saving: outcome only.
4. Commit: all of it or nothing. The call row, its events and presence are never written; no presence lock is taken (lock order call → customer → phone, no cycle with the call lifecycle's presence → call order).

### 3.12 Audit
- The audit event is never written by a separate task. It is a row inserted by the same service in the same transaction (R4), so a rolled-back change leaves no audit trace.
- **Failed logins** have no business transaction to join. They are written in their own short transaction by the authentication service.
- The table is append-only: the application role gets INSERT/SELECT only after the role split (database.md §27).

## 4. What is deliberately not proposed
- Distributed transactions, sagas or event sourcing: single database, single application (T002).
- A transactional outbox table: status columns plus sweeps cover the lost-commit window at this scale. Revisit if events must be published to external systems with guarantees.
- `SERIALIZABLE` isolation and advisory locks: row locks plus unique constraints are enough.
