# Schema — Recordings, Transcription and AI Analysis

Scope: metadata for call recordings and the AI pipeline (recording → transcript → analysis). Voice files and long-form content never live in PostgreSQL; only object-storage keys and structured results do.

Governing: [T012](../../TDR/T012-call-recording-storage.md) (Blocked), [T013](../../TDR/T013-ai-processing-boundary-speech-to-text-llm.md) (Proposed), [T010](../../TDR/T010-background-processing-celery.md) (Proposed), [B016](../../BRDs/B016-hosting-location-data-residency-and-regulatory-compliance.md), [B024](../../BRDs/B024-call-recording-coverage-and-consent.md), [B025](../../BRDs/B025-data-retention-and-deletion-periods.md), [B026](../../BRDs/B026-ai-transcription-summaries-and-qa-processing-location-and-co.md). Conventions: [database.md](../database.md).

Last updated: 2026-12-14 ([T026](../../TDR/T026-recording-processing-and-quality-evaluation-foundation.md): recording metadata, processing jobs and quality evaluation implemented as a switched-off foundation) · Status legend: 🟢 Implemented · 🔵 Approved requirement · 🟡 Proposed · 🔴 Blocked

> **Update 2026-12-14 ([T026](../../TDR/T026-recording-processing-and-quality-evaluation-foundation.md)).** Three tables now exist as a **switched-off foundation**: `recordings_recording` (§1, replacing the proposal below), `recordings_processingjob` (§5) and `quality_qualityevaluation` (§6). Migrations `recordings.0001`/`0002` and `quality.0001`/`0002` were applied to the Fine Touch Neon database on 2026-12-14; they created **empty** tables and seeded the permissions `recordings.play_recording`, `recordings.manage_processing` and `quality.evaluate_calls` (Super Admin only). Recording policy is `off`, storage is `disabled` and no transcription or summary engine is approved, so no row can be created by real use until B024, B025, B026 and B016 are decided. The transcript and analysis tables (§2–§4) remain 🔴 Blocked: job results are held in `recordings_processingjob.result` until their design is approved.
>
> **Original note (2026-12-12): Design proposal. No table in this document exists or may be created until it is approved (later batches).** Every entity here is 🔴 **Blocked**: field lists are **indicative** and exist so dependencies are visible. Recording coverage and consent (B024), storage location and residency (B016/T012), retention (B025) and AI provider and processing location (B026/T013) are undecided. Development data is synthetic only: no real recordings or transcripts in Neon.

## ERD

```mermaid
erDiagram
  CALL ||--o| RECORDING : "recorded [BLOCKED T012/B024]"
  RECORDING ||--o{ TRANSCRIPT : "transcribed per model version [BLOCKED B026]"
  TRANSCRIPT ||--o{ TRANSCRIPT_SEGMENT : "speaker turns, CASCADE [BLOCKED B026]"
  TRANSCRIPT ||--o| CALL_ANALYSIS : "analysed [BLOCKED B026]"
  USER |o--o{ TRANSCRIPT_SEGMENT : "agent speaker [BLOCKED]"

  CALL {
    uuid id PK "external: calls module"
  }
  USER {
    uuid id PK "external: accounts module"
  }
  RECORDING {
    uuid id PK
    uuid call_id FK,UK
    varchar storage_key UK
    char checksum_sha256
    integer duration_seconds
    date retention_until
    timestamptz purged_at
  }
  TRANSCRIPT {
    uuid id PK
    uuid recording_id FK
    varchar provider
    varchar model_version
    varchar status
    timestamptz completed_at
  }
  TRANSCRIPT_SEGMENT {
    uuid id PK
    uuid transcript_id FK
    integer sequence
    varchar speaker_role
    uuid speaker_user_id FK
    integer start_ms
    integer end_ms
    text text
  }
  CALL_ANALYSIS {
    uuid id PK
    uuid transcript_id FK,UK
    varchar model_version
    varchar prompt_version
    text summary
    varchar sentiment
    jsonb action_items
    numeric qa_score
  }
```

---

### 1. Recording — `recordings_recording` · 🟢 Implemented 2026-12-14 as a switched-off foundation ([T026](../../TDR/T026-recording-processing-and-quality-evaluation-foundation.md))

Implemented columns: `id` uuid PK; `call_id` FK → `calls_call` PROTECT; `provider` varchar; `provider_recording_id` varchar (UNIQUE with provider, `recordings_recording_provider_unique`); `status` (`pending`, `available`, `failed`; CHECK `recordings_recording_status_valid`); `is_test` boolean; `storage_backend`, `storage_key`, `content_type` varchar; `size_bytes` bigint null; `sha256` varchar; `duration_seconds` integer null; `error_code` varchar; `announced_at` timestamptz; `stored_at` timestamptz null; timestamps. CHECK `recordings_recording_available_stored`: `available` requires a storage backend and key, a size, `stored_at` and a SHA-256 of 64 lowercase hex characters. Index `recording_call_idx` (call_id, announced_at). Playback is permission-gated and audited (`recordings.playback`). The proposal below is kept for the decisions still open.

#### Original proposal (2026-12-12) · 🔴 Blocked
| Attribute | Value |
|---|---|
| Owning module | `recordings` |
| Business purpose | Metadata and storage pointer for one call's audio recording. Playback is authorised and audited. |
| BRDs / TDRs | B024 (coverage, consent, who may listen), B025 (retention), B016 (location), B018 (whether the carrier or the app captures audio) · T012, T011 |
| Data ownership & authorization | Written only by `recordings` services (ingest, purge). Proposed playback (B024 option A): Super Admin, future Supervisor (B030) and the handling agent. Every playback is audited (B015). Short-lived signed URLs, never public (T012). |
| Lifecycle / state transitions | `pending_upload → stored → purged`; also `failed`, when capture or upload failed after retries. `purged` is terminal: the object is deleted, and the row stays as a tombstone with `purged_at` set. |
| Sensitive information | **Highly sensitive**: voice of customers and staff. Only the key, checksum and technical metadata are in the DB. The object is encrypted at rest (T012). |
| Retention / deletion | `retention_until` is set at ingest from B025 (proposal: 12 months). A purge job deletes the object, then sets `purged_at` in a short transaction, and audits it. |
| Transaction boundaries | Upload or fetch from the carrier happens **outside** any transaction. A short transaction then inserts or updates the row and enqueues transcription with `on_commit` (T020). |
| Concurrency concerns | A duplicate carrier callback is absorbed by `UNIQUE (call_id)` and `UNIQUE (storage_key)`, making ingest idempotent. Purge and playback race: the playback service re-checks `purged_at IS NULL` while holding a row lock (`select_for_update`). |
| Outstanding decisions / blockers | B024 (record all or selective calls, notice wording), B018 (where audio comes from), B016/T012 (storage location and provider), B025 (period). |

Fields (**indicative**):
| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | — |
| call_id | uuid | no | — | FK → `calls_call.id`, UNIQUE | `PROTECT`; 1:1 with Call |
| status | varchar(16) | no | `'pending_upload'` | — | CHECK IN (`pending_upload`,`stored`,`failed`,`purged`) |
| storage_key | varchar(512) | yes | — | UNIQUE | Opaque object key. NULL until stored. No provider-specific columns. |
| checksum_sha256 | char(64) | yes | — | — | Integrity check of the stored object |
| content_type | varchar(64) | no | `''` | — | e.g. `audio/ogg` (depends on B018) |
| duration_seconds | integer | yes | — | — | CHECK `>= 0` |
| size_bytes | bigint | yes | — | — | CHECK `>= 0` |
| retention_until | date | yes | — | — | Africa/Cairo calendar date (B025). Blocked: period undecided. |
| stored_at | timestamptz | yes | — | — | — |
| purged_at | timestamptz | yes | — | — | Set when the object is deleted |
| created_at | timestamptz | no | now | — | — |
| updated_at | timestamptz | no | auto | — | — |

Constraints
- `recordings_recording_status_valid`: status in the allowed set.
- `recordings_recording_stored_has_key`: `status <> 'stored' OR (storage_key IS NOT NULL AND checksum_sha256 IS NOT NULL)`.
- `recordings_recording_purged_has_ts`: `(status = 'purged') = (purged_at IS NOT NULL)`.

Indexes and access patterns
| Index | Columns | Serves |
|---|---|---|
| (unique) | `call_id` | Open the recording from a call |
| (unique) | `storage_key` | Idempotent ingest |
| `rec_retention_idx` | `retention_until` WHERE `purged_at IS NULL` | Daily purge job |

Relationships and cardinality
- Call 1 — 0..1 Recording. Multiple recordings per call (e.g. after a transfer) depend on B018 and would remove the UNIQUE constraint.
- Recording 1 — 0..n Transcript (one per model version).

### 2. Transcript — `ai_insights_transcript` · 🔴 Blocked
| Attribute | Value |
|---|---|
| Owning module | `ai_insights` |
| Business purpose | Speech-to-text output for a recording, versioned by provider and model so it can be reprocessed or compared. |
| BRDs / TDRs | B026 (provider, processing location, accuracy), B024, B025 (proposal: 24 months), B016 · T013, T010 |
| Data ownership & authorization | Written only by `ai_insights` tasks through the `SpeechToText` port (T013). Readable by the same roles as the recording (B024). |
| Lifecycle / state transitions | `pending → processing → completed`, or `→ failed`. A `failed` transcript may return to `pending` on manual or automatic retry (bounded attempts). `completed` is immutable. Reprocessing with a new model creates a new row. |
| Sensitive information | Full conversation content: highly sensitive personal data. |
| Retention / deletion | Proposal (B025 A): 24 months, independent of the recording. Segments are deleted by CASCADE with the transcript. Purges are audited. |
| Transaction boundaries | Idempotent Celery task (T020): (1) a short transaction checks for an existing `completed` row for `(recording, model_version)` (exit if found), then claims the row (`pending → processing`, lock); (2) **the provider call runs outside any transaction**; (3) a short transaction writes the segments and `completed`, and enqueues analysis with `on_commit`. |
| Concurrency concerns | `UNIQUE (recording_id, model_version)` stops duplicate transcripts from retries or concurrent workers. The claim uses `select_for_update(skip_locked=True)`. A stale `processing` row (worker crash) is reset by a timeout sweep. |
| Outstanding decisions / blockers | B026 (vendor or self-hosted, region, accuracy threshold), B016, the B024 consent basis for processing. |

Fields (**indicative**):
| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | — |
| recording_id | uuid | no | — | FK → `recordings_recording.id` | `PROTECT` |
| provider | varchar(32) | no | — | — | Opaque adapter name (e.g. `fake` in tests) |
| model_version | varchar(64) | no | — | — | Provider model identifier |
| language | varchar(8) | no | `'ar'` | — | Detected or declared (`ar`, `en`, mixed: B026) |
| status | varchar(16) | no | `'pending'` | — | CHECK IN (`pending`,`processing`,`completed`,`failed`) |
| attempts | smallint | no | 0 | — | CHECK `>= 0` |
| error_code | varchar(64) | no | `''` | — | Sanitised. Never raw provider payloads containing content. |
| provider_job_id | varchar(128) | yes | — | — | Async provider job reference, if any |
| started_at | timestamptz | yes | — | — | — |
| completed_at | timestamptz | yes | — | — | — |
| created_at | timestamptz | no | now | — | — |

Constraints
- `ai_insights_transcript_recording_model_uniq`: UNIQUE (`recording_id`, `model_version`).
- `ai_insights_transcript_status_valid`.
- `ai_insights_transcript_completed_ts`: `(status = 'completed') = (completed_at IS NOT NULL)`.

Indexes and access patterns
| Index | Columns | Serves |
|---|---|---|
| (unique) | `recording_id, model_version` | Idempotency; latest transcript per recording |
| `trn_status_created_idx` | `status, created_at` WHERE `status IN ('pending','processing')` | Work queue and stale-job sweep |

Relationships and cardinality
- Recording 1 — 0..n Transcript.
- Transcript 1 — 1..n TranscriptSegment (composition).
- Transcript 1 — 0..1 CallAnalysis.

### 3. TranscriptSegment — `ai_insights_transcriptsegment` · 🔴 Blocked
| Attribute | Value |
|---|---|
| Owning module | `ai_insights` |
| Business purpose | Ordered speaker turns with timings, for playback alignment and QA review. |
| BRDs / TDRs | B026, B024 · T013 |
| Data ownership & authorization | Written once with its transcript and never updated. Access is the same as the Transcript. |
| Lifecycle / state transitions | None. Immutable, and deleted only with its transcript (CASCADE). |
| Sensitive information | Conversation text: highly sensitive. |
| Retention / deletion | Same as the Transcript (CASCADE). |
| Transaction boundaries | Bulk-inserted (`bulk_create`) in the same short transaction that marks the transcript `completed`. |
| Concurrency concerns | None beyond the transcript claim. `UNIQUE (transcript_id, sequence)` guards double insertion. |
| Outstanding decisions / blockers | Whether the provider returns diarisation and speaker labels (B026). Whether the agent can be mapped to a user (depends on B018 channel separation). |

Fields (**indicative**):
| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | — |
| transcript_id | uuid | no | — | FK → `ai_insights_transcript.id` | **CASCADE** (composition) |
| sequence | integer | no | — | — | CHECK `>= 0` |
| speaker_role | varchar(16) | no | `'unknown'` | — | CHECK IN (`agent`,`customer`,`unknown`) |
| speaker_user_id | uuid | yes | — | FK → `accounts_user.id` | `PROTECT`; agent when known |
| start_ms | integer | no | — | — | CHECK `>= 0` |
| end_ms | integer | no | — | — | CHECK `end_ms >= start_ms` |
| text | text | no | — | — | — |
| confidence | numeric(4,3) | yes | — | — | CHECK 0–1 |

Constraints
- `ai_insights_segment_order_uniq`: UNIQUE (`transcript_id`, `sequence`).
- `ai_insights_segment_time_valid`: `end_ms >= start_ms`.
- `ai_insights_segment_role_valid`.

Indexes and access patterns
| Index | Columns | Serves |
|---|---|---|
| (unique) | `transcript_id, sequence` | Render a transcript in order |

Relationships and cardinality
- Transcript 1 — 1..n TranscriptSegment.
- User 0..1 — 0..n TranscriptSegment (agent speaker).

### 4. CallAnalysis — `ai_insights_callanalysis` · 🔴 Blocked
| Attribute | Value |
|---|---|
| Owning module | `ai_insights` |
| Business purpose | AI output per transcript: summary, sentiment, intent, action items and QA score. Records the model and prompt version for reproducibility. |
| BRDs / TDRs | B026, B001 (capability catalogue), B031 (QA KPIs) · T013 (prompts in version control, versioned results) |
| Data ownership & authorization | Written only by `ai_insights` tasks through the `CallAnalyzer` port. Shown to the handling agent and Super Admin (and the future Supervisor). QA scores may be restricted further (B030). |
| Lifecycle / state transitions | `pending → processing → completed`, or `→ failed` (same pattern as Transcript). Immutable once `completed`. A new prompt or model version creates a new row against a new transcript version. |
| Sensitive information | Derived personal data (sentiment, intent) about customers and an evaluation of staff (QA score). |
| Retention / deletion | Proposal (B025 A): 24 months, together with the transcript. |
| Transaction boundaries | Same idempotent three-step task as Transcript. The LLM call is never inside a transaction. The result is written in one short transaction. |
| Concurrency concerns | `UNIQUE (transcript_id)` makes duplicate analysis tasks no-ops. |
| Outstanding decisions / blockers | B026 (LLM vendor and location, de-identification for option C), B030/B031 (which QA criteria and who sees scores). |

Fields (**indicative**):
| Column | PostgreSQL type | Null | Default | Key | Constraints / notes |
|---|---|---|---|---|---|
| id | uuid | no | `uuid7()` (app) | PK | — |
| transcript_id | uuid | no | — | FK → `ai_insights_transcript.id`, UNIQUE | `PROTECT` |
| provider | varchar(32) | no | — | — | Opaque adapter name |
| model_version | varchar(64) | no | — | — | — |
| prompt_version | varchar(64) | no | — | — | Git-tracked prompt identifier (T013) |
| status | varchar(16) | no | `'pending'` | — | CHECK IN (`pending`,`processing`,`completed`,`failed`) |
| summary | text | no | `''` | — | Output language follows B026 |
| sentiment | varchar(16) | no | `''` | — | CHECK IN (`''`,`positive`,`neutral`,`negative`) |
| intent | varchar(64) | no | `''` | — | Vocabulary depends on B031 |
| action_items | jsonb | no | `'[]'` | — | Structured list. Not queried relationally. |
| qa_score | numeric(5,2) | yes | — | — | CHECK 0–100. Criteria undecided (B030/B031). |
| completed_at | timestamptz | yes | — | — | — |
| created_at | timestamptz | no | now | — | — |

Constraints
- `ai_insights_callanalysis_status_valid`.
- `ai_insights_callanalysis_sentiment_valid`.
- `ai_insights_callanalysis_qa_range`: `qa_score IS NULL OR qa_score BETWEEN 0 AND 100`.

Indexes and access patterns
| Index | Columns | Serves |
|---|---|---|
| (unique) | `transcript_id` | Analysis for a call via its transcript |
| `ana_status_created_idx` | `status, created_at` WHERE `status IN ('pending','processing')` | Work queue |

Relationships and cardinality
- Transcript 1 — 0..1 CallAnalysis.

### 5. ProcessingJob — `recordings_processingjob` · 🟢 Implemented 2026-12-14 as a switched-off foundation ([T026](../../TDR/T026-recording-processing-and-quality-evaluation-foundation.md))
| Column | Type | Notes |
|---|---|---|
| id | uuid | PK |
| recording_id | uuid | FK → `recordings_recording` PROTECT |
| kind | varchar | CHECK IN ('transcription','summary') |
| language | varchar | CHECK IN ('ar-EG','en','auto') |
| status | varchar | CHECK IN ('queued','running','succeeded','failed') |
| engine | varchar | code of an approved engine; only `disabled` exists, which refuses every request |
| attempts | integer | |
| error_code | varchar | no raw error text |
| result | jsonb null | CHECK `recordings_job_succeeded_has_result` |
| requested_by_id | uuid | FK → `accounts_user` PROTECT |
| started_at, finished_at, created_at, updated_at | timestamptz | |

Partial UNIQUE `recordings_job_one_active_per_kind` (recording_id, kind) WHERE status IN ('queued','running').

### 6. QualityEvaluation — `quality_qualityevaluation` · 🟢 Implemented 2026-12-14 ([T026](../../TDR/T026-recording-processing-and-quality-evaluation-foundation.md))
| Column | Type | Notes |
|---|---|---|
| id | uuid | PK |
| call_id | uuid | FK → `calls_call` PROTECT |
| agent_id | uuid | FK → `accounts_user` PROTECT; the evaluated agent |
| evaluator_id | uuid | FK → `accounts_user` PROTECT; CHECK `quality_evaluation_not_self` |
| scorecard_version | varchar | e.g. `v1` (proposed scorecard awaiting owner confirmation) |
| scores | jsonb | criterion → score |
| score_percent | numeric null | CHECK `quality_evaluation_percent_range` (0–100) |
| comment | varchar | |
| status | varchar | CHECK IN ('draft','submitted'); `quality_evaluation_submitted_scored` |
| is_test | boolean | evaluation of a test call |
| submitted_at, created_at, updated_at | timestamptz | |

UNIQUE `quality_evaluation_one_per_evaluator` (call_id, evaluator_id). Index `quality_eval_agent_idx`.

## Open questions
1. B024: are all calls recorded? What notice or consent wording applies, and who may listen?
2. B018: does the carrier or PBX deliver recordings (fetch), or does the platform capture media (push)? Are the two parties on separate channels (affects speaker attribution)?
3. B016/T012: storage location and provider (residency), encryption-key ownership.
4. B025: retention periods for recordings (12 months proposed) and transcripts and analyses (24 months proposed).
5. B026: STT and LLM vendor or self-hosting, processing region, accuracy threshold for Egyptian Arabic, de-identification before the LLM.
6. B030/B031: QA scoring criteria and who may see staff QA scores.
7. Can a call have more than one recording (transfers, consultation legs: CallLeg, B018)? If yes, `UNIQUE (call_id)` becomes `UNIQUE (call_id, leg_id)`.
