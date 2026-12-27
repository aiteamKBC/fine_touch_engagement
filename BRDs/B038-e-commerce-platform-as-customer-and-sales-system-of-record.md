# B038 — E-commerce platform as the customer and sales system of record

| Field | Value |
|---|---|
| **ID** | B038 |
| **Created** | 2026-12-14 |
| **Last updated** | 2026-12-14 |
| **Status** | **Approved** |
| **Priority** | P1 |
| **Approval basis** | Owner prompt "Fine Touch Engagement Center — Pre-Telecom Integration Implementation", §3 and §4 (2026-12-14): agreement between the owner and the e-commerce team. |
| **Supersedes** | [B037](./B037-historical-customer-and-sales-records-migration.md) (historical sales in the Engagement Center). Revises [B035](./B035-shared-customer-master-crm-for-engagement-center-and-e-commerce.md) and [B027](./B027-customer-master-data-and-crm-order-system-integration.md) (see §12). |

## 1. Business context
B035 placed a shared customer master inside the Engagement Center database for the website to use. B037 then planned to import the historical Excel sales into the Engagement Center. The owner and the e-commerce team have since agreed on the opposite direction.

## 2. Problem statement
Two systems must not both claim to be the master of customer and sales data.

## 3. Business objective
Give one owner per kind of data, so the Engagement Center can integrate with the e-commerce platform without competing records.

## 4. Decision
**The e-commerce platform is authoritative for:** customer identities and profiles, historical customers and sales, new orders, products and inventory, invoices, payments, and shipping and delivery.

**The Engagement Center is authoritative for:** employees and permissions, calls and call events, agent presence, call dispositions, sales opportunities and lead interactions, agent notes and follow-ups, recordings, transcripts, AI analysis, quality assurance and operational performance.

## 5. Consequences
- The historical-sales import (B037/T024) is **superseded and parked**, not deleted. Its code, unapplied migrations and analysis are in `backend/parked/historical_sales/`, outside the application and the migration graph. Nothing was ever applied or imported.
- The existing `crm` schema and its data are **kept**. No table is deleted and no applied migration is changed. The schema is no longer offered to the website, and the proposed e-commerce database role is on hold.
- The Engagement Center reaches customer data only through a **customer-directory boundary** (T025). The interim adapter is the existing local CRM. The e-commerce adapter will be built when the e-commerce team delivers its integration contract and connection details, which are **not** part of this decision.
- The local CRM must not grow into an independent customer master: no new customer-profile features are built there.
- Leads and opportunities stay Engagement Center records. They keep a reference to the customer in the directory, plus the contact snapshot the agent needs for follow-up.

## 6. Out of scope
The e-commerce integration itself, its contract, credentials and data synchronisation.

## 7. Owner-approved decision
Approved 2026-12-14 as stated in §4–§5.

## 8. Acceptance criteria
- [x] Historical-sales migrations cannot be applied by a routine `migrate` (verified: not in the migration graph; regression test `apps.core.tests.test_migration_graph`).
- [x] The parked implementation is preserved for possible reuse.
- [x] Call outcomes and lead capture depend on the customer-directory boundary, not on CRM internals.
- [ ] E-commerce adapter built and verified (blocked: contract and connection details not yet provided).

## 9. Dependencies and related BRDs
- **Depends on:** the e-commerce integration contract (external).
- **Related:** B027, B035, B036, B037, B029, B031.

## 10. Related technical decisions
[T025](../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md) (customer-directory boundary), T022/T023 (CRM, kept as the interim adapter), T024 (superseded).

## 11. Risks
Until the e-commerce adapter exists, caller identification and lead registration use the interim local directory. When that directory is unavailable, leads are kept with registration **pending** and are never lost (T025 §7.6).

## 12. Impact on existing requirements
- **B037:** Superseded.
- **B035:** The shared master moves to the e-commerce platform; the local schema remains as the interim directory.
- **B036:** The guest-checkout resolution rule now belongs to the e-commerce platform. Lead capture from calls is unchanged for agents.
- **B027:** The customer-master decision is now B038.
- **AGENTS.md §7:** updated.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-14 | Created and approved | Owner prompt "Pre-Telecom Integration Implementation" §3–§4. |
| 2026-12-15 | **Partially superseded by [B039](./B039-central-crm-database-and-historical-customer-and-sales-import.md)** for historical customers and sales only | Owner prompt "Phase 1: Historical Data Import and Central CRM Database Foundation" (2026-12-15): the Engagement Center database is the central CRM and imports the historical Excel records itself. Previous decision kept: historical records belonged to the e-commerce platform. Live e-commerce customers and orders stay governed by this BRD. |
| 2026-12-15 | Direction noted, no change yet | Owner prompt "Phase 1 — Final Closeout": the central CRM will consolidate e-commerce and catalogue data with selective two-way synchronisation (notably customer creation and updates); ownership of live customers and orders is to be decided in Phase 2 ([B039](./B039-central-crm-database-and-historical-customer-and-sales-import.md) §4a). Until then this BRD stands for live data. |
| 2026-12-27 | Revised by **B041** for direct sales: the Engagement Center is the system of record for the sales it creates (quotations, reservations, orders, collections, refunds, service cases); website orders, payments and stock stay website-owned | Owner prompt "Complete Business Capability Implementation" |

## 14. Implementation and verification status
**Implemented 2026-12-14:**
- B037 parked; graph verified with `showmigrations`, `migrate --plan` (no operations) and an offline regression test.
- Customer-directory boundary built (T025).
- The e-commerce adapter is not built (external dependency).
- Calls and opportunities store a directory reference (`customer_reference`, today `crm:<uuid>`) and a registration state (`registered`, `pending`, `not_registered_test`). Migrations `calls.0004` and `leads.0002` added these columns and back-filled them from the existing foreign keys; they were applied to the Fine Touch Neon database on 2026-12-14 after a read-only target and plan check (row counts unchanged; `crm` schema unchanged).
- Test calls never register anyone in a customer directory; an unavailable directory leaves a saved lead `pending`, never lost.
- Database-backed tests: BLOCKED (no isolated test database).
