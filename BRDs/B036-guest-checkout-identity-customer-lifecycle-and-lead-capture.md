# B036 — Guest-checkout customer identity, customer lifecycle and lead capture

| Field | Value |
|---|---|
| **ID** | B036 |
| **Created** | 2026-12-13 |
| **Last updated** | 2026-12-14 |
| **Status** | **Approved**, **revised by [B038](./B038-e-commerce-platform-as-customer-and-sales-system-of-record.md)** (2026-12-14): lead capture and caller identification go through the customer-directory boundary (T025); the identity rules apply to the interim local directory; website role on hold |
| **Priority** | P1 |
| **Approval basis** | Owner prompt "Phase 4A — Shared CRM Identity, Guest Checkout and Lead Management", 2026-12-13 (§3 approved identity policy, §12 database authorisation, §13 documentation incl. AGENTS.md) |
| **Revises** | [B035](./B035-shared-customer-master-crm-for-engagement-center-and-e-commerce.md) rule 1 (shared phone numbers) |

## 1. Business context
The Fine Touch e-commerce team confirmed that the website uses **guest checkout**: no customer sign-up, sign-in or customer account. Every website order carries a mandatory phone number. The Engagement Center also talks to potential customers who have not bought yet and needs to keep them, and their enquiries, without creating duplicates when they later order online.

## 2. Problem statement
B035 allowed one phone number to belong to several customers and linked website customers through website accounts. With guest checkout there is no account to link, so the phone number is the only stable key an order has. Allowing shared numbers would let every order create a new customer.

## 3. Business objective
Every order, call, future WhatsApp conversation and digitised paper record refers to the **one** authoritative CRM Customer ID, whether the person is a lead, a prospect or a paying customer.

## 4. Open question requiring a decision
How is a customer identified at guest checkout and on an incoming call, and how are potential customers (leads) and their enquiries recorded?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. A normalised phone number belongs to one customer; resolve-or-create by phone | One customer per number; no duplicates from repeat orders; simple website contract | A family or office sharing one number becomes one customer; a reassigned number needs staff correction |
| B. Shared numbers; website creates a customer per order and staff merge later | No wrong attribution | Duplicates on every order; heavy manual reconciliation |
| C. Require website accounts | Strong identity | Contradicts the confirmed guest-checkout design |

## 6. Agent recommendation
Option A (the owner's approved policy), with no profile data disclosed or overwritten on the strength of a phone match.

## 7. Reasoning
Guest checkout leaves the phone number as the only key; making it unique per customer is the only way to keep one customer per person without accounts. Disclosure and overwrite protections keep phone possession from being treated as proof of identity.

## 8. Final owner-approved decision
Approved by the owner on 2026-12-13:

**Identity (replaces B035 rule 1)**
1. The phone number is normalised (E.164) and searched in the shared CRM. If it belongs to a customer, that Customer ID is returned; otherwise a customer is created and its new ID returned.
2. Every order references the authoritative CRM Customer ID; orders with the same normalised number reference the same customer.
3. A customer may have several phone numbers; **each normalised phone number belongs to only one customer** (database-enforced).
4. The Customer ID is independent of the phone number. External references stay available for future integrations; website accounts are **not** required.
5. The same rules apply to the website, the Engagement Center, future WhatsApp and historical imports.

**Guest checkout**
6. Resolution is atomic, transactional, concurrency-safe, idempotent and duplicate-proof; equivalent number formats resolve to the same customer; the result is the Customer ID and whether it was created or reused.
7. No existing customer information is exposed to website visitors because they supplied a matching number. Existing names, addresses and verified contacts are **never overwritten** with unverified checkout data. Order-specific contact and delivery details stay in the order system. Possession of a number is not recorded as verified. No OTP or website authentication.

**Lifecycle and leads**
8. One identity throughout a commercial lifecycle (lead → prospect → customer → repeat customer), separate from the record state (active / archived / merged). A lead becoming a paying customer keeps its Customer ID.
9. Sales opportunities and enquiries are separate from the customer lifecycle: an existing customer can have new opportunities without being downgraded to a lead.
10. A checkout lookup or order attempt never marks a customer as having purchased. Purchase and repeat-purchase stages depend on reliable information from the authoritative order system (contract unknown; integration future).

**Calls**
11. An incoming call's number is normalised and searched; an existing customer's authorised context is shown; an unknown caller is an unidentified caller. No customer is created merely because a call exists. A phone match is not sufficient proof of identity to disclose sensitive customer or financial information.
12. The agent records a business outcome per call (Interested / Save as Lead, Follow-up Required, Customer Wants to Order, General Enquiry, Not Interested, Close Without Saving Customer), separate from telephony states. Saving a lead explicitly creates or associates the customer through the same resolution; closing without saving creates no customer and deletes nothing; the call record is always preserved; agents act only on their own interactions; existing customers are never downgraded or deleted by a call outcome.

**Historical records:** multiple historical orders with the same normalised number belong to one customer, subject to data-quality review; conflicting identities are never merged automatically; provenance is kept. Nothing is imported now.

**Website permissions:** the website receives only what guest-checkout resolution needs; no broad profile access, unrestricted updates, or access to leads, interactions, employees, calls, recordings, AI or QA data. No external role or credential is created yet.

## 9. Acceptance criteria
- [x] Database-enforced global uniqueness of active normalised phone numbers (`crm_contact_phone_unique`, migration `crm.0003`, applied 2026-12-13; pre-checked: no conflicts).
- [x] Atomic guest-checkout operation `crm.resolve_customer_by_phone` (migration `crm.0004`).
- [x] Commercial lifecycle with forward-only, evidence-gated stages and append-only conversion history.
- [x] Lead management foundation (`leads_opportunity`) and call disposition foundation (`calls_calloutcome`), with agent endpoints for caller identification and outcome recording.
- [x] Proposed website role narrowed to guest checkout (not applied).
- [x] Integration package, schema documentation, ERDs and AGENTS.md §7 updated.
- [ ] Database-backed tests run on an isolated test database (BLOCKED: none exists).
- [ ] Owner approval of the website role; role created; live login verification.
- [ ] Order-confirmation integration for purchase stages (order contract unknown; B027).
- [ ] Agent workspace screens for identification, lead capture and outcomes (not in this phase).

## 10. Dependencies and related BRDs
Revises B035 (rule 1). Depends on B034. Related: B027 (order system, Open), B029 (follow-ups), B028 (WhatsApp), B022 (presence and calls), B025/B016 (real customer data, retention), B015 (audit), B031 (reporting and sales attribution).

## 11. Related technical decisions
[T023](../TDR/T023-guest-checkout-resolution-customer-lifecycle-and-call-outcomes.md) (this decision's design), T022 (revised: contract 2.0.0), T021 (call lifecycle, unchanged), T020, T003.

## 12. Impact on existing requirements
- B035 rule 1 ("shared numbers are allowed") is **replaced**; B035 rules 2–4 still apply.
- The shared CRM contract changes incompatibly (version 2.0.0). No consumer existed: the website role was never created.
- The proposed website grants shrink from 18 functions to 3.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-13 | Created and approved | Owner prompt "Phase 4A — Shared CRM Identity, Guest Checkout and Lead Management". Confirmed guest checkout from the e-commerce team. |
| 2026-12-13 | Foundation implemented | Migrations `crm.0003`, `crm.0004`, `calls.0003`, `leads.0001` applied; no customer, lead or outcome records created; no call backfilled. |
| 2026-12-14 | Revised by B038: identification and lead registration through the customer-directory boundary; test calls never registered | Owner prompt "Pre-Telecom Integration Implementation" (2026-12-14), §3 and §6. |

## 14. Implementation and verification status
Implemented 2026-12-13 (T023 §15). Offline tests pass; database-backed tests BLOCKED (no isolated test database). The resolution operation's validation paths were verified read-only on the live database; its write paths have not been executed anywhere. Website role Proposed; isolation not verified with a live external login. Not production-ready.
