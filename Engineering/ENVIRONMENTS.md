# Environments, collaboration and commands

Governed by:
- [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md) (cloud-first, Approved 2026-12-12)
- [T016](../TDR/T016-deployment-environments-and-local-development.md) (revised 2026-12-12)
- [T015](../TDR/T015-testing-strategy.md) (revised)
- [T006](../TDR/T006-database-architecture-postgresql.md) (revised)
- [T018](../TDR/T018-same-origin-frontend-backend-topology.md)

Replaces the former `LOCAL_DEVELOPMENT.md` (local-first; superseded 2026-12-12).

Last updated: 2026-12-12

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
| **Production** | not created | Undecided (B016) | Undecided | Undecided | 🔴 Blocked (B016/B017) |
| *Workstation* | none required | none | none | — | Editing, docs, Git, review, offline checks |

The environment is always explicit. `manage.py`, ASGI and Celery read `.env` (git-ignored) at the repository root, or real environment variables on the server. There is **no default** `DJANGO_SETTINGS_MODULE`.

## 2. Environment variables
Template with placeholders: [`.env.example`](../.env.example). Real values live only in the git-ignored `.env`, or in the server's secret store. They are never committed, printed or pasted into issues.

| Variable | Required in | Secret | Purpose / rules |
|---|---|---|---|
| `DJANGO_SETTINGS_MODULE` | all | no | `config.settings.development` or `config.settings.test`. Any other value fails system check `core.E001`. |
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
| `FTEC_DEV_BACKEND_URL` | optional (workstation) | no | Target for the optional Vite dev-server proxy. With no default, the dev server refuses to start without it. |

**Accepted URL parameters** for the Neon URLs are `sslmode` (`require`, `verify-ca` or `verify-full`), `channel_binding`, `sslrootcert` and `connect_timeout`. Anything else is rejected. On the Linux server use `sslmode=verify-full&sslrootcert=system`. That setting fails on the Windows workstation, whose libpq does not use the Windows certificate store.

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
The following are needed before the shared development environment can run (Batch 2 decisions 10 and 14). Until then, nothing is deployed.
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
