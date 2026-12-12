# Brand identity and visual conventions (frontend)

Applied 2026-12-12 (owner request "Brand Identity & Frontend Visual Enhancement"); redesigned the same day as **v2** (owner request "Premium UI/UX Redesign"). Visual only: no behaviour, API or security change.

The **brand** (logos, palette, typefaces, favicon) comes from the Kent Fine Touch website. The **visual rules** (shape, depth, density, layout) are the Engagement Center's own, adapted to an operational application (§4). The owner lifted the website's sharp-corner rule for this application on 2026-12-12.

## 1. Source of truth
The official Kent Fine Touch website repository (`github.com/aiteamKBC/fine_touch_kent`, read-only reference, commit `7d7fb91`):

| Item | Reference file | Copied to |
|---|---|---|
| Logo for light backgrounds (black wordmark, gold bird), 291 × 200 | `frontend/src/assets/brand/kent-logo-on-light.png` | `frontend/src/assets/brand/` (unchanged, same SHA-256) |
| Logo for dark backgrounds (white wordmark, gold bird), 291 × 200 | `frontend/src/assets/brand/kent-logo-on-dark.png` | `frontend/src/assets/brand/` |
| Favicon 32 × 32 and Apple touch icon 180 × 180 | `frontend/public/favicon-32.png`, `apple-touch-icon.png` | `frontend/public/` |
| Colour tokens (light theme) | `frontend/src/styles/tokens.css` | values re-declared in `frontend/src/index.css` |
| Typefaces | `tokens.css` type system (2026-12-07), `styles/index.css` | same Fontsource packages |
| Rules (gold as accent only, sharp radius, hairline borders, WCAG AA) | `KENT_FINE_TOUCH_WEBSITE_SPEC.md` §6.1, §6.3, §6.6 | this document |

The original masters are `brand/source/kent-logo-*.png` (800 × 800). The website's `tokens.css` is newer than the spec where they differ (light theme is the default; Noto Sans Arabic / Inter replaced Amiri), so it is the source used. No e-commerce element, texture, image, behaviour or code was copied.

## 2. Palette
| Token | HEX | Use |
|---|---|---|
| `bg` | `#F7F2EC` | Page background (ivory) |
| `surface` | `#FFFFFF` | Cards, header, tables (spec §6.1 light surface; best legibility for long working hours) |
| `surface-2` / `surface-3` | `#F1EAE2` / `#ECE3D9` | Table headers, hover, code chips / selected |
| `fg` / `fg-muted` | `#2B211B` / `#6E6258` | Text / secondary text |
| `line` / `line-strong` | `rgba(43,33,27,.10)` / `.20` | Card and divider hairlines (v1: `.12` / `.26`) |
| `line-input` | `rgba(43,33,27,.50)` | Form-control boundary (brand line colour at WCAG 1.4.11 strength) |
| `gold` / `gold-soft` | `#BF9E6A` / `#D8C3A5` | Champagne accent: active marker, icons, rules, selection. Never body text. |
| `walnut` | `#533827` | Primary buttons, links, readable accent text, focus ring |
| `walnut-deep` | `#33261F` | Sidebar and brand panel (website footer colour), primary hover |
| `olive` / `olive-bg` / `success` | `#454E36` / `#E6E5D7` / `#53583E` | Success states, "active" badges |
| `danger` | `#B3412F` | Errors, destructive actions |

Tints (alert and badge backgrounds) are derived from these tokens with opacity; no other colours exist.

## 3. Typography
Families follow the language, as on the website: **Noto Sans Arabic** 400/500/600 for Arabic and **Inter** 400/500/600 for English (`@fontsource/noto-sans-arabic` 5.3.1, `@fontsource/inter` 5.3.2, OFL-1.1, self-hosted WOFF2, subsets loaded on demand; no font CDN). The website's display faces (Noto Naskh Arabic, Lora) are not used: they serve storefront headlines, and an operational screen reads better in one interface face. Western digits and tabular figures in tables.

## 4. Engagement Center visual rules (v2, 2026-12-12)
Inspired by modern SaaS dashboards (shadcn/ui blocks, Tailwind UI application shells) and the owner's reference sketch. Nothing was copied from them.

- **Shape (soft, not bubbly):** `--radius-control` 8px (buttons, inputs, selects, nav items), `--radius-card` 14px (cards, tables, alerts), `--radius-panel` 20px (sidebar, auth brand panel). Badges and avatars are fully round.
- **Depth (quiet):** three warm-tinted shadows from the brand text colour: `shadow-control` on buttons and inputs, `shadow-card` on cards and the header, `shadow-raised` on the inset sidebar and brand panel. Hairline borders remain the main separator. No gradients and no decorative imagery.
- **Signed-in shell:**
  - an inset walnut sidebar (17rem, 12px from the edges, rounded) with the white logo at 64px, the application name, a "Workspace" section label, navigation items with gold icons and a filled active state, and the signed-in person's card (initials avatar, name, role);
  - a floating white header with a breadcrumb (application › current section, built from the existing navigation labels), the language segmented control, the user and sign-out;
  - content up to 90rem wide;
  - small screens: a flat brand bar with horizontally scrolling navigation; the user's name collapses to the avatar (it stays available to screen readers).
- **Public screens:** an inset rounded brand panel (logo at 112px, gold rule, application name) beside a centred column; a compact brand bar on mobile.
- **Page rhythm:** every page starts with `PageHeader`: a 26px title, a one-line description and actions at the end. The user page leads with a large initials avatar, the email and status badges.
- **Tables:** a rounded, bordered container; a quiet header row; 14px vertical cell padding; row hover; name cells with an initials avatar; an icon `EmptyState` when there are no rows.
- **Status badges:** round pills with a coloured dot. The label is always present, so colour is never the only signal.
- **Forms:** 40px controls; a gold-soft focus halo plus the walnut focus outline; full-width filters on mobile.
- **Language switch:** a segmented control; the selected language is a raised white segment in walnut text.
- **Components:** semantic utilities (`bg-surface`, `text-fg-muted`, `border-line`, `rounded-card`, `shadow-card`, …) and `ui-*` classes (`ui-card`, `ui-btn-primary|secondary|danger`, `ui-input`, `ui-select`, `ui-label`, `ui-link`, `ui-table`, `ui-dl`, `ui-page-title`, `ui-page-subtitle`, `ui-empty`, `ui-avatar`), plus the React primitives `PageHeader`, `Avatar`, `EmptyState`, `Badge`, `Alert`, `Card`, `Button`, `Field`, `Spinner`. Raw palette colours and hex values in components fail the test `Centralised design system`.
- **Logo:** `components/BrandLogo.tsx`. The variant is chosen by background, proportions (291:200) are always preserved, and it is never mirrored in RTL.
- **RTL/LTR:** logical properties only. Directional icons (breadcrumb chevron, sign-out) follow the direction; the logo does not.
- **Motion:** 150ms colour and shadow transitions only; disabled under `prefers-reduced-motion`.

**Superseded (v1, 2026-12-12):** 2px controls and 4px cards (the website's "sharp, not bubbly" rule), a full-height edge-to-edge sidebar, square badges. Replaced at the owner's request the same day.

## 4a. User-facing language (2026-12-12)
Owner request "Business-Focused UI Copy Cleanup". The application is a business engagement platform, and its interface text must read that way, in Arabic and English alike.

- **Use** clear, professional business language: what the person can do, what happened, what to do next.
- **Keep** legitimate business and security terms where they help the user: roles, two-factor authentication, recovery codes, activation link, audit log, sessions, suspension.
- **Never show** development phases or milestones, BRD/TDR identifiers, roadmap promises ("will appear in a later phase"), implementation notes, internal engineering jargon (for example "TOTP", "break-glass", "backend"), or placeholder descriptions.
- **Technical diagnostics** (service health, versions, infrastructure names) belong only on the System status page (`/status`), which is restricted to MFA-verified Super Admins (2026-12-12), never in employee-facing screens.
- **Describe only what the reader can use.** Copy shown to a role must not advertise features that role does not have (for example, two-factor settings are not mentioned to Agents, who have no MFA).
- Every string lives in both locale files (`src/i18n/locales/{ar,en}/common.json`) with equivalent meaning. Engineering context belongs in code comments and `Engineering/` documents.

## 5. Accessibility (WCAG 2.2 AA)
Contrast is asserted by `src/components/Brand.test.tsx` from the token values in `index.css`:

| Pair | Ratio |
|---|---|
| `fg` on `bg` / `surface` | 14.1 / 15.7 |
| `fg-muted` on `bg` / `surface` / `surface-2` | 5.3 / 5.9 / 4.7 |
| `walnut` on `surface` (links); `on-primary` on `walnut` (buttons) | 10.7; 9.6 |
| `danger` on `surface`; `olive` on `olive-bg` | 5.7; 6.9 |
| Sidebar text / muted text on `walnut-deep` | 12.5 / 7.9 |
| Unselected language label (`fg-muted` on `surface-2`) | 4.7 |
| `gold` on `walnut-deep` (active marker, icons) | 5.8 |

**Adaptation:** the website uses gold as its focus colour, but gold on ivory is only 2.3:1, below the 3:1 required for focus indicators. The application therefore uses a 2px **walnut** focus ring (9.6:1) on light surfaces, and gold on the dark sidebar. A skip-to-content link is the first focusable element in the signed-in shell.

## 6. Known limitations
- Confirmation prompts use the browser's native `window.confirm`, which cannot be styled. Replacing them with a custom dialog would change behaviour and was out of scope.
- Light theme only (the website's dark theme is not needed for the operational application).
