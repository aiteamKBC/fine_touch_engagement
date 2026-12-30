# Omnichannel CRM — Meta setup requirements and activation checklist

Governing: [B045](../../BRDs/B045-omnichannel-conversations-and-unified-inbox.md), [B046](../../BRDs/B046-social-identity-consent-and-messaging-privacy.md), [B047](../../BRDs/B047-meta-lead-ads-campaign-attribution-and-marketing-analytics.md), [B048](../../BRDs/B048-conversation-automation-existing-bots-and-ai-assistance.md) · [T033](../../TDR/T033-meta-integration-boundary.md), [T034](../../TDR/T034-conversation-and-message-data-model.md), [T035](../../TDR/T035-conversation-routing-presence-capacity-and-real-time.md), [T036](../../TDR/T036-attribution-and-marketing-data.md). Related open BRDs: B016, B017, B025, B026, B028, B029, B032, B033; T012, T013. Schema: [schema/omnichannel-messaging.md](../schema/omnichannel-messaging.md). API: [API_CONTRACTS.md §12](../API_CONTRACTS.md).

Last updated: 2026-12-29 (owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29).

**Status: requirements list only. Nothing in this document is approved for activation.** The owner prompt of 2026-12-29 authorises documentation and local implementation with mocked Meta events and synthetic data. It does **not** authorise any change to Meta business assets, apps, webhooks, permissions, credentials, the existing n8n WhatsApp chatbot, the external Meta Comment Bot, n8n workflows or conversation routing. Every step below needs a separate, recorded owner approval at its gate (§9). Every live switch in the application ships off (§8).

## 1. Purpose
This is the handover list of what the owner (or a person the owner designates) must complete on the Meta side before the Engagement Center can receive and send real Messenger, Facebook comment, Instagram and WhatsApp messages and retrieve Lead Ads data. It is written so the activation can be done step by step, with a stop and an approval at each gate.

Statements marked **(unconfirmed)** are not verified against current Meta documentation; they are collected in §11 and must be checked before activation. Meta changes products, permission names, API versions and prices often: every item must be re-verified against Meta's current developer documentation at the time of activation.

## 2. Business assets (decision OC-1)
| # | Requirement | Owner action | Notes |
|---|---|---|---|
| A1 | **Meta business portfolio** (Business Manager) that owns the Fine Touch Facebook Page, Instagram professional account, WhatsApp Business Account (WABA) and ad account | Confirm which portfolio owns each asset today; record the portfolio ID (not a secret) | Assets owned by personal profiles or by an agency portfolio must be moved or shared to the business portfolio first |
| A2 | **Business verification** of the portfolio | Complete verification with company documents | Required for Advanced Access, App Review of most permissions, WhatsApp messaging limits and display name approval |
| A3 | Facebook **Page** | Identify the Page(s) to connect; Page ID is recorded as `ChannelAccount.external_id` (platform `facebook`) | One channel account per Page |
| A4 | **Instagram professional account** linked to the Page (or used with Instagram Login, §4) | Confirm the account is Business/Creator and linked; record the Instagram account ID | Platform `instagram` |
| A5 | **WhatsApp Business Account** and **phone number(s)** | Decide which number the CRM uses (§5); record the WABA ID (`business_account_id`) and `phone_number_id` (`external_id`) | Display name approval, quality rating and messaging limits apply |
| A6 | **Ad account** for Lead Ads and Insights | Record the ad account ID (for `AdInsightDaily.ad_account_id`) | Needed only for B047 |
| A7 | **System user** in the portfolio for the CRM | Create a system user with access to only the assets above; generate tokens per asset (§6) | Never a personal user token |
| A8 | **Privacy policy URL** (public, on the company website) describing messaging, lead and CRM processing | Publish or update the policy; record the URL in the app settings | Required by App Review; content depends on B016/B025/consent decisions (OC-3, OC-4, OC-7) |
| A9 | **Data deletion callback URL** | Configure `https://<production host>/api/v1/messaging/webhooks/meta/data-deletion/` | The CRM answers with a status link `https://<FTEC_APP_BASE_URL>/data-deletion/<code>` (public status page). Requests are reviewed by a Super Admin; erasure stays off until `FTEC_MESSAGING_ERASURE_ENABLED` (B046/B025, OC-17) |
| A10 | **Terms of service URL** and app icon, business contact e-mail | Provide for app settings | — |

## 3. Application topology (decision OC-2)
- **A separate Meta app for the CRM.** The CRM uses its own **Business-type app**, owned by the Fine Touch business portfolio. It must **not** reuse, reconfigure or take over the app(s) used by the existing n8n WhatsApp chatbot or by the external Meta Comment Bot. Their apps, webhooks, tokens and routing stay unchanged unless the owner separately decides otherwise.
- **Why separate:** independent App Review, independent credentials and kill switches, no risk of breaking the existing bots, clear audit of which system sent what.
- **Coexistence with the existing bots (conversation routing):**
  | Channel | Meta mechanism | What the CRM does | Open point |
  |---|---|---|---|
  | Messenger | **Handover protocol** with app roles on the Page (one *primary receiver*, other apps *secondary*). The thread owner receives `messages`; other apps receive the same events on the **standby** channel. Control moves with pass/take/request thread control. | Stores standby events as observed (`observed_in_standby`), shows the thread as owned by another app (`thread_owner = other_app`), disables replies until an employee takes over (`take-over` / `release` endpoints). | Which app is primary (the bot or the CRM) — OC-2 |
  | Instagram messaging | Same handover protocol for Instagram (**(unconfirmed)** parity of every feature with Messenger) | Same | OC-2 |
  | Facebook / Instagram comments | Webhook `feed` / `comments` fields are delivered to every subscribed app; there is no thread-control for comments | Two apps could both reply publicly: the owner must decide which system answers comments (the Comment Bot, the CRM, or the CRM only after hand-off) | OC-2 |
  | WhatsApp | A phone number's webhooks go to the app subscribed to the WABA; **multi-app event fan-out is unconfirmed** (§11). There is no handover protocol on WhatsApp. | Option 1: CRM app replaces the bot's subscription (bot hands off through the automation API, B048). Option 2: bot remains the subscriber and forwards events/hand-offs to the CRM automation API (`handoff_requested`, `bot_message_recorded`). Option 3: a separate number for the CRM. | OC-2, §5 |
- **Coexistence with the WhatsApp Business app** (using the same number in the phone app and in the Cloud API) is available only through a **Meta Solution Partner's Embedded Signup** flow. It cannot be set up directly by the CRM app, and it has feature limits that must be checked at the time (**(unconfirmed)** current limits).
- n8n remains an **optional** automation layer, connected only through the CRM's signed APIs (B029 revised, B048); it never accesses the database.

## 4. Permissions per feature (decision OC-12)
All permissions need the app in **Live mode** and, for data of people without a role on the app, **Advanced Access** through **App Review** (plus business verification). Whether Advanced Access is required when the app serves only the business's own Page is **(unconfirmed)** (§11).

| Feature (BRD) | Permissions (Facebook Login for Business / system user) | Alternative (Instagram API with Instagram Login) | Notes |
|---|---|---|---|
| Messenger conversations (B045) | `pages_messaging`, `pages_manage_metadata` (subscribe Page to webhooks), `pages_read_engagement`, `business_management` | — | Human Agent tag is a separate App Review feature (below) |
| Facebook comments and private replies (B045) | `pages_read_engagement`, `pages_read_user_content`, `pages_manage_engagement`, `pages_manage_metadata`, `pages_messaging` (private replies) | — | Private reply on ad (dark post) comments **(unconfirmed)** |
| Instagram messaging (B045) | `instagram_basic`, `instagram_manage_messages`, `pages_manage_metadata`, `pages_show_list` as required by Meta at the time | `instagram_business_basic`, `instagram_business_manage_messages` | Choose one Instagram API variant at G1; the adapter must be configured for it |
| Instagram comments (B045) | `instagram_basic`, `instagram_manage_comments` | `instagram_business_basic`, `instagram_business_manage_comments` | — |
| WhatsApp messaging and templates (B045, B032) | `whatsapp_business_messaging`, `whatsapp_business_management`, `business_management` | — | Template creation and status updates use `whatsapp_business_management` |
| Lead Ads retrieval (B047) | `leads_retrieval`, `pages_manage_metadata`, `pages_read_engagement`, `pages_show_list`, `ads_read` (form/ad context), `business_management` | — | The CRM's flag `FTEC_META_LEADS_RETRIEVAL_APPROVED` stays off until approved |
| Ad Insights import (B047) | `ads_read`, `business_management` | — | Read only. No ad management permission is requested |
| Conversions API (not implemented) | Not requested | — | Decision OC-10 |

**App Review / Advanced Access items:**
1. Advanced Access for each permission above that the chosen gates need, with screencasts of the CRM using it (test users and synthetic data only).
2. **Human Agent tag** (`HUMAN_AGENT` message tag) for Messenger: lets a human reply up to 7 days after the customer's last message. The CRM flag `FTEC_META_HUMAN_AGENT_TAG_APPROVED` stays off until approved. Availability for Instagram **(unconfirmed)**.
3. Business verification (A2) completed first.
4. Data use checkup and the annual re-certification that Meta requires afterwards.

## 5. WhatsApp number and WABA decisions (decisions OC-1, OC-2, OC-6, OC-13)
- Which number: the existing chatbot number, a new dedicated CRM number, or both. Moving a number registered in the WhatsApp Business app to the Cloud API removes it from the phone app unless coexistence (§3) is used.
- Who owns the WABA: the Fine Touch portfolio (required); a Solution Partner only if Embedded Signup or coexistence is chosen.
- Display name and its approval; two-step verification PIN of the number (a secret held by the owner, never in the CRM).
- Message templates (utility, marketing, authentication): which templates, languages (Arabic, English) and who approves their text (OC-13). The CRM only records templates (`MessageTemplate`); it does not create them at Meta in this phase.
- **Pricing:** WhatsApp is charged per delivered template message by category and recipient country, with free-form service replies inside the customer service window. Meta announced pricing changes taking effect on **2026-10-01**; the exact rules and rates **must be confirmed on Meta's current pricing page** before activation and costed under B017 (OC-6). This document states no rate.

## 6. Webhooks and secrets (T033)
**Callback URL** (one for all objects): `https://<production host>/api/v1/messaging/webhooks/meta/`.
- `GET` verification: Meta sends `hub.mode=subscribe`, `hub.verify_token`, `hub.challenge`. The CRM answers 200 with the challenge only when intake is enabled and the token matches (constant-time comparison); otherwise 403, or 404 while disabled.
- `POST` events: signed with `X-Hub-Signature-256: sha256=<hex>` (HMAC-SHA256 of the raw body with the app secret). The CRM verifies it before storing, rejects bodies over 1 MiB, stores the raw event, deduplicates and answers 200 quickly; processing happens afterwards with retries.

**Webhook fields per object** (subscribe only what the approved gates need):
| Object | Fields |
|---|---|
| `page` | `messages`, `messaging_postbacks`, `message_deliveries`, `message_reads`, `messaging_referrals`, `messaging_handovers`, `standby`, `feed`, `mention`, `leadgen` |
| `instagram` | `messages`, `comments`, `mentions`, `story_insights` (optional) |
| `whatsapp_business_account` | `messages`, `message_template_status_update` |

The Page must also be subscribed to the app (`subscribed_apps`, needs `pages_manage_metadata`); the WABA must be subscribed to the app for WhatsApp.

**Secrets** (server secret store only; never in Git, the database, logs, tickets or this document):
| Secret | Setting | Notes |
|---|---|---|
| App secret | `FTEC_META_APP_SECRET` | Verifies `X-Hub-Signature-256` and the signed request of the data-deletion callback |
| Verify token | `FTEC_META_WEBHOOK_VERIFY_TOKEN` | Random value chosen by the owner, entered in the app dashboard and the server |
| Access tokens | `FTEC_META_TOKEN_<REF>` | One system-user token per asset. The channel account stores only `credential_ref` (`<REF>`, a slug); the adapter reads the environment variable at call time. The API and screens show only "configured: yes/no". Token lifetime and expiry of system-user tokens **(unconfirmed)**: plan rotation |
| Automation secret | `FTEC_MESSAGING_AUTOMATION_SECRET` | Only if n8n is connected (G8) |

## 7. Platform rules the CRM enforces (from the implementation design)
| Rule | Value in the CRM |
|---|---|
| Standard customer service window | 24 hours after the customer's last inbound message (all channels) |
| Messenger Human Agent tag | Up to 7 days, only when `FTEC_META_HUMAN_AGENT_TAG_APPROVED` is on; Instagram availability (unconfirmed) |
| Click-to-message ad referral | Free-form window counted as 7 days for Messenger/Instagram (documented, configurable constant; confirm at activation) |
| WhatsApp outside 24 hours | Approved template only; marketing templates need marketing consent, utility templates need order-update or service consent (B046) |
| Private reply to a comment | Once per comment, within 7 days of the comment |
| Instagram story media | Never stored (`not_stored_policy`) |
| Other media | Not stored while media storage is disabled (T012, OC-5); metadata only |
| Text limits | Messenger 2,000 characters; Instagram DM 1,000 bytes (UTF-8); WhatsApp 4,096 characters; Facebook comment 8,000; Instagram comment 2,200; private reply = the DM limit of the platform |
| Autonomous AI sending | Never (B048) |

## 8. Settings that stay off until their gate
| Setting | Default | Turned on at |
|---|---|---|
| `FTEC_MESSAGING_PROVIDER` | `disabled` (`simulated` refused outside the test environment) | `meta` at G4 |
| `FTEC_MESSAGING_WEBHOOKS_ENABLED` | `false` | G4 |
| `FTEC_META_APP_SECRET`, `FTEC_META_WEBHOOK_VERIFY_TOKEN` | unset | G4 |
| `FTEC_META_APP_ID` | `""` | G2: set to the CRM app's id so the CRM's own Messenger/Instagram echoes are skipped (other apps' echoes, such as the bots', are recorded as automation messages) |
| `FTEC_META_GRAPH_VERSION` | `v27.0` | Confirm it is a current, supported Graph API version at G2 and at each later gate |
| `FTEC_META_TOKEN_<REF>` | unset | G4 (read), G5 (send) |
| `ChannelAccount.status` / `receive_enabled` / `sending_enabled` | `disabled` / `false` / `false` | G4 receive, G5 send (per account) |
| `FTEC_MESSAGING_LIVE_SENDING` | `false` (global kill switch) | G5 |
| `FTEC_META_HUMAN_AGENT_TAG_APPROVED` | `false` | After the tag is approved in G3 |
| `FTEC_META_LEADS_RETRIEVAL_APPROVED` | `false` | G6 |
| `FTEC_MESSAGING_AUTOMATION_SECRET`, `FTEC_MESSAGING_AUTOMATION_URL` | empty | G8 |
| `FTEC_MESSAGING_AI_ENGINE` | `disabled` (`simulated` refused outside the test environment) | No external engine; B026/T013 (OC-11) |
| `FTEC_MESSAGING_MEDIA_STORAGE` | `disabled` (only value) | T012 decision (OC-5) |
| `FTEC_MESSAGING_RAW_PAYLOAD_RETENTION_DAYS` | `0` (keep; pending B025) | B025 decision (OC-4) |
| `FTEC_MESSAGING_ACTIVATION_APPROVAL` (2026-12-29) | unset: outside `test` the Meta provider, webhooks, deletion callback and automation stay closed whatever the switches above say; `manage.py check` reports `messaging.E001` if `meta` is chosen without it | G4: set to the reference of the owner's written activation approval |
| `FTEC_MESSAGING_ERASURE_ENABLED` (2026-12-29) | `false` | B046/B025 decision (OC-4, OC-17) |
| `FTEC_MESSAGING_MESSAGE_RETENTION_DAYS` (2026-12-29) | `0` (keep) | B025 decision (OC-4) |
| `FTEC_MESSAGING_AUTO_ASSIGN`, `FTEC_MESSAGING_MAX_OPEN_PER_AGENT`, `FTEC_MESSAGING_FIRST_RESPONSE_TARGET_MINUTES`, `FTEC_MESSAGING_ATTRIBUTION_WINDOW_DAYS` | `true`, 25, 15, 30 | Interim operating values; confirm with OC-9 and OC-15 |

Migrations `leads.0005`, `messaging.0001`, `messaging.0002` and `messaging.0003` are prepared and were validated on an isolated database on 2026-12-29. They are not applied. Applying them is itself an owner-approved step (ENVIRONMENTS §4) and precedes G4. Step-by-step deployment, verification and rollback: [omnichannel-release-runbook.md](./omnichannel-release-runbook.md).

## 9. Activation checklist (an owner approval is required at every gate)
Each gate ends with a written owner approval (date and source) recorded in the governing BRD/TDR. A gate never starts before the previous one is approved. Any gate can be rolled back by switching its settings off (§8).

| Gate | Steps | Exit evidence | Owner approval needed for |
|---|---|---|---|
| **G0 — Decisions** | Decide OC-1 to OC-15 that the next gates depend on: assets and access, bot coexistence and routing, B016 cross-border transfer and PDPL basis, B025 retention, consent model, linking policy, service targets and hours, budget, AI scope, App Review scope, templates; reconcile the real-customer-data governance drift (OC-14) | Decisions recorded in B016, B017, B025, B026, B028, B032, B033, B045–B048 | The decisions themselves |
| **G1 — Meta assets** | §2 A1–A10: portfolio, verification, Page, Instagram account, WABA and number (§5), ad account, system user, privacy policy, deletion URL | Asset IDs recorded (no secrets); verification complete | Changing any Meta asset; publishing the privacy policy |
| **G2 — CRM app in development mode** | Create the separate Business-type app owned by the portfolio; add products (Messenger, Instagram, WhatsApp, Webhooks); request Standard Access permissions; confirm `FTEC_META_GRAPH_VERSION`; test only with app-role test users and synthetic content; no subscription of real assets to the CRM app | App exists; existing bot apps untouched | Creating the app; any credential creation |
| **G3 — App Review** | Submit Advanced Access for the permissions of §4 needed by G4–G7, the Human Agent tag, and data handling answers; screencasts with test users | Approvals per permission | Submission content (OC-12) |
| **G4 — Staging intake (receive only)** | Apply the prepared migrations on the approved target; record the owner's approval in `FTEC_MESSAGING_ACTIVATION_APPROVAL`; set app secret and verify token; `FTEC_MESSAGING_PROVIDER=meta`, `FTEC_MESSAGING_WEBHOOKS_ENABLED=true`; subscribe the callback URL and the §6 fields; enable `receive_enabled` per account; **sending stays off** (`FTEC_MESSAGING_LIVE_SENDING=false`) | Signed events stored and processed; health page `ok`; no outbound message | Migration application; webhook subscription; first real personal data (B016/B025 must be decided) |
| **G5 — Limited sending** | Set tokens; enable `sending_enabled` on one account; `FTEC_MESSAGING_LIVE_SENDING=true`; pilot with named employees; monitor failures and quality rating | Delivery statuses received; no policy violation | Live sending and the pilot scope |
| **G6 — Lead Ads** | Subscribe `leadgen`; grant the CRM app CRM access to the Page's leads (Leads Access Manager); `FTEC_META_LEADS_RETRIEVAL_APPROVED=true`; retry held submissions | Submissions become opportunities | Lead data retrieval and retention (OC-4) |
| **G7 — Analytics import** | Insights import with `ads_read` (read only); confirm the attribution window and model (OC-15) | Campaign report reconciles with Ads Manager | Import and report definitions |
| **G8 — Automation / n8n** | Set `FTEC_MESSAGING_AUTOMATION_SECRET` (and URL if the outbox is wanted); connect the n8n workflow through the signed automation API only; agree hand-off rules with the bot owner | Hand-off and bot-message events recorded | Any change to the existing n8n workflows or bots (OC-2) |
| **G9 — Production** | Production deployment of the release; checklist of G4–G8 repeated on production; monitoring and rotation plan; staff training | Owner sign-off | Production deployment |

## 10. Mapping of Meta requirements to open decisions
| Decision | Meta requirement it unblocks |
|---|---|
| OC-1 Meta assets and access | §2 A1–A7, §5 number/WABA, system user |
| OC-2 Existing bot ownership and coexistence | §3 app roles, primary receiver, comment ownership, WhatsApp subscription, Embedded Signup coexistence |
| OC-3 B016 cross-border transfer / PDPL | All gates from G4 (personal data leaves Egypt through Meta and enters the CRM) |
| OC-4 B025 retention of messages, media, raw payloads, lead data | `FTEC_MESSAGING_RAW_PAYLOAD_RETENTION_DAYS`, lead retention, privacy policy text |
| OC-5 T012 media storage | `FTEC_MESSAGING_MEDIA_STORAGE`; whether attachments are downloaded |
| OC-6 B017 budget | WhatsApp template charges, Solution Partner fees, hosting of the public callback |
| OC-7 Consent model | Template sending outside 24 h, marketing opt-in, privacy policy |
| OC-8 Linking policy | Automatic phone match vs staff confirmation for social identities |
| OC-9 Service targets and hours (B033) | First-response target, after-hours replies, Human Agent tag use |
| OC-10 Conversion events to Meta | Conversions API (not implemented; no permission requested) |
| OC-11 AI scope for chats (B026) | Any AI engine; WhatsApp AI provider policy clause (§11) |
| OC-12 App Review submission | §4 permissions and the Human Agent tag |
| OC-13 Order notifications and templates (B032) | Template list, categories and languages |
| OC-14 Governance drift on real customer data | Precondition of G4 (documents still say "no real customer data until B016/B025" while production already holds real customer data) |
| OC-15 Attribution window and model | G7 report definitions, `FTEC_MESSAGING_ATTRIBUTION_WINDOW_DAYS` |

## 11. Unconfirmed in Meta documentation (verify before activation)
These points come from the implementation design and an earlier assessment. They were **not** verified against current Meta documentation and must be confirmed (with the date and source recorded) before the gate that depends on them.
1. Whether **Advanced Access** (and full App Review) is required when the app serves only the business's own Page and assets, or whether Standard Access with role holders is enough.
2. Availability of the **Human Agent tag on Instagram** messaging (and its 7-day window there).
3. **Lead Ads data retention**: whether lead data can be retrieved only for 90 days after submission.
4. **Multi-app WhatsApp event fan-out**: whether more than one app can receive webhook events for the same WhatsApp number/WABA (affects bot coexistence, §3).
5. **System user token lifetime**: whether system-user access tokens expire and the required rotation.
6. **Local data storage for Egypt**: whether Meta offers local storage or processing in Egypt (none expected; treat Meta processing as a cross-border transfer under B016).
7. The **effective date of the WhatsApp Business policy clause on AI providers / general-purpose chatbots** and how it applies to AI-assisted (human-sent) replies.
8. Whether **private replies** work on comments on Facebook **ad (dark) posts**.
9. Current Graph API version (`FTEC_META_GRAPH_VERSION` default `v27.0`), current permission names for both Instagram API variants, and the WhatsApp pricing rules from 2026-10-01 (§5).

## 12. Revision history
| Date | Change | Source |
|---|---|---|
| 2026-12-29 | Created: setup requirements, permissions, webhook fields, secrets, coexistence, activation gates G0–G9, unconfirmed items. Nothing activated or approved for activation | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 |
