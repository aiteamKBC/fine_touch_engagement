# T013 — AI processing boundary (speech-to-text, LLM)

| Field | Value |
|---|---|
| **ID** | T013 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-14 |
| **Status** | **Proposed** · engine registry built in [T026](./T026-recording-processing-and-quality-evaluation-foundation.md) with only `disabled`; no engine approved |
| **Approved by owner** | No |

## 1. Technical context
Transcription (Arabic including Egyptian dialect, and English), diarization, summaries, QA, sentiment and intent extraction.

## 2. Problem being addressed
Isolate AI vendors and keep processing asynchronous and auditable.

## 3. Architectural constraints
**Vendor and processing location are blocked on B016/B026.** No external AI API calls in this phase.

## 4. Available alternatives
- Cloud STT/LLM vendors · self-hosted models · hybrid (see B026).

## 5. Recommended solution
**Only the boundary pattern is proposed.** A future `ai_insights` module uses ports `SpeechToText` and `CallAnalyzer`; Celery pipelines go recording → transcript → analysis; results are versioned with model/provider metadata; prompts are kept in version control; a fake adapter is used for tests. Vendor selection happens only after an offline benchmark on consented Egyptian Arabic samples.

## 6. Reasoning and trade-offs
AI vendors change quickly; the boundary avoids lock-in.

## 7. Approved technical decision
_None yet. Status is Proposed; awaiting project-owner approval._

## 8. Security implications
Data-processing agreements; minimise the data sent; no training on our data; full audit trail.

## 9. Performance implications
Async only; never blocks agents.

## 10. Maintainability and scalability implications
Prompt/model versioning.

## 11. Related BRDs
[B026](../BRDs/B026-ai-transcription-summaries-and-qa-processing-location-and-co.md), [B024](../BRDs/B024-call-recording-coverage-and-consent.md), [B016](../BRDs/B016-hosting-location-data-residency-and-regulatory-compliance.md)

## 12. Related TDRs
[T010](./T010-background-processing-celery.md), [T012](./T012-call-recording-storage.md)

## 13. Impacted components
Future ai_insights module.

## 14. Risks and limitations
Dialect accuracy; cost; legal transfer limits.

## 15. Implementation and verification considerations
Benchmark report before selection.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-14 | Engine registry and processing jobs built (T026); no external engine | Proposed |
