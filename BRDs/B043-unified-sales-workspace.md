# B043 — Unified sales workspace

| Field | Value |
|---|---|
| **ID** | B043 |
| **Created** | 2026-12-28 |
| **Last updated** | 2026-12-28 |
| **Status** | Approved; **implemented locally, not committed, not deployed**. Migration `orders.0003_sales_interaction` prepared, not applied |
| **Priority** | P1 |
| **Approval basis** | Owner prompt "Next Phase — Unified Sales Workspace", 2026-12-28 ("Implement the next approved business phase of the Fine Touch Engagement Center: Unified Sales Workspace … Complete the implementation locally and leave all changes uncommitted for owner review.") |

## 1. Business context
- Native sales (B041) are deployed in production. Their rules reuse the identity and lifecycle work of B042, which is merged but not deployed.
- A sales employee could already create customers, opportunities, follow-ups, quotations, reservations and orders, but only on separate pages.
- Each page asked for the customer and the products again. Turning a reservation into an order meant leaving the conversation for another page.
- When a customer calls, writes or visits, the employee usually does not know which document the conversation will end in.

## 2. Problem statement
- The employee had to decide which document to create before the conversation started.
- Customer details and product choices were entered more than once.
- A changed outcome during a call, for example "send me a quotation" becoming "I'll buy now", meant starting again.
- A conversation that ended without a document left no structured trace of the products discussed.

## 3. Business objective
One workspace handles the whole customer interaction, from the first question to the final outcome:
- no mandatory navigation;
- no repeated data entry;
- the same records, rules and permissions as the existing pages, with no parallel source of truth.

## 4. Approved requirements
### 4.1 Customer identification
1. The employee can search for a customer by name, phone number or e-mail, with the existing search, which folds Arabic letter forms.
2. The employee can register a new identifiable customer. Before registering, the phone number is checked against B042 identity rules:
   - when an active customer already holds the number, the workspace offers to continue with that customer, even when the name is spelled differently, and does not create a duplicate;
   - an archived owner must be restored on the customer profile first.
3. A customer combined by a merge is shown as, and continued with, the surviving customer.
4. When the customer is identified, the workspace shows:
   - stage and phone numbers;
   - open enquiries with the products discussed, owner and follow-up time;
   - open quotations and reservations, and recent orders (only for employees who may read sales documents);
   - recent conversations.

   The customer profile opens in a new tab and is never a required step.
5. The employee records the communication channel and who started the conversation. When no acquisition source is recorded yet, an employee with customer-management rights can record how the customer first heard of the company. An existing source is never overwritten.

### 4.2 Products and commercial discussion
1. The existing catalogue search is used, with variants, prices and the website stock shown for information only.
   Catalogue thumbnails are shown in the search results and next to each chosen product, including products reused from an earlier conversation. They come from the existing product media (the same primary image as the product list) and follow its access rule: employees without catalogue access see no images. No separate media system exists.
2. Several products and quantities can be selected, changed and removed during the conversation.
3. Requirements, preferences and questions are recorded as notes, up to 1,000 characters, and kept in the customer's conversation history.
4. Prices, discounts, delivery charges and totals follow the existing rules:
   - catalogue price snapshot;
   - `orders.override_price` and `orders.apply_discount`;
   - the approved discount ceiling `FTEC_ORDERS_DISCOUNT_LIMIT_PERCENT`.

   The screen shows an estimate. The server computes the authoritative totals.
5. Products and notes are kept when the outcome changes and when another customer is chosen. Enquiry and document choices reset with the customer.

### 4.3 Outcomes
One outcome selector. Each outcome reuses the existing record it stands for and is saved in one transaction with a conversation-history entry.

| Outcome | What is saved | What is never done |
|---|---|---|
| **A. Interested (Lead)** | An opportunity, new or continued, with the products discussed and the notes. A person registered from the workspace is a Lead under the CRM's default. | No order or sale is created. An existing customer's stage never changes. |
| **B. Follow-up required** | The opportunity with a follow-up time (required) and a reason (required, in the notes). One open follow-up per employee and customer: this conversation completes that employee's earlier open follow-ups of the customer, the same rule as a call outcome. | Nothing is deleted. Earlier follow-ups keep their time and get a completion time, and this is audited. |
| **C. Quotation requested** | A quotation with the customer, products and quantities already entered, plus the extra fields: validity, discount if permitted, delivery charge. If an enquiry is continued, the quotation is linked to it and moves it to the proposal stage. | — |
| **D. Reservation requested** | A reservation with the products entered, an initial status and an end time. The end time is required when the reservation is confirmed, up to 90 days. | No stock is held or deducted (BD-4) and no payment is recorded. |
| **E. Purchase confirmed (Order)** | An order with the products, prices and delivery details. Or the conversion of an open quotation or reservation (§4.4). If an enquiry is continued, the order closes it as won. | Payment, collection and delivery are not confirmed. The employee confirms in a dialog that says so. |
| **F. Not interested (No sale)** | The enquiry, new or continued, closed as lost with an approved reason. "Other" requires details. | No sale is created, the stage does not change, and customer details and history are kept. |

### 4.4 Continuing earlier interactions
1. By default the employee's latest open enquiry for the customer is continued. The employee can start a new enquiry instead, or continue an enquiry owned by a colleague if they supervise work.
2. "Use its products" copies the products of an enquiry's last conversation into the current conversation.
3. An open quotation or reservation can become the order from the workspace without entering anything again. The existing conversion rules apply:
   - an accepted quotation converts;
   - a sent quotation is accepted on conversion, with the customer's acceptance recorded by the existing transition;
   - a draft quotation can be marked as sent from the workspace;
   - a confirmed reservation converts;
   - an unconfirmed reservation can be confirmed from the workspace with its end time.
4. Original documents and their links stay unchanged (Order → Quotation or Reservation, document → Opportunity). A document converts into one order at most, and a second conversion is refused (`already_converted`).

### 4.5 Workspace experience
- Progressive disclosure: only the fields of the chosen outcome are shown.
- Unsaved work is protected. Leaving the page, starting a new conversation or closing the browser asks first.
- An unfinished conversation can be recovered after an accidental refresh or a browser interruption:
  - the workspace offers to **recover** it or **discard** it (discarding asks first), before anything else;
  - it is kept only in the employee's own browser tab, for their account only, and never shown to another user; signing out removes it;
  - a conversation older than 12 hours is stale and is not offered;
  - it keeps its request key, so a conversation whose save already reached the server is not saved twice;
  - it is cleared after a successful save.
- Validation messages appear next to the action. Creating an order needs confirmation, and server errors use the existing translated messages.
- Duplicate submissions are prevented:
  - one request key per conversation;
  - a repeated click or a retry returns the first outcome;
  - the documents carry the same key, so they are never created twice.
- Arabic (right to left) and English (left to right) use matching texts, with no internal terms (AGENTS.md §9).
- After saving, the workspace shows what was created, with links, and offers a new conversation with the same or another customer.

### 4.6 Existing pages
- Customers, sales opportunities, orders, quotations, reservations, payments, service cases and follow-ups stay unchanged for management, reporting, supervision and detailed work.
- Records created in the workspace are the same records, so they appear in those pages, Customer 360, follow-up lists and every report.
- Customer 360 gains a "Continue in the sales workspace" shortcut.

### 4.7 Permissions and data integrity
- **Opening the workspace:** `business.view_customers`, and `calls.handle_calls` or `orders.manage_orders`.
- **Interested, follow-up and no-sale outcomes:** `calls.handle_calls`, the existing permission that captures leads and follow-ups.
- **Quotation, reservation and order outcomes, including conversions:** `orders.manage_orders`.
- **Other rights:** price changes and discounts keep their own permissions; acquisition source needs `business.manage_customers`; registration needs `business.manage_customers`.
- **Responsible employee:** the signed-in employee by default, and shown on the screen. The existing assignment rules are unchanged:
  - for a new quotation, reservation or order, only an employee with `orders.supervise_work` may name another eligible employee, with the same selector as the document form (the server checks);
  - a converted order keeps the responsible employee of its quotation or reservation;
  - a continued enquiry keeps its owner, and a new enquiry belongs to the signed-in employee;
  - reassignment after saving uses the existing reassignment and work-transfer functions.
- Every safeguard stays in place:
  - identity conflicts go to review;
  - employee access scopes for documents and enquiries;
  - the discount ceiling;
  - payment verification and segregation of duties (unchanged: no payment path);
  - the lifecycle rules;
  - merge read-through;
  - UAT cleanup, whose preview counts workspace conversations as engagement history;
  - every existing audit event, plus one `orders.sales_interaction_recorded` event per outcome.

### 4.8 Customer lifecycle compatibility (B042)
- No workspace outcome sets a customer's lifecycle stage. Interested, follow-up and no-sale outcomes change only the enquiry; an existing customer keeps their stage and no outcome downgrades it.
- Saving an order does not count as a purchase. A workspace order is an ordinary native order: when it is later delivered, completed or cancelled on the order page, the existing B042 lifecycle evaluation runs, with the single purchase rule (`finance.is_purchase`), counted once per sale record and forward only.
- That evaluation writes nothing until the B042 lifecycle activation is approved and switched on (`FTEC_CRM_CHANNEL_LIFECYCLE_ENABLED`, crm.0010).
- Workspace outcome records are not sales and never appear as sales or purchases.

## 5. Options considered
| Option | Advantages | Disadvantages |
|---|---|---|
| Screen-only workspace calling the existing endpoints one by one | No migration | Not atomic (a document without its conversation record); no idempotency across steps; products discussed without a document are lost |
| **Workspace endpoint orchestrating the existing services in one transaction, with an append-only link record** | Atomic, idempotent, products discussed are kept, no rule duplicated | One small additive migration |
| A separate "sales session" model holding draft documents | Drafts survive page reloads | A second source of truth for commercial data; rejected by the brief |

## 6. Recommendation and owner decision
The second option was implemented within the approved scope. Its technical decision is recorded in T031.

## 7. Acceptance criteria
| # | Journey | Covered by |
|---|---|---|
| 1 | New caller interested but not purchasing | Lead outcome: opportunity, no order; frontend test, offline and database tests |
| 2 | Existing customer calling again | Context, continued enquiry, stage kept |
| 3 | Scheduled follow-up | Follow-up outcome, required time and reason, one open follow-up |
| 4 | Quotation requested | Quotation outcome with the products entered |
| 5 | Reservation requested | Reservation outcome; no stock held |
| 6 | Direct purchase | Order outcome; confirmation; no payment |
| 7 | Reservation converted to an order | Conversion, exactly once |
| 8 | Quotation converted to an order | Acceptance recorded, conversion, exactly once |
| 9 | Customer changes their mind | Products and notes kept across outcomes |
| 10 | Ends without purchasing | No-sale outcome with a reason; stage kept |
| 11 | Duplicate customer and order prevention | Phone-owner check; same request key on retry; one order per conversion |
| 12 | Permissions and financial safeguards | Outcome split by permission; existing price, discount and payment rules |
| 13 | History and dashboard representation | Same records; context panel; Customer 360; UAT cleanup counts |
| 14 | Arabic and English | Matching texts; right-to-left rendering |

## 8. Dependencies and related BRDs
- **B041:** native sales documents and rules (reused unchanged).
- **B042:** identity, lifecycle, merge, UAT cleanup and interaction history. Its migrations must be applied first.
- **B036 / B038:** opportunities and follow-ups (reused unchanged).

## 8b. Out of scope
- The wider dashboard and UI redesign.
- Social media integration and telephony integration.
- Kent Fine Touch website decommissioning.
- Any change to either website, the Meta bot, synchronisation configuration or existing business rules.
- Keeping unfinished conversations on the server or across devices and browser tabs.

## 9. Related technical decisions
- **T031:** workspace architecture.
- **T029:** native sales documents.
- **T030:** identity, merge read-through, interaction history.
- **T023 / T025:** opportunities and follow-ups.

## 10. Impact on existing requirements
- None of B041's or B042's rules is changed or reopened.
- The B042 interaction history (`business_customer_interaction`), previously unused by any screen, is now written by the workspace for every saved outcome.

## 11. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-28 | Created and approved; implemented locally | Owner prompt "Next Phase — Unified Sales Workspace" |
| 2026-12-28 | Product thumbnails (§4.2), recovery of unfinished conversations (§4.5), responsible employee (§4.7) and lifecycle compatibility (§4.8) | Owner prompt "Complete the following targeted B043 improvements before release", 2026-12-28. Previously out of scope: "saving unfinished drafts between page reloads" and "choosing the responsible employee in the workspace" (§8b, first version). Implemented locally, not committed or deployed |
| 2026-12-29 | Cross-reference: the omnichannel inbox ([B045](./B045-omnichannel-conversations-and-unified-inbox.md)) opens the workspace with a conversation; `POST outcomes/` accepts an optional `conversation_id` and links the created records to it in the same transaction. Outcomes on the Facebook and Instagram sales channels record the opportunity source `facebook`/`instagram` only once `messaging.0001` (and `leads.0005`) is applied; before that they keep `other`. No workspace rule changed. §8b "social media integration" out of scope is lifted for local implementation only | Owner prompt "Omnichannel CRM — Documentation & Local Implementation", 2026-12-29 |

## 12. Implementation and verification status
**Implemented locally on 2026-12-28. Not committed and not deployed.**

- **Backend:**
  - `apps/orders/workspace.py`: outcome orchestration, context and phone identification;
  - `leads.services.workspace_opportunity`;
  - three endpoints under `/api/v1/crm/sales-workspace/` (API_CONTRACTS §10);
  - models `SalesInteraction` and `SalesInteractionLine`;
  - migration `orders.0003_sales_interaction`, prepared, not applied;
  - the UAT cleanup preview counts workspace conversations.
- **Frontend:**
  - page `/crm/workspace` (`SalesWorkspace.tsx`), the navigation item and the Customer 360 shortcut;
  - catalogue thumbnails (opt-in in the shared lines editor; other screens unchanged), recovery of unfinished conversations (`workspaceDraft.ts`; cleared on sign-out) and the responsible-employee choice;
  - Arabic and English texts.
- **Tests:**
  - offline backend `test_sales_workspace_offline.py`: 39 passed (including product images and lifecycle compatibility);
  - frontend `SalesWorkspace.test.tsx`: 26 passed; `workspaceDraft.test.ts`: 4 passed;
  - database-backed `test_sales_workspace_db.py`: 9 tests, **BLOCKED** (no isolated database).

  No browser end-to-end test was run.
- **Release prerequisites:**
  1. B042 migrations `crm.0010`, `business.0008`, `business.0009` and `unified.0006`;
  2. then `orders.0003`.

  Until `business.0008` is applied, the workspace refuses to save (`workspace_not_ready`).
