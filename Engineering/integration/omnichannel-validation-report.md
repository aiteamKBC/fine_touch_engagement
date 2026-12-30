# Omnichannel CRM — release-readiness validation report

Date: 2026-12-29. Owner prompt: "B045–B048 — Final Validation & Release Readiness".
Governing: [B045](../../BRDs/B045-omnichannel-conversations-and-unified-inbox.md), [B046](../../BRDs/B046-social-identity-consent-and-messaging-privacy.md), [B047](../../BRDs/B047-meta-lead-ads-campaign-attribution-and-marketing-analytics.md), [B048](../../BRDs/B048-conversation-automation-existing-bots-and-ai-assistance.md); [T033](../../TDR/T033-meta-integration-boundary.md)–[T036](../../TDR/T036-attribution-and-marketing-data.md); B041–B044 for the reused sales flows.
Related: [test scenarios](./omnichannel-test-scenarios.md), [database scenario map](./omnichannel-db-scenario-map.md), [runbook](./omnichannel-release-runbook.md), [Meta setup](./omnichannel-meta-setup.md), [schema](../schema/omnichannel-messaging.md).

**Verdict: READY WITH NOTES** for deploying the release with every live integration switched off (runbook Part 1, after owner approval). **Live Meta activation is NOT READY**: it waits on the owner decisions OC-1 to OC-17 and on the external Meta prerequisites (§10).

## 1. Isolated environment
| Item | Value |
|---|---|
| Database | Disposable Docker container `ftec-omni-validate` (image `postgres:18.7`, already present locally, nothing pulled), bound to `127.0.0.1:55433`, data on tmpfs. The owner chose this one-off exception to cloud-first (ENVIRONMENTS §5). The container was **removed** at the end of the validation |
| Databases inside it | `ftec_validate` (migrations and rollback), `test_ftec_validate` / `test_ftec_baseline` (test runs), `ftec_e2e` (browser runs) |
| Data | Synthetic only (`+1555…` phone numbers, `example.com`/`example.test` addresses, fixture Meta payloads, "(synthetic)" campaign and product names) |
| Target verification | The guarded `migrate` (`verify_target`) checked the role-level identity `isolated-local-project / -branch / -endpoint`. The settings modules assert host `127.0.0.1` and port `55433` before anything runs |
| Secrets | The repository `.env` was never loaded: backends ran from a mirrored copy of `backend/` with `load_dotenv` disabled, a throwaway secret key, and every `FTEC_DATABASE*`, `FTEC_META*` and `FTEC_MESSAGING*` variable removed. Throwaway webhook and MFA secrets were used for the browser runs |
| Network | A socket guard blocked and logged every non-loopback connection from Python. **No attempt was recorded** in any run: the log file was never created. Chrome ran headless with background networking and component updates disabled |
| Shared/production database | Not contacted. No Meta, n8n, website or bot connection |
| Other resources | The superseded `finetouch-ec` stack was not started and its volumes were untouched; no other container was touched. A foreign Vite process on port 5173 (started 2026-12-28) was left alone; the browser runs used port 5174 |

## 2. Migrations and rollback (executed)
| Step | Result |
|---|---|
| All migrations from an empty database | OK. Order: `leads.0005` after `leads.0004`; `messaging.0001` after `business.0008` and `orders.0003`; then `messaging.0002` and `messaging.0003` |
| Schema probe after forward | 16 messaging tables, 23 triggers, 4 trigger functions; `leads_opp_channel_valid` includes `facebook`, `instagram`, `meta_lead_ad` |
| `migrate messaging zero` + `migrate leads 0004` | No messaging tables, triggers or functions remain, and the original CHECK constraint is restored. Permissions and content types stay, as with every Django app, and are recreated on the next migrate |
| Re-apply | OK |
| `messaging.0003` cycle | forward → back to 0002 → forward → zero → forward: OK. The reverse restores the 0002 trigger functions |
| Existing-data compatibility | 5 opportunities and 7 customers were seeded before the omnichannel migrations. Their fingerprint (md5 `748f1622…`) was identical after applying all four migrations |
| Reverse refused once social data exists | With a Facebook opportunity present, `migrate leads 0004` failed atomically on `leads_opp_channel_valid`; `0005` stayed applied and the data was unchanged |
| `makemigrations --check` | No changes (final run) |
| `manage.py check` (validation settings) | No issues (final run) |

## 3. Database-backed tests (executed on the isolated database)
| Suite | Result |
|---|---|
| `apps.messaging`, all tests including tag `cloud` (final run) | **261 tests OK**, 0 failures, 0 expected failures |
| Documented database scenarios DB-01 … DB-85 | **85 executed**: 82 PASS and 3 PASS*. The PASS* scenarios (DB-20, DB-22, DB-29) are deliberate behaviour that differs from the scenario text (owner question OC-16). See the [map](./omnichannel-db-scenario-map.md) |
| Privacy (`test_privacy_db.py`) | Erasure refused while switched off; redaction keeps rows; agents refused; deletion callback (form-encoded; forged signature refused); public status; review and completion; retention; activation gate closed in production without approval |
| Browser-defect regressions (`test_validation_fixes_db.py`, 6 tests) | Employee names on assignment events; a bare end date includes the day; the account name on template rows; the campaign name in the Lead Ads queue; the currency on the campaign total; paging of deletion requests |
| Required topics | All covered by passing scenarios (map, groups A–H): duplicate webhooks, echoes, out-of-order statuses, failed sends and retries, identity conflicts, permissions, bot handover, window and tag restrictions, Lead Ads duplicates, attribution, handoffs to sales documents |

## 4. Regression (executed)
| Check | Result |
|---|---|
| Full backend suite, isolated database, **baseline** at HEAD `624f755` (exported with `git archive`) | 1,380 tests; 27 failures, 35 errors, 24 skipped |
| Full backend suite, isolated database, **current** working tree (final run, after every fix) | 1,641 tests; 27 failures, 35 errors, 24 skipped |
| Difference | The failing tests are **identical** (the same 57 test names in both runs): 0 new failures, and every one of the 261 added tests passes |
| Backend offline (`--exclude-tag=cloud`, validation settings) | 1,323 tests; 3 failures, all also failing in the baseline. They are offline tests that assert no database is configured, while the validation settings configure one |
| Ruff check and format (whole backend) | Clean (369 files) |
| Frontend vitest (final run, PowerShell) | **40 files, 447 tests passed** |
| Frontend typecheck, lint, format check | Clean |
| Production build | Built; only the pre-existing large-chunk warning |

The pre-existing failures are outside the omnichannel scope and were not changed. They surfaced because this was the first full run against a real database:
- `TransactionTestCase` flush failures, and the duplicate-email errors that follow from them (crm, realtime, release, calls);
- calls API tests refused 403 or not authenticated;
- B043 workspace database tests that use a Super Admin for opportunity outcomes (`outcome_not_allowed`);
- stale CRM contract and table-list tests (contract 2.6.0 vs 2.4.0);
- a merge test `FieldError` on `event_type`;
- a `sales_history` import count;
- the offline tests above.

They need separate triage (VN-1).

During one full vitest run, three unrelated test files (payments, sales workspace, record drawer) timed out at 5 s while the browser run was loading the machine. They passed when run alone and in the final full run.

## 5. Browser end-to-end (executed against the isolated backend)
- **Setup:**
  - Chrome was driven over the DevTools protocol: one context per user, and the Super Admin signed in with real TOTP.
  - Django `runserver` (127.0.0.1:8765) ran from the mirror against `ftec_e2e`, with Vite on 5174.
  - Events were injected through the real HMAC-signed webhook.
  - Redis is not configured, so live hints fell back to the 30-second poll, as designed; a read tick appeared after 27.6 s.
- **Coverage:** all 19 scenarios E2E-01 … E2E-19, in Arabic and English, desktop (1440×900) and mobile (390×844).
- **Screenshots:** `.local/omni_validate/e2e/screens/`:
  - first run: 236 files named `<scenario>_<lang>_<viewport>.png`;
  - re-verification: 125 files with the `R2_` prefix.
- **Mobile layout:** no horizontal overflow on any captured page.
- **Arabic screens:** no internal identifiers or codes after the fixes.

| Run | Result |
|---|---|
| First run | 12 PASS, 5 PASS with defects, 1 PARTIAL, 1 FAIL (E2E-17); 17 defects |
| After the fixes (re-verification of every defect, the privacy screens, and a 40-page regression pass by Agent and Super Admin in both languages and viewports) | All 17 defects verified fixed (D10 by the change in §6 #29, see the note there); privacy screens PASS; regression: 0 error alerts, 0 overflow |
| Final per-scenario status | **18 PASS, 1 PARTIAL** |

E2E-07 is PARTIAL because a phone number shared by two active customers is a state the database cannot hold (unique index `crm_contact_phone_unique`). The reachable case passes: the number gets an owner later, one candidate is shown, and the agent links it. Per-scenario detail is in the [test scenarios](./omnichannel-test-scenarios.md) Part B.

Selected evidence:
- E2E-01: WhatsApp reply with ticks Sent → Delivered → Read.
- E2E-02: composer refusals in business language.
- E2E-08: order `SO-2026-000001` created from a conversation and listed in Links.
- E2E-10: transfer with reason, close, reopen as cycle 2.
- E2E-12: the suggestion enters only the composer.
- E2E-19: an agent gets "not found" for another agent's conversation, and 403 or a redirect for administration, marketing, dashboard and team pages.
- Dashboard after the fixes: awaiting 11 and unassigned 1 equal the API and a database count; average first response "6 h 5 min" equals 21,952 s.

## 6. Defects found and fixed (omnichannel scope)
**From the database validation**

| # | Defect | Fix | Evidence |
|---|---|---|---|
| 1 | Sending failed: "FOR UPDATE cannot be applied to the nullable side of an outer join" | `outbound.deliver` and Lead Ads retrieval lock only their own row | Send and retry scenarios |
| 2 | Append-only triggers made the deletion callback and any retention impossible to honour | `messaging.0003_privacy_erasure` + `privacy.py`: audited redaction under a transaction-local flag, contact erasure, deletion-request review and status, retention that redacts in place. All switched off until decided (OC-17) | Privacy tests, trigger tests, migration cycle |
| 3 | The deletion status URL pointed to no page, and was empty without `FTEC_APP_BASE_URL` | Public status endpoint and page; the request origin is used as a fallback | Privacy tests; browser |
| 4 | No owner gate: the provider and switches alone would go live | `activation.py`, `FTEC_MESSAGING_ACTIVATION_APPROVAL` | Offline and database tests |
| 5 | An invalid provider or an enabled AI engine was detected only at first use | Start-up checks `messaging.E001`, `messaging.E002` | Offline tests |
| 6 | Comments on an ad post lost the ad, ad set and campaign | `attribution.known_ad_of_post` | Database scenario |
| 7 | A standby message did not mark the other app as thread owner | `intake.apply_message` | Database scenario |
| 8 | A repeated click-to-message referral duplicated attribution | Reused by conversation, source, ad and click id | Database scenario |
| 9 | Replaying "create customer" failed instead of returning the customer | Idempotent through the audit record | Database scenario |
| 10 | The automation intake response showed the pre-processing status | Refreshed after processing | Database scenario |
| 11 | Health marked every account failing when any account failed | Failures per account | DB-69 |
| 12 | Scenario tests used stale dates, a Super Admin without the call permission, and no report period | Tests corrected | 261 OK |
| 13 | Frontend: privacy features had no screens | Removed-content placeholder, erase dialog (disabled while off), deletion-request tab, privacy health card, public status page `/data-deletion/:code`, Arabic and English | `MessagingPrivacy.test.tsx` (10); browser |

**From the browser validation (all re-verified in the browser)**

| # | ID | Defect | Fix |
|---|---|---|---|
| 14 | D1 | The timeline showed a user id and the untranslated "platform" | Server adds `from_name`/`to_name` for assignment events; screen shows names and translated system reasons |
| 15 | D2 | After a transfer, the agent kept a stale, actionable conversation | Returns to the list when the employee loses the conversation |
| 16 | D3 | List preview showed `[story_mention]` | Kind translated in the inbox and Customer 360 |
| 17 | D4 | "Return to the automated assistant" offered on WhatsApp and failing | Hand-back and take-over offered only on Messenger and Instagram; WhatsApp shows an explanation (bot coexistence is OC-2) |
| 18 | D5 | No reason given for a missing private reply | Reason shown (expired or already used) |
| 19 | D6 | Dashboard and My work read other field names than the API: response times "—", awaiting and unassigned 0 | Screens read the documented names |
| 20 | D7 | A report ending "today" excluded today | A bare `to` date includes the whole day; daily spend aligned |
| 21 | D8 | Per-account event columns always 0 | Service-wide event cards; per-account table keeps the real per-account figures |
| 22 | D9 | Template account column "—" | `channel_account {id, display_name}` added to template rows |
| 23 | D11 | Workspace did not show it came from a conversation | Line with a link back to the conversation |
| 24 | D12 | Labels and captions shown twice | Each fact once |
| 25 | D13 | Lead Ads queue "Unnamed campaign" | `campaign_name` from imported ad insights |
| 26 | D14 | Campaign total without currency | `totals.currency` when every campaign shares one |
| 27 | D15 | Arabic noun agreement with a number | Sentence reworded in both languages |
| 28 | D16 | About 8 s spinner before "not found" | No retry on 403/404 for conversations (now under 1 s) |
| 29 | D10 | The enquiry link in Links opened a drawer that ended in "no permission" for agents | Linked only for employees with `business.view_quotes`; plain text for others. Opening opportunities stays a B041 permission (not changed) |
| 30 | D17 | Reply-window badge shown where nothing can be sent | Hidden when sending is unavailable, closed, or owned by the other app |
| 31 | — | Opportunity source showed `facebook` raw | Labels for `facebook`, `instagram`, `meta_lead_ad` in Arabic and English |
| 32 | — | Frontend/backend health field names differed | Client accepts the server names |

**Notes**
- D10 was fixed after the second browser run and is covered by a frontend test.
- The Super Admin path was re-verified in the browser: the drawer opens with the full enquiry.
- The record drawer retries 403 responses (shared business component); recorded as VN-2.

## 7. Disabled integrations cannot affect the CRM
- **Defaults:** provider `disabled`, webhooks off, live sending off, AI `disabled`, media storage `disabled`, automation unset, activation approval empty, erasure off, retention 0.
- **Public endpoints:** without the activation approval, the webhook, deletion callback and automation endpoints answer 404 outside `test` (tested).
- **Existing CRM:** the baseline-versus-current regression shows no change in the existing tests. The 40-page browser regression showed no error.
- **Network:** no outbound connection attempt was recorded in any run.
- **Beat tasks:** they change nothing while the switches are off and retention is 0.

## 8. Changed-file inventory (working tree, not committed)
**Backend, new:**
- `backend/apps/messaging/`:
  - models, services, selectors, intake, outbound, routing, identity, policy;
  - attribution, leadads, analytics, automation, assist, media, health, registry;
  - parsing, signatures, permissions, vocabulary, tasks;
  - `activation.py`, `privacy.py`, `checks.py`;
  - adapters (disabled, simulated, meta);
  - the API (serializers, views, urls) and the `messaging_simulate` command;
  - migrations `0001`–`0003`;
  - tests: offline, database, scenario, privacy and `test_validation_fixes_db.py`, plus `db_support.py` and 20 Meta fixtures.
- `backend/apps/leads/migrations/0005_social_channels.py`.

**Backend, modified:**
- `config/settings/base.py`, `config/urls.py`;
- `apps/leads/vocabulary.py`;
- `apps/orders/` (`api/serializers.py`, `handover.py`, `vocabulary.py`, `work.py`, `workspace.py`).

**Frontend, new:**
- `features/messaging/` (`api.ts`, `components.tsx`, `privacy.tsx`);
- `pages/messaging/*`, including `EraseContactAction.tsx`, `DeletionRequestsSection.tsx`, `DataDeletionStatusPage.tsx`;
- `pages/Messaging.test.tsx`, `pages/MessagingPrivacy.test.tsx`.

**Frontend, modified:**
- `AppLayout.tsx`, `routes.tsx`;
- the auth, calls, orders and work APIs;
- the Arabic and English `common.json`;
- Customer 360, the customer pages, the sales workspace and its test, Team workload, My work.

**Documentation:**
- B045–B048 and T033–T036 (new);
- B016, B017, B025, B026, B028, B029, B032, B033, B043, T012, T013;
- `DECISION_QUEUE.md` and the BRD, TDR, Engineering and schema indexes;
- `API_CONTRACTS.md`, `ARCHITECTURE.md`, `DEPENDENCIES.md`, `ENVIRONMENTS.md`, `SECURITY.md`, `database.md`;
- `schema/messaging.md`, `schema/omnichannel-messaging.md`;
- `integration/omnichannel-*.md` (Meta setup, test scenarios, database scenario map, this report, runbook).

`AGENTS.md` carries the owner-authorised omnichannel paragraph from the implementation prompt; it was **not** changed during validation (§10).

**Not part of this release:**
- Validation tooling and evidence are under `.local/omni_validate/` (git-ignored).
- An untracked file `9pucesm205qonvj6gtkdb74r` at the repository root predates this work and was left untouched.

## 9. Final quality gates (after the last change)
- **Backend:**
  - messaging 261 OK (isolated database);
  - full suite 1,641 tests with 0 new failures;
  - offline: 3 failures, all in the baseline (§4);
  - ruff clean; `makemigrations --check` no changes; `manage.py check` no issues.
- **Frontend:** vitest 447/447; typecheck, lint and format clean; production build OK.

## 10. Open owner decisions and external dependencies
- **OC-1 … OC-15** ([DECISION_QUEUE](../../BRDs/DECISION_QUEUE.md)):
  - privacy and cross-border processing (B016);
  - retention (B025) and media storage (T012);
  - budget (B017);
  - consent and linking; service hours and targets;
  - Conversions API; AI scope;
  - templates and notifications; App Review;
  - bot coexistence (OC-2), including any WhatsApp hand-back to the n8n chatbot;
  - reconciliation of the "no real customer data" statements (OC-14).
- **OC-16** (new): three deliberate behaviours differ from the scenario text (DB-20, DB-22, DB-29).
- **OC-17** (new): the activation approval reference, switching on erasure, and the message and raw-payload retention periods.
- Authorisation to commit and deploy, and to apply `leads.0005` and `messaging.0001`–`0003` to the shared database (runbook Part 1).
- **AGENTS.md §7** is now factually behind; it needs owner approval to change. Proposed wording:
  - "Four migrations are prepared, not applied: `messaging.0001`–`0003` and `leads.0005`";
  - "validated on a disposable isolated database on 2026-12-29 ([report](Engineering/integration/omnichannel-validation-report.md)), including browser end-to-end tests; database-backed tests against the shared database remain BLOCKED by policy".
- **Production routing:** the public data-deletion status link `/data-deletion/<code>` needs the production web server to serve the SPA for unknown paths, as it does for the other application routes. Check this at deployment (runbook V-checks).
- **External:**
  - Meta business verification;
  - the separate CRM app and App Review, including the Human Agent feature;
  - system-user tokens;
  - the WhatsApp number decision;
  - agreement of the owners of the existing n8n chatbot and the Meta Comment Bot.

  Exact list: [runbook §2.2](./omnichannel-release-runbook.md).
- **VN-1:** triage the pre-existing database-test failures outside this scope (§4).
- **VN-2:** the shared record drawer retries 403 responses for several seconds (business component; outside this scope).
- **Note on B041 permissions:** agents cannot open the enquiries they record from a conversation; opening opportunities needs `business.view_quotes`. If agents should see them, that is an owner decision on B041.
