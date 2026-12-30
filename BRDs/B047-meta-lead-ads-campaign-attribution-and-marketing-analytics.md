# B047 — Meta Lead Ads, campaign attribution and marketing analytics

| Field | Value |
|---|---|
| **ID** | B047 |
| **Created** | 2026-12-29 |
| **Last updated** | 2026-12-29 |
| **Status** | Approved for direction and local implementation; **implemented locally with simulated lead data and synthetic insights, not committed, not deployed**. **Live lead retrieval, ad-insight import and any conversion event sent to Meta not approved** (§8b) |
| **Priority** | P2 |
| **Approval basis** | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29: Meta Lead Ads, campaign attribution, ad analytics and sales conversion reporting, integrated with the existing lead capture, qualification and follow-ups |

## 1. Business context
- Fine Touch advertises on Facebook and Instagram. Ads lead to instant forms (Lead Ads), to conversations (click-to-message ads on Messenger, Instagram and WhatsApp) or to comments on ad posts.
- The CRM already holds opportunities with follow-ups (B036, B041 pipeline), the sales workspace (B043) and native orders (B041).
- Nothing connects an ad to the enquiry, quotation or order it produced, so the cost per lead and the return on ad spend are unknown.

## 2. Problem statement
- Lead Ads submissions are handled outside the CRM and may be lost or followed up late.
- Click-to-message conversations do not keep the ad that started them.
- Ad spend cannot be compared with the sales it produced.

## 3. Business objective
Every lead from Meta becomes a followed-up opportunity in the CRM, and the business can see, per campaign and ad, the leads, conversations, quotations and native orders produced, against the spend.

## 4. Approved requirements
Conversation handling is in B045 and identity rules in B046; they are not repeated.

### 4.1 Lead Ads
1. Each Lead Ads submission notified by Meta is recorded once (`leadgen_id`), with form, ad, ad set and campaign identifiers.
2. The form fields are retrieved from Meta only when lead retrieval is approved for the CRM app (setting off by default). Until then the submission stays **retrieval not approved** and is retried after approval. Locally, the simulated provider returns fixture data.
3. Kept fields are minimised: full name, phone, e-mail and the form answers (B046 §4.5).
4. Processing:
   - phone and e-mail are normalised; when the phone belongs to exactly one active customer, the lead is attached to that customer;
   - otherwise no customer is created: the opportunity holds the contact name and number as an unregistered enquiry (B036 rules);
   - an attribution record (lead ad, with the ad identifiers) is created;
   - an owner is chosen by the conversation routing rules (T035) and an **opportunity** is opened (source channel *Meta lead ad*, kind enquiry) with a follow-up due within the first-response target;
   - when nobody is eligible, the submission waits as **awaiting assignment**, and is assigned from the Lead Ads screen by an employee holding both the marketing permission and the work-supervision permission (Super Admin today).
5. A repeated submission is ignored as a duplicate. A failed submission can be retried.
6. Qualification, follow-ups and closing use the existing opportunity pipeline (B041) unchanged.

### 4.2 Attribution
| Source | Captured from | Linked to |
|---|---|---|
| Lead ad | Lead Ads submission | Customer (if identified), opportunity |
| Click-to-message ad | Messenger or Instagram referral; WhatsApp referral with the click identifier (`ctwa_clid`) | Conversation (its reply window follows the ad rule, B045 §4.4), customer when linked |
| Ad comment | Comment on a post known to be an ad | Conversation |
| Organic message / organic comment | Everything else | Conversation |

Attribution records the campaign, ad set, ad, form, post, click identifier, source URL and headline. It never changes a customer's acquisition source recorded earlier (B043 §4.1.5).

### 4.3 Ad insights
Daily spend, impressions, clicks and leads per ad are imported from Meta's Insights API once `ads_read` access is approved (§8b). Locally, only synthetic rows are used. No import runs today.

### 4.4 Conversion reporting
1. Per campaign and ad, for a date range: spend, leads, conversations, opportunities, won opportunities, quotations, native orders and their revenue, cost per lead and return on spend.
2. **Revenue basis:** native (Engagement Center) orders that are **delivered or completed**, linked to the conversation or to an attributed customer within the attribution window (interim 30 days, configurable; §8b OC-15). Recorded or verified payments are not the basis; financial rules of B040–B044 are unchanged.
3. **Website sales are not attributed**: there is no reliable link between an ad and a website order. This is stated on the report.
4. Amounts are visible only with `messaging.view_marketing` (Super Admin).

### 4.5 Conversions sent back to Meta
Sending CRM events (leads, purchases) to Meta's Conversions API is **not implemented** and needs a separate owner decision (privacy, consent and hashing rules; §8b OC-10).

## 5. Options considered
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Export leads manually from Meta | No integration | Late follow-up; no attribution |
| **B. Lead Ads webhook, retrieval when approved, opportunities through the existing pipeline; attribution records; insights import; native-order revenue only** (chosen) | Reuses B036/B041; honest revenue basis | Needs `leads_retrieval` and `ads_read` approval |
| C. Also attribute website orders by customer match | Larger revenue figures | No reliable link; would overstate return on spend |

## 6. Agent recommendation
Option B; Conversions API only after OC-10.

## 7. Reasoning
It keeps every lead inside the existing follow-up discipline and reports only revenue the CRM can trace.

## 8. Final owner-approved decision
The owner prompt of 2026-12-29 approves the direction (§4.1–§4.4) and its local implementation with simulated data.

### 8b. Decisions still open
| ID | Decision |
|---|---|
| OC-1 / OC-12 | Ad account access, `leads_retrieval` and `ads_read` approval (B045) |
| OC-4 | Retention of lead submissions and attribution data (B025); Meta's own availability window for lead data is unconfirmed |
| OC-10 | Conversion events sent to Meta (Conversions API): whether, which events, consent and hashing |
| OC-15 | Attribution window and model (interim: 30 days, last known touch per conversation or customer) |

## 9. Acceptance criteria
- [x] Lead submission parsing, duplicate detection and the "retrieval not approved" state (offline tests).
- [ ] Lead → opportunity with owner, awaiting-assignment queue, attribution and the conversion report against a database: **BLOCKED** ([test scenarios](../Engineering/integration/omnichannel-test-scenarios.md)).

## 10. Dependencies and related BRDs
- **Depends on:** B045, B046, B036, B041.
- **Related:** B031 (reporting), B017 (no ad budget is decided here).

## 11. Related technical decisions
T036 (attribution and marketing data), T033, T035.

## 12. Impact on existing requirements
`leads.0005` adds the source channels *facebook*, *instagram* and *Meta lead ad* to opportunities; nothing else in the opportunity rules changes.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-29 | Created; direction and local implementation approved; live retrieval, insights import and Conversions API not approved | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 |
| 2026-12-29 | Validated on an isolated database; defects fixed; evidence recorded in §14 | Owner prompt "B045–B048 — Final Validation & Release Readiness", 2026-12-29 |

## 14. Implementation and verification status
**Implemented locally on 2026-12-29 with simulated data; not committed, not deployed.** `apps.messaging.leadads`, `attribution`, `analytics`; Lead Ads queue and campaign performance screen (`/crm/marketing`). Lead-ads list never returns phone or e-mail. Database scenario `test_lead_ad_becomes_an_opportunity` **BLOCKED**.

**Isolated validation (2026-12-29, owner prompt "B045–B048 — Final Validation & Release Readiness").** Run on a disposable local PostgreSQL 18 container with synthetic data only (owner-approved one-off exception, ENVIRONMENTS §5); no production or shared-database access, no Meta or n8n connection (socket guard: 0 blocked attempts). All migrations applied from empty, rolled back and re-applied, including the new `messaging.0003_privacy_erasure`; existing rows unchanged. Messaging tests (database and offline): 261 OK; the 85 documented database scenarios executed ([map](../Engineering/integration/omnichannel-db-scenario-map.md)), 82 PASS and 3 PASS* pending owner question OC-16. Full backend regression on the isolated database: 1,641 tests, the same pre-existing failures as the baseline at HEAD (1,380 tests), 0 new. Browser: all 19 end-to-end scenarios run in Arabic and English on desktop and mobile; 17 defects found and fixed in scope, re-verified in a second browser run (18 PASS, 1 PARTIAL for a data state the database cannot hold); frontend 447 tests, typecheck, lint, format and build pass. Evidence and browser results: [validation report](../Engineering/integration/omnichannel-validation-report.md); deployment and activation: [runbook](../Engineering/integration/omnichannel-release-runbook.md). Still not committed, not deployed, migrations not applied to the shared database, every live switch off. Defects fixed in scope: comments on an ad post now carry the ad, ad set and campaign; repeated click-to-message referrals no longer duplicate attribution; row lock in Lead Ads retrieval narrowed to the submission.
