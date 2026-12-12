/**
 * Official Kent Fine Touch logo (assets copied unchanged from the brand reference repository,
 * frontend/src/assets/brand/). Two variants with identical geometry (291 × 200):
 *   - "light" background → black wordmark + gold bird (kent-logo-on-light.png)
 *   - "dark" background  → white wordmark + gold bird (kent-logo-on-dark.png)
 * Proportions are always preserved and the logo is never mirrored in RTL.
 */
import { useTranslation } from "react-i18next";

import logoOnDark from "../assets/brand/kent-logo-on-dark.png";
import logoOnLight from "../assets/brand/kent-logo-on-light.png";

const RATIO = 291 / 200;
const SOURCES = { light: logoOnLight, dark: logoOnDark } as const;

export function BrandLogo({
  background,
  height = 40,
  className = "",
}: {
  /** The colour of the surface the logo sits on. */
  background: "light" | "dark";
  height?: number;
  className?: string;
}) {
  const { t } = useTranslation();
  return (
    <img
      src={SOURCES[background]}
      alt={t("brand.logoAlt")}
      width={Math.round(height * RATIO)}
      height={height}
      data-variant={background}
      className={`block shrink-0 select-none ${className}`}
      decoding="async"
      draggable={false}
    />
  );
}
