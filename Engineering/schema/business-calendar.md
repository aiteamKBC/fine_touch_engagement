# Schema — Business calendar (working hours and holidays)

Scope: weekly working hours, dated overrides (e.g. Ramadan) and public holidays, used for after-hours routing (B020), callback deadlines (B023) and reporting (B031).

Governing: [B033](../../BRDs/B033-business-working-hours-and-holiday-calendar.md) (Open), [B010](../../BRDs/B010-business-time-zone-working-hours-and-holiday-calendar.md) (Approved: UTC storage, Africa/Cairo display), [T006](../../TDR/T006-database-architecture-postgresql.md), [T002](../../TDR/T002-modular-monolith-architecture.md). Conventions: [database.md](../database.md).

Last updated: 2026-12-12

Status legend: 🟢 Implemented · 🔵 Approved requirement · 🟡 Proposed · 🔴 Blocked

> **Design proposal.** No table in this document exists or may be created until approved (Batch 2 / later batches).

## ERD

```mermaid
erDiagram
  USER ||--o{ WORKING_HOURS : "updated_by [IMPL USER / PROP]"
  USER ||--o{ HOLIDAY : "updated_by [PROP]"
  USER {
    uuid id PK "accounts_user [IMPL]"
  }
  WORKING_HOURS {
    uuid id PK "[PROP B033]"
    smallint weekday "0=Mon..6=Sun"
    time opens_at "Africa/Cairo local"
    time closes_at
    date valid_from "NULL = regular week"
    date valid_to
    string label_en
    string label_ar
    uuid updated_by_id FK
  }
  HOLIDAY {
    uuid id PK "[PROP B033]"
    date holiday_date UK
    string label_ar
    string label_en
    bool is_closed "default true"
    uuid updated_by_id FK
  }
```

Design principle (B010/B033): hours are **local wall-clock times in Africa/Cairo** (`time` + weekday, `date`), never UTC instants. A service in `core` converts them to UTC instants for a given date, so DST changes are handled automatically.

### 1. WorkingHours — `core_workinghours` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `core` (shared kernel, business calendar) |
| Business purpose | Weekly opening periods. Optional dated overrides (Ramadan hours) when `valid_from`/`valid_to` are set. |
| BRDs / TDRs | B033 (Open), B010 (Approved), B020, B023; T006 |
| Data ownership & authorization | Written only by `core.services` (Super Admin action in the Admin Dashboard, B033 option A). Read by any module through `core.selectors.is_open_at(instant)` / `next_open_instant(instant)`. Agents read-only. |
| Lifecycle / state transitions | Created → edited → deleted (configuration data; history kept in the audit trail, B015). No status column. |
| Sensitive information | None (business configuration). |
| Retention / deletion | Rows may be deleted when superseded; changes are audited (B015). Not personal data. |
| Transaction boundaries | One atomic transaction per "save weekly schedule" action: replace that week template's rows and write one audit event. |
| Concurrency concerns | Low (single Super Admin). Overlap rules are checked in the service inside the transaction. The `EXCLUDE` overlap constraint is not used (it needs `btree_gist`, i.e. an extension TDR). |
| Outstanding decisions / blockers | B033: actual hours, Ramadan rules, who maintains them. Whether several periods per day (split shifts) are needed. |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| weekday | smallint | no | — | | CHECK 0–6 (0 = Monday, ISO) |
| opens_at | time | no | — | | Africa/Cairo local time |
| closes_at | time | no | — | | CHECK `closes_at > opens_at` (no overnight periods; split into two rows if ever needed) |
| valid_from | date | yes | NULL | | NULL = regular weekly template; set = dated override (e.g. Ramadan) |
| valid_to | date | yes | NULL | | CHECK both NULL or `valid_to >= valid_from` |
| label_ar | varchar(100) | no | `''` | | e.g. "رمضان" for overrides |
| label_en | varchar(100) | no | `''` | | |
| created_at | timestamptz | no | now | | |
| updated_at | timestamptz | no | auto | | |
| updated_by_id | uuid | yes | NULL | FK | → `accounts_user` (NULL only for seeded data) |

**Constraints**
- PK `id`.
- FK `updated_by_id → accounts_user.id` ON DELETE PROTECT.
- CHECK `core_workinghours_weekday_valid` (`weekday BETWEEN 0 AND 6`).
- CHECK `core_workinghours_period_order` (`closes_at > opens_at`).
- CHECK `core_workinghours_validity_pair` (`(valid_from IS NULL) = (valid_to IS NULL) AND (valid_to IS NULL OR valid_to >= valid_from)`).
- UNIQUE `core_workinghours_unique_period` (`weekday, opens_at, valid_from`), `nulls_distinct=False`, so the regular template cannot be duplicated.

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| (unique above) | weekday, opens_at, valid_from | "Periods for weekday X" lookup by the routing and SLA calculator |
| `wh_override_idx` | valid_from, valid_to (partial `WHERE valid_from IS NOT NULL`) | Finding the override active on a date |

**Relationships and cardinality**
- USER 1 — 0..N WorkingHours (`updated_by`).

### 2. Holiday — `core_holiday` · 🟡 Proposed
| Attribute | Value |
|---|---|
| Owning module | `core` |
| Business purpose | Dates on which the centre is closed (lunar holidays change yearly, B033). |
| BRDs / TDRs | B033 (Open), B010, B020, B023; T006 |
| Data ownership & authorization | Written by `core.services` (Super Admin). Read via `core.selectors`. |
| Lifecycle / state transitions | Created → edited → deleted (audited). |
| Sensitive information | None. |
| Retention / deletion | Past holidays are kept for reporting accuracy (SLA recalculation). Not personal data. |
| Transaction boundaries | One row plus its audit event per transaction. |
| Concurrency concerns | UNIQUE on date prevents duplicates from double submissions. |
| Outstanding decisions / blockers | B033: holiday list, whether partial-day closures exist (would add `opens_at`/`closes_at` overrides). |

| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | |
| holiday_date | date | no | — | UK | Africa/Cairo calendar date |
| label_ar | varchar(100) | no | — | | |
| label_en | varchar(100) | no | — | | |
| is_closed | boolean | no | true | | proposed: false would mean "special hours" (open question) |
| created_at | timestamptz | no | now | | |
| updated_at | timestamptz | no | auto | | |
| updated_by_id | uuid | yes | NULL | FK | → `accounts_user` |

**Constraints**
- PK `id`.
- UNIQUE `core_holiday_date_unique` (`holiday_date`).
- FK `updated_by_id` ON DELETE PROTECT.

**Indexes and access patterns**
| Index | Columns | Serves |
|---|---|---|
| (unique) | holiday_date | "Is date D a holiday?" (routing, SLA), and the yearly list in the admin screen |

**Relationships and cardinality**
- USER 1 — 0..N Holiday (`updated_by`).

## Open questions
- **B033:** working days and hours, Ramadan hours, holiday list, partial-day closures, the maintainer (Super Admin is proposed).
- **B020:** after-hours behaviour (voicemail / missed-call capture) that consumes this calendar.
- **B023:** whether the callback SLA counts business hours only (this calendar) or wall-clock time.
- **T006/T001:** overlap enforcement in the DB would need the `btree_gist` extension (not proposed; service-level check instead).
