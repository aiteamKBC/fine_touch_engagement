# API Contracts

Last updated: 2026-12-30 (final release readiness: `is_historical_recognition` on sales rows and the sale detail). Earlier: 2026-12-30 (§13: Shopify commerce, B049/T037, implemented locally, not deployed). Earlier: 2026-12-29 (§12: omnichannel messaging, B045–B048/T033–T036, implemented locally, not deployed). Earlier: 2026-12-14 (§5: pre-telecom operations, T025/T026). Governed by:
- [T008](../TDR/T008-api-design-conventions.md) (**Accepted 2026-12-12**)
- [T007](../TDR/T007-validation-strategy.md) (Accepted)
- [T018](../TDR/T018-same-origin-frontend-backend-topology.md) (Accepted)
- [T004](../TDR/T004-authentication-session-cookies-email-login-argon2.md) and [T005](../TDR/T005-authorization-and-roles.md) (Implemented)

> **Implemented:** health (public minimal probe, Super Admin system status, WebSocket), the complete Phase 2 identity and access API (§3), and the Phase 3A operations, presence and simulated-call API (§4, [T021](../TDR/T021-simulated-telephony-presence-and-call-operations.md)). Frontend contracts (Zod): `frontend/src/features/auth/api.ts`, `frontend/src/features/users/api.ts` and `frontend/src/features/calls/api.ts`.

> **Database integration contract (not HTTP).** The shared CRM (B035/T022) exposes no HTTP endpoint. Its cross-application contract is a set of SQL operations in schema `crm` (contract 2.0.0 since 2026-12-13, B036/T023: guest checkout uses `crm.resolve_customer_by_phone`), documented in [integration/shared-crm/README.md](./integration/shared-crm/README.md). The agent endpoints for caller identification and call outcomes (§4.1) were added on 2026-12-13 (B036/T023). Historical sales (B037/T024) have **no** HTTP endpoint; they are imported by a management command and are not exposed to the website.

## 1. Conventions
| Convention | Status |
|---|---|
| Same origin; `/api/v1/` HTTP, `/ws/` WebSocket | 🟢 Implemented |
| JSON only (JSONRenderer/JSONParser; no browsable API) | 🟢 Implemented |
| Session-cookie auth (`ftec_session`, HttpOnly, SameSite=Lax, Secure by default). Unsafe methods require `X-CSRFToken` from the `ftec_csrftoken` cookie, **including the anonymous sign-in and link endpoints** | 🟢 Implemented |
| Default permission `IsAuthenticated` (deny by default); permission classes check permission codenames (T005) | 🟢 Implemented |
| UTC ISO-8601 timestamps; `snake_case` keys; UUID string IDs | 🟢 Implemented |
| Cursor pagination: `{"next", "previous", "results"}`, with `page_size` up to 100 (users, calls) or 200 (audit) | 🟢 Implemented |
| Error envelope `{"error": {"code", "message", "fields"}}`, always `Cache-Control: no-store`. Unexpected errors return `server_error` and never leak internals | 🟢 Implemented |
| Frontend response validation (T007): a successful response that does not match its Zod contract raises `UnexpectedResponseError` (`frontend/src/lib/http.ts`) and is shown as “the server returned information that could not be displayed”, never as a connection failure (added 2026-12-13) | 🟢 Implemented |
| `X-Request-ID` response header (echoes a well-formed request header, otherwise generated); also stored on audit events | 🟢 Implemented |
| Rate limit: scope `auth`, 10 requests/min per client IP, on sign-in, MFA, link, password and logout endpoints → `429 throttled` | 🟢 Implemented (in-process cache until server Redis exists) |
| Authentication responses are `Cache-Control: no-store` | 🟢 Implemented |
| OpenAPI via drf-spectacular | 🟡 Approved but deferred (not installed) |

Error codes used by Phase 2:
- `validation_error` (with `fields`)
- `authentication_failed`: generic; never reveals whether the email exists, is locked or is inactive
- `mfa_failed`, `login_step_expired`
- `invalid_link`: invalid, expired or used
- `weak_password` (fields.password)
- `invalid_current_password`
- `email_taken`, `last_super_admin`, `self_action_forbidden`, `privileged_recovery_forbidden` (403, added 2026-12-12)
- `invitation_not_allowed`, `no_open_invitation`, `already_suspended`, `not_suspended`, `account_not_active`
- `mfa_not_enrolled`, `mfa_not_started`
- `not_authenticated` (403), `permission_denied` (403), `not_found`, `throttled` (429), `server_error`

## 2. Implemented endpoints

### `GET /api/v1/health/` — public minimal probe 🟢
Revised 2026-12-12 (owner request "Restrict System Status Access"). For infrastructure monitoring only: it reports the overall state and nothing else. No authentication, no session lookup, sets no cookies. `Cache-Control: no-store`. `POST` → 405.

| Status | Body |
|---|---|
| 200 | `{"status":"ok"}` |
| 503 | `{"status":"degraded"}` (a dependency is unavailable or not provisioned) |

Reveals no dependency names, check results, versions, times, hostnames, credentials or exception details. The application frontend does not call it.
Tests: `backend/apps/core/tests/test_health.py` (`PublicHealthProbeTests`, `HealthEndpointTests`).

**Superseded body (until 2026-12-12):** the public probe returned the detailed report now served by `GET /api/v1/system/status/`.

### `GET /api/v1/system/status/` — MFA-verified Super Admin 🟢
Added 2026-12-12 (owner request "Restrict System Status Access"). Detailed diagnostics for the System status page. Access: a signed-in Super Admin whose current session completed MFA (`IsMfaVerifiedSuperAdmin`, `apps/accounts/permissions.py`). Anonymous → 403 `not_authenticated`; Agents, accounts without a role, Django native superuser/staff accounts and sessions without completed MFA → 403. `Cache-Control: no-store`.

| Status | Body |
|---|---|
| 200 | `{"status":"ok","checks":{"database":"ok","redis":"ok"},"version":"0.1.0","time":"2026-12-12T10:17:38.885296Z"}` |
| 503 | `{"status":"degraded","checks":{"database":"ok","redis":"unavailable"},"version":"0.1.0","time":"…Z"}` |
| 503 | `{"status":"degraded","checks":{"database":"ok","redis":"not_configured"},…}` (cloud Redis not provisioned yet; current state of the development environment) |
| 403 | error envelope (`not_authenticated` or `permission_denied`) |

Field rules: `status ∈ {ok, degraded}`; each check `∈ {ok, unavailable, not_configured}` (`not_configured` = the cloud service has not been provisioned for this environment; added 2026-12-12, B034); `time` is server UTC (the client renders it in Africa/Cairo). Reveals no hostnames, credentials or exception details.
Frontend contract: `frontend/src/features/health/api.ts` (`healthSchema`, Zod), used only by the Super Admin `/status` page. Tests: `backend/apps/core/tests/test_health.py` (`SystemStatusAccessTests`), `backend/apps/accounts/tests/test_phase2_db.py` (`SystemStatusAccessDbTests`, tag `cloud`), `frontend/src/pages/HomePage.test.tsx`.

### `WS /ws/health/` 🟢
Connectivity check for Channels. Origin must match `ALLOWED_HOSTS`, otherwise the handshake is rejected.

| Client → server | Server → client |
|---|---|
| `{"type":"ping"}` | `{"type":"pong","authenticated":false\|true}` (true when a valid `ftec_session` cookie is presented) |
| anything else | `{"type":"error","code":"unsupported_message"}` |

## 3. Phase 2: identity and access (🟢 implemented 2026-12-12)

### 3.1 Authentication (`/api/v1/auth/…`)
| Method and path | Access | Request | Response |
|---|---|---|---|
| `GET auth/session/` | public | — | `{"state": "anonymous" \| "authenticated" \| "mfa_required" \| "mfa_enrollment_required", "user": CurrentUser \| null}`. Sets the CSRF cookie. |
| `POST auth/login/` | public, CSRF, throttled | `{"email", "password"}` | `{"state", "user"}`. `user` is returned only when `authenticated`. Errors: 401 `authentication_failed` (also while locked; never revealed), 409 `session_limit_reached` (correct password, but the account already has two live sessions; nothing is ended; B013 revision 2026-12-31, checked before MFA), 429 when throttled. Lockout (2026-12-18, SECURITY §3): 5 failures from one source → that source is locked out for 15 min; 20 failures for the account from any source → the account is locked for 15 min. Throttles: per client IP (`FTEC_AUTH_IP_RATE`, default 120/min) and per IP + email (`FTEC_AUTH_ACCOUNT_RATE`, default 10/min). |
| `POST auth/mfa/verify/` | pending MFA step | `{"code"}` or `{"recovery_code"}` | `{"state": "authenticated", "user"}`. Errors: 409 `session_limit_reached` (two other devices completed sign-in meanwhile; the limit is re-checked before the code), 401 `mfa_failed` (5 failures end the attempt and count as a failed sign-in), 401 `login_step_expired` (5 min). |
| `POST auth/mfa/enrollment/` | pending enrollment step | `{}` | `{"secret", "provisioning_uri", "qr_svg"}`. `qr_svg` (added 2026-12-12) is the provisioning URI as an SVG QR code rendered on the server. Shown once; restarting replaces the unconfirmed secret. |
| `POST auth/mfa/enrollment/confirm/` | pending enrollment step | `{"code"}` | `{"state": "authenticated", "user", "recovery_codes": [10]}`. Codes are shown once. 409 `session_limit_reached` as for `mfa/verify/`. |
| `POST auth/mfa/recovery-codes/` | signed in | `{"code"}` (current TOTP) | `{"recovery_codes": [10]}`. Previous codes are revoked. |
| `POST auth/logout/` | any | — | 204. Ends only this session; another device stays signed in (B013 revision 2026-12-31). |
| `GET auth/me/` | signed in | — | `CurrentUser` |
| `PATCH auth/me/` | signed in | `{"preferred_language": "ar" \| "en"}` | `CurrentUser` |
| `POST auth/password/change/` | signed in | `{"current_password", "new_password"}` | 204. Other sessions (another device) are revoked; the current session continues. |
| `POST auth/invitations/inspect/` | public, CSRF | `{"token"}` | `{"email", "full_name"}`, or 400 `invalid_link` |
| `POST auth/invitations/accept/` | public, CSRF | `{"token", "password"}` | `{"email"}`. Activates the account. Does not sign the user in. |
| `POST auth/password-reset/inspect/` | public, CSRF | `{"token"}` | `{"email", "full_name"}` |
| `POST auth/password-reset/complete/` | public, CSRF | `{"token", "password"}` | `{"email"}`. Revokes every session and clears the lockout. |

`CurrentUser` = `{"id", "email", "full_name", "role": "super_admin" | "agent" | null, "preferred_language", "permissions": ["app.codename", …], "mfa_enabled", "last_login"}`.

Tokens are never placed in URLs that reach the server. Links use the fragment (`/activate#token=…`, `/reset-password#token=…`), and the SPA posts the token in the body.

### 3.2 User management (requires `accounts.manage_users`)
| Method and path | Request | Response |
|---|---|---|
| `GET users/?search=&role=&status=&cursor=` | `status` ∈ active, invited, invitation_expired, suspended | Page of `ManagedUser` |
| `POST users/` | `{"email", "full_name", "role", "preferred_language"}` | 201 `{"user": ManagedUserDetail, "invitation": {"path", "expires_at"}}`. The link is shown once. 409 `email_taken`. |
| `GET users/{id}/` | — | `ManagedUserDetail` |
| `PATCH users/{id}/` | `{"full_name"?, "preferred_language"?}` | `ManagedUserDetail` |
| `POST users/{id}/role/` | `{"role"}` | `{"user"}`. 403 `self_action_forbidden`; 409 `last_super_admin`. The user's sessions are revoked. |
| `POST users/{id}/invitation/` | — | `{"user", "invitation": {"path", "expires_at"}}`. Reissue: the previous link is revoked. 409 `invitation_not_allowed`. |
| `DELETE users/{id}/invitation/` | — | `{"user"}`. 409 `no_open_invitation`. |
| `POST users/{id}/suspend/` | — | `{"user"}`. Revokes sessions and open links. 403 self; 409 `last_super_admin` or `already_suspended`. |
| `POST users/{id}/reactivate/` | — | `{"user"}`. 409 `not_suspended`. An account that was never activated returns to the invitation state (inactive) instead of becoming active; issue a new invitation next (2026-12-12). |
| `POST users/{id}/password-reset/` | — | `{"user", "password_reset": {"path", "expires_at"}}` (24 h). 409 `account_not_active`. 403 `privileged_recovery_forbidden` for current or former Super Admins (break-glass only; the refusal is audited, 2026-12-12). |
| `POST users/{id}/mfa/reset/` | — | `{"user"}`. 403 self; 403 `privileged_recovery_forbidden` for current or former Super Admins (2026-12-12; MFA exists only for Super Admins, so in practice MFA recovery is break-glass only); 409 `mfa_not_enrolled`. |
| `POST users/{id}/sessions/revoke/` | — | `{"user", "revoked": n}` |
| `POST users/{id}/unlock/` | — | `{"user"}` |
| `GET users/{id}/audit/` | also requires `audit.view_auditevent` | `{"results": [AuditEvent ×50]}` |

`ManagedUser` = `{"id", "email", "full_name", "role", "status", "preferred_language", "mfa_enabled", "locked", "has_active_session", "last_login", "date_joined"}`. `ManagedUserDetail` adds `suspended_at`, `locked_until`, `invitation` (`{"created_at", "expires_at"}` or null) and `session` (`{"created_at", "last_seen_at", "mfa_verified"}` or null), and `privileged` (boolean, 2026-12-12: password/MFA recovery is break-glass only). The list is ordered by `date_joined` then `id` (stable cursor pagination).

### 3.3 Audit (requires `audit.view_auditevent`)
| Method and path | Query | Response |
|---|---|---|
| `GET audit-events/` | `action` (prefix, e.g. `auth.`, `business.`, `channel_sync.`), `outcome`, `actor`, `user` (UUIDs; anything else → 400 `invalid_filter`, 2026-12-18), `cursor` | Page of `AuditEvent` = `{"id", "occurred_at", "actor": {"id", "email"} \| null, "actor_type", "action", "outcome", "target_type", "target_id", "ip_address", "metadata"}` |

## 4. Phase 3A: operations, presence and simulated calls (🟢 implemented 2026-12-12, [T021](../TDR/T021-simulated-telephony-presence-and-call-operations.md))
Frontend contracts (Zod): `frontend/src/features/calls/api.ts`. Every response is `Cache-Control: no-store`. Phone numbers are accepted with spaces, dashes, dots or brackets, and with a leading `00`; they are stored and returned in E.164 (`^\+[1-9][0-9]{6,14}$`).

### 4.1 Agent workspace (requires `calls.handle_calls`; own data only, always `request.user`)
| Method and path | Request | Response |
|---|---|---|
| `GET agent/workspace/` | — | `{"server_time", "simulation": bool, "presence": Presence, "active_call": Call \| null, "recent_calls": [Call ×5, ended calls]}`. Doubles as the heartbeat: the frontend polls it every 4 s, also in background tabs. |
| `PUT agent/presence/` | `{"state"}` ∈ available, busy, break, offline | `Presence`. 409 `presence_on_call` during a call; 400 `invalid_presence_state`. |
| `GET agent/calls/?direction=&status=&search=&date_from=&date_to=&cursor=&page_size=` | `status` also accepts `missed` = inbound missed **and** declined; `search` matches the digits of the number; dates are Cairo business days (inclusive) | Page of `Call` (25 per page, maximum 100), newest first. Own calls only. |
| `POST agent/calls/` | `{"number", "request_key"?: uuid}` | 201 `Call` (outbound, `ringing`). The same `request_key` returns the same call. 400 `invalid_phone_number`; 409 `presence_not_ready` (not Available or Busy) or `call_in_progress`. |
| `GET agent/calls/{id}/` | — | `CallDetail`; 404 if it is not the caller's call |
| `POST agent/calls/{id}/{action}/` | action ∈ answer, decline, hold, resume, mute, unmute, hangup | `Call`. A repeat of an action already applied is a no-op (200). 409 `invalid_call_state` or `call_ended`; 404 not own call or unknown action. |
| `POST agent/calls/{id}/simulate/{event}/` | event ∈ answered, no_answer, hangup, abandoned. Simulation mode and simulated calls only. | `Call`. 409 `invalid_call_state` when the event does not fit the call's state; 404 when simulation is disabled or it is not the caller's call. |
| `GET agent/calls/{id}/customer/` (B036) | — | `CallerIdentification`. Read-only lookup of the call's number in the shared CRM; an unknown caller is `identified: false` and **no customer is created**. 404 if it is not the caller's call. |
| `GET agent/calls/{id}/outcome/` (B036) | — | `{"outcome": CallOutcome or null}`; 404 if it is not the caller's call. |
| `POST agent/calls/{id}/outcome/` (B036) | `{"outcome", "full_name"?, "preferred_language"?: "", ar or en, "interest_summary"? (≤ 500), "follow_up_due_at"?: ts, "note"? (≤ 2000)}`. `outcome` ∈ interested, follow_up_required, wants_to_order, general_enquiry, not_interested, closed_without_saving. `full_name`, `interest_summary` and `follow_up_due_at` only with the first three. | 201 `{"outcome": CallOutcome}`; 200 when the same outcome was already recorded (retry). 400 `invalid_choice`, `not_allowed_for_outcome`, `number_required`, `required` (`fields.full_name`: needed to create a new customer), `too_long`, `follow_up_in_past`, `follow_up_too_far` (2026-12-18; never on a retry of a recorded outcome); 409 `outcome_not_available` (call still ringing), `outcome_already_recorded` (a different outcome exists); 404 not own call. The three saving outcomes resolve the caller's number in the shared CRM (an existing customer is kept unchanged; an unknown caller is created as a lead) and open an opportunity owned by the agent; `wants_to_order` also qualifies an active customer as prospect. The call record is never changed. |

### 4.2 Operations (requires `calls.view_operations`; Super Admin)
| Method and path | Request | Response |
|---|---|---|
| `GET operations/overview/` | — | `Overview` (below). Polled every 10 s. |
| `GET operations/calls/?direction=&status=&search=&agent=&date_from=&date_to=&cursor=` | as 4.1, plus `agent` (uuid) | Page of `Call` with `agent`. All calls. |
| `GET operations/calls/{id}/` | — | `CallDetail` |
| `POST operations/simulation/incoming-calls/` | `{"agent_id", "number", "request_key": uuid}`. Also requires `calls.run_simulation`. | 201 `Call` (inbound, `ringing`, presented to that agent). The same `request_key` returns the same call. 409 `agent_unavailable` (the agent is not connected and Available); 404 unknown agent, or simulation disabled. Audited as `calls.simulated_incoming_call` (agent id and `simulated: true`; never the number). |
| `POST operations/simulation/calls/{id}/{event}/` | event ∈ answered, no_answer, hangup, abandoned. Also requires `calls.run_simulation`. | `Call`; 409 `invalid_call_state`; 404 when disabled |

### 4.3 Shapes
- `Presence` = `{"state": offline|available|busy|break|on_call, "since": ts | null}`. The *effective* state is returned: an agent with no workspace refresh for 150 s is reported `offline`, with `since: null`.
- `Call`:
  - Fields: `{"id", "direction": inbound|outbound, "status", "remote_number", "agent": {"id", "full_name"} | null, "started_at", "answered_at", "ended_at", "end_reason", "on_hold", "muted", "simulated": bool, "total_seconds": int, "talk_seconds": int | null}`.
  - `status` ∈ ringing, in_progress, completed, missed, declined, no_answer, cancelled, failed.
  - `end_reason` is `""` while the call is open.
  - `agent` is null in the agent's own endpoints.
  - Durations: total = end − start; talk = end − answer. Both are computed against the server time while the call is open.
  - `talk_seconds` is **null until the call is answered**: while a call rings, and for calls never answered (missed, declined, no answer, cancelled). Clients must accept null and show it as “no talk time”. (Clarified 2026-12-13: an earlier version of this line said 0, which did not match the implemented backend and caused the frontend to reject ringing calls.)
- `CallerIdentification` = `{"identified": bool, "customer": {"id", "display_name", "customer_type", "lifecycle_stage": lead|prospect|customer|repeat_customer, "status": active|archived|merged, "preferred_language"} | null}`. Deliberately no contact details, addresses, orders or payment data: a number match is not proof of identity.
- `CallOutcome` = `{"id", "call_id", "outcome", "customer_id": uuid | null, "customer_created": bool, "opportunity_id": uuid | null, "note", "recorded_at"}`.
- `CallDetail` = `Call` + `{"initiated_by": person | null, "events": [{"id", "event_type", "source": provider|agent|system, "occurred_at", "actor": person | null, "applied": bool}]}`.
- `Overview`:
  - Fields: `{"server_time", "day_start", "simulation", "agents", "calls", "agent_rows", "live_calls": [Call], "recent_calls": [Call ×8]}`.
  - `agents` = `{"total", "available", "busy", "on_call", "on_break", "offline"}`, counting active users with `calls.handle_calls` by effective state.
  - `calls` = `{"incoming", "outgoing", "active", "completed", "missed", "average_talk_seconds": int | null}`. These are today's figures since `day_start` (00:00 Cairo). `missed` = inbound missed + declined. `active` = all calls open now. The average covers today's completed calls.
  - `agent_rows`: `[{"id", "full_name", "state", "state_since", "connection_lost", "current_call": Call | null, "calls_today", "last_call_at"}]`.

Error codes added on 2026-12-13 (B036): `not_allowed_for_outcome`, `number_required` (400), `outcome_not_available`, `outcome_already_recorded` (409); CRM codes passed through: `required`, `too_long`, `invalid_choice`, `invalid_phone` (400), `phone_belongs_to_another_customer`, `idempotency_conflict` (409).

Error codes added in Phase 3A: `invalid_phone_number` (400, `fields.number`), `invalid_presence_state` (400), `presence_on_call`, `presence_not_ready`, `agent_unavailable`, `call_in_progress`, `invalid_call_state`, `call_ended` (all 409).

## 5. Pre-telecom operations (🟢 implemented 2026-12-14, [T025](../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md), [T026](../TDR/T026-recording-processing-and-quality-evaluation-foundation.md))
Frontend contracts (Zod): `frontend/src/features/calls/api.ts` and `frontend/src/features/operations/api.ts`. Every response is `Cache-Control: no-store`. This section **revises** §4 where they differ (marked "changed").

### 5.1 Agent workspace additions (requires `calls.handle_calls`; own data only)
| Method and path | Request | Response |
|---|---|---|
| `GET agent/workspace/` (changed) | — | §4.1 fields plus `"telephony": {"configured": bool, "test_mode": bool}`, `"settings": {"wrap_up_seconds", "offer_timeout_seconds", "dialing_mode"}`; `active_call` is an `ActiveCall` (below). |
| `POST agent/presence/ready/` | `{}` | `Presence`. Ends after-call work now. 409 `not_in_wrap_up`. |
| `PUT agent/devices/` | `{"status"}` ∈ ready, no_permission, no_microphone, unsupported, error | `Presence`. The browser's audio-check result; no audio is sent. |
| `POST agent/calls/` (changed) | Exactly one of `{"number"}`, `{"callback_id"}` or `{"follow_up_id"}`, plus `"request_key"?: uuid` | 201 `Call`. Callback and follow-up calls take the number from their record (preview dialling). 400 when none or more than one source is given; 409 `wrap_up_in_progress`, `presence_not_ready`, `call_in_progress`, `callback_unavailable`, `capacity_reached`; 503 `telephony_not_configured`. |
| `POST agent/calls/{id}/{action}/` (changed) | action ∈ answer, decline, hold, resume, mute, unmute, hangup | `Call`. **Decline returns an inbound call to the queue** (it no longer ends it). |
| `POST agent/calls/{id}/dtmf/` | `{"digits"}` matching `[0-9*#]{1,32}` | `Call`. Connected and not on hold only. Only the digit count is recorded. 400 `invalid_digits`; 409 `invalid_call_state`. |
| `GET agent/transfer-targets/` | — | `{"targets": [{"id", "full_name", "state", "available": bool}]}`: other active agents. |
| `POST agent/calls/{id}/transfer/` | `{"target_agent_id": uuid, "mode": "blind" \| "attended"}` | `{"call": ActiveCall \| null}`. Blind: the caller is handed over and this leg ends (`transferred`). Attended: the caller is held and a consultation rings at the colleague. 409 `transfer_not_allowed`, `transfer_target_unavailable`. |
| `POST agent/calls/{id}/transfer/{step}/` | step ∈ complete, cancel | `{"call": ActiveCall \| null}`. 409 `no_transfer_in_progress`, `transfer_not_ready` (colleague has not answered). |
| `GET agent/calls/{id}/customer/` (changed) | — | `CallerIdentification` (below). Read-only; never creates a customer. |
| `POST agent/calls/{id}/outcome/` (changed) | as §4.1 | `{"outcome": CallOutcome}` (below). Saving ends after-call work when `wrap_up_ends_on_outcome` is on. An unavailable customer directory never loses a lead: it is kept with registration `pending`. |
| `GET agent/callbacks/` | `page`, `page_size` (2026-12-18; default 25, ≤ 100) | `{"callbacks": [Callback], "count", "page", "page_size"}`: open callbacks and the agent's own reservation. |
| `POST agent/callbacks/{id}/{action}/` | action ∈ reserve, release, close; `close` takes `{"resolved": bool}` | `Callback`. 409 `callback_unavailable`, `callback_reservation_exists` (one reservation per agent). |
| `GET agent/follow-ups/` | `customer`? (UUID, query); `page`, `page_size` (2026-12-18) | `{"follow_ups": [FollowUp], "count", "page", "page_size"}`: the agent's open opportunities with a due date, most urgent first; with `customer`, only that customer's. 400 for an invalid `customer`. |
| `POST agent/follow-ups/` (2026-12-18) | `{"customer_id": uuid, "due_at": ts, "kind"?: enquiry (default) \| product_interest \| order_request, "interest_summary"? (≤ 500)}`. Needs `calls.handle_calls` **and** `business.view_customers`. | 201 `FollowUp`: a follow-up scheduled from the customer profile without a call, owned by the caller. The number is the customer's primary active phone, taken by the server (never from the request; empty when the customer has none). 400 `follow_up_in_past`, `follow_up_too_far`, `invalid_choice`, `too_long`; 404 unknown customer; 409 `customer_not_active` (archived or merged), `follow_up_exists` (`fields.follow_up_id`: the caller's open follow-up of this customer, to reschedule instead). Audited `calls.follow_up_scheduled`. |
| `POST agent/follow-ups/{id}/{action}/` | action ∈ schedule (`{"due_at": ts}`), done (`{}`) | `FollowUp`. schedule: 400 `follow_up_in_past`, `follow_up_too_far`; audited `calls.follow_up_rescheduled`. done: idempotent; audited `calls.follow_up_completed` once. 409 `follow_up_not_open`; 404 not own. |
| `GET agent/evaluations/` | — | The agent's own **submitted** quality evaluations. |
| `POST agent/calls/{id}/simulate/{event}/` (changed) | event ∈ answered, no_answer, busy, failed, hangup, abandoned (each only when it fits the call). Test calls only. | `Call`. 404 unless the test adapter is active. |

### 5.2 Operations additions (requires `calls.view_operations` unless stated)
| Method and path | Request | Response |
|---|---|---|
| `GET operations/overview/` (changed) | — | §4.2 `Overview` plus `telephony`, `settings` (`max_concurrent_calls`, `queue_max_length`, `wrap_up_seconds`), `queued_calls: [Call]`; `agents.wrap_up`; `calls.queued`, `calls.test_calls_today`, `calls.open_callbacks`; `agent_rows[]` gain `wrap_up_until` and `device_status`. Test calls are excluded from today's figures. |
| `GET operations/analytics/?date_from=&date_to=&include_test=` | dates `YYYY-MM-DD` (Cairo business days), at most 92 days; `include_test` default false | `{"date_from", "date_to", "include_test", "agents": [per-agent offered, handled, missed offers, outbound, talk and handling averages, leads, quality], "queue": {"arrived", "answered", "abandoned", "queue_timeout", "capacity_exceeded", "average_wait_seconds", "longest_wait_seconds", "service_level_percent", "service_level_seconds"}, "callbacks": {…}}`. 400 `invalid_range`. |
| `GET operations/diagnostics/` | **MFA-verified Super Admin** | Telephony adapter and health, event-intake state and counters, routing and queue state, platform services (real-time, worker, last maintenance), customer directory, recording/storage/engine switches, call-centre settings. Never secrets, connection strings, numbers or customer data (only `secret_configured: bool`). |
| `GET operations/agents/` (2026-12-18) | — | `{"agents": [{"id", "full_name"}]}`: active employees who handle calls (follow-up owners). |
| `GET operations/follow-ups/` (2026-12-18, G-2) | query `owner`? (UUID), `state` ∈ all (default), overdue, today, upcoming; `page`, `page_size` (≤ 100, default 25) | `{"count", "page", "page_size", "results": [TeamFollowUp], "counts": {"overdue", "today", "upcoming", "all"}}`: every employee's open follow-ups, most urgent first. overdue = due before now; today = due later on the current Cairo calendar day; upcoming = a later day. Counts follow the `owner` filter. Test follow-ups only while the test adapter is active. 400 for invalid filters. |
| `POST operations/follow-ups/{id}/{action}/` (2026-12-18, G-2) | `reassign` `{"owner_id", "expected_owner_id", "reason"? (≤ 500)}`; `schedule` `{"due_at": ts}`; `cancel` `{"reason"}` (required, ≤ 500) | `TeamFollowUp`. reassign: 400 `owner_not_eligible` (not an active employee who handles calls), 409 `follow_up_changed` (owner is no longer `expected_owner_id`), `follow_up_exists` (the new owner already has an open follow-up for this customer; `fields.follow_up_id`); a reassignment to the current owner changes nothing. schedule: 400 `follow_up_in_past`, `follow_up_too_far`; the owner is unchanged. cancel: 400 `reason_required`; the follow-up leaves every list (due time cleared, opportunity stays open; the previous time, owner and reason are kept in the audit trail). All: 409 `follow_up_not_open`, 404 unknown. Audited `calls.follow_up_reassigned`, `calls.follow_up_rescheduled` (`origin: supervision`), `calls.follow_up_cancelled`. |
| `GET operations/callbacks/` (2026-12-18, G-2) | query `state` ∈ active (default: open and reserved), open, reserved; `page`, `page_size` | `{"count", "page", "page_size", "results": [TeamCallback], "counts": {"open", "reserved"}}`, oldest first, current mode only (test callbacks only while the test adapter is active). |
| `POST operations/callbacks/{id}/{action}/` (2026-12-18, G-2) | `release` `{}`; `cancel` `{"reason"}` (required, ≤ 500) | `TeamCallback`. release: a reserved callback returns to the open list. cancel: an open or reserved callback is closed as cancelled (`closed_by` = the Super Admin). 409 `callback_unavailable` (wrong status or a call attempt in progress); 400 `reason_required`. Audited `calls.callback_released`, `calls.callback_cancelled`. |
| `GET operations/calls/{id}/` (changed) | — | `CallDetail` plus `"outcome": CallOutcome \| null`. |
| `POST operations/simulation/incoming-calls/` (changed) | `{"number", "request_key": uuid}` (no `agent_id`). Also requires `calls.run_simulation`; test adapter only. | 201 `Call`: the test call enters the queue and is routed like any inbound call (`ringing` with an agent, `queued`, or `missed`/`capacity_exceeded`). |
| `POST operations/simulation/calls/{id}/{event}/` (changed) | event ∈ answered, no_answer, busy, failed, hangup, abandoned | `Call`. |
| `GET operations/calls/{id}/recordings/` | — | `{"capture": {"policy", "storage", "transcription": bool, "summary": bool}, "recordings": [Recording with jobs]}`. Empty while recording is off. |
| `GET operations/recordings/{id}/audio/` | requires `recordings.play_recording` | Audio stream, `no-store`; every attempt on an existing recording is audited (`recordings.playback`). 409 `recording_not_available`. |
| `POST operations/recordings/{id}/processing/` | requires `recordings.manage_processing`; `{"kind": transcription\|summary, "language": ar-EG\|en\|auto}` | 202 job. 409 `processing_unavailable` (no engine approved — always today), `recording_not_available`. |
| `GET quality/scorecard/` | — | The current scorecard version with criteria and weights (`v1`, proposed). |
| `GET/PUT operations/calls/{id}/evaluations/` | PUT also requires `quality.evaluate_calls`; `{"scores": {criterion: score}, "comment", "submit": bool}` | Evaluations of the call. 400 `invalid_scores`; 400 `self_evaluation`; 409 `evaluation_submitted`, `call_not_evaluable`. |

### 5.3 Provider event intake (machine-to-machine)
`POST /api/v1/telephony/providers/{provider_code}/events/`
- **Closed by default:** returns **404** unless the active adapter supports webhooks, its code matches `provider_code`, **and** `FTEC_TELEPHONY_WEBHOOK_SECRET` is set. Today no adapter supports webhooks, so the endpoint is closed in every environment.
- **Authentication:** no session or CSRF. The default verifier (`apps/telephony/webhooks.py`) requires `x-ftec-timestamp` (Unix seconds) and `x-ftec-signature` = hex HMAC-SHA256 of `timestamp + "." + raw body` with the shared secret; constant-time comparison; ±300 s window; each signature accepted once. A real adapter may replace this with the provider's documented scheme (to be confirmed with the provider; none is assumed).
- **Limits:** body ≤ 64 KiB (413 `payload_too_large`); throttle scope `telephony_webhook` (`FTEC_TELEPHONY_WEBHOOK_RATE`, default 600/min).
- **Responses:** 200 `{"received", "applied", "duplicates", "unknown_calls"}`; 401 `webhook_rejected` and 400 `webhook_malformed` with no detail. A repeated provider event id is counted as a duplicate and has no effect (database unique constraint).

### 5.4 Real-time hints
`WS /ws/live/` (session cookie, same origin). On connect the server sends `{"type": "ready"}`; afterwards it sends data-free `{"type": "refresh", "topic"}` hints (`calls`, `presence`, `operations`) after commit, and clients refetch through the REST API. Close codes: **4401** not allowed (no retry), **4503** live updates unavailable (no channel layer: clients keep polling). Clients send `{"type": "ping"}` periodically and receive `{"type": "pong"}`.

### 5.5 Shapes (changed or new)
- `Presence` = `{"state": offline|available|busy|break|on_call|wrap_up, "since", "wrap_up_until": ts|null, "wrap_up_call_id": uuid|null, "device_status": unknown|ready|no_permission|no_microphone|unsupported|error, "device_checked_at": ts|null}`.
- `Call` adds `"leg": customer|transfer|consult, "parent_call_id", "transfer_mode", "queued_at", "offered_at", "callback_id", "follow_up_id"`; `status` adds `queued`; `end_reason` adds `busy`, `queue_timeout`, `capacity_exceeded`, `transferred`, `transfer_cancelled`, `provider_failure`. `simulated: true` marks a **test call**.
- `ActiveCall` = `Call` + `{"transfer": {"call_id", "leg", "mode", "status", "target": person|null} | null, "transferred_from": person|null}`.
- `CallDetail.events[]` adds `"details": {}` with safe keys only (`digit_count`, `mode`, `reason`, `target_agent`, `offer`, `code`); never numbers or keypad digits.
- `CallerIdentification` = `{"identified": bool, "state": identified|unidentified|unavailable|not_checked_test, "customer": {"reference", "display_name", "customer_type", "lifecycle_stage", "status", "preferred_language"} | null}`. **Replaces** `customer.id` with the directory `reference`.
- `CallOutcome` = `{"id", "call_id", "outcome", "customer_reference", "registration": ""|registered|pending|not_registered_test, "customer_created", "opportunity_id", "note", "recorded_at"}`. **Replaces** `customer_id`.
- `Callback` = `{"id", "number", "status": open|reserved|completed|cancelled, "source", "source_call_id", "simulated", "missed_count", "attempt_count", "reserved", "reserved_by_me", "reserved_until", "created_at", "updated_at"}`.
- `TeamFollowUp` = `FollowUp` + `"owner": {"id", "full_name"}`; `TeamCallback` = `Callback` + `"reserved_by": {"id", "full_name"} | null` (2026-12-18).
- **One open follow-up per employee and customer (2026-12-18).** Scheduling from the profile refuses a second one (409 `follow_up_exists`); reassignment refuses one that would give the new owner a second; a call outcome that sets a follow-up time marks the owner's earlier open follow-up for the same CRM customer as done (the call was that contact; audited `calls.follow_up_completed` with `origin: superseded_by_call` and the call), never deleting it. Follow-ups without a CRM customer (pending registration) are not matched.
- `FollowUp` = `{"id", "customer_id" (2026-12-18; null when the opportunity has no CRM customer), "kind", "status", "contact_name", "contact_number", "interest_summary", "registration", "simulated", "origin_call_id", "follow_up_due_at", "follow_up_done_at", "overdue", "created_at"}`.

### 5.6 Additions of 2026-12-14 (second round)
- `telephony` in the workspace and overview gains `"state"` (simulated, not_configured, configured, healthy, unreachable) and `"available": bool`. While `available` is false, `POST agent/calls/`, answer, hold, resume, mute, unmute, DTMF and transfer return **503 `telephony_unavailable`** (or `telephony_not_configured`); decline and hang up stay possible. Diagnostics gain `telephony.available`.
- A provider command that fails after it was accepted corrects the call: a failed originate or answer ends it `failed/provider_failure`; a failed hold, resume, mute or unmute is undone (system `resumed`/`held`/`unmuted`/`muted` event). Connectivity failures mark the service unreachable.
- `POST agent/preview/next/` (`calls.handle_calls`): body `{"skip_callbacks": [uuid], "skip_follow_ups": [uuid]}` → `{"kind": "callback" | "follow_up" | null, "callback": Callback | null, "follow_up": FollowUp | null, "history": [{"id", "direction", "status", "end_reason", "started_at", "simulated", "agent": name | null}]}`. Reserves the chosen callback for the agent; never places a call.
- `GET operations/recordings/?date_from=&date_to=&status=&agent=&include_test=` (`calls.view_operations`) → `{"capture", "recordings": [Recording + "call": {"id", "direction", "status", "started_at", "agent"}]}`, newest first, at most 200.
- `GET operations/recordings/{id}/download/` (`recordings.play_recording`): attachment; audited as `recordings.download` (playback stays `recordings.playback`).
- Recording jobs gain `"result"`: the validated transcript `{"segments": [{"start", "end", "speaker": agent|customer|"", "text"}]}` or summary `{"summary", "key_points", "customer_intent", "sentiment": positive|neutral|negative|mixed|"", "follow_up_actions", "topics"}` — only for users with `recordings.play_recording` and only for succeeded jobs. Engine output that does not validate fails the job (`invalid_engine_result`).
- `GET quality/scorecard/` gains `"approved": bool`. While false, `PUT …/evaluations/` with `submit: true` returns **409 `scorecard_not_approved`**; drafts are accepted.
- **Paging (2026-12-18):** `GET operations/recordings/`, `GET operations/quality/queue/` and `GET operations/quality/evaluations/` accept `page` and `page_size` (default 25, ≤ 100) and add `count`, `page` and `page_size` to their response.
- `GET operations/quality/queue/?include_test=` → `{"calls": [{"id", "direction", "started_at", "answered_at", "ended_at", "simulated", "agent", "my_draft"}]}`: answered, ended calls of the last 30 days without a submitted evaluation (excluding the viewer's own calls).
- `GET operations/quality/evaluations/?agent=&status=&include_test=` → `{"evaluations": [Evaluation + "call"]}`.
- **Draft visibility (O-06, 2026-12-18):** `GET …/calls/{id}/evaluations/` and `GET operations/quality/evaluations/` return submitted evaluations and only the viewer's **own** drafts, whatever the viewer's role; `status=draft` therefore lists only the viewer's drafts. Enforced in `apps.quality.services.visible_to`.
- **Analytics definitions (O-04, 2026-12-18):** internal consultation legs are excluded from every agent measure (`offered` included). New per-agent fields `offers_abandoned` (offers that ended while ringing for the agent because the caller hung up) and `handled_in_progress` (handled calls not ended yet); `average_talk_seconds` and `average_handle_seconds` are over handled calls that have ended. New `queue.transfers_abandoned`: transferred callers who hung up before the colleague answered (not part of `arrived`/`abandoned`, whose customer leg ended as transferred).
- **Recording announcements (O-05, 2026-12-18):** while the capture policy is `off`, a provider `recording_available` event is kept in the call's event history but creates no recording row and fetches no audio (`fetch_and_store` refuses with `recording_not_available`).

Error codes added on 2026-12-14: 400 `invalid_digits`, `invalid_range`, `invalid_scores`; 401 `webhook_rejected`; 400 `webhook_malformed`; 413 `payload_too_large`; 409 `wrap_up_in_progress`, `not_in_wrap_up`, `capacity_reached`, `callback_unavailable`, `callback_reservation_exists`, `transfer_not_allowed`, `transfer_target_unavailable`, `no_transfer_in_progress`, `transfer_not_ready`, `call_changed`, `recording_not_available`, `recording_storage_unavailable`, `processing_unavailable`, `evaluation_submitted`, `call_not_evaluable`; 400 `self_evaluation`; 503 `telephony_not_configured`, `telephony_unavailable`, `customer_directory_unavailable`; 409 `scorecard_not_approved`.

## 6. Business CRM (🟢 implemented 2026-12-15, [B040](../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md), [T028](../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md))
Owner prompt "Integrated CRM Implementation". Prefix `/api/v1/crm/`. Views: `backend/apps/business/api/` (HTTP only); queries: `apps/business/selectors.py` (read-only SQL over schema `unified`); writes: `apps/business/services.py` and `apps/crm/review_services.py`. Frontend contract (Zod): `frontend/src/features/crm/api.ts`. Every response is `Cache-Control: no-store`. Amounts are JSON numbers (exact decimals on the server).

**Permissions** (seeded by `business.0002`; D13). Agent: `business.view_customers`, `business.manage_customers`, `business.view_catalogue`. Super Admin: those plus `business.view_sales`, `business.view_quotes`, `business.view_reports`, `business.review_data`, and `business.confirm_payments` (§6.3; granted by `business.0003`, recorded as applied 2026-12-17) and `business.correct_history` (§6.6; granted by `business.0004`, **prepared, not applied**). Native superuser/staff accounts are refused. Without `view_sales`, every sales or payment amount is removed server-side: the customer list has no sales columns, the profile has no `*_value` fields (also per channel) and no value flags in `incomplete`, the timeline `amount` and the customer orders' `net_amount`, `collected_amount`, `receivable_amount` and summary values are `null`, and the product detail has no `sales` block.

**Global channel parameter.** Every list and figure endpoint accepts `channel` ∈ `""`/`all` (every channel, plus historical sales where relevant, D14), `kent_wnl`, `kent_fine_touch`, and since 2026-12-18 the scopes `websites` (every website, no historical sales; mapped to `source=channels`) and `historical` (historical sales only; mapped to `source=historical`) (§6.6). Anything else → 400 `invalid_channel` (validated against `unified.channel`). Lists also take `page` (≥1), `page_size` (1–100), `q` (≤100 chars) and `sort` (allow-listed per endpoint); a list answers `{"results", "count", "page", "page_size"}`.

| Method and path | Permission | Query / body | Response |
|---|---|---|---|
| `GET channels/` | any business permission | — | `{"channels": [{"code", "name_ar", "name_en"}]}` |
| `GET dashboard/` | view_reports | `channel`, `date_from`, `date_to` | `{"totals": Figures + PaymentFigures, "by_source", "status_breakdown", "monthly", "monthly_undated", "top_products", "product_coverage", "customers", "work", "suspected_related_customers", "data_sources"}` (§6.2) |
| `GET dashboard/buyers/` | view_reports + view_customers | `channel`, `date_from`, `date_to`, `min_purchases` ∈ 1/2, `product` (§6.5), paging | list of `{"customer_id","display_name","lifecycle_stage","status","purchases","value","first_purchase_date","last_purchase_date","sources"}` + `"summary": {"customers","purchases","value","buyers","repeat_buyers"}` (§6.2; values `null` without view_sales) |
| `GET dashboard/product-sales/` | view_sales | `product_ref` (as in `top_products`) or `product` (a `product_key`, §6.5); one is required, else 400 `product_ref_required`; `channel`, dates, paging | order lines of that product in qualifying confirmed sales + `"summary": {"lines","orders","units","value","suspected_test_orders","currency"}` |
| `GET reports/sales/` | view_reports | `channel`, `source` ∈ all/historical/channels, dates, `group` ∈ day/week/month/year | `{"totals", "series", "by_status", "by_source", "by_payment_method" (method lower-cased), "excluded_test_records"}` |
| `GET sales/` | view_sales | `channel`, `source`, dates, `order_status`, `payment_status`, `financial_class` (§6.1), `financial_classes` (comma-separated, each validated), `orders_only`, `receivable` ∈ due/due_or_unverified, `suspected_test` (true/false), `qualifying_only`, `product_ref`, `product`, `identified`, `payment_method` (§6.5), `collection` ∈ completed_collected/refund_review (§6.3), `q`, `include_test`, `sort` | list of `Sale` (+ `financial_class`, `collected_amount`, `verified_collected_amount`, `collection_basis`, `has_refund_record`, `receivable_amount`, `is_register_record`, `is_suspected_test`, `is_qualifying_purchase`, `shipping_amount`) + `"summary": Figures` of every matching record |
| `GET sales/{sale_key}/` | view_sales | `sale_key` = `<source>:<id>` | `{"sale", "lines", "payments", "events", "contact", "identity_review", "financial"}` (`identity_review` = the review on this order, `null` without review_data; `financial` = §6.3 order summary, its `actions` `null` without confirm_payments; payments carry `collected`, `refund_confirmed`, `verification`, `needs_verification`); 404 `not_found` |
| `GET payments/` | view_sales | `channel`, `source`, dates, `kind` ∈ payment/refund, `payment_status`, `basis` ∈ collected/refund_confirmed/net/to_verify, `customer` (UUID; §6.4) | list of `Payment` (+ `amount_basis` ∈ `payment_record`/`order_total_due`; an `order_total_due` row is never collected; + `collected`, `refund_confirmed`, `verification`, `needs_verification`; Kent WNL `PAID` attempts appear as `kent_wnl:attempt:<id>` rows) + `"summary": PaymentFigures` + `"list_totals": {"records","amount" (refunds negative),"without_amount","currency","without_currency","by_currency"}` of every matching record. Since 2026-12-31 (mobile readiness CORE-05, not deployed) `amount` and `currency` are set only when every record has the same known currency (otherwise `null`; an empty list totals 0); `by_currency` = `[{"currency","records","amount","without_amount"}]` per known currency and `without_currency` counts the records without one |
| `GET customers/` | view_customers | `channel`, `q` (name, phone digits, email), `stage`, `status`, `sort` | list of `CustomerRow` (sales columns only with view_sales) |
| `POST customers/` | manage_customers | `{"idempotency_key", "customer_type", "full_name", "organization_name", "preferred_language", "phone", "email"}` | 201 `{"customer_id","created":true}`; 200 `created:false` when the same idempotency key is replayed; a phone or email owned by another customer is refused; 400 validation (`contact_required` without phone or email) |
| `GET customers/{id}/` | view_customers | `channel` (§6.4) | `{"customer", "contacts", "addresses", "channel_identities", "channel_activity", "summary", "lifecycle_check"}` (+ `"test_review_evidence"` with review_data; §6.2); `summary` covers the selected channel |
| `PATCH customers/{id}/` | manage_customers | `{"expected_version", …fields}` | `{"version"}`; 409 `version_conflict` on a stale version |
| `POST customers/{id}/contacts/` | manage_customers | `{"kind": phone\|email, "value", "make_primary"}` | 201 `{"contact_id"}` |
| `POST customers/{id}/contacts/{contact_id}/primary/` (2026-12-18) | manage_customers | `{}` | `{"primary_contact_id"}`; 409 `customer_not_active`, `contact_point_removed`; 404 `contact_point_not_found` (not this customer's) |
| `POST customers/{id}/contacts/{contact_id}/remove/` (2026-12-18) | manage_customers | `{}` | `{"removed": bool, "primary_contact_id"}` (the contact made primary in its place, or null); idempotent; 400 `last_contact` (a customer keeps at least one active contact); 409 `customer_not_active` |
| `POST customers/{id}/archive/`, `POST customers/{id}/restore/` (2026-12-18) | manage_customers + review_data | `{"expected_version", "reason"}` | `{"version"}`; 400 `reason_required`; 409 `version_conflict`, `customer_not_archived` (restore). Audited `business.customer_archived` / `business.customer_restored` with the reason |
| `GET customers/{id}/notes/` (2026-12-18) | view_customers | `page`, `page_size` | `{"available", "count", "page", "page_size", "results": [{"id", "body", "author": {"id", "full_name"}, "created_at", "can_withdraw"}]}` (current notes, newest first; `available: false` until `business.0005` is applied) |
| `POST customers/{id}/notes/` (2026-12-18) | manage_customers | `{"body"` (1–2000), `"request_key"?: uuid}` | 201 note (200 with the first note for a repeated `request_key`); 400 `required`, `too_long`; 409 `notes_unavailable`, `idempotency_conflict`. Audited `business.customer_note_added` (id and length, never the text) |
| `POST customers/{id}/notes/{note_id}/withdraw/` (2026-12-18) | manage_customers (own note) or + review_data (any) | `{"reason"?}` (≤ 500) | `{"id", "withdrawn": true}`; idempotent; 403 `note_not_own`; 409 `notes_unavailable`. Audited `business.customer_note_withdrawn` |
| `GET customers/{id}/history/` (2026-12-18) | view_customers | `page`, `page_size` | page of `{"kind": change\|lifecycle\|staff, "entry_id", "occurred_at", "entity", "action", "operation", "changed_fields": [name], "source_system", "actor_reference", "actor_name", "from_stage", "to_stage", "reason"}`, newest first (field names only, never values) |
| `GET reports/sales/export/`, `GET sales/export/`, `GET payments/export/` (2026-12-18) | view_reports + view_sales (report); view_sales (sales, payments) | the screen's filters + `export_format` ∈ xlsx (default), csv; `lang` ∈ ar, en (default: the user's) | A file (`Content-Disposition: attachment`, `no-store`, `nosniff`): XLSX with a Summary sheet (filters, figures, reconciliation) and detail sheets; CSV with the main table. One read-only snapshot per export. 400 `export_too_large` (> 50,000 rows), invalid options. Audited `business.export` (no data, no search text) |
| `GET customers/export/` (2026-12-18) | view_customers + view_reports; purchase columns only with view_sales | the customer list filters + `export_format`, `lang` | As above (Summary, Customers) |
| `GET customers/{id}/timeline/` | view_customers | `channel`, `entry_type` ∈ sale/quote_request/opportunity/call_outcome, paging | list of `{"occurred_at","entry_type","channel_code","source_system","entry_key","status","amount","is_test"}` (sales, quotation requests, opportunities and call outcomes) |
| `GET customers/{id}/sales/` | view_customers | `channel`, `source`, paging | as `GET sales/` for one customer (test records included); amounts `null` without view_sales |
| `GET products/` | view_catalogue | `channel`, `q`, `status` ∈ active/hidden/deleted/all, `product_type`, `is_set`, `availability`, `linked`, `sort` | list of `ProductRow` + `"facets"` |
| `GET products/{product_key}/` | view_catalogue | — | `{"product", "detail", "variants", "media", "components", "part_of_sets", "master", "suggestions"}` (+ `"sales"` (§6.5 Product 360 summary), `"quote_requests"` with view_sales) |
| `POST products/{product_key}/link/` | review_data | `{"master_product_id"}` or `{"kind","name_ar","name_en","product_code"?}` | 201 `{"master_product_id"}` |
| `GET catalogue/` | view_catalogue | `channel`, `q` | master products plus unlinked listings |
| `GET quotes/` | view_quotes | `channel`, `include_test`, `open_only` (status not WON/LOST), `customer` (UUID; §6.4), `product` (§6.5) | list of `QuoteRow` with `awaiting_assignment` and `assignment` (§6.5a), plus page-level `can_assign` |
| `GET quotes/{quote_key}/` | view_quotes, or handle_calls for the assigned employee (§6.5a) | — | the request, `detail` (contact and structured details), `assignment`, `can_assign` and any open `identity_review` (only with review_data) |
| `POST quotes/{quote_key}/assign/` | view_quotes + calls.view_operations | §6.5a | 200 `{"assignment"}` |
| `POST sales/{sale_key}/collection-verifications/` | view_sales + confirm_payments | §6.3a | 201 (new) or 200 (repeat of the same `request_key`) |
| `POST sales/{sale_key}/collection-verifications/{id}/correct/` | view_sales + confirm_payments | §6.3a | 200 `{"voided","replacement"}` |
| `GET collection-staff/` | confirm_payments | — | `{"employees":[{"id","full_name"}]}` (active employees) |
| `POST sales/{sale_key}/financial-actions/{action}/` | view_sales + confirm_payments | §6.3 | 202 `{"status":"accepted_by_website","website_reference","command"}`; 503 `website_integration_unavailable` (no website API yet: nothing recorded); 409 `action_not_eligible`; 400 `invalid_financial_action` with field codes |
| `GET opportunities/` | view_quotes | `channel`, `customer` (UUID; §6.4) | list of opportunities (+ `follow_up_done_at`) |
| `GET opportunities/{id}/` | view_quotes | `id` (UUID) | §6.5; 404 `opportunity_not_found` |
| `GET payments/{payment_key}/` | view_sales | `payment_key` as listed by `payments/` | §6.5; 404 `payment_not_found` |
| `GET review/identities/` | review_data | `channel`, `status` ∈ open/linked/created/dismissed | reviews with the channel record, candidate customers and (open reviews) `related_customers` sharing a contact |
| `POST review/identities/{id}/{action}/` | review_data | `link` `{"customer_id"}`; `create` `{}`; `dismiss` `{"mark_test", "reason"}` (reason required since 2026-12-18, ≤ 500) | `{"id","status","customer_id"}`; 409 when already decided; dismiss: 400 `reason_required`, audited `business.identity_review_dismissed` (reason, test-record confirmation, channel, record type) |
| `GET review/products/` | review_data | `channel` | proposed master products with their links and evidence signals |
| `POST review/products/{master_id}/decide/` | review_data | `{"confirm": bool}` | `{"decided_links"}`; 409 when already decided |
| `GET/POST review/test-records/` | review_data | POST `{"channel","entity","source_pk","reason"}` | list / 201 `{"id","status"}` |
| `POST review/test-records/{id}/withdraw/` | review_data | `{}` | `{"id","status"}` |
| `GET review/historical/` | review_data | `reason`, paging | the 179 held historical rows (read-only) + `"reasons"` |

Tests: `backend/apps/business/tests/test_api_offline.py`; live read-only checks: `.local/phase4/agent_leak.py` (not committed; see the implementation checkpoint); frontend `frontend/src/pages/Crm.test.tsx`.

### 6.1 Financial figures (2026-12-16)
Rules: [central-crm-financial-reporting.md](./schema/central-crm-financial-reporting.md) (B040 §15). Monetary keys end in `_value` (removed for users without `view_sales`).

| Group | Keys |
|---|---|
| `Figures` (sales, per scope or group) | `orders`, `order_value`, `orders_without_amount`, `register_records`; `confirmed_sales`, `confirmed_sales_value`, `confirmed_without_amount`, `confirmed_shipping_value`, `confirmed_shipping_not_recorded`; `receivables`, `receivables_value`, `receivables_unverified`; `unclassified`(`_value`), `payment_unknown`(`_value`, `_without_amount`), `not_paid`(`_value`), `returns`(`_value`, `_without_amount`), `cancelled`(`_value`), `open_orders`, `open_value`; `without_currency`, `confirmed_without_currency`, `receivables_without_currency`, `currency` (set only when uniform); `order_currencies`, `confirmed_currencies`, `receivables_currencies` (distinct currencies, 2026-12-31); `suspected_test_orders`, `suspected_test_order_value`, `suspected_test_confirmed_sales`, `suspected_test_confirmed_value`, `suspected_test_receivables_value`; `incomplete` |
| `PaymentFigures` | `gross_collections`(`_value`), `collections_without_amount`, `confirmed_refunds`(`_value`), `refunds_without_amount`, `net_collections_value`, `historical_returns`(`_value`), `collections_currency`, `collections_without_currency`, `collections_currencies`, `refunds_without_currency`, `net_currencies` (2026-12-31), `paid_without_verified_amount`, `returned_without_refund_record`(`_value`); `incomplete` |
| `financial_class` | `confirmed`, `open`, `returned`, `cancelled`, `payment_unknown`, `not_paid`, `unclassified`, `register_record` |
| `incomplete` | `{metric: [reason]}`; reasons `amount_missing`, `payment_status_unknown`, `payment_evidence_missing`, `paid_without_verified_amount`, `currency_missing`, `refund_amount_missing`, `returned_without_refund_record`, `historical_returns_unverified`; since 2026-12-31 (CORE-05) `currency_mixed` (the figure adds amounts in more than one currency: never a valid single-currency total) on `order_value`, `confirmed_sales_value`, `receivables_value`, `gross_collections_value`, `net_collections_value`, and `refund_currency_missing` on `net_collections_value` |

Changed on 2026-12-16 (previous → now):
- `collected_value`/`collected_payments` → `gross_collections_value`/`gross_collections`;
- `refunds_value`/`refunds` (which counted ledger return entries) → `confirmed_refunds_value`/`confirmed_refunds` plus `historical_returns`;
- `unclassified` now means "status not decided" only;
- `orders` excludes register records;
- `by_status` rows carry `financial_class` and `without_amount`;
- the dashboard `monthly` rows add `receivables_value`;
- the customer row adds `register_records`;
- the timeline adds `financial_class`.

Tests: `backend/apps/business/tests/test_finance_offline.py`, `frontend/src/features/crm/finance.test.tsx`.

### 6.2 Business dashboard and drill-downs (2026-12-16)
Owner prompt "Business Dashboard — Approved Implementation". Definitions: [B040 §15b](../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md); screen and drawer: [business-dashboard.md](./integration/business-dashboard.md).

- **Qualifying purchase:** `financial_class = confirmed`, a resolved customer, not a suspected test record (confirmed test records are always excluded). It is exact by construction: `confirmed_sales = qualifying_purchases + suspected_test_confirmed_sales + confirmed_unidentified`.
- **New `Figures` keys:** `qualifying_purchases`(`_value`), `confirmed_unidentified`(`_value`), `website_orders`, `website_order_value`, `historical_sales`, `historical_sales_value`.
- **`status_breakdown`:** `{"website"?, "historical"?}`. Each holds `{"orders","value","without_amount","currency","rows"}`, and each row is `{"scope","status","financial_class","source_statuses","orders","value","without_amount","suspected_test_orders","currency","orders_share","value_share"}`. Shares are one-decimal strings of that scope's records (`null` when the scope is empty). Website orders are grouped by unified order status and financial class; historical sales are grouped by financial class. The two scopes are never mixed, and no status is hard-coded.
- **`monthly`** rows add `confirmed_sales`. `monthly_undated` is `{"confirmed_sales","confirmed_sales_value"}` for confirmed sales without a date. The client shows months without data as zero.
- **`top_products`** rows add `orders` and `suspected_test_orders`. They cover qualifying confirmed sales with product lines only; shipping is never included. `product_coverage` is `{"confirmed_sales","with_product_lines","with_product_lines_value","shipping_value","historical_without_lines"}`.
- **`customers`:**
  - `contacts`: all-time, active, every stage, not limited by dates.
  - `leads`, `prospects`, `customers`, `repeat_customers`: lifecycle-stage counts.
  - `buyers`: distinct customers with qualifying purchases in the channel and date range.
  - `repeat_buyers`: buyers with two or more qualifying purchases.
  - `qualifying_purchases`.

  The previous key `total` was removed.
- **`work`:** these are current open items, not limited by dates. Keys: `quote_requests`, `quote_requests_suspected_test`, `identity_reviews`, `identity_reviews_quote_contacts`, `identity_reviews_suspected_test`, `product_suggestions` (proposed master products) and `product_suggestion_links`. `suspected_related_customers` counts customers who share a contact with an open review that involves a suspected test record.
- **`data_sources[]`** adds `automatic_updates_enabled`, `last_update_failed`, `open_conflicts` and `pending_changes`. `pending_changes` is always `null` (not measured outside an update cycle) and is never reported as 0.
- **`customers/{id}/` `lifecycle_check`:** `{"qualifying_purchases","website_qualifying_purchases","supported_stage","consistent","pending_stage","automatic_updates_active"}`. This is what the channel-purchase lifecycle rule would do; it changes nothing (see `crm.0008`, recorded as applied 2026-12-17 with the rule switched off by `FTEC_CRM_CHANNEL_LIFECYCLE_ENABLED`, in [central-crm-master-model.md](./schema/central-crm-master-model.md)). `test_review_evidence` lists the open reviews involving suspected test records that share a contact with this customer.
- **Drill-down rule:** every drawer list is read with the same rules and filters as the figure it opens from. Its count and total come from the backend `summary` / `list_totals` of every matching record, never from the visible page.

Tests: `backend/apps/business/tests/test_dashboard_offline.py`, `frontend/src/pages/CrmDashboard.test.tsx` and `frontend/src/components/SideDrawer.test.tsx`. Live read-only reconciliation: `.local/dashboard_impl/reconcile.py` (not committed).

### 6.3 Payment, collection and refund workflow (2026-12-17)
Owner prompt "Implement Payment & Collection Workflow and Business Dashboard Improvements". Workflow, rules and the website-team requirements: [payment-collection-workflow.md](./integration/payment-collection-workflow.md); definitions: [B040 §15c](../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md).

- **New `Figures` keys:**
  - `completed_collected`(`_value`), money recorded as collected for completed (confirmed) sales, split by evidence: `completed_collected_verified`(`_value`), `completed_collected_ledger`(`_value`), `completed_collected_unverified`(`_value`), plus `completed_collected_unknown` (paid without a verified amount);
  - `collected_records`, `collected_value` (every class; the drill-down total for `collection=` lists).
- **New `PaymentFigures` keys:**
  - `gross_verified`(`_value`), `gross_ledger`(`_value`), `gross_unverified`(`_value`);
  - `payments_to_verify`, `payments_to_verify_value` (amounts of payment rows only), `payments_to_verify_without_amount` (Kent WNL orders flagged paid without a `PAID` attempt).
- **Dashboard `totals`** adds `collection_rate` (one-decimal string; `null` without completed-sales value) and `average_completed_value` (`null` without a completed sale with an amount). **`work`** adds `quote_requests_open`.
- **New `incomplete` reason:** `includes_unverified_records` (on `completed_collected_value`, `collection_rate`, `gross_collections_value`, `net_collections_value`).
- **Drill filters:**
  - `GET sales/?collection=completed_collected`: confirmed with collected > 0;
  - `collection=refund_review`: returned, collected > 0, no refund record;
  - `GET payments/?basis=to_verify` (`list_totals.amount` excludes the rows without an amount);
  - `GET quotes/?open_only=true`.
- **Sale detail `financial`:**
  - amounts and statuses: `order_amount`, `currency`, `financial_class`, `order_status`, `source_order_status`, `payment_method`, `payment_status`, `source_payment_status`;
  - collection: `recorded_paid_amount`, `paid_without_verified_amount`, `verified_collected_amount`, `collection_basis`, `outstanding_amount`;
  - refund: `refunded_amount`, `refund_status` ∈ none/refunded/partly_refunded/review_needed/amount_missing, `manual_refundable_amount`;
  - flags: `payments_to_verify`, `is_suspected_test`, `integration_available`;
  - choices: `collection_methods`, `refund_methods`;
  - `actions`: `{action: {"eligible","reason","max_amount","available","unavailable_reason"}}`, or `null` without `business.confirm_payments`.
- **`POST sales/{sale_key}/financial-actions/{action}/`**, where `action` ∈ `confirm_delivery_and_collection`, `confirm_collection`, `confirm_manual_refund`:
  - Body: `{"idempotency_key" ([A-Za-z0-9._:-]{8,100}), "amount" (decimal, ≤ 2 places), "occurred_on" (date), "method", "reference" (≤200), "note" (≤500)}`. The employee is the authenticated user.
  - Field codes: `must_be_positive`, `exceeds_outstanding`, `exceeds_refundable`, `in_future`, `before_order`, `invalid_choice`, `reference_or_note_required`.
  - Today both websites answer 503 `website_integration_unavailable`; nothing is queued, stored, audited or counted. Once a website API exists, the validated command goes to it through `FinancialChannelPort`, the audit event `business.financial_action` is recorded, and the response is 202.
  - The CRM never writes a collection or refund itself. The figures change only when the website's record arrives through synchronisation.

Tests: `backend/apps/business/tests/test_payment_workflow_offline.py`, `frontend/src/pages/CrmPayments.test.tsx`. Read-only checks: `.local/payment_impl/check_live.py`, `drill_live.py`, `synthetic_check.py` (not committed).
### 6.3a Cash collection verification and refund protection (2026-12-27)
Owner prompt "Approved Business Actions — Final Implementation Scope"; B040 §15c P7 and P9; workflow: [payment-collection-workflow.md §4a–§4b](./integration/payment-collection-workflow.md).

- **`POST sales/{sale_key}/collection-verifications/`** (Super Admin: view_sales + confirm_payments):
  - Body: `{"request_key" (UUID, one per form), "amount" (decimal > 0, ≤ 2 places), "collected_at" (ISO instant; entered in Cairo time), "collected_by_id" (UUID of an active employee, or null), "collector_name" (≤200; required when no employee), "reference" (required, ≤200), "note" (≤500), "expected_verified_amount" (the staff-verified amount the screen showed, or null)}`.
  - 201 `{"verification", "created": true, "financial"}`; the same `request_key` again returns 200 with the first record (`created: false`); the same key on another order is 409 `idempotency_conflict`.
  - Field codes (400 `invalid_collection_verification`): `required`, `must_be_positive`, `exceeds_unverified_amount`, `in_future` (more than 5 minutes ahead), `before_order`, `collector_required`, `employee_not_eligible`, `too_long`.
  - 409 `verification_not_eligible` (`fields.sale`: `not_website_order`, `online_payment_verified_automatically`, `manual_payment_not_verifiable` (a manual payment of a store that is not closed; 2027-01-01), `order_not_eligible`, `order_amount_missing`, `fully_verified`); 409 `verification_changed` (another verification was recorded since the screen loaded); 409 `verification_unavailable` (migration `business.0006` not applied).
  - Audit: `business.collection_verified` (sale, channel, amount, collected_at, collector, reference).
- **`POST sales/{sale_key}/collection-verifications/{id}/correct/`**: `{"reason" (required, ≤500), "replacement" (the body above without `expected_verified_amount`, or null)}`. Voids the record (kept, with who, when and why) and optionally records the corrected collection in the same transaction. Replacement field errors are named `replacement.<field>`. 409 `verification_already_corrected`. Audit: `business.collection_verification_corrected`.
- **Sale detail `financial`** adds `gateway_verified_amount`, `staff_verified_amount`, `verification_status` (`unverified`, `partially_verified`, `verified`; null when nothing is recorded; cash verified beyond the website record but short of the order amount is `partially_verified`), `unverified_amount`, `verified_not_recorded_amount` (staff-verified cash beyond what the website records) and `collection_verification` = `{"available","applies","basis","eligible","reason","max_amount","expected_verified_amount","records","can_verify"}`. `basis` (added 2027-01-01, additive): `cash_on_delivery`, `closed_store_manual_payment` (a manual payment of a permanently closed Shopify store, SH-16: same request, rules and corrections) or null when staff verification does not apply. `verified_collected_amount` = gateway + staff (capped). `collection_basis` adds `staff_verified`.
- **Refund (D-D):** `actions.confirm_manual_refund.reason` adds `collection_not_verified` (money recorded but no verified cash) and `online_refund_through_gateway`; `manual_refundable_amount` = verified cash less confirmed refunds (cash-on-delivery website orders only). `confirm_collection` and `confirm_delivery_and_collection` are refused for non-cash orders (`not_cash_on_delivery`).
- **Figures:** `completed_collected_staff_verified`(`_value`), `completed_collected_partially_verified`, `staff_verified_orders`(`_value`), `verified_not_recorded`(`_value`); `PaymentFigures.gross_staff_verified`(`_value`). `completed_collected_verified_value` counts gateway evidence only. **Drill filters** `GET sales/?collection=` adds `staff_verified`, `partially_verified`, `staff_verified_orders`, `verified_not_recorded`. Sales rows add `staff_verified_amount`, `verification_status`, `unverified_amount`, `verified_not_recorded_amount`; payment rows of a staff-verified order report `verification = staff_verified` and leave the to-verify list. Exports add the columns verified, staff verified and verification status.

### 6.4 Customer 360 (2026-12-17)
Owner prompt "Implement Customer 360° Side Drawer". Record: [customer-360.md](./integration/customer-360.md). No new endpoint, migration or permission.

- **`GET customers/{id}/?channel=`:** `summary` is computed for the selected channel (none: both channels and historical sales), with the dashboard rules (test records excluded). It adds `channel`. With view_sales it also adds the customer's `PaymentFigures` (`gross_collections`(`_value`), `confirmed_refunds`(`_value`), `net_collections_value`, `payments_to_verify`, `returned_without_refund_record`, …) and the derived `collection_rate` and `average_completed_value`. Without view_sales every `*_value` and `collection_rate` is removed.
- **`customer` filter** (UUID; 400 when invalid) on `payments/`, `quotes/` and `opportunities/`: one customer's records. Payment records belong to a customer through their order; `summary` and `list_totals` are narrowed to the same records. The filter never widens access: each endpoint keeps its permission.
- **`entry_type`** on `customers/{id}/timeline/`: one kind of entry (the calls list uses `call_outcome`, without a channel, because calls have none).
- **`customers/{id}/sales/` for users without view_sales:** `collection_rate` is now `null`, like every `*_value`. Before, it was returned.

Tests: `backend/apps/business/tests/test_customer360_offline.py`, `frontend/src/pages/CustomerDrawer.test.tsx`. Read-only checks: `.local/customer360/reconcile.py`, `c360_browser.mjs` (not committed).

## 7. Channel synchronisation monitoring (🟢 implemented 2026-12-16, migration `channel_sync.0002` applied 2026-12-16; [B040](../BRDs/B040-unified-central-crm-customers-sales-and-product-catalogue.md), [T028](../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md))
`GET /api/v1/system/sync/` — technical diagnostics, **MFA-verified Super Admins only** (`IsMfaVerifiedSuperAdmin`, like `system/status/`). Read-only; never connects to a channel database. Counts, codes, timestamps and exact decimal strings only; no personal data.

| Key | Content |
|---|---|
| `generated_at`, `schema_ready` | `schema_ready=false` when `channel_sync.0002_hardening` is not installed (it is applied since 2026-12-16): measures that need it are `null` (unavailable), never 0 |
| `fresh_limit_seconds`, `reconcile_limit_seconds` | 60 and 7,200: freshness and full-comparison limits |
| `channels[]` | `code`, names, `status` (`healthy` only when proven: live, capture and schema verified, fresh, compared recently and cleanly, no failures; otherwise the most severe of `not_synchronising`, `paused`, `integrity_failure`, `failing`, `stale`, `drift`, `reconciliation_overdue`, `attention`), `issues[]`, state, capture status and detail, freshness, last success / event / comparison, failures and pause reason, `latency` (p50/p95/max ms, 24 h), `events` by status, `tables[]` (source rows, CRM rows, last result), `discrepancies` (summary by table/kind/cause and the 50 most recent, field names only), open `conflicts` by rule, open identity reviews, `outbound` by status, value-history changes (30 days), last 20 `runs`, `financial` data quality (suspected test orders, counted-as-sale-but-unpaid, orders without customer, unclassified status, missing amount/currency, refunds without amount or record, payments derived from order totals), `quotes` (Kent WNL) |
| `historical` | historical sales quality, including `register_records` and `confirmed_in_reports` (the reporting rules, §6.1) vs `confirmed_by_import_rule` (B039 recomputed from the source columns); they must be equal (both 337 on 2026-12-16) |
| `audit[]` | the 50 most recent `channel_sync.*` audit events (paused, resumed, enabled, disabled) |

Tests: `backend/apps/channel_sync/tests/test_hardening_offline.py`, `frontend/src/features/sync/SyncMonitor.test.tsx`. Screen: System status (`/status`).

### 6.5 Unified record drawer (2026-12-17)
Owner prompt "Unified Engagement Center — Complete Application Experience & Business Integration". Interaction standard and metric definitions: [record-drawer.md](./integration/record-drawer.md). No migration and no new permission; every new endpoint and filter keeps the permission of the list it belongs to, so a nested drawer can never show more than its page.

- **`GET payments/{payment_key}/`** (view_sales): `{"payment", "sale", "related_payments"}`. `payment` is the `payments/` row (same evidence fields: `amount_basis`, `collected`, `refund_confirmed`, `verification`, `needs_verification`) plus `reference`, `is_test`, `removed_at_source`. `sale` is its order: `sale_key`, `source_reference`, channel and source, `customer_id`, `customer_name`, `sale_date`, `currency`, `net_amount`, `order_status`, `payment_status`, `payment_method`, `financial_class`, `collected_amount`, `verified_collected_amount`, `receivable_amount`, `collection_basis`, `has_refund_record`, `is_suspected_test`, `is_test` (same facts as `sales/`). `related_payments` are the order's other payment records.
- **`GET opportunities/{id}/`** (view_quotes): the opportunity (`id`, `kind`, `status`, `source_channel`, `channel_code`, `customer_id`, `customer_name`, `registration`, owner and creator names, follow-up and closing fields, `origin_call_id`) with `quote_requests` (requests linked to it, removed requests excluded) and `origin_call` (`id`, `direction`, `status`, `started_at`, `agent_name`, the outcome and its note; `null` when not created from a call). No probability, forecast or expected value is derived.
- **New filters:**
  - `product` (`<source>:<id>`, the catalogue `product_key`) on `sales/` (orders with a live line of that product), `dashboard/buyers/`, `dashboard/product-sales/` and `quotes/`;
  - `identified` (true/false) on `sales/`: orders with or without a resolved customer;
  - `payment_method` on `sales/` (lower-cased; `unknown` = no method recorded): the same key as `reports/sales/` `by_payment_method`, so a report row reconciles with its drill-down.
- **Product 360 (`products/{product_key}/` `sales`, view_sales only):** `{"units", "value", "orders", "buyers", "unidentified_orders", "suspected_test_orders", "lines_without_quantity", "lines_without_value", "currency", "mixed_currency", "first_sale_date", "last_sale_date", "all_orders"}`. Scope: live lines of this product in confirmed (completed) orders, test records excluded. `buyers` counts distinct customers with a qualifying purchase; `unidentified_orders` are completed orders without a resolved customer; `currency` is set only when uniform; `all_orders` counts every order with the product, whatever its status. `quote_requests` now counts live requests only.
- **Call outcome** (`calls/…` outcome payload) adds `customer_id` (`null` when the call is not linked to a customer).

Tests: `backend/apps/business/tests/test_record_drawer_offline.py`, `frontend/src/pages/RecordDrawer.test.tsx`. Read-only checks: `.local/app360/reconcile.py`, `app_browser.mjs` (not committed).

### 6.5a Quotation assignment (2026-12-27)
Owner prompt "Approved Business Actions — Final Implementation Scope"; B040 §15c P8.

- **`POST quotes/{quote_key}/assign/`** (view_quotes + `calls.view_operations`): `{"owner_id" (UUID), "due_at" (ISO instant, future, within 12 months), "expected_owner_id" (the owner the screen showed, or null), "reason" (≤500, optional)}`. The first assignment opens the request's opportunity for the chosen employee; a reassignment changes owner and follow-up time. 200 `{"assignment": {"opportunity_id","owner","status","follow_up_due_at","follow_up_done_at"}}`.
- Errors: 400 `owner_not_eligible` (not an active employee who handles calls), `follow_up_in_past`, `follow_up_too_far`, `quote_not_assignable` (not a website quotation request); 409 `quote_already_assigned` (assigned or reassigned by someone else since the screen loaded), `follow_up_exists` (one open follow-up per employee and customer), `opportunity_closed`.
- Audit: `business.quote_assigned` / `business.quote_reassigned` (channel, reference, previous and new owner, previous and new due time, reason).
- `GET quotes/` rows and `GET quotes/{quote_key}/` add `assignment` (null while awaiting); responses add `can_assign`. The assigned employee (handle_calls) may open `GET quotes/{quote_key}/` for their own requests only (identity reviews hidden). Agent follow-ups (`GET /api/v1/agent/follow-ups/`) add `quote_key` for assigned quotation requests.

### 6.6 Source scopes, returns and historical corrections (2026-12-18)
Owner prompt "Master Implementation, Remediation & Operational Readiness", 2026-12-18.

- **Source scopes.** `channel=websites` and `channel=historical` (above) are accepted by every endpoint that takes `channel`. Endpoints that combine websites and historical sales (`dashboard/`, `dashboard/buyers/`, `dashboard/product-sales/`, `reports/sales/`, `sales/`, `payments/`, `customers/`, `customers/{id}/`, `customers/{id}/sales/`) apply them through `source`; `customers/{id}/timeline/` lists only website entries or only historical sales. Website-only lists (products, quotation requests, opportunities, reviews) treat `websites` as every website and return nothing for `historical`. The dashboard answers `"source"`. A collection rate is always computed from amounts in the selected scope, never by averaging channel rates.
- **`Figures` changes:** `returns`, `returns_value`, `returns_without_amount` now count **website orders only**; historical return entries are separate: `historical_return_entries`, `historical_return_entries_value` (`incomplete` flags `amount_missing`), `historical_return_entries_without_amount`. Refund records whose status maps to `failed` are no longer counted as refunds (`confirmed_refunds`, `has_refund_record`).
- **`customers/`:** the per-customer sales columns use the same rules as the dashboard, including the scope; `confirmed_sales_value` is `null` when every confirmed sale lacks an amount and `confirmed_without_amount` counts them; the sort keys `sales_value` and `last_sale` are ignored for users without `view_sales`, so the order can never reveal sales values; `last_sale` sorts by the last sale date.
- **`dashboard/` `top_products`:** one row per product across channels (`product_ref`), with `listings` (channel listings behind it); `product_key` and `channel_code` are set only when there is one listing.
- **`reports/sales/` `excluded_test_records`:** counted with the same channel, scope and date filters as the report.
- **`GET sales/{sale_key}/` `history`** (historical sales only, otherwise `null`): `{"corrections_available", "can_correct", "values" (the correctable fields as stored; `null` = unknown), "source_layout", "date_as_recorded", "date_interpretation", "source_page_reference", "original_values" (each corrected field as imported), "corrections" (newest first: `id`, `correction_group`, `field`, `previous_value`, `new_value`, `reason`, `evidence_reference`, `actor_name`, `created_at`), "options" (`payment_status`, `payment_method_code`)}`. `corrections_available` is false until `sales_history.0003` is applied; `can_correct` requires it and `business.correct_history`.
- **`POST sales/{sale_key}/corrections/`** (view_sales + correct_history; historical sales only, otherwise 400 `not_historical_record`): body `{"changes": {field: value \| null}, "expected": {field: value \| null}, "reason" (required, ≤500), "evidence_reference" (≤200)}`. Correctable fields: `invoice_number`, `sale_date`, `currency`, `total_amount`, `deduction_amount`, `net_amount`, `payment_status`, `payment_method_code`, `collection_details`, `items_description`. `null` (or an empty amount or date) records the value as unknown; `0` is a confirmed zero. `expected` must hold the value the employee saw for every changed field. Answers 200 `{"correction_group", "changed": [fields]}`. Errors: 400 `reason_required`, `expected_required`, `field_not_correctable`, `nothing_to_update`, `inconsistent_values` and field codes (`invalid_amount`, `amount_too_large`, `must_not_be_negative`, `deduction_exceeds_total`, `returned_net_must_not_be_positive`, `invalid_date`, `date_out_of_range`, `invalid_currency`, `invalid_choice`, `too_long`); 404 for an unknown sale; 409 `record_changed` (a value changed since it was read: nothing written) and 409 `corrections_unavailable` (migration not applied). Every correction updates the sale in place, writes one `sales_history.sale_correction` row per field and the audit event `business.historical_correction`, in one transaction, then re-evaluates the customer's lifecycle stage through the existing rule.
- **Purchase orders (C-02, owner decision 2026-12-18, prompt "Final Remediation and Deployment Readiness").** A historical ledger return entry (`financial_class` `returned` from the historical import) is not a purchase order. `Figures.orders`, `order_value`, `orders_without_amount`, `historical_sales(_value)`, `without_currency`, `suspected_test_orders`, the dashboard `status_breakdown`, `monthly`, the report `by_payment_method` and the per-customer `sales` / first and last sale dates count purchase orders only, and the `orders_only` drill-down filter lists exactly them. The entries stay in every sales list with their signed value (`is_historical_return_entry: true` on `sales/` rows, which also carry `is_order`; since 2026-12-30 they also carry `is_historical_recognition`, true for a former Shopify store's order counted as an owner-approved historical sale (SH-14): its `financial_class` is `confirmed` while `is_confirmed_sale` stays false; the sale detail carries the same field) and keep their own figures `historical_return_entries(_value)`.
- **Outstanding (F-01).** `Figures.receivable_records` = `receivables` (verified amount due) + `receivables_unverified` (amount due cannot be verified); it is exactly the record count of the `receivable=due_or_unverified` drill-down. Unknown amounts are never counted as zero.
- **Undated records (F-06).** `Figures.undated_records`; `dashboard/` and `reports/sales/` answer `"undated": {"records", "orders", "register_records", "historical_return_entries", "confirmed_sales", "historical_records", "excluded_by_date_range"}` computed for the channel/scope **without** the date range, with `excluded_by_date_range` true when a range is applied and such records exist. `sales/?undated=true` lists records without a sale date (send no date range with it). Dates are never invented; an authorised employee completes them through `POST sales/{sale_key}/corrections/`.
- **Catalogue currency (F-07).** `price_currency` of Kent Fine Touch products is `null` (the source records no currency for variant prices) once `unified.0003` is applied; Kent WNL stays `EGP` (source column `price_egp`). The interface shows "currency not recorded" for a price without currency.
- **Unrecognised values (U-04).** A status, stage or kind without a translation is shown as "Unrecognised (code)", never as a known state.
- **Website accounts (B040 D2, 2026-12-18).** `GET customers/{id}/website-accounts/` (view_customers) → `{"channels": [{"channel", "accounts_supported", "linked", "can_invite", "can_send_update", "delivery_available", "requests": [{"id", "channel", "operation", "status", "fields", "attempts", "last_error_code", "created_at", "sent_at", "confirmed_at"}]}]}`. `POST customers/{id}/website-accounts/` (view_customers + manage_customers) body `{"channel", "action": "invite" | "update"}` queues a `sync.outbound_command` (`customer.invite`: name, phone, e-mail, language, type; `customer.update`: only the fields that differ from the website's copy, with that copy's row hash as `base_row_hash`) → 201 `{"request", "created": true}` or 200 with `created: false` when the same request is already open. `POST customers/{id}/website-accounts/{request_id}/cancel/` cancels a pending or failed request. Errors: 400 `channel_has_no_accounts` (Kent WNL), `invalid_channel`, `contact_required`; 404 `customer_not_found`, `request_not_found`; 409 `channel_account_exists`, `channel_account_not_linked`, `channel_account_not_found`, `nothing_to_send`, `request_not_cancellable`, `customer_not_active`. Audit: `business.channel_invitation_requested`, `business.channel_update_requested`, `business.channel_request_cancelled`. Nothing is sent to a website from the request: delivery needs the website API adapter (E3) and enabled synchronisation; until then requests stay `pending`.
- **Retention policy (owner prompt "CRM Customer Retention and Source Deletion Protection", 2026-12-18).** Records removed at a website stay in every sales, payment, collection, refund, receivable, product-sales and lifecycle figure and in every list and drill-down, with their last recorded values; removal is never a cancellation, return, refund or payment reversal. Sales rows carry `removed_at_source` (timestamp or `null`); the interface labels them "Removed from website". `GET customers/` accepts `account_status` = `active` | `disabled` | `deleted` | `none` | `unknown` (400 for other values), combinable with `stage`, `q`, `status` and the channel/source scope: customers with at least one linked website account in that status within the selected channel (`none`: no linked account there; a website without customer accounts, Kent WNL, has none). Each row carries `website_accounts`: `[{"channel", "status"}]`, one entry per linked account, never collapsed. Statuses come only from source evidence: `active`/`disabled` from the website's `is_active` flag, `deleted` when the account no longer exists on the website (mirror tombstone), `unknown` when there is no mirrored row or no flag. `GET customers/{id}/website-accounts/` adds `accounts: [{"status", "linked_at", "removed_at"}]` per website (no website identifiers); `linked` and `can_send_update` refer to an account still on the website; a customer whose accounts were all deleted can be invited again. A deleted website account keeps its CRM link (the evidence of the customer's orders) and is recorded once as a `source_record_deleted` notice; the CRM customer is never deleted, archived or downgraded. Tests: `apps/business/tests/test_retention_offline.py`, `apps/channel_sync/tests/test_retention_offline.py`, `frontend/src/features/crm/RetentionPolicy.test.tsx`, `frontend/src/pages/Crm.test.tsx` (customer retention filters).
- **Order lines and payments removed while the order still exists (owner prompt "final targeted correction", 2026-12-18).** A deleted order keeps its last recorded lines and payments in every figure. A line removed at the website while its order still exists (removed before the order, or the order is still there) stays in the order's history but leaves the current product-sales figures (top products and their coverage, `products/.../sales/`, Product 360 summary, the `product` and `product_ref` order filters): they follow the current order. Order amounts, collections, refunds and receivables come from the order and payment records and never from lines. `GET sales/{key}/` lines carry `removed_at_source` and `counts_in_product_sales`; `sale` and every `GET sales/` row carry `source_review`: `null`, `payment_removed` (a payment record removed while its order still exists: kept in collections with its last values, never treated as reversed or refunded) or `lines_mismatch` (lines removed and the remaining lines no longer add up to the order's gross amount). `GET sales/?source_review=true` lists exactly the flagged orders (400 for a non-boolean value). A flag never changes a figure; no refund, reversal or adjustment is inferred. Tests: `apps/business/tests/test_retention_offline.py` (order-line classes), `frontend/src/pages/CrmPayments.test.tsx` (order lines and payments removed at the website).
- **Session activity header.** Requests may send `X-FTEC-Activity: idle` (the interface does so for automatic refreshes after 60 s without user input). Such requests are authorised as usual but do not extend the idle timeout (SECURITY §3).

Tests: `backend/apps/business/tests/test_remediation_offline.py`, `backend/apps/business/tests/test_final_remediation_offline.py`, `backend/apps/calls/tests/test_operations_remediation_offline.py`, `frontend/src/features/crm/FinalRemediation.test.tsx`, `frontend/src/pages/CrmDashboard.test.tsx`, `backend/apps/sales_history/tests/test_offline.py`, `frontend/src/features/crm/HistoricalCorrection.test.tsx`, `frontend/src/pages/Crm.test.tsx`. Read-only checks: session scratch scripts (not committed).

## 8. Native sales: quotations, reservations, orders, payments, refunds and service cases (🟡 implemented locally 2026-12-27, not deployed; [B041](../BRDs/B041-native-engagement-center-sales-quotations-orders-payments-and-service.md), [T029](../TDR/T029-native-sales-documents-ledger-and-unified-integration.md))

Module `apps.orders`; every route sits under `/api/v1/`. The endpoints need the migrations of [schema/native-sales.md](./schema/native-sales.md): without them they fail with `server_error`, and the unified figures are unaffected. **Deploy the code and the migrations together.**

**Common rules:**
- **Error envelope.** Errors use the standard envelope of §1.
- **Creating documents.** A create call needs a `request_key` (UUID). Repeating the same key returns the original record; repeating it with a different body returns `409 idempotency_conflict`. Enforced since 2026-12-31 (mobile readiness CORE-08/CORE-09, not deployed): the content of the first request is fingerprinted (`request_digest`, SHA-256 of the validated body, salted with the operation and the key, kept in the creation audit event; no table change) for quotations, reservations, orders, revisions, conversions, payments, refunds, service cases, workspace outcomes, collection verifications and inbox messages; customer notes compare the text. Records created before that have no fingerprint and keep the earlier rule (same parent record → the original record). A duplicate that arrives while the first request still holds the row lock receives the first record (200, `created: false`), never a balance or amount error.
- **Changing documents.** A change sends `expected_version` (the current version). A stale version returns `409 record_changed`.
- **Agent visibility.** Agents see only the documents they are responsible for or created. Any other document returns `404`.
- **Assigning another employee.** Assigning someone else as responsible needs `orders.supervise_work`.
- **Money.** Amounts are decimal strings in EGP.

**Permissions** (content type `orders`):

| Permission | Agent | Super Admin |
|---|---|---|
| `view_orders` | — (sees own documents) | ✓ |
| `manage_orders` | ✓ | ✓ |
| `override_price` | — | ✓ |
| `apply_discount` | — | ✓ |
| `cancel_orders` | — | ✓ |
| `record_payments` | ✓ | ✓ |
| `verify_payments` | — | ✓ |
| `manage_refunds` | — | ✓ |
| `manage_cases` | ✓ | ✓ |
| `supervise_work` | — | ✓ |

| Method and path | Permission | Notes |
|---|---|---|
| `GET crm/sales-desk/vocabulary/` | read orders or cases | Statuses, transitions, channels, methods, case categories and limits. `permissions.apply_discount` is true only when the user holds `apply_discount` **and** the discount ceiling is above 0 |
| `GET crm/sales-desk/staff/` | read orders or cases | Employees who can be assigned |
| `GET, POST crm/quotations/` | read / `manage_orders` | List filters: status, customer, responsible, q, page. Create: `customer_id`, `opportunity_id`, `sales_channel`, `responsible_id`, `valid_until`, `discount_amount`, `delivery_charge`, `notes`, `lines[]` (`product_key`, `variant_key`, `title`, `description`, `quantity`, `unit_price`, `discount_amount`), `request_key` |
| `GET, PATCH crm/quotations/<id>/` | read / `manage_orders` | Edits are allowed only while the quotation is a draft. Saved amounts (2026-12-31, CORE-06): `lines`, `discount_amount` and `delivery_charge` are optional; a field left out keeps its saved value. A resent existing line with `unit_price` omitted or equal to its saved price keeps its saved price and catalogue snapshot (today's catalogue price applies only to new lines and changed prices). When nothing about money changed, the amounts are kept as they are and price and discount authority is not re-checked; any money change is priced and checked as before |
| `POST crm/quotations/<id>/transition/` | `manage_orders` | `{status: sent\|accepted\|rejected\|cancelled, reason, expected_version}`. Accepting after `valid_until` returns `409 quotation_expired` |
| `POST crm/quotations/<id>/revise/` | `manage_orders` | Creates `<root>-R<n>` and marks the previous version superseded |
| `POST crm/quotations/<id>/convert/` | `manage_orders` | Accepted quotation → order, exactly once (`409 already_converted`). Marks the opportunity won |
| `POST crm/quotations/<id>/reassign/`, `crm/reservations/<id>/reassign/`, `crm/orders/<id>/reassign/` | `supervise_work` | `{responsible_id, expected_version, reason}` |
| `GET, POST crm/reservations/`; `GET crm/reservations/<id>/` | read / `manage_orders` | The hold lasts at most 90 days. Website stock is never reserved |
| `POST crm/reservations/<id>/transition/`, `…/convert/` | `manage_orders` | Statuses: inquiry, requested, confirmed, expired, converted, cancelled |
| `GET, POST crm/orders/` | read / `manage_orders` | A price different from the catalogue, or a custom line, needs `override_price`. Any discount needs `apply_discount`. Discounts plus agreed prices below the catalogue price may remove at most `FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT` of the list value (default 0), otherwise `400 discount_limit_exceeded` (same rule for quotations and reservations). The list includes `paid_sum` and `verified_sum` |
| `GET, PATCH crm/orders/<id>/` | read / `manage_orders` | Lines are editable only while the order is `confirmed`. Same saved-amount rules as quotations (2026-12-31, CORE-06; `discount_amount` or `delivery_charge` alone now re-prices with the saved lines). A total below the collected amount returns `409 total_below_collected`. The detail includes lines, events, payments, refunds and balances (collected, verified, outstanding, refundable) |
| `POST crm/orders/<id>/status/` | `manage_orders` (cancel: `cancel_orders`) | `{status, reason, expected_version}`. A reason is required for cancelled, delivery failed and delivery postponed |
| `GET crm/orders/by-sale/engagement_center:<uuid>/` | read | Resolves a unified sale key to the native order |
| `POST crm/orders/<id>/payments/` | `record_payments` | `{amount, method, received_at, reference, note, request_key}`. Overpayment or a cancelled order returns `409 payment_not_allowed`; a `received_at` in the future or before the order returns `400 invalid_payment` (`received_at`: `in_future` / `before_order`); the same `request_key` with other content returns `409 idempotency_conflict` |
| `POST crm/order-payments/<id>/verify/` | `verify_payments` | The verifier must not be the recorder |
| `POST crm/order-payments/<id>/void/` | `verify_payments` | `{reason}`, optionally with a corrected replacement. History is kept. Refused with `409 payment_refunded` when completed refunds would exceed the remaining verified money (`completed_refunds_exceed_verified`) or, since 2026-12-31 (CORE-07), when completed plus requested/initiated refunds would exceed the remaining active payments including the replacement (`open_refunds_exceed_payments`: cancel or complete those refunds first). A replacement `request_key` already used returns `409 idempotency_conflict` (`replacement.request_key`) |
| `POST crm/orders/<id>/refunds/` | `record_payments` | Request capped at active collections less open refunds |
| `POST crm/order-refunds/<id>/transition/` | `manage_refunds` | `{status: initiated\|completed\|cancelled, reference, reason}`. Completion is capped at verified money less completed refunds |
| `GET, POST crm/cases/`; `GET, PATCH crm/cases/<id>/` | read / `manage_cases` | Linked to a customer and an optional order or `sale_key` |
| `POST crm/cases/<id>/status/`, `crm/cases/<id>/notes/` | `manage_cases` | A resolution is required for resolved and closed |
| `GET crm/customers/<id>/documents/` | read orders or cases | The customer's quotations, reservations, orders and cases (scoped) |
| `GET, PUT crm/customers/<id>/profile/` | `business.view_customers` / `business.manage_customers` | Acquisition channel and note |
| `POST crm/opportunities/<id>/pipeline/` | `manage_orders` | `{expected_stage, stage, estimated_value, clear_estimated_value}` |
| `POST crm/opportunities/<id>/lose/` | `manage_orders` | `{reason, note}`; the reason comes from the fixed list |
| `GET crm/work/<user_id>/` | `supervise_work` | The employee's open-work counts |
| `POST crm/work/transfer/` | `supervise_work` | `{from_user_id, to_user_id, kinds[], reason}`. One transaction, audited |
| `POST crm/work/expire-due/` | `supervise_work` | Expires overdue quotations and reservations (also `manage.py orders_expire` and the daily Celery Beat task `orders.expire_due`, 00:15 Cairo) |
| `GET crm/reports/sales-operations/` | `business.view_reports` | Sales by employee and channel, direct totals, pipeline, operations and acquisition; follows the period and channel filters |

**Changes to existing endpoints:**
- `channel` accepts `direct` everywhere the channel selector applies.
- The dashboard figures add `direct_orders`, `direct_order_value`, `direct_confirmed_sales` and `direct_confirmed_sales_value`.
- `website_orders` excludes native orders.
- Timeline entry types add `quotation`, `reservation` and `service_case`.

Tests: `backend/apps/orders/tests/test_native_sales_offline.py`. Database-backed tests (`test_native_sales_db.py`) are **BLOCKED**.

## 9. Customer identity, lifecycle and merge (🟡 implemented locally 2026-12-28, not deployed; [B042](../BRDs/B042-customer-identity-lifecycle-reconciliation-and-merge.md), [T030](../TDR/T030-customer-identity-lifecycle-and-merge-architecture.md))
Base path `/api/v1/crm/`. Migrations `crm.0010`, `business.0008`, `business.0009` and `unified.0006` are prepared, not applied. Until they are applied, the merge preview reports `merge_not_installed`, the reversal preview `unmerge_not_installed`, the UAT cleanup preview `cleanup_not_installed`, the profile returns empty `merges` and `interactions`, and no settlement applies. Final B042 corrections of 2026-12-28 are marked *(final)*.

| Method and path | Permission | Request | Response |
|---|---|---|---|
| `GET customers/{id}/merge/preview/?merge={uuid}` | `business.merge_customers` (Super Admin role only) | `merge`: the duplicate customer; the customer in the address is kept | `{"source", "target", "shared_contacts": {kind: n}, "website_account_overlap": [system], "resulting_stage", "blockers": [code], "warnings": [code]}`. `source` and `target`: `{"id", "display_name", "customer_type", "status", "lifecycle_stage", "version", "source_system", "created_at", "primary_phone", "primary_email", "relationships": {key: n}}`. Relationship keys: `contact_points`, `addresses`, `website_links`, `website_sales`, `historical_sales`, `native_orders`, `native_payments`, `quotations`, `reservations`, `service_cases`, `opportunities`, `open_follow_ups`, `call_outcomes`, `notes`, `interactions`, `open_identity_reviews` (keys of tables not yet migrated are omitted). Blockers: `same_customer`, `source_already_merged`, `target_already_merged`, `source_not_active`, `target_not_active`, `merge_not_installed`. Warnings: `different_customer_type`, `both_have_website_accounts`, `open_identity_reviews`. 404 `customer_not_found` |
| `POST customers/{id}/merge/` | `business.merge_customers` | `{"merge": uuid, "merge_version": int, "keep_version": int, "reason": "10–500 characters"}` | `{"merge_id", "surviving_customer_id", "merged_customer_id"}`. 400 `reason_required`, `too_long`, a blocker code (fields `{"merge": [codes]}`); 409 `version_conflict` (either customer changed since the preview), `customer_not_active`. Audited `business.customer_merged` (both IDs, the reason, relationship counts) |
| `GET merges/{merge_id}/reversal/preview/` *(final)* | `business.merge_customers` | — | `{"merge": {"id", "reason", "merged_at", "lifecycle_from", "lifecycle_to"}, "source", "target", "restores": {"contact_points", "addresses", "website_links"}, "not_restored": {same keys}, "links_added_after_merge": n, "stage_reverts": bool, "blockers": [code], "warnings": [code]}`. `source`/`target` include `id`, `display_name`, `status`, `lifecycle_stage`, `version`. Blockers: `merge_already_reversed`, `merge_not_current`, `target_not_active`, `unmerge_not_installed`, `contact_in_use`. Warnings: `copies_removed_since_merge`, `links_added_after_merge`, `stage_kept`. 404 `merge_not_found` |
| `POST merges/{merge_id}/reversal/` *(final)* | `business.merge_customers` | `{"source_version": int, "target_version": int, "reason": "10–500 characters"}` (versions from the preview) | `{"reversal_id", "merge_id", "restored_customer_id", "surviving_customer_id"}`. 400 `reason_required`, `too_long`, a blocker code; 409 `version_conflict`. Audited `business.customer_merge_reversed`. Nothing is deleted; the merge record is unchanged |
| `GET uat-cleanup/` *(final)* | `business.uat_cleanup` (Super Admin role only) | — | `{"results": [{"batch_id", "cleaned_at", "reason", "sales", "quote_requests", "customers", "restored"}]}` (newest first; no personal data) |
| `POST uat-cleanup/preview/` *(final)* | `business.uat_cleanup` | `{"records": [{"kind": "sale"\|"quote_request"\|"customer", "key": sale key, quote key or customer UUID}]}` (1–500) | `{"records", "blockers", "warnings", "impact", "confirmation_token"}`. Blockers: `historical_record`, `not_found`, `already_cleaned`, `customer_merged`, `customer_has_historical_sales`, `customer_has_unselected_records`, `cleanup_not_installed`. Warnings: `has_collected_money`, `has_opportunity`, `customer_has_engagement_history`. Read-only |
| `POST uat-cleanup/` *(final)* | `business.uat_cleanup` | `{"records", "reason": "10–500 characters", "confirmation_token"}` | `{"batch_id", "records", "impact"}`. 400 `reason_required`, `too_long`, a blocker code; 409 `preview_changed`. Selected customers are archived; the records' `is_test` becomes true; nothing is deleted. Audited `business.uat_records_cleaned` |
| `POST uat-cleanup/{batch_id}/restore/` *(final)* | `business.uat_cleanup` | `{"reason"}` | `{"batch_id", "records", "customers_restored"}`. Audited `business.uat_records_restored` |

**Changed responses:**
- **`GET customers/{id}/`:**
  - `customer` adds `merged_into_id` and `merged_into_name` (set when `status` is `merged`).
  - The profile adds `merges` (newest first): `[{"id", "source_customer_id", "target_customer_id", "source_name", "target_name", "reason", "moved", "actor_reference", "merged_at", "reversed_at", "reversal_reason"}]` (*final*: `reversed_at` and `reversal_reason` are null until reversed; `moved` omits the internal pair lists).
  - The profile adds `interactions`: `[{"id", "channel", "direction", "platform_system", "occurred_at", "summary"}]`, the customer's and those of customers merged into it.
- **Per-customer reads include merged customers.** Summary, timeline, sales, payments, notes, opportunities, follow-ups, quotation requests, native documents and service-case lookups return the surviving customer's records together with those of every customer merged into it. Each record keeps its original `customer_id` where it is shown.
- **`GET review/identities/`** adds `linked_customer_id` and `linked_customer_name`: the record is already captured and linked (an earlier *possible test record* flag). For such a review, `link` and `create` return 409 `record_already_linked`; `dismiss` with `mark_test: false` clears the flag (reason required). *(final)* `dismiss` with `mark_test: true` and `POST review/test-records/` return 400 `test_classification_retired`; withdrawing an earlier confirmation still works. Reviews are no longer opened for test signs or for a phone under a different name.
- *(final)* **`is_test`** on sales, payments and quotation requests (lists, details, exports and the `include_test` filter) means the record was removed from the figures by the UAT cleanup. Earlier test confirmations no longer set it. `is_suspected_test` is always `false` and the `suspected_test_*` figures are 0 (kept for compatibility).
- *(final)* **Historical settlement.** `collection_basis` and payment `verification` gain `historical_settlement`. Settled historical sales have `financial_class: "confirmed"`, `collected_amount` = net amount and `is_historical_settlement: true`. Dashboard and summary figures add `completed_collected_settlement` and `completed_collected_settlement_value`; payment figures add `gross_settlement` and `gross_settlement_value`. Nothing changes until settlements are applied.
- *(2027-01-01, SH-17, additive)* **Historical payment acceptance.** `collection_basis` and payment `verification` gain `historical_acceptance` (a closed Shopify store's recorded payment accepted by the owner; never verified; `needs_verification` false). Sale facts and the sale detail `financial` add `accepted_amount`. Dashboard and summary figures add `completed_collected_acceptance` and `completed_collected_acceptance_value`; payment figures add `gross_acceptance` and `gross_acceptance_value`; `/api/v1/shopify/history/` transactions (list and order detail) add `accepted` (boolean). Nothing changes until `shopify.0006` is applied and an acceptance is recorded. No endpoint, parameter or permission was added.
- **Customer search** (`q` on `customers/`) folds Arabic letter forms (أ إ آ ٱ → ا, ى → ي, ة → ه, tatweel ignored) and accepts Arabic-Indic digits for phone numbers.
- **Buyers and lifecycle figures.** `dashboard/buyers/`, the customer list's purchase columns and `lifecycle_check` count *purchases* (B042 §2: completed and confirmed sales, whatever the payment evidence). Financial figures change only through the historical settlement and the UAT cleanup.

**Management command:** `manage.py channel_lifecycle --report` prints the read-only reconciliation (JSON: stages before and after, moves, purchases by payment evidence, financial totals by class, `active`). `--apply` writes stage changes only when the lifecycle switch is on and crm.0008 and crm.0010 are applied.

**Management command *(final)*:** `manage.py historical_settlement` prints the read-only settlement impact (JSON: eligible sales by imported status, currencies, figures before and after, checks). `--apply --actor <email> --approval-reference <text> --reason <text> --expected-count <n> --expected-total <amount>` records the settlement (refused unless the count and total still match; the actor must be an active Super Admin). `--void-batch <batch> --actor <email> --reason <text>` withdraws a batch. Both audited.

Tests: `backend/apps/business/tests/test_identity_lifecycle_merge_offline.py`, `test_b042_final_corrections_offline.py`, `frontend/src/features/crm/CustomerMerge.test.tsx`. Database-backed tests (`test_identity_lifecycle_merge_db.py`) are **BLOCKED**.

## 10. Unified sales workspace (🟡 implemented locally 2026-12-28, not deployed; [B043](../BRDs/B043-unified-sales-workspace.md), [T031](../TDR/T031-unified-sales-workspace-architecture.md))
- **Base path and migrations:** base path `/api/v1/crm/sales-workspace/`. Migration `orders.0003_sales_interaction` is prepared, not applied, and needs the B042 migrations first.
- **Before the B042 migrations:** until `business.0008` is applied, saving returns 409 `workspace_not_ready`.
- **Who may call:** every endpoint needs `business.view_customers`, plus `calls.handle_calls` or `orders.manage_orders`. Platform administrator accounts are refused.
- **Responses:** `Cache-Control: no-store`.

| Method and path | Permission | Request | Response |
|---|---|---|---|
| `GET identify/?phone=` | as above | `phone` (any format) | `{"phone": E.164 or null, "valid": bool, "customer": null or {"id", "display_name", "customer_type", "lifecycle_stage", "status"}}`: the number's current owner (merges followed). Read-only; never creates a customer |
| `GET customers/{id}/` | as above | — | Fields:<br>• `customer`: `{"id", "display_name", "customer_type", "lifecycle_stage", "status", "requested_id", "phones", "emails"}`; `id` is the surviving customer when `requested_id` was merged.<br>• `acquisition_channel`.<br>• `opportunities`: open, visible to their owner, `orders.supervise_work` or `business.view_quotes`. Each is `{"id", "kind", "stage", "source_channel", "interest_summary", "owner", "follow_up_due_at", "created_at", "can_continue", "products": [line]}`; each product line carries `image_url`, the catalogue's primary image, or null without `business.view_catalogue`.<br>• `documents`: the §8 customer documents, scoped as there; `null` without sales-document access.<br>• `interactions`: last 10.<br>• `outcomes`: last 10 workspace outcomes, the employee's own unless they see all documents.<br>• `allowed_outcomes`.<br>404 when the customer does not exist |
| `POST outcomes/` | per outcome:<br>• `lead`, `follow_up`, `no_sale`: `calls.handle_calls`<br>• `quotation`, `reservation`, `order`: `orders.manage_orders`<br>• `acquisition_channel`: `business.manage_customers`<br>• prices and discounts: §8 rules | Fields:<br>• required: `request_key` (uuid), `customer_id`, `outcome`, `sales_channel` (§8 channels);<br>• `direction`: `inbound` (default) or `outbound`;<br>• `notes`: ≤1,000;<br>• `acquisition_channel`: recorded only if none exists;<br>• `opportunity_id`: continue an open opportunity;<br>• `responsible_id`: new quotation, reservation or order only; default the signed-in employee, someone else needs `orders.supervise_work` (§8 rule, 403 `assignment_not_allowed`);<br>• `lines`: §8 line shape;<br>• `discount_amount`, `delivery_charge`;<br>• `follow_up_due_at`: required for `follow_up`;<br>• `lost_reason` (B041 loss reasons, required for `no_sale`) and `lost_note` (required for `other`);<br>• `valid_until` (quotation);<br>• `reservation_status` (`inquiry`, `requested`, `confirmed`) and `reserved_until`;<br>• `delivery_address`, `scheduled_delivery_date` (order);<br>• `convert`: `{"kind": "quotation"\|"reservation", "id", "expected_version", "record_acceptance": bool}`, order only | 201 (200 for a repeated `request_key`) with `{"id", "outcome", "customer_id", "sales_channel", "direction", "notes", "opportunity_id", "quotation", "reservation", "order", "converted", "follow_up_due_at", "lost_reason", "created_at", "created_by", "lines"}` (documents as `{"id", "number"}`).<br>Errors:<br>• 403 `outcome_not_allowed`, `acquisition_not_allowed`, `assignment_not_allowed`;<br>• 400 `required`, `invalid_value`, `invalid_lines`, every §8 pricing and discount-ceiling error, `follow_up_in_past`, `follow_up_too_far`;<br>• 409 `idempotency_conflict`, `customer_not_active`, `opportunity_not_open`, `already_converted`, `quotation_expired`, `record_changed`, `invalid_transition`, `workspace_not_ready`.<br>Audited `orders.sales_interaction_recorded` plus every reused use case's own audit |

**What an outcome does (one transaction):**
- **Interaction history.** Every outcome writes a `business_customer_interaction` row: channel mapped from `sales_channel`; `source_reference` `sales_workspace:<request_key>`; summary = `notes`.
- **Opportunity outcomes:**
  - `lead` creates or continues an opportunity;
  - `follow_up` also sets the follow-up time and completes the owner's other open follow-ups of the customer (audited);
  - `no_sale` closes the opportunity as lost.
- **Document outcomes:** `quotation`, `reservation` and `order` call the §8 create services with the same `request_key`. `convert` calls the §8 conversion; `record_acceptance` first accepts a sent quotation.
- **Never:** no payment, verification, collection, delivery or lifecycle change.

Tests:
- `backend/apps/orders/tests/test_sales_workspace_offline.py` and `frontend/src/pages/SalesWorkspace.test.tsx`;
- `test_sales_workspace_db.py` is **BLOCKED**.

## 11. Work views, finance queue and telephony state (🟡 implemented locally 2026-12-28, not deployed; [B044](../BRDs/B044-business-workflow-optimisation-and-interface-redesign.md), [T032](../TDR/T032-work-views-navigation-and-presentation-architecture.md))

**General rules:**
- No migration.
- All endpoints below are read-only (`GET`); actions still use the §8 endpoints.
- Responses use `Cache-Control: no-store`.

| Method and path | Permission | Request | Response |
|---|---|---|---|
| `GET /api/v1/crm/my-work/` | any signed-in employee (sections by permission) | — | `{"generated_at", "telephony", "follow_ups", "callbacks", "sales", "payments", "cases", "finance", "review", "team"}`. Each section is `null` when not applicable:<br>• `follow_ups` `{overdue, today, upcoming}` and `telephony`: `calls.handle_calls`;<br>• `callbacks` `{open}`: `calls.handle_calls` and telephony configured;<br>• `sales` (own documents): `orders.manage_orders`;<br>• `payments` `{recorded_awaiting_verification}`: `orders.record_payments`;<br>• `cases` `{unresolved, overdue, urgent}` (urgent = high or urgent): `orders.manage_cases`;<br>• `finance` `{native_payments` (excluding own), `native_payments_own, refunds, website_payments}`: verify/refund permissions and `business.view_sales`;<br>• `review` `{identity_reviews, product_suggestions, quote_requests_open}`: review permissions;<br>• `team` (`reports.operations()` plus `follow_ups_overdue`): `orders.supervise_work` |
| `GET /api/v1/crm/work/team/` | `orders.supervise_work` | — | `{"employees": [{"id", "full_name", "opportunities", "follow_ups", "follow_ups_overdue", "follow_ups_today", "quotations", "quotations_past", "reservations", "orders", "delivery_overdue", "cases", "cases_overdue", "payments_awaiting_verification", "open_items"}]}` |
| `GET /api/v1/crm/order-payments/` | `orders.verify_payments` or `orders.record_payments` | `page`, `page_size`, `q`, `method`, `recorded_by`, `date_from`, `date_to` | Recorded native payments, oldest first; non-verifiers see only their own. `{"items": [payment + "order" {id, number, status, total, currency} + "customer"], "count", "page", "page_size", "totals_by_currency": [{currency, amount, payments}]}` |
| `GET /api/v1/crm/order-refunds/` | `orders.manage_refunds` or `orders.record_payments` | `page`, `page_size`, `q`, `status` (`requested`, `initiated`) | Open native refunds; non-managers see only the refunds they requested, with `allowed_transitions: []`. Same envelope, with `totals_by_currency: [{currency, amount, refunds}]` |
| `GET /api/v1/crm/opportunities/{id}/documents/` | §8 sales-document readers | — | `{"quotations", "reservations", "orders"}` (§8 summaries, scoped) |
| `GET /api/v1/agent/telephony/` | `calls.handle_calls` or `calls.view_operations` | — | `{"configured", "test_mode", "state", "available"}` |

**Changes to existing endpoints:**
- **Order summaries (§8):**
  - `payment_state`: `unpaid`, `partly_paid`, `paid`, or null (cancelled with no money);
  - `awaiting_verification`: the recorded money not yet verified;
  - `delivery_address`.
- **Order list filters:** `payment_state` (`unpaid`, `partly_paid`, `paid`, `awaiting_verification`), `delivery` (`overdue`, `today`, `exceptions`) and `sort=delivery`.
- **Payment rows in the order detail:** `recorded_by_me`, `can_verify` and `can_void`. These are the server's answer; the server still enforces segregation of duties.
- **Quotation summaries:** `validity` (`expiring` within 3 days, or `past`). The quotation and reservation lists accept `validity` (for reservations: confirmed holds ending within 48 hours, or past).
- **Cases:**
  - the `priority` filter accepts one value or a comma-separated list of known priorities;
  - case summaries carry `order_number`.
- **Opportunities (§6):** `GET /api/v1/crm/opportunities/` accepts `status` (`open`, `won`, `lost`); any other value returns 400.
- **Callback reservation:** `POST /api/v1/agent/callbacks/{id}/reserve/` (and preview dialling) returns 503 `telephony_not_configured` while no telephone provider is configured.
- **Products (§6), B044 completion:** `GET /api/v1/crm/products/` accepts `master` (a master-product UUID): exactly the channel listings linked to that master product. A malformed value returns 400. The catalogue's master rows link to it.
- **Website quotation requests (§6), B044 completion:** `GET /api/v1/crm/quotes/` also accepts:
  - `q`: website reference, customer name or organisation, product name (Arabic or English);
  - `date_from` and `date_to`: inclusive calendar days of `requested_at` in Cairo time.

  `open_only=true` (existing) applies the same open rule as the dashboard count `quote_requests_open`, so the dashboard and My work counts open the list with `open_only=true`. Permissions are unchanged (`business.view_quotes`). The UAT cleanup search uses the same parameters.
- **Caller identification (§5), B044 completion:** `GET /api/v1/agent/calls/{id}/customer/` adds `customer.customer_id`. It is set only when the customer directory resolved the number to one local customer record that is active: one active owner per normalised phone number (B036/B042), following a reviewed merge to the surviving customer. Otherwise it is null and the saved call outcome remains the handoff. Nothing else about the customer is disclosed.

**Tests:**
- `backend/apps/orders/tests/test_work_offline.py`;
- `frontend/src/pages/WorkViews.test.tsx`;
- `frontend/src/pages/SalesDeskWorkflow.test.tsx`;
- `backend/apps/business/tests/test_b044_filters_offline.py`, `backend/apps/calls/tests/test_outcomes_offline.py` (caller link), `frontend/src/pages/B044Filters.test.tsx`, `frontend/src/pages/agent/CallerPanel.test.tsx`;
- database-backed tests are **BLOCKED**.

## 12. Omnichannel messaging (🟡 implemented locally 2026-12-29, not deployed; [B045](../BRDs/B045-omnichannel-conversations-and-unified-inbox.md), [B046](../BRDs/B046-social-identity-consent-and-messaging-privacy.md), [B047](../BRDs/B047-meta-lead-ads-campaign-attribution-and-marketing-analytics.md), [B048](../BRDs/B048-conversation-automation-existing-bots-and-ai-assistance.md); [T033](../TDR/T033-meta-integration-boundary.md), [T034](../TDR/T034-conversation-and-message-data-model.md), [T035](../TDR/T035-conversation-routing-presence-capacity-and-real-time.md), [T036](../TDR/T036-attribution-and-marketing-data.md))

Reconciled with the finished implementation (`apps/messaging/api/`) on 2026-12-29.

**General rules:**
- **Base path and conventions:**
  - base path `/api/v1/messaging/`;
  - T008 error envelope and `Cache-Control: no-store`;
  - staff session authentication, with CSRF on unsafe methods except the three public intake endpoints;
  - superuser and platform-staff accounts are refused by every permission class.
- **Migrations:**
  - `leads.0005`, `messaging.0001` and `messaging.0002` are prepared, not applied ([schema/omnichannel-messaging.md](./schema/omnichannel-messaging.md));
  - until `messaging.0001` is applied, the endpoints marked **(ready)** answer 409 `messaging_not_ready`;
  - `vocabulary/` and `health/` answer with `ready: false`, and `customers/{id}/conversations/` answers empty.
- **No live integration:**
  - the provider is `disabled` by default;
  - `simulated` (test fixtures) and the simulated AI engine are refused in every environment except `test`;
  - webhooks, live sending, media storage, AI and automation are all off by default (ENVIRONMENTS §2).
- **Permissions** (seeded by `messaging.0002`):
  - `messaging.handle_conversations`: Agent and Super Admin;
  - `messaging.view_all_conversations`, `messaging.assign_conversations`, `messaging.manage_channels` and `messaging.view_marketing`: Super Admin only.

  "Inbox" below means `handle_conversations` or `view_all_conversations`.
- **Visibility:** without `view_all_conversations`, an employee sees and acts only on conversations assigned to them. A conversation that is not visible returns **404 `not_found`**, the same as an unknown id (no existence leak).
- **People:** always `{id, name}`.
- **Optimistic concurrency:**
  - conversation actions carry `version`; a stale value returns 409 `conversation_changed`;
  - accounts and templates return 409 `account_changed` and `template_changed`.
- **Audit:** `messaging.*` events carry identifiers, modes and `error_code` only, never message bodies, phone numbers or tokens. Every action has an Arabic and an English label. The actions are:
  - accounts and templates: `account_created`, `account_updated`, `template_saved`;
  - conversations: `assigned`, `transferred`, `status_changed`, `thread_taken`, `thread_released`;
  - customers and leads: `customer_linked`, `customer_created`, `consent_recorded`, `lead_created`, `lead_assigned`;
  - messages: `message_sent`, `message_retried`;
  - operations: `event_reprocessed`, `ai_requested`, `deletion_request_received`.

### 12.1 Inbox (staff)
| Method and path | Permission | Request | Response |
|---|---|---|---|
| `GET vocabulary/` | Inbox, `manage_channels` or `view_marketing` | — | `{channels: [{code, platform}], statuses, modes, consent_purposes, link_kinds, lead_states, limits: {channel: {max, unit}}, first_response_target_minutes, sending_available, ai_available, can_view_all, can_assign, can_manage_channels, can_view_marketing, ready}` |
| `GET staff/` | Inbox | — | **Plain list** `[{id, name}]` of active users holding `handle_conversations`, Super Admins included. Used by every assign, transfer and lead-assignment picker |
| `GET conversations/` (ready) | Inbox. `view=unassigned` and `view=all` also need `view_all_conversations` (403 `view_not_allowed`) | `view` (`mine` default, `unassigned`, `all`, `closed`), `status`, `channel`, `account` (uuid), `q` (≤ 100), `awaiting` (bool), `page`, `page_size` (≤ 100, default 25) | `{results: [ConversationRow], count, page, page_size}`.<br>ConversationRow: `{id, channel, account: {id, display_name, platform}, contact: {display_name, username, phone_masked}, customer: {id, full_name} or null, identity_state, status, thread_owner, assigned_to: {id, name} or null, last_message_at, last_message_preview, awaiting_reply, waiting_since, over_target, window_ends_at, version}` |
| `GET conversations/{id}/` (ready) | Inbox, visible | — | ConversationRow plus:<br>• `post_permalink`, `cycle`, `cycle_opened_at`, `first_response_at`;<br>• `referral`: `{source, campaign_id, ad_id, headline}` or null;<br>• `policy`: `{can_reply, modes, window_ends_at, reason, max_length, length_unit, private_reply_available, private_reply_deadline, needs_template}`;<br>• `links`: `[{kind, object_id, label, created_at}]`;<br>• `consent` (rows per purpose);<br>• `candidates`: `[{customer_id, full_name, reason: "phone_match"}]`;<br>• `templates`: `[{id, name, language, category, parameter_count, body_preview}]`, the account's approved templates, WhatsApp only |
| `GET conversations/{id}/timeline/` (ready) | Inbox, visible | `before` (datetime), `limit` (≤ 200, default 50) | `{items, has_more}`, oldest first. Item types:<br>• `{type: "message", id, at, direction, kind, body, sender, automation, mode, delivery_status, error_code, media_state, media_mime, media_caption, reply_to_id, private_reply, observed_in_standby}`;<br>• `{type: "note", id, at, author, body}`;<br>• `{type: "event", id, at, kind, actor, from_value, to_value, reason, seconds}` |
| `POST conversations/{id}/messages/` (ready) | Inbox, visible | `request_key` (string ≤ 64), `mode` (`reply`, `human_agent`, `template`, `comment_reply`, `private_reply`), `body`, `template_id`, `template_params` [], `reply_to_id` | 201 timeline message item; 200 for a repeated `request_key`. The message is queued and delivered after commit.<br>Errors:<br>• 409 with `error.code` = the policy reason: `sending_unavailable`, `thread_owned_by_other_app`, `conversation_closed`, `window_expired`, `human_agent_tag_not_approved`, `template_required`, `consent_required`, `private_reply_used`, `private_reply_expired`, `text_too_long`, `no_inbound_yet`, `mode_not_allowed`, `empty_message`;<br>• 409 `idempotency_conflict` when a key is reused with different content |
| `POST messages/{id}/retry/` (ready) | Inbox, visible | — | Message item. 409 `not_failed` |
| `POST conversations/{id}/notes/` (ready) | Inbox, visible | `body` | 201 `{type: "note", id, at, author, body}` |
| `POST conversations/{id}/assign/` (ready) | `assign_conversations` | `user_id` or null, `reason`, `version` | Conversation detail. 400 `employee_not_eligible` |
| `POST conversations/{id}/transfer/` (ready) | Inbox, and either the current assignee (holding `handle_conversations`) or `assign_conversations`; otherwise 403 `transfer_not_allowed` | `user_id`, `reason` (required), `version` | Conversation detail, or `{transferred: true}` when the caller can no longer see the conversation |
| `POST conversations/{id}/status/` (ready) | Inbox, visible | `status` (`open`, `pending`, `closed`), `version` | Conversation detail. Reopening a closed conversation starts a new cycle |
| `POST conversations/{id}/link-customer/` (ready) | Inbox, visible. Relinking an already linked contact needs `view_all_conversations` and a reason (403 `relink_not_allowed`) | `customer_id`, `reason`, `version` | Conversation detail. The platform identity's earlier interactions are attached to the customer.<br>Errors: 404 `customer_not_found`, 409 `already_linked` |
| `POST conversations/{id}/create-customer/` (ready) | Inbox, visible | `request_key` (uuid), `full_name`, `phone`, `email` | 201 `{customer_id}`.<br>When the phone already has an owner: 409 `{"error": {"code": "phone_has_owner", "message", "fields": {"phone": ["has_owner"]}, "existing_customer_id"}}`. The screen then offers linking instead; customers are never merged |
| `POST conversations/{id}/lead/` (ready) | Inbox, visible | `request_key` (uuid), `kind` (leads follow-up kinds), `interest_summary`, `follow_up_due_at` | 201 `{opportunity_id}`; 200 on a replay. The source channel is `facebook`, `instagram` or `whatsapp`, and a conversation link is written. Audited `messaging.lead_created` |
| `POST conversations/{id}/case/` (ready) | Inbox, visible, **and `orders.manage_cases`** (403 `cases_not_allowed`). The conversation needs a linked customer (409 `customer_required`) | `request_key`, `category`, `priority`, `subject`, `description`, `order_id` | 201 `{case_id, number}`; 200 on a replay. A conversation link is written |
| `POST conversations/{id}/consent/` (ready) | Inbox, visible | `purpose`, `state` (`granted`, `withdrawn`), `evidence` (required) | 201 `{purpose, state, recorded_at}`. Inbound words such as "STOP" are never processed automatically |
| `POST conversations/{id}/take-over/`, `…/release/` (ready) | Inbox, visible | — | Conversation detail.<br>Errors:<br>• 409 `thread_control_not_supported` (not Messenger, or the provider cannot do it);<br>• 409 `sending_unavailable` |
| `POST conversations/{id}/assist/` (ready) | Inbox, visible | `kind` (`summary`, `classification`, `suggested_reply`) | 201 `{id, kind, content, created_at}`. 409 `ai_unavailable` while the engine is disabled. A suggestion is never sent automatically: the employee edits and sends it |
| `GET customers/{customer_id}/conversations/` | Inbox | — | `{results: [{id, channel, status, last_message_at, last_message_preview, assigned_to}], count_hidden}`. Covers the merged-customer group. Without `view_all_conversations`, only the caller's conversations are listed and `count_hidden` counts the rest. Empty before the migration |
| `GET my-stats/` (ready) | Inbox | `from`, `to` | `{from, to, first_response_target_minutes, employee, assigned, replied_conversations, messages_sent, first_response_avg_seconds, within_target_pct, closed, leads, orders_linked}` |

### 12.2 Channels, health and templates (`manage_channels`, Super Admin)
| Method and path | Request | Response |
|---|---|---|
| `GET channel-accounts/` (ready) | — | `{results: [AccountPayload]}`. The token is never returned.<br>AccountPayload: `{id, platform, external_id, business_account_id, display_name, status, receive_enabled, sending_enabled, effective_sending, credential_ref, token_configured, last_event_at, last_error_at, last_error_code, health_state, outbound_failed_24h, lead_submissions_waiting, version}` |
| `POST channel-accounts/` | `platform`, `external_id`, `business_account_id`, `display_name`, `status`, `receive_enabled`, `sending_enabled`, `credential_ref` (`^[A-Za-z0-9_]{0,40}$`) | 201 AccountPayload. Accounts default to `disabled`, with receiving and sending off. 409 `account_exists` |
| `PATCH channel-accounts/{id}/` | `display_name`, `status`, `receive_enabled`, `sending_enabled`, `credential_ref`, `version` | AccountPayload. `effective_sending` stays false while live sending is off. 409 `account_changed` |
| `GET health/` | — | `{generated_at, global, events: {events_24h, failed, pending_retries, ignored_24h}, accounts: [AccountPayload], ready}`.<br>`global`: `{provider, webhooks_enabled, webhook_endpoint_open, app_secret_configured, verify_token_configured, live_sending, sending_available, human_agent_tag_approved, leads_retrieval_approved, graph_version, ai_engine, ai_available, automation_inbound_configured, automation_outbox_configured, media_storage, activation_approved, erasure_enabled, message_retention_days, raw_payload_retention_days}`. The last four were added on 2026-12-29 (validation) |
| `GET webhook-events/` (ready) | `status`, `page`, `page_size` | `{results: [{id, source, object_type, received_at, status, attempts, next_attempt_at, last_error, processed_at, item_count}], count, page, page_size}`. The payload is never returned |
| `POST webhook-events/{id}/reprocess/` (ready) | — | Event row. 409 `already_processed` |
| `GET templates/` (ready) | — | `{results: [{id, channel_account_id, channel_account: {id, display_name}, name, language, category, status, body_preview, parameter_count, version, updated_at}]}` (`channel_account` added 2026-12-29) |
| `POST templates/` | `channel_account_id`, `name`, `language`, `category`, `status`, `body_preview` | 201 template row. 409 `template_exists` |
| `PATCH templates/{id}/` | Same fields, all optional, plus `version` | Template row. 409 `template_changed` |

### 12.2a Channel status (Digital Channels, 2027-01-01)
| Method and path | Permission | Request | Response |
|---|---|---|---|
| `GET channels/status/` | Inbox, `manage_channels` or `view_marketing` | — | `{platforms: [{platform (whatsapp, facebook, instagram), channels: [code], state (connected, not_active, not_connected), accounts, sending_available, conversations: {total, open, awaiting_reply, last_message_at} or null}], provider_connected}`. `state` is `connected` only when the provider is not `disabled` and an active account receives events. `conversations` counts all conversations for `view_all_conversations`, the caller's assigned ones for other inbox users, and is null otherwise. Read-only; no identifiers, credentials or diagnostics. Works before any account is connected |

### 12.3 Lead Ads and analytics
| Method and path | Permission | Request | Response |
|---|---|---|---|
| `GET lead-ads/` (ready) | `view_marketing` | `status`, `page`, `page_size` | `{results: [{id, account: {id, display_name}, leadgen_id, form_id, ad_id, campaign_id, campaign_name (from imported ad insights; added 2026-12-29), status, full_name, has_phone, has_email, customer_id, opportunity_id, error_code, created_time, created_at}], count, page, page_size}`. Phone and e-mail are never returned |
| `POST lead-ads/{id}/assign/` (ready) | **`view_marketing` and `orders.supervise_work`** | `user_id` | `{opportunity_id}` (source channel `meta_lead_ad`).<br>Errors: 409 `lead_not_waiting`, 400 `employee_not_eligible` |
| `POST lead-ads/{id}/retry/` (ready) | `view_marketing` | — | `{id, status, error_code, opportunity_id}`. 409 `lead_not_retryable` |
| `GET analytics/overview/` (ready) | `view_all_conversations` | `from`, `to`, `channel` | `{from, to, first_response_target_minutes, channels: [{channel, inbound, outbound, opened, closed, first_response_avg_seconds, first_response_median_seconds, within_target_pct, awaiting_reply_now, unassigned_now}], totals}`. Only this endpoint applies the `channel` filter |
| `GET analytics/employees/` (ready) | `view_all_conversations` | `from`, `to` | `{from, to, first_response_target_minutes, employees: [the my-stats row, without from and to]}` |
| `GET analytics/marketing/` (ready) | `view_marketing` | `from`, `to` | `{from, to, campaigns: [{campaign_id, campaign_name, spend, currency, leads, conversations, opportunities, won, quotations, orders, revenue, cost_per_lead, return_on_spend}], totals (with `currency` when every campaign shares one, else empty), revenue_basis: "native_delivered_completed"}`.<br>Money values are strings with two decimals. Revenue counts only Engagement Center orders that are delivered or completed; website sales are not attributed |

`from` and `to` (analytics and `my-stats`) accept an ISO date-time or a calendar date. A bare date in `to` includes that whole day (the end becomes the next midnight, exclusive); the default range is the last 30 days up to now (corrected 2026-12-29).

### 12.4 Public intake (machine-to-machine; no session; CSRF exempt; throttled)
| Method and path | Rules | Responses |
|---|---|---|
| `GET webhooks/meta/` | Verification handshake: `hub.mode=subscribe`, and `hub.verify_token` equal to `FTEC_META_WEBHOOK_VERIFY_TOKEN` (constant-time comparison) | 200 `text/plain` with `hub.challenge`; 403 `verification_rejected`. **404 while disabled:** `FTEC_MESSAGING_WEBHOOKS_ENABLED` false, or the app secret missing |
| `POST webhooks/meta/` | • Body ≤ 1 MiB.<br>• `X-Hub-Signature-256: sha256=<hex>` must equal HMAC-SHA256(`FTEC_META_APP_SECRET`, raw body), compared with `compare_digest`.<br>• The event is stored (deduplicated by body hash) and processed after commit.<br>• **Echoes of the CRM's own sends** are skipped before any processing: Messenger or Instagram `is_echo` with `app_id` equal to `FTEC_META_APP_ID`. Echoes from other apps, such as the existing bots, are recorded as automation messages | 200 `{"received": true}`, also for a repeated body.<br>Errors: 401 `webhook_rejected`; 413 `payload_too_large`; 400 `webhook_malformed`; 404 while disabled.<br>Throttle `meta_webhook` (`FTEC_META_WEBHOOK_RATE`, 600/min) |
| `POST webhooks/meta/data-deletion/` | Meta `signed_request` (form-encoded as Meta sends it, or JSON), verified with HMAC-SHA256 and the app secret | 200 `{url, confirmation_code}`. `url` is `FTEC_APP_BASE_URL` (or, when that is unset, the request's own origin) + `/data-deletion/<code>`. The request is recorded for review (§12.5). Errors: 401 `webhook_rejected`; 404 while disabled |
| `GET data-deletion/{code}/` (added 2026-12-29) | Public status lookup behind Meta's status URL. The 20-hex-character confirmation code is the only key. Throttle `meta_webhook` | 200 `{confirmation_code, status, received_at, completed_at}`, where `status` is `received`, `in_review` or `completed`. 404 for an unknown code or before `messaging.0001`. Nothing else is revealed |
| `POST automation/events/` | Optional n8n boundary (B048), closed unless `FTEC_MESSAGING_AUTOMATION_SECRET` is set.<br>• Headers: `X-FTEC-Timestamp` (Unix seconds, ±300 s) and `X-FTEC-Signature: sha256=<hex>` = HMAC-SHA256(secret, `timestamp + "." + raw body`).<br>• `event_id` is idempotent.<br>• Types: `handoff_requested {platform, account_external_id, scoped_id, reason}` and `bot_message_recorded {platform, account_external_id, scoped_id, provider_message_id, text, occurred_at}` | 200 `{received: true, duplicate, status}`; 404 while closed.<br>Throttle `automation_webhook` (`FTEC_AUTOMATION_WEBHOOK_RATE`, 300/min). n8n never accesses the database |

**Owner activation gate (2026-12-29).** Outside the test environment, the endpoints in this table answer 404 unless `FTEC_MESSAGING_ACTIVATION_APPROVAL` records the owner's activation approval, whatever the other switches say. This covers the Meta handshake and webhook, the data-deletion callback and the automation endpoint. The same rule applies to the Meta provider and the automation outbox.

### 12.5 Privacy: data-deletion requests and erasure (added 2026-12-29; `manage_channels` **and** `view_all_conversations`; ready)
| Method and path | Request | Response |
|---|---|---|
| `GET privacy/deletion-requests/` | `status` (empty or a deletion state), `page`, `page_size` | `{results: [{id, confirmation_code, status, received_at, note, completed_at, contacts_erased, handled_by: {id, name} \| null}], count, page, page_size, erasure_enabled}` |
| `POST privacy/deletion-requests/{id}/status/` | `status` (`in_review` or `completed`), `note` (required for `completed`, ≤ 500) | Request row. Errors: 400 `invalid_value`; 409 `request_completed`; 404 |
| `POST conversations/{id}/erase-contact/` | `reason` (required, ≤ 500), `deletion_request_id` (optional) | 200 `{erased: true, counts: {conversations, messages, notes, suggestions, webhook_payloads, automation_payloads}}`. Content is redacted in place on every conversation of the person and nothing is deleted. A linked request is completed. Audit `messaging.contact_erased` records counts only.<br>Errors: **409 `erasure_not_approved`** while `FTEC_MESSAGING_ERASURE_ENABLED` is off (default; B046/B025 open); 409 `already_erased`, `request_completed`; 404 |
| Timeline items | — | Message items add `redacted` (bool). Note items add `redacted`; their `body` is empty when redacted |

### 12.6 Changes to existing endpoints
- **My work (§11):** `GET /api/v1/crm/my-work/` adds `conversations` `{open, awaiting_reply, over_target}`. It is null without `handle_conversations` and until `messaging.0001` is applied.
- **Team workload (§11):**
  - holders of `handle_conversations` are now listed;
  - each employee row adds `conversations_open`;
  - the response adds `conversations_unassigned` (null before the migration);
  - `open_items` is unchanged.
- **Work transfer (§8):**
  - the handover kinds add `conversations`, offered on the work-transfer screen;
  - `open_work` returns a `conversations` count (0 before the migration);
  - transferring moves open and pending conversations through `messaging.services.transfer_open_conversations` (audited) and returns `{moved, skipped}`;
  - the kind is skipped before the migration.
- **Sales workspace (§10):** `POST /api/v1/crm/sales-workspace/outcomes/` accepts an optional `conversation_id`.
  - Conversation access is checked before the transaction.
  - After a successful outcome, the created opportunity, quotation, reservation or order is linked to the conversation in the same transaction, with idempotent link rows. This step is skipped while messaging is not available.
  - On the `facebook` and `instagram` sales channels, the opportunity source becomes `facebook` or `instagram` only once `messaging.0001` (and therefore `leads.0005`) is applied. Before that it stays `other`. The mapping is `orders.vocabulary.SOCIAL_OPPORTUNITY_SOURCE_OF`, guarded by `orders.workspace.opportunity_source`.
- **Customer 360:** a Conversations tab, served by `customers/{customer_id}/conversations/` above.

**Real-time:** after commit, a data-free refresh hint with topic `conversations` goes to the assignee's group and the operations group on `/ws/live/`. When it is unavailable, screens poll every 30 s.

**Tests (2026-12-29):**
- **Backend offline:** 132 messaging tests in `backend/apps/messaging/tests/`, all passed:
  - `test_pure_offline.py`: 80;
  - `test_api_offline.py`: 46;
  - `test_reconciliation_offline.py`: 6 (own-echo skipping, social lead-source guard).

  The full offline suite ran 1,314 tests: OK (skipped=1).
- **Frontend:** `frontend/src/pages/Messaging.test.tsx`, plus additions to `SalesWorkspace.test.tsx`. Full vitest run: 39 files, 433 tests passed.
- **Database-backed:** `test_scenarios_db.py` (19 tests, tag `cloud`) is **BLOCKED**, because there is no isolated database. The scenarios are listed in [integration/omnichannel-test-scenarios.md](./integration/omnichannel-test-scenarios.md).

## 13. Shopify commerce (🟡 implemented locally 2026-12-30, not deployed; [B049](../BRDs/B049-shopify-commerce-integration.md), [T037](../TDR/T037-shopify-commerce-integration-architecture.md))

**General rules:**
- Base path `/api/v1/shopify/`; T008 envelope; staff session authentication with CSRF on unsafe methods, except the public webhook endpoint.
- Inbound only: no endpoint writes to Shopify.
- Migrations `shopify.0001`, `shopify.0002`, `crm.0011` and `unified.0007` are prepared, not applied ([schema/shopify-commerce.md](./schema/shopify-commerce.md)).
- Permissions (seeded by `shopify.0002`, Super Admin only): `shopify.manage_stores` (stores, events, runs, privacy requests, abandoned checkouts) and `shopify.view_reports` (store report, store options).
- Audit actions (identifiers and codes only, never personal data or secrets): `shopify.store_created`, `store_updated`, `store_status_changed`, `sync_started`, `event_reprocessed`, `privacy_request_completed`, `checkout_follow_up`.
- Everything is off by default (ENVIRONMENTS §2, [integration/shopify-setup.md](./integration/shopify-setup.md)).

### 13.1 Webhook intake (public)
| Method and path | Authentication | Response |
|---|---|---|
| `POST webhooks/` | `X-Shopify-Hmac-Sha256` (base64 HMAC-SHA256 of the raw body with the store's client secret; the previous secret is accepted during a rotation), `X-Shopify-Shop-Domain` binds the store; `X-Shopify-Topic` and `X-Shopify-Webhook-Id` required | 200 `{received: true}` (also for a repeated webhook ID, stored once per store). **404** while the endpoint is off (global switch or no activation approval). **401** `shopify_webhook_unauthorized` for an unknown store, a store whose webhooks are off or that is disabled or uninstalled, or a bad signature (same answer for all). **413** over 1 MiB. **400** `shopify_webhook_malformed` (missing headers, not a JSON object). Throttle `shopify_webhook`. Processing is asynchronous |

### 13.2 Administration (`shopify.manage_stores`)
| Method and path | Request | Response |
|---|---|---|
| `GET overview/` | — | `{stores: [StoreRow], ...counts}`. StoreRow: `id, ref, shop_domain, name_ar, name_en, currency, status, webhooks_enabled, sync_enabled, health, health_reasons, last_import_at, last_reconcile_at, last_event_at, last_error, ...` (no secret; `credential_ref` only) |
| `POST stores/` | `ref`, `shop_domain` (`*.myshopify.com`), `name_ar`, `name_en`, `currency`, `credential_ref` | 201 StoreRow (status `disabled`, switches off). 409 `shopify_store_exists`; 400 field codes `invalid`/`required` |
| `GET stores/{id}/` | — | StoreRow (now also `open_identity_changes`) plus `runs` (latest 20): `{id, kind, status (queued, running, completed, failed), started_at, finished_at, counts, error_code, current_resource, progressed_at, records, withheld_fields}`. The screen polls it while a run is queued or running |
| `PATCH stores/{id}/` | `name_ar`, `name_en`, `currency`, `credential_ref` | StoreRow |
| `POST stores/{id}/switches/` | `status` (`disabled`, `active`, `paused`), `webhooks_enabled`, `sync_enabled` | StoreRow. Turning anything on needs the activation approval: 409 `shopify_activation_not_approved`. Activating a store shows the Shopify channel. A store with status `closed` (a former store kept for its history, 2026-12-30) refuses every change: 409 `shopify_store_closed`; its StoreRow shows `status: closed` and the health reason `store_closed`. No endpoint was added for the historical import, which is a management command only |
| `POST stores/{id}/sync/` | `kind` (`initial_import`, `reconcile`) | **202** `{id, status, error_code, counts}` with status `queued`: the run is executed by the background worker (finalisation 2026-12-30; previously 200 with the run executed within the request). 409 `shopify_sync_unavailable` (field `store`: `activation_not_approved`, `sync_switched_off`, `provider_unavailable`, `store_not_active`, `store_sync_off`) or `shopify_sync_busy` (a run is already queued or running). Run outcomes: `completed`, or `failed` with `error_code` (`worker_not_started`, `interrupted`, `queue_unavailable`, provider codes, or an unavailability reason when switched off while queued) |
| `GET identity-changes/` | `store` (uuid), `status` (`open`, `reviewed`), `page`, `page_size` (≤ 100) | Paged `{results: [{id, store_ref, store_name_ar, store_name_en, customer_id, customer_name, record (customer, order), field (name, phone, email, *), rule, status, outcome, detected_at, reviewed_at}], count, page, page_size}`. Values are never returned (SH-9) |
| `POST identity-changes/{id}/review/` | `outcome` (`crm_updated`, `no_change`) | `{id, status, outcome}`; audited `shopify.identity_change_reviewed`. 409 `shopify_identity_change_reviewed`; 400 for another outcome. Changes nothing in the CRM customer |
| `GET events/` | `store` (uuid), `status` (`received`, `processed`, `ignored`, `failed`), `page`, `page_size` (≤ 100) | Paged `{results: [{id, store, topic, status, attempts, last_error, received_at, processed_at, next_attempt_at}], count, page, page_size}` (no payload) |
| `POST events/{id}/reprocess/` | — | `{status}`. 409 `shopify_not_reprocessable` unless the event failed |
| `GET privacy-requests/` | `status` (`open`, `completed`), paging | Paged privacy requests (kind, store, received, status, redacted records) |
| `POST privacy-requests/{id}/complete/` | — | `{id, status}`. 409 when already completed |
| `GET checkouts/` | `source` (Global Channel Selector value; 400 `invalid_channel`), `store` (ref), `state` (`abandoned`, `recovered`), `date_from`, `date_to`, paging | Paged abandoned checkouts with store, `reference`, contact name, total, lines, linked customer, follow-up state (`follow_up_owner_id`, `follow_up_owner_name`, `follow_up_status`, `follow_up_due_at`), and `sources`: the sources that hold abandoned checkouts (today `["shopify"]`). A source without checkouts (Kent WNL, Kent Fine Touch, `direct`, `historical`) returns an empty page; `websites` and all sources include Shopify (2027-01-01, additive) |
| `GET checkouts/{checkout_key}/` | — | One checkout, read only (2027-01-01): the list fields plus `contact_email`, `contact_phone`, `redacted_at`, `followed_up_by_name`, `store_status`, lines with `price`, `follow_up` (`{opportunity_id, owner: {id, full_name}, status, follow_up_due_at, follow_up_done_at}` or null) and `can_follow_up`. Never the recovery link. 404 for an unknown or removed checkout |
| `POST checkouts/{checkout_key}/follow-up/` | `owner_id` (uuid); optional `due_at` (ISO instant), `expected_owner_id` (uuid or null), `reason` (≤ 500). Also needs `orders.supervise_work` | 201 `{opportunity_id, created: true, follow_up}`; 200 `{created: false, follow_up}` when it already exists. Without `due_at`: the original behaviour (an opportunity for the employee). With `due_at` (2027-01-01, additive): the follow-up is scheduled for an employee who handles calls (400 `owner_id: owner_not_eligible`, `due_at: follow_up_in_past` / `follow_up_too_far`), or reassigned when `expected_owner_id` is the current employee (409 `follow_up_changed` when it changed meanwhile); 409 `checkout_already_followed_up` for a second first request, 409 `follow_up_exists` when the employee already has an open follow-up for the customer (nothing is created). 409 `checkout_completed`; 400 field `owner` for an inactive or unknown employee. Audited (`shopify.checkout_follow_up`, `shopify.checkout_follow_up_assigned`, `shopify.checkout_follow_up_reassigned`). Never automatic |

### 13.3 Reports and customer data
| Method and path | Permission | Request | Response |
|---|---|---|---|
| `GET report/` | `shopify.view_reports` | `store` (ref), `date_from`, `date_to` (400 `date_to: before_start`) | `{stores: [{store_ref, name_ar, name_en, currency, orders, order_value, confirmed_sales, confirmed_sales_value, open_orders, cancelled_orders, returned_orders, collected_value, gateway_verified_value, staff_verified_value, orders_with_refunds, customers, refunds, refund_value, payments_to_verify, abandoned_checkouts, abandoned_value, recovered_checkouts, followed_up_checkouts}], campaigns: [{store_ref, utm_source, utm_medium, utm_campaign, orders, confirmed_sales, confirmed_sales_value}]}`. Figures come from the same financial facts as the dashboard |
| `GET stores/options/` | `shopify.view_reports` | — | `{stores: [{ref, name_ar, name_en, currency}]}` |
| `GET customers/{customer_id}/checkouts/` | `business.view_customers` | — | `{results: [...]}`, the abandoned checkouts of the customer's linked Shopify accounts. Without `business.view_sales`, `total_price` is null and lines carry title and quantity only |

### 13.4 Historical data of closed stores (`shopify.view_reports`, 2027-01-01)
Read-only business views of stores with status `closed` (the former store), available whatever the live switches, the activation approval or the provider say. Lists are paged `{results, count, page, page_size}` (`page_size` ≤ 100); `store` is a store ref, `date_from`/`date_to` are Cairo dates (400 `date_to: before_start`), `q` ≤ 100 characters; "plus" means in addition to `store`, `q` and the dates. Amounts are decimal strings in the store currency; figures come from the same financial facts as the dashboard (a recognised order is a confirmed sale on basis `shopify_history_recognition`).
| Method and path | Request | Response |
|---|---|---|
| `GET history/stores/` | — | `{stores: [{ref, name_ar, name_en, currency, status, last_import_at, batches, imported_at, held_orders, linked_orders}]}` |
| `GET history/overview/` | `store`, `date_from`, `date_to` | `{totals, trend, by_class, by_payment_status, by_fulfilment_status, top_products, discount_codes, campaigns, checkouts}`.<br>• `totals`: `orders, order_value, recognised_sales, recognised_value, cancelled_orders, cancelled_value, open_orders, outstanding_value, outstanding_orders, collected_value, discount_value, discounted_orders, shipping_value, crm_customers, store_customers, buyers, first_order_at, last_order_at, currency, currencies, average_recognised_value, average_order_value`;<br>• `trend`: `[{month, orders, order_value, recognised_sales, recognised_value}]` (Cairo months);<br>• `by_class`: `[{financial_class, orders, value}]`; `by_payment_status` and `by_fulfilment_status`: `[{status, orders, value}]`;<br>• `top_products`: `[{title, quantity, value, orders}]` (non-cancelled lines, top 10); `discount_codes`: `[{code, orders, value}]`; `campaigns`: `[{utm_source, utm_medium, utm_campaign, orders, recognised_sales, recognised_value}]`;<br>• `checkouts`: `{checkouts, value, recovered}` |
| `GET history/orders/` | plus `financial_class` (`confirmed`, `open`, `cancelled`, `returned`, `not_paid`, `unclassified`), `payment_status`, `fulfilment_status`, `recognised` (bool) | Rows `{key, name, contact_name, currency, total, total_discounts, financial_status, fulfilment_status, cancelled_at, placed_at, sale_key, customer_id, customer_name, financial_class, is_historical_recognition, receivable_amount, collected_amount, lines}` |
| `GET history/orders/{order_key}/` | — | The order with its financial facts, `customer_name`, `store_ref`, `store_name_ar`, `store_name_en`, shipping city, province and method, note, tags, contact e-mail and phone, cancel reason and gateways; `lines: [{key, title, variant_title, sku, quantity, price, total_discount, value, product_id}]`, `transactions: [{key, kind, status, gateway, payment_method, amount, currency, processed_at, gateway_verified}]`, `recognition: {basis, net_amount, approval_reference, recognised_at}` or null. 404 `not_found` for an unknown key or an order of a store that is not closed |
| `GET history/customers/` | `store`, `q`, `linked` (bool) | Rows `{key, name, email, phone, created_at, email_marketing, customer_id, crm_name, lifecycle_stage, orders, order_value, recognised_sales, recognised_value, last_order_at}` |
| `GET history/products/` | `store`, `q`, `status` | Rows `{key, title, handle, status, product_type, vendor, variants, price_min, price_max, inventory, image, images, sold_quantity, sold_value, orders, master_product_id, link_status}`. Historical prices and inventory only, never the operational catalogue; the screen does not load `image` from the store's servers |
| `GET history/transactions/` | plus `kind`, `status` | Rows `{key, order_key, order_name, contact_name, kind, status, gateway, payment_method, amount, currency, processed_at, gateway_verified, sale_key}` and `summary: [{kind, status, records, amount}]`. A Shopify `success` is evidence recorded by the store, never a CRM verification |
| `GET history/checkouts/` | `store`, `q`, dates | Rows `{key, contact_name, currency, total_price, lines, created_at, completed_at, state (abandoned, recovered), opportunity_id, customer_id, customer_name}`. Evidence only; no follow-up is created |
| `GET history/discounts/` | `store` | Rows `{key, code, value, value_type, discount_type, status, times_used, usage_limit, once_per_customer, minimum_requirement, starts_at, ends_at, orders, order_discount_value}` and `codes_not_exported: [{code, orders, order_discount_value}]` (codes used by orders but absent from the discount export) |

**Changes to existing contracts:**
- The channel selector, sales lists, sale drawer, dashboard and exports accept source `shopify` once the channel is active (hidden until a store is activated).
- The Customer 360 timeline gains entry type `abandoned_checkout` (status `abandoned` or `recovered`).
- Shopify cash-on-delivery orders are eligible for the D-A collection verification.

**Tests:** `apps/shopify/tests/test_offline.py` (offline), `test_shopify_db.py`, `test_shopify_finalisation_db.py` and `test_history_dashboard_db.py` (tag `cloud`; executed on isolated databases on 2026-12-30 and 2027-01-01, BLOCKED against the shared database).

**Export label change (2026-12-30):** the scope `websites` is labelled "All online stores" / "كل المتاجر الإلكترونية" in exports and "All online stores" / "جميع المتاجر الإلكترونية" on screen (value unchanged).
