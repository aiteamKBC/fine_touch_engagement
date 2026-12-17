# Deployment handover: Fine Touch Engagement Center on the existing VPS

For the designated deployment engineer. This covers the first release, **before telephone-provider integration**. Prepared 2026-12-14; nothing has been deployed yet.

## 1. What runs where
| Component | Runs on | Notes |
|---|---|---|
| nginx (HTTPS, SPA, reverse proxy) | VPS | [nginx/finetouch-ec.conf](nginx/finetouch-ec.conf). Serves `frontend/dist`, proxies `/api/` and `/ws/` to Daphne. Blocks `/api/v1/telephony/`. |
| Daphne (Django API + WebSockets) | VPS, `127.0.0.1:8001` | [systemd/ftec-daphne.service](systemd/ftec-daphne.service) |
| Celery worker (queue `ftec`) | VPS | [systemd/ftec-celery-worker.service](systemd/ftec-celery-worker.service) |
| Celery beat (maintenance every 5 s) | VPS, **exactly one instance** | [systemd/ftec-celery-beat.service](systemd/ftec-celery-beat.service) |
| Redis (broker, Channels layer, shared cache) | VPS, loopback only | [redis/finetouch-ec.conf](redis/finetouch-ec.conf): password, `noeviction` |
| PostgreSQL | **Existing Fine Touch Neon database** | No local database. Same project, branch and endpoint as today. |

The VPS is **not** approved for telephone media or call recordings. Nothing in this release records audio, stores recordings or sends media through the VPS.

## 2. Prerequisites
- Linux VPS with Python **3.14**, and Node **24.x** for building the frontend (or build elsewhere and copy `frontend/dist`).
- nginx 1.25 or newer, Redis 7 or newer, and certbot (or other TLS certificates) for the public host name.
- Outbound TCP 5432 to Neon.
- Service user `finetouch`; code in `/opt/finetouch-ec`; secrets in `/etc/finetouch-ec/production.env` (mode 0640, owner `root:finetouch`).
- Secrets from the project owner: Neon URLs and IDs, and **the existing `FTEC_MFA_ENCRYPTION_KEY`**. With a different key, every Super Admin must have MFA reset.

## 3. Install
```bash
# Code (the release the owner approves), backend
sudo -u finetouch git clone <repository> /opt/finetouch-ec       # or copy the approved release
cd /opt/finetouch-ec/backend
sudo -u finetouch python3.14 -m venv .venv
sudo -u finetouch .venv/bin/pip install -r requirements/base.txt   # pinned; no dev tools on the server

# Frontend (static build, no runtime variables)
cd /opt/finetouch-ec/frontend && npm ci && npm run build            # output: frontend/dist

# Configuration
sudo install -d -m 0750 -o root -g finetouch /etc/finetouch-ec
sudo install -m 0640 -o root -g finetouch deploy/env/production.env.example /etc/finetouch-ec/production.env
sudoedit /etc/finetouch-ec/production.env                           # fill every CHANGE_ME
# Redis: apply deploy/redis/finetouch-ec.conf, set the same password as in FTEC_REDIS_URL, restart redis-server
# nginx: install deploy/nginx/finetouch-ec.conf, replace the host name, obtain certificates, `nginx -t`, reload
sudo cp deploy/systemd/*.service /etc/systemd/system/ && sudo systemctl daemon-reload
```

## 4. Environment variables
The template is [env/production.env.example](env/production.env.example). It lists every variable; the full reference is in `Engineering/ENVIRONMENTS.md` §2. Values that must not change without the owner:

| Variable | Production value |
|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings.production` (forces DEBUG off and HTTPS-only cookies) |
| `FTEC_TELEPHONY_PROVIDER` | `none` (or unset): telephony shows **Not configured**. `simulated` is refused at start-up (`telephony.E001`). |
| `FTEC_TELEPHONY_WEBHOOK_SECRET` | **unset** |
| `FTEC_RECORDING_POLICY` / `FTEC_RECORDING_STORAGE` | `off` / `disabled`. Storage `filesystem` is refused in production (`core.E006`) until B016 is approved. |
| `FTEC_TRANSCRIPTION_ENGINE` / `FTEC_SUMMARY_ENGINE` | `disabled` (no external AI) |
| `FTEC_TRUSTED_PROXY_COUNT` | `1` (one nginx) |
| `FTEC_REDIS_URL` | `redis://:<password>@127.0.0.1:6379/0` (loopback; TLS not needed) |

## 5. Pre-flight and safe migration verification (read-only)
```bash
sudo -u finetouch bash /opt/finetouch-ec/deploy/scripts/preflight.sh
```
The script checks:
1. System checks: no errors.
2. The database identity matches the pinned Neon project, branch and endpoint.
3. `migrate --check`: the database already matches the code.
4. Telephony is `not_configured` and never the test adapter.
5. The maintenance task is registered.

On 2026-12-14 the Neon database had **every migration applied**, so this release needs **no migration**.

If step 3 ever reports pending migrations, **stop**. Applying them needs the owner's written authorisation and the guarded procedure in `Engineering/ENVIRONMENTS.md` §4: direct URL, `FTEC_DATABASE_ACCESS=migration`, and a Neon snapshot first. Never run `flush`, the test suite or the parked historical import (`backend/parked/`) against this database.

## 6. Start, health checks and smoke test
```bash
sudo systemctl enable --now redis-server ftec-daphne ftec-celery-worker ftec-celery-beat
systemctl status ftec-daphne ftec-celery-worker ftec-celery-beat
bash deploy/scripts/smoke.sh https://<host>
```
- **Health probe for monitoring:** `GET /api/v1/health/` returns `200 {"status":"ok"}` when the database and Redis are reachable, and `503 {"status":"degraded"}` otherwise. Telephony is deliberately not part of it, so "Not configured" does not fail the probe.
- **Detailed status:** the System status page (`/status`, Super Admin with MFA) shows the database, Redis, telephony and the last maintenance run.
- **WebSockets:** `wss://<host>/ws/health/` answers `{"type":"ping"}` with `pong`. Live updates use `/ws/live/`.
- **Logs:** `journalctl -u ftec-daphne -u ftec-celery-worker -u ftec-celery-beat`.
- **HSTS:** starts at 3600 s (`DJANGO_HSTS_SECONDS` and the nginx header). Raise both to 31536000 after a week of stable HTTPS. `includeSubDomains` and preload are the domain owner's decision; `check --deploy` keeps showing `security.W005` and `security.W021` until then.

## 7. Behaviour before telephone integration (expected)
- Sign-in, users, MFA, presence, callbacks, follow-ups, preview records, call history, outcomes, quality drafts, recordings list and analytics all work.
- Agent workspace and Operations show **"Telephone service not configured"**. Placing or controlling a call is refused (`503 telephony_not_configured`) and nothing is stored, so there are no fake successful calls.
- Quality evaluations can be saved as drafts. Submission is refused until the owner approves the scorecard.

## 8. Go-live cautions
- **Stop the workstation preview** (Django and Vite servers on the developer machine) before going live. It uses the same Neon database with the test adapter.
- Use a **new** `DJANGO_SECRET_KEY`. Existing sessions end, so users sign in again.
- **Rollback:** stop the three services and restore the previous release directory. No schema change is involved.
- **Scaling:** one Daphne process is sized for a small call centre. For more, run more Daphne units on other ports behind the nginx `upstream`, but keep one beat.
