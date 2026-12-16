# T011 — Telephony integration boundary (provider-neutral)

| Field | Value |
|---|---|
| **ID** | T011 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-14 |
| **Status** | **Proposed** · boundary v2 implemented ([T025](./T025-pre-telecom-operations-provider-boundary-and-customer-directory.md)) with a test adapter and an unconfigured adapter; no real provider adapter exists |
| **Approved by owner** | No |

## 1. Technical context
The carrier/PBX/WebRTC architecture is **unknown and blocked** (B018). The boundary can still be designed.

## 2. Problem being addressed
Keep provider specifics out of business logic so that Orange-specific details can be plugged in later.

## 3. Architectural constraints
Do not assume any Orange API, SIP configuration, PBX or WebRTC topology. No real calls. Nothing implemented until B018 is approved.

## 4. Available alternatives
- Code directly against a provider SDK: lock-in.
- **Ports and adapters**: a `TelephonyProvider` interface plus adapters (`fake` for tests; provider adapter later).

## 5. Recommended solution
**Only the boundary pattern is proposed here.** The provider, PBX and media-server choice is NOT decided and stays blocked on B018. A future `telephony` module would own: a call-control port (originate, answer, hold, mute, transfer, hang-up), normalised call events coming in through webhook/AMI/ESL adapters, and a browser-softphone integration contract. Business modules (`calls`, `customers`) depend only on the port.

## 6. Reasoning and trade-offs
Lets the rest of the system be designed and tested before the Orange details arrive.

## 7. Approved technical decision
_None yet. Status is Proposed; awaiting project-owner approval._

## 8. Security implications
Signed or authenticated provider callbacks; SIP credentials only in secrets management; TLS/SRTP where supported.

## 9. Performance implications
Media never passes through Django.

## 10. Maintainability and scalability implications
Provider changes are isolated to one adapter.

## 11. Related BRDs
[B004](../BRDs/B004-office-based-and-remote-working.md), [B005](../BRDs/B005-browser-based-calling-without-physical-desk-phones.md), [B018](../BRDs/B018-telephony-carrier-and-connectivity-model-orange.md), [B019](../BRDs/B019-phone-numbers-lines-and-concurrent-call-capacity.md), [B020](../BRDs/B020-inbound-routing-queues-and-ivr-design.md), [B021](../BRDs/B021-outbound-dialing-modes-and-compliance.md)

## 12. Related TDRs
[T002](./T002-modular-monolith-architecture.md), [T009](./T009-real-time-communication-django-channels.md), [T012](./T012-call-recording-storage.md)

## 13. Impacted components
Future telephony module.

## 14. Risks and limitations
Port design may need revision once provider capabilities are known.

## 15. Implementation and verification considerations
A fake adapter enables end-to-end tests without real calls.

**2026-12-12 (Phase 3A, [T021](./T021-simulated-telephony-presence-and-call-operations.md)):** the boundary pattern is used by the owner-authorised Phase 3A work.
- `apps.telephony.ports.TelephonyProvider` is the port.
- `apps.telephony.simulated.SimulatedProvider` is the only adapter; its commands are no-ops.
- `apps.calls` depends only on the port, and normalised `ProviderEvent`s enter through `calls.services.apply_provider_event`.

This TDR stays **Proposed**: the real provider, the PBX or media model, the softphone contract, the event-ingestion endpoint and transfer remain undecided (B018).

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Boundary pattern used with a simulated adapter by T021 (Phase 3A). Real provider still blocked on B018 | Proposed (owner acceptance outstanding) |
| 2026-12-14 | Boundary v2: full command set, normalised events, health, signed event intake, failure handling | Proposed (pattern implemented, T025) |
