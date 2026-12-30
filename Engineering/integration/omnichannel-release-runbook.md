# Omnichannel CRM — deployment and Meta activation runbook

Governing: [B045](../../BRDs/B045-omnichannel-conversations-and-unified-inbox.md)–[B048](../../BRDs/B048-conversation-automation-existing-bots-and-ai-assistance.md), [T033](../../TDR/T033-meta-integration-boundary.md)–[T036](../../TDR/T036-attribution-and-marketing-data.md). Related: [schema](../schema/omnichannel-messaging.md), [API §12](../API_CONTRACTS.md), [Meta setup and gates G0–G9](./omnichannel-meta-setup.md), [validation report](./omnichannel-validation-report.md), [ENVIRONMENTS §4](../ENVIRONMENTS.md).

Prepared 2026-12-29 (owner prompt "B045–B048 — Final Validation & Release Readiness").

**Nothing in this runbook is authorised by the runbook itself.** Every part needs its own written owner approval: the commit, the deployment, the migrations and each Meta gate. The release is designed so that **Part 1 (code and schema) can ship with every live integration off**. Part 2 (Meta activation) is a separate, gated project.

## Part 1 — Deploy the release with every integration off

### 1.1 Preconditions
| # | Check | How |
|---|---|---|
| P1 | The owner approves the commit, the PR and the production deployment of this release | Written approval (date, source) |
| P2 | Production already has the B042/B043 migrations (`crm.0010`, `business.0008`, `business.0009`, `unified.0006`, `orders.0003`) | Owner confirmed on 2026-12-28 (AGENTS §7). Re-check read-only with `showmigrations` |
| P3 | CI or the reviewer has re-run the checks listed in the validation report §4 | Backend offline suite, ruff, `manage.py check`, `makemigrations --check`, frontend typecheck/lint/format/vitest/build |
| P4 | Production environment variables: **none** of `FTEC_MESSAGING_*` / `FTEC_META_*` is set, except optionally `FTEC_APP_BASE_URL` (already used) | Defaults keep everything off. `manage.py check` must not report `messaging.E001`/`E002` |
| P5 | A Neon snapshot or branch exists before the migration | Resource action; needs owner approval (ENVIRONMENTS §4) |

### 1.2 Deploy
1. Deploy the code as for earlier releases (pull, install, build the SPA, restart Daphne, worker and beat). There is **no new dependency** (Python or npm).
2. Read-only target check:
   ```bash
   cd backend
   python manage.py verify_database_target
   python manage.py migrate --plan     # expect exactly: leads.0005, messaging.0001, messaging.0002, messaging.0003
   python manage.py sqlmigrate leads 0005 && python manage.py sqlmigrate messaging 0002 && python manage.py sqlmigrate messaging 0003
   ```
   The only operation on existing data is that `leads.0005` drops and re-creates the CHECK constraint `leads_opp_channel_valid` with a superset of values. Existing rows stay valid. This was validated on 2026-12-29: synthetic rows were byte-identical after applying.
3. Apply (owner-approved step):
   ```bash
   FTEC_DATABASE_ACCESS=migration python manage.py migrate
   python manage.py migrate --check && python manage.py showmigrations leads messaging
   ```
4. Restart the application processes so that the messaging pages detect the new tables.

### 1.3 Verify (read-only, no test data in production)
| # | Expected |
|---|---|
| V1 | `manage.py check`: no `messaging.*` errors |
| V2 | System status / Integration health (Super Admin): provider `disabled`, webhooks off, live sending off, activation approved **no**, erasure **off**, retention "kept" |
| V3 | `GET /api/v1/messaging/webhooks/meta/` → **404**; `POST …/data-deletion/` → **404**; `POST /api/v1/messaging/automation/events/` → **404** |
| V4 | The inbox opens and is empty. My work, Team workload, Customer 360, the sales workspace and work transfer behave as before (the conversation counts are 0) |
| V5 | Beat runs `messaging-retry`, `messaging-health` and `messaging-purge-payloads` without errors; with retention 0 they change nothing |
| V6 | No outbound connection to `graph.facebook.com` or to an automation URL appears in the server logs |
| V7 | `https://<host>/data-deletion/TEST` (signed out) opens the application's "request not found" page, so the web server serves the application for this public path. Required before the deletion callback is used (G4) |

### 1.4 Roll back Part 1
- **Before any conversation exists** (the normal case while integrations are off): either redeploy the previous release and leave the schema (harmless, the tables are unused), or reverse the migrations:
  `migrate messaging zero` then `migrate leads 0004`. Validated on 2026-12-29. PostgreSQL refuses `leads 0004` atomically once a Facebook, Instagram or Lead Ads opportunity exists.
- **After real use:** never reverse the migrations. Switch everything off (§2.4) and redeploy code only. The rows are the communication record behind opportunities, documents and interaction history.

## Part 2 — Meta activation (gates G0–G9)
The gates and their owner approvals are defined in [omnichannel-meta-setup.md §9](./omnichannel-meta-setup.md). This part adds the operational order and the CRM-side switches.

### 2.1 Before G4: decisions and assets
- G0: owner decisions OC-1–OC-17 ([DECISION_QUEUE](../../BRDs/DECISION_QUEUE.md)). These include B016 (cross-border processing), B025 (retention), the consent and linking policy, bot coexistence (OC-2), App Review scope (OC-12), the reconciliation of the "no real customer data" statements (OC-14) and the activation and privacy switches (OC-17).
- G1–G3: Meta assets, a **separate** Business-type CRM app, and App Review (account, credential and permission list below). The existing n8n WhatsApp chatbot and the external Meta Comment Bot, with their apps, webhooks and tokens, are **not touched**.

### 2.2 Exact Meta requirements (summary; detail in the setup document §2–§6)
| Item | Requirement |
|---|---|
| Business portfolio | Verified Meta business portfolio that owns the Page, the Instagram professional account, the WABA and phone number, and the ad account |
| CRM app | New **Business-type** app owned by the portfolio; products Messenger, Instagram, WhatsApp, Webhooks; Live mode |
| System user | One system user with access only to those assets; one token per asset → server secrets `FTEC_META_TOKEN_<REF>` (the channel account stores only `<REF>`) |
| Permissions (Advanced Access via App Review where required) | Messenger: `pages_messaging`, `pages_manage_metadata`, `pages_read_engagement`, `business_management`. Comments: `pages_read_user_content`, `pages_manage_engagement`. Instagram (Facebook Login variant): `instagram_basic`, `instagram_manage_messages`, `instagram_manage_comments`, `pages_show_list`; or the Instagram Login variant `instagram_business_basic`, `instagram_business_manage_messages`, `instagram_business_manage_comments`. WhatsApp: `whatsapp_business_messaging`, `whatsapp_business_management`. Lead Ads: `leads_retrieval`, `ads_read`. Insights: `ads_read`. **Human Agent** tag feature (Messenger) |
| Webhook | Callback `https://<host>/api/v1/messaging/webhooks/meta/`; fields `page`: messages, messaging_postbacks, message_deliveries, message_reads, messaging_referrals, messaging_handovers, standby, feed, mention, leadgen; `instagram`: messages, comments, mentions; `whatsapp_business_account`: messages, message_template_status_update; Page and WABA subscribed to the app |
| Secrets | `FTEC_META_APP_SECRET` (signatures and deletion callback), `FTEC_META_WEBHOOK_VERIFY_TOKEN` (random), `FTEC_META_TOKEN_<REF>`, and optionally `FTEC_MESSAGING_AUTOMATION_SECRET`. Server secret store only |
| App settings | `FTEC_META_APP_ID` = the CRM app id (own echoes skipped); privacy policy URL; terms URL; data-deletion callback `https://<host>/api/v1/messaging/webhooks/meta/data-deletion/`; `FTEC_APP_BASE_URL` set so the status link is `https://<host>/data-deletion/<code>` |
| Unconfirmed (verify with date and source before the dependent gate) | The nine points of setup §11 (Advanced Access for own assets, Human Agent tag on Instagram, Lead Ads 90-day availability, WhatsApp multi-app fan-out, system-user token lifetime, Egypt data location, the WhatsApp AI-provider clause, private replies on ad posts, current Graph version and pricing) |

### 2.3 Switch order (each step after its gate approval)
| Step | Gate | Settings |
|---|---|---|
| 1 | G4 | `FTEC_MESSAGING_ACTIVATION_APPROVAL=<owner approval reference>`; `FTEC_META_APP_ID`, `FTEC_META_APP_SECRET`, `FTEC_META_WEBHOOK_VERIFY_TOKEN`; `FTEC_MESSAGING_PROVIDER=meta`; `FTEC_MESSAGING_WEBHOOKS_ENABLED=true`; subscribe the webhook; per account `status=active`, `receive_enabled=true`. **`FTEC_MESSAGING_LIVE_SENDING` stays false** |
| 2 | G4 check | The health page shows the endpoint open and events processed; deletion callback returns a working status link; no outbound message |
| 3 | G5 | `FTEC_META_TOKEN_<REF>` for one account; that account `sending_enabled=true`; `FTEC_MESSAGING_LIVE_SENDING=true`; pilot with named employees |
| 4 | G3/G5 | `FTEC_META_HUMAN_AGENT_TAG_APPROVED=true` only after Meta approves the tag |
| 5 | G6 | `FTEC_META_LEADS_RETRIEVAL_APPROVED=true`; retry held Lead Ads submissions from the Marketing page |
| 6 | G8 | `FTEC_MESSAGING_AUTOMATION_SECRET` (and `…_URL` if the outbox is wanted), only with the bot owner's agreement (OC-2) |
| 7 | B025/B046 | `FTEC_MESSAGING_ERASURE_ENABLED=true`; `FTEC_MESSAGING_MESSAGE_RETENTION_DAYS` / `FTEC_MESSAGING_RAW_PAYLOAD_RETENTION_DAYS` = the decided periods |

### 2.4 Emergency stop (any time, no deployment)
In order of reach:
1. `FTEC_MESSAGING_LIVE_SENDING=false`: nothing is sent; queued replies wait.
2. `FTEC_MESSAGING_WEBHOOKS_ENABLED=false`: the endpoints answer 404 and Meta retries for a limited period.
3. `FTEC_MESSAGING_PROVIDER=disabled`, or clear `FTEC_MESSAGING_ACTIVATION_APPROVAL`: everything live closes.

Restart the processes after changing variables. History is kept, and webhook events Meta re-delivers later are deduplicated.

## Part 3 — Operating notes
- **Data-deletion requests.** Super Admins review them on Administration → Integration health → Data deletion requests. Meta sends an app-scoped id, so the person is identified manually. A request is either completed with a note (no data held), or completed by erasing from the conversation's side panel once erasure is enabled.
- **Retention.** Retention runs nightly in `messaging-purge-payloads`. It redacts content in place (no row is deleted) and is audited (`messaging.retention_applied`).
- **Health.** An account is shown `failing` only for its own failed events (since 2026-12-29). `stale` means no event for 24 hours while receiving is enabled.
- **Real time.** Live hints need the production Redis channel layer. Without it, the inbox falls back to polling.
