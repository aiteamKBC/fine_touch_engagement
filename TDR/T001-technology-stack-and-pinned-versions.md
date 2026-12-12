# T001 — Technology stack and pinned versions

| Field | Value |
|---|---|
| **ID** | T001 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Implemented** |
| **Approved by owner** | Yes — 2026-12-12 |

## 1. Technical context
The owner's preferred baseline: Python, Django 6, DRF, React 19, TypeScript, Vite, React Router, Tailwind CSS, Radix UI, Lucide, Recharts, TanStack Query, React Hook Form, Zod, PostgreSQL, Channels, Redis, Celery, Docker. Versions were checked against PyPI and npm on 2026-12-12. The full matrix is in [Engineering/DEPENDENCIES.md](../Engineering/DEPENDENCIES.md).

## 2. Problem being addressed
Choose compatible, supported versions without silently swapping technologies or adding unnecessary dependencies.

## 3. Architectural constraints
No Next.js, Prisma, Node.js backend or Server Actions (brief §3). Independent of LMS V2. Must run on the local machine: Python 3.14.2 (via `py`), Node 24.12, Docker 29.6.

## 4. Available alternatives
- **Django 6.1.x** (current feature release, supported until about Dec 2027) **vs 6.0.x** (security-only, ends about Apr 2027) **vs waiting for 6.2 LTS** (expected Apr 2027).
- **TypeScript 7.0.x** (new native compiler; latest) **vs TypeScript 6.0.x**. typescript-eslint 8.75 supports only `>=4.8.4 <6.1.0`.
- **React Router 8 "data/declarative" (SPA) mode vs "framework" mode**. Framework mode brings in server rendering and a Node runtime, which conflicts with the brief.

## 5. Recommended solution
**Backend:** Python 3.14 · Django 6.1.x · DRF 3.18.x · Channels 4.3.x + channels-redis 4.3.x · Daphne 4.2.x · Celery 5.7.x · redis-py 8.x · psycopg 3.3.x (binary) · argon2-cffi 25.x.
**Frontend:** Node 24 LTS · React 19.3 · TypeScript **6.0.x** · Vite 8.x + @vitejs/plugin-react 6.x · React Router 8.x (SPA mode) · Tailwind CSS 4.3 (`@tailwindcss/vite`) · `radix-ui` 1.x (unified package) · lucide-react · Recharts 3.x · TanStack Query 5.x · React Hook Form 7.x + @hookform/resolvers · Zod 4.x.
**Services:** PostgreSQL 18 and Redis 8 as Docker images (local).
**New dependencies that need explicit approval** (not in the owner baseline): `@hookform/resolvers` (connects Zod to RHF), `i18next` + `react-i18next` (T017), `django-axes` (T004), `drf-spectacular` (T008), Vitest + Testing Library (T015), ruff + ESLint/typescript-eslint + Prettier (dev only).

## 6. Reasoning and trade-offs
Django 6.1 has the longest support runway until 6.2 LTS. Plan an upgrade to 6.2 LTS in mid-2027. **Risk:** Channels 4.3.2 declares support only up to Django 6.0, so the Stage B foundation tests must verify Channels on 6.1. If they fail, fall back to Django 6.0.x and record the change in this TDR.
TypeScript 6.0 is chosen over 7.0 because the lint toolchain does not support 7 yet. Revisit when typescript-eslint adds support.
`django-environ` and `django-celery-results` are deliberately left out: their declared Django support lags, and stdlib `os.environ` plus the Redis result backend are enough.

## 7. Approved technical decision
**Accepted 2026-12-12.** Stack approved as recommended: Python 3.14, Django 6.1, DRF, Channels (+ channels-redis, Daphne), Celery, PostgreSQL 18, Redis 8, React 19, TypeScript 6.0, Vite, React Router 8 in SPA mode, Tailwind CSS, Radix UI, Lucide, Recharts, TanStack Query, React Hook Form, Zod.
Additional dependencies approved: `@hookform/resolvers`, `i18next`, `react-i18next`, Vitest, Testing Library, Ruff, ESLint, Prettier. **Deferred:** `django-axes`, `drf-spectacular` (future phase).
Owner conditions: stable releases only (no prereleases); verify real compatibility (especially Django ↔ Channels), and do not treat a successful install as proof; document and report any deviation here; avoid unnecessary dependencies.
Final pinned versions and compatibility evidence: see section 15 and [Engineering/DEPENDENCIES.md](../Engineering/DEPENDENCIES.md).

#### Revision 2026-12-12 — cloud-first infrastructure ([B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md))
| Item | Detail |
|---|---|
| Previous decision | Approved stack, verified locally with PostgreSQL 18 and Redis 8 in local Docker. |
| New decision | **Stack unchanged** (Django/DRF/Channels/Celery, React/Vite, PostgreSQL 18, Redis 8). PostgreSQL is now provided by Neon (server 18.7; client libpq 18.4 via `psycopg[binary]`). Docker is **not required on workstations**. No new dependency was added for the cloud transition. |
| Date | 2026-12-12 |
| Reason | Owner message of 2026-12-12, “Cloud-First Infrastructure, Neon Integration, Database Engineering & Architecture Review”: cloud-first replaces local-first; developer machines are for editing, documentation, Git and review only. |
| Affected components | Engineering/DEPENDENCIES.md. |
| Related BRDs / TDRs | [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md); T006, T016. |
| Migration / implementation implications | None for code. Redis 8 compatibility of the chosen managed Redis must be checked when it is selected. |
| Approval status | Owner decision (cloud-first; “do not change the approved Django and React technology stack”). |

## 8. Security implications
All versions are supported releases. Lockfiles are committed (`uv.lock`/`requirements*.txt` with hashes; `package-lock.json`). Run `pip-audit` and `npm audit` in CI.

## 9. Performance implications
No concerns at this scale.

## 10. Maintainability and scalability implications
Pin exact versions. Upgrades go through a TDR revision. Plan Django 6.2 LTS migration.

## 11. Related BRDs
[B001](../BRDs/B001-product-vision-and-long-term-capability-catalogue.md), [B007](../BRDs/B007-independence-from-lms-v2-and-kbc-assets.md), [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md)

## 12. Related TDRs
[T002](./T002-modular-monolith-architecture.md), [T009](./T009-real-time-communication-django-channels.md), [T010](./T010-background-processing-celery.md), [T015](./T015-testing-strategy.md), [T017](./T017-internationalisation-and-rtl.md)

## 13. Impacted components
Whole repository.

## 14. Risks and limitations
Channels on Django 6.1 is not formally declared (see fallback). TypeScript 7 migration deferred.

## 15. Implementation and verification considerations
**Implemented and verified 2026-12-12.** Installed versions and full evidence: [Engineering/DEPENDENCIES.md](../Engineering/DEPENDENCIES.md).
- Django **6.1.4** retained after verification (no fallback needed). Channels 4.3.2: upstream suite 82/82 passed on Django 6.1.4/Python 3.14.2; project WebSocket and session-auth tests pass; live Daphne check passed.
- **Deviation 1 — jsdom 29.1.1** (not 31.x): jsdom ≥30 requires Node ≥24.15; the machine has Node 24.12. Newest stable compatible release chosen.
- **Deviation 2 — install timing:** `recharts`, `react-hook-form`, `@hookform/resolvers` are approved but deferred until first use (dashboards / Phase 2 forms), to avoid unused dependencies.
- **Added supporting dev tools** (implied by approved items): `@testing-library/dom`, `@testing-library/jest-dom`, `@testing-library/user-event` (Testing Library), `jsdom` (Vitest DOM environment), `@eslint/js`, `eslint-plugin-react-hooks`, `globals`, `typescript-eslint` (ESLint for TS/React), `@types/react*`.
- No prerelease packages. `pip check` clean; `npm audit` 0 vulnerabilities.

**Phase 2 (2026-12-12):**
- Installed the approved, deferred `react-hook-form` **7.93.0** and `@hookform/resolvers` **7.0.14** (first forms). `npm audit`: 0 vulnerabilities.
- `cryptography` **51.0.1** is now declared directly in `base.in` (it was already in the lock via Twisted/daphne) and used for MFA secret encryption. **Deviation for owner confirmation:** a direct use of an already-locked package; no new package was downloaded.
- ~~TOTP uses the Python standard library (no OTP dependency). QR-code display would need a new dependency and is not included.~~ Superseded by the revision below (2026-12-12).

**Phase 2 final fixes (2026-12-12):** see the revision below. `pyotp` **2.12.5** and `qrcode` **8.2** installed; `pip check` clean; RFC 6238 vectors and a compatibility test against the previous implementation pass.

#### Revision 2026-12-12 — MFA dependencies (Phase 2 final fixes)
| Item | Detail |
|---|---|
| Previous decision | TOTP implemented with the Python standard library; no QR code (setup key or `otpauth://` link only). `cryptography` used directly for MFA-secret encryption (pending confirmation). |
| New decision | **`pyotp==2.12.5`** (MIT, no dependencies) computes TOTP codes: an established implementation replaces the project-specific calculation. **`qrcode==8.2`** (BSD) renders the enrollment QR code on the server as SVG (pure Python, no Pillow; on Windows it pulls `colorama` 0.4.6). The QR code is generated locally; the secret is never sent to an external service. `cryptography==51.0.1` direct use is **confirmed**. Parameters unchanged (SHA-1, 6 digits, 30 s), so existing enrollments stay valid; replay protection (`last_used_counter`) is kept in project code because PyOTP's `verify()` does not return the matched step. |
| Date | 2026-12-12 |
| Reason | Owner message of 2026-12-12, "Phase 2 Final Fixes, Local Startup & Super Admin Bootstrap" §2 (PyOTP, a maintained QR library and `cryptography` approved). |
| Affected components | `backend/apps/accounts/totp.py`, MFA enrollment API and page, `requirements/base.in`/`base.txt`, Engineering/DEPENDENCIES.md. |
| Related BRDs / TDRs | [B014](../BRDs/B014-remote-access-restrictions.md); T004, T014. |
| Migration / implementation implications | None for the database. New response field `qr_svg` on `POST auth/mfa/enrollment/`. |
| Approval status | Owner-approved 2026-12-12. |

#### Revision 2026-12-12 — brand fonts (frontend visual identity)
| Item | Detail |
|---|---|
| Previous decision | System fonts only ("Segoe UI", Tahoma…); no web-font dependency. |
| New decision | `@fontsource/noto-sans-arabic` **5.3.1** and `@fontsource/inter` **5.3.2** (OFL-1.1): the official Kent Fine Touch interface typefaces, self-hosted WOFF2 (no font CDN, privacy unchanged). Weights 400/500/600 only. |
| Date | 2026-12-12 |
| Reason | Owner message of 2026-12-12, "Brand Identity & Frontend Visual Enhancement" §6 (approved logo and font assets). |
| Affected components | `frontend/src/index.css`, `package.json`/`package-lock.json`, Engineering/BRAND.md, Engineering/DEPENDENCIES.md. |
| Related BRDs / TDRs | [B006](../BRDs/B006-arabic-and-english-user-interface-with-rtl-support.md), [B009](../BRDs/B009-default-ui-language-locale-and-numeral-style.md); T017. |
| Migration / implementation implications | None for backend or database. |
| Approval status | Owner-authorised 2026-12-12. |

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Owner approval (Batch 1). Stack and additional dependencies approved with conditions. | Accepted |
| 2026-12-12 | Stage B: installed and verified; deviations jsdom 29.1.1 and deferred install of 3 approved libraries | Implemented |
| 2026-12-12 | Clarified for cloud-first: stack unchanged; Neon provides PostgreSQL 18.7; Docker optional on workstations (B034). | Implemented |
| 2026-12-12 | Phase 2 dependency notes (RHF, resolvers, cryptography direct) | Implemented |
| 2026-12-12 | Owner approved PyOTP, qrcode and the direct use of cryptography; standard-library TOTP replaced; QR enrollment added | Implemented |
| 2026-12-12 | Brand fonts (Noto Sans Arabic, Inter via Fontsource) for the Kent Fine Touch visual identity | Implemented |

