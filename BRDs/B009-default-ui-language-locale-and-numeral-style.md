# B009 — Default UI language, locale and numeral style

| Field | Value |
|---|---|
| **ID** | B009 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Approved** |
| **Priority** | P1 |
| **Approval basis** | Owner approval: 'Batch 1 Approval & Stage B Authorization' (2026-12-12) |

## 1. Business context
The UI is bilingual (B006). The default and the formatting conventions are undecided.

## 2. Problem statement
The foundation starter page, and the user model's language-preference field, need a default.

## 3. Business objective
Agents work in their preferred language, and data formats stay consistent.

## 4. Open question requiring a decision
Which language is the default? Is the language chosen per user? Which numerals and date format are used?

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| A. Arabic default, per-user switch to English; Western digits (0–9) for phone numbers, IDs and amounts; Gregorian dates | Natural for Egyptian staff; avoids digit confusion when copying phone numbers | English-speaking admins must switch once |
| B. English default, per-user switch to Arabic | Simpler for technical staff | Less natural for agents |
| C. Arabic only at first, English later | Less translation work | Conflicts with approved B006 |

## 6. Agent recommendation
Option A.

## 7. Reasoning
Agents are Egyptian. Western digits keep phone numbers and order IDs consistent across systems and in search. A preference stored per user lets the Super Admin keep English.

## 8. Final owner-approved decision
**Approved 2026-12-12** (owner's final decision):
- Arabic is the default application language. English is available as the secondary language.
- Users can switch between Arabic and English.
- Arabic uses proper RTL layouts. English uses LTR layouts.
- The user's language preference is persisted.
- Western digits (0–9) are used, particularly for phone numbers, identifiers and numerical information.

## 9. Acceptance criteria
- [ ] Default language is Arabic (RTL) for new and anonymous sessions.
- [ ] Users can switch language; `<html lang dir>` follows the choice.
- [ ] Preference is persisted (browser storage before login; `accounts_user.preferred_language` after login — the server-side sync arrives with Phase 2 auth).
- [ ] Numbers, phone numbers and dates are rendered with Western digits in both languages.

## 10. Dependencies and related BRDs
- **Depends on:** [B006](./B006-arabic-and-english-user-interface-with-rtl-support.md)
- **Related:** None

## 11. Related technical decisions
[T017](../TDR/T017-internationalisation-and-rtl.md)

## 12. Impact on existing requirements
Adds a `preferred_language` field to the custom user model (T004/T006).

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Created during Phase 1 Stage A discovery. Awaiting owner decision. |
| 2026-12-12 | Approved | Owner final decision, matching recommended Option A. |
| 2026-12-12 | Implementation status | Foundation implemented; server-side preference sync pending Phase 2. |

## 14. Implementation and verification status
**Partially implemented (2026-12-12, Stage B foundation):**
- [x] Arabic default (RTL) for new/anonymous sessions: `index.html` `lang="ar" dir="rtl"`, i18next default `ar`, Django `LANGUAGE_CODE='ar'`.
- [x] Switch Arabic ↔ English, with `<html lang dir>` and Radix direction following the choice (test `HomePage.test.tsx`).
- [x] Preference persisted in the browser (`localStorage` key `ftec.language`); `accounts_user.preferred_language` column (default `ar`, CHECK `ar|en`) implemented.
- [ ] Server-side sync of the preference after login (Phase 2, needs auth endpoints).
- [x] Western digits for numbers and dates in both languages (`-u-nu-latn`; tests `format.test.ts`).

