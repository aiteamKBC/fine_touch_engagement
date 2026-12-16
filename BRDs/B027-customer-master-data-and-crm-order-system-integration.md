# B027 — Customer master data and CRM/order-system integration

| Field | Value |
|---|---|
| **ID** | B027 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-14 |
| **Status** | **Open** — customer and sales ownership decided in [B038](./B038-e-commerce-platform-as-customer-and-sales-system-of-record.md) (2026-12-14): the e-commerce platform is authoritative; order, product, payment and inventory integration remain open |
| **Priority** | P3 |
| **Approval basis** | Not approved |

## 1. Business context
The vision includes customer profiles, interaction history, and CRM/order integration. Fine Touch's existing systems (ERP, accounting, CRM, e-commerce) are not documented yet.

## 2. Problem statement
The system of record for customers and orders is unknown.

## 3. Business objective
Agents see a single, reliable customer view during calls.

## 4. Open question requiring a decision
Which systems hold customer and order data today? Should the Engagement Center be the customer master, or read from an existing system?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. An existing ERP/CRM is the master; the Engagement Center keeps a lightweight customer profile and links to it | No duplicate master data | Needs integration access |
| B. The Engagement Center becomes the customer master | Full control | Duplicates the ERP; reconciliation burden |
| C. No existing system: build basic customer profiles natively | Simple start | Future migration if an ERP is adopted |

## 6. Agent recommendation
Answer the discovery question first. If an ERP exists, choose A. Otherwise choose C, with an integration boundary prepared.

## 7. Reasoning
Duplicate customer masters are a common and costly failure.

## 8. Final owner-approved decision
**Customer master (decided 2026-12-13, recorded in B035):** one authoritative customer master in schema `crm` of the Engagement Center's Neon database, owned by the Engagement Center and shared with the e-commerce website through a least-privilege database role.

**Still pending owner input:** which systems own orders, products, prices, inventory, payments, invoices and shipping (expected: the e-commerce application; its contracts are unknown and must not be invented), and how historical sales records are owned.

## 9. Acceptance criteria
- [ ] System-of-record matrix documented.

## 10. Dependencies and related BRDs
- **Depends on:** None
- **Related:** [B029](./B029-automated-follow-ups-and-workflow-engine-n8n.md), [B031](./B031-reporting-kpis-and-export-requirements.md)

## 11. Related technical decisions
[T002](../TDR/T002-modular-monolith-architecture.md), [T022](../TDR/T022-shared-crm-schema-and-database-integration-contract.md)

## 12. Impact on existing requirements
Customer module design.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-13 | Customer-master part decided in B035 | Owner prompt "Phase 4A — Shared CRM Database Foundation". Status stays Open for order-system integration. |
| 2026-12-13 | Guest-checkout identity decided in B036 | The website uses guest checkout and resolves the CRM Customer ID by phone number (`crm.resolve_customer_by_phone`). Purchase and repeat-purchase lifecycle stages wait for the order-confirmation integration, which stays open here with the order, product, payment and inventory contracts. |
| 2026-12-14 | Customer and sales ownership decided by B038 | Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §3. |

## 14. Implementation and verification status
Customer master: database foundation implemented 2026-12-13 (B035, T022); guest-checkout resolution and lifecycle implemented 2026-12-13 (B036, T023). Order-system integration (including order confirmation for purchase stages): not started.
