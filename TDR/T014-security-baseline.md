# T014 — Security baseline

| Field | Value |
|---|---|
| **ID** | T014 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Accepted** |
| **Approved by owner** | Yes — 2026-12-12 (Final Owner Authorization: Execute Phase 2) |

## 1. Technical context
Personal data, remote access, call recordings.

## 2. Problem being addressed
Define minimum security controls from the foundation onward.

## 3. Architectural constraints
No secrets in the repo; no shared/default passwords; no production connections from dev.

## 4. Available alternatives
—

## 5. Recommended solution
Secrets only in environment variables (`.env` git-ignored; `.env.example` holds placeholders). `DEBUG=False` outside local. HSTS, `SECURE_*` settings, CSP (strict, self-only), `X-Frame-Options=DENY`, `Referrer-Policy`. Server-side authorization on every endpoint. Audit logging (Phase 2). Dependency scanning. Least-privilege DB role. TLS everywhere in production. Details in SECURITY.md.

#### Revision 2026-12-12 — cloud-first infrastructure ([B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md))
| Item | Detail |
|---|---|
| Previous decision | Baseline written for local development; DB TLS only “in production”. |
| New decision | Proposed additions: TLS to **every** cloud service in every environment (Neon `sslmode=require` + `channel_binding=require` minimum, `verify-full` with the system CA store on the Linux server; Redis `rediss://` with `ssl_cert_reqs=required`). Secrets only in the server's environment / secret store and in git-ignored `.env`; per-environment credentials; no credential reuse between development, test and production; error messages never echo connection strings. Endpoint pinning prevents connections to unrelated Neon projects. |
| Date | 2026-12-12 |
| Reason | Owner message of 2026-12-12, “Cloud-First Infrastructure, Neon Integration, Database Engineering & Architecture Review”: cloud-first replaces local-first; developer machines are for editing, documentation, Git and review only. |
| Affected components | `backend/config/env.py`, Engineering/SECURITY.md. |
| Related BRDs / TDRs | [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md), B014, B016; T006, T016. |
| Migration / implementation implications | `verify-full` fails on the Windows workstation (CA store not used by libpq) and is required on the server. Secret store choice depends on the server (Batch 2 decision 9/14). |
| Approval status | Proposed (TDR still awaiting owner approval). |

## 6. Reasoning and trade-offs
Baseline OWASP ASVS L2-aligned controls.

## 7. Approved technical decision
**Accepted 2026-12-12** (source: Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”). Approve the baseline including the cloud additions (TLS to every service, per-environment secrets, endpoint pinning). Least-privilege database roles are a **production go-live requirement** (owner decision), not a Phase 2 blocker.

## 8. Security implications
See SECURITY.md.

## 9. Performance implications
Negligible.

## 10. Maintainability and scalability implications
Checklist reviewed every phase.

## 11. Related BRDs
[B004](../BRDs/B004-office-based-and-remote-working.md), [B013](../BRDs/B013-session-and-login-policy.md), [B014](../BRDs/B014-remote-access-restrictions.md), [B015](../BRDs/B015-audit-log-scope-retention-and-access.md), [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md)

## 12. Related TDRs
[T004](./T004-authentication-session-cookies-email-login-argon2.md), [T005](./T005-authorization-and-roles.md), [T018](./T018-same-origin-frontend-backend-topology.md)

## 13. Impacted components
settings, reverse proxy, all modules.

## 14. Risks and limitations
Misconfiguration in production. Mitigation: `manage.py check --deploy` in CI.

## 15. Implementation and verification considerations
`check --deploy` and security tests.

**Partially implemented 2026-12-12:** CSRF on all state-changing endpoints including anonymous sign-in steps, generic authentication errors, lockout and throttling, MFA secrets encrypted at rest (Fernet), single-use hashed links in URL fragments, `no-store` on auth responses, request IDs. Server-side items (HSTS, CSP, `check --deploy`, reverse proxy) wait for deployment.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Cloud-first additions proposed: TLS to all cloud services, per-environment secrets, endpoint pinning (B034). | Proposed |
| 2026-12-12 | Approved by owner; accepted (partially implemented) | Accepted (partially implemented) |

