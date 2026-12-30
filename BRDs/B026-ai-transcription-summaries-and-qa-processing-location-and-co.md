# B026 — AI transcription, summaries and QA: processing location and consent

| Field | Value |
|---|---|
| **ID** | B026 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-29 |
| **Status** | **Open** · processing jobs and QA evaluation built; no engine approved; scorecard v1 proposed (T026) |
| **Priority** | P3 |
| **Approval basis** | Not approved |

## 1. Business context
The vision includes Arabic (including Egyptian Arabic) and English transcription, speaker identification, summaries, QA, sentiment and intent extraction. Egyptian Arabic dialect accuracy varies widely between engines.

## 2. Problem statement
Sending recordings to external AI vendors may count as a cross-border transfer. Self-hosting needs GPU capacity.

## 3. Business objective
Get accurate bilingual call intelligence while staying compliant.

## 4. Open question requiring a decision
May recordings and transcripts be processed by external AI services (and in which region)? What accuracy level is acceptable?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. External cloud STT + LLM (vendor chosen by benchmark on Egyptian Arabic samples), under a data-processing agreement | Best accuracy, fastest delivery | Cross-border transfer; per-minute cost |
| B. Self-hosted open models (e.g. Whisper-family STT + local LLM) | Data stays in-house | GPU cost; operational burden; dialect accuracy risk |
| C. Hybrid: self-hosted STT, external LLM on de-identified transcripts | Less sensitive data leaves | More complex |

## 6. Agent recommendation
Decide after B016. Then run an offline benchmark with consented sample recordings before choosing a vendor. Do not commit to a vendor now.

## 7. Reasoning
Dialect accuracy must be measured, not assumed. Legal constraints may rule out option A.

## 8. Final owner-approved decision
_Pending owner decision. Depends on B016 and B024._

## 9. Acceptance criteria
- [ ] Benchmark report on file before vendor selection.
- [ ] No external AI calls before approval.

## 10. Dependencies and related BRDs
- **Depends on:** [B016](./B016-hosting-location-data-residency-and-regulatory-compliance.md), [B024](./B024-call-recording-coverage-and-consent.md)
- **Related:** [B017](./B017-infrastructure-budget-and-paid-service-approval.md)

## 11. Related technical decisions
[T013](../TDR/T013-ai-processing-boundary-speech-to-text-llm.md)

## 12. Impact on existing requirements
T013.

**AI scope for chats (2026-12-29, OC-11; not decided).** The owner's omnichannel direction asks for AI readiness on conversations (summaries, classification, suggested replies) **without autonomous AI sending** ([B048](./B048-conversation-automation-existing-bots-and-ai-assistance.md) §4.3). Implemented locally: a port with a `disabled` engine (default) and a deterministic `simulated` engine (development and test only); no external AI call ([T013 §5a](../TDR/T013-ai-processing-boundary-speech-to-text-llm.md)). Open for the owner, in addition to the call questions above:
- whether any real engine may read customer messages, which vendor and region (B016), and at what cost (B017);
- which data may be sent (message text only, customer name, order details), and whether it must be de-identified;
- customer notice or consent for AI processing of their messages;
- human review rules for suggestions (already: always edited and sent by an employee).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-14 | Foundation built switched off (T026): transcription and summary jobs (ar-EG, en) with only a disabled engine; quality evaluation with a proposed scorecard v1 awaiting confirmation. No decision made. | Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §11. The decision remains Open; the foundation cannot record, store or process anything until it is decided. |
| 2026-12-29 | AI scope for chats added to §12 (OC-11); text-assist port with disabled and simulated engines implemented locally (B048, T013 §5a). No engine or vendor approved. | Owner prompt "Omnichannel CRM — Documentation & Local Implementation" (2026-12-29). Still Open. |

## 14. Implementation and verification status
Not started.
