# Customer management, business exports and usability improvements

| Field | Value |
|---|---|
| **Status** | 🟢 Implemented 2026-12-18 in the local working tree (not committed, not deployed). Migration `business.0005_customer_note` was **applied in production 2026-12-26** (status correction 2026-12-27: read-only check of `django_migrations`, applied 2026-12-26 09:14 UTC). |
| **Source** | Owner prompt "Proceed with the following explicitly approved remaining improvements" (2026-12-18): exports, complete customer management, remaining usability improvements. |
| **Governing documents** | B040 (with B036, B038), T028 (revision 2026-12-18), T025 (revision 2026-12-18), T020 (audit), T003 (layers). |
| **Not included (owner instruction)** | Customer ownership, customer merging, new roles, pricing management, automatic opportunity creation or assignment, new opportunity workflows. |

## 1. Exports (Excel and CSV)

**Endpoints** (business API, `GET`; parameters are the screen's own filters plus `export_format` = `xlsx` (default) or `csv` and `lang` = `ar` or `en`, default the user's language):

| Endpoint | Permissions | Excel sheets | CSV |
|---|---|---|---|
| `crm/reports/sales/export/` | view_reports **and** view_sales | Summary, By period, By status, By source, By payment method, Records | By period |
| `crm/sales/export/` | view_sales | Summary, Sales | Sales |
| `crm/payments/export/` | view_sales | Summary, Payments | Payments |
| `crm/customers/export/` | view_customers **and** view_reports; purchase columns only with view_sales | Summary, Customers | Customers |

**Exactness.** Each export calls the same selector, with the same filters, as the screen it comes from (`selectors.sales_report`/`totals`, `sales`, `payments`, `customers`), so no figure is recomputed differently. Every read of one export runs in **one repeatable-read, read-only transaction**, so the summary and the detail sheets come from the same database snapshot even while channel synchronisation is writing. The Summary sheet lists:
- the filters;
- the figures, with the dashboard definitions;
- a **reconciliation**, where each figure is recomputed from the exported rows and marked "Matches" or "Does not match: *expected*". The figures checked are orders, order value, confirmed sales and their value, outstanding receivables, register-only records, orders by period, payment records, the signed payment total, and the number of customers.

**Verified on 2026-12-18 against production data (read-only session; the audit write was stubbed out).** Every reconciliation line matched in all of these:
- all five scopes (All Sources, All Websites, Kent WNL, Kent Fine Touch, Historical), in both languages;
- a dated range;
- five sales filter combinations, including undated records and a search;
- four payment figures (all, gross collections, net, to verify);
- the customer list, with and without amounts (525 customers).

The workbooks were also opened in Microsoft Excel 16 (hidden, read-only):
- every sheet is an Excel table with a frozen header row;
- Arabic workbooks are right-to-left;
- amounts use `#,##0.00`;
- formula-like text is stored as text.

**Format** (`apps.core.spreadsheet`; standard library, no new dependency, like the historical reader `apps.sales_history.xlsx`):
- Excel tables have filter and sort buttons on the header row, with banded rows.
- Cells are typed: text, whole numbers, amounts (exact decimals), percentages, dates and date-times as real Excel dates in Cairo time, and yes/no.
- An empty amount stays empty and is never shown as 0.
- CSV is UTF-8 with a byte-order mark, comma-separated with CRLF line ends, amounts with two decimals and ISO dates.

**Spreadsheet formula injection.** No formula is ever written:
- In Excel, text that starts with `=`, `+`, `-`, `@`, a tab or a carriage return is stored as text with Excel's quote-prefix style. Excel shows it unchanged and never evaluates it (checked in Excel 16).
- In CSV, such text is prefixed with an apostrophe.
- Numbers, including negative amounts, are never prefixed.

**Limits and audit.**
- At most 50,000 rows per export. The count is checked on the first page; a larger request is refused with 400 `export_too_large` before any further reading.
- Every export is audited as `business.export`, with its type, format, language, applied filters and row count. A search text is recorded only as "a search was used"; the exported data is never recorded.
- Value labels (statuses, classes, sources, payment methods) are the screen translations, copied in `apps.business.export_labels`; a test keeps the copy identical to the frontend files.

**Decision taken for this release:** bulk customer export (names and phone numbers) is limited to report access (Super Admin). Agents can see customers on screen but cannot download the list. Owner confirmation is requested in the release notes.

## 2. Customer management

| Capability | Endpoint | Rules |
|---|---|---|
| Make a phone or e-mail primary | `POST crm/customers/{id}/contacts/{contact_id}/primary/` (manage_customers) | Active customer, active contact of that customer; existing CRM operation `set_primary_contact_point` (audited in `crm.customer_event`). |
| Remove a phone or e-mail | `POST crm/customers/{id}/contacts/{contact_id}/remove/` (manage_customers) | Existing CRM operation `remove_contact_point` (status `removed`; history kept).<br>The customer keeps **at least one active contact**: removing the last is refused with 400 `last_contact`, checked under the customer row lock taken by the operation, in one transaction.<br>Removing the primary makes the oldest remaining contact of the same kind primary.<br>Idempotent.<br>A number a website still holds may come back with a later website change (shown in the confirmation). |
| Archive / restore | `POST crm/customers/{id}/archive/` and `/restore/` (manage_customers **and** review_data: Super Admin) | Existing CRM operations with the version the screen showed (409 `version_conflict` if stale); a reason is required (400 `reason_required`) and audited (`business.customer_archived` / `business.customer_restored`).<br>Archived customers leave the default list (filter "Record status"), cannot be edited, followed up or have contacts changed.<br>Orders, payments, notes, calls and history are kept. |
| Internal notes | `GET/POST crm/customers/{id}/notes/`, `POST …/notes/{note_id}/withdraw/` | Read: view_customers. Add: manage_customers (up to 2,000 characters; `request_key` makes a repeated submission return the first note).<br>Notes are **append-only** (database trigger): text, customer, author and time never change, and rows are never deleted.<br>The author may withdraw their own note, and data reviewers may withdraw any; the reason is optional and audited.<br>Never sent to a website. The audit trail records the note id and length, never the text.<br>Until `business.0005` is applied every call answers 409 `notes_unavailable`, and the screen says notes are not available yet. |
| Record history | `GET crm/customers/{id}/history/` (view_customers) | From the append-only sources, newest first and paged:<br>- `crm.customer_event`, with **field names only, never values**;<br>- `crm.lifecycle_transition`, with the stage from and to, and the reason;<br>- staff decisions from the audit trail (archive or restore with its reason, notes added or withdrawn).<br>Employee names are shown; synchronisation and imports show as "the system". |

**Table `business_customer_note`** (`business.0005_customer_note`, applied in production 2026-12-26):

| Column | Type | Rule |
|---|---|---|
| `id` | uuid (v7) | primary key |
| `customer_id` | uuid → `crm.customer` | PROTECT |
| `body` | text | not blank, at most 2,000 characters (CHECK) |
| `author_id` | uuid → `accounts_user` | PROTECT |
| `request_key` | uuid null | unique per author (idempotency) |
| `created_at` | timestamptz | |
| `deleted_at`, `deleted_by_id`, `delete_reason` | withdrawal | all set together or none (CHECK) |

Trigger `business_customer_note_guard` refuses DELETE, changes to the text, customer, author, time or request key, and any change to a withdrawn note. Index on (customer, created_at DESC) for current notes.

## 3. Usability

- **Filters kept in the address.** The eight pages that lost their filters now keep them, and their page or cursor, in the address bar (`lib/urlState.useUrlState`):
  - Reports;
  - Dashboard date range;
  - Users;
  - Audit;
  - Call history (own and all);
  - Recordings;
  - Quality;
  - Performance.

  A reload, a shared link, a new tab or "back" shows the same list. Defaults are not written, the history entry is replaced (typing never fills the history), and edited links are sanitised.
- **Record drawer and the browser.** See [record-drawer.md](./record-drawer.md):
  - every drawer layer is a browser history entry, so Back and Forward move between layers;
  - Back from the first layer closes the drawer instead of leaving the page;
  - closing unwinds the entries;
  - unsaved changes are protected on Back too;
  - records inside the drawer are real links (Ctrl/middle click opens a new tab);
  - the header has "Open in a new tab" for the current record.
- **Pagination.** Added to the agent's callbacks and follow-ups (10 per page), recordings, the quality queue and the quality evaluations (25 per page). The API adds `page`, `page_size` (at most 100) and `count`; earlier clients keep working.
- **Small-screen menu.** Below the desktop width the navigation is a Menu button that opens a vertical list (with section headings). It closes on navigation and with Escape, and its state is announced (`aria-expanded`).
- **Confirmation dialogs.** `components/ConfirmDialog.useConfirm` replaces every `window.confirm`. It is translated, right-to-left aware and focus-trapped, with Cancel as the initial focus and an optional or required reason. It is used for user administration, archive and restore, contact removal and note withdrawal.
- **Form validation.** The new-customer form checks the server's rules before sending, and the server still checks everything:
  - a name for an individual and an organisation name for a business;
  - a phone or an e-mail;
  - an Egyptian mobile or international number;
  - an e-mail format.

  Errors appear on the fields after the first attempt, and the first invalid field receives focus.

## 4. Verification and limitations

- **Offline tests:** backend 942 run, OK (1 skipped); frontend 282 of 282, run with the computer on Cairo time and again on New York time.
- **Export verification:** run read-only against production data and opened in Excel, as described in section 1.
- **Not verified, so release conditions:**
  - database-backed behaviour: the notes migration and trigger, the contact lock with real concurrent removals, archive and restore through the CRM operations, the history query's audit join under load (the history SQL itself was run read-only against production);
  - all screens in a real browser. Both need an isolated test database (BLOCKED) and the deployed application.
- **Before the notes feature works in production:** apply `business.0005` through the guarded migration procedure (owner authorisation required).
