import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  ChevronLeft,
  ChevronRight,
  CircleUserRound,
  Headset,
  BarChart3,
  ClipboardCheck,
  CreditCard,
  FileQuestion,
  Gauge,
  LineChart,
  Package,
  Receipt,
  SearchCheck,
  Target,
  UsersRound,
  FileAudio,
  History,
  LayoutDashboard,
  LogOut,
  type LucideIcon,
  ScrollText,
  Activity,
  Menu,
  X,
  CalendarClock,
  Users,
  ShoppingCart,
  FileText,
  CalendarCheck,
  LifeBuoy,
  Handshake,
} from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";

import { BrandLogo } from "../components/BrandLogo";
import { LanguageSwitcher } from "../components/LanguageSwitcher";
import { Avatar, Button } from "../components/ui";
import { logout, SESSION_QUERY_KEY, setPreferredLanguage, useSession } from "../features/auth/api";
import { ChannelProvider } from "../features/crm/channel";
import { DrillProvider } from "../pages/crm/DashboardDrill";
import { RequireAuth } from "./guards";
import { CASE_READERS, SALES_DOCUMENT_READERS } from "../features/orders/components";
import { clearAllDrafts } from "../features/orders/workspaceDraft";

/**
 * Signed-in shell (visual only: destinations, permissions and behaviour are unchanged).
 * Desktop: an inset brand sidebar and a floating header. Small screens: a brand bar with
 * horizontally scrolling navigation.
 */
export function AppLayout() {
  return (
    <RequireAuth>
      <Shell />
    </RequireAuth>
  );
}

/** Destinations and their labels for the breadcrumb (longer prefixes first). */
const SECTIONS: [prefix: string, labelKey: string][] = [
  ["/crm/workspace", "salesWorkspace.nav"],
  ["/crm/customers", "crm.nav.customers"],
  ["/crm/products", "crm.nav.products"],
  ["/crm/catalogue", "crm.nav.catalogue"],
  ["/crm/sales", "crm.nav.sales"],
  ["/crm/payments", "crm.nav.payments"],
  ["/crm/reports", "crm.nav.reports"],
  ["/crm/quotes", "crm.nav.quotes"],
  ["/crm/opportunities", "crm.nav.opportunities"],
  ["/crm/orders", "orders.nav.orders"],
  ["/crm/quotations", "orders.nav.quotations"],
  ["/crm/reservations", "orders.nav.reservations"],
  ["/crm/cases", "orders.nav.cases"],
  ["/crm/review", "crm.nav.review"],
  ["/crm", "crm.nav.dashboard"],
  ["/operations/calls", "nav.callHistory"],
  ["/operations/follow-ups", "nav.followUps"],
  ["/operations/performance", "nav.performance"],
  ["/operations/quality", "nav.quality"],
  ["/operations/recordings", "nav.recordings"],
  ["/operations", "nav.operations"],
  ["/agent/calls", "nav.callHistory"],
  ["/admin/users", "nav.users"],
  ["/admin/audit", "nav.audit"],
  ["/agent", "nav.agent"],
  ["/account", "nav.account"],
  ["/status", "health.title"],
];

function NavItem({
  to,
  icon: Icon,
  end,
  section,
  children,
}: {
  to: string;
  icon: LucideIcon;
  /** Active only on this exact path, not on its sub-pages. */
  end?: boolean;
  /** Active anywhere under these paths (an item that opens the first of several tabs, or a
   * screen reached from it). */
  section?: string | string[];
  children: ReactNode;
}) {
  const { pathname } = useLocation();
  const classes = (active: boolean) =>
    `flex shrink-0 items-center gap-3 rounded-control px-3 py-2.5 text-sm font-medium transition-colors focus-visible:outline-gold ${
      active
        ? "bg-sidebar-active text-sidebar-fg shadow-control"
        : "text-sidebar-muted hover:bg-sidebar-hover hover:text-sidebar-fg"
    }`;
  const content = (active: boolean) => (
    <>
      <Icon
        aria-hidden
        className={`size-[1.125rem] shrink-0 ${active ? "text-gold" : "text-gold/70"}`}
      />
      <span className="whitespace-nowrap">{children}</span>
    </>
  );
  if (section !== undefined) {
    const active = (Array.isArray(section) ? section : [section]).some(
      (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
    );
    return (
      <Link to={to} aria-current={active ? "page" : undefined} className={classes(active)}>
        {content(active)}
      </Link>
    );
  }
  return (
    <NavLink to={to} end={end} className={({ isActive }) => classes(isActive)}>
      {({ isActive }) => content(isActive)}
    </NavLink>
  );
}

function Shell() {
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const session = useSession();
  const user = session.data?.user;
  // Small screens: the menu is open for the page it was opened on (navigating closes it).
  const [menuPath, setMenuPath] = useState<string | null>(null);
  const menuOpen = menuPath === pathname;
  const menuButton = useRef<HTMLButtonElement>(null);

  // Apply the account's saved language once after sign-in (B009).
  useEffect(() => {
    if (user && i18n.language !== user.preferred_language) {
      void i18n.changeLanguage(user.preferred_language);
    }
    // Only when the account changes, not on every language toggle.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id]);

  const signOut = useMutation({
    mutationFn: logout,
    onSettled: async () => {
      // Unsaved sales-workspace conversations never outlive the session on this device.
      clearAllDrafts();
      queryClient.clear();
      await queryClient.invalidateQueries({ queryKey: SESSION_QUERY_KEY });
      await navigate("/login", { replace: true });
    },
  });

  const saveLanguage = useMutation({
    mutationFn: setPreferredLanguage,
    onSuccess: (updated) =>
      queryClient.setQueryData(SESSION_QUERY_KEY, { state: "authenticated", user: updated }),
  });

  if (!user) return null;
  const can = (permission: string) => user.permissions.includes(permission);
  // Same rule as the channel list endpoint (any business view permission).
  const businessAccess = [
    "business.view_customers",
    "business.view_catalogue",
    "business.view_sales",
    "business.view_reports",
  ].some(can);
  const salesDesk = SALES_DOCUMENT_READERS.some(can);
  const casesDesk = CASE_READERS.some(can);
  const section = SECTIONS.find(([prefix]) => pathname.startsWith(prefix));
  const Separator = i18n.dir() === "rtl" ? ChevronLeft : ChevronRight;
  const roleLabel = t(`roles.${user.role ?? "none"}`);

  return (
    <div className="min-h-dvh bg-bg text-fg lg:grid lg:grid-cols-[17rem_minmax(0,1fr)] lg:gap-3 lg:p-3">
      <a
        href="#main"
        className="sr-only z-50 rounded-control bg-primary px-4 py-2 text-sm text-on-primary focus:not-sr-only focus:fixed focus:start-4 focus:top-4"
      >
        {t("nav.skipToContent")}
      </a>

      <aside className="bg-sidebar text-sidebar-fg lg:sticky lg:top-3 lg:flex lg:h-[calc(100dvh-1.5rem)] lg:flex-col lg:rounded-panel lg:shadow-raised">
        <div className="flex items-center gap-3 px-5 py-4 lg:block lg:px-6 lg:pt-7 lg:pb-6">
          <BrandLogo background="dark" height={64} className="max-lg:h-11 max-lg:w-auto" />
          <p className="text-xs leading-snug font-medium text-gold-soft lg:mt-4">{t("appName")}</p>
          {/* Small screens: the menu opens as a list instead of one long scrolling row. */}
          <button
            ref={menuButton}
            type="button"
            className="ms-auto inline-flex items-center gap-2 rounded-control px-3 py-2 text-sm font-medium text-sidebar-fg hover:bg-sidebar-hover focus-visible:outline-2 focus-visible:outline-gold lg:hidden"
            aria-expanded={menuOpen}
            aria-controls="app-navigation"
            onClick={() => setMenuPath(menuOpen ? null : pathname)}
            data-testid="mobile-menu-toggle"
          >
            {menuOpen ? (
              <X aria-hidden className="size-5" />
            ) : (
              <Menu aria-hidden className="size-5" />
            )}
            {menuOpen ? t("nav.closeMenu") : t("nav.menu")}
          </button>
        </div>
        <div className="mx-6 hidden h-px bg-sidebar-line lg:block" aria-hidden />
        <p className="hidden px-6 pt-5 pb-2 text-[0.6875rem] font-semibold tracking-wider text-sidebar-muted/80 uppercase lg:block">
          {t("nav.section")}
        </p>
        <nav
          id="app-navigation"
          aria-label={t("nav.label")}
          onKeyDown={(event) => {
            if (event.key === "Escape" && menuOpen) {
              setMenuPath(null);
              menuButton.current?.focus();
            }
          }}
          className={`${menuOpen ? "flex" : "hidden"} max-h-[70dvh] flex-col gap-1 overflow-y-auto border-t border-sidebar-line px-3 py-2 lg:flex lg:max-h-none lg:min-h-0 lg:flex-1 lg:border-t-0 lg:px-3 lg:py-0`}
          data-testid="app-navigation"
        >
          {can("calls.view_operations") && (
            <>
              <NavItem to="/operations" icon={LayoutDashboard} end>
                {t("nav.operations")}
              </NavItem>
              <NavItem to="/operations/calls" icon={History}>
                {t("nav.callHistory")}
              </NavItem>
              <NavItem to="/operations/follow-ups" icon={CalendarClock}>
                {t("nav.followUps")}
              </NavItem>
              <NavItem to="/operations/performance" icon={BarChart3}>
                {t("nav.performance")}
              </NavItem>
              <NavItem to="/operations/quality" icon={ClipboardCheck}>
                {t("nav.quality")}
              </NavItem>
              <NavItem to="/operations/recordings" icon={FileAudio}>
                {t("nav.recordings")}
              </NavItem>
            </>
          )}
          {can("accounts.manage_users") && (
            <NavItem to="/admin/users" icon={Users}>
              {t("nav.users")}
            </NavItem>
          )}
          {can("audit.view_auditevent") && (
            <NavItem to="/admin/audit" icon={ScrollText}>
              {t("nav.audit")}
            </NavItem>
          )}
          {/* System status: technical diagnostics, Super Admins only (U-03; AGENTS.md §9). */}
          {user.role === "super_admin" && (
            <NavItem to="/status" icon={Activity}>
              {t("health.title")}
            </NavItem>
          )}
          {can("accounts.access_agent_workspace") && (
            <NavItem to="/agent" icon={Headset} end>
              {t("nav.agent")}
            </NavItem>
          )}
          {can("calls.handle_calls") && (
            <NavItem to="/agent/calls" icon={History}>
              {t("nav.callHistory")}
            </NavItem>
          )}
          {(can("business.view_customers") || salesDesk || casesDesk) && (
            <p className="px-3 pt-4 pb-1 text-[0.6875rem] font-semibold tracking-wider text-sidebar-muted/80 uppercase">
              {t("crm.nav.section")}
            </p>
          )}
          {can("business.view_customers") &&
            (can("calls.handle_calls") || can("orders.manage_orders")) && (
              <NavItem to="/crm/workspace" icon={Handshake}>
                {t("salesWorkspace.nav")}
              </NavItem>
            )}
          {can("business.view_reports") && (
            <NavItem to="/crm" icon={Gauge} end>
              {t("crm.nav.dashboard")}
            </NavItem>
          )}
          {can("business.view_customers") && (
            <NavItem to="/crm/customers" icon={UsersRound}>
              {t("crm.nav.customers")}
            </NavItem>
          )}
          {can("business.view_catalogue") && (
            <NavItem
              to="/crm/products"
              icon={Package}
              section={["/crm/products", "/crm/catalogue"]}
            >
              {t("crm.nav.products")}
            </NavItem>
          )}
          {can("business.view_sales") && (
            <>
              <NavItem to="/crm/sales" icon={Receipt}>
                {t("crm.nav.sales")}
              </NavItem>
              <NavItem to="/crm/payments" icon={CreditCard}>
                {t("crm.nav.payments")}
              </NavItem>
            </>
          )}
          {can("business.view_quotes") && (
            <>
              <NavItem to="/crm/quotes" icon={FileQuestion}>
                {t("crm.nav.quotes")}
              </NavItem>
              <NavItem to="/crm/opportunities" icon={Target}>
                {t("crm.nav.opportunities")}
              </NavItem>
            </>
          )}
          {salesDesk && (
            <>
              <NavItem to="/crm/orders" icon={ShoppingCart}>
                {t("orders.nav.orders")}
              </NavItem>
              <NavItem to="/crm/quotations" icon={FileText}>
                {t("orders.nav.quotations")}
              </NavItem>
              <NavItem to="/crm/reservations" icon={CalendarCheck}>
                {t("orders.nav.reservations")}
              </NavItem>
            </>
          )}
          {casesDesk && (
            <NavItem to="/crm/cases" icon={LifeBuoy}>
              {t("orders.nav.cases")}
            </NavItem>
          )}
          {can("business.view_reports") && (
            <NavItem to="/crm/reports" icon={LineChart}>
              {t("crm.nav.reports")}
            </NavItem>
          )}
          {can("business.review_data") && (
            <NavItem to="/crm/review/identities" icon={SearchCheck} section="/crm/review">
              {t("crm.nav.review")}
            </NavItem>
          )}
          <NavItem to="/account" icon={CircleUserRound}>
            {t("nav.account")}
          </NavItem>
        </nav>
        <div className="mx-3 mb-3 hidden rounded-card bg-sidebar-hover p-3 lg:block">
          <div className="flex items-center gap-3">
            <Avatar name={user.full_name} />
            <div className="min-w-0">
              <p className="truncate text-sm font-medium text-sidebar-fg">{user.full_name}</p>
              <p className="truncate text-xs text-sidebar-muted">{roleLabel}</p>
            </div>
          </div>
        </div>
      </aside>

      <div className="flex min-w-0 flex-col lg:gap-3">
        <header className="sticky top-0 z-10 border-b border-line bg-surface/95 backdrop-blur-sm lg:top-3 lg:rounded-card lg:border lg:shadow-card">
          <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-2 px-4 py-2.5 sm:px-5">
            <nav aria-label={t("nav.breadcrumb")} className="hidden min-w-0 sm:block">
              <ol className="flex items-center gap-1.5 text-sm">
                <li className="truncate text-fg-muted">{t("appName")}</li>
                {section && (
                  <>
                    <li aria-hidden>
                      <Separator className="size-3.5 text-fg-muted/60" />
                    </li>
                    <li aria-current="page" className="truncate font-medium text-fg">
                      {t(section[1])}
                    </li>
                  </>
                )}
              </ol>
            </nav>
            <div className="ms-auto flex flex-wrap items-center gap-x-4 gap-y-2">
              <LanguageSwitcher onChange={(language) => saveLanguage.mutate(language)} />
              <span className="hidden h-6 w-px bg-line-strong sm:block" aria-hidden />
              <span className="flex items-center gap-2.5">
                <span className="lg:hidden">
                  <Avatar name={user.full_name} size="sm" />
                </span>
                <span className="text-sm max-sm:sr-only" data-testid="signed-in-user">
                  <span className="font-medium text-fg">{user.full_name}</span>{" "}
                  <span className="text-fg-muted">· {roleLabel}</span>
                </span>
              </span>
              <Button
                variant="secondary"
                onClick={() => signOut.mutate()}
                disabled={signOut.isPending}
              >
                <LogOut aria-hidden className="size-4 rtl:-scale-x-100" />
                {t("auth.signOut")}
              </Button>
            </div>
          </div>
        </header>
        <main
          id="main"
          tabIndex={-1}
          className="flex-1 px-4 py-6 outline-none sm:px-6 lg:px-5 lg:pt-5 lg:pb-8"
        >
          <div className="mx-auto w-full max-w-[90rem]">
            {/* One channel selection and one record drawer for every page (record-drawer.md). */}
            <ChannelProvider enabled={businessAccess}>
              <DrillProvider keepLayers>
                <Outlet />
              </DrillProvider>
            </ChannelProvider>
          </div>
        </main>
      </div>
    </div>
  );
}
