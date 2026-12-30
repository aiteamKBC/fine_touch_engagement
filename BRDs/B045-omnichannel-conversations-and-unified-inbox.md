# B045 — Omnichannel conversations and unified inbox

| Field | Value |
|---|---|
| **ID** | B045 |
| **Created** | 2026-12-29 |
| **Last updated** | 2026-12-29 |
| **Status** | Approved for direction and local implementation; **implemented locally with mocked Meta events and synthetic data, not committed, not deployed**. Migrations `messaging.0001`, `messaging.0002` and `leads.0005` prepared, not applied. **Live activation not approved** (decisions in §8b) |
| **Priority** | P1 |
| **Approval basis** | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29. It approves the direction (two-way Facebook Messenger, Facebook comments, Instagram and WhatsApp in one unified inbox, with the CRM as the central system of record) and authorises documentation and **local** implementation with mocked Meta events and synthetic data. It does not authorise any live Meta or n8n connection, credentials, webhook subscription, real messages, production use or migration |

## 1. Business context
- Customers already write to Fine Touch on Facebook Messenger, on Facebook posts and ads, on Instagram and on WhatsApp. Today these conversations live outside the Engagement Center:
  - an **n8n WhatsApp chatbot** answers WhatsApp messages;
  - an **external Meta Comment Bot** answers comments.
  Neither is connected to the CRM, and this BRD does not change either of them (§8b, B048).
- The CRM already holds the customer master, identity rules and lifecycle (B042), native sales documents (B041), the sales workspace (B043) and the work views (B044). It does not hold any social conversation.
- B042 §6 prepared the ground: a person may be known only by a platform identity, and interactions are recorded per customer or per platform identity.

## 2. Problem statement
- Social conversations are not linked to customers, so the customer's history, Customer 360 and the sales figures do not show them.
- Nobody can tell which employee owns a conversation, whether a customer is still waiting, or how fast the team answers.
- A conversation that turns into an enquiry, quotation, reservation, order or service case must be re-typed into the CRM.
- Each platform has its own messaging rules (reply windows, templates, private replies, text limits). Employees cannot be expected to remember them.

## 3. Business objective
One inbox where an employee answers every social conversation, with the customer's identity and history beside it, and continues the conversation into the existing sales and service records without re-entering anything. The CRM is the central system of record.

## 4. Approved requirements
Identity, consent and privacy are in **B046**; Lead Ads, attribution and marketing analytics in **B047**; automation, the existing bots and AI assistance in **B048**. They are not repeated here.

### 4.1 Channels
| Channel | Platform | Inbound | Outbound |
|---|---|---|---|
| Messenger | Facebook | Messages, attachments, referrals from ads | Replies inside the platform window; human-agent replies only when Meta has approved the tag (§4.4) |
| Facebook comments | Facebook | Comments on Page posts and ad posts, edits and removals | Public reply; **one** private message to the commenter (§4.4) |
| Instagram direct | Instagram | Messages, story mentions and story replies, reactions | Replies inside the platform window |
| Instagram comments | Instagram | Comments on posts and ads | Public reply; one private message |
| WhatsApp | WhatsApp | Text, voice, image, video, document, sticker, location, contacts, buttons, referrals from ads | Free text inside the 24-hour window; approved templates outside it (§4.4) |

Telephony stays out of scope; the data model keeps the channel list open so calls can join the same customer history later (T034).

### 4.2 Unified inbox
1. One list of conversations across all channels, with tabs **Mine**, **Unassigned**, **All** and **Closed** (each tab only for employees allowed to use it, §4.6), channel filters, search, and an "awaiting reply" filter.
2. A conversation shows the full history in order: customer messages, employee replies, messages sent by automation (recorded through B048), internal notes and events (assignment, transfer, status, customer linked, thread taken over or released, first response).
3. Delivery state of each employee reply: queued, sent, delivered, read or failed. A failed reply shows the platform's error in business language and can be retried.
4. Attachments: the inbox shows what was received (type, caption) but does **not** store media files until storage is decided (T012, B025; §8b). Instagram story media is never stored (platform rule).
5. Internal notes are visible only to staff and are never sent to the customer.
6. Live updates refresh the inbox when a conversation changes; a 30-second refresh keeps it current when live updates are unavailable (T035).

### 4.3 Conversation lifecycle, assignment and handover
1. Statuses: **open**, **pending** (waiting for the customer) and **closed**. A new customer message reopens a closed conversation as a new cycle; first-response timing restarts with each cycle.
2. Assignment (T035):
   - a new conversation goes to the employee who last handled this contact, if still eligible and under capacity; otherwise to the eligible employee with the fewest open conversations;
   - when nobody is eligible it stays **unassigned** for a Super Admin to assign;
   - interim capacity 25 open conversations per employee and automatic assignment on (configurable; §8b OC-9).
3. Transfer to a colleague requires a reason and is audited. A Super Admin may assign or reassign any conversation. Automatic assignment goes to agents only; Super Admins can be chosen manually.
4. Work transfer (B044): when an employee leaves or is absent, their open and pending conversations can be transferred with their other work, through the existing work-transfer screen, which now shows a conversations count.
5. **Thread ownership:** when another application (for example an existing bot) controls a Messenger or Instagram thread, the CRM still shows and assigns the conversation but disables replies until an employee takes the thread over. Returning the thread to automation is an explicit action. Both are audited (B048).

### 4.4 Platform messaging restrictions
The composer only offers what the platform allows at that moment, and says why in plain business language when replying is not possible:

| Rule | Behaviour |
|---|---|
| Standard window | Free replies only within 24 hours of the customer's last message |
| Messenger and Instagram human-agent tag | Replies up to 7 days after the customer's last message, **only** once Meta has approved the tag for the CRM app (setting off by default; Instagram availability unconfirmed, see the Meta setup document) |
| Click-to-message ads | The window that Meta grants for ad referrals is applied as a documented, configurable rule |
| WhatsApp outside 24 hours | Only an approved template; a marketing template needs recorded marketing consent, a utility template needs order-update or service consent (B046) |
| Private reply to a comment | Once per comment, within 7 days of the comment |
| Text limits | Messenger 2,000 characters; Instagram direct 1,000 bytes; WhatsApp 4,096 characters; Facebook comment 8,000; Instagram comment 2,200 |
| Closed conversation | Reopen first |
| Sending switched off | Every send is refused while live sending is off (§8b); the reason is shown |

### 4.5 Customer and sales integration
1. Customer side panel: the linked customer's summary with a link to Customer 360, or candidate customers, customer search and a "create customer" form (identity rules in B046).
2. From a conversation an employee can:
   - **open the sales workspace** (B043) with the customer, channel and conversation already selected; whatever the workspace creates (enquiry, quotation, reservation, order) is linked to the conversation in the same transaction. An enquiry saved there on the Facebook or Instagram sales channel records Facebook or Instagram as its source only once the messaging migrations are applied; until then it records "other";
   - **log a lead** (an enquiry from the conversation, B036/B041 rules);
   - **create a service case** (B041; needs the case permission and a linked customer);
   - **insert a product** or a quotation summary into the reply (text only, no media).
3. Linked records are listed on the conversation. Links are append-only.
4. Customer 360 gains a **Conversations** section (agents see only conversations assigned to them, with a count of the others).
5. **No conversation outcome sets a lifecycle stage, records a payment, verifies a collection or confirms a delivery.** Lifecycle, identity, payment-verification and financial rules of B040–B044 are unchanged.

### 4.6 Visibility and permissions
| Permission | Agent | Super Admin |
|---|---|---|
| `messaging.handle_conversations`: work on conversations assigned to oneself | ✅ | ✅ |
| `messaging.view_all_conversations`: see and act on every conversation, the Unassigned and All tabs | ❌ | ✅ |
| `messaging.assign_conversations`: assign and reassign | ❌ | ✅ |
| `messaging.manage_channels`: channel accounts, integration health, templates, event reprocessing | ❌ | ✅ |
| `messaging.view_marketing`: Lead Ads queue and campaign results (B047) | ❌ | ✅ |

An agent who opens a conversation that is not assigned to them gets "not found" (no existence leak). No new role is created (B044 D1).

### 4.7 Service tracking and dashboards
1. First-response time per conversation cycle, against an interim target of 15 minutes (configurable; business hours are not yet applied, §8b OC-9).
2. **My work** (B044) gains a Conversations card: open, awaiting reply, over target. **Team workload** gains open conversations per employee and the unassigned count.
3. Social dashboard (Super Admin): inbound and outbound volumes per channel, conversations opened and closed, average and median first response, share within target, awaiting reply now, unassigned now, and an employee table (assigned, replied, messages sent, average first response, share within target, closed, leads, linked orders). Agents see only their own figures on My work.

### 4.8 Channel administration (Super Admin)
- Channel accounts (Page, Instagram account, WhatsApp number) are registered **disabled** by default, with separate switches for receiving and sending. The screen shows only whether a token is configured, never the token.
- Integration health: last event, events and failures in the last 24 hours, pending retries, failed replies, waiting lead submissions, and a reprocess action for failed events (T033).
- WhatsApp message templates: the templates approved in Meta are registered with name, language, category, status and parameter count.

### 4.9 Language
All screens and messages are in matching Arabic (right to left) and English, without internal terms (AGENTS.md §9). Policy reasons are shown as business explanations, for example "The customer's last message is more than 24 hours old. Use an approved template."

## 5. Options considered
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Keep conversations in the existing bots and Meta Business Suite; record only outcomes in the CRM | No integration work | No history, assignment, response tracking or identity in the CRM; re-typing remains |
| **B. CRM-native unified inbox behind a Meta adapter, with the existing bots left untouched and coexisting through thread control** (chosen) | One system of record; reuses B041–B044; live integration can be switched on per gate | Needs Meta app, permissions and App Review before going live |
| C. Third-party inbox product synchronised with the CRM | Faster screens | Second system of record, extra cost (B017), customer data in another processor (B016) |

## 6. Agent recommendation
Option B, implemented locally first with mocked events, and activated gate by gate after the decisions in §8b ([omnichannel-meta-setup.md](../Engineering/integration/omnichannel-meta-setup.md)).

## 7. Reasoning
The owner's direction makes the CRM the central system of record and asks to reuse B041–B044. Option B keeps every business rule in the existing services and confines Meta-specific code to an adapter (T033), so live activation changes configuration, not the application.

## 8. Final owner-approved decision
The owner prompt "Omnichannel CRM — Documentation & Local Implementation" (2026-12-29) approves the direction of §4 and its local implementation with mocked Meta events and synthetic data. It also decides B028 (two-way omnichannel, revised there) and part of B029 (n8n optional, signed APIs only).

### 8b. Decisions still open (none is approved by the local implementation)
| ID | Decision | Where recorded |
|---|---|---|
| OC-1 | Meta assets and access: business portfolio and verification, a separate Business-type CRM app owned by the portfolio, who administers Page, Instagram account, WhatsApp Business account and ad account | This BRD; [setup](../Engineering/integration/omnichannel-meta-setup.md) |
| OC-2 | Ownership and coexistence of the existing bots (thread control, WhatsApp number) | B048 |
| OC-3 | Cross-border processing of social personal data by Meta (PDPL) | B016, B046 |
| OC-4 | Retention of messages, media, raw payloads and lead data | B025, B046 |
| OC-5 | Media storage | T012 |
| OC-6 | Budget: WhatsApp per-message charges, any Solution Partner fees | B017 |
| OC-7 | Consent model | B046 |
| OC-8 | Customer linking policy | B046 |
| OC-9 | Service targets, capacity and business hours for social channels (interim: 15 minutes, 25 open, automatic assignment, no business hours) | B033, this BRD |
| OC-10 | Sending conversion events to Meta (Conversions API) | B047 |
| OC-11 | AI scope for chats | B026, B048 |
| OC-12 | App Review submission (permissions, Advanced Access, human-agent tag, lead retrieval) | This BRD; setup document |
| OC-13 | Order notifications and WhatsApp templates sent by the CRM | B032 |
| OC-14 | Governance drift: documents still say "no real customer data until B016/B025" while production holds real customer data | B046, SECURITY.md |
| OC-15 | Attribution window and model | B047 |

Live activation (any webhook subscription, credential, token, real message, real social data, production migration or deployment) needs separate owner authorisation at each gate of the activation checklist.

## 9. Acceptance criteria
Scenarios and their status: [omnichannel-test-scenarios.md](../Engineering/integration/omnichannel-test-scenarios.md).
- [x] Inbound events of every channel are normalised and shown in one inbox (offline parsing tests with mocked payloads).
- [x] Replies respect the window, template, private-reply and length rules; the reason is shown when replying is refused (offline policy tests).
- [x] Agents see only assigned conversations; Super Admins see all (offline permission tests).
- [ ] End-to-end inbound → assignment → reply → delivery state, idempotency and work transfer against a database: **BLOCKED** (no isolated database).
- [ ] Browser end-to-end in Arabic and English: **BLOCKED** (no authorised run against a live backend).

## 10. Dependencies and related BRDs
- **Reuses:** B041 (documents, cases), B042 (identity, interactions, merge read-through), B043 (sales workspace), B044 (My work, team workload, work transfer, navigation).
- **Related:** B046, B047, B048; B028 (decided by this direction), B029, B016, B017, B025, B026, B032, B033.

## 11. Related technical decisions
T033 (Meta boundary), T034 (data model), T035 (routing and real time), T036 (attribution); T002, T003, T005, T008, T009, T020, T029–T032.

## 12. Impact on existing requirements
- **B028** is decided as two-way omnichannel (revised there).
- **B042 §6** "no adapter or integration is built" is superseded **for local implementation only**; the live restriction stands.
- **B043 §8b** "social media integration" out of scope: the workspace now accepts an optional conversation (link only; no workspace rule changes).
- **B044:** My work, team workload and work transfer gain a conversations section; no other change.
- AGENTS.md §7 "any integration with WhatsApp, Facebook, Instagram" is lifted **for local implementation only** (AGENTS.md §7, omnichannel paragraph).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-29 | Created; direction and local implementation approved; live activation not approved | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 |
| 2026-12-29 | Validated on an isolated database; defects fixed; evidence recorded in §14 | Owner prompt "B045–B048 — Final Validation & Release Readiness", 2026-12-29 |

## 14. Implementation and verification status
**Implemented locally on 2026-12-29 with mocked Meta events and synthetic data. Not committed, not deployed, not connected to Meta.**
- Backend module `apps.messaging` (T033–T036), endpoints under `/api/v1/messaging/` (API_CONTRACTS §12), including `staff/` for assignment pickers; every live switch off by default (ENVIRONMENTS §2).
- Frontend: Inbox (`/inbox`), messaging administration (`/operations/messaging`), social dashboard (`/crm/social-dashboard`), Customer 360 conversations tab, My work card, team workload column, work-transfer conversations kind; Arabic and English texts, including the audit labels (`messaging.lead_created` added).
- Migrations `leads.0005_social_channels`, `messaging.0001_initial` and `messaging.0002_integrity_and_seed` prepared, not applied ([schema](../Engineering/schema/omnichannel-messaging.md)).
- Tests (2026-12-29): backend offline 1,314 tests OK (skipped 1), including 132 messaging tests; ruff check and format clean; `makemigrations --check` no changes; frontend vitest 39 files, 433 tests passed; typecheck, lint and format clean. Database-backed `test_scenarios_db.py` (19 tests) **BLOCKED**; no browser test against a live backend.

**Isolated validation (2026-12-29, owner prompt "B045–B048 — Final Validation & Release Readiness").** Run on a disposable local PostgreSQL 18 container with synthetic data only (owner-approved one-off exception, ENVIRONMENTS §5); no production or shared-database access, no Meta or n8n connection (socket guard: 0 blocked attempts). All migrations applied from empty, rolled back and re-applied, including the new `messaging.0003_privacy_erasure`; existing rows unchanged. Messaging tests (database and offline): 261 OK; the 85 documented database scenarios executed ([map](../Engineering/integration/omnichannel-db-scenario-map.md)), 82 PASS and 3 PASS* pending owner question OC-16. Full backend regression on the isolated database: 1,641 tests, the same pre-existing failures as the baseline at HEAD (1,380 tests), 0 new. Browser: all 19 end-to-end scenarios run in Arabic and English on desktop and mobile; 17 defects found and fixed in scope, re-verified in a second browser run (18 PASS, 1 PARTIAL for a data state the database cannot hold); frontend 447 tests, typecheck, lint, format and build pass. Evidence and browser results: [validation report](../Engineering/integration/omnichannel-validation-report.md); deployment and activation: [runbook](../Engineering/integration/omnichannel-release-runbook.md). Still not committed, not deployed, migrations not applied to the shared database, every live switch off. Defects fixed in scope: row lock in outbound delivery (FOR UPDATE on an outer join), standby messages now record the other app as thread owner, automation intake returns the processed status, integration health counts failures per account, and an owner activation gate (`FTEC_MESSAGING_ACTIVATION_APPROVAL`) with start-up checks now keeps every live path closed outside `test` until approved.
