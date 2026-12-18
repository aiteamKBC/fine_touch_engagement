# T026 — Recording, processing and quality-evaluation foundation

| Field | Value |
|---|---|
| **ID** | T026 |
| **Created** | 2026-12-14 |
| **Last updated** | 2026-12-14 |
| **Status** | **Implemented (foundation only)**: recording capture is **off**, storage is **disabled** and no transcription or summary engine is approved, so nothing in this TDR is operational. Database tests are blocked (§15). |
| **Approved by owner** | Yes, for the foundation: owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §11, with the clarification "Real Production System, Not a Simulation Product" (2026-12-14). Recording policy, consent, retention, processing location and engines are **not** approved (B024, B025, B026, B016). |
| **Supersedes / Superseded by** | Implements the storage and processing boundaries proposed in T012 and T013 without deciding the open questions those TDRs depend on. |

## 1. Technical context
T012 (recording storage) is Blocked and T013 (AI processing boundary) is Proposed. Both wait on open business decisions:
- B024: recording coverage and consent;
- B025: retention;
- B026: AI processing location and consent;
- B016: hosting location and data residency.

The owner asked for the parts that do not depend on those decisions: recording metadata, restricted playback, processing status, transcription and summary jobs for Egyptian Arabic and English, QA evaluation and analytics. It must be done without recording real calls, transmitting customer audio or enabling any external service.

## 2. Problem being addressed
When the provider and the policy decisions arrive, recordings and their processing must slot into the production application. That means no second implementation and no rewrite of permissions, auditing or the agent and supervisor screens.

## 3. Architectural constraints
- T002/T003: the modules `recordings` and `quality` communicate through services and selectors only.
- T011: recordings are announced by the provider adapter (normalised event `recording_available`). No provider format is assumed.
- T014: playback is a privileged, audited action.
- AGENTS.md §5: no external AI APIs, no paid resources, no real calls, no real customer audio.
- No new dependency.

## 4. Available alternatives
1. **Wait for B024/B026 before building anything.** This leaves the provider integration with a schema, permission and UI gap.
2. **Build with a default policy switched on.** This would decide B024 without the owner. Rejected.
3. **Build the foundation with every switch off and an explicit registry of approved engines and backends.** Chosen.

## 5. Recommended solution
Alternative 3.

## 6. Reasoning and trade-offs
- Every switch has a single safe value today:
  - `FTEC_RECORDING_POLICY` accepts only `off`;
  - `FTEC_TRANSCRIPTION_ENGINE` and `FTEC_SUMMARY_ENGINE` accept only `disabled`.
- Enabling anything later is a reviewed change to an allow-list, never a configuration typo.
- The cost is some code that cannot run end-to-end until the decisions are made. It is covered by offline tests with in-memory fakes.

## 7. Approved technical decision

### 7.1 Recording metadata (`recordings_recording`)
- **Origin:** a provider `recording_available` event registers a recording against its call, only when the recording policy allows capture. With policy `off` the event is stored on the call timeline and nothing else happens.
- **Fields:** status (`pending` → `available` / `failed`), storage backend and key, content type, size, SHA-256, duration, and `is_test` (inherited from a test call).
- **Uniqueness:** one row per provider recording id.

### 7.2 Storage (`recordings.storage`)
- **Port:** `save(key, stream)` and `open(key)`.
- **Backends:**
  - `disabled` (default): every operation fails with `storage_unavailable`.
  - `filesystem`: an absolute directory on the application server (`FTEC_RECORDING_STORAGE_DIR`), with path-traversal protection and a SHA-256 computed while writing.
- Object storage is a future backend. It needs a B016/B017 decision on location and cost.

### 7.3 Restricted playback
- **Endpoint:** `GET /api/v1/operations/recordings/<id>/audio/`.
- **Who:** requires `recordings.play_recording`, seeded to Super Admin only.
- **Audit:** every attempt on an existing recording, successful or refused, is written to the audit log (`recordings.playback`) with the user, the recording, the call and the result. An unknown id returns 404.
- **Response:** streamed with `Cache-Control: no-store`.
- **Browser:** the UI creates the audio element only after the user presses Play, so opening a call does not fetch audio.

### 7.4 Processing jobs (`recordings_processingjob`)
- **Kinds:** `transcription` and `summary`.
- **Languages:** `ar-EG` (Egyptian Arabic), `en`, `auto`.
- **Statuses:** `queued` → `running` → `succeeded` / `failed`.
- **Limits:** one active job per recording and kind; a succeeded job must have a result.
- **Who can request:** `recordings.manage_processing` (Super Admin).
- **Engines:** come from a registry (`TRANSCRIPTION_ENGINES`, `SUMMARY_ENGINES`) that today contains only `disabled`. An unknown code stops start-up with `ImproperlyConfigured`. With the disabled engine a request is refused with `processing_unavailable`, so no job is queued that could never run.

### 7.5 Quality evaluation (`quality_qualityevaluation`)
- **Scorecard:** versioned (`quality.scorecard`). Version `v1` is a **proposed** starting scorecard (seven weighted criteria) awaiting owner confirmation under B026/B031. A new version is added for any change, and past evaluations keep their version.
- **Workflow:**
  - evaluations are `draft` or `submitted`; submitted is final, scored and visible to the agent;
  - one evaluation per call and evaluator;
  - an evaluator cannot evaluate their own call.
- **Permissions:**
  - reading requires `calls.view_operations`;
  - writing also requires `quality.evaluate_calls` (Super Admin);
  - agents see their own submitted evaluations.

### 7.6 Analytics (`calls.analytics`)
- **Source:** computed from recorded calls, presence history, outcomes and submitted evaluations. No figure is invented.
- **Test calls:** excluded unless explicitly included, and the UI labels included test data.
- **Range:** limited to 92 days per request.

## 8. Security implications
- Playback is the only route to audio. It is permission-gated, audited and not cached.
- Storage keys are generated server-side, never taken from user input.
- Diagnostics show only whether recording, storage and engines are enabled, never paths or secrets.
- No audio, transcript or customer data leaves the server: no external engine exists in the registry.

## 9. Performance implications
- Playback streams in chunks.
- Fetch and processing run as Celery tasks when cloud Redis exists (T010). Without it they are not scheduled, and the diagnostics page shows that background processing is not configured.

## 10. Maintainability and scalability implications
- New storage backends and engines are added as registry entries behind the existing ports, each with its own TDR.
- Scorecards are versioned data, not schema changes.

## 11. Related BRDs
B024 (Open), B025 (Open), B026 (Open), B016 (Open), B017, B030, B031, B015.

## 12. Related TDRs
T011, T012, T013, T014, T010, T020, T025.

## 13. Impacted components
- `apps/recordings`: models, storage, engines, services, tasks and API.
- `apps/quality`: models, scorecard, services and API.
- `apps/calls`: analytics, diagnostics, and the `recording_available` event.
- Migrations `recordings.0001`/`0002` and `quality.0001`/`0002`.
- Frontend: `CallReviewPanels`, `PerformancePage` and `TelephonyDiagnostics`.

## 14. Risks and limitations
- **Not operational:** nothing records, stores or processes audio until B024, B025, B026 and B016 are decided and a provider delivers recordings.
- **Scorecard:** the `v1` criteria and weights are a proposal.
- **Database behaviour unverified:** constraints and unique indexes are unverified on PostgreSQL by tests (§15).

## 15. Implementation and verification considerations
- **Offline tests** (`apps/calls/tests/test_pretelecom_offline.py`) cover:
  - storage path safety and hashing;
  - the disabled-storage and disabled-engine refusals;
  - the engine registry refusing unknown codes;
  - scorecard scoring;
  - analytics range validation;
  - endpoint authorisation.
- **Applied to the Fine Touch Neon database 2026-12-14:** migrations `recordings.0001`/`0002` and `quality.0001`/`0002`, after a read-only target and plan verification. They created empty tables and seeded permissions. No recording, job or evaluation rows were created.
- **Database-backed tests:** BLOCKED (no isolated test database).

## 16. Decision and revision history
| Date | Change | Previous decision | New decision / status | Reason |
|---|---|---|---|---|
| 2026-12-14 | Created and implemented (foundation) | T012 Blocked, T013 Proposed | Foundation implemented, all capabilities switched off | Owner prompt "Pre-Telecom Integration Implementation" §11 |
| 2026-12-14 | Revised: management, validation and approval gate | Foundation | Recording list and audited download; engine results validated into one transcript shape and one summary/analysis shape (`normalise_segments`, `normalise_summary`) and shown only to users who may play recordings; QA queue and evaluation list; submission refused (`scorecard_not_approved`) until the owner approves a scorecard version (`APPROVED_VERSIONS`, empty) — drafts allowed. Still switched off: no recording, storage or engine enabled. No migration. | Owner prompt "Continue Real Application Development" §2–§3 |
| 2026-12-18 | Revised: policy enforcement and draft visibility | A provider announcement created a recording row and was fetched whenever storage was enabled; every evaluation, drafts included, was listed to every operations viewer | While the capture policy is `off`, announcements create no recording and no audio is fetched (O-05); drafts are visible only to their evaluator, submitted evaluations as before (O-06). Nothing activated; no migration | Owner prompt "Final Remediation and Deployment Readiness" |
