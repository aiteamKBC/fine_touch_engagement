# Schema — WhatsApp Conversations and Messages

> **⚪ Superseded 2026-12-29 by [omnichannel-messaging.md](./omnichannel-messaging.md) ([T034](../../TDR/T034-conversation-and-message-data-model.md)); kept for decision history.** The owner prompt "Omnichannel CRM — Documentation & Local Implementation" (2026-12-29) decided two-way omnichannel messaging (B028 revised; B045–B048). Nothing below is to be implemented.

Scope: customer messaging threads over the official WhatsApp Business Platform (B028), behind a provider-neutral messaging port.

Governing: [B028](../../BRDs/B028-whatsapp-channel-scope-and-provider.md) (Open), [B017](../../BRDs/B017-infrastructure-budget-and-paid-service-approval.md) (Open, budget), [B016](../../BRDs/B016-hosting-location-data-residency-and-regulatory-compliance.md), [B025](../../BRDs/B025-data-retention-and-deletion-periods.md), [B027](../../BRDs/B027-customer-master-data-and-crm-order-system-integration.md), [B029](../../BRDs/B029-automated-follow-ups-and-workflow-engine-n8n.md) · [T010](../../TDR/T010-background-processing-celery.md), [T020](../../TDR/T020-transactional-integrity-idempotency-and-asynchronous-processing.md). Conventions: [database.md](../database.md).

Last updated: 2026-12-29 (superseded; earlier 2026-12-12) · Status legend: 🟢 Implemented · 🔵 Approved requirement · 🟡 Proposed · 🔴 Blocked · ⚪ Superseded

> **Design proposal. No table in this document exists or may be created until it is approved (later batches).** Both entities are 🔴 **Blocked** because the following are undecided: scope (outbound templates only, or two-way chat, B028), provider and account, and budget (B017). Field lists are **indicative**. The recommended first step (B028 option A) is outbound template notifications only. Two-way chat fields are marked as such.

## ERD

```mermaid
erDiagram
  CUSTOMER ||--o{ CONVERSATION : "WhatsApp thread [BLOCKED B028]"
  CONVERSATION ||--o{ MESSAGE : "contains [BLOCKED B028]"
  USER |o--o{ MESSAGE : "sent by agent (two-way only) [BLOCKED]"
  USER |o--o{ CONVERSATION : "assigned agent (two-way only) [BLOCKED]"

  CUSTOMER {
    uuid id PK "external: customers module"
  }
  USER {
    uuid id PK "external: accounts module"
  }
  CONVERSATION {
    uuid id PK
    uuid customer_id FK
    varchar channel
    varchar customer_e164
    varchar status
    uuid assigned_agent_id FK
    timestamptz last_message_at
  }
  MESSAGE {
    uuid id PK
    uuid conversation_id FK
    varchar direction
    varchar provider
    varchar provider_message_id UK
    varchar template_name
    varchar status
    uuid sent_by_id FK
    timestamptz occurred_at
    timestamptz received_at
  }
```

---

### 1. Conversation — `messaging_conversation` · ⚪ Superseded (was 🔴 Blocked)
| Attribute | Value |
|---|---|
| Owning module | `messaging` |
| Business purpose | Groups all WhatsApp messages exchanged with one customer number, so agents see the history and outbound notifications are traceable. |
| BRDs / TDRs | B028 (scope, provider), B017 (cost), B027 (customer identity), B025 (retention) · T020 |
| Data ownership & authorization | Written only by `messaging` services (outbound send, inbound webhook ingestion). Proposed: agents see conversations of customers they handle; Super Admin sees all. Final role matrix depends on B030. |
| Lifecycle / state transitions | `open ↔ closed`. Two-way only: `open → closed` on agent resolution or inactivity, and `closed → open` on a new inbound message. Template-only scope uses a single `open` row per customer number. |
| Sensitive information | Customer phone number, and message content in Message. |
| Retention / deletion | B025 (not proposed yet for messaging). The conversation lives as long as its messages are retained; the customer number is anonymised at end of retention. |
| Transaction boundaries | Created or reopened inside the transaction that stores a message (get-or-create under a lock). |
| Concurrency concerns | Concurrent inbound messages for a new number: the partial UNIQUE "one open conversation per channel and number" makes the loser re-read the winner's row. |
| Outstanding decisions / blockers | B028 (two-way or not), B027 (matching numbers to customers), whether unknown numbers create provisional customers. |

Fields (**indicative**):
| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | — |
| customer_id | uuid | yes | — | FK → `crm.customer.id` (schema `crm`, B035) | `PROTECT`; NULL while the number is unmatched (B027) |
| channel | varchar(16) | no | `'whatsapp'` | — | CHECK IN (`whatsapp`). Provider-neutral column. |
| customer_e164 | varchar(16) | no | — | — | E.164 CHECK (database.md §7) |
| status | varchar(16) | no | `'open'` | — | CHECK IN (`open`,`closed`) |
| assigned_agent_id | uuid | yes | — | FK → `accounts_user.id` | `PROTECT`; two-way only |
| last_message_at | timestamptz | yes | — | — | Denormalised for inbox ordering |
| created_at | timestamptz | no | now | — | — |
| updated_at | timestamptz | no | auto | — | — |

Constraints
- `messaging_conversation_status_valid`; `messaging_conversation_e164_valid`.
- `messaging_conversation_one_open`: partial UNIQUE (`channel`, `customer_e164`) WHERE `status = 'open'`.

Indexes and access patterns
| Index | Columns | Serves |
|---|---|---|
| (partial unique) | `channel, customer_e164` WHERE open | Inbound routing to a thread |
| `conv_customer_idx` | `customer_id, last_message_at` | Customer timeline |
| `conv_agent_open_idx` | `assigned_agent_id, last_message_at` WHERE `status = 'open'` | Agent inbox (two-way) |

Relationships and cardinality
- Customer 0..1 — 0..n Conversation.
- Conversation 1 — 0..n Message.
- User 0..1 — 0..n Conversation (assignment).

### 2. Message — `messaging_message` · ⚪ Superseded (was 🔴 Blocked)
| Attribute | Value |
|---|---|
| Owning module | `messaging` |
| Business purpose | One inbound or outbound WhatsApp message with its delivery status. Outbound template notifications are the first scope (B028 A). |
| BRDs / TDRs | B028, B017, B029 (automated follow-ups may send templates), B032 (notification channel), B025 · T010, T020 |
| Data ownership & authorization | Written only by `messaging` services and tasks. The provider webhook is verified by signature at the API boundary before any write. Same read rules as Conversation. |
| Lifecycle / state transitions | Outbound: `queued → sent → delivered → read`, with `failed` from `queued` or `sent`. Status only moves forward; out-of-order webhooks never move it backwards. Inbound: `received`. |
| Sensitive information | Message content and customer number: personal data. Template parameters may include order details. |
| Retention / deletion | B025 (undecided). Content can be blanked at end of retention while metadata is kept for reporting. |
| Transaction boundaries | Outbound: a short transaction inserts `queued` and enqueues the send task with `on_commit`. The provider API call is made **outside** a transaction, then a short transaction records `provider_message_id` and `sent`. Inbound and status webhooks: insert with idempotent uniqueness, update the status under a row lock, done in one short transaction. |
| Concurrency concerns | Duplicate webhooks hit `UNIQUE (provider, provider_message_id)`, so they are no-ops. Status updates use `select_for_update` and the forward-only rule. A retried send task first checks whether `provider_message_id` is already set. |
| Outstanding decisions / blockers | B028 (scope, provider), B017 (per-message cost), whether media attachments are in scope (they would use object storage, like recordings). |

Fields (**indicative**):
| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | Also the idempotency key sent to the provider where supported |
| conversation_id | uuid | no | — | FK → `messaging_conversation.id` | `PROTECT` |
| direction | varchar(8) | no | — | — | CHECK IN (`inbound`,`outbound`) |
| provider | varchar(32) | no | — | — | Opaque adapter name |
| provider_message_id | varchar(128) | yes | — | — | NULL until the provider accepts an outbound message |
| template_name | varchar(128) | no | `''` | — | Approved template identifier (outbound) |
| body | text | no | `''` | — | Rendered text or inbound text |
| template_params | jsonb | no | `'{}'` | — | Parameter values. Not queried relationally. |
| status | varchar(16) | no | — | — | CHECK IN (`queued`,`sent`,`delivered`,`read`,`failed`,`received`) |
| error_code | varchar(64) | no | `''` | — | Sanitised provider error |
| sent_by_id | uuid | yes | — | FK → `accounts_user.id` | `PROTECT`; agent for manual sends. NULL for automation or inbound. |
| occurred_at | timestamptz | no | — | — | Provider timestamp |
| received_at | timestamptz | no | now | — | Server receipt time (database.md §12) |
| status_updated_at | timestamptz | yes | — | — | — |

Constraints
- `messaging_message_provider_id_uniq`: UNIQUE (`provider`, `provider_message_id`). NULLs are distinct, so queued messages are allowed.
- `messaging_message_direction_valid`; `messaging_message_status_valid`.
- `messaging_message_direction_status`: `(direction = 'inbound') = (status = 'received')`.

Indexes and access patterns
| Index | Columns | Serves |
|---|---|---|
| (unique) | `provider, provider_message_id` | Idempotent webhooks, status lookup |
| `msg_conv_occurred_idx` | `conversation_id, occurred_at` | Render a thread in order |
| `msg_status_idx` | `status, received_at` WHERE `status IN ('queued','failed')` | Retry and monitoring |

Relationships and cardinality
- Conversation 1 — 0..n Message.
- User 0..1 — 0..n Message (manual sender).

## Open questions
1. B028: outbound template notifications only, or two-way agent chat? Does Fine Touch already have a WhatsApp Business account?
2. B017: budget approval for per-conversation or per-message charges.
3. B027: how inbound numbers are matched to customers; whether unknown numbers create provisional customer records.
4. B025: retention for message content and metadata.
5. Are media attachments (images, documents) in scope? They would need object storage, like recordings (T012).
6. B029: does n8n trigger template sends? It may do so only through the API, never by writing to the database.
