# Omnichannel conversations, messages, identities and marketing data (B045–B048 / T033–T036)

**Status: 🟢 applied to the central CRM database on 2026-12-30** (owner prompt "B045–B049 — Approved Production Release"; tables empty, every live switch off; prepared 2026-12-29) (migration files exist in `backend/apps/messaging/migrations/` and `backend/apps/leads/migrations/`).
- Source: owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 ([B045](../../BRDs/B045-omnichannel-conversations-and-unified-inbox.md), [B046](../../BRDs/B046-social-identity-consent-and-messaging-privacy.md), [B047](../../BRDs/B047-meta-lead-ads-campaign-attribution-and-marketing-analytics.md), [B048](../../BRDs/B048-conversation-automation-existing-bots-and-ai-assistance.md); [T033](../../TDR/T033-meta-integration-boundary.md), [T034](../../TDR/T034-conversation-and-message-data-model.md), [T035](../../TDR/T035-conversation-routing-presence-capacity-and-real-time.md), [T036](../../TDR/T036-attribution-and-marketing-data.md)).
- Related: [B042](../../BRDs/B042-customer-identity-lifecycle-reconciliation-and-merge.md)/[T030](../../TDR/T030-customer-identity-lifecycle-and-merge-architecture.md) (platform identities, interaction history), [B043](../../BRDs/B043-unified-sales-workspace.md)/[T031](../../TDR/T031-unified-sales-workspace-architecture.md) (workspace handoff), [B044](../../BRDs/B044-business-workflow-optimisation-and-interface-redesign.md)/[T032](../../TDR/T032-work-views-navigation-and-presentation-architecture.md) (work views).
- Supersedes the blocked WhatsApp-only proposal [messaging.md](./messaging.md) (kept for decision history).
- **Validated 2026-12-29 on a disposable isolated PostgreSQL 18.7 database** (owner-approved, synthetic data only; [validation report](../integration/omnichannel-validation-report.md)): forward from empty, rollback and re-apply of all four migrations, and a compatibility run on a production-like pre-omnichannel state with synthetic CRM data (existing rows byte-identical after applying). The SQL has **not** been executed on the shared/production database; applying it there needs owner authorisation and the guarded procedure (ENVIRONMENTS §4).
- No live integration exists: every table is filled only by mocked Meta events and synthetic data in local, offline tests. No real message, social profile, lead or advertising figure may be stored until the owner authorises live activation and the open decisions of B046 §8b (B016, B025, OC-14) are settled.

| # | Migration | Content | Depends on |
|---|---|---|---|
| 1 | `messaging.0001_initial` | All `messaging_*` tables below (schema `public`), their constraints and indexes; the unmanaged permission holder `MessagingAccess` | Declared: `crm.0010`, `leads.0005`, `business.0008` (interaction history), `orders.0003` (workspace link) and the user model |
| 2 | `messaging.0002_integrity_and_seed` | No-delete triggers on all sixteen `messaging_*` tables; append-only triggers on notes, events, links, consent records and AI suggestions; the message update guard (only delivery, media, error and attempt columns change; the provider message id may be set once); the `WebhookEvent` guard (never deleted; only processing columns change; `payload` may only be blanked by the retention purge); permission seed: `agent` → `handle_conversations`; `super_admin` → all five permissions | `messaging.0001`, `accounts.0003` (roles) |
| 3 | `messaging.0003_privacy_erasure` (added 2026-12-29, validation) | Adds `redacted_at` to messages, notes and AI suggestions, `erased_at` to contacts, and `handled_by_id`, `completed_at`, `contacts_erased` to data-deletion requests. Replaces `messaging_message_guard` and `messaging_append_only` so that **only** inside a transaction with the transaction-local flag `messaging.redaction = 'on'` may the content columns be redacted (message `body`, `media_caption`, `template_params`, `media_provider_id`; note `body`; suggestion `content`), and only with `redacted_at` set. Outside the flag nothing changes from 0002, and `redacted_at` cannot be written. No row is ever deleted. Reverse restores the 0002 functions and triggers | `messaging.0002` |
| 4 | `leads.0005_social_channels` | Adds `facebook`, `instagram` and `meta_lead_ad` to the opportunity source channels (`leads.vocabulary.CHANNELS`) and re-creates the database CHECK constraint with the extended list (drop and re-create in one transaction) | `leads.0004` |

**Order and scope:**
- Apply after the B042 and B043 migrations (`crm.0010`, `business.0008`, `business.0009`, `unified.0006`, then `orders.0003`), then `leads.0005`, `messaging.0001`, `messaging.0002`, `messaging.0003`.
- The migrations are additive. **The `crm`, `business`, `unified`, `orders`, `sales_history`, `sync` and mirror schemas are unchanged.** No existing row is written, except the permission seed (`auth_permission`, `auth_group_permissions`) and the re-created `leads` CHECK constraint (existing values stay valid).
- Until `messaging.0001` is applied, the application detects the missing tables (`messaging.selectors.available()`) and the work views, handover and workspace link simply omit conversations.

## ERD

```mermaid
erDiagram
  CHANNEL_ACCOUNT ||--o{ CONTACT : "scoped identities [PREP T034]"
  CHANNEL_ACCOUNT ||--o{ CONVERSATION : "threads [PREP T034]"
  CUSTOMER |o--o{ CONTACT : "linked customer [PREP B046]"
  CONTACT ||--o{ CONVERSATION : "with [PREP T034]"
  CONVERSATION ||--o{ MESSAGE : "contains [PREP T034]"
  MESSAGE |o--o{ MESSAGE : "reply_to / private_reply_for [PREP]"
  MESSAGE_TEMPLATE |o--o{ MESSAGE : "template [PREP]"
  CONVERSATION ||--o{ CONVERSATION_NOTE : "notes [PREP]"
  CONVERSATION ||--o{ CONVERSATION_EVENT : "history [PREP T035]"
  CONVERSATION ||--o{ CONVERSATION_LINK : "documents [PREP B045]"
  CONVERSATION ||--o{ AI_SUGGESTION : "assist [PREP B048]"
  CONVERSATION |o--o{ AUTOMATION_DELIVERY : "outbox [PREP B048]"
  ATTRIBUTION |o--o{ CONVERSATION : "referral [PREP T036]"
  CONTACT |o--o{ CONSENT_RECORD : "consent [PREP B046]"
  CUSTOMER |o--o{ CONSENT_RECORD : "consent [PREP B046]"
  CHANNEL_ACCOUNT ||--o{ MESSAGE_TEMPLATE : "WhatsApp templates [PREP]"
  CHANNEL_ACCOUNT ||--o{ LEAD_AD_SUBMISSION : "Page leads [PREP B047]"
  LEAD_AD_SUBMISSION |o--o| ATTRIBUTION : "source [PREP T036]"
  OPPORTUNITY |o--o{ LEAD_AD_SUBMISSION : "opened [PREP B047]"
  OPPORTUNITY |o--o{ ATTRIBUTION : "attributed [PREP T036]"
  USER |o--o{ CONVERSATION : "assigned_to [PREP T035]"
  USER |o--o{ MESSAGE : "sender_user [PREP]"

  CHANNEL_ACCOUNT { uuid id PK
    varchar platform
    varchar external_id }
  CONTACT { uuid id PK
    uuid channel_account_id FK
    varchar scoped_id
    uuid customer_id FK }
  CONVERSATION { uuid id PK
    varchar channel
    varchar thread_key
    uuid assigned_to_id FK }
  MESSAGE { uuid id PK
    uuid conversation_id FK
    varchar provider_message_id
    varchar delivery_status }
  WEBHOOK_EVENT { uuid id PK
    varchar dedupe_key UK }
  LEAD_AD_SUBMISSION { uuid id PK
    varchar leadgen_id UK }
  ATTRIBUTION { uuid id PK
    varchar source }
  AD_INSIGHT_DAILY { uuid id PK
    date day
    varchar ad_id }
  DATA_DELETION_REQUEST { uuid id PK
    varchar confirmation_code UK }
```

`WebhookEvent`, `AdInsightDaily` and `DataDeletionRequest` stand alone (no foreign keys). `CUSTOMER` is `crm.customer`; `OPPORTUNITY` is `leads_opportunity`; `USER` is `accounts_user`.

## Common conventions
- Primary keys: uuid (UUIDv7, generated by the application) unless noted.
- Foreign keys: `PROTECT`. Timestamps: `timestamptz`, `created_at` default now (database.md §12).
- Vocabulary columns are `varchar` with a CHECK constraint naming the allowed values (`messaging_<table>_<column>_valid`).
- Optimistic concurrency: tables with a `version` integer reject a stale `version` in the service (409 `record_changed`).
- No access token, app secret, verify token or automation secret is ever stored in a table (T033).

## Vocabulary summary (`apps/messaging/vocabulary.py`)
| Name | Values |
|---|---|
| Platforms | `facebook`, `instagram`, `whatsapp` (equal to the `crm` communication platform codes, B042) |
| Channels (conversation) → platform, interaction channel | `messenger` → facebook, `facebook_messenger` · `facebook_comment` → facebook, `facebook_comment` · `instagram_dm` → instagram, `instagram` · `instagram_comment` → instagram, `instagram` · `whatsapp` → whatsapp, `whatsapp` |
| Conversation statuses | `open`, `pending` (waiting for the customer), `closed` |
| Thread owners | `crm`, `other_app` (another app, for example an existing bot, controls the thread; the CRM observes) |
| Message directions | `inbound`, `outbound` |
| Message kinds | `text`, `image`, `audio`, `voice`, `video`, `document`, `sticker`, `location`, `contacts`, `story_mention`, `story_reply`, `comment`, `reaction`, `template`, `unsupported` |
| Outbound modes | `reply`, `human_agent`, `template`, `comment_reply`, `private_reply` |
| Delivery statuses (rank) | `queued` 0, `sent` 1, `delivered` 2, `read` 3; `failed` terminal except an explicit retry |
| Media states | `none`, `pending`, `stored`, `not_stored` (storage disabled), `not_stored_policy` (Instagram story media; never stored), `expired`, `failed` |
| Identity states | `unlinked`, `linked`, `needs_review` |
| Link methods | `phone_match`, `staff_confirmed`, `created_from_conversation`, `lead_form` |
| Consent purposes / states / sources | `service_messages`, `order_updates`, `marketing` / `granted`, `withdrawn` / `customer_message`, `staff_recorded`, `lead_form`, `website` |
| Link kinds | `opportunity`, `quotation`, `reservation`, `order`, `case` |
| Lead states | `received`, `awaiting_retrieval`, `retrieval_not_approved`, `awaiting_assignment`, `processed`, `failed`, `duplicate` |
| Attribution sources | `lead_ad`, `click_to_message_ad`, `ad_comment`, `organic_message`, `organic_comment` |
| Template categories / states | `utility`, `marketing`, `authentication` / `approved`, `pending`, `rejected`, `paused`, `disabled` |
| Account states | `disabled` (default), `active`, `paused` |
| Event states | `received`, `processed`, `ignored`, `failed` |
| AI kinds | `summary`, `classification`, `suggested_reply` |

Text limits and messaging windows are application constants (T034 §policy, B045): Messenger 2,000 characters, Instagram direct 1,000 UTF-8 bytes, WhatsApp 4,096 characters, Facebook comment 8,000, Instagram comment 2,200; private reply = the platform's direct-message limit.

## 1. `MessagingAccess` (unmanaged; permissions only)
No table (Django model with `managed = False`, `db_table = "messaging_access_unused"`, never created or queried). Declares the permissions `messaging.view_all_conversations`, `messaging.handle_conversations`, `messaging.assign_conversations`, `messaging.manage_channels`, `messaging.view_marketing`. Seeded by `messaging.0002`: Agent → `handle_conversations`; Super Admin → all five.

## 2. `messaging_channel_account`
A registered Facebook Page, Instagram professional account or WhatsApp phone number. Everything is off by default.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `platform` | varchar(16) | Platforms |
| `external_id` | varchar(64) | Page ID, Instagram account ID or WhatsApp `phone_number_id` |
| `business_account_id` | varchar(64) | WhatsApp Business Account ID, otherwise `''` |
| `display_name` | varchar(120) | |
| `status` | varchar(16) | Account states, default `disabled` |
| `receive_enabled` | boolean | default false; events for an account with false are kept as `ignored` |
| `sending_enabled` | boolean | default false; has no effect while `FTEC_MESSAGING_LIVE_SENDING` is off |
| `credential_ref` | varchar(40) | Slug `[A-Z0-9_]`, default `''`. The adapter reads the secret `FTEC_META_TOKEN_<CREDENTIAL_REF>` from the environment at call time; the token is never stored |
| `last_event_at`, `last_error_at` | timestamptz, nullable | |
| `last_error_code` | varchar(64) | Code only, no personal data |
| `health_state` | varchar(16) | `unknown`, `ok`, `stale`, `failing` |
| `version` | integer | |
| `created_at`, `updated_at` | timestamptz | |

**Constraints:** `messaging_account_unique` unique `(platform, external_id)`; vocabulary checks; `messaging_account_credential_ref_format`.

## 3. `messaging_webhook_event` (raw event store)
Every accepted inbound delivery (Meta webhooks and signed automation events), stored before processing (T033).

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `source` | varchar(16) | `meta` or `automation` |
| `object_type` | varchar(40) | `page`, `instagram`, `whatsapp_business_account`, automation event type |
| `dedupe_key` | varchar(64) | SHA-256 of the raw body (Meta) or `event_id` (automation) |
| `received_at` | timestamptz | |
| `payload` | jsonb | The raw payload; blanked to `{}` by the retention purge (`FTEC_MESSAGING_RAW_PAYLOAD_RETENTION_DAYS`, 0 = keep, pending B025) |
| `status` | varchar(16) | Event states |
| `attempts` | smallint | max 6 |
| `next_attempt_at` | timestamptz, nullable | Backoff 1, 5, 15, 60, 240 minutes |
| `last_error` | varchar(64) | Error code only (for example `unknown_account`), never personal data |
| `processed_at` | timestamptz, nullable | |
| `item_count` | smallint | Normalised items found |

**Constraints:** `messaging_webhook_dedupe_unique` unique `dedupe_key`; vocabulary checks. **Indexes:** `(status, next_attempt_at)` (retry), `(received_at)`.
**Trigger (`messaging.0002`):** `messaging_webhook_event_guard`: no DELETE; UPDATE may change only `status`, `attempts`, `next_attempt_at`, `last_error`, `processed_at`, `item_count`, and `payload` only to `'{}'`.

## 4. `messaging_contact` (platform identity)
One person as seen by one channel account (page- or account-scoped identity).

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `channel_account_id` | FK `messaging_channel_account` | |
| `platform` | varchar(16) | |
| `scoped_id` | varchar(128) | PSID, IGSID, WhatsApp `wa_id` or business-scoped user id (BSUID) |
| `phone_e164` | varchar(16) | `''` when absent (WhatsApp username or BSUID only; Messenger and Instagram never supply one) |
| `username`, `display_name` | varchar(120) | As provided by the platform |
| `customer_id` | uuid, FK `crm.customer`, nullable | Linked customer (read through merges) |
| `identity_state` | varchar(16) | Identity states |
| `link_method` | varchar(32) | Link methods or `''` |
| `linked_by_id` | FK `accounts_user`, nullable | |
| `linked_at` | timestamptz, nullable | |
| `version` | integer | |
| `created_at` | timestamptz | |

**Constraints:** `messaging_contact_unique` unique `(channel_account, scoped_id)`; `messaging_contact_linked_has_customer` (`identity_state = 'linked'` ⇔ `customer_id` not null); E.164 check when not empty. **Index:** `(customer_id)`.
The platform identity written to B042 records is `"{account.external_id}:{scoped_id}"`.

## 5. `messaging_conversation`
One thread: a direct-message conversation with a contact, or one root comment thread under a post.

| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `channel` | varchar(24) | Channels |
| `channel_account_id` | FK | |
| `contact_id` | FK `messaging_contact` | |
| `thread_key` | varchar(128) | Scoped id for direct messages; root comment id for comment threads |
| `post_id` | varchar(128) | Comment threads |
| `post_permalink` | varchar(500) | |
| `status` | varchar(16) | Conversation statuses |
| `thread_owner` | varchar(16) | `crm` or `other_app` |
| `assigned_to_id` | FK `accounts_user`, nullable | |
| `assigned_at` | timestamptz, nullable | |
| `cycle` | integer | 1, incremented on every reopen |
| `cycle_opened_at` | timestamptz | |
| `first_response_at` | timestamptz, nullable | Current cycle |
| `last_inbound_at`, `last_outbound_at`, `last_message_at` | timestamptz, nullable | |
| `last_message_preview` | varchar(140) | Shown in the inbox list only |
| `awaiting_reply` | boolean | |
| `referral_attribution_id` | FK `messaging_attribution`, nullable | |
| `window_basis` | varchar(20) | `standard` or `click_to_message` |
| `closed_at` | timestamptz, nullable | |
| `version` | integer | |
| `created_at`, `updated_at` | timestamptz | |

**Constraints:** `messaging_conversation_unique` unique `(channel_account, channel, thread_key)`; vocabulary checks; `messaging_conversation_closed_at` (`status = 'closed'` ⇔ `closed_at` not null). **Indexes:** `(assigned_to, status)`, `(status, last_message_at)`, `(contact)`.

## 6. `messaging_message`
| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `conversation_id` | FK | |
| `channel_account_id` | FK | Denormalised for the provider-id uniqueness |
| `direction`, `kind` | varchar | |
| `body` | text (≤ 8,000) | Message text; never copied to business interactions or audit |
| `provider_message_id` | varchar(255) | `mid` / `wamid` / comment id; `''` until accepted; set once |
| `occurred_at` | timestamptz | Provider time |
| `sender_user_id` | FK `accounts_user`, nullable | Staff sender |
| `sent_by_automation` | boolean | Recorded bot message (B048) |
| `mode` | varchar(20) | Outbound mode or `''` |
| `template_id` | FK `messaging_message_template`, nullable | |
| `template_params` | jsonb | default `[]` |
| `reply_to_id` | FK self, nullable | |
| `private_reply_for_id` | FK self, nullable | The comment answered privately |
| `delivery_status` | varchar(16) | Outbound only; `''` for inbound |
| `delivery_updated_at` | timestamptz, nullable | |
| `error_code` | varchar(64), `error_title` varchar(200) | Sanitised provider error |
| `attempts` | smallint | |
| `request_key` | varchar(64) | `''` or unique per sender (idempotent send). Any client key up to 64 characters (not a UUID) |
| `media_state` | varchar(24) | Media states |
| `media_mime` | varchar(100), `media_provider_id` varchar(255), `media_size` integer nullable, `media_caption` varchar(1024) | Metadata only; no file is stored |
| `observed_in_standby` | boolean | Seen while another app owned the thread |
| `created_at` | timestamptz | |

**Constraints:**
- `messaging_message_provider_unique`: unique `(channel_account, provider_message_id)` WHERE `provider_message_id <> ''` (idempotent intake);
- `messaging_message_private_reply_once`: unique `private_reply_for` WHERE not null (one private reply per comment);
- `messaging_message_request_unique`: unique `(sender_user, request_key)` WHERE `request_key <> ''`;
- direction/status consistency: inbound ⇒ `delivery_status = ''`.

**Indexes:** `(conversation, occurred_at)` (timeline), `(delivery_status, created_at)` WHERE `delivery_status IN ('queued','failed')` (retry).
**Triggers** (`messaging.0002`): `messaging_message_no_delete`; `messaging_message_update_guard`: UPDATE may change only `delivery_status`, `delivery_updated_at`, `error_code`, `error_title`, `attempts`, `media_state`, `media_mime`, `media_provider_id`, `media_size`, `media_caption`, and `provider_message_id` only from `''`. **`messaging.0003`:** column `redacted_at` (timestamptz, nullable). Under the redaction flag the content columns may also be blanked, and `redacted_at` is then required.

**Echoes (2026-12-29).** Messenger and Instagram echo events (`is_echo`) whose `app_id` equals `FTEC_META_APP_ID` are the CRM's own sends and are skipped before any processing, so a reply is never recorded twice. Echoes from other apps (for example the existing bots) are recorded as outbound messages with `sent_by_automation = true`. Open point: an echo that arrives before the send call has returned its provider id could still create a duplicate row while `FTEC_META_APP_ID` is unset.

## 7. `messaging_conversation_note` (append-only)
`id`, `conversation_id`, `author_id` (FK user), `body` varchar(2000), `redacted_at` (0003), `created_at`. Internal; never sent to the customer. Triggers: no delete, and no update except redacting `body` to `-` with `redacted_at` set, under the flag.

## 8. `messaging_conversation_event` (append-only)
| Column | Type | Notes |
|---|---|---|
| `id` | bigint PK (BigAutoField) | |
| `conversation_id` | FK | |
| `kind` | varchar(24) | `opened`, `reopened`, `assigned`, `transferred`, `unassigned`, `status_changed`, `customer_linked`, `thread_taken`, `thread_released`, `first_response`, `consent` |
| `actor_id` | FK user, nullable | null for system |
| `from_value`, `to_value` | varchar(64) | |
| `reason` | varchar(500) | Required for transfers and relinking |
| `seconds` | integer, nullable | First-response time |
| `created_at` | timestamptz | |

**Index:** `(conversation, created_at)`, `(kind, created_at)` (analytics). Triggers: no update, no delete.

## 9. `messaging_conversation_link` (append-only)
`id`, `conversation_id`, `kind` (link kinds), `object_id` uuid, `created_by_id` (FK user, **nullable**: system links from Lead Ads), `request_key` (uuid, nullable), `created_at`. Unique `(conversation, kind, object_id)` and `(created_by, request_key)` (idempotent workspace and lead links). Links a conversation to an opportunity, quotation, reservation, order or service case created from it (B045, T031 handoff). Triggers: no update, no delete.

## 10. `messaging_consent_record` (append-only)
| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `contact_id` | FK, nullable | |
| `customer_id` | uuid FK `crm.customer`, nullable | |
| `platform` | varchar(16) | |
| `purpose`, `state`, `source` | varchar | Consent vocabulary |
| `evidence` | varchar(500) | What the customer said or where consent was given |
| `recorded_by_id` | FK user, nullable | |
| `recorded_at` | timestamptz | |

**Constraint:** `messaging_consent_subject` (contact or customer required). **Index:** `(contact, platform, purpose, recorded_at)`, `(customer, platform, purpose, recorded_at)`. The latest row per subject, platform and purpose is the current state. The consent model itself is an open decision (OC-7, B046). Triggers: no update, no delete.

## 11. `messaging_message_template`
WhatsApp templates as approved in Meta (registered manually by a Super Admin; no automatic synchronisation while live access is off).

`id`, `channel_account_id`, `name` varchar(512), `language` varchar(16), `category`, `status`, `body_preview` varchar(1024), `parameter_count` smallint, `version`, `updated_at`. Unique `(channel_account, name, language)`.

## 12. `messaging_lead_ad_submission`
| Column | Type | Notes |
|---|---|---|
| `id` | uuid PK | |
| `channel_account_id` | FK (Page) | |
| `leadgen_id` | varchar(64) | unique |
| `form_id`, `ad_id`, `adset_id`, `campaign_id` | varchar(64) | |
| `created_time` | timestamptz | |
| `status` | varchar(24) | Lead states |
| `field_data` | jsonb | Minimised: `full_name`, `phone`, `email` and the form answers only |
| `customer_id` | uuid FK `crm.customer`, nullable | |
| `opportunity_id` | FK `leads_opportunity`, nullable | |
| `attribution_id` | FK `messaging_attribution`, nullable | |
| `error_code` | varchar(64) | |
| `attempts` | smallint | |
| `created_at`, `processed_at` | timestamptz | |

**Constraint:** status `processed` requires an opportunity. **Indexes:** `(status, created_at)`. A duplicate `leadgen_id` is a no-op (`duplicate`).

## 13. `messaging_attribution`
`id`, `source` (attribution sources), `campaign_id`, `adset_id`, `ad_id`, `form_id`, `post_id`, `ctwa_clid` varchar(255), `source_url` varchar(500), `headline` varchar(200), `captured_at`, `customer_id` (nullable), `conversation_id` (nullable), `opportunity_id` (nullable). **Indexes:** `(campaign_id, captured_at)`, `(ad_id)`, `(customer_id, captured_at)`. Attribution model and window are OC-15 (default 30 days, `FTEC_MESSAGING_ATTRIBUTION_WINDOW_DAYS`).

## 14. `messaging_ad_insight_daily`
`id`, `day` date, `ad_account_id`, `campaign_id`, `campaign_name`, `adset_id`, `ad_id`, `ad_name`, `spend` numeric(12,2), `currency` varchar(3), `impressions` bigint, `clicks` bigint, `leads` integer, `imported_at`. Unique `(day, ad_id)` (re-imports replace the day's figures through an upsert). Aggregate advertising figures only; no personal data.

## 15. `messaging_ai_suggestion` (append-only)
`id`, `conversation_id`, `kind` (AI kinds), `engine` varchar(32) (`simulated` only today), `content` jsonb, `requested_by_id`, `redacted_at` (0003), `created_at`. Never sent automatically (B048). Triggers: no delete, and no update except redacting `content` with `redacted_at` set, under the flag.

## 16. `messaging_automation_delivery` (outbox to n8n)
`id`, `event_type` varchar(40), `conversation_id` (nullable), `payload` jsonb (identifiers only; no message bodies), `status` (`pending`, `sent`, `failed`), `attempts`, `next_attempt_at`, `last_error` varchar(64), `created_at`, `sent_at`. **Index:** `(status, next_attempt_at)`. Rows are created only while `FTEC_MESSAGING_AUTOMATION_URL` is set (unset by default).

## 17. `messaging_data_deletion_request`
`id`, `platform_user_ref` varchar(64) (SHA-256 of the Meta app-scoped user id; the raw id is not kept), `confirmation_code` varchar(40) unique, `status` (`received`, `in_review`, `completed`), `received_at`, `note` varchar(500). Since 0003 it also has `handled_by_id` (FK user, nullable), `completed_at` and `contacts_erased`.
- **Review.** A Super Admin reviews each request.
- **Public status.** `GET /api/v1/messaging/data-deletion/<code>/` reports `received`, `in_review` or `completed`. The web page `/data-deletion/<code>` shows it.
- **Erasure** is refused until `FTEC_MESSAGING_ERASURE_ENABLED` is set (B046/B025 decision). A request can still be completed with a note, for example when no data is held.
- **Identification is manual.** Meta sends an app-scoped user id, which normally differs from the page-scoped ids of contacts.

**Contacts (0003).** `erased_at` (timestamptz, nullable). Erasure:
- blanks `display_name`, `username` and `phone_e164`;
- unlinks the customer;
- replaces `scoped_id`, and the thread key of direct-message conversations, with `erased:<keyed hash>`.

A later message from the same person therefore starts a new contact and conversation.

## 18. Rules enforced outside the schema (`apps.messaging`)
- **Intake (T033).** The signature (`X-Hub-Signature-256`) is verified on the raw body before anything is stored; the event row is written, processing is enqueued after commit, and the endpoint answers 200 quickly.
- **Idempotency.** Natural keys: message `mid` / `wamid` (unique provider id per account); status update `(wamid, status)`; comment `comment_id` + verb; `leadgen_id`; automation `event_id`; whole deliveries by body hash.
- **Status rank.** A delivery status never moves to a lower rank (out-of-order webhooks); `failed` changes only by an explicit retry.
- **Business interaction history (B042).** One `business_customer_interaction` row per conversation cycle through `apps.business.interactions.record`, with `source_reference = "messaging:{conversation_id}:{cycle}"`, the mapped interaction channel, the customer or the platform identity `"{account.external_id}:{scoped_id}"`, and an empty summary: **no message content is copied**. Linking a customer later attaches earlier interactions through `interactions.attach_platform_identity`.
- **Identity.** Automatic linking only for WhatsApp phone numbers with exactly one active owner (B036/B042 phone rule, `crm.selectors.match_customers_by_contact`); several owners → `needs_review`; otherwise unlinked. Creating a customer from a conversation uses `crm.register_platform_customer` (reference type `platform_user`); a phone that already has an owner is refused (`phone_has_owner`). Nothing is merged automatically.
- **Social opportunity source (workspace).** Sales Workspace outcomes on the `facebook` and `instagram` sales channels map to opportunity source `facebook` / `instagram` only once `messaging.0001` (and therefore `leads.0005`) is applied; before that they keep `other` (`orders.vocabulary.SOCIAL_OPPORTUNITY_SOURCE_OF`, guard `orders.workspace.opportunity_source`), so nothing violates the current CHECK constraint.
- **Routing.** Automatic assignment goes to agents only: holders of `view_all_conversations` (Super Admins) are excluded from automatic routing but can be chosen manually.
- **Media.** No media file is downloaded or stored (`FTEC_MESSAGING_MEDIA_STORAGE = disabled`, T012 open); Instagram story media is never stored (`not_stored_policy`).
- **Secrets.** Tokens, app secret, verify token and automation secret live only in environment variables or the server secret store; the API reports "configured: yes/no" only.
- **Audit.** `messaging.*` audit events carry identifiers and modes only, never bodies, phone numbers or tokens ([SECURITY.md](../SECURITY.md)).

## 19. Sensitive data and retention
- Personal data: message bodies, platform identities and names, phone numbers, media metadata and captions, lead-form answers, consent evidence and raw webhook payloads (which contain all of these).
- Retention is **open** (B025, OC-4). Until it is decided, nothing is purged:
  - the raw-payload purge is a no-op while `FTEC_MESSAGING_RAW_PAYLOAD_RETENTION_DAYS = 0`;
  - message-content retention (`apps.messaging.privacy.redact_expired`, run by the `messaging-purge-payloads` Beat entry) is a no-op while `FTEC_MESSAGING_MESSAGE_RETENTION_DAYS = 0`. Once set, it redacts the content of conversations closed for longer than the period. Rows, times and delivery facts are kept.
- **Erasure** (`apps.messaging.privacy.erase_contact`, 0003) is off until the owner sets `FTEC_MESSAGING_ERASURE_ENABLED`. When enabled, it:
  - redacts in place every message, note, AI suggestion and conversation preview of the person;
  - blanks the raw webhook and automation payloads that mention them;
  - replaces the platform identity;
  - audits counts only.

  Consent records are kept, because they evidence the legal basis of earlier messages. The CRM customer master record is not touched (B025/B042).
- Real social data is not authorised (B016, B025, OC-14; see B046 governance note). Development and tests use synthetic fixtures only.

## 20. Rollback
- **Commands:**
  - `migrate messaging 0002` restores the 0002 triggers and removes the 0003 columns;
  - `migrate messaging zero` drops the triggers and all `messaging_*` tables;
  - `migrate leads 0004` restores the previous source-channel CHECK.
- **Validated on 2026-12-29 (isolated database):**
  - forward, rollback, then forward again is clean for all four migrations: 16 tables, 23 triggers and 4 functions are created and then fully removed;
  - with a `facebook` opportunity present, PostgreSQL refuses `migrate leads 0004` atomically (`leads_opp_channel_valid`), and nothing changes.
- **After go-live:** reversing the migrations is safe only before any use. After go-live, roll back the code and switches only (provider `disabled`, webhooks and live sending off) and keep the schema. Its rows are the communication record behind opportunities, documents and interaction history.
- No `crm`, `business`, `unified` or `orders` object is affected by either direction.
