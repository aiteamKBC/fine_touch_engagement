# Parked: historical sales schema and Excel import (B037 / T024)

> **Restored on 2026-12-15 by [B039](../../../BRDs/B039-central-crm-database-and-historical-customer-and-sales-import.md) / [T027](../../../TDR/T027-central-crm-historical-import-and-synchronisation-architecture.md).** The live code is `backend/apps/sales_history/` and `backend/apps/crm/migrations/0005_historical_import_operations.py` (extended: customer register layout, parser/plan version 2, migration `sales_history.0002`). This folder keeps the **pre-B039 copy** for reference only; it is still outside the application and the migration graph. Do not edit or apply anything from here.

**Status: parked on 2026-12-14 by owner decision [B038](../../../BRDs/B038-e-commerce-platform-as-customer-and-sales-system-of-record.md).**
The e-commerce platform becomes the system of record for customers and for historical and new sales. The Engagement Center will not keep its own historical-sales master.

This folder keeps the complete, verified-offline B037 implementation for possible reuse, for example as a reference parser for the e-commerce team or for a one-off validation of their import. It is deliberately **outside the application**:

| What | Where it was | Why it is safe here |
|---|---|---|
| `sales_history/` (models, stdlib xlsx reader, parser, planner, import services, management command, migration `0001_initial`, 37 offline tests) | `backend/apps/sales_history/` | Not in `INSTALLED_APPS` and not a Python package path the test runner discovers (`backend/parked/` has no `__init__.py`), so neither `migrate` nor the tests can load it. |
| `crm_migration_0005_historical_import_operations.py` (contract 2.1.0 operations `crm.resolve_historical_customer`, `crm.record_historical_purchase`) | `backend/apps/crm/migrations/` | Outside the `crm` migrations package, so it is not in the migration graph. The CRM contract stays at **2.0.0**. |
| `crm_services_historical_wrappers.py.txt` (the two Python wrappers of those operations) | end of `backend/apps/crm/services.py` | Kept as text so nothing can import a wrapper for a database function that does not exist. |

**Never applied.** Neither migration was ever applied to the Fine Touch database: `showmigrations` listed both as unapplied on 2026-12-14 before parking. No historical data was imported, and the source workbooks remain only in the git-ignored `.local/historical-data/`.

`apps.core.tests.test_migration_graph` fails if `sales_history` or the parked CRM migration re-enters the application or the migration graph.

## Reviving it (owner approval required)
1. Revise B038 and reopen B037/T024.
2. Move `sales_history/` back to `backend/apps/`, the CRM migration back to `backend/apps/crm/migrations/` (re-numbered after the latest CRM migration if others were added), and the wrappers back into `apps/crm/services.py`.
3. Re-add `"apps.sales_history"` to `INSTALLED_APPS`, set `crm.vocabulary.CONTRACT_VERSION` to `2.1.0`, and update the CRM contract test.
4. Follow the runbook in [Engineering/schema/sales-history.md](../../../Engineering/schema/sales-history.md) §8, which requires an isolated test database first.
