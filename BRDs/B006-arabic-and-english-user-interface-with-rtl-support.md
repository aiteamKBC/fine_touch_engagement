# B006 — Arabic and English user interface with RTL support

| Field | Value |
|---|---|
| **ID** | B006 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Approved** |
| **Priority** | P1 |
| **Approval basis** | Owner-provided Phase 1 brief (2026-12-12) |

## 1. Business context
The stack baseline requires Arabic and English internationalisation, with right-to-left (RTL) support.

## 2. Problem statement
Adding RTL support late is expensive. Layout must use direction-agnostic styling from the start.

## 3. Business objective
The full UI works in Arabic (RTL) and English (LTR).

## 4. Open question requiring a decision
None about the requirement. The default language and number formatting are open in B009.

## 5. Available options and trade-offs
| Option | Advantages | Disadvantages |
|---|---|---|
| Bilingual with RTL from day one (chosen) | Avoids rework | Slightly more effort per screen |

## 6. Agent recommendation
Approve as recorded.

## 7. Reasoning
Explicit owner requirement.

## 8. Final owner-approved decision
The UI supports **Arabic and English**, with full **RTL** layout for Arabic. Source: Owner-provided Phase 1 brief (2026-12-12).

## 9. Acceptance criteria
- [ ] Every UI string is translatable.
- [ ] Layout mirrors correctly in RTL.
- [ ] Backend messages that users see are translatable.

## 10. Dependencies and related BRDs
- **Depends on:** None
- **Related:** [B009](./B009-default-ui-language-locale-and-numeral-style.md)

## 11. Related technical decisions
[T017](../TDR/T017-internationalisation-and-rtl.md)

## 12. Impact on existing requirements
Governs T017 and every frontend component.

## 13. Decision and revision history
| Date | Change | Notes |
|---|---|---|
| 2026-12-12 | Created | Recorded as Approved: unambiguous owner requirement (Owner-provided Phase 1 brief (2026-12-12)). |

## 14. Implementation and verification status
Documented.
