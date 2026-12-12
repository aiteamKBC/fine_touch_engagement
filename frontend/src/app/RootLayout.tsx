import { Outlet } from "react-router";
import { useTranslation } from "react-i18next";

import { BrandLogo } from "../components/BrandLogo";
import { LanguageSwitcher } from "../components/LanguageSwitcher";

/**
 * Layout for pages used before sign-in (login, MFA, activation, password reset).
 * Desktop: an inset brand panel beside a centred content column. Small screens: a brand bar.
 */
export function RootLayout() {
  const { t } = useTranslation();

  return (
    <div className="min-h-dvh bg-bg text-fg lg:grid lg:grid-cols-[minmax(22rem,30rem)_minmax(0,1fr)] lg:gap-3 lg:p-3">
      <aside className="hidden flex-col justify-between rounded-panel bg-sidebar p-10 text-sidebar-fg shadow-raised lg:sticky lg:top-3 lg:flex lg:h-[calc(100dvh-1.5rem)] xl:p-12">
        <BrandLogo background="dark" height={112} />
        <div className="space-y-4">
          <span className="block h-0.5 w-10 rounded-full bg-gold" aria-hidden />
          <p className="text-[1.75rem] leading-snug font-semibold">{t("appName")}</p>
        </div>
      </aside>

      <div className="flex min-h-dvh flex-col lg:min-h-0">
        <header className="flex items-center justify-between gap-4 border-b border-line bg-surface px-5 py-3 lg:justify-end lg:border-b-0 lg:bg-transparent lg:px-8 lg:py-5">
          <span className="flex items-center gap-3 lg:hidden">
            <BrandLogo background="light" height={36} />
            <span className="text-sm font-medium text-fg-muted">{t("appName")}</span>
          </span>
          <LanguageSwitcher />
        </header>
        <main className="flex flex-1 items-start justify-center px-5 py-8 sm:py-12 lg:items-center lg:px-8">
          <div className="w-full max-w-xl">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
