# B048 — Conversation automation, existing bots and AI assistance

| Field | Value |
|---|---|
| **ID** | B048 |
| **Created** | 2026-12-29 |
| **Last updated** | 2026-12-29 |
| **Status** | Approved for direction and local implementation; **implemented locally (signed automation API closed by default, AI port with disabled and simulated engines only), not committed, not deployed**. **No connection to n8n or either existing bot, and no external AI call, approved** (§8b) |
| **Priority** | P2 |
| **Approval basis** | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29: n8n is an optional automation layer through secured APIs only, never database access; AI readiness (summaries, classification, suggested replies) **without autonomous AI sending**; do not modify or connect either existing bot (the n8n WhatsApp chatbot and the external Meta Comment Bot) |

## 1. Business context
- Two bots already serve Fine Touch customers: an **n8n WhatsApp chatbot** and an **external Meta Comment Bot**. They are outside the Engagement Center, and the owner has not authorised any change to them, their Meta apps, webhooks, credentials, workflows or routing.
- B029 left open whether automation runs in the application or in n8n. The owner's direction of 2026-12-29 decides that n8n is optional and talks to the CRM only through secured APIs.
- B026 and T013 left AI open for calls. Text conversations raise the same questions (vendor, location, consent).

## 2. Problem statement
- When a bot answers a customer, the CRM does not see the exchange, and an employee cannot take over cleanly.
- Without a defined interface, automation would be tempted to read or write the database directly.
- AI help (summaries, intent, suggested replies) is useful, but an AI must never reply to a customer on its own.

## 3. Business objective
Let automation and AI help employees, with the CRM keeping the full history and every customer-facing reply under human control.

## 4. Approved requirements
### 4.1 Existing bots (coexistence, no change)
1. The existing bots are **not modified, connected or reconfigured** by this work.
2. The CRM is designed to coexist with them later:
   - Messenger and Instagram threads that another application controls are shown as **owned by another application**: assigned and visible, replies disabled until an employee **takes over** the thread; **returning** it is an explicit action (B045 §4.3);
   - messages sent by a bot can be recorded in the CRM history as *sent by automation*, either through the automation API (§4.2) or, on Messenger and Instagram, from the echo events of the bot's app (the CRM's own echoes are recognised by `FTEC_META_APP_ID` and skipped), so the history is complete;
   - a bot can ask for a human through the automation API (*handoff requested*), which gives the thread to the CRM and routes it.
3. How the bots and the CRM will share Pages and the WhatsApp number (separate Meta apps, the handover protocol, which app is primary, whether the WhatsApp number moves to the CRM app) is **open** (§8b OC-2). The technical options are in the [Meta setup document](../Engineering/integration/omnichannel-meta-setup.md).

### 4.2 n8n as an optional automation layer
1. n8n never accesses the database. It talks to the CRM only through:
   - **inbound:** `POST /api/v1/messaging/automation/events/`, closed (not found) unless a shared secret is configured, signed with HMAC-SHA256 over a timestamp and the body, with a 5-minute replay window and idempotent event identifiers;
   - **outbound:** an outbox of CRM events (identifiers only, no message bodies), delivered to a configured URL; nothing is queued while no URL is set.
2. Accepted event types: *handoff requested* and *bot message recorded*. Others are refused.
3. Business rules stay in the CRM services (B029 option A); automation cannot create orders, payments, consent or identity links.
4. No n8n workflow is created or changed by this work.

### 4.3 AI assistance (readiness only)
1. Three assist functions, requested by an employee on a conversation: **summary**, **classification** (intent: price, availability, order status, complaint, other; sentiment) and **suggested reply**.
2. Engines: **disabled** (default; the request answers "AI assistance is not available") and **simulated** (deterministic, no external call; works only in the test environment, because development shares the production database).
3. Each result is stored with the engine name and the requesting employee, and audited without content.
4. **No autonomous sending.** A suggestion is only inserted into the composer; the employee edits and sends it. No code path sends AI output to a customer.
5. Any real engine, its vendor, processing location and the data it may receive is open (§8b OC-11; B026, B016).

## 5. Options considered
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Let n8n read and write the CRM database | Quick | Bypasses validation, audit and permissions; forbidden by B029 and the owner |
| **B. Signed automation API and identifier-only outbox; bots coexist through thread control; AI port with disabled and simulated engines** (chosen) | Keeps rules in the CRM; bots untouched; AI ready without risk | The bots must be adapted later to call the API (separate approval) |
| C. Replace the bots by CRM automation now | One system | Not authorised; risk to live customer service |

## 6. Agent recommendation
Option B.

## 7. Reasoning
It follows the owner's direction exactly: n8n optional and API-only, the bots untouched, AI helpful but never sending.

## 8. Final owner-approved decision
The owner prompt of 2026-12-29 approves §4 as direction and authorises its local implementation. It decides the n8n boundary part of B029 (revised there).

### 8b. Decisions still open
| ID | Decision |
|---|---|
| OC-2 | Ownership and coexistence of the n8n WhatsApp chatbot and the external Meta Comment Bot: which Meta app owns each Page, Instagram account and WhatsApp number; primary and secondary receivers; whether and when the bots are adapted to call the automation API |
| OC-11 | AI scope for chats: whether any real engine is used, vendor, processing location, what data may be sent, consent and human review (B026, B016, B017) |
| — | Which automations, if any, n8n will run (B029 remaining scope) |

## 9. Acceptance criteria
- [x] Automation endpoint closed without a secret; bad signature, stale timestamp and replay handled (offline tests).
- [x] AI disabled by default; simulated engine refused outside the test environment; suggestions never sent automatically (offline tests).
- [ ] Handoff and bot-message recording against a database: **BLOCKED**.

## 10. Dependencies and related BRDs
- **Depends on:** B045.
- **Related:** B029 (partly decided), B026, B016, B017.

## 11. Related technical decisions
T033 (signed intake, outbox), T013 (revised: text assist port), T035 (thread control in routing).

## 12. Impact on existing requirements
- **B029:** the n8n boundary is decided (optional, signed APIs only, no database access); which automations run is still open.
- **T013:** revised for text AI readiness (port only, disabled and simulated engines).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-29 | Created; direction and local implementation approved; bot coexistence and AI scope open | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 |
| 2026-12-29 | Validated on an isolated database; defects fixed; evidence recorded in §14 | Owner prompt "B045–B048 — Final Validation & Release Readiness", 2026-12-29 |

## 14. Implementation and verification status
**Implemented locally on 2026-12-29; not committed, not deployed.** `apps.messaging.automation` (signed intake and outbox), `assist.py` (port, disabled and simulated engines), take-over and release actions. No n8n, bot or AI vendor was contacted. Database-backed tests **BLOCKED**.

**Isolated validation (2026-12-29, owner prompt "B045–B048 — Final Validation & Release Readiness").** Run on a disposable local PostgreSQL 18 container with synthetic data only (owner-approved one-off exception, ENVIRONMENTS §5); no production or shared-database access, no Meta or n8n connection (socket guard: 0 blocked attempts). All migrations applied from empty, rolled back and re-applied, including the new `messaging.0003_privacy_erasure`; existing rows unchanged. Messaging tests (database and offline): 261 OK; the 85 documented database scenarios executed ([map](../Engineering/integration/omnichannel-db-scenario-map.md)), 82 PASS and 3 PASS* pending owner question OC-16. Full backend regression on the isolated database: 1,641 tests, the same pre-existing failures as the baseline at HEAD (1,380 tests), 0 new. Browser: all 19 end-to-end scenarios run in Arabic and English on desktop and mobile; 17 defects found and fixed in scope, re-verified in a second browser run (18 PASS, 1 PARTIAL for a data state the database cannot hold); frontend 447 tests, typecheck, lint, format and build pass. Evidence and browser results: [validation report](../Engineering/integration/omnichannel-validation-report.md); deployment and activation: [runbook](../Engineering/integration/omnichannel-release-runbook.md). Still not committed, not deployed, migrations not applied to the shared database, every live switch off. Bot handover scenarios (take-over, release, standby, other-app owner) and the signed automation intake were executed against the isolated database; the AI engine is refused at start-up outside `test` (system check `messaging.E002`). The existing bots and n8n were not contacted.
