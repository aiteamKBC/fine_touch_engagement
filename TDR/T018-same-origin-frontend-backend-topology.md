# T018 — Same-origin frontend/backend topology

| Field | Value |
|---|---|
| **ID** | T018 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Implemented** |
| **Approved by owner** | Yes — 2026-12-12 |

## 1. Technical context
Session cookies plus CSRF work best when the SPA and API share one origin.

## 2. Problem being addressed
Avoid cross-site cookie and CORS complexity.

## 3. Architectural constraints
Secure, HttpOnly cookies; SameSite protection.

## 4. Available alternatives
- Separate origins + CORS + `SameSite=None` cookies.
- **Same origin:** Vite dev proxy for `/api` and `/ws` in development; reverse proxy serving the SPA build and routing `/api`/`/ws` to Daphne in production.

## 5. Recommended solution
Same origin. No `django-cors-headers` needed.

## 6. Reasoning and trade-offs
Simpler and more secure. CSRF and SameSite=Lax work without exceptions.

## 7. Approved technical decision
**Original decision (Accepted 2026-12-12, Batch 1) — development part superseded by the cloud-first revision below:** Same-origin topology: Vite dev proxy for `/api` and `/ws` locally. A reverse proxy in production (its details depend on T016 production, which is blocked). No CORS package.

#### Revision 2026-12-12 — cloud-first infrastructure ([B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md))
| Item | Detail |
|---|---|
| Previous decision | Same-origin via the Vite dev proxy to `127.0.0.1:8000` locally; reverse proxy in production. |
| New decision | Same-origin is unchanged. On the cloud server a **reverse proxy** serves the built SPA and forwards `/api` and `/ws` to Daphne (the normal shared-development topology). The Vite dev server is **optional**; when used, its proxy target must be given explicitly in `FTEC_DEV_BACKEND_URL` (no localhost default). Still no CORS package. |
| Date | 2026-12-12 |
| Reason | Owner message of 2026-12-12, “Cloud-First Infrastructure, Neon Integration, Database Engineering & Architecture Review”: cloud-first replaces local-first; developer machines are for editing, documentation, Git and review only. |
| Affected components | `frontend/vite.config.ts`, `.env.example`. |
| Related BRDs / TDRs | [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md); T016. |
| Migration / implementation implications | Reverse-proxy software and TLS certificates depend on the cloud server (Batch 2 decision 14). |
| Approval status | Owner decision (cloud-first). Server-side reverse proxy not yet implemented. |

## 8. Security implications
No CORS surface.

## 9. Performance implications
None.

## 10. Maintainability and scalability implications
One origin to configure.

## 11. Related BRDs
[B013](../BRDs/B013-session-and-login-policy.md), [B014](../BRDs/B014-remote-access-restrictions.md), [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md)

## 12. Related TDRs
[T004](./T004-authentication-session-cookies-email-login-argon2.md), [T009](./T009-real-time-communication-django-channels.md), [T016](./T016-deployment-environments-and-local-development.md)

## 13. Impacted components
vite.config.ts, reverse proxy config.

## 14. Risks and limitations
None significant.

## 15. Implementation and verification considerations
**Implemented 2026-12-12 (local):** Vite proxy `/api` + `/ws` → 127.0.0.1:8000; verified live (HTTP 200 and WebSocket pong through :5173). No CORS package. Production reverse proxy depends on T016 production (Blocked).

**Cloud-first revision (2026-12-12):** Vite proxy target now from `FTEC_DEV_BACKEND_URL`; the dev server refuses to start without it. Server reverse proxy pending a server.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Owner approval (Batch 1). Approved as recommended. | Accepted |
| 2026-12-12 | Stage B: same-origin dev topology implemented | Implemented |
| 2026-12-12 | Revised: reverse proxy on the cloud server; Vite optional with explicit backend URL (B034). | Implemented (server proxy pending) |

