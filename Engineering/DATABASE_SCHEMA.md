# Database schema — moved

As of 2026-12-12, the database specification lives in:

- **[database.md](./database.md)**: the master reference. It covers conventions, Neon architecture, transactions, concurrency, idempotency, retention, migration governance and least privilege.
- **[schema/INDEX.md](./schema/INDEX.md)**: the entity inventory, master ERD, ownership and traceability, with one document per domain.
- **[schema/transactional-workflows.md](./schema/transactional-workflows.md)**: transaction boundaries per workflow (T020).

This file is kept as a pointer so that existing links keep working. It intentionally contains **no schema content**, which avoids two conflicting specifications. The mapping from the former sections of this file to their new locations is in [database.md §31](./database.md#31-reconciliation-with-the-former-database_schemamd).
