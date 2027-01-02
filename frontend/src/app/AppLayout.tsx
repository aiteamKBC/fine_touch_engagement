import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Activity,
  Archive,
  BadgeCheck,
  CalendarCheck,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleUserRound,
  CreditCard,
  MessageSquare,
  FileQuestion,
  FileText,
  Gauge,
  Handshake,
  Headset,
  History,
  Camera,
  LayoutGrid,
  LayoutDashboard,
  LifeBuoy,
  LineChart,
  ListChecks,
  LogOut,
  type LucideIcon,
  Megaphone,
  MessageCircle,
  Menu,
  MessagesSquare,
  Package,
  RadioTower,
  Receipt,
  PieChart,
  ScrollText,
  SearchCheck,
  ShoppingBag,
  ShoppingCart,
  Store,
  Target,
  Users,
  UsersRound,
  X,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";

import { BrandLogo } from "../components/BrandLogo";
import { LanguageSwitcher } from "../components/LanguageSwitcher";
import { Avatar, Button } from "../components/ui";
import { logout, SESSION_QUERY_KEY, setPreferredLanguage, useSession } from "../features/auth/api";
import { ChannelProvider } from "../features/crm/channel";
import { CASE_READERS, SALES_DOCUMENT_READERS } from "../features/orders/components";
import { INBOX_READERS, MESSAGING_PERM } from "../features/messaging/components";
import { SHOPIFY_PERM } from "../features/shopify/api";
import { clearAllDrafts } from "../features/orders/workspaceDraft";
import { useTelephonyState } from "../features/work/api";
import { DrillProvider } from "../pages/crm/DashboardDrill";
import { RequireAuth } from "./guards";
import { OperationsTabs } from "./OperationsTabs";

/**
 * Signed-in shell (B044): business-oriented, permission-aware navigation in collapsible groups
 * (My work, Customers, Sales, Finance, Products, Management, Administration). Destinations,
 * routes and permissions are unchanged; only their grouping and labels are.
 * Desktop: an inset brand sidebar and a floating header. Small screens: a menu button.
 */
export function AppLayout() {
  return (
    <RequireAuth>
      <Shell />
    </RequireAuth>
  );
}

type GroupKey =
  | "work"
  | "customers"
  | "sales"
  | "digital"
  | "finance"
  | "products"
  | "management"
  | "administration";

/** Destinations, their group and label for the breadcrumb (longer prefixes first). */
const SECTIONS: [prefix: string, group: GroupKey, labelKey: string][] = [
  ["/work", "work", "nav.myWork"],
  ["/crm/workspace", "work", "salesWorkspace.nav"],
  ["/inbox", "digital", "channels.nav.inbox"],
  ["/agent/calls", "work", "nav.myCalls"],
  ["/agent", "work", "nav.agent"],
  ["/crm/customers", "customers", "crm.nav.customers"],
  ["/crm/cases", "customers", "orders.nav.cases"],
  ["/crm/orders", "sales", "orders.nav.orders"],
  ["/crm/quotations", "sales", "orders.nav.quotations"],
  ["/crm/reservations", "sales", "orders.nav.reservations"],
  ["/crm/opportunities", "sales", "crm.nav.opportunities"],
  ["/crm/quotes", "sales", "crm.nav.quotes"],
  ["/commerce/checkouts", "sales", "shopify.nav.checkouts"],
  ["/finance/verify", "finance", "nav.paymentsToVerify"],
  ["/crm/sales", "finance", "crm.nav.sales"],
  ["/crm/payments", "finance", "crm.nav.payments"],
  ["/crm/products", "products", "crm.nav.products"],
  ["/crm/catalogue", "products", "crm.nav.products"],
  ["/crm/reports", "management", "crm.nav.reports"],
  ["/crm/marketing", "digital", "channels.nav.advertising"],
  ["/crm/social-dashboard", "digital", "messaging.nav.dashboard"],
  ["/management/team", "management", "nav.teamWorkload"],
  ["/operations/messaging", "administration", "channels.nav.channelAdmin"],
  ["/commerce/report", "management", "shopify.nav.report"],
  ["/commerce/stores", "administration", "channels.nav.storeAdmin"],
  ["/channels/shopify-history", "digital", "channels.nav.shopifyHistory"],
  ["/channels/whatsapp", "digital", "channels.platform.whatsapp"],
  ["/channels/facebook", "digital", "channels.platform.facebook"],
  ["/channels/instagram", "digital", "channels.platform.instagram"],
  ["/channels", "digital", "channels.nav.overview"],
  ["/operations", "management", "nav.callOperations"],
  ["/crm/review", "management", "crm.nav.review"],
  ["/crm", "management", "crm.nav.dashboard"],
  ["/admin/users", "administration", "nav.users"],
  ["/admin/audit", "administration", "nav.audit"],
  ["/status", "administration", "health.title"],
  ["/account", "work", "nav.account"],
];

interface Item {
  to: string;
  icon: LucideIcon;
  label: string;
  end?: boolean;
  /** Active anywhere under these paths. */
  section?: string | string[];
  /** Not active under these paths (a destination nested in another's section). */
  exclude?: string[];
  testId?: string;
}

function NavItem({ item }: { item: Item }) {
  const { pathname } = useLocation();
  const { to, icon: Icon, end, section, exclude, label, testId } = item;
  const classes = (active: boolean) =>
    `relative flex shrink-0 items-center gap-2.5 rounded-control px-3 py-1.5 text-[0.8125rem] leading-snug font-medium transition-colors focus-visible:outline-2 focus-visible:outline-gold max-lg:min-h-10 max-lg:text-sm ${
      active
        ? "bg-sidebar-active text-sidebar-fg shadow-control before:absolute before:inset-y-1.5 before:start-0 before:w-0.5 before:rounded-full before:bg-gold"
        : "text-sidebar-muted hover:bg-sidebar-hover hover:text-sidebar-fg"
    }`;
  const content = (active: boolean) => (
    <>
      <Icon aria-hidden className={`size-4 shrink-0 ${active ? "text-gold" : "text-gold/70"}`} />
      {/* Labels wrap rather than clip, so long Arabic and English names stay readable. */}
      <span className="min-w-0 break-words">{label}</span>
    </>
  );
  if (section !== undefined) {
    const under = (prefix: string) => pathname === prefix || pathname.startsWith(`${prefix}/`);
    const active =
      (Array.isArray(section) ? section : [section]).some(under) && !(exclude ?? []).some(under);
    return (
      <Link
        to={to}
        aria-current={active ? "page" : undefined}
        className={classes(active)}
        data-testid={testId}
      >
        {content(active)}
      </Link>
    );
  }
  return (
    <NavLink to={to} end={end} className={({ isActive }) => classes(isActive)} data-testid={testId}>
      {({ isActive }) => content(isActive)}
    </NavLink>
  );
}

const COLLAPSE_KEY = "ftec.nav.collapsed";
/** Compact group heading; Arabic letters are never spaced apart (it breaks their joining). */
const HEADING =
  "text-[0.6875rem] font-semibold tracking-wider text-sidebar-muted/80 uppercase rtl:tracking-normal";
/** With few destinations every group stays open; above this, inactive groups may be folded. */
const FOLD_THRESHOLD = 14;

function readCollapsed(): GroupKey[] {
  try {
    const value = JSON.parse(localStorage.getItem(COLLAPSE_KEY) ?? "[]");
    return Array.isArray(value) ? (value as GroupKey[]) : [];
  } catch {
    return [];
  }
}

function NavGroup({
  id,
  label,
  items,
  open,
  foldable,
  onToggle,
}: {
  id: GroupKey;
  label: string;
  items: Item[];
  open: boolean;
  foldable: boolean;
  onToggle: () => void;
}) {
  if (items.length === 0) return null;
  const listId = `nav-group-${id}`;
  return (
    <div className="space-y-px" data-testid={`nav-group-${id}`}>
      {foldable ? (
        <button
          type="button"
          className={`flex w-full items-center justify-between gap-2 rounded-control px-3 pt-2 pb-0.5 ${HEADING} hover:text-sidebar-fg focus-visible:outline-2 focus-visible:outline-gold max-lg:min-h-9`}
          aria-expanded={open}
          aria-controls={listId}
          onClick={onToggle}
        >
          {label}
          <ChevronDown
            aria-hidden
            className={`size-3.5 shrink-0 transition-transform ${open ? "" : "-rotate-90 rtl:rotate-90"}`}
          />
        </button>
      ) : (
        <p className={`px-3 pt-2 pb-0.5 ${HEADING}`}>{label}</p>
      )}
      {open && (
        <div id={listId} className="flex flex-col gap-px">
          {items.map((item) => (
            <NavItem key={item.to} item={item} />
          ))}
        </div>
      )}
    </div>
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
  const [collapsed, setCollapsed] = useState<GroupKey[]>(readCollapsed);
  const perms = user?.permissions ?? [];
  const canCalls = perms.includes("accounts.access_agent_workspace");
  const telephony = useTelephonyState(canCalls);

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
  // Digital Channels pages: whoever may use the inbox, manage channels or view marketing.
  const channelAccess =
    INBOX_READERS.some(can) ||
    can(MESSAGING_PERM.manageChannels) ||
    can(MESSAGING_PERM.viewMarketing);
  const salesDesk = SALES_DOCUMENT_READERS.some(can);
  const casesDesk = CASE_READERS.some(can);
  // The live call screen is offered while a telephone service is configured (B044 D6); the
  // call history stays available because it holds legitimate records.
  const callsAvailable = canCalls && telephony.data?.configured !== false;
  const workspace =
    can("business.view_customers") && (can("calls.handle_calls") || can("orders.manage_orders"));

  const groups: { id: GroupKey; label: string; items: Item[] }[] = [
    {
      id: "work",
      label: t("nav.groups.work"),
      items: [
        { to: "/work", icon: ListChecks, label: t("nav.myWork"), testId: "nav-my-work" },
        ...(workspace
          ? [{ to: "/crm/workspace", icon: Handshake, label: t("salesWorkspace.nav") }]
          : []),
        ...(callsAvailable
          ? [{ to: "/agent", icon: Headset, label: t("nav.agent"), end: true }]
          : []),
        ...(can("calls.handle_calls")
          ? [{ to: "/agent/calls", icon: History, label: t("nav.myCalls") }]
          : []),
      ],
    },
    {
      id: "customers",
      label: t("nav.groups.customers"),
      items: [
        ...(can("business.view_customers")
          ? [{ to: "/crm/customers", icon: UsersRound, label: t("crm.nav.customers") }]
          : []),
        ...(casesDesk ? [{ to: "/crm/cases", icon: LifeBuoy, label: t("orders.nav.cases") }] : []),
      ],
    },
    {
      id: "sales",
      label: t("nav.groups.sales"),
      items: [
        ...(salesDesk
          ? [
              { to: "/crm/orders", icon: ShoppingCart, label: t("orders.nav.orders") },
              { to: "/crm/quotations", icon: FileText, label: t("orders.nav.quotations") },
              { to: "/crm/reservations", icon: CalendarCheck, label: t("orders.nav.reservations") },
            ]
          : []),
        ...(can("business.view_quotes")
          ? [
              { to: "/crm/opportunities", icon: Target, label: t("crm.nav.opportunities") },
              { to: "/crm/quotes", icon: FileQuestion, label: t("crm.nav.quotes") },
            ]
          : []),
        // Abandoned checkouts of every source that provides them (revision 2027-01-01, moved
        // from Administration; same page, route and permission).
        ...(can(SHOPIFY_PERM.manageStores)
          ? [
              {
                to: "/commerce/checkouts",
                icon: ShoppingBag,
                label: t("shopify.nav.checkouts"),
                testId: "nav-shopify-checkouts",
              },
            ]
          : []),
      ],
    },
    // Digital Channels (revision 2027-01-01): one business group for the messaging platforms,
    // advertising and leads, and the historical data of the former online store. Available
    // whether or not the accounts are connected; connection status and empty states are shown on
    // the pages. Connection settings stay in Administration.
    {
      id: "digital",
      label: t("nav.groups.digital"),
      items: [
        ...(channelAccess || can(SHOPIFY_PERM.viewReports)
          ? [
              {
                to: "/channels",
                icon: LayoutGrid,
                label: t("channels.nav.overview"),
                end: true,
                testId: "nav-channel-overview",
              },
            ]
          : []),
        // Unified inbox: employees who handle conversations, and supervisors who see them all.
        ...(INBOX_READERS.some(can)
          ? [
              {
                to: "/inbox",
                icon: MessagesSquare,
                label: t("channels.nav.inbox"),
                section: "/inbox",
                testId: "nav-inbox",
              },
            ]
          : []),
        ...(channelAccess
          ? [
              {
                to: "/channels/whatsapp",
                icon: MessageCircle,
                label: t("channels.platform.whatsapp"),
                testId: "nav-channel-whatsapp",
              },
              {
                to: "/channels/facebook",
                icon: MessageSquare,
                label: t("channels.platform.facebook"),
                testId: "nav-channel-facebook",
              },
              {
                to: "/channels/instagram",
                icon: Camera,
                label: t("channels.platform.instagram"),
                testId: "nav-channel-instagram",
              },
            ]
          : []),
        ...(can(MESSAGING_PERM.viewMarketing)
          ? [
              {
                to: "/crm/marketing",
                icon: Megaphone,
                label: t("channels.nav.advertising"),
                testId: "nav-marketing",
              },
            ]
          : []),
        ...(can(SHOPIFY_PERM.viewReports)
          ? [
              {
                to: "/channels/shopify-history",
                icon: Archive,
                label: t("channels.nav.shopifyHistory"),
                section: "/channels/shopify-history",
                testId: "nav-shopify-history",
              },
            ]
          : []),
      ],
    },
    {
      id: "finance",
      label: t("nav.groups.finance"),
      items: [
        ...(can("orders.verify_payments") || can("orders.manage_refunds")
          ? [{ to: "/finance/verify", icon: BadgeCheck, label: t("nav.paymentsToVerify") }]
          : []),
        ...(can("business.view_sales")
          ? [
              { to: "/crm/sales", icon: Receipt, label: t("crm.nav.sales") },
              { to: "/crm/payments", icon: CreditCard, label: t("crm.nav.payments") },
            ]
          : []),
      ],
    },
    {
      id: "products",
      label: t("nav.groups.products"),
      items: can("business.view_catalogue")
        ? [
            {
              to: "/crm/products",
              icon: Package,
              label: t("crm.nav.products"),
              section: ["/crm/products", "/crm/catalogue"],
            },
          ]
        : [],
    },
    {
      id: "management",
      label: t("nav.groups.management"),
      items: [
        ...(can("business.view_reports")
          ? [
              { to: "/crm", icon: Gauge, label: t("crm.nav.dashboard"), end: true },
              { to: "/crm/reports", icon: LineChart, label: t("crm.nav.reports") },
            ]
          : []),
        // Shopify figures are part of Reports (Shopify source, 2027-01-01); the separate entry
        // remains only for a viewer without the business reports.
        ...(can(SHOPIFY_PERM.viewReports) && !can("business.view_reports")
          ? [
              {
                to: "/commerce/report",
                icon: PieChart,
                label: t("shopify.nav.report"),
                testId: "nav-shopify-report",
              },
            ]
          : []),
        ...(can("orders.supervise_work") || can("calls.view_operations")
          ? [{ to: "/management/team", icon: Users, label: t("nav.teamWorkload") }]
          : []),
        ...(can("calls.view_operations")
          ? [
              {
                to: "/operations",
                icon: LayoutDashboard,
                label: t("nav.callOperations"),
                section: "/operations",
                exclude: ["/operations/messaging"],
              },
            ]
          : []),
        // Data review covers customer identities and product matches (NAV-2, 2027-01-01).
        ...(can("business.review_data")
          ? [
              {
                to: "/crm/review/identities",
                icon: SearchCheck,
                label: t("crm.nav.review"),
                section: "/crm/review",
              },
            ]
          : []),
      ],
    },
    {
      id: "administration",
      label: t("nav.groups.administration"),
      items: [
        ...(can("accounts.manage_users")
          ? [{ to: "/admin/users", icon: UsersRound, label: t("nav.users") }]
          : []),
        // Technical integration management: channel accounts, webhooks, privacy requests and
        // online store connections (their own permissions).
        ...(can(MESSAGING_PERM.manageChannels)
          ? [
              {
                to: "/operations/messaging",
                icon: RadioTower,
                label: t("channels.nav.channelAdmin"),
                testId: "nav-messaging-admin",
              },
            ]
          : []),
        ...(can(SHOPIFY_PERM.manageStores)
          ? [
              {
                to: "/commerce/stores",
                icon: Store,
                label: t("channels.nav.storeAdmin"),
                testId: "nav-shopify-stores",
              },
            ]
          : []),
        ...(can("audit.view_auditevent")
          ? [{ to: "/admin/audit", icon: ScrollText, label: t("nav.audit") }]
          : []),
        // System status: technical diagnostics, Super Admins only (U-03; AGENTS.md §9).
        ...(user.role === "super_admin"
          ? [{ to: "/status", icon: Activity, label: t("health.title") }]
          : []),
      ],
    },
  ];
  const visible = groups.filter((group) => group.items.length > 0);
  const total = visible.reduce((sum, group) => sum + group.items.length, 0);
  const foldable = total > FOLD_THRESHOLD;
  const match = SECTIONS.find(([prefix]) => pathname === prefix || pathname.startsWith(prefix));
  const activeGroup = match?.[1];
  const isOpen = (id: GroupKey) => !foldable || id === activeGroup || !collapsed.includes(id);
  const toggle = (id: GroupKey) => {
    const next = isOpen(id) ? [...collapsed, id] : collapsed.filter((g) => g !== id);
    setCollapsed(next);
    try {
      localStorage.setItem(COLLAPSE_KEY, JSON.stringify(next));
    } catch {
      // Storage unavailable: the choice lasts for this page only.
    }
  };
  const Separator = i18n.dir() === "rtl" ? ChevronLeft : ChevronRight;
  const roleLabel = t(`roles.${user.role ?? "none"}`);
  const groupLabel = activeGroup ? t(`nav.groups.${activeGroup}`) : null;

  return (
    <div className="min-h-dvh bg-bg text-fg lg:grid lg:grid-cols-[15.5rem_minmax(0,1fr)] lg:gap-3 lg:p-3">
      <a
        href="#main"
        className="sr-only z-50 rounded-control bg-primary px-4 py-2 text-sm text-on-primary focus:not-sr-only focus:fixed focus:start-4 focus:top-4"
      >
        {t("nav.skipToContent")}
      </a>

      <aside className="bg-sidebar text-sidebar-fg lg:sticky lg:top-3 lg:flex lg:h-[calc(100dvh-1.5rem)] lg:flex-col lg:rounded-panel lg:shadow-raised">
        <div className="flex items-center gap-3 px-4 py-2.5 lg:block lg:px-5 lg:pt-4 lg:pb-2.5">
          <BrandLogo background="dark" height={44} className="max-lg:h-10 max-lg:w-auto" />
          <p className="text-xs leading-snug font-medium text-gold-soft lg:mt-2">{t("appName")}</p>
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
        <div className="mx-5 hidden h-px bg-sidebar-line lg:block" aria-hidden />
        <nav
          id="app-navigation"
          aria-label={t("nav.label")}
          onKeyDown={(event) => {
            if (event.key === "Escape" && menuOpen) {
              setMenuPath(null);
              menuButton.current?.focus();
            }
          }}
          className={`${menuOpen ? "flex" : "hidden"} max-h-[calc(100dvh-4.5rem)] flex-col gap-0.5 overflow-y-auto overscroll-contain border-t border-sidebar-line px-2.5 py-2 lg:flex lg:max-h-none lg:min-h-0 lg:flex-1 lg:border-t-0 lg:py-1`}
          data-testid="app-navigation"
        >
          {visible.map((group) => (
            <NavGroup
              key={group.id}
              id={group.id}
              label={group.label}
              items={group.items}
              open={isOpen(group.id)}
              foldable={foldable}
              onToggle={() => toggle(group.id)}
            />
          ))}
          {/* Small screens: account and sign-out live at the end of the menu. */}
          <div className="mt-2 border-t border-sidebar-line pt-2 lg:hidden">
            <NavItem item={{ to: "/account", icon: CircleUserRound, label: t("nav.account") }} />
          </div>
        </nav>
        <UserCard name={user.full_name} role={roleLabel} />
      </aside>

      <div className="flex min-w-0 flex-col lg:gap-3">
        <header className="sticky top-0 z-10 border-b border-line bg-surface/95 backdrop-blur-sm lg:top-3 lg:rounded-card lg:border lg:shadow-card">
          <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-2 px-4 py-2 sm:px-5">
            <nav aria-label={t("nav.breadcrumb")} className="hidden min-w-0 sm:block">
              <ol className="flex items-center gap-1.5 text-sm" data-testid="breadcrumb">
                <li className="truncate text-fg-muted">{t("appName")}</li>
                {groupLabel &&
                  match?.[2] !== "nav.account" &&
                  groupLabel !== t(match?.[2] ?? "") && (
                    <>
                      <li aria-hidden>
                        <Separator className="size-3.5 text-fg-muted/60" />
                      </li>
                      <li className="truncate text-fg-muted">{groupLabel}</li>
                    </>
                  )}
                {match && (
                  <>
                    <li aria-hidden>
                      <Separator className="size-3.5 text-fg-muted/60" />
                    </li>
                    <li aria-current="page" className="truncate font-medium text-fg">
                      {t(match[2])}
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
          className="flex-1 px-3 py-4 outline-none sm:px-5 lg:px-4 lg:pt-1 lg:pb-6"
        >
          <div className="mx-auto w-full max-w-[90rem]">
            {pathname.startsWith("/operations") &&
              !pathname.startsWith("/operations/messaging") &&
              can("calls.view_operations") && <OperationsTabs />}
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

/** Desktop: the signed-in employee with "My account" (B044: account actions live in the
 * account area, not in the navigation; "Sign out" stays in the header). */
function UserCard({ name, role }: { name: string; role: string }) {
  const { t } = useTranslation();
  return (
    <div className="mx-2.5 mb-2.5 hidden rounded-card bg-sidebar-hover p-2.5 lg:block">
      <div className="flex items-center gap-2.5">
        <Avatar name={name} size="sm" />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium text-sidebar-fg">{name}</p>
          <p className="truncate text-xs text-sidebar-muted">{role}</p>
        </div>
      </div>
      <Link
        to="/account"
        className="mt-2 flex items-center gap-1.5 rounded-control px-2 py-1 text-xs font-medium text-sidebar-muted hover:bg-sidebar-active hover:text-sidebar-fg focus-visible:outline-2 focus-visible:outline-gold"
        data-testid="account-link"
      >
        <CircleUserRound aria-hidden className="size-3.5" />
        {t("nav.account")}
      </Link>
    </div>
  );
}
