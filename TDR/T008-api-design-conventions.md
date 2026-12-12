# T008 — API design conventions

| Field | Value |
|---|---|
| **ID** | T008 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Implemented** |
| **Approved by owner** | Yes — 2026-12-12 (Final Owner Authorization: Execute Phase 2) |

## 1. Technical context
SPA ↔ DRF JSON API.

## 2. Problem being addressed
Consistent, versioned, documented contracts.

## 3. Architectural constraints
REST over JSON. No GraphQL unless approved.

## 4. Available alternatives
- URL versioning `/api/v1/` vs header versioning.
- OpenAPI via `drf-spectacular` (**new dependency; approval needed**) vs hand-written docs only.

## 5. Recommended solution
`/api/v1/` prefix; plural resource nouns; snake_case JSON; ISO-8601 UTC timestamps; cursor pagination for large lists; error envelope `{"error": {"code", "message", "fields"}}`; default permission `IsAuthenticated` + deny-by-default; OpenAPI schema from drf-spectacular (Super Admin access only outside development). Contracts are recorded in API_CONTRACTS.md.

## 6. Reasoning and trade-offs
Predictable for the frontend and future integrations.

## 7. Approved technical decision
**Accepted 2026-12-12** (source: Owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”). Option A: `/api/v1`, snake_case, ISO-8601 UTC timestamps, cursor pagination, error envelope `{"error": {code, message, fields}}`, deny-by-default. `drf-spectacular` (already approved, deferred) is **not yet installed**; contracts are documented in Engineering/API_CONTRACTS.md.

## 8. Security implications
Default-deny permissions. No internal error details in responses.

## 9. Performance implications
Cursor pagination scales.

## 10. Maintainability and scalability implications
Generated schema reduces drift.

## 11. Related BRDs
[B031](../BRDs/B031-reporting-kpis-and-export-requirements.md)

## 12. Related TDRs
[T003](./T003-layered-architecture-and-dependency-direction.md), [T005](./T005-authorization-and-roles.md), [T007](./T007-validation-strategy.md)

## 13. Impacted components
All API modules.

## 14. Risks and limitations
None significant.

## 15. Implementation and verification considerations
Schema generation in CI; contract tests.

**Implemented 2026-12-12 (Phase 2).** Envelope in apps/core/api/exceptions.py (errors are `no-store`); cursor pagination on users and audit lists.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Approved by owner; implemented | Implemented |

