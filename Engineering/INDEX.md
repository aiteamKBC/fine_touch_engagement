# Engineering Documentation Index

The technical source of reference. Must stay consistent with the code, migrations, BRDs and TDRs.

Last updated: 2026-12-12 (Phase 1 Stage B complete; cloud-first transition, B034; database and architecture review checkpoint).

| Document | Purpose | Status |
|---|---|---|
| [ARCHITECTURE.md](./ARCHITECTURE.md) | Cloud infrastructure, application, layers, DB connectivity, auth lifecycle, integration boundaries, transactional pattern, future telephony/AI (8 diagrams) | Foundation implemented; cloud services partly provisioned; future modules proposed |
| [database.md](./database.md) | Database master reference: Neon architecture, conventions, transactions, concurrency, idempotency, retention, migration governance, least privilege | Conventions recommended for Batch 2 approval |
| [schema/](./schema/INDEX.md) | Entity inventory, master ERD, per-domain entity specifications, transactional workflows | Foundation 🟢 implemented on Neon; domain entities 🟡 proposed / 🔴 blocked |
| [DATABASE_SCHEMA.md](./DATABASE_SCHEMA.md) | Pointer to database.md and schema/ (kept for link stability) | Pointer only |
| [API_CONTRACTS.md](./API_CONTRACTS.md) | API conventions and endpoint contracts | Health endpoints implemented; Phase 2 proposed |
| [SECURITY.md](./SECURITY.md) | Implemented controls, proposals, role matrix, data protection | Foundation controls implemented |
| [DEPENDENCIES.md](./DEPENDENCIES.md) | Installed versions and compatibility evidence (T001) | Implemented and verified |
| [BRAND.md](./BRAND.md) | Kent Fine Touch brand identity: logo, palette, typography, UI conventions, contrast evidence | Implemented 2026-12-12 |
| [ENVIRONMENTS.md](./ENVIRONMENTS.md) | Environments, variables, collaboration model, migration procedure, testing, workstation setup (B034, T016, T015) | Current (replaces LOCAL_DEVELOPMENT.md) |

## Status vocabulary
- **Proposed**: documented and not approved.
- **Approved**: governing BRD/TDR approved, not yet built.
- **Implemented**: exists in code/migrations and is verified by tests.
