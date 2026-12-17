# T012 — Call recording storage

| Field | Value |
|---|---|
| **ID** | T012 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-14 |
| **Status** | **Blocked** (B016, B024, B025) · storage port with `disabled` and `filesystem` backends built in [T026](./T026-recording-processing-and-quality-evaluation-foundation.md) |
| **Approved by owner** | No |

## 1. Technical context
Recordings are large, sensitive personal data.

## 2. Problem being addressed
Where and how to store recordings.

## 3. Architectural constraints
Depends on hosting/residency (B016), carrier capabilities (B018), and retention policy (B025). No paid resources.

## 4. Available alternatives
- Local disk/NAS on the server.
- S3-compatible object storage (self-hosted MinIO-class, or a provider in a compliant region).
- Carrier/provider-hosted recordings, fetched on demand.

## 5. Recommended solution
**Blocked.** Preliminary preference: an S3-compatible storage interface (to stay portable), encrypted at rest, private bucket, short-lived signed playback URLs served through an authorization check, lifecycle rules implementing B025. Final choice after B016, B018 and B024.

## 6. Reasoning and trade-offs
An S3-compatible API keeps the backend portable across on-premises and cloud options.

## 7. Approved technical decision
_None yet. Status is Blocked; awaiting project-owner approval._

## 8. Security implications
Encryption at rest; no public URLs; every playback audited.

## 9. Performance implications
Streaming playback without loading files into Django memory.

## 10. Maintainability and scalability implications
One storage abstraction (Django `STORAGES`).

## 11. Related BRDs
[B016](../BRDs/B016-hosting-location-data-residency-and-regulatory-compliance.md), [B024](../BRDs/B024-call-recording-coverage-and-consent.md), [B025](../BRDs/B025-data-retention-and-deletion-periods.md)

## 12. Related TDRs
[T011](./T011-telephony-integration-boundary-provider-neutral.md), [T013](./T013-ai-processing-boundary-speech-to-text-llm.md)

## 13. Impacted components
Future recordings module.

## 14. Risks and limitations
Storage growth; cost.

## 15. Implementation and verification considerations
Not applicable until unblocked.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Blocked |
| 2026-12-14 | Storage port and disabled/filesystem backends built (T026); location and policy still undecided | Blocked |
