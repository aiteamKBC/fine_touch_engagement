# Omnichannel CRM — test scenarios (isolated database and end-to-end browser)

Governing: [B045](../../BRDs/B045-omnichannel-conversations-and-unified-inbox.md), [B046](../../BRDs/B046-social-identity-consent-and-messaging-privacy.md), [B047](../../BRDs/B047-meta-lead-ads-campaign-attribution-and-marketing-analytics.md), [B048](../../BRDs/B048-conversation-automation-existing-bots-and-ai-assistance.md) · [T033](../../TDR/T033-meta-integration-boundary.md), [T034](../../TDR/T034-conversation-and-message-data-model.md), [T035](../../TDR/T035-conversation-routing-presence-capacity-and-real-time.md), [T036](../../TDR/T036-attribution-and-marketing-data.md), [T015](../../TDR/T015-testing-strategy.md). Reused: B041–B044 (T029–T032). Schema: [schema/omnichannel-messaging.md](../schema/omnichannel-messaging.md). API: [API_CONTRACTS.md §12](../API_CONTRACTS.md). Meta setup: [omnichannel-meta-setup.md](./omnichannel-meta-setup.md).

Last updated: 2026-12-29 (owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29).

**Status (validation 2026-12-29, owner prompt "B045–B048 — Final Validation & Release Readiness"): Part A executed — all 85 database scenarios have automated tests that passed on a disposable isolated PostgreSQL 18.7 database (owner-approved, synthetic data only); three pass while asserting behaviour that differs from the written expectation (PASS*: DB-20, DB-22, DB-29; owner question OC-16). Part B executed — all 19 browser scenarios were run in headless Chrome against the isolated backend in Arabic and English, on desktop (1440×900) and mobile (390×844): first run 12 PASS, 5 PASS with defects, 1 PARTIAL, 1 FAIL; the 17 defects found were fixed and re-verified in a second browser run, giving 18 PASS and 1 PARTIAL (E2E-07, a data state the database cannot hold). Screenshots and details: [validation report](./omnichannel-validation-report.md) §5.** The paragraphs below describe the original preconditions.
- Part A needs an isolated PostgreSQL database with migrations `messaging.0001`, `messaging.0002` and `leads.0005` (and the B041–B043 migrations they build on) applied. There is no isolated test database (owner decision 2026-12-12), and tests that create data never run against the shared primary database (AGENTS.md §5, §8). These scenarios are, or will be, `cloud`-tagged backend tests.
- Part B needs a running backend on an isolated database and an authorised browser session. No browser run against a live backend is authorised.
- All events are mocked Meta payloads from `backend/apps/messaging/tests/fixtures/meta/*.json`, fed through the simulated provider or the signed intake with test secrets. All people, phone numbers and messages are synthetic. No real Meta app, webhook, token, message or social data is used.
- Fixture names are the real files (reconciled 2026-12-29), all synthetic: `messenger_text`, `messenger_attachment`, `messenger_echo`, `messenger_referral`, `messenger_standby`, `messenger_delivery_read`, `messenger_handover`, `messenger_reaction`, `feed_comment_ad_post`, `instagram_dm`, `instagram_story_mention`, `instagram_comment`, `whatsapp_text`, `whatsapp_voice`, `whatsapp_image`, `whatsapp_bsuid`, `whatsapp_referral`, `whatsapp_status_out_of_order`, `whatsapp_status_failed`, `leadgen` (`.json`). There is no organic-comment fixture: organic comments use `feed_comment_ad_post.json` with the post not mapped to a known ad.
- The implemented database tests are `backend/apps/messaging/tests/test_scenarios_db.py` (19 tests, tag `cloud`); the mapping to scenario IDs is in Part C.

Conventions: "Agent A/B" are synthetic users with role Agent (`messaging.handle_conversations`); "SA" is a Super Admin with all five messaging permissions and an MFA-verified session. "Customer C1" is a synthetic active CRM customer holding phone +20 100 000 0001 (synthetic). Times use a frozen clock.

## Part A — Isolated-database scenarios

### A1. Inbound per channel
| ID | Scenario | Preconditions | Steps | Expected results | Governs | Status |
|---|---|---|---|---|---|---|
| DB-01 | Messenger text | Channel account (facebook, Page P1) active, `receive_enabled`; provider `simulated` | Ingest fixture `messenger_text.json` | One WebhookEvent `processed`; Contact (P1, PSID) unlinked; Conversation `messenger` open, `awaiting_reply`; inbound Message `text`; one `business_customer_interaction` (`source_reference messaging:<id>:1`, empty summary); routing assigns an agent | B045, T033, T034 | PASS (isolated 2026-12-29) |
| DB-02 | Messenger attachment | As DB-01 | Ingest `messenger_attachment.json` (image) | Message kind `image`, `media_state = not_stored`, mime/provider id kept, no file downloaded | B045, T034, T012 | PASS (isolated 2026-12-29) |
| DB-03 | Messenger echo | Conversation from DB-01 | Ingest `messenger_echo.json` (`is_echo`) with `app_id` different from `FTEC_META_APP_ID` (another app, such as a bot) | Outbound Message recorded as sent by automation (no send, no duplicate if mid already known) | T033, T034 | PASS (isolated 2026-12-29) |
| DB-04 | Facebook comment on an organic post | Page P1 active | Ingest `feed_comment_ad_post.json` with the post not mapped to a known ad | Conversation `facebook_comment`, thread key = root comment id, `post_id` stored; Message kind `comment`; Attribution `organic_comment` | B045, T036 | PASS (isolated 2026-12-29) |
| DB-05 | Facebook comment on an ad post | AdInsight/ad mapping knows the post as an ad | Ingest `feed_comment_ad_post.json` | As DB-04 with Attribution `ad_comment` and the ad/campaign ids | B047, T036 | PASS (isolated 2026-12-29) |
| DB-06 | Instagram DM | Instagram account active | Ingest `instagram_dm.json` | Conversation `instagram_dm`; interaction channel `instagram` | B045, T034 | PASS (isolated 2026-12-29) |
| DB-07 | Instagram story mention | As DB-06 | Ingest `instagram_story_mention.json` | Message kind `story_mention`, `media_state = not_stored_policy`; no media fetched even if storage were enabled | B046, T034 | PASS (isolated 2026-12-29) |
| DB-08 | Instagram comment | As DB-06 | Ingest `instagram_comment.json` | Conversation `instagram_comment` per root comment | B045 | PASS (isolated 2026-12-29) |
| DB-09 | WhatsApp text | WhatsApp account (phone_number_id) active | Ingest `whatsapp_text.json` with `wa_id` | Contact with `phone_e164`; Conversation `whatsapp`; Message `text` | B045, T034 | PASS (isolated 2026-12-29) |
| DB-10 | WhatsApp voice and image | As DB-09 | Ingest `whatsapp_voice.json`, `whatsapp_image.json` | Kinds `voice`, `image`; `not_stored`; caption kept | B045, T012 | PASS (isolated 2026-12-29) |
| DB-11 | WhatsApp user without `wa_id` (BSUID/username) | As DB-09 | Ingest `whatsapp_bsuid.json` | Contact keyed by BSUID, `phone_e164 = ""`, identity `unlinked`; no phone match attempted | B046, T034 | PASS (isolated 2026-12-29) |
| DB-12 | Unknown or disabled account | No account for the Page, or `receive_enabled` false | Ingest a valid event | Event kept with status `ignored`, reason `unknown_account`; nothing else written | T033 | PASS (isolated 2026-12-29) |

### A2. Idempotency and statuses
| ID | Scenario | Preconditions | Steps | Expected results | Governs | Status |
|---|---|---|---|---|---|---|
| DB-13 | Duplicate body | — | POST the identical signed body twice | One WebhookEvent (dedupe on sha256); second response 200 without a new row | T033 | PASS (isolated 2026-12-29) |
| DB-14 | Same message id in two different bodies | — | Ingest two payloads carrying the same `mid`/`wamid` | One Message; second application is a no-op | T033, T034 | PASS (isolated 2026-12-29) |
| DB-15 | Out-of-order statuses | Outbound WhatsApp message `sent` | Ingest `whatsapp_status_out_of_order.json` (`read`, then `delivered`); Messenger watermarks from `messenger_delivery_read.json` | Status `read`; `delivered` does not lower it (rank queued0 < sent1 < delivered2 < read3) | T034 | PASS (isolated 2026-12-29) |
| DB-16 | Failed status | Outbound message `sent` | Ingest `whatsapp_status_failed.json` | `failed` with error code/title; retry allowed only by the sender or `view_all_conversations` holder | T034, B045 | PASS (isolated 2026-12-29) |
| DB-17 | Append-only triggers | Messages, notes, events, links, consent, AI suggestions exist | Attempt UPDATE of a message body, DELETE of a note/event/link/consent | Refused by the `messaging.0002` triggers; only delivery/media/error/attempts and a once-set provider id may change | T034 | PASS (isolated 2026-12-29) |
| DB-18 | Reopen of a closed conversation | Conversation closed | Ingest a new inbound message | Same conversation, `cycle` +1, status open, `first_response_at` cleared, event `reopened`; one new interaction for the new cycle | B045, T034 | PASS (isolated 2026-12-29) |

### A3. Windows, templates, private replies and limits
| ID | Scenario | Preconditions | Steps | Expected results | Governs | Status |
|---|---|---|---|---|---|---|
| DB-19 | Reply inside 24 h | Inbound 2 h ago; provider simulated; account sending enabled; live sending on (test settings) | Send `mode=reply` | 201, message `queued` then `sent`; first-response event with seconds; `awaiting_reply` false | B045, T033 | PASS (isolated 2026-12-29) |
| DB-20 | Window expired, tag not approved | Messenger inbound 30 h ago; `FTEC_META_HUMAN_AGENT_TAG_APPROVED=false` | Send `reply`, then `human_agent` | 409 `window_expired`; 409 `human_agent_tag_not_approved` | B045 | PASS* (isolated 2026-12-29): between 24 h and 7 days the refusal is `human_agent_tag_not_approved`, not `window_expired` — owner question OC-16 |
| DB-21 | Human Agent tag approved | As DB-20 with the flag on; inbound 3 days ago | Send `human_agent`; then at 8 days | Accepted at 3 days; refused `window_expired` after 7 days | B045, T033 | PASS (isolated 2026-12-29) |
| DB-22 | WhatsApp template required and consent | WhatsApp inbound 30 h ago; approved utility template; no consent | Send `reply`; send `template` (utility); record `order_updates` consent; resend; send marketing template without marketing consent | 409 `template_required`; 409 `consent_required`; accepted after consent; marketing refused `consent_required` | B045, B046 | PASS* (isolated 2026-12-29): with no consent at all `reply` is refused `consent_required` first, `template_required` once consent exists — owner question OC-16 |
| DB-23 | Private reply once | Comment 1 day old | Send `private_reply`; send again | First accepted; second 409 `private_reply_used` (unique `private_reply_for`) | B045, T034 | PASS (isolated 2026-12-29) |
| DB-24 | Private reply expired | Comment 8 days old | Send `private_reply` | 409 `private_reply_expired` | B045 | PASS (isolated 2026-12-29) |
| DB-25 | Text limits | Open conversations per channel | Send texts at limit and limit+1: Messenger 2,000 chars; Instagram DM 1,000 **bytes** (Arabic text exceeding bytes before chars); WhatsApp 4,096; FB comment 8,000; IG comment 2,200 | At limit accepted; over limit 409 `text_too_long` | B045 | PASS (isolated 2026-12-29) |
| DB-26 | Sending unavailable | Provider `disabled` or live sending off or account sending disabled | Send `reply` | 409 `sending_unavailable`; nothing queued | T033 | PASS (isolated 2026-12-29) |
| DB-27 | Idempotent send | — | Send twice with the same `request_key` | 201 then 200 with the same message | T033, T034 | PASS (isolated 2026-12-29) |

### A4. Identity
| ID | Scenario | Preconditions | Steps | Expected results | Governs | Status |
|---|---|---|---|---|---|---|
| DB-28 | Auto-link by single phone owner | C1 active holds the phone | WhatsApp inbound from that phone | Contact `linked`, method `phone_match`; interaction attached to C1 | B046, B042 | PASS (isolated 2026-12-29) |
| DB-29 | Shared or conflicting phone | Two active customers match the phone (or the owner is archived) | WhatsApp inbound | Contact `needs_review`; candidates listed; no link made | B046, B042 | PASS* (isolated 2026-12-29): two active owners of one phone cannot exist (`crm_contact_phone_unique`), review rule exercised with a mocked match; an archived owner leaves the contact `unlinked`, not `needs_review` — owner question OC-16 |
| DB-30 | Social channels never auto-link | Messenger/Instagram contact | Inbound | Stays `unlinked`; staff link required | B046 | PASS (isolated 2026-12-29) |
| DB-31 | Staff link and earlier interactions | Unlinked conversation with earlier interactions | Agent links C1 | Contact `staff_confirmed`; earlier interactions attached; audit `messaging.customer_linked` (ids only) | B046 | PASS (isolated 2026-12-29) |
| DB-32 | Relink rules | Conversation linked to C1 | Agent relinks to C2; SA relinks without reason; SA relinks with reason | Agent refused (403); SA without reason 400; with reason accepted and audited | B046 | PASS (isolated 2026-12-29) |
| DB-33 | Create customer with an owned phone | Phone held by C1 | `create-customer` with that phone | 409 `phone_has_owner` with `existing_customer_id`; no customer created; never auto-merge | B046, B042 | PASS (isolated 2026-12-29) |
| DB-34 | Create customer from conversation | New phone | `create-customer` | Customer created (`register_platform_customer`), contact linked `created_from_conversation`; repeated `request_key` returns the same id | B046 | PASS (isolated 2026-12-29; defect fixed: a repeated request key returned 409 `already_linked`) |

### A5. Routing, transfer and work transfer
| ID | Scenario | Preconditions | Steps | Expected results | Governs | Status |
|---|---|---|---|---|---|---|
| DB-35 | Previous assignee | Contact's earlier conversation assigned to Agent A, A active, under capacity | New conversation | Assigned to A | T035 | PASS (isolated 2026-12-29) |
| DB-36 | Fewest open | A has 3 open, B has 1 | New contact | Assigned to B; tie → longest since last assignment | T035 | PASS (isolated 2026-12-29) |
| DB-37 | Capacity | A at `FTEC_MESSAGING_MAX_OPEN_PER_AGENT` (25), B offline | New conversation for A's contact | Not assigned to A; B skipped (offline); unassigned (Super Admin queue) | T035 | PASS (isolated 2026-12-29) |
| DB-38 | Auto-assign off | `FTEC_MESSAGING_AUTO_ASSIGN=false` | Inbound | Unassigned | T035 | PASS (isolated 2026-12-29) |
| DB-39 | Thread owned by another app | Standby events / handover to the bot | Ingest `messenger_handover.json`, then `messenger_standby.json` | Conversation assigned (observe), `thread_owner = other_app`, reply refused `thread_owned_by_other_app`; take-over sets `crm` (simulated) | B048, T033 | PASS (isolated 2026-12-29) |
| DB-40 | Transfer | Assigned to A | A transfers to B without reason; with reason; stale `version` | 400 required; accepted with event `transferred` and audit; stale version 409 | T035 | PASS (isolated 2026-12-29) |
| DB-41 | Work transfer (B044 handover) | A has open and pending conversations | SA runs handover kind `conversations` from A to B | All open/pending conversations reassigned, audited; closed ones untouched | T035, B044 | PASS (isolated 2026-12-29) |
| DB-42 | Work views | Conversations in various states | Read My work and team workload | `conversations {open, awaiting_reply, over_target}`, per-employee `conversations_open`, global `conversations_unassigned` match the inbox filters | B045, B044 | PASS (isolated 2026-12-29) |

### A6. Sales, service and lead handoffs
| ID | Scenario | Preconditions | Steps | Expected results | Governs | Status |
|---|---|---|---|---|---|---|
| DB-43 | Log lead | Conversation linked to C1 | `POST lead/` | Opportunity (source channel facebook/instagram/whatsapp) and ConversationLink `opportunity` in one transaction; repeat key idempotent | B045, B036, B041 | PASS (isolated 2026-12-29) |
| DB-44 | Lead for an unlinked contact | Unlinked WhatsApp contact | `POST lead/` | Opportunity holds contact name/e164 unregistered (B036 rules); no customer created | B045, B046 | PASS (isolated 2026-12-29) |
| DB-45 | Service case | Linked conversation, existing native order | `POST case/` with `order_id` | Case created via `orders.cases.create_case`; link `case` | B045, B041 | PASS (isolated 2026-12-29) |
| DB-46 | Sales Workspace with conversation | Agent can access the conversation | Workspace outcome `order` with `conversation_id` | Order and SalesInteraction created; ConversationLink `order` (and opportunity) written in the same transaction; failure rolls back all | B045, B043, T031 | PASS (isolated 2026-12-29) |
| DB-47 | Workspace with an inaccessible conversation | Conversation assigned to B | A saves an outcome with that `conversation_id` | Refused (404); nothing saved | B045, B043 | PASS (isolated 2026-12-29) |
| DB-48 | No business rule changed | — | Workspace outcomes from a conversation | No lifecycle stage set, no payment/collection/delivery recorded (B042–B044 rules intact) | B045, B042 | PASS (isolated 2026-12-29) |

### A7. Lead Ads, attribution and reports
| ID | Scenario | Preconditions | Steps | Expected results | Governs | Status |
|---|---|---|---|---|---|---|
| DB-49 | Retrieval not approved | Provider `meta` (mocked transport), `FTEC_META_LEADS_RETRIEVAL_APPROVED=false` | Ingest `leadgen.json` | LeadAdSubmission `retrieval_not_approved`, kept; retried after approval | B047, T036 | PASS (isolated 2026-12-29) |
| DB-50 | Simulated retrieval, single phone owner | Provider simulated; fixture phone held by C1 | Ingest `leadgen.json` | Field data minimised (name, phone, email, answers); customer C1; Attribution `lead_ad`; opportunity source `meta_lead_ad`, follow-up = now + target; status `processed` | B047 | PASS (isolated 2026-12-29) |
| DB-51 | No eligible owner | No eligible agent | Ingest lead | Status `awaiting_assignment`; SA assigns from the Lead Ads screen → opportunity | B047, T035 | PASS (isolated 2026-12-29) |
| DB-52 | Duplicate leadgen id | Processed submission | Ingest same `leadgen_id` | `duplicate` no-op | B047 | PASS (isolated 2026-12-29) |
| DB-53 | Click-to-message referral | — | Ingest `whatsapp_referral.json` (with `ctwa_clid`) and `messenger_referral.json` | Attribution `click_to_message_ad` on the conversation; `window_basis = click_to_message` | B047, T036 | PASS (isolated 2026-12-29) |
| DB-54 | Conversion report basis | Attributed conversations with native orders delivered, confirmed (not delivered) and cancelled; a website sale by the same customer; AdInsightDaily rows | Read `analytics/marketing/` | Revenue counts only native delivered/completed orders within the attribution window or linked; website sale not attributed; spend, cost per lead, return on spend computed; `revenue_basis = native_delivered_completed` | B047, T036 | PASS (isolated 2026-12-29) |
| DB-55 | Marketing amounts permission | Agent without `view_marketing` | Read marketing report and lead ads | 403 | B047 | PASS (isolated 2026-12-29) |
| DB-56 | Overview and employee analytics | Synthetic conversations with known response times | Read overview, employees, `my-stats` | Counts, average/median first response and % within 15 min target match the fixture; agents get only `my-stats` | B045, T035 | PASS (isolated 2026-12-29) |

### A8. AI assistance and automation
| ID | Scenario | Preconditions | Steps | Expected results | Governs | Status |
|---|---|---|---|---|---|---|
| DB-57 | AI disabled | `FTEC_MESSAGING_AI_ENGINE=disabled` | `POST assist/` | 409 `ai_unavailable`; nothing stored | B048, T013 | PASS (isolated 2026-12-29) |
| DB-58 | AI simulated | `simulated` (test) | Request summary, classification, suggested reply | Deterministic results stored as AiSuggestion; audit `messaging.ai_requested`; **no message sent** | B048 | PASS (isolated 2026-12-29) |
| DB-59 | Automation closed | `FTEC_MESSAGING_AUTOMATION_SECRET` empty | POST automation event | 404 | B048, T033 | PASS (isolated 2026-12-29) |
| DB-60 | Automation signature and replay | Secret set | Bad signature; timestamp older than 300 s; valid; repeat same `event_id` | 401; 401; 200 processed; repeat 200 without new effect | B048 | PASS (isolated 2026-12-29; defect fixed: the response reported `received` instead of `processed`) |
| DB-61 | Hand-off requested | Conversation owned by `other_app` | `handoff_requested` | `thread_owner = crm`, routing assigns, event recorded | B048, T035 | PASS (isolated 2026-12-29) |
| DB-62 | Bot message recorded | — | `bot_message_recorded` | Outbound message `sent_by_automation`; history complete; duplicate provider id no-op | B048 | PASS (isolated 2026-12-29) |
| DB-63 | Outbox only when configured | URL empty, then set | Inbound events | No AutomationDelivery rows while empty; rows with ids only (no bodies) once set | B048 | PASS (isolated 2026-12-29) |

### A9. Intake, health, retry and deletion
| ID | Scenario | Preconditions | Steps | Expected results | Governs | Status |
|---|---|---|---|---|---|---|
| DB-64 | Intake disabled | Webhooks off or secrets missing | GET and POST intake | 404 | T033 | PASS (isolated 2026-12-29) |
| DB-65 | Verification handshake | Enabled with test verify token | GET with correct and wrong token | 200 `text/plain` challenge; 403 | T033 | PASS (isolated 2026-12-29) |
| DB-66 | Signature, size, JSON | Enabled | Bad `X-Hub-Signature-256`; body > 1 MiB; invalid JSON | 401; 413; 400; nothing stored | T033 | PASS (isolated 2026-12-29) |
| DB-67 | Retry with backoff | Processing fails (injected) | Run `messaging-retry` repeatedly | Attempts at 1, 5, 15, 60, 240 min; after 6 attempts stays `failed` with code only (no PII) | T033 | PASS (isolated 2026-12-29) |
| DB-68 | Reprocess | Failed event | SA reprocesses | Processed; audit `messaging.event_reprocessed`; agent refused | T033 | PASS (isolated 2026-12-29) |
| DB-69 | Health states | Accounts with no events, stale > 24 h, ≥5 failures in the last hour | Read `health/` | `unknown`, `stale`, `failing`; token shown as configured yes/no only | T033 | PASS (isolated 2026-12-29; defect fixed: failed events counted for every account) |
| DB-70 | Data deletion callback | App secret set | POST valid and invalid `signed_request` | Valid: DataDeletionRequest (hashed user ref) and `{url, confirmation_code}`; invalid: refused; disabled: 404 | B046, T033 | PASS (isolated 2026-12-29, `test_privacy_db`; plus public status, review, completion and erasure) |
| DB-71 | Payload purge no-op | Retention 0 | Run `messaging-purge-payloads` | Nothing blanked (pending B025) | B046, B025 | PASS (isolated 2026-12-29, `test_privacy_db`; plus message-content retention) |

### A10. Permissions and production safety
| ID | Scenario | Preconditions | Steps | Expected results | Governs | Status |
|---|---|---|---|---|---|---|
| DB-72 | Agent visibility | Conversations assigned to A and B, unassigned ones | A lists `mine`, `unassigned`, `all`; opens B's conversation; customer conversations of C1 | Only own; `unassigned`/`all` 403; B's conversation 404; customer list shows own plus `count_hidden` | B045, T035 | PASS (isolated 2026-12-29) |
| DB-73 | Super Admin visibility | — | SA lists all views and acts on any conversation | All visible; actions audited | B045 | PASS (isolated 2026-12-29) |
| DB-74 | Channel administration | Agent | Channel accounts, templates, health, webhook events | 403 for agents; SA allowed; `sending_enabled` true reports `effective_sending: false` while live sending is off | T033 | PASS (isolated 2026-12-29) |
| DB-75 | Audit without content | Run sends, links, consent | Inspect audit metadata | Ids and modes only; no message body, phone or token | B046, T033 | PASS (isolated 2026-12-29) |
| DB-76 | Production refusal | Settings other than `config.settings.test` (development or production) with provider `simulated` or AI engine `simulated` | Start the application | ImproperlyConfigured in every environment except `test`; `messaging_simulate` also needs `FTEC_TEST_DATABASE_CONFIGURED` and provider `simulated` | T033, B048 | PASS (isolated 2026-12-29; start-up system checks `messaging.E001`/`E002` added — refusal was only at first use) |
| DB-77 | Before migration | Tables absent | Open My work, team workload, handover kinds | No error; messaging sections absent (`messaging.selectors.available()` false) | B045 | PASS (isolated 2026-12-29) |

### A11. Additions after reconciliation with the implementation (2026-12-29)
| ID | Scenario | Preconditions | Steps | Expected results | Governs | Status |
|---|---|---|---|---|---|---|
| DB-78 | Own echo skipped | `FTEC_META_APP_ID` set to the CRM app id; a reply sent by the CRM | Ingest `messenger_echo.json` with that `app_id` | Event processed; no second outbound Message; the original reply unchanged | T033, T034 | PASS (isolated 2026-12-29) |
| DB-79 | Other app's echo recorded | `FTEC_META_APP_ID` set; echo with another `app_id` | Ingest `messenger_echo.json` | Outbound Message with `sent_by_automation = true` | T033, B048 | PASS (isolated 2026-12-29) |
| DB-80 | Social lead source guard | Before `messaging.0001`: workspace outcome on sales channel `facebook`; after: same | Save outcomes | Opportunity source `other` before the migration, `facebook` after (`SOCIAL_OPPORTUNITY_SOURCE_OF`) | B043, T034 | PASS (isolated 2026-12-29) |
| DB-81 | Lead-ad assignment permissions | Waiting submission; user with `view_marketing` only; Super Admin | `POST lead-ads/{id}/assign/` | 403 without `orders.supervise_work`; opportunity created for the Super Admin | B047, T036 | PASS (isolated 2026-12-29) |
| DB-82 | Staff list | Active agents and a suspended agent | `GET staff/` | Plain list `[{id, name}]` of active holders of `handle_conversations`, Super Admins included, suspended excluded | T035 | PASS (isolated 2026-12-29) |
| DB-83 | Super Admins excluded from automatic routing | Only a Super Admin is eligible | New inbound conversation | Stays unassigned; manual assignment to the Super Admin works | T035 | PASS (isolated 2026-12-29) |
| DB-84 | Work-transfer count | A has 2 open conversations | `open_work(A)` | `conversations = 2`; 0 before the migration | B044, T035 | PASS (isolated 2026-12-29) |
| DB-85 | Lead created audit | Conversation lead | `POST lead/` | Audit `messaging.lead_created` without body or phone | B045 | PASS (isolated 2026-12-29) |

## Part B — End-to-end browser scenarios
Precondition for all: backend on an isolated database with the migrations applied, provider `simulated`, synthetic users and customers, frontend built from the release; events injected from the fixtures by the test harness.

| ID | Scenario | Steps | Expected results | Governs | Status |
|---|---|---|---|---|---|
| E2E-01 | Agent handles a WhatsApp enquiry | Inject `whatsapp_text.json`; Agent A opens Inbox → Mine; opens the conversation; replies; sees ticks | Conversation appears (live hint or 30 s poll); window countdown; reply sent; delivery ticks advance on injected statuses | B045 | PASS (en/ar, desktop/mobile); timeline id shown as name after fix D1 (re-verified) |
| E2E-02 | Composer disabled reasons | Open conversations with expired window, other-app thread, sending off | Composer disabled with a plain business-language reason in Arabic and English; mode selector shows only allowed modes | B045, B048 | PASS (en/ar, desktop/mobile) |
| E2E-03 | WhatsApp template outside 24 h | Open an expired WhatsApp conversation; choose a template; fill parameters | Template picker lists approved templates only; missing consent explains the need; send succeeds after consent is recorded | B045, B046 | PASS |
| E2E-04 | Comment and private reply | Inject `feed_comment_ad_post.json`; reply publicly; send private reply; try again | Public reply posted; private-reply toggle disappears after use; expired comment shows the reason | B045 | PASS; missing reason for an expired private reply fixed (D5, re-verified) |
| E2E-05 | Story mention and media | Inject story mention and a WhatsApp image | Placeholders "Story media is not stored (platform rule)" and "Attachment not stored" | B046 | PASS; list preview code fixed (D3, re-verified) |
| E2E-06 | Link or create customer | Unlinked conversation: search and link C1; another: create customer with C1's phone | Linked customer summary and Customer 360 link; creation offers linking to the existing owner instead | B046 | PASS |
| E2E-07 | Needs-review identity | Inject WhatsApp from a shared phone | Candidates shown; agent chooses; relink offered only to SA with a reason | B046 | PARTIAL: a phone shared by two active customers cannot exist (unique index `crm_contact_phone_unique`); the reachable case (number owned later) passes; agent has no relink, Super Admin relink needs a reason |
| E2E-08 | Open in Sales Workspace | From the conversation, Actions → Open in Sales Workspace; save an order outcome | Workspace opens with customer, channel and conversation; after saving, the Links tab shows the order | B045, B043 | PASS; source conversation now indicated in the workspace (D11, re-verified) |
| E2E-09 | Lead and service case | Log lead; create service case | Links tab lists the opportunity and case; they appear on their own pages | B045, B041 | PASS; enquiry entry is a link only for employees who may open enquiries (D10: agents lack `business.view_quotes`, B041), re-verified |
| E2E-10 | Assign, transfer, close, reopen | SA assigns from Unassigned; A transfers to B with reason; B closes; inject new inbound | Assignee changes with timeline events; closed tab; reopen with a new cycle | B045, T035 | PASS; stale conversation after transfer fixed (D2, re-verified) |
| E2E-11 | Take over and return to automation | Inject `messenger_handover.json` and `messenger_standby.json`; take over; return | Banner shows the thread is handled by automation; reply enabled after take-over | B048 | PASS; hand-back offered only on Messenger and Instagram (D4, re-verified) |
| E2E-12 | AI suggestion | With simulated engine: request suggested reply; insert into composer; edit; send. With disabled engine: button state | Suggestion inserted only into the composer; nothing sent without the employee; disabled engine shows unavailable | B048 | PASS (simulated engine: suggestion only into the composer; disabled engine: assistance hidden, API 409 `ai_unavailable`) |
| E2E-13 | My work and team workload | Agent with open/awaiting conversations; SA team workload | Conversations card links to `/inbox?awaiting=1`; team column and unassigned count | B045, B044 | PASS; response-time fields fixed (D6, re-verified) |
| E2E-14 | Customer 360 conversations | Open C1's profile | Conversations section with links to `/inbox/:id`; agent sees only own plus hidden count | B045 | PASS |
| E2E-15 | Messaging administration | SA opens `/operations/messaging`: edit account, health, reprocess a failed event, edit template | Token shown as configured yes/no; reprocess succeeds; agent cannot reach the page | T033 | PASS; per-account event columns replaced by service-wide figures (D8), template account name (D9), re-verified |
| E2E-16 | Marketing | SA opens `/crm/marketing`: Lead Ads queue, assign a waiting lead; campaign table with date range | Assignment creates an opportunity; figures match DB-54; agent without permission has no menu item and gets 403 | B047 | PASS; campaign name (D13), total currency (D14), today included (D7), re-verified |
| E2E-17 | Social dashboard | SA opens `/crm/social-dashboard` | Channel volumes, response times, % within target, employee table | B045 | FAIL in the first run (field names D6, end date D7); **PASS after the fixes** (figures match the API and the database) |
| E2E-18 | Arabic and English | Repeat E2E-01, E2E-02, E2E-15 in both languages | Right-to-left layout in Arabic; matching texts; no IDs, BRD/TDR references or internal terms (AGENTS.md §9); policy reasons in business language | B045, B006 | PASS; raw ids and codes (D1, D3) fixed, re-verified in Arabic |
| E2E-19 | Agent permission boundaries | Agent tries `/inbox/<B's id>`, Unassigned tab, admin and marketing URLs | Not found / no access; tabs hidden | B045 | PASS; not-found now shown within about 1 s (D16, re-verified) |

## Part C — Implemented database tests (tag `cloud`; executed 2026-12-29)
The full scenario → test map (251 messaging tests including `test_scenarios_db_full_intake.py`, `test_scenarios_db_full_policy.py`, `test_scenarios_db_full_sales.py`, `test_privacy_db.py`) is in [omnichannel-db-scenario-map.md](./omnichannel-db-scenario-map.md). The original 19 tests of `test_scenarios_db.py`:
| Test | Scenarios |
|---|---|
| `InboundToReplyJourneyTests.test_inbound_assign_reply_status` | DB-01, DB-19, DB-35/36 |
| `InboundToReplyJourneyTests.test_replies_are_idempotent_per_request_key` | DB-27 |
| `InboundToReplyJourneyTests.test_repeated_webhook_creates_nothing_new` | DB-13 |
| `InboundToReplyJourneyTests.test_out_of_order_statuses_end_at_read` | DB-15 |
| `InboundToReplyJourneyTests.test_unknown_account_is_ignored_and_kept` | DB-12 |
| `InboundToReplyJourneyTests.test_story_media_is_never_stored` | DB-07 |
| `InboundToReplyJourneyTests.test_ad_comment_and_private_reply_once` | DB-05, DB-23 |
| `IntegrityTests.test_messages_are_append_only` | DB-17 |
| `IntegrityTests.test_provider_id_written_once` | DB-17 |
| `IntegrityTests.test_notes_and_events_are_append_only` | DB-17 |
| `IntegrityTests.test_conversations_are_never_deleted` | DB-17 |
| `IdentityAndSalesTests.test_single_phone_owner_is_linked_automatically` | DB-28 |
| `IdentityAndSalesTests.test_facebook_identity_is_never_matched_automatically` | DB-30 |
| `IdentityAndSalesTests.test_create_customer_refuses_an_owned_phone` | DB-33 |
| `IdentityAndSalesTests.test_lead_from_conversation` | DB-43 |
| `IdentityAndSalesTests.test_lead_ad_becomes_an_opportunity` | DB-50 |
| `IdentityAndSalesTests.test_workspace_outcome_links_the_conversation` | DB-46 |
| `IdentityAndSalesTests.test_handover_moves_conversations` | DB-41 |
| `IdentityAndSalesTests.test_analytics_counts` | DB-56 |

Every other scenario has its own test since 2026-12-29 (see the map).

## Offline tests that do run (cross-reference only)
The implementation includes offline tests (Django `SimpleTestCase`, no database; frontend vitest) covering, per the design: signatures and the verification handshake; parsing of every fixture (Messenger text, attachment, echo, referral, standby; feed comment on an ad post; Instagram DM, story mention, comment; WhatsApp text, voice, image, BSUID without `wa_id`, referral, out-of-order and failed statuses; leadgen); the policy matrix; status-rank monotonicity; text limits (bytes for Instagram); the pure routing choice; simulated adapters; the simulated AI engine; automation signature and replay window; production refusal of simulated components; URL resolution; permission gating with fake users; serializers; intake 404/401/413/400 with a mocked store; and frontend inbox list/detail/composer reasons, template mode, customer side panel, administration health, marketing and i18n key parity. Their actual results are reported in the implementation report, not here.

## Revision history
| Date | Change | Source |
|---|---|---|
| 2026-12-29 | Created: 77 isolated-database scenarios and 19 browser scenarios, all BLOCKED |
| 2026-12-29 | Reconciled with the implementation: real fixture names, Part C mapping to the 19 tests of `test_scenarios_db.py`, DB-78–DB-85 (own echo, other app's echo, social source guard, lead-ad assignment permissions, staff list, routing exclusion, work-transfer count, lead audit), simulated refused outside `test`. Offline results: 132 messaging tests passed (1,314 backend offline tests OK, skipped 1); frontend 433 tests passed | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 |
| 2026-12-29 | Browser validation: all 19 Part B scenarios executed (two runs, before and after the fixes); results in the Status column | Owner prompt "B045–B048 — Final Validation & Release Readiness", 2026-12-29 |
| 2026-12-29 | Validation run: all 85 Part A scenarios executed on the isolated database (PASS, three PASS* owner questions OC-16); six product defects fixed; DB-70/71 extended by the erasure and retention work (`messaging.0003`) | Owner prompt "B045–B048 — Final Validation & Release Readiness", 2026-12-29 |
