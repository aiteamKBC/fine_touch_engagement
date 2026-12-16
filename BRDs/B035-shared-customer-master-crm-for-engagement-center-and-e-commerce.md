# B035 — Shared customer master (CRM) for the Engagement Center and the e-commerce website

| Field | Value |
|---|---|
| **ID** | B035 |
| **Created** | 2026-12-13 |
| **Last updated** | 2026-12-14 |
| **Status** | **Approved**, **revised by [B038](./B038-e-commerce-platform-as-customer-and-sales-system-of-record.md)** (2026-12-14): the e-commerce platform is the customer master; the `crm` schema is kept as the interim local directory behind the customer-directory boundary (T025) and is no longer offered to the website; the e-commerce role is on hold |
| **Priority** | P1 |
| **Approval basis** | Owner decision in the prompt "Phase 4A — Shared CRM Database Foundation", §1 "Owner's Architectural Decision", 2026-12-13 |

## 1. Business context
Fine Touch runs two applications: the Engagement Center (employees, calls, future CRM, WhatsApp, recordings and AI) and a separate customer-facing e-commerce website that has not yet taken real orders. Historical customer and sales records exist only on paper. Customers buy through the website, through employee-assisted orders, through product links and, later, through WhatsApp.

## 2. Problem statement
If each application keeps its own customer list, the same person exists twice with diverging names, phones and addresses. Employees then cannot see a single customer view, and sales cannot be attributed reliably.

## 3. Business objective
One authoritative customer identity, shared by both applications, that every channel references: website purchases, employee-assisted interactions, digitised paper records and future WhatsApp conversations.

## 4. Open question requiring a decision
Where does the customer master live, who owns it, and how does the website use it? (The system-of-record part of B027.)

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Shared `crm` schema in the Engagement Center database, owned by the Engagement Center; the website connects with a dedicated least-privilege role | One master; no synchronisation; database-enforced rules for both applications | Cross-application database coupling; needs a stable, versioned contract and careful privileges |
| B. Each application keeps customers; synchronise | Applications stay independent | Two masters, reconciliation and conflicts (the failure B027 warns against) |
| C. CRM HTTP API owned by the Engagement Center | Strong decoupling | The Engagement Center server is not deployed yet (B016/B017); more infrastructure now |

## 6. Agent recommendation
Option A, with every read and write going through controlled SQL operations (no direct table privileges for the website), so validation, duplicate prevention and audit cannot be bypassed. Keep an HTTP API as a later option behind the same contract.

## 7. Reasoning
A single master removes reconciliation. Database-side operations give both applications identical rules without waiting for server deployment.

## 8. Final owner-approved decision
Approved by the owner on 2026-12-13 ("Phase 4A — Shared CRM Database Foundation", §1):
- Fine Touch maintains **one authoritative customer master** shared by the Engagement Center and the e-commerce website.
- It lives in a dedicated PostgreSQL schema **`crm`** inside the existing Fine Touch Engagement Center Neon database. No other Neon project, database or branch is created.
- The **Engagement Center owns** the CRM schema, its migrations and the integration contract. The e-commerce team adapts its application to it.
- Both applications will read and write authorised customer information through **secure database connectivity**.
- The website receives a **dedicated least-privilege database role** and connection string, never the database-owner credentials.
- Website customer authentication and Engagement Center employee authentication stay **independent**.

Constraints from the same instruction: the e-commerce order, product, payment and inventory contracts are unknown and must not be invented; no customers (real or test) are created; no paper records are imported; the external login role and its credentials are created only after separate owner approval of the security configuration.

Rules that follow from the decision (B035 §8 rules, referenced by the integration contract):
1. ~~A phone number or e-mail address does **not** identify exactly one person; shared numbers are allowed.~~ **Revised 2026-12-13 by [B036](./B036-guest-checkout-identity-customer-lifecycle-and-lead-capture.md):** each normalised phone number belongs to one customer (guest checkout resolves or creates by phone). E-mail addresses may still be shared.
2. Customers are **never merged automatically** on unverified contact data.
3. A matching phone number never reveals an existing customer's information to an unauthenticated website visitor.
4. Orders keep their own historical contact and delivery snapshots in the order system; the CRM holds the current profile.

## 9. Acceptance criteria
- [x] Schema `crm` with the customer master, contact points, addresses, external references, idempotency records and audit history (migrations `crm.0001`, `crm.0002`, applied 2026-12-13).
- [x] Database-enforced identity, normalisation, duplicate prevention, idempotency, concurrency and audit rules.
- [x] Integration package for the e-commerce developers ([Engineering/integration/shared-crm/](../Engineering/integration/shared-crm/README.md)).
- [x] Proposed least-privilege role and permission SQL (not applied).
- [ ] Owner approval of the proposed e-commerce role; role created; live login verification.
- [ ] Database-backed tests executed on an isolated test database (BLOCKED: none exists, owner decision 2026-12-12).
- [ ] Historical import design approved (staging tables, review workflow) and sales-data ownership agreed.

## 10. Dependencies and related BRDs
- **Depends on:** B034 (existing Neon database), B007 (independence from LMS V2/KBC).
- **Related:** [B027](./B027-customer-master-data-and-crm-order-system-integration.md) (customer-master question answered here; order-system integration stays open), [B029](./B029-automated-follow-ups-and-workflow-engine-n8n.md) (notes and follow-ups), [B028](./B028-whatsapp-channel-scope-and-provider.md), [B025](./B025-data-retention-and-deletion-periods.md) and [B016](./B016-hosting-location-data-residency-and-regulatory-compliance.md) (real customer data, retention, erasure), [B015](./B015-audit-log-scope-retention-and-access.md), [B031](./B031-reporting-kpis-and-export-requirements.md).

## 11. Related technical decisions
[T022](../TDR/T022-shared-crm-schema-and-database-integration-contract.md) (shared CRM schema and database integration contract), [T023](../TDR/T023-guest-checkout-resolution-customer-lifecycle-and-call-outcomes.md) (guest checkout, lifecycle, call outcomes), T002, T003, T006, T014, T020.

## 12. Impact on existing requirements
- B027: its system-of-record question for **customers** is answered; order, product, payment and inventory integration remain open.
- database.md §4 "no database access outside Django" gains one scoped, owner-approved exception (T022).
- Real customer data still waits for B016/B025: until then only synthetic data may exist, and none was created.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-13 | Created and approved | Owner prompt "Phase 4A — Shared CRM Database Foundation" §1. Replaces the stopped standalone Phase 4A customer-module design (never implemented). |
| 2026-12-13 | Database foundation implemented | Migrations `crm.0001_initial`, `crm.0002_integrity_and_operations` applied to the Fine Touch Neon database; no customer records created. |
| 2026-12-13 | Rule 1 revised (previous: shared phone numbers allowed) | Owner decision [B036](./B036-guest-checkout-identity-customer-lifecycle-and-lead-capture.md): the website uses guest checkout, so a normalised phone number belongs to one customer. Rules 2–4 unchanged. The website no longer needs accounts or the broad operation set. |
| 2026-12-14 | Revised by B038: customer master moved to the e-commerce platform | Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §3–§4. No table deleted, no applied migration changed. |

## 14. Implementation and verification status
Database foundation implemented 2026-12-13 (see T022 §15). Offline regression tests pass; database-backed tests BLOCKED (no isolated test database). The e-commerce role is Proposed, not created; isolation has not been verified with a live external login.
