# Security

Last updated: 2026-12-12. Governed by:
- [T004](../TDR/T004-authentication-session-cookies-email-login-argon2.md) and [T005](../TDR/T005-authorization-and-roles.md) (Implemented 2026-12-12)
- [T014](../TDR/T014-security-baseline.md) (Accepted 2026-12-12; partially implemented)
- [T019](../TDR/T019-django-admin-and-break-glass-administration.md) (Implemented)
- BRDs B011–B015 (approved and implemented in Phase 2)

## 1. Principles
- Server-side enforcement of authentication, authorization and validation. Frontend guards and Zod are UX only.
- Least privilege for users, DB roles and service credentials.
- No shared or default passwords (B011). No secrets in the repository.
- Personal data minimised, access audited, retention bounded (B015, B025 open).
- Independence: no LMS/KBC credentials, databases or infrastructure (B007).

## 2. Implemented controls (Stage B foundation)
| Control | Implementation | Evidence |
|---|---|---|
| Password hashing | Argon2id first in `PASSWORD_HASHERS` | test `test_password_is_hashed_with_argon2` |
| Password policy | Django validators; minimum length 12 | test `test_password_policy_minimum_length_12` |
| No default passwords | Users without a password get an unusable hash; superuser creation requires a password | tests `test_new_user_defaults`, `test_superuser_requires_password` |
| Inactive by default | `is_active=False` until activation (B011); inactive users cannot authenticate | test `test_authenticate_requires_active_account` |
| Case-insensitive unique email | `UNIQUE(email)` + `CHECK(email = lower(email))` | DB tests |
| Sessions | DB-backed; `ftec_session` HttpOnly, SameSite=Lax; Secure by default (`DJANGO_SECURE_COOKIES`, default true) | settings test |
| CSRF | Middleware on; `ftec_csrftoken` readable by the SPA, sent as `X-CSRFToken` on unsafe methods | frontend `http.test.ts` |
| Deny-by-default API | DRF default `IsAuthenticated`; public endpoints opt out explicitly | settings test |
| No Django admin, no self-registration | `django.contrib.admin` not installed; no register route | test `test_no_self_registration_or_admin_routes` |
| WebSocket origin check | `AllowedHostsOriginValidator`; foreign origin rejected | test + live check |
| Security headers | `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin` | live response headers |
| Health endpoint hygiene | Public probe `GET /api/v1/health/` returns only `{"status": "ok" \| "degraded"}`: no dependency names, versions or times; no cookies; no-store. Detailed diagnostics are restricted (§4) | `PublicHealthProbeTests` |
| Secrets | `.env` git-ignored (server: secret store); `.env.example` has placeholders only; `SECRET_KEY` required (no default); configuration errors never echo URLs or passwords | `.gitignore`, `config/env.py`, `test_config.py` |
| Database transport | Neon over TLS: `sslmode` must be `require`/`verify-ca`/`verify-full` (anything weaker refused) + `channel_binding=require`; client TLS verified (libpq 18.4). `verify-full` recommended on the Linux server (fails on Windows: no system CA store in libpq) | `config/env.py`, `.local` evidence |
| Database target pinning | Host must be `*.neon.tech`; endpoint must equal `FTEC_DATABASE_NEON_ENDPOINT_ID`; `migrate` verifies project/branch/endpoint over SQL and requires direct (non-pooled) access | `database_target.py`, `migrate` override, tests |
| No silent fallback | No default settings module, no local DB/Redis defaults; Celery refuses to publish or start without a broker | `test_config.py` |
| Test isolation | `IsolatedTestRunner` refuses non-test settings; test DB must be a dedicated Neon branch/endpoint different from development (else DB tests BLOCKED); eager in-memory Celery | `config/test_runner.py`, `config/settings/test.py` |
| Supply chain | Exact pins + lockfiles; `npm audit`: 0 vulnerabilities; `pip check` clean | DEPENDENCIES.md |

`manage.py check --deploy` on development settings reports the expected HTTP-only warnings (HSTS, SSL redirect, secure cookies, DEBUG). There are no production settings yet (production blocked on B016). These must pass before any deployment (T014).

## 3. Authentication controls (🟢 implemented in Phase 2, 2026-12-12)
| Control | Implementation | Verified by |
|---|---|---|
| Sign-in | Email and password. Argon2id hashes. Generic error that never reveals whether an account exists, is locked or is inactive. The password is hashed on **every** path (unknown email, locked, not yet activated), so timing does not reveal account state (fix 2026-12-12). Django native superuser/staff accounts have no application role: they cannot sign in, keep a session or pass permission checks, and `create_superuser` is disabled (fix 2026-12-12). | offline regression tests; DB tests (blocked) |
| CSRF | Enforced on **every** state-changing endpoint, including the anonymous sign-in, MFA and link endpoints (prevents login CSRF). | offline test `test_login_requires_csrf_token` |
| Brute force | **Shared office (2026-12-18, owner prompt "Master Implementation, Remediation & Operational Readiness", 2026-12-18):** many employees sign in from one office IP, so the IP is no longer what locks people out. Failures are counted per **source** (account + hashed client IP, cache, 15 min): 5 failures lock that source only, so a mistyping colleague or an attacker elsewhere cannot lock a legitimate employee out. An account-wide lock (DB, 15 min) still applies after **20** password failures from any source. The audit event records the scope. Throttles: per client IP 120/min (`FTEC_AUTH_IP_RATE`) and per IP + email 10/min (`FTEC_AUTH_ACCOUNT_RATE`). A successful sign-in clears the source counter. Previously: 5 consecutive failures locked the account for 15 min (B013). **Wrong MFA codes count against the same per-account counter**, and a locked account ends every open MFA challenge, so parallel challenges cannot multiply guesses (fix S1, 2026-12-12). Throttles use the in-process cache until server Redis exists and are keyed on the trusted client IP (below). Wrong MFA codes keep the original 5-failure account limit. | offline regression tests; DB test (blocked) |
| Client IP (B1, fixed 2026-12-12) | One rule for the audit log and throttling (`apps.core.request_context.client_ip`). `FTEC_TRUSTED_PROXY_COUNT=0` (default, local preview): `X-Forwarded-For` is ignored. On the server set it to the number of trusted proxies (1 for nginx appending with `$proxy_add_x_forwarded_for`); only that hop is used, and client-supplied entries to its left never are. DRF `NUM_PROXIES` is set to the same value. | offline spoofing tests |
| Sessions | DB sessions, with the key rotated at each sign-in step. **One active session per user** (`accounts_usersession` partial unique; a newer sign-in revokes the older one). Idle limit: Super Admin 30 min, Agent 8 h. Absolute limit 12 h. Enforced per request by middleware. Super Admin can revoke a user's sessions. **Automatic refreshes no longer keep a session alive (2026-12-18):** after 60 s without input the interface marks its background requests `X-FTEC-Activity: idle`, which are authorised but do not move `last_seen`, so an unattended screen still reaches the idle limit. The live-updates WebSocket checks the session when it connects and again every 60 s, and closes when it has ended. | policy unit tests; DB tests (blocked) |
| MFA (Super Admin, mandatory, B014) | TOTP per RFC 6238 computed by **PyOTP** (owner-approved 2026-12-12; earlier: standard library, same parameters), ±1 step drift, replay protection (`last_used_counter`). Enrollment shows a **QR code rendered on the server** (`qrcode`, SVG, no external service) and the manual setup key. Secret encrypted at rest with Fernet (`FTEC_MFA_ENCRYPTION_KEY`; no fallback, system check `core.E002`). Enrollment is forced at first sign-in. 10 single-use recovery codes, stored as SHA-256 and shown once. Regenerating codes requires a current code. MFA reset and password recovery for Super Admin accounts (current or former) are **break-glass only** (`recover_super_admin`), never in the application (fix S2, 2026-12-12). The authenticated session is created only after the second factor. | RFC test vectors; crypto tests |
| Activation and recovery links | 256-bit random tokens, stored only as SHA-256. Single use. Expiry: 48 h (invitation), 24 h (recovery). At most one open link per user (partial unique). The token is carried in the URL fragment, removed from the address bar on load and posted in the body only. Manual delivery (B012 C). | frontend test; DB tests (blocked) |
| Passwords | Django validators (minimum length 12, common-password list, numeric-only, similarity to name or email). No default or shared passwords; new accounts have unusable passwords. A change or recovery revokes the other sessions. A role change also revokes open password-recovery links (2026-12-18). Every password field has a Show/Hide control that changes only the input type (nothing stored or logged). |
| Return after sign-in (2026-12-18) | The page requested before sign-in is kept through MFA and opened afterwards only if it is an internal path (starts with one `/`, no backslash or control character, not a sign-in or link page, ≤2,000 characters); the page guard and the backend still check permission. The MFA pages offer "Use a different account", which signs the pending session out. | frontend tests |
| Browser policy (2026-12-18) | nginx sends a Content-Security-Policy for the application (`default-src 'self'`, no inline scripts, `frame-ancestors 'none'`, `object-src 'none'`, requests to the same origin plus `wss:` WebSockets, HTTPS images for product media). HSTS stays at 3600 s until HTTPS is proven stable on the server; raising it to one year is a deployment step. | config review | unit/DB tests |
| Bootstrap and recovery (T019) | `bootstrap_super_admin` creates an inactive account plus an activation link, and refuses when an active Super Admin exists. `recover_super_admin --confirm` revokes MFA and sessions and issues a recovery link. Neither ever takes or prints a password or MFA secret. Both are audited. | command tests |
| Responses | `Cache-Control: no-store` on auth responses and all errors; error envelope without internals; `X-Request-ID`. | offline tests |

## 4. Authorization: role and permission matrix (🟢 implemented, T005)
| Capability | Permission | Super Admin | Agent |
|---|---|---|---|
| List, search and filter employees; create accounts; assign roles; reissue/revoke invitations; suspend/reactivate; issue recovery links; reset MFA; revoke sessions; unlock | `accounts.manage_users` | ✅ | ❌ |
| View the audit log and per-user activity | `audit.view_auditevent` | ✅ | ❌ |
| Agent workspace | `accounts.access_agent_workspace` | ❌ (own account page instead) | ✅ |
| Own account: details, language, password; recovery codes (only with MFA enabled, i.e. Super Admins) | signed in | ✅ | ✅ (no MFA for Agents) |
| System status: detailed diagnostics (`GET /api/v1/system/status/`, page `/status`) | role rule: Super Admin with an MFA-verified session (`IsMfaVerifiedSuperAdmin`) | ✅ | ❌ |
| Set **own** availability; place, answer, decline, hold, resume, mute, unmute and end **own** calls; own call history and details; simulate the customer on own simulated calls (Phase 3A) | `calls.handle_calls` | ❌ | ✅ |
| Operations overview (agent availability, today's figures, calls in progress), organisation-wide call history and details (Phase 3A) | `calls.view_operations` | ✅ | ❌ |
| Start a simulated incoming call for an agent; simulate caller/customer behaviour on any simulated call (Phase 3A; only while the simulated provider is active) | `calls.run_simulation` (with `calls.view_operations`) | ✅ | ❌ |

**Privilege-escalation guards** (service layer):
- A user cannot change their own role, or suspend or reset their own account.
- The last active Super Admin cannot be suspended or demoted; this check locks every active Super Admin row.
- Roles come only from the seeded set.
- A role change revokes the target's sessions.
- Promoting a user to Super Admin forces MFA at their next sign-in, because sessions without MFA are rejected for that role.
- **No Super Admin takeover (S2, 2026-12-12):** the application refuses password-recovery links and MFA resets for *privileged* accounts: current Super Admins, and accounts that ever held the role (audit history) or ever had an MFA device. This closes "demote, recover, promote again". Refusals are audited (`accounts.privileged_recovery_denied`). Privileged accounts are recovered only with the audited `recover_super_admin` command. Creating new Super Admins in User Management is unchanged.
- **Serialised privileged changes (2026-12-12):** role changes, suspension, reactivation, bootstrap and break-glass recovery take a transaction-scoped PostgreSQL advisory lock before any row lock, so concurrent administrators cannot deadlock each other.
- **Reactivation (S3, 2026-12-12):** lifting the suspension of an account that was never activated returns it to the invitation state (inactive); a new activation link is then issued.

**System status access (2026-12-12, owner request "Restrict System Status Access"):** technical diagnostics (dependency checks, version, server time) are served only to a signed-in Super Admin whose current session completed MFA. The rule is about the role itself, so it checks the role and the session's `mfa_verified` flag rather than a permission codename (no new permission or migration). The session middleware already rejects Super Admin sessions without MFA; the permission repeats the check at the view. Anonymous visitors and Agents are refused (403) and the frontend never requests the diagnostics for them. The public `GET /api/v1/health/` probe remains for monitoring and returns the overall state only. The WebSocket `/ws/health/` reveals only whether the caller is signed in. Regression tests: `apps/core/tests/test_health.py`, `SystemStatusAccessDbTests` (tag `cloud`, BLOCKED), `frontend/src/pages/HomePage.test.tsx`.

**Operations data ownership (Phase 3A, 2026-12-12, [T021](../TDR/T021-simulated-telephony-presence-and-call-operations.md)):**
- Agent endpoints always act on `request.user`. Another agent's call returns 404 (no existence leak), and no endpoint changes another agent's availability. Agents cannot reach the overview, organisation history or simulation-start endpoints (403).
- Super Admins see every call and every agent's availability. They cannot act on an agent's call (answer, hold, end); they can only simulate the remote party on simulated calls.
- Monitoring is read-only: no listening in, whispering or barging.
- Simulation endpoints return 404 unless `TELEPHONY_PROVIDER = "simulated"`. Simulation controls apply only to calls whose `provider` is `simulated`.
- Starting a simulated incoming call is audited (`calls.simulated_incoming_call`, agent id and `simulated: true`). Phone numbers are never written to the audit log or to call-event payloads.
- Sign-out, session revocation, expiry and role change end the agent's open call and set them Offline (`accounts.signals.sessions_ended`). A lost connection (no workspace refresh for 150 s) does the same.
- The permissions were seeded additively by migration `calls.0002`. MFA, CSRF, session policy and audit are unchanged.

Regression tests: `apps/calls/tests/test_api_offline.py` (offline) and `apps/calls/tests/test_operations_db.py` (tag `cloud`, BLOCKED); frontend `src/pages/Operations.test.tsx`.

The Supervisor role (B030) does not exist yet. Frontend route guards are UX only.

## 5. Production hardening (Proposed, T014; not yet applicable)
`DEBUG=False`; strict `ALLOWED_HOSTS`; `SECURE_SSL_REDIRECT`; HSTS; secure cookies; Content-Security-Policy using Django 6's built-in CSP support (self-only); TLS to every cloud service (Neon `verify-full`, Redis `rediss` with certificate verification); secrets from the server's secret store, distinct per environment; least-privilege Neon roles (`ftec_app` / `ftec_migrator` / `ftec_readonly`; required before go-live, owner decision 2026-12-12); `check --deploy` clean.

## 6. Data protection
Personal data: staff identities now; customer phone numbers and names, recordings and transcripts later. Regulated by Egypt PDPL (Law 151/2020). Legal review required (B016, B024, B026). No external AI calls and no recordings exist.

## 6a. Shared CRM access (B035/T022, 🟢 schema · 🟡 external role)
- Schema `crm` holds the shared customer master. Only the schema owner (the Engagement Center) has privileges on it; PUBLIC has none (schema `USAGE` revoked, EXECUTE revoked on every function). Verified read-only 2026-12-13.
- All reads and writes go through 19 `SECURITY DEFINER` operations (17 from `crm.0002`; `resolve_customer_by_phone` and `advance_lifecycle_stage` from `crm.0004`, B036/T023) with `search_path` pinned to `pg_catalog, pg_temp`, schema-qualified objects and no dynamic SQL. They identify the caller by `session_user` (schema owner → Engagement Center; member of `crm_ecommerce` → e-commerce; anyone else refused, `CRM07`), force the e-commerce provenance, and refuse `agent_confirmed` verification and other systems' identities for the website.
- Audit: every insert and update in `crm` writes `crm.customer_event` (changed field names only, DB login, caller context); deletes and audit tampering are refused by triggers.
- Guest checkout (B036): a phone match never discloses or changes a profile. `resolve_customer_by_phone` returns only `(customer_id, created)`, never overwrites names, addresses or verification, and stores checkout numbers unverified. `get_customer` and `advance_lifecycle_stage` refuse the website even if granted. Purchase lifecycle stages need order-system evidence (trigger-enforced). The website must not reveal `created` to visitors.
- Agents (B036): caller identification and call outcomes are limited to the agent's own calls (`calls.handle_calls`; another agent's call is 404). Identification shows only name, type, lifecycle stage, status and language; staff verify the caller before discussing sensitive information. Opportunities and call outcomes live in `public` and are never reachable by the website role.
- Historical sales (B037/T024, built, not applied): schema `sales_history` with PUBLIC access revoked; Engagement Center only; no endpoint and no website grant. `crm.resolve_historical_customer` and `crm.record_historical_purchase` are Engagement Center only (CRM07 for anyone else) and never granted to the website. The import prints aggregates only; review files list row locations and reasons only; source workbooks and evidence stay in git-ignored `.local/`. The .xlsx reader refuses DTDs/entities and caps part sizes.
- Proposed (not created, needs owner approval): group role `crm_ecommerce` (USAGE on `crm`, EXECUTE on 3 guest-checkout functions; narrowed from 18 on 2026-12-13) and login `ftec_ecommerce_app` (connection limit 10, timeouts, password set out of band). No table privileges, no DELETE/TRUNCATE/DDL, no access to employee, MFA, session, call, call-outcome, opportunity, presence or audit data. SQL and permission matrix: [integration/shared-crm/](./integration/shared-crm/README.md#11-proposed-database-role-and-permission-matrix).
- Existing database-wide defaults inspected 2026-12-13: PUBLIC has `CONNECT` and `TEMPORARY` on the database and `USAGE` on schema `public` (object names visible, no data). Revoking them is optional hardening that changes existing permissions — separate approval.
- Matching a phone number or e-mail returns candidate IDs only and never proves identity; customers are never merged automatically (B035 rules 1–3).

## 6b. Telephony, real-time, recordings and diagnostics (🟢 implemented 2026-12-14, [T025](../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md), [T026](../TDR/T026-recording-processing-and-quality-evaluation-foundation.md))
- **Provider event endpoint** (`POST /api/v1/telephony/providers/<code>/events/`): closed (404) unless the active adapter supports webhooks and `FTEC_TELEPHONY_WEBHOOK_SECRET` is set — closed in every environment today. When open: HMAC-SHA256 over timestamp and raw body with constant-time comparison, ±300 s window, one-time signatures, 64 KiB body limit, dedicated throttle, idempotent event ids (database unique constraint), and rejections without detail. **Limitation:** the one-time-signature cache is the Django cache, which is per process until cloud Redis exists; duplicate events are still neutralised by the database. Production exposure needs the provider's documented signature scheme, TLS, and ideally a source-IP allow-list at the proxy.
- **DTMF:** keypad digits may be PINs or card numbers. They are sent to the provider and **never stored or logged**; only the digit count is recorded.
- **Real-time** (`/ws/live/`): session-authenticated, same-origin, per-user and operations groups; messages carry no data (refresh hints only), so a leaked message reveals nothing.
- **Diagnostics** (`operations/diagnostics/`, the System status page): MFA-verified Super Admin only; shows states and counters, never secrets, URLs, keys, numbers or customer records (`secret_configured` is a boolean).
- **Recordings:** playback needs `recordings.play_recording` (Super Admin), is audited on every attempt, streamed with `no-store`, and only fetched after the user presses Play. Capture, storage and processing are switched off; only allow-listed engines can ever be configured, and none is external.
- **Browser audio:** the device check runs locally (level meter and test tone); no audio leaves the browser. Only the result category (for example `ready`, `no_permission`) is sent.
- **Test calls** never create or update customers in any directory and are excluded from figures by default.
- **Permissions added:** `recordings.play_recording`, `recordings.manage_processing`, `quality.evaluate_calls` (seeded to Super Admin only).

## 7. Cloud development safety (B034)
- Only the dedicated Fine Touch Neon project designated for development is used; connections to any other Neon project, LMS V2 / KBC resources or production are refused by endpoint pinning.
- Synthetic data only; no real customer or employee data until B016/B025 are approved.
- Automated tests never run against the shared development database.
- The current Neon role is the project owner role (`neon_superuser` member), temporarily approved for development and authorised migrations (owner, 2026-12-12). Least-privilege roles are a production go-live requirement.
- The superseded local Docker stack is stopped; its volumes are kept until the owner decides (Batch 2 #16).

## 8. Known limitations and go-live requirements (Phase 2)
- **Database roles:** the application uses the Neon owner account, temporarily approved by the owner on 2026-12-12. Least-privilege roles, including INSERT/SELECT-only access to the audit table, are required **before production go-live**.
- **Throttling:** the per-IP throttle uses an in-process cache until the server's Redis exists. The account lockout, which is database-backed, is the authoritative control.
- **Client IP:** ~~recorded from `REMOTE_ADDR` only~~. Fixed 2026-12-12 (B1, §3): set `FTEC_TRUSTED_PROXY_COUNT` on the server to match the reverse proxy, which must append to (not pass through) `X-Forwarded-For`.
- **Local preview (owner-authorised exception, 2026-12-12):** the application may run on a workstation over plain HTTP against the primary Neon database, bound to loopback only. System check `core.E003` refuses insecure cookies unless every allowed host is a loopback name. See ENVIRONMENTS.md §5a.
- **Production settings:** no `config.settings.production` module exists yet (HSTS, SSL redirect, `SECURE_PROXY_SSL_HEADER`, shared Redis cache for throttling). Required before deployment.
- **Database tests:** the flows are not covered by automated database tests, because no isolated test database exists (owner decision). See TDR T015.
- **Server hardening:** HSTS, CSP, TLS and `check --deploy` are pending deployment on the existing Linux server.
- **CSP and HSTS verification (S-06, 2026-12-18).** Code-level review of the production build: no inline script, no `eval`/`new Function`, self-hosted fonts, WebSocket to the page's own host, product images over HTTPS, recordings as `blob:` — all within the policy in `deploy/nginx/finetouch-ec.conf`. After deployment, in a browser on the production URL: (1) DevTools → Network → the document response carries `Content-Security-Policy` and `Strict-Transport-Security: max-age=3600`; (2) Console shows no "Refused to …" CSP violation while signing in (including MFA), opening the dashboard and a record drawer, product images, Customer 360, Operations (live updates connect: WebSocket `wss://` status 101) and System status; (3) the page cannot be framed (`frame-ancestors 'none'`). Optional tightening: replace `wss:` by `wss://<production host>`. HSTS: after at least one week of stable HTTPS with no certificate or redirect problem, raise `max-age` to 31536000 in nginx **and** `DJANGO_HSTS_SECONDS`, reload nginx, restart the application; never add `preload` without an owner decision. Neither change was made on the server in this task.
- **Operations (Phase 3A):** presence and call updates reach screens by polling (no WebSockets until cloud Redis exists). Lost-connection detection runs only when someone has the agent workspace or the overview open; the overview always shows the effective state. Call metadata retention is undecided (B025). Real telephony security (signed provider callbacks, SIP credentials, TLS/SRTP) applies only once B018 is decided.
