# Telephony provider handover package

Last updated: 2026-12-14 · Governing: [T025](../../../TDR/T025-pre-telecom-operations-provider-boundary-and-customer-directory.md), [T011](../../../TDR/T011-telephony-integration-boundary-provider-neutral.md), [T026](../../../TDR/T026-recording-processing-and-quality-evaluation-foundation.md); business decisions [B018](../../../BRDs/B018-telephony-carrier-and-connectivity-model-orange.md) (carrier, Blocked), [B019](../../../BRDs/B019-phone-numbers-lines-and-concurrent-call-capacity.md)–[B023](../../../BRDs/B023-missed-call-and-callback-policy.md) (interim defaults), [B024](../../../BRDs/B024-call-recording-coverage-and-consent.md), [B016](../../../BRDs/B016-hosting-location-data-residency-and-regulatory-compliance.md).

**Audience:** the telecom provider's technical team and the engineer who will write the provider adapter.

**What this is:** the Engagement Center's side of the integration: what the application already does, and what it needs from the provider.

**What this is not:** a description of any provider's product. **No provider has been selected, and no provider API, credential, SIP detail, codec list or signature scheme is assumed here.** Every provider-specific item is a question in §8.

Acceptance checklist: [ACCEPTANCE_CHECKLIST.md](./ACCEPTANCE_CHECKLIST.md).

## 1. Architecture in one paragraph
The Engagement Center is one Django application (modular monolith) with a React browser workspace, hosted on the company's Linux server with a cloud PostgreSQL database. Call control and call state live in the application. The provider sits behind one **port**: the application sends commands, and the provider reports what happened as **events**. Audio (media) never passes through the application server: it flows between the provider and the agent's browser (or another agent endpoint the provider supplies). The application keeps working the same way before and after the provider is connected. Connecting a provider means:
1. writing one adapter;
2. configuring the network and media;
3. passing the acceptance checklist.

```mermaid
flowchart LR
  subgraph EC["Engagement Center (application server)"]
    API["REST API + workspace"] --> SVC["calls.services<br/>queue · routing · lifecycle"]
    SVC -- "commands (after commit)" --> AD["provider adapter<br/>(to be written)"]
    WH["signed event intake<br/>/api/v1/telephony/providers/&lt;code&gt;/events/"] --> SVC
  end
  AD -- "provider API" --> PRV["Telecom provider"]
  PRV -- "events (HTTPS)" --> WH
  PRV <-. "media (not through the server)" .-> BR["Agent browser / endpoint"]
  PSTN["Customers (PSTN / mobile)"] <--> PRV
```

## 2. What already works (provider-independent)
The following is implemented in the production application and verified offline with a test adapter (no telephone network):
- **Agent workspace:**
  - availability;
  - incoming offer with ringing alert;
  - outgoing calls (manual number, callback, follow-up), with preview dialling only;
  - answer, decline, hold, resume, mute, unmute and hang up;
  - in-call keypad (DTMF);
  - blind and attended transfer to a colleague;
  - live call timeline and caller identification;
  - outcome, lead capture and follow-ups;
  - after-call work (60 s);
  - audio-device check with microphone level and speaker test.
- **Queue and routing:**
  - one FIFO queue;
  - longest-idle available agent;
  - offer timeout with requeue;
  - queue timeout;
  - a capacity limit (3 simultaneous calls by default);
  - one active call per agent, enforced by the database;
  - missed calls create callbacks.
- **Operations:**
  - live overview: agents, devices, live and waiting calls;
  - call history and details;
  - performance figures, with test calls excluded;
  - restricted diagnostics.
- **Reliability:**
  - provider commands are sent only after the database commit;
  - provider events are idempotent (duplicate event ids have no effect) and out-of-order events are recorded without changing state;
  - a maintenance cycle clears lost connections and timeouts;
  - live updates fall back to polling.

What is **not** verified: anything that needs a real network, real media or the provider. Simulated success is not evidence of telephone readiness.

## 3. Commands the adapter must implement
Signatures are in `backend/apps/telephony/ports.py` (`TelephonyProvider`). Each command is asynchronous: its result arrives later as an event. A command that fails raises `ProviderError(code)`; the application records it as a `provider_error` call event and shows it in diagnostics.

| Command | When the application sends it | Expected provider effect |
|---|---|---|
| `new_call_id(call_id)` | before an outbound call | the provider's identifier for the call (or a client reference the provider echoes back) |
| `originate(provider_call_id, to_e164, agent)` | the agent places a call | ring the customer; connect the agent's endpoint |
| `connect_agent(provider_call_id, agent)` | the queue offers an inbound or transferred call to an agent | ring that agent's endpoint for the call |
| `answer(provider_call_id)` | the agent answers | bridge the customer and the agent |
| `reject(provider_call_id)` | the agent declines an offer | stop ringing that agent; **keep the customer waiting** (the application re-offers the call) |
| `hangup(provider_call_id)` | the agent ends the call | release the call |
| `hold` / `resume` | agent controls | hold (with music or silence, to be agreed) and resume |
| `mute` / `unmute` | agent controls | stop and restore the agent's audio towards the customer |
| `send_dtmf(provider_call_id, digits)` | keypad on a connected call | send RFC 4733 / in-band tones (to be agreed); digits `0-9 * #`, up to 32 per request |
| `transfer(provider_call_id, target, mode)` | transfer to a colleague (`blind` or `attended`) | move the customer to the target agent's endpoint; attended means a consultation leg first |
| `start_recording` / `stop_recording` | **only** if an approved recording policy enables it (B024; off today) | record the call |
| `fetch_recording(provider_recording_id)` | after `recording_available` | the audio as a stream |
| `health()` | diagnostics | `healthy`, `unreachable` (with a short reason) or `configured` |

`AgentEndpoint` carries only the agent's id today. The adapter maps it to the provider's identity for that agent (for example a SIP user or a WebRTC client). That mapping depends on the provider's model (§8).

## 4. Events the provider must deliver
The adapter normalises provider notifications into `ProviderEvent(provider, provider_call_id, provider_event_id, event_type, occurred_at, from_e164, to_e164, payload)`.

| `event_type` | Meaning |
|---|---|
| `ringing` | a new inbound call arrived (for a call the application does not know: it enters the queue), or an outbound call is ringing |
| `answered` | the customer answered an outbound call |
| `hangup` | the customer ended the call |
| `no_answer` | an outbound call was not answered |
| `busy` | an outbound call reached a busy line |
| `abandoned` | the caller hung up before reaching an agent |
| `failed` | the provider could not set up or keep the call |
| `recording_available` | a recording can be fetched (payload: recording id, duration) |

**Requirements on the events:**
- **Identity:** every event carries a stable, unique event id (idempotency) and the provider's call id. Inbound `ringing` carries the caller's number in E.164 when presented.
- **Timing:** timestamps are UTC, or have an explicit offset.
- **Delivery:** events are delivered at least once. Duplicates are fine; the application ignores them by event id.
- **Order:** events may arrive out of order. Late events are recorded but do not move the call backwards.

## 5. Event delivery and security
- **Endpoint:** `POST https://<application host>/api/v1/telephony/providers/<code>/events/`. It is **closed (404)** until an adapter with event support is installed and `FTEC_TELEPHONY_WEBHOOK_SECRET` is set.
- **Authentication:** the application's default verifier expects `x-ftec-timestamp` (Unix seconds) and `x-ftec-signature` = hex HMAC-SHA256 of `timestamp + "." + raw body` with a shared secret, within ±300 s, each signature usable once. If the provider has its own documented scheme, the adapter implements that scheme instead (`verify_webhook`). **Which scheme applies is a question for the provider.**
- **Limits:** body ≤ 64 KiB; rate limit (default 600/min, configurable).
- **Responses:** 200 with counts; 401 or 400 without detail on rejection.
- **Network:**
  - HTTPS only, with a publicly trusted certificate on the application host;
  - the provider's source IP ranges, if published, can be allow-listed at the reverse proxy;
  - outbound calls from the application to the provider's API need egress from the Linux server.

## 6. Media, browser and devices
- Agents work in a desktop browser (current Chrome, Edge or Firefox) over **HTTPS** (required for microphone access), with a headset.
- **Before a shift:** the workspace already checks microphone permission, device choice, input level and speaker output, and reports only the result category.
- **Media boundary:** in the browser, `frontend/src/features/media/session.ts` (`ProviderMediaSession`) is where the provider's media client (for example a WebRTC SDK) plugs in. Until then it reports "call audio not connected", and the UI says so on every call.
- **Questions for the provider:**
  - codecs and bandwidth per call;
  - STUN/TURN and firewall ports;
  - jitter and latency expectations;
  - echo cancellation;
  - reconnection behaviour on network loss;
  - whether media can run over TURN/TLS on 443 for restrictive networks.

## 7. Configuration owned by the application
- **Call-centre settings** (`FTEC_CC_*`, Engineering/ENVIRONMENTS.md §2):
  - simultaneous calls (default 3, to be aligned with the contracted channels);
  - queue length and wait;
  - ring time per agent;
  - after-call work;
  - callbacks;
  - dialling mode (preview only).
- **Provider selection:** `FTEC_TELEPHONY_PROVIDER` (today `simulated` or `none`). A new adapter adds its code to `apps/telephony/registry.py`.
- **Secrets** (API keys, the webhook secret) live only in the server's environment or secret store. They are never committed, logged or shown in diagnostics.

## 8. Information required from the provider (open)
1. Product and connectivity model: SIP trunk, hosted PBX/contact-centre platform or WebRTC/CPaaS (B018).
2. Call-control API: authentication, command set, rate limits, sandbox, error codes.
3. Event notifications: format, delivery guarantees, retries, signature scheme, source IP ranges.
4. Agent endpoints: how a browser agent registers (SDK, SIP over WebSocket, credentials per agent), and the codecs and network ports required.
5. Numbers: published numbers (DIDs), caller ID presentation for outbound calls, number portability (B019).
6. Capacity: contracted simultaneous channels and the behaviour when they are exceeded (B019).
7. Queueing: whether the provider holds waiting callers (announcements, music) while the application routes, or must hand every call to an agent immediately (affects `connect_agent` and `reject`).
8. Transfer: supported modes (blind, attended), and whether external transfer is possible.
9. DTMF: method (RFC 4733 or in-band).
10. Recording: availability, format, storage location and retention, retrieval API, consent announcements (B024, B016, B025).
11. Service: availability targets, support hours, test environment, test numbers and cost of test calls.
12. Compliance: lawful-interception, data-location and consumer-protection obligations relevant to the selected market (B016).

## 9. Blockers before the first real call
- **Business decisions:** carrier and product (B018), numbers and capacity (B019). For recording also B024, B025 and B016.
- **Provider information:** §8, items 1–9.
- **Infrastructure:**
  - HTTPS on the application host;
  - cloud Redis for real-time push and background workers (otherwise polling and request-triggered maintenance apply);
  - deployment to the Linux server (not authorised yet).
- **Engineering, after the information arrives:**
  - the adapter (commands and event mapping);
  - the browser media client behind `ProviderMediaSession`;
  - the provider's signature scheme;
  - network and TURN configuration;
  - acceptance tests with real calls in an authorised environment;
  - database-backed concurrency tests on an isolated database.
