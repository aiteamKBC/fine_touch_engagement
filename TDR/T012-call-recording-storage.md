# T012 — Call recording storage

| Field | Value |
|---|---|
| **ID** | T012 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-29 |
| **Status** | **Blocked** (B016, B024, B025) · storage port with `disabled` and `filesystem` backends built in [T026](./T026-recording-processing-and-quality-evaluation-foundation.md) · 2026-12-29: conversation media (photos, voice notes, videos, documents received on social channels, B045) added as an open storage question; messaging media storage is `disabled` (only value) |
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

**Conversation media (open item, 2026-12-29, OC-5).** The omnichannel inbox (B045, T034) receives media from Meta. Until this TDR is decided:
- `FTEC_MESSAGING_MEDIA_STORAGE` accepts only `disabled`; only metadata (type, size, caption, Meta's media id) is kept, with media state `not_stored`;
- Instagram story media is never stored (platform rule, state `not_stored_policy`), whatever is decided later;
- Meta's media download links expire, so media that is not fetched while valid is lost; the business must accept that or decide storage.

Open for the owner: whether conversation media is stored at all, where (same decision as recordings: B016 location, B017 cost), for how long (B025), and who may open it. No storage is provisioned.

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Blocked |
| 2026-12-14 | Storage port and disabled/filesystem backends built (T026); location and policy still undecided | Blocked |
| 2026-12-29 | Conversation media added as an open storage item (§15, OC-5); messaging media storage `disabled` only. No decision made. Source: owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 | Blocked |
