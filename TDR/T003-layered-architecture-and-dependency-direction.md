# T003 — Layered architecture and dependency direction

| Field | Value |
|---|---|
| **ID** | T003 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Accepted** |
| **Approved by owner** | Yes — 2026-12-12 |

## 1. Technical context
The brief (§9) prescribes: Presentation → Actions/API client → API/server → Business/services → Repository/data access → Database.

## 2. Problem being addressed
Keep business rules out of views and components, and keep code testable.

## 3. Architectural constraints
Django ORM only (no Prisma). Avoid wrapping simple ORM calls in redundant repository layers.

## 4. Available alternatives
- Strict repository pattern for every model: a lot of boilerplate with Django ORM.
- Fat models/views: business logic spreads out.
- **Pragmatic services and selectors**.

## 5. Recommended solution
Backend, per module:
- `api/` — DRF views, serializers, permissions: parsing, input validation, authn/authz, response shaping.
- `services.py` — use cases and state transitions (write side), wrapped in `transaction.atomic` where needed.
- `selectors.py` — reusable read queries (the data-access layer). A dedicated `repositories.py` only where a query is complex or reused.
- `models.py` — ORM models and DB constraints.
- `integrations/` — provider adapters behind interfaces (ports).
Frontend: `pages/` + `components/` (presentation) → `features/*/api.ts` + TanStack Query hooks + Zod schemas (actions/API client) → `lib/http.ts` (typed fetch with CSRF).
Services never receive `request` or return `Response` objects.

## 6. Reasoning and trade-offs
Matches the brief and Django idioms. Repository wrappers are used only where they add value.

## 7. Approved technical decision
**Accepted 2026-12-12.** Layered architecture as recommended: services/selectors, repositories only where justified, Django ORM (no Prisma), React SPA (no Next.js), DRF serializers for server-side validation, Zod for frontend validation.

## 8. Security implications
Authorization is enforced in the API layer (permission classes), with object-level checks in services.

## 9. Performance implications
Selectors centralise `select_related`/`prefetch_related` choices.

## 10. Maintainability and scalability implications
Each layer is testable on its own.

## 11. Related BRDs
[B001](../BRDs/B001-product-vision-and-long-term-capability-catalogue.md)

## 12. Related TDRs
[T002](./T002-modular-monolith-architecture.md), [T007](./T007-validation-strategy.md), [T008](./T008-api-design-conventions.md)

## 13. Impacted components
backend/apps/*, frontend/src/*

## 14. Risks and limitations
Developers bypassing services. Mitigation: code review.

## 15. Implementation and verification considerations
**Stage B (2026-12-12):** Foundation follows the layers: `core/services.py` (use case), `core/api/views.py` (HTTP only), `accounts/managers.py` (data access), frontend `features/*/api.ts` + `lib/http.ts`. Ongoing principle.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Owner approval (Batch 1). Approved as recommended. | Accepted |
| 2026-12-12 | Foundation implementation recorded | Accepted |
| 2026-12-13 | Scoped exception (owner decision B035, recorded in T022): the e-commerce backend may connect to PostgreSQL, but only to execute the approved operations in schema `crm`. All other integrations still use APIs or events. | Accepted |

