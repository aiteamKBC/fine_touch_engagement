# T034 — Conversation and message data model

| Field | Value |
|---|---|
| **ID** | T034 |
| **Created** | 2026-12-29 |
| **Last updated** | 2026-12-29 |
| **Status** | **Accepted for local implementation** (2026-12-29); **implemented locally, not committed, not deployed**; migrations `messaging.0001_initial`, `messaging.0002_integrity_and_seed` and `leads.0005_social_channels` prepared, not applied; database tests BLOCKED |
| **Approved by owner** | Yes, for local implementation (2026-12-29, owner prompt "Omnichannel CRM — Documentation & Local Implementation"). Applying the migrations: No |
| **Supersedes / Superseded by** | Supersedes the blocked WhatsApp-only design of [schema/messaging.md](../Engineering/schema/messaging.md) (2026-12-12, never approved or built) |

## 1. Technical context
B045–B048 need conversations across five channels, platform identities, consent, templates, lead submissions, attribution, ad insights, AI suggestions and an automation outbox. B042 already provides platform customers (`crm.register_platform_customer`, reference type `platform_user`), the `communication` source kind and the append-only `business_customer_interaction` (T030 §5.8).

## 2. Problem being addressed
Store social conversations so that history is complete and tamper-evident, identities are scoped as Meta requires, and the customer history (B042) and sales records (B041, B043) are linked without copying content.

## 3. Architectural constraints
- Tables `messaging_*` in schema `public`, module `messaging`; FKs PROTECT; UUIDv7 ids (database.md conventions).
- **No change to schemas `crm`, `business`, `unified` or `orders`.** Cross-module access through services and selectors only.
- Append-only history enforced by triggers (as in `orders.0002`, `business.0008`).

## 4. Available alternatives
- The 2026-12-12 design (one conversation per WhatsApp number, phone as identity): cannot represent Page-scoped identities, comments, usernames without a phone, or several accounts.
- Storing messages as `business_customer_interaction` rows: mixes content into the customer history, which B042 keeps content-free.
- One generic "event" table for everything: weak constraints, hard reporting.

## 5. Recommended solution
Full columns, constraints, indexes and triggers: [schema/omnichannel-messaging.md](../Engineering/schema/omnichannel-messaging.md).

| Table | Purpose |
|---|---|
| `messaging_channel_account` | A Page, Instagram account or WhatsApp number; disabled by default; `credential_ref` only (no token) |
| `messaging_webhook_event` | Raw event store (T033) |
| `messaging_contact` | Platform identity per account (`scoped_id`: PSID, IGSID, WhatsApp ID or business-scoped user ID); optional phone; customer link with state and method |
| `messaging_conversation` | One thread per (account, channel, thread key): DM threads keyed by the scoped id, comment threads by the root comment; status, thread owner, assignee, cycle, response timestamps, window basis, referral attribution |
| `messaging_message` | Inbound and outbound messages with delivery, media metadata and error fields; private reply to a comment unique per comment |
| `messaging_conversation_note`, `messaging_conversation_event`, `messaging_conversation_link` | Notes, lifecycle events, links to opportunity, quotation, reservation, order or case |
| `messaging_consent_record` | Append-only consent per contact or customer, platform and purpose |
| `messaging_message_template` | WhatsApp templates (name, language, category, status) |
| `messaging_lead_ad_submission`, `messaging_attribution`, `messaging_ad_insight_daily` | Lead Ads and attribution (T036) |
| `messaging_ai_suggestion` | Assist results (B048) |
| `messaging_automation_delivery` | Outbox to n8n (B048) |
| `messaging_data_deletion_request` | Meta data-deletion callbacks (B046) |
| `MessagingAccess` (unmanaged) | Permissions `view_all_conversations`, `handle_conversations`, `assign_conversations`, `manage_channels`, `view_marketing` |

**Rules:**
- **Append-only:** messages (only delivery, media, error and attempt columns may change, and the provider id once), notes, events, links, consent records and AI suggestions; no deletes.
- **Idempotency:** unique (account, provider message id) where the id is set; unique (sender, request key) for staff sends (key: any string up to 64 characters); unique (creator, request key) on conversation links (workspace and lead links; system links from Lead Ads have no creator); unique `leadgen_id`; unique event body hash.
- **Echoes:** the CRM's own Messenger/Instagram echoes (`app_id` = `FTEC_META_APP_ID`) are skipped; other apps' echoes are recorded as messages sent by automation (T033).
- **Cycles:** a closed conversation that receives a message reopens with `cycle + 1`; first-response time is per cycle.
- **B042 alignment:** one `business_customer_interaction` per conversation cycle, `source_reference = "messaging:<conversation id>:<cycle>"`, channel mapped (`facebook_messenger`, `facebook_comment`, `instagram`, `whatsapp`), customer or platform identity `<account external id>:<scoped id>`, empty summary (no content). Linking a contact attaches earlier interactions (`interactions.attach_platform_identity`). Creating a customer uses `crm.register_platform_customer`.
- **Media:** metadata only; state *not stored* while storage is disabled (T012), *not stored (policy)* for Instagram story media.
- **`leads.0005`:** adds `facebook`, `instagram`, `meta_lead_ad` to opportunity source channels (vocabulary and CHECK constraint `leads_opp_channel_valid`, re-created in the same transaction; existing values stay valid). `messaging.0001` depends on it. **Workspace guard:** Sales Workspace outcomes on the `facebook`/`instagram` sales channels use these sources only once `messaging.0001` is applied; before that they keep `other` (`orders.vocabulary.SOCIAL_OPPORTUNITY_SOURCE_OF`, `orders.workspace.opportunity_source`).
- **Availability guard:** cross-module readers (work views, handover, Customer 360) check `messaging.selectors.available()` so nothing breaks before the migrations are applied.

## 6. Reasoning and trade-offs
Scoped identities and per-account uniqueness follow Meta's model; keeping content out of `business_customer_interaction` respects B042. More tables than the 2026 proposal, but each has strong constraints.

## 7. Approved technical decision
§5 accepted for local implementation. Applying the migrations needs owner authorisation and the guarded procedure (ENVIRONMENTS §4), after the B042/B043 migrations.

## 8. Security implications
Message bodies, phone numbers, lead fields and raw payloads are personal data (B046): never in audit metadata; phones masked in lists; tokens never stored. Retention open (B025).

## 9. Performance implications
Indexes (assignee, status), (status, last message), (conversation, occurred), event (status, next attempt). Timelines are paged (50 items).

## 10. Maintainability and scalability implications
Telephony can join later as another conversation channel or through `business_customer_interaction` without schema changes to these tables' history.

## 11. Related BRDs
B045, B046, B047, B048, B042, B043, B028.

## 12. Related TDRs
T033, T035, T036, T030, T031, T029, T020, T006.

## 13. Impacted components
`apps.messaging.models`, migrations `messaging.0001`/`0002`, `apps.leads` vocabulary and `leads.0005`.

## 14. Risks and limitations
Raw payloads and message bodies grow without a retention period until B025 is decided; the purge mechanism exists but keeps everything.

## 15. Implementation and verification considerations
Offline model and serializer tests; append-only triggers and constraints only verifiable against a database (**BLOCKED**).

Isolated database validation (2026-12-29): append-only triggers, CHECK constraints and unique keys verified; migrations applied, reversed and re-applied cleanly. Added `messaging.0003_privacy_erasure`: content columns (message body, caption, template parameters, media id; note body; suggestion content) may be overwritten only while the transaction-local setting `messaging.redaction` is `on` and `redacted_at` is set; every other column stays append-only; `erased_at` on contacts; completion fields on deletion requests. Reverse migration restores the 0002 trigger functions (validated).

## 16. Decision and revision history
| Date | Change | Previous decision | New decision / status | Reason |
|---|---|---|---|---|
| 2026-12-29 | Reconciled with the implementation: link idempotency columns, 64-character message keys, echo rule, workspace source guard | §5 as created | §5 as now written | Implementation notes, same owner prompt |
| 2026-12-29 | Created; supersedes schema/messaging.md | WhatsApp-only Conversation/Message, Blocked (B028 open) | Omnichannel model, accepted for local implementation; migrations prepared, not applied | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 (B028 decided as two-way omnichannel) |
| 2026-12-29 | Isolated validation evidence added; redaction under `messaging.0003` | Database scenarios BLOCKED | Executed on a disposable isolated database; see §15 | Owner prompt "B045–B048 — Final Validation & Release Readiness", 2026-12-29 |
