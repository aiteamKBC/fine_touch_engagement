# Telephony provider acceptance checklist

Use with [README.md](./README.md). Run only in an environment the owner has authorised for real calls, with test numbers agreed with the provider. Record the date, environment, tester and evidence (call ids, timeline screenshots, diagnostics) for each line. **Every line is open until it is run with the real provider.** Results from the test adapter do not count.

## A. Prerequisites
- [ ] Carrier and product decided (B018); numbers and capacity known (B019); `FTEC_CC_MAX_CONCURRENT_CALLS` aligned with the contracted channels.
- [ ] Provider adapter merged, reviewed and registered; a TDR revision records it (T011/T025).
- [ ] Application served over HTTPS; webhook secret or provider scheme configured; event endpoint reachable by the provider only.
- [ ] Cloud Redis available (live updates and the background worker), or the fallback explicitly accepted.
- [ ] Diagnostics show the adapter as healthy, event intake enabled and the signing key set.
- [ ] Every agent passes the audio-device check over HTTPS with a headset.

## B. Inbound
- [ ] A call to the published number enters the queue and rings the longest-idle available agent; the caller hears the agreed greeting or ringback.
- [ ] Answer: two-way audio within the agreed delay; talk time starts at answer.
- [ ] Decline, and an unanswered offer after the ring time: the caller stays connected and the next agent is offered the call.
- [ ] The caller hangs up while waiting: the call is recorded as missed and a callback is created.
- [ ] Queue timeout and all-lines-busy behave as configured; a callback is created.
- [ ] An agent in after-call work, on a call or not Available is never offered a call.

## C. Outbound
- [ ] A manual number, a callback and a follow-up each place a call with the agreed caller ID.
- [ ] Answered, no answer, busy and failed outcomes are each reported and shown correctly.
- [ ] Hanging up from either side ends the call on both sides.

## D. In-call controls
- [ ] Hold and resume (the caller hears the agreed hold treatment); mute and unmute.
- [ ] DTMF: digits reach an IVR or a test line correctly; the timeline shows only the count.
- [ ] Blind transfer to a colleague; attended transfer with consultation, then complete; attended transfer cancelled (the agent resumes the caller).

## E. Resilience
- [ ] Repeated and out-of-order events change nothing (compare the timeline with the provider's records).
- [ ] An agent's network drop: the call is ended or recovered as agreed; the agent is shown offline; no call or agent stays stuck.
- [ ] Provider API unavailable: commands fail visibly (diagnostics counter, call timeline), and the application keeps working.
- [ ] Rejected signatures and stale timestamps are refused (401) and counted in diagnostics.

## F. Figures and records
- [ ] Overview, call history and performance match the provider's call records for the test window.
- [ ] Test calls made before go-live are excluded or clearly labelled.

## G. Recording (only if B024, B025 and B016 are approved)
- [ ] The consent announcement plays as approved; the recording becomes available; playback is permission-gated and audited.
