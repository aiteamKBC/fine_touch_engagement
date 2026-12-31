# Architecture

Governed by:
- [T002](../TDR/T002-modular-monolith-architecture.md) and [T003](../TDR/T003-layered-architecture-and-dependency-direction.md) (Accepted);
- [B034](../BRDs/B034-cloud-first-infrastructure-and-collaboration-model.md) (cloud-first, Approved 2026-12-12);
- [T016](../TDR/T016-deployment-environments-and-local-development.md), [T006](../TDR/T006-database-architecture-postgresql.md), [T015](../TDR/T015-testing-strategy.md) and [T018](../TDR/T018-same-origin-frontend-backend-topology.md) (revised 2026-12-12);
- [T017](../TDR/T017-internationalisation-and-rtl.md) (Accepted);
- [T009](../TDR/T009-real-time-communication-django-channels.md), [T010](../TDR/T010-background-processing-celery.md), [T011](../TDR/T011-telephony-integration-boundary-provider-neutral.md), [T013](../TDR/T013-ai-processing-boundary-speech-to-text-llm.md), [T014](../TDR/T014-security-baseline.md), [T019](../TDR/T019-django-admin-and-break-glass-administration.md) and [T020](../TDR/T020-transactional-integrity-idempotency-and-asynchronous-processing.md) (Proposed).

Last updated: 2026-12-29 (§7b omnichannel messaging module `apps.messaging`, B045–B048 / T033–T036; implemented locally, live integrations off). Earlier: 2026-12-12.

**Labels used in every diagram and table:** 🟢 **Implemented** (in code, verified) · 🔵 **Approved** (decided, not built) · 🟡 **Proposed** (awaiting approval) · 🔴 **Blocked** (waiting on an open BRD or a resource).

**Implementation state:**
- Phase 1 Stage B foundation implemented. Configuration is cloud-first.
- The Neon development database is connected and migrated.
- Cloud server, remote Redis, Celery workers, test branch and CI are **not provisioned yet**.

Database design: [database.md](./database.md) and [schema/](./schema/INDEX.md). Environments and commands: [ENVIRONMENTS.md](./ENVIRONMENTS.md).

## 1. Cloud infrastructure
```mermaid
flowchart LR
  subgraph WS["Developer workstations 🟢"]
    ED["Editor · Git · docs · review<br/>offline checks only"]
  end
  GH["GitHub 🔵<br/>repository, PRs<br/>CI 🟡 not configured"]
  subgraph SRV["Existing Fine Touch Linux server 🔵 designated 2026-12-12; not deployed"]
    RP["Reverse proxy + TLS 🟡<br/>serves built SPA, /api, /ws"]
    DA["Daphne ASGI: Django 6.1 + DRF + Channels 🟢 code"]
    CW["Celery worker + Beat on Linux 🟡"]
  end
  subgraph NEON["Neon — dedicated Fine Touch project"]
    NP["development branch 🟢<br/>pooled endpoint (app)"]
    ND["same branch 🟢<br/>direct endpoint (migrations)"]
    NT["test branch 🔴 not created<br/>(Batch 2 #13)"]
  end
  RD[("Remote Redis, TLS 🔴<br/>provider Open (Batch 2 #10)")]
  OS[("Recording object storage 🔴<br/>T012 / B024")]
  subgraph EXT["External providers 🔴 none selected"]
    TEL["Carrier / PBX (Orange, B018)"]
    AIP["STT / LLM (B026)"]
    MSG["WhatsApp · email · n8n"]
  end
  ED -- push / PR --> GH
  GH -. "deploy pipeline 🟡" .-> SRV
  GH -. "CI tests 🟡" .-> NT
  U["Users' browsers"] -- HTTPS / WSS --> RP
  RP --> DA
  DA -- "TLS, pooled" --> NP
  CW -- "TLS, pooled" --> NP
  DA <-- rediss --> RD
  CW <-- rediss --> RD
  CW -.-> OS
  CW -.-> AIP
  DA -.-> TEL
  CW -.-> MSG
  ED -. "migration command only, direct, TLS 🟢" .-> ND
```
- Production is a separate environment whose hosting and residency are **undecided** (B016/B017). It is not shown.
- Data in all environments is synthetic until B016/B025 are approved.

## 2. Application architecture (modular monolith)
```mermaid
flowchart TB
  subgraph FE["React 19 SPA 🟢 (Vite 8, React Router 8 SPA mode, TanStack Query, Zod, i18next)"]
    PG["pages / components"] --> FAPI["features/*/api.ts · lib/http.ts"]
  end
  FAPI -- "JSON /api/v1 · WebSocket /ws (same origin)" --> API
  subgraph BE["Django project (one deployable) 🟢"]
    API["DRF views · Channels consumers"]
    subgraph MOD["Modules (apps/)"]
      CORE["core 🟢<br/>health · env checks · DB target guard"]
      ACC["accounts 🟢 users, roles, invitations, recovery, sessions, MFA"]
      AUD["audit 🟢"]
      CUS["crm 🟢 shared customer master (schema crm)"]
      LEA["leads 🟢 opportunities (foundation)"]
      HIS["sales_history 🟢 historical customers and sales + import"]
      TELM["telephony 🟢 port + simulated adapter · 🔴 real adapter"]
      CAL["calls 🟢 calls, events, operations API"]
      PRE["presence 🟢 availability"]
      REC["recordings 🔴"]
      AII["ai_insights 🔴"]
      MSG["messaging 🟡 omnichannel inbox (local only; Meta adapter off)"]
      SHP["shopify 🟡 Shopify stores (local only; inbound, provider off)"]
      OTH["followups · notifications · reporting 🟡/🔴"]
    end
    TASKS["Celery tasks 🟢 core.ping only"]
  end
  API --> MOD
  MOD --> DB[("Neon PostgreSQL 🟢")]
  TASKS --> MOD
```
- Modules call each other only through `services` / `selectors`. FK direction follows dependency direction ([database.md §4](./database.md#4-database-ownership-and-access-boundaries)).
- **Shared CRM exception (B035/T022):** the Fine Touch e-commerce backend connects to the same Neon database, but only to execute the approved operations in schema `crm` (no table access, no access to `public`). Package: [integration/shared-crm/](./integration/shared-crm/README.md).
- Provider code lives only in adapters behind ports (T011, T013). The only adapter so far is the **simulated** telephony provider in `apps/telephony/` (T021). No real provider adapter exists.

| Module | Responsibility | State |
|---|---|---|
| core | Shared kernel: health, environment checks, Neon target verification, (future) business calendar | 🟢 health + guards · 🟡 calendar |
| accounts | Identity and access: users, roles (Groups), invitations, password recovery, up to two concurrent sessions per user (B013 revision 2026-12-31), lockout, TOTP MFA, user management API, break-glass commands | 🟢 Implemented (Phase 2) |
| audit | Append-only audit events, audit log API | 🟢 Implemented (Phase 2) |
| crm | Shared customer master in PostgreSQL schema `crm` (B035/T022, B036/T023): customers (one per phone number), phones and e-mail, addresses, external identity links, commercial lifecycle and conversion history, idempotency, audit; SQL operations shared with the e-commerce backend (guest checkout: `resolve_customer_by_phone`) | 🟢 database foundation (2026-12-13) · e-commerce role 🟡 Proposed · CRM UI not started |
| sales_history | Historical customers and sales from the owner's Excel workbooks (B039/T027; design from B037/T024), including the customer register: schema `sales_history` (import batches, source files, every source row with provenance, historical sales, reconciliation), stdlib .xlsx reader, dry-run/digest-bound import command. Not an order system; no live side effects | 🟢 implemented 2026-12-15 (B039/T027); migrations applied, import executed (555 sales, 524 customers) |
| leads | Engagement Center private lead management (B036/T023): sales opportunities and enquiries of CRM customers (kind, source channel, product interest, responsible employee, origin call, requested follow-up) | 🟢 data foundation (2026-12-13) · screens, closing and follow-up tasks not started |
| telephony | Call-control port (`ports.py`), provider registry, adapters; later queues and numbers | 🟢 port + simulated adapter (T021) · 🔴 real adapter, queues, numbers (B018–B020) |
| calls | Calls and call events, lifecycle rules, agent and operations API, overview and history read models; later dispositions and callbacks | 🟢 Call, CallEvent (Phase 3A) · 🟡 dispositions, callbacks |
| presence | Agent availability (Available, Busy, On a call, On break, Offline) and its history | 🟢 Phase 3A · 🟡 wrap-up/Away (B022) |
| recordings · ai_insights | Recording metadata, transcripts, analysis | 🔴 (T012, B024, B026) |
| shopify | Shopify commerce channel: store connections, signed webhook intake (exactly once per store), read-only GraphQL Admin API import and hourly reconciliation, local copy `src_shopify`, explicit-only identity resolution through `channel_sync.identity`, store health, privacy webhooks, abandoned checkouts with manual follow-up, store report; provider code only in `apps/shopify/adapters/` (`disabled`, `simulated`, `graphql`) | 🟡 implemented locally 2026-12-30 (B049, T037); migrations prepared, not applied; every switch off |
| messaging | Omnichannel conversations (Messenger, Facebook comments, Instagram, WhatsApp): channel accounts, raw webhook event store, platform identities, conversations, messages, notes, events, links to sales and service records, consent, templates, Lead Ads, attribution, ad insights, AI assist port, n8n automation API and outbox, data-deletion requests; provider code only in `apps/messaging/adapters/` (`disabled`, `simulated`, `meta`) | 🟡 implemented locally 2026-12-29 (B045–B048, T033–T036); migrations prepared, not applied; every live switch off |
| followups · notifications · reporting | Follow-ups, notifications, exports | 🟡/🔴 (B029, B032, B031) |

> **Central CRM direction (2026-12-15, B039 §4a / T027 §7.5).** This database is the central CRM. It will consolidate historical, e-commerce and product-catalogue data into one business data model (unified search, filtering and reporting), with selective two-way synchronisation (notably customer creation and updates). Products stay administered in their source applications; CRM-owned data stays read and write. Directions, operations, ownership, conflict rules and triggers are Phase 2 decisions; nothing is implemented. See [integration/central-crm-synchronization.md](./integration/central-crm-synchronization.md).

> **Central CRM multi-channel database (2026-12-15, B040 / T028, implemented).** Modules `apps.channel_mirror` (per-channel mirror tables generated from `spec.py`, the synchronisation allow-list), `apps.channel_sync` (schema `sync`: per-channel state, idempotent inbox, conflicts, outbound commands; channel-side capture SQL generator) and `apps.unified` (schema `unified`: read views with `channel_code` for the Global Channel Selector). Channel-side triggers write to a durable change log in each channel database; a CRM worker (not built) pulls it in transaction-id windows, re-reads rows by key and applies them idempotently, with periodic reconciliation. Triggers never contact remote systems. See [schema/central-crm-master-model.md](./schema/central-crm-master-model.md).

## 3. Layered architecture (T003, Accepted)
```mermaid
flowchart TB
  P["Presentation — frontend/src/pages, components (React, Radix, Tailwind)"]
  C["API client — features/*/api.ts, lib/http.ts (TanStack Query, Zod contract checks)"]
  S["API / Server — apps/*/api (DRF views + serializers), consumers.py (Channels)"]
  B["Business services — apps/*/services.py (use cases, transactions, T020)"]
  D["Data access — apps/*/selectors.py, managers.py (Django ORM)"]
  DB[("Database — Neon PostgreSQL 18 (migrations, constraints)")]
  I["Integrations — apps/*/integrations (ports + adapters) 🔴 none yet"]
  P --> C -->|"HTTPS JSON / WSS, same origin"| S --> B --> D --> DB
  B --> I
```
| Layer | Responsibility | Must not |
|---|---|---|
| Presentation | Rendering, navigation, UX-only route guards, i18n/RTL | Hold business rules or call the DB |
| API client | Typed requests, CSRF header, Zod validation of responses, caching | Trust its own validation as authoritative |
| API / Server | Authentication, permission checks, input shape (serializers), HTTP/WebSocket mapping | Contain business logic or open transactions |
| Business services | Use cases, authorization rules, state transitions, transaction boundaries, audit, `on_commit` publication | Take `request` / return `Response`; call providers inside a transaction |
| Data access | Queries (selectors), managers | Change state across modules |
| Database | Integrity: FKs, CHECK, UNIQUE (final authority, T007) | — |
| Integrations | Provider adapters behind ports | Leak provider types into services |

## 4. Database connectivity
```mermaid
flowchart LR
  ENV[".env / server secrets<br/>FTEC_DATABASE_URL (pooled)<br/>FTEC_DATABASE_MIGRATION_URL (direct)<br/>FTEC_DATABASE_NEON_* (expected IDs)"]
  SET["config.settings.development 🟢<br/>env.database_from_url()"]
  G1{"Settings load:<br/>postgres scheme? *.neon.tech?<br/>endpoint = expected?<br/>sslmode ≥ require?<br/>allowed params only?"}
  APP["Runtime (FTEC_DATABASE_ACCESS=app)<br/>pooled · CONN_MAX_AGE 0<br/>no server-side cursors"]
  MIG["migrate (FTEC_DATABASE_ACCESS=migration)<br/>direct endpoint only"]
  G2{"verify_target():<br/>neon.project_id / branch_id /<br/>endpoint_id = expected?"}
  NP[("Neon pooled endpoint<br/>PgBouncer, transaction mode")]
  ND[("Neon direct endpoint")]
  X["ImproperlyConfigured — refuse<br/>(no fallback)"]
  ENV --> SET --> G1
  G1 -- no --> X
  G1 -- "yes, access=app" --> APP -- "TLS + channel binding" --> NP
  G1 -- "yes, access=migration" --> MIG --> G2
  G2 -- no --> X
  G2 -- yes --> ND
  T["config.settings.test<br/>FTEC_TEST_DATABASE_URL<br/>branch/endpoint ≠ development"] -.->|"unset → DB tests BLOCKED"| X
```
- All implemented 🟢. The existing Neon account is used for both access modes (owner decision 2026-12-12). Least-privilege roles (`ftec_app`, `ftec_migrator`, `ftec_readonly`) are **required before production go-live**. No separate test database exists, so DB tests are blocked.
- Today the single Neon owner role is used for both access modes, separated only by endpoint.

## 5. Authentication and authorization lifecycle (🟢 implemented, Phase 2)
```mermaid
sequenceDiagram
  autonumber
  actor SA as Super Admin
  actor AG as Agent
  participant SPA as React SPA
  participant API as DRF (accounts.api)
  participant SVC as accounts.services
  participant DB as Neon
  participant Q as Celery (email, B012)
  SA->>API: create user + role (session, CSRF)
  API->>SVC: create_user_and_invite()
  SVC->>DB: txn: user (inactive) + role + invitation(token_hash) + audit
  SVC-->>Q: on_commit: deliver invitation
  Q-->>AG: link with one-time token
  AG->>SPA: open link, set password
  SPA->>API: POST accept (token, password)
  API->>SVC: accept_invitation()
  SVC->>DB: txn: lock invitation, validate, activate, audit
  AG->>API: POST login (email, password)
  API->>SVC: authenticate (Argon2, lockout B013)
  SVC->>DB: session row + UserSession + audit
  API-->>SPA: ftec_session (HttpOnly) + ftec_csrftoken
  SPA->>API: requests with cookie + X-CSRFToken
  API->>API: IsAuthenticated (default) + role permission (T005)
  SA->>API: suspend user
  SVC->>DB: txn: deactivate, revoke sessions/invitations, audit
```
- 🟢 Implemented: custom User (UUIDv7, email login, inactive by default), Argon2, DB sessions, `ftec_session` / `ftec_csrftoken` cookies, CSRF, deny-by-default DRF permissions, WebSocket session auth and origin check. Workflow details: [schema/transactional-workflows.md](./schema/transactional-workflows.md).
- 🟢 Implemented 2026-12-12 (Phase 2):
  - invitation (manual single-use link), activation, sign-in, sign-out, Super Admin TOTP MFA with recovery codes;
  - roles as Groups and permissions; DB-backed lockout; up to two concurrent sessions per user (web and mobile; B013 revision 2026-12-31), each with idle and absolute limits;
  - suspension and reactivation; password change and Super Admin-issued recovery links;
  - audited bootstrap and recovery commands.

  The diagram shows the flow. The email delivery step (Celery) is not used; delivery is manual (B012 C).
  Details: [schema/identity-access.md](./schema/identity-access.md), [API_CONTRACTS.md §3](./API_CONTRACTS.md).

## 6. External integration boundaries (ports and adapters)
```mermaid
flowchart LR
  subgraph CORE["Application core (provider-neutral)"]
    SV["services"]
    PT1["TelephonyPort 🟢 (T021)"]
    PT2["SpeechToTextPort / AnalysisPort 🟡"]
    PT3["ObjectStoragePort 🟡"]
    PT4["MessagingPort 🟡 (T033, local) / EmailPort 🟡"]
    PT5["CustomerSystemPort 🟡"]
  end
  SV --> PT1 & PT2 & PT3 & PT4 & PT5
  PT1 --> A0["SimulatedProvider 🟢 (no external traffic)"]
  PT1 --> A1["adapter 🔴 B018 (Orange / PBX)"]
  PT2 --> A2["adapter 🔴 B026"]
  PT3 --> A3["adapter 🔴 T012"]
  PT4 --> A4["messaging: disabled 🟡 · simulated 🟡 (test only) · meta 🔴 off until activation; email 🔴 B012"]
  PT5 --> A5["adapter 🔴 B027"]
  WH["Inbound webhooks<br/>(signature verified in adapter)"] --> A1 & A4
  FK["Fakes for tests 🟡"] -.-> PT1 & PT2 & PT3 & PT4 & PT5
```
- Provider identifiers are stored as opaque strings with a `provider` column. No Orange-specific schema or code exists, and none is allowed until B018 is decided.
- Adapters are called **outside** database transactions (T020 R2).
- **Messaging (2026-12-29, T033):** the Meta adapter uses the standard library (`urllib.request`) and reads tokens from `FTEC_META_TOKEN_<CREDENTIAL_REF>` at call time; it refuses to send unless `FTEC_MESSAGING_LIVE_SENDING` and the account's sending switch are on. Inbound Meta webhooks and the n8n automation endpoint verify signatures in the intake layer before anything is stored. The existing n8n WhatsApp chatbot and external Meta Comment Bot are separate systems and are not connected (B048).

## 7. Transactional workflow pattern (T020 🟡)
```mermaid
sequenceDiagram
  autonumber
  participant IN as View / consumer / webhook
  participant S as Service — transaction.atomic()
  participant DB as Neon
  participant R as Redis (broker, channel layer)
  participant W as Celery worker
  participant X as Provider
  IN->>S: validated command or event
  S->>DB: SELECT … FOR UPDATE · INSERT … ON CONFLICT DO NOTHING
  S->>DB: state change + audit event
  S->>DB: COMMIT
  S-->>R: on_commit → task(id) · group_send(broadcast)
  R->>W: task(id)
  W->>DB: short txn: claim (SKIP LOCKED), mark processing
  W->>X: external call (no open transaction)
  W->>DB: short txn: result, completed, audit
```
Rules R1–R9 and the per-workflow designs are in [schema/transactional-workflows.md](./schema/transactional-workflows.md).

## 7a. Call-centre engine (🟢 implemented 2026-12-14, [T025](../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md), [T026](../TDR/T026-recording-processing-and-quality-evaluation-foundation.md))
The same application runs before and after provider integration: provider work is limited to an adapter behind the port, network and media configuration, and acceptance tests.

```mermaid
flowchart LR
  P["Provider adapter (port v2)<br/>today: test adapter or 'none'"] -- "normalised events (signed intake)" --> S["calls.services<br/>idempotent ingest"]
  S --> Q["calls.dispatch<br/>FIFO queue · longest-idle agent · capacity lock"]
  Q -- "offer (after commit)" --> P
  A["Agent workspace"] -- "answer · decline · hold · mute · DTMF · transfer · hang up" --> S
  S -- "commands after commit" --> P
  S --> W["presence: on_call → wrap_up → ready"]
  S --> CB["callbacks (missed calls)"]
  A -- "outcome" --> O["outcomes → customer directory port<br/>(local_crm today, e-commerce later)"]
  M["maintenance (requests · beat · command)"] --> Q
  S -- "after commit" --> RT["/ws/live/ refresh hints<br/>(polling fallback)"]
  P -. "recording_available" .-> R["recordings (switched off)"]
```

- **Modules:** `telephony` (port, registry, test and unconfigured adapters, webhook verification), `calls` (lifecycle, dispatch, transfers, callbacks, maintenance, realtime, analytics, diagnostics), `presence`, `leads`, `customer_directory` (port and `local_crm`/`none` adapters), `recordings` and `quality`.
- **Media** never passes through Django. The browser has a provider-neutral media boundary (`frontend/src/features/media/session.ts`) that reports "not connected" until a provider SDK is integrated; the audio-device check is local.
- **Test calls** follow exactly the same rules as real calls; they are only flagged and excluded from figures.

## 7b. Omnichannel messaging (🟡 implemented locally 2026-12-29, not deployed; [B045](../BRDs/B045-omnichannel-conversations-and-unified-inbox.md)–[B048](../BRDs/B048-conversation-automation-existing-bots-and-ai-assistance.md), [T033](../TDR/T033-meta-integration-boundary.md)–[T036](../TDR/T036-attribution-and-marketing-data.md))
```mermaid
flowchart LR
  META["Meta webhooks 🔴 not subscribed"] -- "POST, X-Hub-Signature-256" --> IN["intake: verify, store raw event, 200"]
  N8N["n8n 🔴 not connected (optional)"] -- "signed automation events" --> IN
  IN -- on_commit --> T["Celery: parse → typed events"]
  T --> AP["apply (idempotent): contact → identity auto-link → conversation → message"]
  AP --> BI["business.interactions.record (one per cycle, no content)"]
  AP --> RO["routing: previous assignee → least load → unassigned"]
  AP --> LA["Lead Ads → opportunity (leads.services)"]
  AP --> AT["attribution (referral, ctwa_clid)"]
  RO -- "after commit" --> RT["/ws/live/ hint 'conversations'"]
  UI["Inbox (React)"] -- "/api/v1/messaging/" --> SV["services: send, assign, transfer, link, lead, case, consent, assist"]
  SV -- "workspace / cases / leads" --> ORD["orders · leads (existing use cases)"]
  SV -- "on_commit deliver" --> OUT["outbound task (no open transaction)"]
  OUT --> AD["MessagingPort: disabled · simulated · meta (off)"]
  SV --> AI["assist port: disabled · simulated (never sends)"]
  SV --> OB["automation outbox → n8n (only when URL set)"]
```
- **Module boundary:** `apps.messaging` calls `crm`, `business.interactions`, `leads.services`, `orders` (workspace, cases, handover, work views) only through their services and selectors. `orders.work`, `orders.handover` and Customer 360 read messaging through `messaging.selectors`, guarded by `available()` so nothing breaks before the migrations are applied.
- **Switches (all off by default):** provider `disabled`, webhooks disabled, live sending off, AI engine `disabled`, media storage `disabled`, automation secret and URL unset (ENVIRONMENTS §2).
- **Workers:** retry (5 min), health (10 min) and payload purge (daily, no-op while retention is 0) run on the existing Celery Beat on the Linux server once deployed; never natively on Windows (T010).
- **Telephony:** not implemented. Calls can later join the same customer history through `business_customer_interaction` or as another channel (T034).

## 7c. Shopify commerce (🟡 implemented locally 2026-12-30, not deployed; [B049](../BRDs/B049-shopify-commerce-integration.md), [T037](../TDR/T037-shopify-commerce-integration-architecture.md))
```mermaid
flowchart LR
  SHOP["Shopify store(s)"] -- "signed webhooks" --> WH["POST /api/v1/shopify/webhooks/<br/>verify, store once"]
  WH -- on_commit --> PE["task: process event"]
  BEAT["Beat: hourly reconcile"] --> SY["sync.run<br/>GraphQL Admin API (read only)"]
  SHOP -. "pages" .-> SY
  PE --> SRC["src_shopify copy<br/>(store-scoped keys, tombstones)"]
  SY --> SRC
  SRC --> ID["channel_sync.identity<br/>resolve('shopify')"]
  ID --> CRM["crm customers and links"]
  SRC --> UV["unified views<br/>(sale, payment, customer_360, catalogue)"]
  UV --> FIN["business.finance<br/>dashboard, reports, D-A"]
```
- Shopify is the system of record for its orders; the Engagement Center never writes to Shopify.
- Website synchronisation, Meta integrations, bots and n8n are not touched.
- Switches (all off): provider `disabled`, webhooks off, synchronisation off, no activation approval; the channel stays hidden until a store is activated.

## 8. Future telephony and AI processing (🔴 Blocked: B018, B024, B026, T012, T013)
```mermaid
flowchart LR
  CAR["Carrier / PBX 🔴"] -- "call events (webhook)" --> TA["telephony adapter"]
  TA --> CS["calls.services<br/>Call + CallEvent (idempotent)"]
  CS -- on_commit --> WSB["Channels → agent / board 🟡"]
  CS -- "on_commit (call ended)" --> RI["task: ingest recording"]
  SPH["Browser softphone (WebRTC) 🔴"] <-. "media never via Django" .-> CAR
  RI --> SA["storage adapter → object storage 🔴"]
  RI --> RT["task: transcribe 🔴 (B026)"]
  RT --> STT["STT adapter"]
  RT --> AN["task: analyse 🔴"]
  AN --> LLM["LLM adapter"]
  AN --> RES["Transcript · CallAnalysis rows"]
```
No external AI API is called and no real call is placed until B018/B026 are approved and the owner authorises it.

## 9. Background jobs
| Item | State |
|---|---|
| Celery app (`config/celery.py`): JSON only, UTC, queue `ftec`, key prefix `ftec:` | 🟢 configured |
| `acks_late`, bounded retries and idempotent task bodies (T020) | 🟡 |
| `GuardedTask`: publishing without a broker raises `ImproperlyConfigured`; worker and Beat refuse to start without a broker (no AMQP-localhost default) | 🟢 |
| Workers and Beat on Linux on the cloud server (systemd or container) | 🟡 / 🔴 server |
| Remote TLS Redis broker | 🔴 not provisioned |
| Jobs planned: invitation delivery, recording ingest, transcription, analysis, callback escalation, retention purges, stale-claim sweeps | 🟡 |

## 10. Real-time communication
- 🟢 Channels on the same origin, behind `AllowedHostsOriginValidator` and `AuthMiddlewareStack`. Only `/ws/health/` exists.
- 🟢 The channel layer uses the remote Redis (prefix `ftec`). It is **disabled** while `FTEC_REDIS_URL` is unset: system check `core.W001` fires and health reports `not_configured`.
- 🟢 `/ws/live/` (2026-12-14, T025): per-agent and operations groups carry data-free refresh hints after commit. Without a channel layer the socket closes with 4503 and the UI keeps polling.
- 🟡 Future groups: supervisor board (T009, B030).
- 🟢 **Phase 3A uses HTTP polling instead** (T021): the agent workspace polls `agent/workspace/` every 4 s, also in background tabs. That request is also the presence heartbeat. The operations overview polls every 10 s. No WebSocket is claimed for operations.

## 11. Security architecture (detail: [SECURITY.md](./SECURITY.md))
- TLS on every hop:
  - browser ↔ reverse proxy (🟡 server);
  - app ↔ Neon (🟢 `sslmode=require` + channel binding; `verify-full` on the server 🟡);
  - app ↔ Redis (`rediss`, 🔴 not provisioned).
- Secrets live only in `.env` (git-ignored) or the server's secret store. Error messages never echo connection strings 🟢.
- Endpoint pinning and SQL identity verification prevent writes to unrelated Neon projects 🟢.
- Deny-by-default API permissions 🟢. Role-based permissions (T005) 🟡.
- Tests are isolated from shared data by the test runner 🟢.

## 12. Implemented structure (Stage B + cloud-first)
```
/                         README.md, AGENTS.md, .env.example (placeholders), .env (git-ignored)
docker-compose.yml        SUPERSEDED local stack (stopped; volumes preserved) — not used
backend/
  manage.py               loads .env; no default settings module
  config/
    env.py                .env loader, typed getters, Neon URL validation + endpoint pinning, Redis URL validation
    settings/base.py      shared settings; DATABASES = {} until an environment module sets it; Redis optional
    settings/development.py  shared cloud development (Neon development branch)
    settings/test.py      isolated tests (dedicated Neon test branch or none → DB tests BLOCKED)
    test_runner.py        IsolatedTestRunner (refuses non-test settings; BLOCKED message)
    asgi.py · routing.py · urls.py · celery.py (GuardedTask, broker guard)
  apps/core/              health service, API, WebSocket consumer, ping task,
                          checks.py (core.E001/W001/W002), database_target.py,
                          management/commands/migrate.py (guarded override), verify_database_target.py
  apps/accounts/          models (User, Invitation, PasswordReset, UserSession, MfaDevice,
                          MfaRecoveryCode), services.py (all identity use cases, T020),
                          selectors.py, permissions.py, middleware.py (session policy),
                          roles.py, policy.py, tokens.py, totp.py, crypto.py, api/,
                          management/commands/bootstrap_super_admin.py, recover_super_admin.py,
                          migrations 0001–0003
  apps/audit/             AuditEvent (append-only), services.record(), selectors, api/ (audit log)
  apps/telephony/         Phase 3A: ports.py (TelephonyProvider, ProviderEvent), simulated.py
                          (SimulatedProvider), registry.py (TELEPHONY_PROVIDER; no tables)
  apps/calls/             Phase 3A: Call, CallEvent; lifecycle.py (pure transition rules),
                          phone.py (E.164), services.py (use cases, T020), selectors.py
                          (history, overview), permissions.py, api/; migrations 0001–0002
                          B036: CallOutcome; dispositions.py (pure outcome rules),
                          record_call_outcome, caller identification; migration 0003
  apps/crm/               Shared customer master (schema crm): models, vocabulary,
                          normalization, services/selectors (SQL operations); 0001–0004
  apps/leads/             B036: Opportunity; services.open_opportunity, selectors; 0001
  apps/sales_history/     B037: xlsx.py (stdlib reader), parsing.py, planning.py, services.py,
                          management/commands/import_sales_history.py; migrations 0001, 0002 (B039)
  apps/presence/          Phase 3A: AgentPresence, PresenceEvent; lifecycle.py, services.py,
                          selectors.py; migration 0001
  apps/accounts/signals.py  sessions_ended (sign-out/expiry → calls ends the agent's activity)
  apps/core/              + errors.py (domain errors), api/exceptions.py (T008 envelope),
                          request_context.py (request id, client context)
frontend/                 React SPA; vite.config.ts (proxy only with explicit FTEC_DEV_BACKEND_URL)
  src/app/                routes, RootLayout (public), AppLayout (signed-in shell), guards (UX only)
  src/features/auth|users API clients + Zod contracts (session, MFA, links, users, audit)
  src/pages/              auth/ (login, MFA verify/setup, activation, recovery), AccountPages
                          (account), admin/ (users list/create/detail, audit log),
                          agent/ (agent workspace), operations/ (overview), calls/ (call history)
  src/features/calls/     Phase 3A API client + Zod contracts, shared call components
```

## 13. Internationalisation and time (T017, B009, B010)
- **Backend:** `LANGUAGE_CODE='ar'`, `LANGUAGES=[ar, en]`, `TIME_ZONE='Africa/Cairo'`, `USE_TZ=True`. Storage is UTC.
- **Frontend:** Arabic by default, with runtime `lang`/`dir` switching. Radix Direction, logical Tailwind utilities, Western digits.

## 14. Error handling
- Health probes log failures server-side and return only `ok` / `unavailable` / `not_configured`. The public probe returns only the overall state; the detailed report is served by `GET /api/v1/system/status/` to MFA-verified Super Admins (2026-12-12). Its view uses the accounts module's permission class, as the audit API does; the core services do not depend on accounts.
- The error envelope is not yet standardised (T008 Proposed).

## 15. Governing decisions
- **Approved BRDs:** B001–B015 (B012, B013 and B015 implemented), B034.
- **Accepted / Implemented TDRs:** T001–T010, T014–T020 (see TDR/INDEX.md for which are implemented).
- **Proposed:** T011, T013 (text-assist port accepted for local implementation, 2026-12-29). **Blocked:** T012.
- **Omnichannel (2026-12-29):** B045–B048 approved for direction and local implementation; T033–T036 accepted for local implementation; live activation not approved.

See [BRDs/INDEX.md](../BRDs/INDEX.md) and [TDR/INDEX.md](../TDR/INDEX.md).
