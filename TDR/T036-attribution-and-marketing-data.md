# T036 — Attribution and marketing data

| Field | Value |
|---|---|
| **ID** | T036 |
| **Created** | 2026-12-29 |
| **Last updated** | 2026-12-29 |
| **Status** | **Accepted for local implementation** (2026-12-29); **implemented locally, not committed, not deployed**; lead retrieval and insights import off; **Conversions API not implemented** (pending OC-10); database tests BLOCKED |
| **Approved by owner** | Yes, for local implementation (2026-12-29, owner prompt "Omnichannel CRM — Documentation & Local Implementation": Meta Lead Ads, campaign attribution, ad analytics, sales conversion reporting) |
| **Supersedes / Superseded by** | — |

## 1. Technical context
B047 needs Lead Ads intake, attribution of conversations and leads to ads, daily ad insights and a conversion report. Opportunities (B036, B041 pipeline) and native orders (B041) exist; website orders come from the synchronised channels (B040).

## 2. Problem being addressed
Capture ad context at the moment it is available, connect it to CRM outcomes, and compute an honest return on spend.

## 3. Architectural constraints
No new dependency; Meta calls through the T033 adapter only; financial rules of B040–B044 unchanged; amounts restricted to `messaging.view_marketing`.

## 4. Available alternatives
- Multi-touch attribution models (no data to calibrate them).
- Attributing website orders by customer match (no reliable link).
- Using Meta's own reporting only (no CRM outcomes).

## 5. Recommended solution
### 5.1 Lead Ads (`messaging.leadads`)
`leadgen` change → `messaging_lead_ad_submission` (*awaiting retrieval*; unique `leadgen_id`, duplicate → no-op). With provider `meta` and `FTEC_META_LEADS_RETRIEVAL_APPROVED` off → *retrieval not approved* (kept, retried after approval). Simulated provider returns fixture fields. Processing: normalise phone and e-mail; single active phone owner → customer; else none (opportunity keeps contact name and E.164 unregistered, B036); attribution `lead_ad`; owner from T035; `leads.services.open_opportunity(source_channel="meta_lead_ad", kind="enquiry", follow_up_due_at = now + first-response target)`; no owner → *awaiting assignment*; assignment from the Lead Ads screen needs `messaging.view_marketing` **and** `orders.supervise_work` (the B041/B043 rule for assigning work to others). Field data minimised to name, phone, e-mail and form answers.

### 5.2 Attribution records (`messaging.attribution`)
`messaging_attribution` with source (`lead_ad`, `click_to_message_ad`, `ad_comment`, `organic_message`, `organic_comment`), campaign, ad set, ad, form, post, `ctwa_clid`, source URL, headline, and optional customer, conversation and opportunity. Messenger/Instagram referrals and WhatsApp referrals (with `ctwa_clid`) set the conversation's `referral_attribution` and `window_basis = click_to_message`. Comments on a post mapped to a known ad (from imported insights) are `ad_comment`, else `organic_comment`.

### 5.3 Ad insights
`messaging_ad_insight_daily` unique (day, ad): spend (numeric 12,2), currency, impressions, clicks, leads, names. Import through the adapter's `fetch_insights` (Insights API, `ads_read`) — no scheduled import is enabled; locally only synthetic rows.

### 5.4 Conversion report (`messaging.analytics.marketing`)
Per campaign/ad and date range: spend, leads, conversations, opportunities, won, quotations, native orders and revenue, cost per lead, return on spend. **Revenue basis `native_delivered_completed`:** native orders delivered or completed, reached through a `messaging_conversation_link` or through an attributed customer within `FTEC_MESSAGING_ATTRIBUTION_WINDOW_DAYS` (30) after the attribution was captured; each order counted once (latest attribution wins). Website sales excluded and stated in the response.

### 5.5 Conversions API
Not implemented. Any future sending of CRM events to Meta needs OC-10 (consent, hashing of identifiers, which events, B016) and a revision of this TDR.

## 6. Reasoning and trade-offs
A last-touch model with an explicit window is simple to explain and audit; it under-credits multi-touch journeys, which is acceptable until data justifies more.

## 7. Approved technical decision
§5.1–§5.4 accepted for local implementation; §5.5 explicitly not decided.

## 8. Security implications
Lead fields are personal data (B046); amounts only for `view_marketing`; no identifiers are sent to Meta.

## 9. Performance implications
Report aggregates by date range with indexes on attribution (campaign, captured_at) and insight (day, ad).

## 10. Maintainability and scalability implications
The attribution table is source-agnostic; other ad platforms could add sources later.

## 11. Related BRDs
B047, B045, B046, B036, B041, B031.

## 12. Related TDRs
T033, T034, T035, T029.

## 13. Impacted components
`apps.messaging.leadads`, `attribution`, `analytics`; `apps.leads` (`leads.0005`); frontend `/crm/marketing`.

## 14. Risks and limitations
Ad-to-post mapping depends on imported insights; without them ad comments read as organic. Lead data availability at Meta is time-limited (window unconfirmed).

## 15. Implementation and verification considerations
Offline parsing and duplicate tests; lead-to-opportunity and report figures against a database **BLOCKED**.

Isolated database validation (2026-12-29): Lead Ads intake, duplicate submissions, conversion to opportunities and report figures executed and passed. Fixed: ad-comment attribution copies ad, ad-set and campaign ids from the known ad of the post; referral attribution is reused for the same conversation, source, ad and click id.

## 16. Decision and revision history
| Date | Change | Previous decision | New decision / status | Reason |
|---|---|---|---|---|
| 2026-12-29 | Reconciled: lead assignment requires `view_marketing` and `orders.supervise_work` (previously `view_marketing` only) | `view_marketing` | both permissions | Consistency with B041/B043 assignment rules; same owner prompt |
| 2026-12-29 | Created | — | Accepted for local implementation; Conversions API not decided | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 |
| 2026-12-29 | Isolated validation evidence added | Database scenarios BLOCKED | Executed on a disposable isolated database; see §15 | Owner prompt "B045–B048 — Final Validation & Release Readiness", 2026-12-29 |
