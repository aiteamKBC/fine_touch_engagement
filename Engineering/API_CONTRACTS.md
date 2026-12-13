# API Contracts

Last updated: 2026-12-13. Governed by:
- [T008](../TDR/T008-api-design-conventions.md) (**Accepted 2026-12-12**)
- [T007](../TDR/T007-validation-strategy.md) (Accepted)
- [T018](../TDR/T018-same-origin-frontend-backend-topology.md) (Accepted)
- [T004](../TDR/T004-authentication-session-cookies-email-login-argon2.md) and [T005](../TDR/T005-authorization-and-roles.md) (Implemented)

> **Implemented:** health (public minimal probe, Super Admin system status, WebSocket), the complete Phase 2 identity and access API (§3), and the Phase 3A operations, presence and simulated-call API (§4, [T021](../TDR/T021-simulated-telephony-presence-and-call-operations.md)). Frontend contracts (Zod): `frontend/src/features/auth/api.ts`, `frontend/src/features/users/api.ts` and `frontend/src/features/calls/api.ts`.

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
| `POST auth/login/` | public, CSRF, throttled | `{"email", "password"}` | `{"state", "user"}`. `user` is returned only when `authenticated`. Errors: 401 `authentication_failed`. Lockout: 5 failures → 15 min. |
| `POST auth/mfa/verify/` | pending MFA step | `{"code"}` or `{"recovery_code"}` | `{"state": "authenticated", "user"}`. Errors: 401 `mfa_failed` (5 failures end the attempt and count as a failed sign-in), 401 `login_step_expired` (5 min). |
| `POST auth/mfa/enrollment/` | pending enrollment step | `{}` | `{"secret", "provisioning_uri", "qr_svg"}`. `qr_svg` (added 2026-12-12) is the provisioning URI as an SVG QR code rendered on the server. Shown once; restarting replaces the unconfirmed secret. |
| `POST auth/mfa/enrollment/confirm/` | pending enrollment step | `{"code"}` | `{"state": "authenticated", "user", "recovery_codes": [10]}`. Codes are shown once. |
| `POST auth/mfa/recovery-codes/` | signed in | `{"code"}` (current TOTP) | `{"recovery_codes": [10]}`. Previous codes are revoked. |
| `POST auth/logout/` | any | — | 204 |
| `GET auth/me/` | signed in | — | `CurrentUser` |
| `PATCH auth/me/` | signed in | `{"preferred_language": "ar" \| "en"}` | `CurrentUser` |
| `POST auth/password/change/` | signed in | `{"current_password", "new_password"}` | 204. Other sessions are revoked; the current session continues. |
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
| `GET audit-events/` | `action` (prefix, e.g. `auth.`), `outcome`, `actor`, `user`, `cursor` | Page of `AuditEvent` = `{"id", "occurred_at", "actor": {"id", "email"} \| null, "actor_type", "action", "outcome", "target_type", "target_id", "ip_address", "metadata"}` |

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
- `CallDetail` = `Call` + `{"initiated_by": person | null, "events": [{"id", "event_type", "source": provider|agent|system, "occurred_at", "actor": person | null, "applied": bool}]}`.
- `Overview`:
  - Fields: `{"server_time", "day_start", "simulation", "agents", "calls", "agent_rows", "live_calls": [Call], "recent_calls": [Call ×8]}`.
  - `agents` = `{"total", "available", "busy", "on_call", "on_break", "offline"}`, counting active users with `calls.handle_calls` by effective state.
  - `calls` = `{"incoming", "outgoing", "active", "completed", "missed", "average_talk_seconds": int | null}`. These are today's figures since `day_start` (00:00 Cairo). `missed` = inbound missed + declined. `active` = all calls open now. The average covers today's completed calls.
  - `agent_rows`: `[{"id", "full_name", "state", "state_since", "connection_lost", "current_call": Call | null, "calls_today", "last_call_at"}]`.

Error codes added in Phase 3A: `invalid_phone_number` (400, `fields.number`), `invalid_presence_state` (400), `presence_on_call`, `presence_not_ready`, `agent_unavailable`, `call_in_progress`, `invalid_call_state`, `call_ended` (all 409).
