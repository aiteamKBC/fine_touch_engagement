# T009 — Real-time communication (Django Channels)

| Field | Value |
|---|---|
| **ID** | T009 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Accepted** |
| **Approved by owner** | Yes — 2026-12-12 (Final Owner Authorization: Execute Phase 2) |

## 1. Technical context
Presence, live monitoring, call events and notifications need push updates.

## 2. Problem being addressed
Pick the transport and server.

## 3. Architectural constraints
Owner baseline: Django Channels + Redis.

## 4. Available alternatives
- **WebSockets via Channels** vs Server-Sent Events vs polling.
- ASGI server: **Daphne** (maintained by Django, integrates with `runserver`) vs Uvicorn.

## 5. Recommended solution
Single ASGI application served by Daphne. HTTP and WebSocket share the origin. WebSocket auth reuses the session cookie (`AuthMiddlewareStack`) with an Origin check (`AllowedHostsOriginValidator`). Redis channel layer. Only a health/echo consumer in the foundation; feature consumers come later.

#### Revision 2026-12-12 — cloud-first infrastructure ([B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md))
| Item | Detail |
|---|---|
| Previous decision | Channels with a local Redis channel layer (db 0). |
| New decision | Proposed: channel layer on a **remote, TLS-only (`rediss://`) Redis** reachable from the cloud server, isolated by key prefix `ftec` (logical DB numbers are not assumed to be available on managed Redis). When `FTEC_REDIS_URL` is unset the channel layer is disabled (system check `core.W001`); there is no local fallback. |
| Date | 2026-12-12 |
| Reason | Owner message of 2026-12-12, “Cloud-First Infrastructure, Neon Integration, Database Engineering & Architecture Review”: cloud-first replaces local-first; developer machines are for editing, documentation, Git and review only. |
| Affected components | `config/settings/base.py` (`configure_redis`), `apps/core/services.py` health check. |
| Related BRDs / TDRs | [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md), B017, B022; T010, T016. |
| Migration / implementation implications | Remote Redis provider and plan are undecided (Batch 2 decision 10; may be a paid resource, B017). |
| Approval status | Proposed (TDR still awaiting owner approval). |

## 6. Reasoning and trade-offs
Bidirectional and fits the baseline. Same-origin cookie auth avoids tokens in URLs.

## 7. Approved technical decision
**Accepted 2026-12-12** (source: Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”). Redis and the Channels channel layer run on the existing Linux server (Batch 2 decision 10, option B). Not provisioned yet; until then the feature is disabled and reported (no local fallback). Phase 2 does not depend on it.

## 8. Security implications
Origin validation; authz per consumer; no secrets in messages.

## 9. Performance implications
Fine for dozens of concurrent sockets.

## 10. Maintainability and scalability implications
One server process type for HTTP and WS.

## 11. Related BRDs
[B022](../BRDs/B022-agent-presence-states-and-after-call-work.md), [B032](../BRDs/B032-notification-channels.md), [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md)

## 12. Related TDRs
[T004](./T004-authentication-session-cookies-email-login-argon2.md), [T010](./T010-background-processing-celery.md)

## 13. Impacted components
config/asgi.py, consumers.

## 14. Risks and limitations
Channels/Django 6.1 support not formally declared (T001).

## 15. Implementation and verification considerations
**Stage B (2026-12-12):** foundation only: ASGI `ProtocolTypeRouter`, `AllowedHostsOriginValidator` + `AuthMiddlewareStack`, Redis channel layer (db 0), `/ws/health/` consumer. Verified by tests and a live run. Feature consumers await approval of this TDR.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Note | Channels/Celery technologies were approved under T001. Stage B implements only the foundation-level ASGI routing, Redis channel layer and a WebSocket health consumer, needed to verify compatibility. The feature-level design remains Proposed. | Proposed |
| 2026-12-12 | Cloud-first proposal added: remote TLS Redis, key-prefix isolation, no local fallback (B034). | Proposed |
| 2026-12-12 | Accepted: Redis/Channels channel layer on the existing Linux server | Accepted (not provisioned) |

