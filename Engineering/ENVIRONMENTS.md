# Environments, collaboration and commands

Governed by:
- [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md) (cloud-first, Approved 2026-12-12)
- [T016](../TDR/T016-deployment-environments-and-local-development.md) (revised 2026-12-12)
- [T015](../TDR/T015-testing-strategy.md) (revised)
- [T006](../TDR/T006-database-architecture-postgresql.md) (revised)
- [T018](../TDR/T018-same-origin-frontend-backend-topology.md)

Replaces the former `LOCAL_DEVELOPMENT.md` (local-first; superseded 2026-12-12).

Last updated: 2026-12-30 (Shopify variables, all off; B049 validation database exception; B049, T037). Earlier: 2026-12-29 (omnichannel messaging variables, all live switches off; B045–B048, T033). Earlier: 2026-12-14 (production settings and VPS deployment preparation)

> **Cloud-first.** Shared cloud services are the normal workflow. Developer machines are for editing, documentation, Git and review. They do not need to run PostgreSQL, Redis, Celery, Django or a frontend dev server.
>
> Nothing falls back to local infrastructure. If a cloud service is missing, the application refuses to start or reports it as `not_configured`.
>
> Never point any configuration at LMS V2 / KBC resources, unrelated Neon projects or production data.

## 1. Environments
| Environment | Settings module | Database | Redis / Celery / Channels | Where it runs | Status |
|---|---|---|---|---|---|
| **Primary cloud database / shared development** | `config.settings.development` | The existing Fine Touch Neon database (pooled for the app, direct for migrations); existing account approved for development and authorised migrations (owner, 2026-12-12) | Redis on the existing Linux server (`FTEC_REDIS_URL`) | Existing Fine Touch Linux server (Daphne + Celery + reverse proxy) | 🟢 Database connected; foundation + Phase 2 migrated · 🔴 server deployment and Redis **not done** |
| **Test (isolated)** | `config.settings.test` | **None.** The owner decided on 2026-12-12 not to create a separate test database or branch. The settings still accept `FTEC_TEST_DATABASE_URL` if one is approved later; it must differ from the primary database. | Optional `FTEC_TEST_REDIS_URL`; Celery eager, in-memory | Workstation or CI | Offline tests run · 🔴 database tests **BLOCKED** (never run against the primary database) |
| **Production** | `config.settings.production` (2026-12-14) | The existing Fine Touch Neon database (B034), same `FTEC_DATABASE_*` variables | Redis on the VPS (loopback); Celery worker + beat and Channels on the VPS | Existing VPS (nginx + Daphne + Celery), handover in [deploy/README.md](../deploy/README.md) | 🟢 **Deployed** 2026-12-17: commit `ab2a362` on `main`, `business.0003` and `crm.0008` applied, backend restarted, `auth/session/` answered HTTP 200 (owner confirmation 2026-12-18, prompt "Final Remediation and Deployment Readiness"). Redis and a Celery worker are installed and running on the server (owner confirmation); the beat schedule, worker configuration, channel connectivity and synchronisation runs there are **not verified**, and synchronisation stays disabled. |
| *Workstation* | none required | none | none | — | Editing, docs, Git, review, offline checks |

The environment is always explicit. `manage.py`, ASGI and Celery read `.env` (git-ignored) at the repository root, or real environment variables on the server. There is **no default** `DJANGO_SETTINGS_MODULE`.

## 2. Environment variables
Template with placeholders: [`.env.example`](../.env.example). Real values live only in the git-ignored `.env`, or in the server's secret store. They are never committed, printed or pasted into issues.

| Variable | Required in | Secret | Purpose / rules |
|---|---|---|---|
| `DJANGO_SETTINGS_MODULE` | all | no | `config.settings.production`, `config.settings.development` or `config.settings.test`. Any other value fails system check `core.E001`. |
| `DJANGO_SECRET_KEY` | all | **yes** | No default. A distinct value per environment. |
| `DJANGO_DEBUG` | all | no | `false` except deliberate debugging. |
| `DJANGO_ALLOWED_HOSTS` | all | no | Comma-separated server host names. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | all | no | `https://` origins of the server. |
| `DJANGO_SECURE_COOKIES` | optional | no | Default `true` (HTTPS-only cookies). `false` only for the loopback local preview (§5a); system check `core.E003` refuses it when any allowed host is not `localhost`/`127.0.0.1`. |
| `FTEC_TRUSTED_PROXY_COUNT` | optional | no | Number of trusted reverse proxies in front of Django (default `0`: `X-Forwarded-For` ignored). On the server, set it to the real count (`1` for one nginx using `$proxy_add_x_forwarded_for`). Drives the audit-log client IP and rate limiting (review fix B1, 2026-12-12). |
| `FTEC_DATABASE_URL` | development | **yes** | **Pooled** Neon URL (`-pooler` host). Application runtime. |
| `FTEC_DATABASE_MIGRATION_URL` | development (migrations) | **yes** | **Direct** Neon URL (no `-pooler`). Used only when `FTEC_DATABASE_ACCESS=migration`. |
| `FTEC_DATABASE_NEON_PROJECT_ID` / `_BRANCH_ID` / `_ENDPOINT_ID` | development | no (identifiers) | Expected identity. The URL's endpoint must match at settings load. Project, branch and endpoint are verified over SQL before `migrate`. |
| `FTEC_DATABASE_ACCESS` | optional | no | `app` (default, pooled) or `migration` (direct). Set only for the migration command. |
| `FTEC_MFA_ENCRYPTION_KEY` | development (required) | **yes** | Fernet key that encrypts TOTP secrets at rest (Phase 2). Missing → system check `core.E002`; MFA cannot work. **Never change it without a migration plan:** existing MFA devices could no longer be decrypted, and users would need an MFA reset. |
| `FTEC_APP_BASE_URL` | optional | no | Public origin printed in front of links by `bootstrap_super_admin` and `recover_super_admin`. |
| `FTEC_REDIS_URL` | development (when provisioned) | **yes** | `rediss://…?ssl_cert_reqs=required`. If unset, Channels and Celery are disabled (warning `core.W001`); a non-TLS URL raises `core.W002`. |
| `FTEC_TEST_DATABASE_URL` + `FTEC_TEST_DATABASE_NEON_*` | test | **yes** | Dedicated test branch. Branch and endpoint must differ from development's. |
| `FTEC_TEST_REDIS_URL` | test (optional) | **yes** | Enables the Redis round-trip tests. |
| `FTEC_TEST_KENT_WNL_OWNER_URL`, `FTEC_TEST_KENT_WNL_SYNC_URL`, `FTEC_TEST_KENT_FINE_TOUCH_OWNER_URL`, `FTEC_TEST_KENT_FINE_TOUCH_SYNC_URL` | test (integration suite) | **yes** | Isolated channel test databases (database `neondb`) for `apps.channel_sync.tests.test_integration_postgres` (tag `integration`). Owner URL builds the synthetic channel and installs the capture SQL; sync URL is that database's `crm_sync_reader`. Refused if an endpoint equals a shared channel or CRM endpoint. In tests the channel URLs come only from these variables. Not provisioned ([checkpoint §6](./integration/central-crm-financial-readiness-checkpoint.md#6-isolated-postgresql-integration-testing-plan)). |
| `FTEC_DEV_BACKEND_URL` | optional (workstation) | no | Target for the optional Vite dev-server proxy. With no default, the dev server refuses to start without it. |

**Accepted URL parameters** for the Neon URLs are `sslmode` (`require`, `verify-ca` or `verify-full`), `channel_binding`, `sslrootcert` and `connect_timeout`. Anything else is rejected. On the Linux server use `sslmode=verify-full&sslrootcert=system`. That setting fails on the Windows workstation, whose libpq does not use the Windows certificate store.

**Call-centre, telephony, directory and recording variables (2026-12-14, [T025](../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md), [T026](../TDR/T026-recording-processing-and-quality-evaluation-foundation.md)).** All optional, with the defaults shown; none is a secret except the webhook secret.

| Variable | Default | Allowed values / rules |
|---|---|---|
| `FTEC_TELEPHONY_PROVIDER` | test: `simulated`; **development and production: `none`** (development changed 2026-12-18: it shares the production database, B034, so the test adapter must be chosen explicitly for an authorised test session; test calls and callbacks are then kept apart from real work) | `simulated` (test adapter: no telephone network; calls are test calls, excluded from figures) — **development and test only**; production refuses it even when selected explicitly (system check `telephony.E001`). `none` (not configured: telephony reports "Not configured", call commands fail with `503 telephony_not_configured`, everything else works) — allowed everywhere and the production default (owner revision 2026-12-14, "Final Pre-Deployment Preparation"; replaces the same-day rule that production must not start without a real provider). A real provider needs its adapter and approval (B018). |
| `FTEC_TELEPHONY_WEBHOOK_SECRET` | unset | **Secret.** Enables signed provider-event intake only when the active adapter supports webhooks. Unset = endpoint returns 404. |
| `FTEC_TELEPHONY_WEBHOOK_RATE` | `600/min` | DRF throttle rate for the event endpoint. |
| `FTEC_CC_MAX_CONCURRENT_CALLS` | 3 | simultaneous customer calls (queued, ringing or connected); align with the provider contract (B019) |
| `FTEC_CC_QUEUE_MAX_LENGTH` | 20 | callers waiting |
| `FTEC_CC_QUEUE_MAX_WAIT_SECONDS` | 300 | then missed (`queue_timeout`) with a callback |
| `FTEC_CC_OFFER_TIMEOUT_SECONDS` | 30 | ring time per agent before the call returns to the queue |
| `FTEC_CC_WRAP_UP_SECONDS` | 60 | after-call work; 0 disables it |
| `FTEC_CC_WRAP_UP_AFTER_UNANSWERED` | false | after-call work also after unanswered calls |
| `FTEC_CC_WRAP_UP_ENDS_ON_OUTCOME` | true | saving the outcome ends after-call work |
| `FTEC_CC_ROUTING_REQUIRES_READY_DEVICE` | false | route only to agents whose audio check passed |
| `FTEC_CC_CALLBACK_AUTO_CREATE` | true | missed inbound calls create callbacks |
| `FTEC_CC_CALLBACK_RESERVATION_SECONDS` | 300 | how long an agent holds a callback |
| `FTEC_CC_DIALING_MODE` | `preview` | only `preview` is accepted |
| `FTEC_CUSTOMER_DIRECTORY` | `local_crm` | `local_crm` (interim, schema `crm`) or `none` (leads kept as `pending`) ([B038](../BRDs/B038-e-commerce-platform-as-customer-and-sales-system-of-record.md)) |
| `FTEC_RECORDING_POLICY` | `off` | only `off` is accepted (B024 open) |
| `FTEC_RECORDING_STORAGE` | `disabled` | `disabled` or `filesystem` (needs `FTEC_RECORDING_STORAGE_DIR`, an absolute path on the application server; B016 open) |
| `FTEC_TRANSCRIPTION_ENGINE`, `FTEC_SUMMARY_ENGINE` | `disabled` | only `disabled` is accepted (B026 open) |
| `FTEC_KENT_WNL_SYNC_URL`, `FTEC_KENT_FINE_TOUCH_SYNC_URL` | unset | **Secret.** Read-only reader login (`crm_sync_reader`, E1) of each channel database for recurring synchronisation ([T028](../TDR/T028-central-crm-unified-data-model-and-selective-two-way-synchronisation.md)). Unset = the channel cannot go live. Owner credentials are refused for recurring synchronisation. **Set on 2026-12-16** in the workstation `.env` (pooled endpoint, role created that day); the server's secret store needs the same values when the worker is deployed. |
| `FTEC_ECOMMERCE_DATABASE_URL` (Kent WNL), `FTEC_PRODUCTS_DATABASE_URL` (Kent Fine Touch) | unset | **Secret.** Existing owner connections of the channel databases. Used only by the explicitly confirmed one-time snapshot (`channel_sync snapshot --one-time-existing-connection --confirm`, authorised 2026-12-15) inside READ ONLY transactions; never written to. Replace with the reader logins above. |
| `FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT` | `0` | Whole number 0–100 (outside that range start-up fails). Share of a native quotation's, reservation's or order's list value that discounts and agreed prices below the catalogue price may remove together ([B041](../BRDs/B041-native-engagement-center-sales-quotations-orders-payments-and-service.md) BD-5, 2026-12-27). `0` = no reduction by anyone. Set a higher value only with the owner's approved figure (decision BD-5a). |

**Shopify variables (2026-12-30, [T037](../TDR/T037-shopify-commerce-integration-architecture.md); implemented locally, not deployed).** All optional and **all off by default**. Turning any on in a shared or production environment needs the owner's activation approval ([shopify-setup.md](./integration/shopify-setup.md)). Secrets go only in the server's secret store; none is set today.

| Variable | Default | Allowed values / rules |
|---|---|---|
| `FTEC_SHOPIFY_PROVIDER` | `disabled` | `disabled`, `simulated` (test environment only; refused elsewhere), `graphql` (refused without `FTEC_SHOPIFY_ACTIVATION_APPROVAL`) |
| `FTEC_SHOPIFY_ACTIVATION_APPROVAL` | `""` | Owner approval reference. Empty: no store can be switched on, webhooks answer 404, no synchronisation |
| `FTEC_SHOPIFY_WEBHOOKS_ENABLED` | `false` | Global webhook switch |
| `FTEC_SHOPIFY_SYNC_ENABLED` | `false` | Global import and reconciliation switch |
| `FTEC_SHOPIFY_API_VERSION` | `2026-10` | GraphQL Admin API version |
| `FTEC_SHOPIFY_PAYLOAD_RETENTION_DAYS` | `0` | `0` = keep payloads (B025 open) |
| `FTEC_SHOPIFY_WEBHOOK_RATE` | `1200/min` | Webhook throttle |
| `FTEC_SHOPIFY_CLIENT_ID_<REF>`, `FTEC_SHOPIFY_CLIENT_SECRET_<REF>`, `FTEC_SHOPIFY_CLIENT_SECRET_PREVIOUS_<REF>` | unset | **Secrets**, one set per store, named by the store's credential reference; read at call time, never stored or logged |

Celery Beat entries (inactive while the switches are off): `shopify-retry` (5 min), `shopify-reconcile` (hourly), `shopify-health` (10 min), `shopify-purge-payloads` (daily 01:45).

**Omnichannel messaging variables (2026-12-29, [T033](../TDR/T033-meta-integration-boundary.md)–[T036](../TDR/T036-attribution-and-marketing-data.md); implemented locally, not deployed).** All optional. **Every live switch is off by default**, and turning any of them on in a shared or production environment needs the owner's approval at the matching gate of [omnichannel-meta-setup.md](./integration/omnichannel-meta-setup.md). Secrets go only in the git-ignored `.env` or the server's secret store; none is set today.

| Variable | Default | Allowed values / rules |
|---|---|---|
| `FTEC_MESSAGING_PROVIDER` | `disabled` | `disabled` (refuses every send, thread-control, lead fetch and insight import), `simulated` (deterministic, no network; **refused in every environment except `test`**, ImproperlyConfigured), `meta` (Graph API; unverified against Meta; only after activation approval) |
| `FTEC_MESSAGING_WEBHOOKS_ENABLED` | `false` | When false (or the app secret or verify token is unset) the Meta webhook and data-deletion endpoints answer 404 |
| `FTEC_MESSAGING_LIVE_SENDING` | `false` | Global kill switch: the Meta adapter refuses to send unless true **and** the channel account's sending switch is on |
| `FTEC_META_APP_SECRET` | unset | **Secret.** Verifies `X-Hub-Signature-256` and the data-deletion `signed_request` |
| `FTEC_META_WEBHOOK_VERIFY_TOKEN` | unset | **Secret.** Compared with `hub.verify_token` in the GET handshake |
| `FTEC_META_TOKEN_<CREDENTIAL_REF>` | unset | **Secret.** One per channel account, named by its `credential_ref` (upper-case); read at call time, never stored in the database |
| `FTEC_META_APP_ID` | `""` | The CRM Meta app's id. Messenger and Instagram echoes with this `app_id` are the CRM's own sends and are skipped before processing; echoes from other apps (for example the existing bots) are recorded as automation messages. Not a secret |
| `FTEC_META_GRAPH_VERSION` | `v27.0` | Graph API version; confirm it is current at activation |
| `FTEC_META_HUMAN_AGENT_TAG_APPROVED` | `false` | Set true only after Meta approves the human-agent tag for the CRM app |
| `FTEC_META_LEADS_RETRIEVAL_APPROVED` | `false` | Set true only after `leads_retrieval` is approved; until then submissions stay "retrieval not approved" |
| `FTEC_MESSAGING_AUTO_ASSIGN` | `true` | Automatic assignment of new conversations (T035) |
| `FTEC_MESSAGING_MAX_OPEN_PER_AGENT` | `25` | Interim capacity (OC-9) |
| `FTEC_MESSAGING_FIRST_RESPONSE_TARGET_MINUTES` | `15` | Interim target, calendar minutes (OC-9) |
| `FTEC_MESSAGING_ATTRIBUTION_WINDOW_DAYS` | `30` | Interim attribution window (OC-15) |
| `FTEC_MESSAGING_RAW_PAYLOAD_RETENTION_DAYS` | `0` | `0` = keep raw payloads (B025 open); the daily purge is a no-op |
| `FTEC_MESSAGING_MEDIA_STORAGE` | `disabled` | Only `disabled` is accepted (T012 open) |
| `FTEC_MESSAGING_AI_ENGINE` | `disabled` | `disabled` or `simulated` (works only in `test`). No external engine exists (B026) |
| `FTEC_MESSAGING_AUTOMATION_SECRET` | unset | **Secret.** Enables the signed n8n automation endpoint; unset = 404 |
| `FTEC_MESSAGING_AUTOMATION_URL` | unset | Where the CRM outbox would deliver identifier-only events to n8n; unset = no outbox rows are created |
| `FTEC_MESSAGING_ACTIVATION_APPROVAL` | unset | **Owner activation gate (added 2026-12-29).** Outside `test`, the Meta provider, the Meta webhook and data-deletion endpoints, and the automation endpoint and outbox stay closed while this is unset, whatever the other switches say. Set it only to the reference of the owner's written activation approval (for example `2027-01-15 owner prompt "…"`) |
| `FTEC_MESSAGING_ERASURE_ENABLED` | `false` | Erasure of a person's conversation content (B046/B025 open). Off = requests are recorded and reviewed, and erasure answers 409 `erasure_not_approved` |
| `FTEC_MESSAGING_MESSAGE_RETENTION_DAYS` | `0` | `0` = keep message content (B025 open). `> 0` redacts the content of conversations closed longer than this, in the daily purge |

Throttle scopes: `meta_webhook` (`FTEC_META_WEBHOOK_RATE`, 600/min), `automation_webhook` (`FTEC_AUTOMATION_WEBHOOK_RATE`, 300/min). Celery Beat entries: `messaging-retry` (`messaging.retry_due`, every 5 min), `messaging-health` (`messaging.refresh_health`, every 10 min), `messaging-purge-payloads` (daily at 01:30). Every task is a no-op until `messaging.0001` is applied. `FTEC_ENVIRONMENT` is not an environment variable: it is fixed by the settings module (`development`, `production`, `test`).

**Shared database.** `config.settings.development` points at the primary Neon database, which is also production (B034). The simulated provider and AI engine are therefore refused in every environment except `test`. `manage.py messaging_simulate` additionally needs `FTEC_TEST_DATABASE_CONFIGURED` and provider `simulated`, so it is BLOCKED until an isolated database exists.

**Central CRM synchronisation (2026-12-15).** `manage.py channel_sync status|snapshot|identities|suggest-products|run|reconcile|enable|disable` ([central-crm-synchronization.md §10a](./integration/central-crm-synchronization.md)). Read-only on the channel databases; the worker tasks need cloud Redis and a Linux Celery host (T010). **2026-12-16:** capture installed on both channels; both channels `live` with verified capture and starting positions set; no continuous worker runs (cloud Redis and a Linux Celery host are still missing), so consumption happens only when an operator runs `channel_sync run --once` or a bounded `--interval` session. **2026-12-18:** the owner confirmed that Redis and a Celery worker run on the production server; continuous scheduling there is not verified and both sources stay `enabled = false` ([checkpoint](./integration/central-crm-production-sync-checkpoint.md)).

**Production checks (2026-12-14).** With `config.settings.production`, DEBUG is off and cookies are HTTPS-only regardless of variables. System checks add: `core.E004` (explicit `DJANGO_ALLOWED_HOSTS`), `core.E005` (`https://` CSRF origins), `core.E006` (recording storage must stay `disabled` until B016), `core.W003` (`FTEC_TRUSTED_PROXY_COUNT` 0 behind nginx); `core.E002` (MFA key) applies as in development; `core.W002` no longer warns for a Redis on loopback. With Redis configured, the Django cache moves to Redis so throttling, telephony status and maintenance locks are shared by Daphne, the worker and beat.

**Call-centre maintenance.** The maintenance cycle (lost connections, after-call work expiry, offer and queue timeouts, callback reservations, dispatch) runs on throttled requests. When cloud Redis exists it also runs from Celery beat (`calls.run_maintenance`). On the Linux server it can run as a service: `python manage.py run_call_center_maintenance --interval 5` (or `--once`). It must **not** run against the shared database from a workstation except as part of authorised acceptance testing.

**Obsolete (local-first) variables:** `POSTGRES_*` and `REDIS_HOST/PORT/PASSWORD`. Django no longer reads them. They remain, commented, only for the stopped local containers (appendix A).

## 3. Collaboration model (GitHub)
1. **Branches.** Work on short-lived feature branches and merge through pull requests. No direct commits to the default branch. An agent never commits, pushes, merges or switches branches unless the owner instructs it for that task (AGENTS.md §5).
2. **Reviews.** Every PR states its governing BRDs/TDRs and its test results (AGENTS.md §6).
3. **Schema changes.** Migrations are written on a branch and reviewed in the PR together with the updated `Engineering/schema/` documents. They are applied to the shared development database **only** through the migration procedure (§4), after merge. They are never edited after they are shared.
4. **Schema sync.** The migration history in Git is the source of truth. Whoever applies a migration to the shared database records it in the PR or release notes. `migrate --check` shows whether the database is behind the code.
5. **Data.** Synthetic data only in every non-production environment. Never copy local or production data into shared environments.
6. **Credentials.** Each environment has its own credentials. Each person or automation has its own access where possible. Credentials are never shared in chat or committed.

## 4. Migration procedure (shared development database)
Owner-authorised per task (Batch 2 decision 12 option A; Phase 2 migrations were authorised on 2026-12-12). The guard rails below are implemented.
```bash
cd backend
# 1. Read-only: confirm the target and inspect the plan
.venv/Scripts/python manage.py verify_database_target
.venv/Scripts/python manage.py migrate --plan
.venv/Scripts/python manage.py sqlmigrate <app> <migration>      # review SQL; look for destructive operations
# 2. Apply with direct (non-pooled) access; the command re-verifies the Neon identity first
FTEC_DATABASE_ACCESS=migration .venv/Scripts/python manage.py migrate
# 3. Confirm
.venv/Scripts/python manage.py migrate --check
.venv/Scripts/python manage.py showmigrations
```
- `migrate` without `FTEC_DATABASE_ACCESS=migration` is refused (except `--plan` / `--check`).
- If the project, branch or endpoint differs from the pinned identity, the run is refused.
- Destructive operations (drop or rename of columns or tables, data deletion) need explicit owner approval in the PR.
- Before a risky migration, create a Neon branch or snapshot. This is a resource action that needs owner authorization.

(PowerShell: `$env:FTEC_DATABASE_ACCESS="migration"; …; Remove-Item Env:FTEC_DATABASE_ACCESS`.)

## 5. Testing
Rules (T015 revised):
- Tests run **only** with `config.settings.test` (enforced by `config.test_runner.IsolatedTestRunner`).
- Tests **never** run against the shared development database or a production database.

```bash
cd backend
# Offline subset: no database, no Redis (always runnable)
DJANGO_SETTINGS_MODULE=config.settings.test .venv/Scripts/python manage.py test --exclude-tag=cloud
# Full suite: needs FTEC_TEST_DATABASE_URL (dedicated Neon test branch). Without it, it stops with "BLOCKED".
DJANGO_SETTINGS_MODULE=config.settings.test .venv/Scripts/python manage.py test
# Static checks
.venv/Scripts/ruff check . && .venv/Scripts/ruff format --check .
.venv/Scripts/python manage.py check
.venv/Scripts/python manage.py makemigrations --check --dry-run

# Frontend (no backend needed)
cd frontend
npm run typecheck && npm run lint && npm run format:check && npm test && npm run build
```
- Tag `cloud` marks tests that need the isolated test database. Redis round-trip tests are skipped with a `BLOCKED` reason unless `FTEC_TEST_REDIS_URL` is set.
- **Windows note:** run Vitest from PowerShell or cmd. Under Git Bash a lower-case drive letter (`d:`) can make Vitest load twice and fail with "failed to find the current suite".
- **Omnichannel validation database (owner-approved one-off exception, 2026-12-29).** The owner prompt "B045–B048 — Final Validation & Release Readiness" asked for a disposable isolated database. The owner then chose a local Docker PostgreSQL. It is a one-time exception to cloud-first (B034) for that validation only and is not a standing environment.
  - **Container:** one new disposable container, `ftec-omni-validate` (`postgres:18.7`, the production version, already present locally).
  - **Network and storage:** bound to `127.0.0.1:55433`, with data in tmpfs.
  - **Data:** synthetic data only.
  - **Settings:** `.local/omni_validate/isolated_settings.py` layers `config.settings.test` with that database and a socket guard that refuses every non-loopback connection.
  - **Process isolation:** runs use a mirror of `backend/` under `.local/`, so the repository `.env` is never loaded.
  - **Unchanged:** the superseded `finetouch-ec` stack and every other Docker resource.
  - **Results:** see [omnichannel-validation-report.md](./integration/omnichannel-validation-report.md). The container is removed at the end of the validation.
- **Shopify validation database (owner-approved one-off exception, 2026-12-30).** For B049 the owner chose "Local Docker again" (owner answer, 2026-12-30): the same exception as the omnichannel validation, for that validation only. The owner prompt "Finalize B049 before release" (2026-12-30) asked again for "an isolated disposable database with synthetic data": the same container (`ftec-shopify-validate`, 127.0.0.1:55434, tmpfs) was started for the finalisation run and removed afterwards.
  - **Container:** `ftec-shopify-validate` (`postgres:18.7`), bound to `127.0.0.1:55434`, data in tmpfs, synthetic data only.
  - **Settings:** `.local/shopify_validate/isolated_settings.py` (Shopify switches off, a loopback-only socket guard, the mirrored `backend/` so `.env` is never loaded).
  - **Results:** [shopify-validation-report.md](./integration/shopify-validation-report.md). The container is removed at the end of the validation.
  - **Former store historical import (2026-12-30):** the owner prompt asked to "test locally using an isolated database and synthetic data"; the same container was used once more under the same conditions. The real CSV exports were parsed **offline only** and never loaded into any database; the database tests used synthetic exports ([shopify-history-import.md](./integration/shopify-history-import.md)).
- **Isolated test database:** not created (owner decision 2026-12-12). If one is approved later, the earlier proposal applies:
  - a Neon branch `test` created from development's schema, with its own role and password;
  - Django creates `test_<db>` on it and drops it after each run;
  - CI uses the same branch through repository secrets.

## 5a. Phase 2 operations

### First Super Admin (secure bootstrap, T019)
Run it **once**, where Django runs against the primary database: on the Linux server once deployed, or in a controlled shell with the project's `.env`.
```bash
cd backend
.venv/bin/python manage.py bootstrap_super_admin --email "<your work email>" --full-name "<your full name>" --language ar
```
1. The command prints a **single-use activation link**, valid for 48 h. Nothing else is printed: no password, no MFA secret. Prefix the printed path with the application's origin, or set `FTEC_APP_BASE_URL`.
2. Open the link in the browser where the application runs. Choose your own password (minimum 12 characters).
3. Sign in. You are taken to **Set up two-factor authentication**:
   - scan the **QR code** with Google Authenticator or Microsoft Authenticator, or type the setup key manually;
   - enter the 6-digit code;
   - **save the 10 recovery codes** somewhere private.
4. From then on, create every other employee in **Employees → Add employee** in the application.

The command refuses to run once an active Super Admin exists. It is recorded in the audit log as a system action.

### Break-glass recovery of a Super Admin
```bash
.venv/bin/python manage.py recover_super_admin --email "<email>" --confirm
```
This revokes the account's MFA and sessions, clears the lockout, reactivates the account and prints a single-use **password-recovery link** (24 h). The person sets a new password and sets up MFA again at sign-in. Since 2026-12-12 (review fix S2) this command is the **only** way to recover the password or MFA of a Super Admin account, including a former Super Admin. The application refuses these actions for such accounts, so one Super Admin cannot take over another. Agents are still recovered from the application.

### Local application preview (owner-authorised temporary exception, 2026-12-12)
The owner authorised a temporary local preview for acceptance testing on 2026-12-12 ("Phase 2 Final Fixes, Local Startup & Super Admin Bootstrap"). It is an exception to cloud-first (B034): only the Django and Vite development servers run locally, bound to loopback. The database stays the primary Fine Touch Neon database; no local PostgreSQL, Redis, Celery or Docker is started. The settings below add `FTEC_APP_BASE_URL=http://localhost:5173` so commands print complete links.

### Reviewing the application before server deployment (optional, owner's choice)
The application is normally reviewed on the server. To review it from a workstation **against the primary Neon database** (real Phase 2 records are written):
1. In `.env`, set:
   - `DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1`
   - `DJANGO_CSRF_TRUSTED_ORIGINS=http://localhost:5173`
   - `DJANGO_SECURE_COOKIES=false` (plain-HTTP review only; never on the server)
   - `FTEC_DEV_BACKEND_URL=http://127.0.0.1:8000`
   - `FTEC_APP_BASE_URL=http://localhost:5173` (so the bootstrap prints a complete link)
   - leave `FTEC_TRUSTED_PROXY_COUNT` unset (`0`): no proxy is trusted locally
2. Start the backend: `cd backend && .venv/Scripts/python manage.py runserver 127.0.0.1:8000`.
3. Start the frontend: `cd frontend && npm run dev`. Open **http://localhost:5173**.
4. Run the bootstrap above to create the first Super Admin, then follow the review checklist in the delivery report.
5. Afterwards, stop both servers and restore `DJANGO_SECURE_COOKIES` (remove the line). Never use these values on the server.

Redis is not needed for Phase 2: the System status page (`/status`, Super Admin only) reports Redis as "not configured", which is expected.

## 6. Workstation setup (editing and offline checks only)
| Tool | Version | Needed for |
|---|---|---|
| Git | recent | Collaboration |
| Python | 3.14.x (`py -3.14` on Windows) | Offline backend checks (ruff, offline tests) |
| Node.js | 24.x LTS (≥ 24.12) | Frontend checks and build |
| Docker | **not required** | — |

```bash
cp .env.example .env            # then fill values from the secret owner; never commit .env
py -3.14 -m venv backend/.venv
backend/.venv/Scripts/python -m pip install -r backend/requirements/dev.txt
cd frontend && npm ci
```
Do **not** run `celery worker` on Windows (unsupported, T010). Workers run on the Linux server.

## 7. Server prerequisites (not yet available)
Deployment configuration for the existing VPS (nginx, systemd units for Daphne, the Celery worker and beat, Redis settings, environment template, read-only pre-flight and smoke scripts) is in [deploy/](../deploy/README.md) (2026-12-14). The following are needed before the environment can run (Batch 2 decisions 10 and 14). Until then, nothing is deployed.
- A designated Linux server with Python 3.14 and Node 24 (for the build), or Docker.
- A reverse proxy with TLS serving the built SPA and forwarding `/api` and `/ws` to Daphne (T018).
- Remote TLS Redis.
- Process supervision for Daphne, the Celery worker and Beat.
- A secret store or environment injection.
- Outbound access to Neon.
- CI.

## 8. Dependency management
- **Backend:** exact top-level pins in `backend/requirements/base.in`. The transitive lock is `base.txt`; dev tools are in `dev.txt`. To change a dependency: update T001, edit `base.in`, use a fresh venv, run `pip check`, regenerate `base.txt`, then run all checks.
- **Frontend:** exact versions (`save-exact`, `engine-strict`). Use `npm ci` from `package-lock.json`.

## Appendix A. Superseded local Docker stack
The local-first compose project `finetouch-ec` (`docker-compose.yml`: `postgres:18.7` on `127.0.0.1:54318`, `redis:8.12.2-alpine` on `127.0.0.1:63790`) is **superseded** by B034.
- Its containers were **stopped** on 2026-12-12 (`docker compose -p finetouch-ec stop`).
- Volumes `finetouch-ec_pgdata` and `finetouch-ec_redisdata` are **preserved**.
- They hold only Stage B local development state (the migrated foundation schema; never real data). Nothing was copied to Neon.
- Deleting them is an owner decision (Batch 2 decision 16). Until then, do not run `docker compose down -v`.
