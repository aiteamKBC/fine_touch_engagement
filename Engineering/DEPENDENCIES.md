# Dependency and Version Matrix

Supports [T001](../TDR/T001-technology-stack-and-pinned-versions.md) (**Accepted 2026-12-12; installed and verified in Stage B**). Last updated: 2026-12-30 (Shopify commerce: no new dependency). Earlier: 2026-12-29 (omnichannel messaging: no new dependency). Earlier: 2026-12-12.

## 1. Runtimes and services (installed and verified)
| Component | Version | Source / evidence |
|---|---|---|
| Python | 3.14.2 | `py -3.14` (reference machine) |
| Node.js / npm | 24.12.0 / 11.6.2 | reference machine |
| PostgreSQL (development) | **Neon PostgreSQL 18.7** (dedicated Fine Touch project) | `server_version` via `verify_database_target`, 2026-12-12 |
| libpq (client) | 18.4 (bundled with `psycopg[binary]`) | `psycopg.pq.version()` |
| Redis (development) | remote, **not provisioned** (must be Redis 8–compatible, TLS) | — |
| *Superseded local stack* | PostgreSQL 18.7 (`postgres:18.7`), Redis 8.12.2 (`redis:8.12.2-alpine`), Docker Engine 29.6.2 | Stage B evidence; containers stopped 2026-12-12 (B034) |

## 2. Backend: top-level pins (`backend/requirements/base.in`)
Full transitive lock: `backend/requirements/base.txt`. `pip check`: *No broken requirements found.* No prerelease versions.

| Package | Installed | Approved under | Compatibility evidence |
|---|---|---|---|
| Django | 6.1.4 | T001 | Python 3.12–3.14 supported |
| djangorestframework | 3.18.3 | T001 | Declares Django 5.2/6.0/6.1; project API tests pass |
| channels | 4.3.2 | T001 | See §4. **Upstream suite 82/82 passed on Django 6.1.4**; project WebSocket tests pass |
| channels-redis | 4.3.0 | T001 | Project Redis channel-layer round-trip test passes against Redis 8.12.2 |
| daphne | 4.2.3 | T001 (T009) | Live ASGI server for HTTP + WS verified through the Vite proxy |
| celery (+kombu 5.7.0) | 5.7.0 | T001 | Declares Python 3.14; eager task test passes; real broker connection to Redis verified |
| redis (redis-py) | 8.2.0 | T001 | Health check + broker |
| psycopg[binary] | 3.3.10 | T001 | Migrations applied to PostgreSQL 18.7 |
| argon2-cffi | 25.1.0 | T001 | Test asserts `argon2$argon2id$` hashes |
| ruff (dev) | 0.17.7 | T001 additional | Lint + format clean |

**Deferred (approved for a future phase):** `django-axes`, `drf-spectacular`.
**Deliberately not used:** `django-environ` (stdlib helper `config/env.py`), `django-celery-results`, `django-cors-headers` (same origin), `pytest-django` (Django runner).

**Shopify commerce (2026-12-30, [T037](../TDR/T037-shopify-commerce-integration-architecture.md)): no new dependency, backend or frontend.** GraphQL Admin API calls use the standard library (`urllib.request`, `json`); webhook signatures use `hmac`, `hashlib` and `base64`; no Shopify SDK or HTTP client library was added.

**Omnichannel messaging (2026-12-29, [T033](../TDR/T033-meta-integration-boundary.md)): no new dependency, backend or frontend.** Meta Graph API calls use the standard library (`urllib.request`, `json`); webhook and automation signatures use `hmac` and `hashlib`; no Meta SDK, HTTP client library, AI SDK or n8n client was added. Any future dependency (for example an official SDK or a media-processing library) needs a TDR entry and owner approval (AGENTS.md §2).

## 3. Frontend: exact pins (`frontend/package.json`, lock `package-lock.json`)
`npm install`: 328 packages audited, **0 vulnerabilities**. No prerelease versions. Only unmet entries in `npm ls` are optional binaries for other platforms (Tailwind oxide).

| Package | Installed | Approved under | Notes |
|---|---|---|---|
| react / react-dom | 19.3.1 | T001 | — |
| typescript | 6.0.3 | T001 | typescript-eslint 8.75 supports `<6.1.0`; TS 7 deferred |
| vite | 8.4.2 | T001 | — |
| @vitejs/plugin-react | 6.3.1 | T001 | peer `vite ^8` ✔ |
| react-router | 8.5.4 | T001 | SPA mode: `createBrowserRouter` + `RouterProvider` from `react-router/dom`; no framework mode |
| tailwindcss / @tailwindcss/vite | 4.3.5 | T001 | peer `vite ^8` ✔ |
| radix-ui | 1.8.4 | T001 | `ToggleGroup`, `Direction` used |
| lucide-react | 1.91.0 | T001 | — |
| @tanstack/react-query | 5.108.7 | T001 | — |
| zod | 4.6.7 | T001 | — |
| i18next / react-i18next | 27.2.12 / 18.0.3 | T001 additional, T017 | peer TS ^5–^7 ✔ |
| vitest | 5.1.2 | T001 additional | — |
| @testing-library/react / dom / jest-dom / user-event | 16.3.3 / 10.4.2 / 8.0.0 / 14.6.15 | T001 additional | jest-dom 8 peer `vitest >=5 <6` ✔ |
| jsdom | **29.1.1** | T001 additional (Vitest/Testing Library environment) | **Deviation:** jsdom ≥ 30.0.0 requires Node ≥ 24.15; the machine has 24.12. 29.1.1 is the newest stable release supporting it |
| eslint / @eslint/js / typescript-eslint / eslint-plugin-react-hooks / globals | 10.17.0 / 10.0.1 / 8.75.0 / 7.1.1 / 17.15.0 | T001 additional (ESLint) | — |
| prettier | 3.10.2 | T001 additional | — |
| @types/react / @types/react-dom | 19.3.3 / 19.3.0 | supporting T001 | — |

**Installed in Phase 2 (2026-12-12, approved in T001):** `react-hook-form` **7.93.0** and `@hookform/resolvers` **7.0.14** (supports Zod 4). `npm install` added 6 packages; `npm audit`: 0 vulnerabilities.

**Brand fonts (2026-12-12, owner request "Brand Identity & Frontend Visual Enhancement", T001 revision):** `@fontsource/noto-sans-arabic` **5.3.1** and `@fontsource/inter` **5.3.2** (OFL-1.1). These are the official interface typefaces of the Kent Fine Touch brand, self-hosted as WOFF2 with no CDN; the same packages the brand website uses. Only weights 400/500/600 are imported. `npm audit`: 0 vulnerabilities. See [BRAND.md](./BRAND.md).
**Still approved but not installed:** `recharts` (dashboards).

**Backend, Phase 2:** `cryptography==51.0.1` is now declared in `base.in` and used directly (Fernet encryption of MFA secrets). It was already in `base.txt` as a dependency of Twisted/daphne, so no new package was downloaded. This direct use was **confirmed by the owner on 2026-12-12**.

**Backend, Phase 2 final fixes (2026-12-12, owner-approved, T001 revision):**

| Package | Version | Licence | Purpose |
|---|---|---|---|
| `pyotp` | 2.12.5 | MIT | TOTP code calculation (replaces the earlier standard-library implementation; same parameters, so existing enrollments stay valid). |
| `qrcode` | 8.2 | BSD | Enrollment QR code rendered on the server as SVG. No Pillow; no network use. |
| `colorama` | 0.4.6 | BSD | Windows-only dependency of `qrcode` (`sys_platform == "win32"` marker in `base.txt`). |

## 4. Django 6.1 ↔ Channels 4.3.2 compatibility evidence (owner condition)
1. **Metadata:** Channels 4.3.2 (released 2025-11-20) declares classifiers only up to Django 6.0. The upstream `main` branch adds Django 6.1 to its CI matrix (`tox.ini`: `py{312,313,314}-dj61`; commits "Add test support for Django 6.1", "Updated django6.1 dependency to stable version"). No release containing this yet.
2. **Upstream test suite:** the Channels **4.3.2 tagged source** test suite, run in an isolated throwaway venv (`.local/channels-verify`) with Django 6.1.4, Daphne 4.2.3 and Python 3.14.2: **82 passed, 0 failed** (pytest 9.2.0, pytest-django 4.14.0, pytest-asyncio 1.5.0; verification-only tools, not project dependencies).
3. **Project tests** (`apps/core/tests/test_realtime.py`) against the real ASGI application: origin validation, session-cookie authentication through `AuthMiddlewareStack` on Django 6.1 sessions, JSON consumer, Redis channel-layer round trip: all pass.
4. **Live run:** Daphne dev server; HTTP and WebSocket requests through the Vite proxy succeed; a foreign `Origin` is rejected (`WebSocket REJECT`).

**Conclusion:** Django 6.1.4 is retained, with no fallback to 6.0 needed. **Residual risk:** formal classifier support arrives in the next Channels release. Re-run the evidence on every Channels/Django upgrade.

## 5. Known warnings
- Daphne 4.2.3 on Python 3.14/Windows emits `DeprecationWarning` for `asyncio.WindowsSelectorEventLoopPolicy` (removal planned in Python 3.16). No functional impact now. Track it before any Python 3.16 upgrade.
- Vite build warns that the single JS chunk is 520 kB (162 kB gzip). Route-level code-splitting will be added as pages are introduced.
