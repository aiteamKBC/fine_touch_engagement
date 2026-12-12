# T017 — Internationalisation and RTL

| Field | Value |
|---|---|
| **ID** | T017 |
| **Created** | 2026-12-12 |
| **Last updated** | 2026-12-12 |
| **Status** | **Implemented** |
| **Approved by owner** | Yes — 2026-12-12 |

## 1. Technical context
Arabic and English with RTL are approved (B006).

## 2. Problem being addressed
Choose the i18n tooling for backend and frontend.

## 3. Architectural constraints
Avoid unnecessary dependencies.

## 4. Available alternatives
- Frontend: **i18next + react-i18next** (new dependency) vs FormatJS/react-intl vs a hand-rolled dictionary.
- Backend: Django i18n (gettext).

## 5. Recommended solution
Backend: Django i18n with `LANGUAGES=[('ar','العربية'),('en','English')]` and LocaleMiddleware; API messages translated. Frontend: i18next + react-i18next with JSON namespaces; `<html dir lang>` switched at runtime; Tailwind logical utilities (`ms-*`, `ps-*`, `start-*`) only; `Intl` APIs for dates and numbers (Latin digits per B009); a font with good Arabic coverage.

## 6. Reasoning and trade-offs
i18next is the most widely used React i18n stack, with pluralisation that handles Arabic plural forms.

## 7. Approved technical decision
**Accepted 2026-12-12.** Django i18n (Arabic default, English secondary); i18next + react-i18next on the frontend; runtime `<html lang dir>` switching; Tailwind logical properties; `Intl` formatting with Western digits (B009).

## 8. Security implications
Translations never rendered as raw HTML.

## 9. Performance implications
Lazy-loaded namespaces.

## 10. Maintainability and scalability implications
Translation keys linted.

## 11. Related BRDs
[B006](../BRDs/B006-arabic-and-english-user-interface-with-rtl-support.md), [B009](../BRDs/B009-default-ui-language-locale-and-numeral-style.md)

## 12. Related TDRs
[T001](./T001-technology-stack-and-pinned-versions.md)

## 13. Impacted components
frontend/src/i18n, backend locale/.

## 14. Risks and limitations
RTL regressions. Mitigation: visual checks in both directions.

## 15. Implementation and verification considerations
**Implemented 2026-12-12:** Django i18n settings (ar default, en); i18next/react-i18next with ar/en catalogues; runtime `lang`/`dir`; Radix `Direction.Provider`; Tailwind logical utilities; `Intl` with Western digits and Africa/Cairo. Backend gettext catalogues will be added with the first user-facing backend strings (Phase 2).

## 16. Decision and revision history
| Date | Change | Status |
|---|---|---|
| 2026-12-12 | Created in Phase 1 Stage A | Proposed |
| 2026-12-12 | Owner approval (Batch 1). Approved with B009 and the additional dependencies. | Accepted |
| 2026-12-12 | Stage B: i18n foundation implemented | Implemented |

