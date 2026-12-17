# B016 — Hosting location, data residency and regulatory compliance

| Field | Value |
|---|---|
| **ID** | B016 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-14 |
| **Status** | **Open** · blocks recording storage location and AI processing location (T026) |
| **Priority** | P2 |
| **Approval basis** | Not approved |

## 1. Business context
The system will hold customer phone numbers, call recordings and transcripts, which are personal data. Egypt's Personal Data Protection Law (Law No. 151 of 2020) and its executive regulations govern processing and cross-border transfer. Telecom/VoIP use is regulated by NTRA.

## 2. Problem statement
Hosting location affects legality, latency to the carrier, cost, and which AI/storage services are allowed.

## 3. Business objective
Host the system lawfully, securely and cost-effectively.

## 4. Open question requiring a decision
Where will production run, and may personal data (recordings and transcripts) leave Egypt?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. On-premises server at the Fine Touch office | Data stays in Egypt; low latency to the local carrier | Fine Touch must handle hardware, power, backup and remote access |
| B. Local Egyptian data centre / cloud provider | Residency kept; managed hardware | Fewer managed services; cost varies |
| C. International cloud region (e.g. EU/Middle East) | Mature managed services | Cross-border transfer requires PDPL compliance steps; latency to the Egyptian carrier |

## 6. Agent recommendation
No recommendation until legal counsel confirms PDPL obligations and Orange states its interconnect requirements. B (or A) is the safest default if data must stay in Egypt.

## 7. Reasoning
This is a legal and commercial decision. The agent can lay out the options but cannot give legal assurance.

## 8. Final owner-approved decision
_Pending owner decision. Requires legal/compliance input._

## 9. Acceptance criteria
- [ ] Hosting decision is recorded with its legal basis.
- [ ] Data-flow map shows any cross-border transfer.

## 10. Dependencies and related BRDs
- **Depends on:** None
- **Related:** [B017](./B017-infrastructure-budget-and-paid-service-approval.md), [B024](./B024-call-recording-coverage-and-consent.md), [B025](./B025-data-retention-and-deletion-periods.md), [B026](./B026-ai-transcription-summaries-and-qa-processing-location-and-co.md)

## 11. Related technical decisions
[T012](../TDR/T012-call-recording-storage.md), [T013](../TDR/T013-ai-processing-boundary-speech-to-text-llm.md), [T016](../TDR/T016-deployment-environments-and-local-development.md)

## 12. Impact on existing requirements
Blocks the production deployment part of T016, recording storage (T012) and AI vendor selection (T013).

**Cloud-first context (2026-12-12, [B034](./B034-cloud-first-infrastructure-and-collaboration-model.md)):** Development data now lives in Neon (synthetic data only). Neon region, the cloud server location and production hosting remain **undecided**; no real customer or employee personal data may enter any cloud environment until this BRD is approved.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-12 | Context note (B034) | Still Open. Cloud-first adopted for development only. |
| 2026-12-14 | Foundation built switched off (T026): recording storage backends are `disabled` or an application-server directory; object storage and any external processing wait for this decision. No decision made. | Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §11. The decision remains Open; the foundation cannot record, store or process anything until it is decided. |

## 14. Implementation and verification status
Not started.
