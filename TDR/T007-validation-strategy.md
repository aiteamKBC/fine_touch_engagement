# T007 — Validation strategy

| Field | Value |
|---|---|
| **ID** | T007 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Accepted** |
| **Approved by owner** | Yes — 2026-12-12 |

## 1. Technical context
Zod on the frontend; the backend must validate independently (brief §10).

## 2. Problem being addressed
Avoid trusting the client while keeping validation consistent.

## 3. Architectural constraints
Backend is authoritative.

## 4. Available alternatives
- Share a schema via OpenAPI → Zod generation.
- **Hand-written Zod plus DRF serializers, with service-level domain validation**.

## 5. Recommended solution
Three tiers: (1) Zod + React Hook Form for UX feedback; (2) DRF serializers for shape/type/format; (3) services for business invariants, plus DB constraints as the final guard. Error responses use one envelope (T008) that maps field errors onto forms. Generating Zod from OpenAPI can be considered later.

## 6. Reasoning and trade-offs
Defence in depth. The frontend never decides what is valid.

## 7. Approved technical decision
**Accepted 2026-12-12.** Server-side validation with DRF serializers (+ services and DB constraints) is authoritative. Zod (with React Hook Form when forms are introduced) handles frontend validation. The error-envelope format belongs to T008 and is not yet approved.

## 8. Security implications
Prevents bypass via direct API calls.

## 9. Performance implications
Negligible.

## 10. Maintainability and scalability implications
Error envelope keeps the mapping simple.

## 11. Related BRDs
[B001](../BRDs/B001-product-vision-and-long-term-capability-catalogue.md)

## 12. Related TDRs
[T003](./T003-layered-architecture-and-dependency-direction.md), [T008](./T008-api-design-conventions.md)

## 13. Impacted components
Serializers, services, frontend forms.

## 14. Risks and limitations
Rules drift between Zod and backend. Mitigation: contract tests.

## 15. Implementation and verification considerations
**Stage B (2026-12-12):** Zod validates API responses on the frontend (`healthSchema`); DRF + DB constraints validate on the backend. Form validation (RHF + resolvers) arrives with the first form.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Owner approval (Batch 1). Approved via the owner's architecture approval (DRF + Zod validation). | Accepted |
| 2026-12-12 | Foundation implementation recorded | Accepted |

