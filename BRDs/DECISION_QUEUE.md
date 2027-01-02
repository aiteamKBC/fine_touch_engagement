# Decision Queue — Owner Review Batches

These are the decisions waiting for the project owner, grouped by what they block. When a decision is made:
1. Update the BRD/TDR.
2. Update the indexes.
3. Update this file.

Questions the owner has already answered are not repeated here.

Last updated: 2027-01-01 (`shopify.0006` and `crm.0012` applied in production; SH-17 production preview ready for approval of its digest). Earlier: 2027-01-01 (SH-17 decided: option (b), historical payment acceptance for the closed store; NAV-1 to NAV-4 decided). Earlier: 2027-01-01 (SH-16 decided: closed-store manual payments can be verified by Super Admins). Earlier: 2027-01-01 (SH-16 added: manual payments of the former store). Earlier: 2027-01-01 (SH-11 and SH-12 decided and executed in production). Earlier: 2026-12-30 (final release readiness: SH-14 decided, SH-15 default name changed, duplicate rule tightened). Earlier: 2026-12-30 (former Kent Shopify store historical import: SH-11 to SH-15 added). Earlier: 2026-12-30 (B049 finalisation: SH-9 decided, SH-10 added, SH-2/SH-4 confirmed against the official documentation, recommendations revised). Earlier: 2026-12-30 (Shopify decisions SH-1 to SH-9 added, B049). Earlier: 2026-12-29 (omnichannel CRM decisions OC-1 to OC-15 added; B028 scope and the B029 n8n boundary decided). Earlier: 2026-12-12

## Batch 1 — Foundation · status: ✅ **Approved 2026-12-12**, foundation implemented
- **Approved:**
  - TDRs T001, T002, T003, T004 (foundation scope), T006, T007, T015, T016 (local only; revised by B034), T017 and T018.
  - B008 (Phases 1–3 order), B009, B010 (time zone; working hours split to B033) and B011.
  - Local `git init` (no commits).
- **Deviations reported:**
  - jsdom 29.1.1 (Node 24.12 constraint).
  - `recharts`, `react-hook-form` and `@hookform/resolvers` are installed at first use (T001 §15).

## Owner decision recorded 2026-12-12 — Cloud-first · ✅ **Approved**
[B034](./B034-cloud-first-infrastructure-and-collaboration-model.md):
- GitHub for collaboration.
- A dedicated Neon project for development.
- Django and React on a designated cloud server.
- Remote Redis.
- Celery on Linux.
- Cloud recording storage.
- An isolated cloud test environment.
- Workstations for editing and review only.
- No silent local fallback.

Implemented so far:
- Neon connected and verified.
- Foundation migrations applied.
- Local containers stopped, with volumes kept.

Production hosting, residency, recording storage, Orange and AI providers remain **open**.

## Batch 2 — Database and architecture review, cloud prerequisites, Phase 2 (identity and access) · status: ✅ **Decided 2026-12-12**, Phase 2 implemented
Source: owner message of 2026-12-12, “Final Owner Authorization: Execute Phase 2”. The option analysis presented to the owner is preserved in the appendix at the end of this file. Outcome:

| # | Decision | Owner outcome | Records |
|---|---|---|---|
| 1a | Database conventions | Approved (“retain the agreed transaction, concurrency, idempotency, security and architecture principles”) | database.md |
| 1b | Phase 2 entities | Approved and implemented: Role seed, Invitation, UserSession, AuditEvent, plus MFA entities and password recovery (MfaDevice, MfaRecoveryCode, PasswordReset) | schema/identity-access.md, schema/audit.md |
| 1c | Neon least-privilege roles | **Not now.** The existing account is temporarily approved; roles are required **before production go-live** | T006, database.md §27 |
| 2 | T005 roles model | A: Django Groups and Permissions | T005 |
| 3 | B012 delivery | C: manual invitation-link delivery | B012 |
| 4 | B013 sessions and lockout | A: one active session; approved timeouts and lockout | B013 |
| 5 | B015 audit | A: append-only security and business audit | B015 |
| 6 | B014 remote access / MFA | Access from anywhere; **mandatory MFA for Super Admin** (no VPN restriction) | B014 |
| 7 | T019 Django admin | A: no Django admin; audited bootstrap/recovery commands | T019 |
| 8 | T008 API conventions | A (drf-spectacular still deferred) | T008 |
| 9 | T014 security baseline | Accepted (partially implemented; server items at deployment) | T014 |
| 10 | Redis / Celery | Run on the **existing Linux server** (not provisioned yet) | T009, T010 |
| 11 | T020 transactional integrity | A | T020 |
| 12 | Migration governance | A: the owner authorised the Phase 2 migrations; guarded procedure used | ENVIRONMENTS.md §4 |
| 13 | Cloud test environment | **No** additional Neon branches or test database; DB tests blocked | T015, B034 |
| 14 | Server, deployment, CI | Existing Linux server; not accessed or deployed in Phase 2; CI not decided | T016 |
| 15 | Node.js upgrade | Not addressed; remains optional | T001 |
| 16 | Local Docker retirement | “Do not use local Docker infrastructure”; **volume deletion not decided** (still preserved) | B034 |

### Remaining open items after Batch 2
- Confirm the direct use of `cryptography` (already locked) for MFA secret encryption (T001 §15).
- Deployment to the existing Linux server: access authorisation, reverse proxy and TLS, Redis, Celery, secret store.
- CI.
- Deletion of the stopped local Docker volumes.
- Least-privilege database roles before go-live.
- Whether an isolated test database will ever be allowed (database-backed tests remain blocked).

## Phase 3A — Operations and simulated telephony · status: ✅ **Implemented 2026-12-12** (owner prompt "Phase 3A — Engagement Center Operations & Simulated Telephony")
Implemented under [T021](../TDR/T021-simulated-telephony-presence-and-call-operations.md): presence (interim B022 states), agent workspace, operations overview, call history, simulated provider, and additive migrations applied to Neon.

**Outstanding decisions raised by Phase 3A** (none is approved by the implementation):
1. **T011 acceptance:** accept the provider-neutral boundary pattern now in use (status stays Proposed until accepted).
2. **B022:** wrap-up (after-call work) and its duration, an Away state, auto-away after a missed offer; confirm the interim state list (Available, Busy, On a call, On break, Offline).
3. **Transfer:** not implemented. It needs B018 (PBX model), CallLeg (blocked) and B030 (who may receive transfers): warm or blind, and to agents or to external numbers?
4. **B020 routing:** automatic distribution of incoming calls (in Phase 3A the Super Admin picks the agent for a simulated call).
5. **Real-time push (T009/T010):** provision cloud Redis and workers so presence and calls can move from polling to WebSockets, and the disconnected-agent sweep can run on a schedule.
6. **B025:** retention of call metadata, call events and presence history.
7. **B030 / T005:** call and presence visibility for a future Supervisor role.
8. **Simulation in production:** whether the simulated provider and its controls are disabled in production (`TELEPHONY_PROVIDER`), and whether simulated records are excluded from future KPIs (they are distinguishable by `provider`).
9. **Isolated test database:** the Phase 3A database tests (`apps/calls/tests/test_operations_db.py`, tag `cloud`) remain BLOCKED until one is allowed.

**Remaining Orange requirements before real calls (B018/B019, Phase 3B, not started):**
- Carrier product and connectivity: SIP trunk, hosted PBX or CPaaS API.
- Browser softphone and WebRTC gateway, and the media path.
- Business phone numbers and concurrent channels.
- The provider call and event identifiers and their vocabulary, mapped onto the implemented statuses and events.
- Webhook or event delivery with signature verification.
- Call-control API capabilities: hold, mute, transfer.
- Recording availability and consent (B024).
- Credentials and secret storage, network and TLS/SRTP requirements, costs (B017) and data residency (B016).

## Batch 3 — Owner discovery and legal input (in parallel; long lead time) · status: ⏳ Awaiting owner
[B016](./B016-hosting-location-data-residency-and-regulatory-compliance.md) · [B017](./B017-infrastructure-budget-and-paid-service-approval.md) · [B018](./B018-telephony-carrier-and-connectivity-model-orange.md) · [B027](./B027-customer-master-data-and-crm-order-system-integration.md).

## Batch 4 — Telephony pilot (Phase 3B, real calls) · status: Blocked on B018
B019, B020, B021, B022 (beyond the Phase 3A interim states), B023, B024, B033, T009 (feature design), T011, T012.

## Batch 5 — Later phases · status: Queued
B025, B026, B028, B029, B030, B031, B032, T013. (2026-12-29: B028 scope decided as two-way omnichannel and the B029 n8n boundary decided, see the omnichannel batch below; their remaining items, and the omnichannel items of B025, B026 and B032, are listed there.)

## Omnichannel CRM — decisions before live activation · status: ⏳ Awaiting owner (direction approved 2026-12-29)
Source: owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29. **Approved:** the direction of [B045](./B045-omnichannel-conversations-and-unified-inbox.md)–[B048](./B048-conversation-automation-existing-bots-and-ai-assistance.md) and local implementation with mocked Meta events and synthetic data ([T033](../TDR/T033-meta-integration-boundary.md)–[T036](../TDR/T036-attribution-and-marketing-data.md) accepted for local implementation; T013 revised). **Decided by that prompt:** B028 scope (two-way omnichannel); B029 boundary (n8n optional, secured signed APIs only, never database access); Agents see assigned conversations, Super Admins see all; no autonomous AI sending. **Not approved:** any live Meta or n8n connection, credentials, webhook subscription, real messages or social data, applying migrations `messaging.0001`, `messaging.0002`, `leads.0005`, production use, changes to either existing bot. Activation gates G0–G9: [omnichannel-meta-setup.md](../Engineering/integration/omnichannel-meta-setup.md).

| # | Decision | What the owner must decide | Interim state in the local implementation | Records |
|---|---|---|---|---|
| OC-1 | Meta assets and access | Business portfolio and verification; a separate Business-type CRM app owned by the portfolio; who administers the Page, Instagram account, WhatsApp Business Account, ad account and system user | Nothing created or connected; channel accounts registered disabled | B045 §8b, setup doc |
| OC-2 | Existing bots: ownership and coexistence | Which app owns each Page, Instagram account and WhatsApp number; primary and secondary receivers (handover protocol); whether the WhatsApp number moves to the CRM app (coexistence with the WhatsApp Business app only through a Solution Partner's Embedded Signup); whether and when the bots call the automation API | Bots untouched; thread ownership `other_app` supported; automation API closed | B048, B028 |
| OC-3 | Cross-border processing and PDPL for social data | Lawful basis for Meta processing outside Egypt; notices or registrations | Synthetic data only | B016, B046 |
| OC-4 | Retention and deletion | Periods for messages, raw payloads, media, lead submissions, consent, AI suggestions; handling of Meta data-deletion requests | Everything kept (payload and message retention settings 0). Deletion requests are recorded, reviewed and answered on a public status page. Erasure exists technically (redaction in place, `messaging.0003`, 2026-12-29) but stays off until decided (OC-17) | B025, B046 |
| OC-5 | Media storage | Whether conversation media is stored, where, how long, who may open it | Storage `disabled` only; metadata kept; Instagram story media never stored | T012 |
| OC-6 | Budget | WhatsApp per-message charges (pricing change of 2026-10-01 to confirm), Solution Partner fees, storage, AI | Nothing purchased | B017 |
| OC-7 | Consent model | Purposes, evidence, opt-out keywords, whether opt-outs are ever automated | Staff-recorded consent (service, order updates, marketing); templates require consent | B046 §4.4 |
| OC-8 | Linking policy | Whether automatic linking stays limited to a single active WhatsApp phone owner; staff confirmation for Messenger and Instagram | As stated; conflicts to review; never auto-merge | B046 §4.2 |
| OC-9 | Service targets, hours and capacity | Social-channel hours, first-response target per channel, capacity per employee, away messages | 15 minutes calendar time, 25 open per employee, automatic assignment on | B033, B045 §4.7, T035 |
| OC-10 | Conversion events to Meta | Whether to send leads or purchases to the Conversions API, which events, consent and hashing | Not implemented | B047 §4.5, T036 |
| OC-11 | AI scope for chats | Any real engine, vendor, region, data sent, customer notice | `disabled` default; `simulated` in the test environment only; never sends | B026, B048, T013 §5a |
| OC-12 | App Review submission | Permissions and Advanced Access to request, the human-agent tag, `leads_retrieval`, `ads_read`; screencasts and test users | Feature flags off (`FTEC_META_HUMAN_AGENT_TAG_APPROVED`, `FTEC_META_LEADS_RETRIEVAL_APPROVED`) | B045 §8b, setup doc |
| OC-13 | Order notifications and templates | Automatic customer notifications for native orders; templates and wording; sender (CRM or automation) | Employee-chosen templates in a conversation only | B032 |
| OC-14 | Governance drift on real customer data | Documents still say "no real customer data until B016/B025" while production holds real customer data; reconcile before any real social data | Flagged, not decided | B046 §4.6, B016 §12, SECURITY.md §6c |
| OC-15 | Attribution window and model | Window length and model for conversion reporting | 30 days, last known touch; native delivered or completed orders only; website sales not attributed | B047 §4.4, T036 |
| OC-16 (added 2026-12-29, validation) | Messaging refusal and identity rules where the implementation differs from the written scenarios | (a) Messenger between 24 h and 7 days without the approved human-agent tag: the refusal shown is "tag not approved" rather than "window expired". (b) WhatsApp outside 24 h with no consent at all: "consent required" is reported before "template required". (c) A phone whose only owner is archived leaves the contact unlinked rather than sending it to review | Keep the implemented behaviour (each refusal still blocks the send; no data is linked wrongly) | B045, B046, [omnichannel-db-scenario-map.md](../Engineering/integration/omnichannel-db-scenario-map.md) DB-20, DB-22, DB-29 |
| OC-17 (added 2026-12-29, validation) | Owner activation approval and the privacy switches | When to record `FTEC_MESSAGING_ACTIVATION_APPROVAL` (opens the Meta provider, webhooks and automation outside `test`); when to enable erasure (`FTEC_MESSAGING_ERASURE_ENABLED`); message-content and raw-payload retention periods | Unset / off / 0: nothing live; deletion requests recorded and reviewed, erasure refused; everything kept | OC-1, OC-3, OC-4, OC-14, B046, B025, [release runbook](../Engineering/integration/omnichannel-release-runbook.md) |

Isolated validation (2026-12-29): the owner approved a disposable local isolated database; all 85 database scenarios were executed there ([validation report](../Engineering/integration/omnichannel-validation-report.md)). Still open: the owner's authorisation to apply the four migrations (`leads.0005`, `messaging.0001`–`0003`) through the guarded procedure (ENVIRONMENTS.md §4), and OC-1–OC-17.

---

## Appendix — Batch 2 option analysis as presented to the owner (2026-12-12; decided above)
Preserved verbatim in substance for decision history (AGENTS.md §2).

| # | Question | Options | Recommendation | Blocked Phase 2? |
|---|---|---|---|---|
| 1a | Approve database.md §5–§27 conventions | A approve · B approve with changes · C defer | A | Yes |
| 1b | Which tables Phase 2 may create | A identity tables only (Role seed, Invitation, UserSession, AuditEvent) · B whole ERD · C changes | A | Yes |
| 1c | Split the Neon owner role | A `ftec_migrator`/`ftec_app`/`ftec_readonly` now · B owner role in dev, split in prod · C one role | A | Recommended |
| 2 | T005 roles model | A Groups + permissions · B role column · C both | A | Yes |
| 3 | B012 link delivery | A email · B manual link · C B now, A later | C | Yes |
| 4 | B013 sessions/lockout | A role-based timeouts (SA 30 min idle, Agent 8 h), 12 h absolute, one session, 5 failures/15 min · B uniform 2 h, multiple sessions | A | Yes |
| 5 | B015 audit scope | A security + sensitive business events, append-only, SA read, 2 years · B security only | A | Yes |
| 6 | B014 remote access/MFA | A internet + strong auth · B VPN/allowlist only · C agents via internet, SA office/VPN + MFA | C | Partly |
| 7 | T019 Django admin | A no admin, audited commands · B restricted admin · C read-only admin | A | Yes |
| 8 | T008 API conventions | A approve (incl. drf-spectacular) · B defer OpenAPI | A | Yes |
| 9 | T014 security baseline | A approve incl. cloud additions · B defer | A | Yes |
| 10 | Remote Redis / Celery | A managed TLS Redis + workers on server · B Redis on the server, private · C defer | B if own VM, else A | Partly |
| 11 | T020 transaction rules R1–R9 | A approve · B A + outbox · C changes | A | Yes |
| 12 | Migration governance | A PR review + named operator + guarded command · B CI applies · C anyone | A | Yes |
| 13 | Test environment | A Neon `test` branch · B separate Neon project · C CI-only PostgreSQL container | A (+C) | Yes |
| 14 | Server, deployment, CI | A owner-designated Linux VM + GitHub Actions · B PaaS · C defer | A | Shared env |
| 15 | Node.js upgrade | A keep 24.12 · B latest Node 24 LTS | A now | No |
| 16 | Local Docker retirement | A keep volumes until Phase 2, then delete · B delete now · C keep | A | No |

Trade-offs, reasoning, dependencies and security notes per decision were presented in full in the owner review package of 2026-12-12 and are reflected in each governing BRD (§5–§7) and TDR (§4–§6).

## Shopify commerce — decisions before activation · status: ⏳ Awaiting owner (direction approved 2026-12-30)
Source: owner prompt "B049 — Shopify Commerce Integration", 2026-12-30, and the owner's answers the same day; finalisation prompt "Finalize B049 before release", 2026-12-30 ([B049](./B049-shopify-commerce-integration.md) §8a–§8b, [T037](../TDR/T037-shopify-commerce-integration-architecture.md)). **Decided:** local implementation with mocked payloads; disposable local validation database; a Shopify order is a confirmed sale only on carrier-confirmed delivery; cash on delivery and manual payments are recorded, not verified, and D-A staff verification is extended to Shopify cash-on-delivery orders; abandoned checkouts are shown, with manual follow-up by a Super Admin only; **SH-9** later Shopify identity changes are detected and recorded for staff review with the website rules, never applied (finalisation). **Not approved:** any connection to a real store, credentials, webhook subscriptions, real customer data, applying `crm.0011`, `shopify.0001`, `shopify.0002`, `shopify.0003`, `shopify.0004`, `shopify.0005`, `unified.0007`, `unified.0008`, production use, the former store's historical import and recognition (SH-11, SH-12). **Decided 2026-12-30 (final release readiness):** SH-14 (owner-approved historical recognition of the former store's eligible fulfilled orders); the former store is labelled "Shopify – Historical"; proximity alone never links a duplicate sale. Setup and activation steps, with the official documentation checked on 2026-12-30: [shopify-setup.md](../Engineering/integration/shopify-setup.md).

| ID | Decision | Options / question | Recommendation | Related |
|---|---|---|---|---|
| SH-1 | Activation | Which stores, in which order, when; record `FTEC_SHOPIFY_ACTIVATION_APPROVAL`; approve the five migrations and the deployment | One store first: import, review identity matches and customer changes for a week, then its webhooks; then the next store | B049 §8b |
| SH-2 | Plan and protected customer data | Each store's plan and the four protected fields. **Confirmed 2026-12-30:** custom apps get Level 2 data only on Grow or higher | Confirm Grow or higher and all four fields for every store before activation; never activate a store without them | setup §4 |
| SH-3 | Privacy, cross-border processing, retention | B016 and B025 for Shopify personal data; payload retention days; owner of 30-day data requests | Settle before real data; blank processed payloads after 30 days; name one Super Admin for data requests | B016, B025 |
| SH-4 | History depth | Import orders older than 60 days (`read_all_orders`; **no Shopify approval needed** for a merchant-organisation app) | Request it and import the full history once | setup §3 |
| SH-5 | Orders without carrier tracking | Local pickup, own delivery or untracked carriers never become confirmed sales | Keep the strict rule at activation; decide later whether staff may confirm delivery (separate, audited) | B049 §4.5 |
| SH-6 | Currency other than EGP | No conversion is made; per-store currency shown | Activate EGP stores only; keep any other currency out of EGP totals | B049 |
| SH-7 | Catalogue overlap | Which Shopify listings link to master products | Staff link manually as for the websites | B040 catalogue |
| SH-8 | Returns | Use the Returns API to mark orders returned beyond full refunds? | Not now; full refunds already mark returned; revisit after a month | B049 |
| SH-9 | ~~Identity-change detection~~ | **Decided 2026-12-30** (finalisation prompt): detect and record for review, never apply | — | T037 §5.6 |
| SH-10 | Shopify organisation of the stores (added 2026-12-30) | The client-credentials token works only for stores in the app's own Shopify organisation | Keep every store and app in the Fine Touch merchant organisation; report any exception before activation | setup §2 |
| SH-11 | ~~Former store: read-only comparison (added 2026-12-30)~~ **Decided and done 2027-01-01** (owner approval; digest `e031e62f…1f832`) | One database-checked dry run of the former Kent Shopify store's exports against the central CRM database (forbidden so far, "even read-only"), giving the real link/hold/import decisions and the plan digest | Approve one read-only run on the server after the migrations; aggregate output and review file kept in `.local/` | B049 §4.9 |
| SH-12 | ~~Former store: execution (added 2026-12-30)~~ **Decided and done 2027-01-01** (owner approval; batch `01a2d0c0-…`, 155 orders, 14 held; [runbook §11](../Engineering/integration/shopify-history-import.md)) | Apply `shopify.0004` and `unified.0008` (with the five B049 migrations) and execute the reviewed plan digest with an approval reference | Execute only the digest reviewed in SH-11, the same day, outside business hours | B049 §4.9 |
| SH-13 | Former store: held orders and identity reviews (added 2026-12-30) | Who decides held orders (import or mark as the existing sale) and by when | One Super Admin within two weeks; "duplicate" when the register sale has the same customer and amount | B049 §4.9 |
| SH-14 | ~~Former store: confirmed-sale status~~ | **Decided 2026-12-30** (owner prompt "Final Omnichannel, Shopify & Historical Data Release Readiness"): eligible fulfilled orders of the closed former store are owner-approved historical sales on a separate audited basis (`shopify.0005`) | — | B049 §4.9 item 4a |
| SH-15 | Former store: former domain (added 2026-12-30) | Default name now "Shopify – Historical" / "Shopify – السجل التاريخي" (owner prompt 2026-12-30); placeholder domain | Keep the default name; supply the former `myshopify.com` domain if wanted (optional) | B049 §4.9 |
| SH-16 | Former store: manual payments (added 2027-01-01) | Two recognised historical orders (EGP 6,400 in production) carry a payment the store recorded as *manual* (neither cash on delivery nor a gateway). B049 keeps manual payments recorded, not verified, and the D-A staff verification covers cash on delivery only, so these stay in the online store queue permanently | **Decided 2027-01-01** (owner prompt "Proceed with the final two approved improvements before deployment"): extend D-A staff verification to manual payments of permanently closed stores, Super Admins only, with payment evidence, reference, date, audit, duplicate prevention and corrections; the original method is kept, it is never classed as cash on delivery and never recognises a sale or confirms delivery. Implemented locally (B049 §4.5) | B049 §4.5, §4.9; B040 P2/P3 |
| SH-17 | Former store: recorded payments (added 2027-01-01, UI cleanup) | The closed store marked most historical orders *paid* (cash on delivery). These payments stay "recorded, not verified", so they remain in the online store verification queue (108 in the local preview with the same exports; production count to be read when approved) and in "Recorded payments to verify" on the dashboard, although nobody can collect that money again. Staff verification needs real evidence per order, which usually no longer exists | **Decided 2027-01-01: option (b)** (owner prompt "Proceed with the following final decisions"): successful payments recorded in the permanently closed former store's original exports are accepted under a separate, audited basis `shopify_history_payment_acceptance` (evidence `historical_acceptance`), never classed as gateway- or staff-verified; originals unchanged; unpaid, pending, failed, voided, refunded, cancelled, test, held, linked and already verified records excluded; amounts, collections and receivables unchanged; staff verification and corrections stay available. Implemented locally; migration `shopify.0006_history_payment_acceptance` **applied in production on 2027-01-01** (table empty). Production read-only preview: 106 payments, EGP 699,699.00, digest `960673f1…9888`; the acceptance run needs separate owner approval of that digest ([runbook §12](../Engineering/integration/shopify-history-import.md)). Options considered: (a) keep as now: verify an order only with real evidence (SH-16 / D-A); (b) approve a separate, audited basis "accepted from the closed store's records" (like `historical_settlement`): the store's recorded payment counts as collected for the historical figures and leaves the verification queue, never shown as verified, originals unchanged, closed stores only, reversible. (b) changes B040 P2/P3 for closed stores and needs a BRD revision, backend work and a guarded production run. Recommendation: (b), limited to closed stores, if the owner accepts the store's own records as evidence | B040 P2/P3; B049 §4.5, §4.9 |

## CRM navigation — recommendations from the UI cleanup · status: ✅ Decided 2027-01-01 (added 2027-01-01)
Source: owner prompt "Fine Touch CRM — Final UI/UX Cleanup and Sidebar Usability Review", 2027-01-01. Label corrections were applied directly ([B044](./B044-business-workflow-optimisation-and-interface-redesign.md) revision 2027-01-01); the items below move or remove entries and need owner approval. Guide: [crm-navigation-guide.md](../Engineering/guides/crm-navigation-guide.md).

| ID | Topic | Finding | Recommendation | Decision (owner prompt "Proceed with the following final decisions", 2027-01-01) |
|---|---|---|---|---|
| NAV-1 | WhatsApp, Facebook and Instagram entries | Three entries under Digital channels each show only the connection status and links to the unified inbox; no account is connected, and Channel overview already shows the three statuses | Show the three platform entries only once a platform is connected; until then Channel overview is the single entry (pages and routes kept) | **Keep the three entries visible while disconnected**, with concise connection statuses (implemented) |
| NAV-2 | Data review placement | Duplicate customers, product matches and held historical rows are business decisions, but sit in System administration with technical settings | Move Data review to Customers (or Management and reports); same page and permission | **Move to Management and reports** (it covers customer and product reviews); route and permission unchanged (implemented) |
| NAV-3 | Abandoned checkouts access | The page needs the store administration permission (`shopify.manage_stores`), so only Super Admins can open the list; employees receive checkout follow-ups in their own follow-up list | Keep as is, or approve a business permission for viewing checkouts (a permission change) | **Keep Super Admins only**; assigned employees keep their follow-ups (no change) |
| NAV-4 | Call workspace | Shown only while a telephone service is configured; production has none, and the preview runs test calls only | No change; revisit with the telephony decisions (B018) | **No change** |
