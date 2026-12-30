# T013 — AI processing boundary (speech-to-text, LLM)

| Field | Value |
|---|---|
| **ID** | T013 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-29 |
| **Status** | **Proposed** · engine registry built in [T026](./T026-recording-processing-and-quality-evaluation-foundation.md) with only `disabled`; no engine approved · **revised 2026-12-29:** text-assist port for conversations (summary, classification, suggested reply) with `disabled` and `simulated` engines only, accepted for local implementation under [B048](../BRDs/B048-conversation-automation-existing-bots-and-ai-assistance.md); no external AI call |
| **Approved by owner** | No (vendor, engine, processing location). The text-assist port with disabled and simulated engines: yes, for local implementation only (2026-12-29, owner prompt "Omnichannel CRM — Documentation & Local Implementation": "AI readiness … WITHOUT autonomous AI sending") |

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

### 5a. Text assistance for conversations (revision 2026-12-29, B048)
- **Port:** `apps.messaging.assist` with three kinds: `summary`, `classification` (intent `price`, `availability`, `order_status`, `complaint`, `other`; sentiment `pos`, `neu`, `neg`) and `suggested_reply`.
- **Engines:** `disabled` (default; the API answers 409 `ai_unavailable`) and `simulated` (test environment only, because development shares the primary database; deterministic: counts plus the last customer line truncated, an Arabic/English keyword table, bilingual canned replies; refused in every other environment). Setting `FTEC_MESSAGING_AI_ENGINE`.
- **Storage:** each result is an append-only `messaging_ai_suggestion` row with the engine name and requesting employee; audit `messaging.ai_requested` without content.
- **No autonomous sending:** a suggestion is only inserted into the composer; the employee edits and sends. No code path sends engine output to a customer.
- **Not decided:** any real engine, vendor, processing location, data sent, consent and human-review rules (B026, B016, OC-11). No external AI API is called.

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
| 2026-12-29 | Revised for text AI readiness (§5a): conversation assist port with `disabled` and `simulated` engines, no autonomous sending, no external call. Previous scope: speech and call analysis only (ports `SpeechToText`, `CallAnalyzer`). Source: owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 (B048) | Proposed (vendor and engine); text-assist port accepted for local implementation |
