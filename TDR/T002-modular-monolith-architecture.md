# T002 — Modular monolith architecture

| Field | Value |
|---|---|
| **ID** | T002 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Accepted** |
| **Approved by owner** | Yes — 2026-12-12 |

## 1. Technical context
Small team and user base (B003). The product will grow over several phases (B001).

## 2. Problem being addressed
Need clear separation between domains without the operational cost of microservices.

## 3. Architectural constraints
Single deployable backend; one PostgreSQL database; must allow future extraction of modules.

## 4. Available alternatives
- Microservices: too much operational overhead for 4 users.
- Unstructured Django monolith: cheap at first, but becomes coupled.
- **Modular monolith** with explicit module boundaries.

## 5. Recommended solution
A single Django project made of domain modules (Django apps) under `backend/apps/`:
`core` (shared kernel: base models, errors, health), `accounts` (identity, users, roles), `audit`. These three are the only ones planned for the foundation and Phase 2.
Future modules, **proposed only**: `telephony`, `calls`, `recordings`, `customers`, `ai_insights`, `messaging`, `notifications`, `reporting`.
Rules: a module exposes services (in `services.py`) and selectors (in `selectors.py`) as its public API. Other modules never import another module's models to write to them, and never import its views. Cross-module events go through explicit service calls or Django signals that are documented in ARCHITECTURE.md.

## 6. Reasoning and trade-offs
Simplest to run while keeping boundaries that can be enforced (e.g. `import-linter`, proposed later).

## 7. Approved technical decision
**Accepted 2026-12-12.** Modular monolith with clear module boundaries and provider-independent integration interfaces, as recommended. Avoid unnecessary abstraction.

## 8. Security implications
One authorization layer, enforced consistently.

## 9. Performance implications
In-process calls; no network hops.

## 10. Maintainability and scalability implications
Boundaries are documented; modules can be extracted later.

## 11. Related BRDs
[B001](../BRDs/B001-product-vision-and-long-term-capability-catalogue.md), [B003](../BRDs/B003-initial-scale-three-agents-and-one-super-admin-with-future-s.md), [B008](../BRDs/B008-delivery-phasing-and-phase-2-mvp-scope.md)

## 12. Related TDRs
[T003](./T003-layered-architecture-and-dependency-direction.md), [T016](./T016-deployment-environments-and-local-development.md)

## 13. Impacted components
backend/apps/*

## 14. Risks and limitations
Boundary erosion if not reviewed. Mitigation: AGENTS.md rules and code review.

## 15. Implementation and verification considerations
**Stage B (2026-12-12):** Foundation follows the modular monolith: `apps/core`, `apps/accounts`; module boundaries documented in ARCHITECTURE.md. Ongoing principle.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Owner approval (Batch 1). Approved as recommended. | Accepted |
| 2026-12-12 | Foundation implementation recorded | Accepted |

