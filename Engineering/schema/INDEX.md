# Schema Index — Entity Inventory, Master ERD and Traceability

Part of the database documentation. Conventions and governance: [../database.md](../database.md). Last updated: 2026-12-29 (omnichannel messaging design, B045–B048/T033–T036; earlier: 2026-12-27).

**Status:** 🟢 Implemented · 🔵 Approved requirement (business need approved; table design still a proposal) · 🟡 Proposed · 🔴 Blocked.
Only 🟢 tables exist (foundation, Phase 2 and Phase 3A, applied to the Fine Touch Neon database on 2026-12-12; the shared CRM in schema `crm`, applied on 2026-12-13, B035/T022; guest-checkout identity, lifecycle history, opportunities and call outcomes, applied on 2026-12-13, B036/T023). **No other table may be created until its governing BRD/TDR and its schema design are approved** in a later batch.

## 1. Documents
| Document | Domain | Entities | Phase |
|---|---|---|---|
| [foundation.md](./foundation.md) | Implemented foundation | User + Django framework tables | 🟢 Phase 1 |
| [identity-access.md](./identity-access.md) | Roles, invitations, password recovery, sessions, MFA | Role (Group), Invitation, PasswordReset, UserSession, MfaDevice, MfaRecoveryCode | 🟢 Phase 2 |
| [audit.md](./audit.md) | Audit trail | AuditEvent | 🟢 Phase 2 |
| [business-calendar.md](./business-calendar.md) | Working hours and holidays | WorkingHours, Holiday | Phase 3 |
| [sales-history.md](./sales-history.md) | Historical sales records and their import (schema `sales_history`) | ImportBatch, SourceFile, SourceRow, Sale, ReconciliationLine; SaleCorrection | 🟢 Implemented and imported 2026-12-15 (B039/T027); SaleCorrection 🟡 prepared 2026-12-18, not applied |
| [central-crm-master-model.md](./central-crm-master-model.md) | Multi-channel central CRM (Master ERD): channel registry, mirrors `src_kent_wnl`/`src_kent_fine_touch`, `sync`, `unified` views with `channel_code`, `crm` contract 2.2.0 | SourceSystem, IdentityReview, MasterProduct, ChannelProductLink, ChannelStatusMap, ConfirmedTestRecord, Sync*, mirrors, unified views | 🟢 Implemented 2026-12-15 (B040/T028); mirrors empty |
| [customers.md](./customers.md) | Shared customer master (schema `crm`), lifecycle and lead management | Customer, ContactPoint, Address, ExternalReference, IdempotencyRecord, CustomerEvent, LifecycleTransition, Opportunity | 🟢 Phase 4A (B035/T022, B036/T023) |
| [native-sales.md](./native-sales.md) | Native Engagement Center sales (`orders_*`, `business_customer_profile`, opportunity pipeline) | Quotation, Reservation, Order, OrderEvent, Payment, Refund, ServiceCase, CaseActivity, CustomerProfile | 🟡 prepared 2026-12-27, not applied (B041/T029) |
| [customer-identity-and-merge.md](./customer-identity-and-merge.md) | Customer merge (append-only record, copy-and-retire function) and reversal, interactions and platform identities, historical settlement, UAT cleanup, merged-customer read-through of `unified.sale`/`unified.customer_360` | CustomerMerge, CustomerMergeReversal, CustomerInteraction, HistoricalSettlement, UatCleanup | 🟡 prepared 2026-12-28, not applied (B042/T030) |
| [sales-workspace.md](./sales-workspace.md) | Unified sales workspace: one append-only record per saved outcome linking the customer, conversation history, opportunity and document, and the products discussed | SalesInteraction, SalesInteractionLine | 🟡 prepared 2026-12-28, not applied (B043/T031) |
| [telephony-calls.md](./telephony-calls.md) | Queues, numbers, calls, callbacks | Queue, QueueMembership, PhoneNumber, Disposition, Call, CallEvent, CallLeg, CallbackTask | 🟢 Call, CallEvent (Phase 3A, simulated); rest Phase 3 pilot |
| [presence.md](./presence.md) | Agent presence | AgentPresence, PresenceEvent | 🟢 Phase 3A |
| [recordings-ai.md](./recordings-ai.md) | Recordings, transcription, AI analysis | Recording, Transcript, TranscriptSegment, CallAnalysis | Blocked |
| [omnichannel-messaging.md](./omnichannel-messaging.md) | Omnichannel conversations (Messenger, Facebook comments, Instagram, WhatsApp), platform identities, consent, Lead Ads, attribution, advertising figures, AI suggestions, automation outbox, raw webhook events | ChannelAccount, WebhookEvent, Contact, Conversation, Message, ConversationNote, ConversationEvent, ConversationLink, ConsentRecord, MessageTemplate, LeadAdSubmission, Attribution, AdInsightDaily, AiSuggestion, AutomationDelivery, DataDeletionRequest | 🟡 prepared 2026-12-29, not applied (B045–B048/T033–T036) |
| [shopify-commerce.md](./shopify-commerce.md) | Shopify commerce channel: store connections, webhook events, synchronisation runs, privacy requests, local copy of customers, products, orders, payments, fulfilments and abandoned checkouts | Store, WebhookEvent, SyncRun, PrivacyRequest; `src_shopify` Customer, Address, Product, Variant, Media, InventoryLevel, Order, OrderLine, Transaction, Refund, Fulfillment, AbandonedCheckout | 🟡 prepared 2026-12-30, not applied (B049/T037) |
| [messaging.md](./messaging.md) | WhatsApp (earlier proposal) | Conversation, Message | ⚪ Superseded 2026-12-29 by omnichannel-messaging.md (T034) |
| [followups-notifications-reporting.md](./followups-notifications-reporting.md) | Follow-ups, notifications, exports | FollowUpTask, Notification, ExportJob | Later phases |
| [transactional-workflows.md](./transactional-workflows.md) | Cross-domain transaction design | — | Design (T020) |

## 2. Entity inventory
**46 domain entities** (plus the implemented Django framework tables), counted one row per table (2026-12-14: +3 new tables Callback, ProcessingJob, QualityEvaluation; 2026-12-15: the 5 historical-sales tables moved from Superseded to Implemented, B039):

| Status | Count | Entities |
|---|---|---|
| 🟢 Implemented | 30 | User, Role, Invitation, PasswordReset, UserSession, MfaDevice, MfaRecoveryCode, AuditEvent, Call, CallEvent, CallOutcome, Callback, AgentPresence, PresenceEvent, Customer, ContactPoint, Address, ExternalReference, IdempotencyRecord, CustomerEvent, LifecycleTransition, Opportunity, Recording, ProcessingJob, QualityEvaluation, ImportBatch, SourceFile, SourceRow, Sale (historical), ReconciliationLine (Recording, ProcessingJob and QualityEvaluation are a switched-off foundation, T026) |
| ⚪ Superseded | 2 | CallbackTask (replaced by Callback); CallLeg (legs are rows of `calls_call`) |
| 🟡 Proposed | 8 | WorkingHours, Holiday, Disposition, Queue, QueueMembership, FollowUpTask, Notification, ExportJob |
| 🔴 Blocked | 6 | PhoneNumber, Transcript, TranscriptSegment, CallAnalysis, Conversation, Message |

**Count update (2026-12-29, omnichannel messaging, B045–B048/T034).** The blocked WhatsApp-only Conversation and Message (rows 28, 29) are ⚪ Superseded by a new design of the same tables (rows 28d, 28e). Sixteen `messaging_*` tables (rows 28a–28p) are 🟡 prepared locally, not applied (`messaging.0001`, `messaging.0002`; `leads.0005` alters only a CHECK constraint). The table above keeps its last full recount; with this change the blocked count falls by 2 (to 4) and the superseded count rises by 2. The native sales, B042 and B043 tables prepared since 2026-12-27 are counted in their own documents and not repeated here.

**Count history and correction (2026-12-12).** The Stage B catalogue had 23 rows; some held two entities, giving 28; UserSession (B013) made 29. The review report of 2026-12-12 summarised them wrongly: it labelled the proposed group "16" while listing 18, and counted Call's blocked provider fields as a separate blocked entity ("10" instead of 9). The documents themselves listed 29 correctly. Phase 2 then implemented the 5 approved identity entities and added 3 required by approved decisions — PasswordReset (B012 manual recovery links), MfaDevice and MfaRecoveryCode (B014 mandatory Super Admin MFA) — giving 32. A mixed-status entity is counted once, under its table's status. Phase 3A (2026-12-12, T021) implemented Call, CallEvent, AgentPresence and PresenceEvent: 12 implemented, 11 proposed, 9 blocked (total unchanged at 32). Phase 4A (2026-12-13, B035/T022) replaced the proposed `customers_*` design with the shared CRM in schema `crm`: Customer (🟡→🟢), CustomerPhone (🟡, generalised into ContactPoint 🟢 for phones and e-mail), ExternalReference (🔴→🟢, its blocker answered by B035), plus new Address, IdempotencyRecord and CustomerEvent: 18 implemented, 9 proposed, 8 blocked (total 35). Phase 4A identity (2026-12-13, B036/T023) added LifecycleTransition (`crm`), Opportunity (`leads`) and CallOutcome (`calls`): 21 implemented, 9 proposed, 8 blocked (total 38). Disposition stays 🟡 (configurable KPI list, B031); the six lead-capture outcomes are a fixed vocabulary on CallOutcome. Phase 4B (2026-12-13, B037/T024) built ImportBatch, SourceFile, SourceRow, Sale and ReconciliationLine in schema `sales_history` (migration not applied): 21 implemented, 5 built, 9 proposed, 8 blocked (total 43).

| # | Entity | Table | Module | Status | Governing BRD / TDR | Blocking or open decision | Document |
|---|---|---|---|---|---|---|---|
| 1 | User | `accounts_user` | accounts | 🟢 Implemented | B002, B009, B011 · T004, T006 | — | [foundation](./foundation.md) |
| 2 | Role (= Django Group, seeded) | `auth_group` (+ `auth_group_permissions`) | accounts | 🟢 Implemented | B002, B030 · T005 | — | [identity-access](./identity-access.md) |
| 3 | Invitation | `accounts_invitation` | accounts | 🟢 Implemented | B011, B012 · T004 | — | [identity-access](./identity-access.md) |
| 4 | PasswordReset | `accounts_passwordreset` | accounts | 🟢 Implemented | B012 · T004 | — | [identity-access](./identity-access.md) |
| 5 | UserSession | `accounts_usersession` | accounts | 🟢 Implemented | B013 · T004 | — | [identity-access](./identity-access.md) |
| 6 | MfaDevice | `accounts_mfadevice` | accounts | 🟢 Implemented | B014 · T004, T014 | — | [identity-access](./identity-access.md) |
| 7 | MfaRecoveryCode | `accounts_mfarecoverycode` | accounts | 🟢 Implemented | B014 · T004 | — | [identity-access](./identity-access.md) |
| 8 | AuditEvent | `audit_auditevent` | audit | 🟢 Implemented | B015, B025 · T014 | Retention (B025) | [audit](./audit.md) |
| 9 | WorkingHours | `core_workinghours` | core | 🟡 Proposed | B033, B010 | Hours, Ramadan (B033) | [business-calendar](./business-calendar.md) |
| 10 | Holiday | `core_holiday` | core | 🟡 Proposed | B033, B010 | Holiday list (B033) | [business-calendar](./business-calendar.md) |
| 11 | Customer | `crm.customer` | crm | 🟢 Implemented | B035 · T022 | Retention/erasure (B025), real data (B016) | [customers](./customers.md) |
| 12 | ContactPoint (phone, e-mail) | `crm.contact_point` | crm | 🟢 Implemented | B035 · T022 | — | [customers](./customers.md) |
| 13 | ExternalReference | `crm.external_reference` | crm | 🟢 Implemented | B035 · T022 | E-commerce identity types (website team) | [customers](./customers.md) |
| 13a | Address | `crm.address` | crm | 🟢 Implemented | B035 · T022 | — | [customers](./customers.md) |
| 13b | IdempotencyRecord | `crm.idempotency_record` | crm | 🟢 Implemented | B035 · T020, T022 | Purge period (B025) | [customers](./customers.md) |
| 13c | CustomerEvent (CRM audit) | `crm.customer_event` | crm | 🟢 Implemented | B035, B015 · T022 | Retention (B025) | [customers](./customers.md) |
| 13d | LifecycleTransition (conversion history) | `crm.lifecycle_transition` | crm | 🟢 Implemented | B036 · T023 | Order-confirmation evidence (B027) | [customers](./customers.md) |
| 13e | Opportunity (sales enquiry) | `leads_opportunity` | leads | 🟢 Implemented | B036 · T023 | Closing / won from orders (B027), follow-up tasks (B029) | [customers](./customers.md) |
| 14 | Disposition | `calls_disposition` | calls | 🟡 Proposed | B031 | Outcome list | [telephony-calls](./telephony-calls.md) |
| 15 | Queue | `telephony_queue` | telephony | 🟡 Proposed | B020 · T011 | Routing/IVR (B020) | [telephony-calls](./telephony-calls.md) |
| 16 | QueueMembership | `telephony_queuemembership` | telephony | 🟡 Proposed | B020 | Routing (B020) | [telephony-calls](./telephony-calls.md) |
| 17 | PhoneNumber (DID) | `telephony_phonenumber` | telephony | 🔴 Blocked | B018, B019 · T011 | Orange product, numbers | [telephony-calls](./telephony-calls.md) |
| 18 | Call | `calls_call` | calls | 🟢 Implemented (queue, legs, transfer; test adapter only, no real provider) | B001, B005, B018, B020, B021 · T011, T021, T025 | Real provider identifiers (B018) | [telephony-calls](./telephony-calls.md) |
| 19 | CallEvent | `calls_callevent` | calls | 🟢 Implemented | B018 · T011, T020, T021 | Real-provider vocabulary (B018) | [telephony-calls](./telephony-calls.md) |
| 19a | CallOutcome (call-to-customer) | `calls_calloutcome` | calls | 🟢 Implemented | B036 · T023 | Supervisor corrections; KPI dispositions (B031) | [telephony-calls](./telephony-calls.md) |
| 20 | CallLeg | `calls_callleg` | calls | ⚪ Superseded 2026-12-14 (legs are rows of `calls_call`, T025) | B018 · T011, T025 | — | [telephony-calls](./telephony-calls.md) |
| 21 | CallbackTask | `calls_callbacktask` | calls | ⚪ Superseded 2026-12-14 by Callback | B023 | — | [telephony-calls](./telephony-calls.md) |
| 21a | Callback | `calls_callback` | calls | 🟢 Implemented 2026-12-14 | B023 (interim defaults) · T025 | Service levels (B023), retention (B025) | [telephony-calls](./telephony-calls.md) |
| 22 | AgentPresence | `presence_agentpresence` | presence | 🟢 Implemented (after-call work and device readiness added 2026-12-14) | B022 · T009, T021, T025 | Away, auto-away (B022) | [presence](./presence.md) |
| 23 | PresenceEvent | `presence_presenceevent` | presence | 🟢 Implemented | B022 · T021 | Retention (B025) | [presence](./presence.md) |
| 24 | Recording | `recordings_recording` | recordings | 🟢 Implemented 2026-12-14 as a switched-off foundation | B024, B025, B016 · T012, T026 | Consent, storage, retention (open) | [recordings-ai](./recordings-ai.md) |
| 24a | ProcessingJob | `recordings_processingjob` | recordings | 🟢 Implemented 2026-12-14 as a switched-off foundation (no engine) | B026, B016 · T013, T026 | Engine, processing location (B026) | [recordings-ai](./recordings-ai.md) |
| 24b | QualityEvaluation | `quality_qualityevaluation` | quality | 🟢 Implemented 2026-12-14 (scorecard v1 proposed) | B026, B030, B031 · T026 | Scorecard confirmation | [recordings-ai](./recordings-ai.md) |
| 25 | Transcript | `ai_insights_transcript` | ai_insights | 🔴 Blocked | B026, B016 · T013 | AI provider, location | [recordings-ai](./recordings-ai.md) |
| 26 | TranscriptSegment | `ai_insights_transcriptsegment` | ai_insights | 🔴 Blocked | B026 · T013 | Same | [recordings-ai](./recordings-ai.md) |
| 27 | CallAnalysis | `ai_insights_callanalysis` | ai_insights | 🔴 Blocked | B026 · T013 | Same | [recordings-ai](./recordings-ai.md) |
| 28 | Conversation (WhatsApp-only proposal) | `messaging_conversation` | messaging | ⚪ Superseded 2026-12-29 by row 28d (same table name, new design, T034) | B028 | — | [messaging](./messaging.md) |
| 29 | Message (WhatsApp-only proposal) | `messaging_message` | messaging | ⚪ Superseded 2026-12-29 by row 28e (same table name, new design, T034) | B028 | — | [messaging](./messaging.md) |
| 28a | ChannelAccount | `messaging_channel_account` | messaging | 🟡 Prepared 2026-12-29, not applied | B045 · T033, T034 | Meta assets and access (OC-1) | [omnichannel-messaging](./omnichannel-messaging.md) |
| 28b | WebhookEvent (raw event store) | `messaging_webhook_event` | messaging | 🟡 Prepared 2026-12-29, not applied | B045 · T033 | Payload retention (B025, OC-4) | [omnichannel-messaging](./omnichannel-messaging.md) |
| 28c | Contact (platform identity) | `messaging_contact` | messaging | 🟡 Prepared 2026-12-29, not applied | B046 · T034, T030 | Linking policy (OC-8), real data (B016, OC-14) | [omnichannel-messaging](./omnichannel-messaging.md) |
| 28d | Conversation | `messaging_conversation` | messaging | 🟡 Prepared 2026-12-29, not applied | B045 · T034, T035 | Service targets and hours (OC-9) | [omnichannel-messaging](./omnichannel-messaging.md) |
| 28e | Message | `messaging_message` | messaging | 🟡 Prepared 2026-12-29, not applied | B045 · T033, T034 | Retention (B025), media storage (T012, OC-5) | [omnichannel-messaging](./omnichannel-messaging.md) |
| 28f | ConversationNote | `messaging_conversation_note` | messaging | 🟡 Prepared 2026-12-29, not applied | B045 · T034 | Retention (B025) | [omnichannel-messaging](./omnichannel-messaging.md) |
| 28g | ConversationEvent | `messaging_conversation_event` | messaging | 🟡 Prepared 2026-12-29, not applied | B045 · T035 | — | [omnichannel-messaging](./omnichannel-messaging.md) |
| 28h | ConversationLink | `messaging_conversation_link` | messaging | 🟡 Prepared 2026-12-29, not applied | B045 · T034, T031 | — | [omnichannel-messaging](./omnichannel-messaging.md) |
| 28i | ConsentRecord | `messaging_consent_record` | messaging | 🟡 Prepared 2026-12-29, not applied | B046 · T034 | Consent model (OC-7) | [omnichannel-messaging](./omnichannel-messaging.md) |
| 28j | MessageTemplate | `messaging_message_template` | messaging | 🟡 Prepared 2026-12-29, not applied | B045, B032 · T033 | Order notifications and templates (OC-13) | [omnichannel-messaging](./omnichannel-messaging.md) |
| 28k | LeadAdSubmission | `messaging_lead_ad_submission` | messaging | 🟡 Prepared 2026-12-29, not applied | B047 · T036 | Lead retention, App Review (OC-12) | [omnichannel-messaging](./omnichannel-messaging.md) |
| 28l | Attribution | `messaging_attribution` | messaging | 🟡 Prepared 2026-12-29, not applied | B047 · T036 | Attribution window and model (OC-15) | [omnichannel-messaging](./omnichannel-messaging.md) |
| 28m | AdInsightDaily | `messaging_ad_insight_daily` | messaging | 🟡 Prepared 2026-12-29, not applied | B047 · T036 | Insights access (OC-1) | [omnichannel-messaging](./omnichannel-messaging.md) |
| 28n | AiSuggestion | `messaging_ai_suggestion` | messaging | 🟡 Prepared 2026-12-29, not applied | B048, B026 · T013 | AI scope (OC-11) | [omnichannel-messaging](./omnichannel-messaging.md) |
| 28o | AutomationDelivery (n8n outbox) | `messaging_automation_delivery` | messaging | 🟡 Prepared 2026-12-29, not applied | B048, B029 · T033 | Existing bots and coexistence (OC-2) | [omnichannel-messaging](./omnichannel-messaging.md) |
| 28p | DataDeletionRequest | `messaging_data_deletion_request` | messaging | 🟡 Prepared 2026-12-29, not applied | B046, B025 · T033 | Deletion procedure (B025) | [omnichannel-messaging](./omnichannel-messaging.md) |
| 30 | FollowUpTask | `followups_followuptask` | followups | 🟡 Proposed | B029 | Engine (B029) | [followups-notifications-reporting](./followups-notifications-reporting.md) |
| 31 | Notification | `notifications_notification` | notifications | 🟡 Proposed | B032 · T009 | Channels (B032) | [followups-notifications-reporting](./followups-notifications-reporting.md) |
| 32 | ExportJob | `reporting_exportjob` | reporting | 🟡 Proposed | B031 · T010 | KPIs/exports (B031) | [followups-notifications-reporting](./followups-notifications-reporting.md) |
| — | Django framework | `auth_permission`, `auth_group_permissions`, `django_content_type`, `django_session`, `django_migrations`, `accounts_user_groups`, `accounts_user_user_permissions` | Django | 🟢 Implemented | T004, T006 | — | [foundation](./foundation.md) |

## 3. Master ERD (implemented Phase 1–2 and Phase 3A tables and the proposed future database)
Relationship labels carry the status: `[IMPL]` implemented · `[REQ]` approved requirement · `[PROP]` proposed · `[BLOCKED]` blocked. Attributes are limited to keys and identity columns. Full columns are in the domain documents. Boxes are grouped by owning module in the comments.

```mermaid
erDiagram
  %% accounts (identity)
  USER ||--o{ USER_GROUP : "member [IMPL]"
  ROLE_GROUP ||--o{ USER_GROUP : "role [IMPL T005]"
  USER ||--o{ INVITATION : "invitee [IMPL B011]"
  USER |o--o{ INVITATION : "created_by / revoked_by [IMPL]"
  USER ||--o{ PASSWORD_RESET : "for / created_by [IMPL B012]"
  USER ||--o{ USER_SESSION : "sessions [IMPL B013]"
  USER ||--o{ MFA_DEVICE : "TOTP [IMPL B014]"
  USER ||--o{ MFA_RECOVERY_CODE : "recovery [IMPL B014]"
  %% audit
  USER |o--o{ AUDIT_EVENT : "actor [IMPL B015]"
  %% crm (schema crm, shared with the e-commerce website)
  CUSTOMER ||--o{ CONTACT_POINT : "phones, e-mail [IMPL B035]"
  CUSTOMER ||--o{ ADDRESS : "address book [IMPL B035]"
  CUSTOMER ||--o{ EXTERNAL_REFERENCE : "identity links [IMPL B035]"
  CUSTOMER ||--o{ CUSTOMER_EVENT : "audit [IMPL B035]"
  CUSTOMER |o--o{ IDEMPOTENCY_RECORD : "result of [IMPL B035]"
  CUSTOMER |o--o{ CUSTOMER : "merged_into [IMPL, unused]"
  CUSTOMER ||--o{ LIFECYCLE_TRANSITION : "conversion history [IMPL B036]"
  %% sales_history (schema sales_history, Engagement Center only; implemented 2026-12-15, B039)
  CUSTOMER ||--o{ HIST_SALE : "historical purchases [B039]"
  HIST_SOURCE_ROW ||--o| HIST_SALE : "provenance [BUILT B037]"
  HIST_SOURCE_FILE ||--o{ HIST_SOURCE_ROW : "rows [BUILT B037]"
  HIST_IMPORT_BATCH ||--o{ HIST_SALE : "imported by [BUILT B037]"
  HIST_IMPORT_BATCH ||--o{ HIST_RECONCILIATION : "totals [BUILT B037]"
  %% leads (schema public, Engagement Center only)
  CUSTOMER ||--o{ OPPORTUNITY : "enquiries [IMPL B036]"
  USER ||--o{ OPPORTUNITY : "responsible [IMPL B036]"
  CALL |o--o| OPPORTUNITY : "origin call [IMPL B036]"
  CALL ||--o| CALL_OUTCOME : "business outcome [IMPL B036]"
  CUSTOMER |o--o{ CALL_OUTCOME : "call-to-customer [IMPL B036]"
  USER ||--o{ CALL_OUTCOME : "recorded by [IMPL B036]"
  %% telephony / calls
  QUEUE ||--o{ QUEUE_MEMBERSHIP : "has [PROP B020]"
  USER ||--o{ QUEUE_MEMBERSHIP : "serves [PROP B020]"
  PHONE_NUMBER }o--o| QUEUE : "routes to [BLOCKED B018]"
  CUSTOMER |o--o{ CALL : "party [PROP]"
  USER |o--o{ CALL : "handled by / initiated_by [IMPL T021]"
  QUEUE |o--o{ CALL : "via [PROP]"
  DISPOSITION |o--o{ CALL : "outcome [PROP B031]"
  CALL ||--o{ CALL_EVENT : "lifecycle [IMPL T021]"
  CALL ||--o{ CALL_LEG : "legs [BLOCKED B018]"
  CALL ||--o| CALLBACK_TASK : "missed -> [PROP B023]"
  CALL |o--o{ CALLBACK_TASK : "resolving call [PROP B023]"
  CUSTOMER |o--o{ CALLBACK_TASK : "for [PROP B023]"
  USER |o--o{ CALLBACK_TASK : "assignee [PROP B023]"
  PHONE_NUMBER |o--o{ CALL : "dialled/presented [BLOCKED B018]"
  USER |o--o{ CALL_EVENT : "actor [IMPL T021]"
  USER |o--o{ CALL_LEG : "agent on leg [BLOCKED B018]"
  %% presence
  USER ||--o| AGENT_PRESENCE : "current [IMPL T021]"
  USER ||--o{ PRESENCE_EVENT : "history [IMPL T021]"
  CALL |o--o{ AGENT_PRESENCE : "current call [IMPL T021]"
  CALL |o--o{ PRESENCE_EVENT : "caused by [IMPL T021]"
  %% recordings / ai_insights
  CALL ||--o| RECORDING : "recorded [BLOCKED T012]"
  RECORDING ||--o{ TRANSCRIPT : "transcribed [BLOCKED B026]"
  TRANSCRIPT ||--|{ TRANSCRIPT_SEGMENT : "turns [BLOCKED B026]"
  TRANSCRIPT ||--o| CALL_ANALYSIS : "analysed [BLOCKED B026]"
  %% messaging
  CUSTOMER |o--o{ CONTACT : "platform identity [PREP T034]"
  CONTACT ||--o{ CONVERSATION : "thread [PREP T034]"
  CONVERSATION ||--o{ MESSAGE : "contains [PREP T034]"
  USER |o--o{ CONVERSATION : "assigned [PREP T035]"
  OPPORTUNITY |o--o{ LEAD_AD_SUBMISSION : "lead ad [PREP T036]"
  %% followups / notifications / reporting
  CUSTOMER ||--o{ FOLLOW_UP_TASK : "follow-up [PROP B029]"
  USER ||--o{ FOLLOW_UP_TASK : "owner [PROP B029]"
  CALL |o--o{ FOLLOW_UP_TASK : "origin [PROP B029]"
  USER ||--o{ NOTIFICATION : "recipient [PROP B032]"
  USER ||--o{ EXPORT_JOB : "requested [PROP B031]"
  %% business calendar (core)
  USER |o--o{ WORKING_HOURS : "updated_by [PROP B033]"
  USER |o--o{ HOLIDAY : "updated_by [PROP B033]"

  USER {
    uuid id PK "accounts [IMPL]"
    string email UK
  }
  ROLE_GROUP {
    int id PK "auth_group"
    string name UK
  }
  USER_GROUP {
    bigint id PK
    uuid user_id FK
    int group_id FK
  }
  INVITATION {
    uuid id PK
    uuid user_id FK
    uuid created_by_id FK
    uuid revoked_by_id FK
    string token_hash UK
  }
  PASSWORD_RESET {
    uuid id PK
    uuid user_id FK
    string token_hash UK
  }
  USER_SESSION {
    uuid id PK
    uuid user_id FK
    string session_key UK
  }
  MFA_DEVICE {
    uuid id PK
    uuid user_id FK
    text secret_encrypted
  }
  MFA_RECOVERY_CODE {
    uuid id PK
    uuid user_id FK
    string code_hash
  }
  AUDIT_EVENT {
    uuid id PK
    uuid actor_id FK
    string action
  }
  WORKING_HOURS {
    uuid id PK
    smallint weekday
  }
  HOLIDAY {
    uuid id PK
    date holiday_date UK
  }
  CUSTOMER {
    uuid id PK "crm.customer"
    string customer_type
    string full_name
    string status
    string lifecycle_stage
  }
  CONTACT_POINT {
    uuid id PK "crm.contact_point"
    uuid customer_id FK
    string kind
    string value
  }
  ADDRESS {
    uuid id PK "crm.address"
    uuid customer_id FK
  }
  EXTERNAL_REFERENCE {
    uuid id PK "crm.external_reference"
    uuid customer_id FK
    string external_id
  }
  IDEMPOTENCY_RECORD {
    uuid id PK "crm.idempotency_record"
  }
  CUSTOMER_EVENT {
    bigint id PK "crm.customer_event"
    uuid customer_id FK
  }
  HIST_SALE {
    uuid id PK "sales_history.sale"
    uuid customer_id FK
    bigint source_row_id FK
    date sale_date
  }
  HIST_SOURCE_ROW {
    bigint id PK "sales_history.source_row"
    uuid source_file_id FK
  }
  HIST_SOURCE_FILE {
    uuid id PK "sales_history.source_file"
    string sha256 UK
  }
  HIST_IMPORT_BATCH {
    uuid id PK "sales_history.import_batch"
  }
  HIST_RECONCILIATION {
    bigint id PK "sales_history.reconciliation_line"
  }
  LIFECYCLE_TRANSITION {
    bigint id PK "crm.lifecycle_transition"
    uuid customer_id FK
    string to_stage
  }
  OPPORTUNITY {
    uuid id PK "leads_opportunity"
    uuid customer_id FK
    uuid owner_id FK
    uuid origin_call_id FK
  }
  CALL_OUTCOME {
    uuid id PK "calls_calloutcome"
    uuid call_id FK
    uuid customer_id FK
    string outcome
  }
  QUEUE {
    uuid id PK
    string code UK
  }
  QUEUE_MEMBERSHIP {
    uuid id PK
    uuid queue_id FK
    uuid user_id FK
  }
  PHONE_NUMBER {
    uuid id PK
    string e164 UK
    uuid queue_id FK
  }
  DISPOSITION {
    uuid id PK
    string code UK
  }
  CALL {
    uuid id PK "calls [IMPL]"
    uuid agent_id FK "IMPL"
    uuid initiated_by_id FK "IMPL"
    uuid customer_id FK "PROP"
    uuid queue_id FK "PROP"
    uuid phone_number_id FK "BLOCKED"
    uuid disposition_id FK "PROP"
    string provider_call_id
    uuid request_key "IMPL"
  }
  CALL_EVENT {
    uuid id PK "calls [IMPL]"
    uuid call_id FK
    uuid actor_id FK
    string provider_event_id
  }
  CALL_LEG {
    uuid id PK
    uuid call_id FK
    uuid agent_id FK
  }
  CALLBACK_TASK {
    uuid id PK
    uuid missed_call_id FK
    uuid assignee_id FK
  }
  AGENT_PRESENCE {
    uuid id PK "presence [IMPL]"
    uuid user_id FK "UNIQUE"
    uuid current_call_id FK
  }
  PRESENCE_EVENT {
    uuid id PK "presence [IMPL]"
    uuid user_id FK
    uuid call_id FK
  }
  RECORDING {
    uuid id PK
    uuid call_id FK "UNIQUE"
    string storage_key UK
  }
  TRANSCRIPT {
    uuid id PK
    uuid recording_id FK
    string model_version
  }
  TRANSCRIPT_SEGMENT {
    uuid id PK
    uuid transcript_id FK
    int sequence
  }
  CALL_ANALYSIS {
    uuid id PK
    uuid transcript_id FK "UNIQUE"
  }
  CONTACT {
    uuid id PK "messaging_contact"
    varchar scoped_id
    uuid customer_id FK
  }
  CONVERSATION {
    uuid id PK "messaging_conversation"
    uuid contact_id FK
    uuid assigned_to_id FK
  }
  LEAD_AD_SUBMISSION {
    uuid id PK "messaging_lead_ad_submission"
    varchar leadgen_id UK
  }
  MESSAGE {
    uuid id PK
    uuid conversation_id FK
    string provider_message_id
  }
  FOLLOW_UP_TASK {
    uuid id PK
    uuid customer_id FK
    uuid owner_id FK
    uuid call_id FK
  }
  NOTIFICATION {
    uuid id PK
    uuid recipient_id FK
  }
  EXPORT_JOB {
    uuid id PK
    uuid requested_by_id FK
  }
```

**Ownership boundaries:**

| Module | Owns |
|---|---|
| accounts | User, Role, Invitation, PasswordReset, UserSession, MfaDevice, MfaRecoveryCode |
| audit | AuditEvent |
| core | WorkingHours, Holiday |
| crm (schema `crm`) | Customer, ContactPoint, Address, ExternalReference, IdempotencyRecord, CustomerEvent, LifecycleTransition |
| sales_history (schema `sales_history`) | ImportBatch, SourceFile, SourceRow, Sale, ReconciliationLine |
| leads | Opportunity |
| telephony | Queue, QueueMembership, PhoneNumber |
| calls | Disposition, Call, CallEvent, CallOutcome, CallLeg, CallbackTask |
| presence | AgentPresence, PresenceEvent |
| recordings | Recording |
| ai_insights | Transcript, TranscriptSegment, CallAnalysis |
| messaging | ChannelAccount, WebhookEvent, Contact, Conversation, Message, ConversationNote, ConversationEvent, ConversationLink, ConsentRecord, MessageTemplate, LeadAdSubmission, Attribution, AdInsightDaily, AiSuggestion, AutomationDelivery, DataDeletionRequest (🟡 prepared 2026-12-29) |
| followups | FollowUpTask |
| notifications | Notification |
| reporting | ExportJob |

FKs always point from the dependent module to the more fundamental one ([database.md §4](../database.md#4-database-ownership-and-access-boundaries)).

The **foundation ERD** (implemented) is in [foundation.md §2](./foundation.md#2-foundation-erd-implemented). The **Phase 2 ERD** (implemented 2026-12-12) is in [identity-access.md §1](./identity-access.md#1-phase-2-erd-as-implemented).

## 4. Traceability matrix (BRD → TDR → entity → document → code)
| BRD | TDR | Entities | Schema document | Django model / migration |
|---|---|---|---|---|
| B002 Roles, B030 Supervisor | T005 | Role (Group) | identity-access | `auth_group` 🟢; `accounts/0003_seed_roles` 🟢 |
| B009 Language, B011 Provisioning | T004, T006 | User | foundation | `apps/accounts/models.py` · `accounts/0001_initial` 🟢 |
| B011 Provisioning, B012 Delivery | T004, T019 | Invitation, PasswordReset | identity-access | `apps/accounts/models.py` · `accounts/0002_phase2_identity` 🟢 |
| B013 Sessions | T004, T014 | UserSession, `django_session` | identity-access, foundation | `accounts/0002_phase2_identity` 🟢; `apps/accounts/middleware.py` |
| B014 Remote access / MFA | T004, T014 | MfaDevice, MfaRecoveryCode | identity-access | `accounts/0002_phase2_identity` 🟢 |
| B015 Audit, B025 Retention | T014, T020 | AuditEvent | audit | `apps/audit/models.py` · `audit/0001_initial` 🟢 |
| B033 Working hours, B010 Time | — | WorkingHours, Holiday | business-calendar | — 🟡 |
| B035 Shared customer master (B027 customer part) | T022, T020 | Customer, ContactPoint, Address, ExternalReference, IdempotencyRecord, CustomerEvent | customers | `apps/crm/models.py` · `crm/0001_initial`, `crm/0002_integrity_and_operations` 🟢 |
| B039 Historical customers and sales (B037 superseded) | T027, T024, T022, T023 | ImportBatch, SourceFile, SourceRow, Sale, ReconciliationLine | sales-history | `apps/sales_history/models.py` · `sales_history/0001_initial`, `0002_register_layout_and_source_links`, `crm/0005_historical_import_operations` 🟢 applied 2026-12-15 |
| B040 Unified multi-channel central CRM | T028, T027, T022 | SourceSystem, IdentityReview, MasterProduct, ChannelProductLink, ChannelStatusMap, ConfirmedTestRecord; sync Source, TableState, Run, InboundEvent, Conflict, OutboundCommand; 27 mirror tables; 14 unified views; Opportunity (channel) | central-crm-master-model | `apps/crm`, `apps/channel_sync`, `apps/channel_mirror`, `apps/unified`, `apps/leads` · `crm/0006`, `channel_sync/0001`, `channel_mirror/0001`, `0002`, `leads/0003`, `unified/0001` 🟢 applied 2026-12-15 |
| B042 Customer identity, lifecycle and merge | T030, T028, T029 | CustomerMerge, CustomerMergeReversal, CustomerInteraction, HistoricalSettlement, UatCleanup; SourceSystem (kind communication); IdentityReview (platform_identity); unified.sale / customer_360 read-through | customer-identity-and-merge | `apps/crm`, `apps/business`, `apps/unified` · `crm/0010`, `business/0008`, `business/0009`, `unified/0006` 🟡 prepared 2026-12-28, not applied |
| B043 Unified sales workspace | T031, T029, T030 | SalesInteraction, SalesInteractionLine; reuses Opportunity, Quotation, Reservation, Order, CustomerInteraction | sales-workspace | `apps/orders` · `orders/0003` 🟡 prepared 2026-12-28, not applied |
| B036 Guest checkout, lifecycle, leads, call outcomes | T023, T022, T021 | ContactPoint (phone uniqueness), Customer (lifecycle), LifecycleTransition, Opportunity, CallOutcome | customers, telephony-calls | `crm/0003_identity_and_lifecycle`, `crm/0004_guest_checkout_and_lifecycle_operations`, `leads/0001_initial`, `calls/0003_calloutcome` 🟢 |
| B018 Orange, B019 Numbers, B020 Routing, B021 Outbound | T011, T009, T021 | Call, CallEvent (🟢 simulated); Queue, QueueMembership, PhoneNumber, CallLeg | telephony-calls | `apps/calls/models.py` · `calls/0001_initial`, `calls/0002_seed_operational_permissions` 🟢; `apps/telephony/` (port + simulated adapter); others — 🟡/🔴 |
| B022 Presence | T009, T021 | AgentPresence, PresenceEvent | presence | `apps/presence/models.py` · `presence/0001_initial` 🟢 |
| B023 Callbacks | T010 | CallbackTask | telephony-calls | — 🟡 |
| B031 Reporting | T008, T010 | Disposition, ExportJob | telephony-calls, followups-notifications-reporting | — 🟡 |
| B024 Recording, B025 Retention, B016 Hosting | T012 | Recording | recordings-ai | — 🔴 |
| B026 AI | T013 | Transcript, TranscriptSegment, CallAnalysis | recordings-ai | — 🔴 |
| B028 WhatsApp (superseded design) | — | Conversation, Message | messaging | — ⚪ superseded 2026-12-29 |
| B045 Omnichannel inbox, B046 Identity and consent, B047 Lead Ads and attribution, B048 Automation and AI (B028 revised, B029 revised) | T033, T034, T035, T036, T013 | ChannelAccount, WebhookEvent, Contact, Conversation, Message, ConversationNote, ConversationEvent, ConversationLink, ConsentRecord, MessageTemplate, LeadAdSubmission, Attribution, AdInsightDaily, AiSuggestion, AutomationDelivery, DataDeletionRequest; Opportunity source channels | omnichannel-messaging | `apps/messaging` · `messaging/0001`, `messaging/0002`, `leads/0005` 🟡 prepared 2026-12-29, not applied |
| B029 Follow-ups | T010 | FollowUpTask | followups-notifications-reporting | — 🟡 |
| B032 Notifications | T009 | Notification | followups-notifications-reporting | — 🟡 |
| B034 Cloud-first | T006, T015, T016 | (all; Neon hosting of the schema) | ../database.md | `config/settings/*`, `config/env.py` 🟢 |

Reverse direction: each BRD/TDR lists its entities under "Impacted components", and each Django model docstring names its governing BRD/TDR (e.g. `apps/accounts/models.py`).
