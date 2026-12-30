# T033 — Meta integration boundary: webhooks, raw event store, outbound delivery and kill switches

| Field | Value |
|---|---|
| **ID** | T033 |
| **Created** | 2026-12-29 |
| **Last updated** | 2026-12-29 |
| **Status** | **Accepted for local implementation** (2026-12-29); **implemented locally, not committed, not deployed**; every live switch off; live activation not accepted |
| **Approved by owner** | Yes, for local implementation (2026-12-29, owner prompt "Omnichannel CRM — Documentation & Local Implementation": "prepare B045–B048 and T033–T036; implement LOCALLY with mocked Meta events and synthetic data"; "all live integrations disabled until separately authorised"). Live activation: No |
| **Supersedes / Superseded by** | — (applies the T011/T025 provider-boundary pattern to messaging) |

## 1. Technical context
B045–B048 need inbound events from Meta (Messenger, Page feed, Instagram, WhatsApp Business Account, Lead Ads) and outbound sends through the Graph API. The project already has a provider-boundary pattern with signed intake (T011 v2, T025) and transactional rules (T020).

## 2. Problem being addressed
Receive Meta webhooks reliably and safely, process them idempotently, send replies without holding database transactions open, and make sure nothing reaches Meta until the owner switches it on.

## 3. Architectural constraints
- Modular monolith and layering (T002, T003); provider code only in adapters (AGENTS.md §3).
- **No new dependency** (AGENTS.md §2): HTTP calls use the standard library (`urllib.request`), signatures `hmac`/`hashlib`.
- No live connection, credential or webhook subscription is authorised; the existing bots' apps must not be touched.
- Same-origin deployment (T018); Celery on Linux only (T010).

## 4. Available alternatives
- Meta's official SDKs or a third-party wrapper (new dependency; refused).
- Processing events synchronously inside the webhook request (slow responses, Meta retries and disables the subscription).
- A separate intake service (contradicts T002).

## 5. Recommended solution
### 5.1 App topology
- A **separate Business-type Meta app for the CRM**, owned by Fine Touch's business portfolio, distinct from the apps of the existing bots. Coexistence on Messenger and Instagram uses Meta's handover protocol (thread control); on WhatsApp, the number's webhook subscription decides which app receives events (OC-2). Details and the activation checklist: [omnichannel-meta-setup.md](../Engineering/integration/omnichannel-meta-setup.md).

### 5.2 Module and ports
- `apps.messaging` with `adapters/base.py` (port: `send`, `take_thread_control`, `pass_thread_control`, `fetch_lead`, `fetch_insights`), `disabled.py` (default; refuses everything with `sending_unavailable`), `simulated.py` (deterministic; refused by the registry in every environment except `test`, because development shares the primary database), `meta.py` (Graph API over `urllib`, version `FTEC_META_GRAPH_VERSION`; **unverified** against Meta, and the WhatsApp recipient format for business-scoped user ids without a phone must be checked before live use).
- `parsing.py` (pure normaliser of Meta payloads into typed events) and `signatures.py` (pure) are provider-specific helpers kept with the adapter boundary and tested offline.

### 5.3 Webhook intake (`/api/v1/messaging/webhooks/meta/`)
- **Closed (404)** unless `FTEC_MESSAGING_WEBHOOKS_ENABLED` is true **and** the app secret and verify token are configured.
- **GET verification:** `hub.mode == "subscribe"` and `hub.verify_token` equal to the configured token (constant-time) → 200 `text/plain` with `hub.challenge`; otherwise 403.
- **POST:** body limit 1 MiB (413); `X-Hub-Signature-256: sha256=<hex>` = HMAC-SHA256(app secret, raw body), compared with `hmac.compare_digest` (401 on mismatch, no detail); invalid JSON 400; then the raw event is stored and 200 `{"received": true}` returned at once. Processing is queued after commit.
- Throttle scope `meta_webhook` (600/min). CSRF exempt, no session.

### 5.4 Raw event store and idempotency
- `messaging_webhook_event` keeps every accepted body (`dedupe_key` = SHA-256 of the body, unique: a repeated delivery returns 200 without a new row). Rows are never deleted; the payload can only be blanked by the retention purge (B025, default keep).
- Each normalised item is applied idempotently by natural key: message id (`mid`, `wamid`), status (`wamid`, status), comment id and verb, `leadgen_id`.
- Delivery statuses only move up (queued < sent < delivered < read); `failed` is terminal except an explicit retry. Out-of-order webhooks never move a status back.
- Events for an unregistered account, or one whose receiving is off, are kept with status *ignored* (`unknown_account`).
- **Echoes (revision 2026-12-29):** Messenger and Instagram echoes (`is_echo`) whose `app_id` equals `FTEC_META_APP_ID` are the CRM's own sends and are skipped before any processing, so the CRM never records its own reply twice. Echoes from other apps (for example the existing bots) are recorded as outbound messages sent by automation, keeping the history complete. Residual risk: with `FTEC_META_APP_ID` unset, an echo arriving before the send call returns could duplicate a row.

### 5.5 Retry, reprocess and outbox
- A failed event records an error code (no personal data), `attempts + 1` and `next_attempt_at` with back-off 1, 5, 15, 60, 240 minutes; after 6 attempts it stays *failed* for a Super Admin to reprocess (audited).
- Outbound: a short transaction creates the message *queued* and enqueues `tasks.deliver` on commit; the adapter is called **outside** any transaction (T020 R2); a second short transaction records `sent` with the provider id or `failed`. Transient errors retry up to 3 times; staff can retry a failed reply.
- Automation outbox (B048): `messaging_automation_delivery`, identifiers only, created only when `FTEC_MESSAGING_AUTOMATION_URL` is set.
- Celery Beat: `messaging-retry` (5 min), `messaging-health` (10 min), `messaging-purge-payloads` (daily; no-op while retention is 0).

### 5.6 Tokens and secrets
- Access tokens are **never stored in the database**. A channel account holds `credential_ref`; the adapter reads `FTEC_META_TOKEN_<CREDENTIAL_REF>` from the environment at call time. The API reports only "token configured: yes/no".
- `FTEC_META_APP_SECRET`, `FTEC_META_WEBHOOK_VERIFY_TOKEN`, `FTEC_MESSAGING_AUTOMATION_SECRET` are server secrets (ENVIRONMENTS §2). Planned token type: system-user tokens of the business portfolio (lifetime unconfirmed, see the setup document).

### 5.7 Kill switches (all off by default)
| Switch | Effect when off |
|---|---|
| `FTEC_MESSAGING_PROVIDER` = `disabled` | No send, thread control, lead fetch or insight import |
| `FTEC_MESSAGING_WEBHOOKS_ENABLED` | Intake and data-deletion endpoints answer 404 |
| `FTEC_MESSAGING_LIVE_SENDING` | The Meta adapter refuses to send even if an account has sending enabled |
| Account `status`, `receive_enabled`, `sending_enabled` | Per account; registered disabled |
| `FTEC_META_HUMAN_AGENT_TAG_APPROVED`, `FTEC_META_LEADS_RETRIEVAL_APPROVED` | Feature unavailable until Meta approves it |

### 5.8 Monitoring and health
Per account: last event, health state (*unknown*, *ok*, *stale*: active and receiving but no event for 24 h, *failing*: five or more failed events in the last hour or an error within the hour), events and failures in 24 h, pending retries, failed replies, waiting lead submissions. Global: provider, webhooks enabled, secrets configured (booleans), live sending, AI engine, automation configured. Super Admin (`messaging.manage_channels`) only.

### 5.9 Rate limits
Inbound throttles as above. Outbound sends are one task per message, retried with back-off; Meta's rate-limit errors are treated as transient. Per-account send pacing is a follow-up item once real volumes are known.

### 5.10 Data-deletion callback
`POST /api/v1/messaging/webhooks/meta/data-deletion/`: closed unless webhooks are enabled; verifies Meta's `signed_request` (HMAC-SHA256 with the app secret); records a `messaging_data_deletion_request` with a hashed user reference and a unique confirmation code; answers `{url, confirmation_code}`. Handling is manual (B046 OC-4).

## 6. Reasoning and trade-offs
The same pattern as telephony keeps one way of integrating providers. Storing the raw body first and processing asynchronously answers Meta fast and allows reprocessing after a fix. The cost is one extra table and a worker, which already exist in production (Redis and Celery, AGENTS.md §7).

## 7. Approved technical decision
§5 is accepted for local implementation (owner prompt of 2026-12-29). Activation of any live part follows the gates of the setup document, each with owner approval.

## 8. Security implications
Signature verification before any parsing of content; constant-time comparisons; no detail in rejections; body size limit; no tokens in the database, API or logs; audit without message bodies or phone numbers; simulated provider refused in production. See SECURITY.md §6c.

## 9. Performance implications
Intake does one insert and returns; processing is batched per event in Celery. Indexes on event status and `next_attempt_at` serve the retry sweep.

## 10. Maintainability and scalability implications
A Graph API version change is a setting; payload changes are contained in `parsing.py` with fixture tests.

## 11. Related BRDs
B045, B046, B047, B048; B016, B025, B017.

## 12. Related TDRs
T011, T025 (pattern), T020, T010, T009, T014, T034, T035, T036.

## 13. Impacted components
`apps.messaging` (adapters, parsing, signatures, intake, outbound, tasks, health, registry), `config/settings/base.py`, `config/urls.py`, Celery Beat schedule.

## 14. Risks and limitations
- Meta behaviour that cannot be confirmed without a live app (setup document, "Unconfirmed"): multi-app WhatsApp fan-out, human-agent tag on Instagram, token lifetime.
- Until Redis-backed caches are used everywhere, throttles are per process; idempotency is guaranteed by the database.
- Webhook ordering is not guaranteed by Meta; the status rank and natural keys absorb it.

## 15. Implementation and verification considerations
Offline tests (2026-12-29): `apps/messaging/tests/test_pure_offline.py` (80), `test_api_offline.py` (46) and `test_reconciliation_offline.py` (6, including own-echo skipping), all passed; full offline suite 1,314 tests OK (skipped 1); ruff clean; `makemigrations --check` no changes. Database scenarios in `test_scenarios_db.py` (19, tag `cloud`) **BLOCKED** ([test scenarios](../Engineering/integration/omnichannel-test-scenarios.md)).

Isolated database validation (2026-12-29): all database scenarios executed on a disposable local PostgreSQL container with synthetic data; webhook signature, duplicate, echo, out-of-order status and send/retry scenarios pass. Added: the owner activation gate (`apps/messaging/activation.py`, `FTEC_MESSAGING_ACTIVATION_APPROVAL`): outside `test`, the provider `meta`, webhooks, live sending and the automation endpoints stay closed until set; start-up system checks `messaging.E001` (invalid provider configuration) and `messaging.E002` (AI engine enabled outside `test`). A socket guard recorded no outbound connection attempt during the full regression.

## 16. Decision and revision history
| Date | Change | Previous decision | New decision / status | Reason |
|---|---|---|---|---|
| 2026-12-29 | Created | — | Accepted for local implementation; live activation not accepted | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 |
| 2026-12-29 | Reconciled with the implementation: own-echo skipping by `FTEC_META_APP_ID`; simulated provider and AI refused in every environment except `test` (previously: refused in production only) | Simulated in development | Simulated in `test` only | Development shares the primary database (B034, AGENTS.md §7); same owner prompt |
| 2026-12-29 | Isolated validation evidence added; owner activation gate and start-up checks | Database scenarios BLOCKED | Executed on a disposable isolated database; see §15 | Owner prompt "B045–B048 — Final Validation & Release Readiness", 2026-12-29 |
