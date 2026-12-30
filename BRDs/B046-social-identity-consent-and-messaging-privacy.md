# B046 — Social identity, consent and messaging privacy

| Field | Value |
|---|---|
| **ID** | B046 |
| **Created** | 2026-12-29 |
| **Last updated** | 2026-12-29 |
| **Status** | Approved for direction and local implementation; **implemented locally with synthetic data, not committed, not deployed**. **Live activation and any real social personal data not approved**: privacy, retention, consent and linking decisions remain open (§8b) |
| **Priority** | P1 |
| **Approval basis** | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29: unified identity, duplicate prevention and Customer 360 communication history; preserve the identity and lifecycle rules; follow official Meta requirements (scoped identities, consent, media restrictions). Privacy, retention and storage decisions must be documented as open, never invented as approved |

## 1. Business context
- Meta gives each person a different identifier per Page, per Instagram account and per WhatsApp number (Page-scoped ID, Instagram-scoped ID, WhatsApp ID or business-scoped user ID). A WhatsApp contact may hide their phone number behind a username.
- B042 decided that the normalised phone number drives identity matching, that genuine conflicts go to Super Admin review and that customers are never merged automatically. It also introduced platform identities and per-customer interactions (B042 §6, T030 §5.8).
- Social conversations carry personal data (names, phone numbers, message content, photos and voice notes). Egypt's PDPL (Law 151/2020) applies, and Meta processes the data outside Egypt (B016).

## 2. Problem statement
- The same person can appear on four platforms under four identifiers; without rules the CRM would create duplicates or link the wrong customer.
- Consent to receive messages (service, order updates, marketing) is a platform requirement for WhatsApp templates and a legal concern, and is not recorded today.
- Retention, storage location and deletion of messages, media and raw platform payloads are undecided.

## 3. Business objective
Know which customer is writing, without duplicates or wrong links, while keeping only the personal data the business needs and recording consent.

## 4. Approved requirements
### 4.1 Platform identities
1. Each platform identity is kept per channel account (Page, Instagram account or WhatsApp number) with its scoped identifier, display name, username and, for WhatsApp, the phone number when the platform provides it.
2. The B042 platform identity string is `<account external id>:<scoped id>`, so identities of different Pages are never confused.
3. A platform identity has one of three states: **unlinked**, **linked** to a customer, or **needs review**.

### 4.2 Linking rules (B042 unchanged)
1. **Automatic link (WhatsApp only):** when the WhatsApp phone number, normalised, belongs to exactly one active customer, the contact is linked to that customer (method *phone match*), even if the display name differs.
2. **Several customers hold the number**, or the number belongs to an archived customer: the contact goes to **needs review**; staff decide. Nothing is decided automatically.
3. **Messenger, Instagram and comments** carry no phone number: they are linked only by staff confirmation (method *staff confirmed*), or by creating a customer from the conversation.
4. **Create customer from a conversation:** uses the existing B042 platform-customer registration. If the phone number entered already has an owner, the CRM refuses with the existing owner (`phone_has_owner`) and offers to link instead. Never a duplicate, never an automatic merge.
5. **Relinking** a conversation that is already linked needs the "see all conversations" permission (Super Admin) and a reason, and is audited.
6. Linking attaches the earlier anonymous interactions of that platform identity to the customer (B042 interaction rule).
7. A customer merged under B042 is followed to the surviving customer (read-through).
8. The interim policy of 4.2.1–4.2.3 is the implemented default; the owner's final linking policy is open (§8b OC-8).

### 4.3 Customer 360 communication history
- One business interaction is recorded per conversation cycle (`messaging:<conversation id>:<cycle>`), per customer or per platform identity, with **no message content** copied into it. The conversation itself holds the messages.
- Customer 360 lists the customer's conversations (B045 §4.5).

### 4.4 Consent
1. Purposes: **service messages**, **order updates**, **marketing**. States: granted or withdrawn. Sources: customer message, staff recorded, lead form, website.
2. Consent is append-only; the latest record per contact or customer, platform and purpose applies. Each record keeps short evidence text and who recorded it.
3. Recording consent is a staff action. A customer writing "STOP", "إلغاء" or similar is **not** processed automatically; the employee records the withdrawal.
4. WhatsApp templates require consent: marketing needs marketing consent; utility needs order-update or service consent (B045 §4.4).
5. The consent model itself (purposes, required evidence, opt-out keywords, whether opt-outs are automated later) is open (§8b OC-7).

### 4.5 Privacy and data minimisation
1. **No message content in audit or logs.** Audit events record identifiers, mode and outcome only, never message bodies, phone numbers or tokens.
2. **Phone numbers are masked** in conversation lists; the full number is shown only on the linked customer record to employees allowed to see it.
3. **Media is not stored** while storage is undecided (T012); only type, size, caption and the platform's media reference are kept. **Instagram story media is never stored** (platform rule).
4. **Raw platform payloads** are kept in the webhook event store for reprocessing and evidence. A purge setting exists; it keeps everything (`0`) until B025 decides a period.
5. **Lead form data** is minimised to name, phone, e-mail and the form answers (B047).
6. **Meta data-deletion requests** (the callback Meta calls when a person removes the app) are received, verified and recorded with a hashed reference and a confirmation code. Handling is **manual** until the deletion procedure is decided (§8b OC-4).
7. Access follows B045 §4.6; agents see only their assigned conversations.

### 4.6 Governance drift to reconcile before any real social data (OC-14)
- Several documents still state that no real customer data may enter the cloud database until B016 and B025 are approved (B016 §12, database.md §22, SECURITY.md §7).
- Production already holds real customer data (the historical import of B039, the synchronised channels of B040 and later work). That statement is therefore out of date.
- Before any real social personal data (messages, platform identities, media references, lead forms) is received, the owner must reconcile this: either confirm the lawful basis already relied on for existing customer data and extend it to social data, or decide the B016 and B025 items first. **This BRD does not decide it.**

## 5. Options considered
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Link every platform identity automatically by name | Fewer manual steps | Wrong links; contradicts B042 |
| **B. Automatic link only by a single active phone owner (WhatsApp); staff confirmation otherwise; conflicts to review** (chosen interim) | Consistent with B042; no duplicates; no wrong links | Messenger and Instagram need a staff step |
| C. Never link automatically | Safest | Manual work for every WhatsApp contact already known |

## 6. Agent recommendation
Option B as the interim policy, with consent recorded by staff and every privacy item of §4.5 enforced, until OC-3, OC-4, OC-7 and OC-8 are decided.

## 7. Reasoning
It applies the owner's existing phone-driven identity rule (B042) unchanged and keeps personal data to the minimum the inbox needs.

## 8. Final owner-approved decision
The owner prompt of 2026-12-29 approves the direction (unified identity, duplicate prevention, communication history, preservation of the identity rules, compliance with Meta's requirements) and its local implementation with synthetic data. The items below are **not** decided.

### 8b. Decisions still open
| ID | Decision |
|---|---|
| OC-3 | Cross-border processing of social personal data by Meta and lawful basis under PDPL (B016) |
| OC-4 | Retention and deletion of messages, media, raw payloads, lead submissions and AI suggestions; handling of Meta data-deletion requests (B025) |
| OC-5 | Media storage location and policy (T012) |
| OC-7 | Consent model |
| OC-8 | Final linking policy (whether staff confirmation stays mandatory for Messenger and Instagram) |
| OC-14 | Governance drift of §4.6 |

## 9. Acceptance criteria
- [x] Single active phone owner links automatically; several owners go to review; create-customer refuses a phone with an owner (offline tests of the rules; database scenarios **BLOCKED**).
- [x] No message body, phone number or token in audit metadata (offline tests).
- [x] Story media marked "not stored by platform rule"; other media "not stored" while storage is disabled.
- [ ] Database-backed identity, consent and deletion scenarios: **BLOCKED** ([test scenarios](../Engineering/integration/omnichannel-test-scenarios.md)).

## 10. Dependencies and related BRDs
- **Depends on:** B042 (identity, interactions, merge), B045.
- **Related:** B016, B025, B036, B047, B048.

## 11. Related technical decisions
T034 (data model), T033 (raw event store, data-deletion callback), T030, T012.

## 12. Impact on existing requirements
None of B042's rules changes. B016 and B025 gain open items for social data (recorded there).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-29 | Created; direction and local implementation approved; privacy, retention, consent and linking decisions open | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 |
| 2026-12-29 | Validated on an isolated database; defects fixed; evidence recorded in §14 | Owner prompt "B045–B048 — Final Validation & Release Readiness", 2026-12-29 |

## 14. Implementation and verification status
**Implemented locally on 2026-12-29 with synthetic data; not committed, not deployed.** Identity, consent and data-deletion services in `apps.messaging` (`identity.py`, `ConsentRecord`, `DataDeletionRequest`); schema in [omnichannel-messaging.md](../Engineering/schema/omnichannel-messaging.md). Offline tests pass (part of the 132 messaging tests); database scenarios such as `test_single_phone_owner_is_linked_automatically`, `test_facebook_identity_is_never_matched_automatically` and `test_create_customer_refuses_an_owned_phone` are **BLOCKED**.

**Isolated validation (2026-12-29, owner prompt "B045–B048 — Final Validation & Release Readiness").** Run on a disposable local PostgreSQL 18 container with synthetic data only (owner-approved one-off exception, ENVIRONMENTS §5); no production or shared-database access, no Meta or n8n connection (socket guard: 0 blocked attempts). All migrations applied from empty, rolled back and re-applied, including the new `messaging.0003_privacy_erasure`; existing rows unchanged. Messaging tests (database and offline): 261 OK; the 85 documented database scenarios executed ([map](../Engineering/integration/omnichannel-db-scenario-map.md)), 82 PASS and 3 PASS* pending owner question OC-16. Full backend regression on the isolated database: 1,641 tests, the same pre-existing failures as the baseline at HEAD (1,380 tests), 0 new. Browser: all 19 end-to-end scenarios run in Arabic and English on desktop and mobile; 17 defects found and fixed in scope, re-verified in a second browser run (18 PASS, 1 PARTIAL for a data state the database cannot hold); frontend 447 tests, typecheck, lint, format and build pass. Evidence and browser results: [validation report](../Engineering/integration/omnichannel-validation-report.md); deployment and activation: [runbook](../Engineering/integration/omnichannel-release-runbook.md). Still not committed, not deployed, migrations not applied to the shared database, every live switch off. The conflict between append-only records and the data-deletion callback is resolved technically: `messaging.0003` allows an audited, transaction-scoped redaction of content (rows kept, `redacted_at` set), contact erasure replaces the scoped identity with a one-way reference, deletion requests have a review queue, a public status page and completion with a note, and configurable message retention redacts in place. Erasure is off (`FTEC_MESSAGING_ERASURE_ENABLED`) and retention is 0 (kept) until the owner decides B025/OC-17. Repeated customer creation from a conversation is now idempotent.
