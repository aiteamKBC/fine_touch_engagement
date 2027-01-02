import type { ReactNode } from "react";
import { Navigate, type RouteObject } from "react-router";

import { AccountPage } from "../pages/AccountPages";
import { AgentWorkspacePage } from "../pages/agent/AgentWorkspacePage";
import { AuditPage } from "../pages/admin/AuditPage";
import {
  AllCallHistoryPage,
  AnyCallDetailPage,
  OwnCallDetailPage,
  OwnCallHistoryPage,
} from "../pages/calls/CallHistoryPages";
import { UserCreatePage, UserDetailPage, UsersPage } from "../pages/admin/UsersPages";
import { ActivatePage, ResetPasswordPage } from "../pages/auth/LinkPages";
import { LoginPage } from "../pages/auth/LoginPage";
import { MfaSetupPage, MfaVerifyPage } from "../pages/auth/MfaPages";
import { HomePage } from "../pages/HomePage";
import { NotFoundPage } from "../pages/NotFoundPage";
import { PaymentsToVerifyPage } from "../pages/finance/PaymentsToVerifyPage";
import { TeamWorkloadPage } from "../pages/management/TeamWorkloadPage";
import { MyWorkPage } from "../pages/work/MyWorkPage";
import { OverviewPage } from "../pages/operations/OverviewPage";
import { PerformancePage } from "../pages/operations/PerformancePage";
import { QualityPage } from "../pages/operations/QualityPage";
import { RecordingsPage } from "../pages/operations/RecordingsPage";
import { CrmLayout } from "../pages/crm/CrmLayout";
import { CustomerCreatePage, CustomerDetailPage, CustomersPage } from "../pages/crm/CustomersPages";
import { DashboardPage } from "../pages/crm/DashboardPage";
import { CataloguePage, ProductDetailPage, ProductsPage } from "../pages/crm/ProductsPages";
import { OpportunitiesPage, QuoteDetailPage, QuotesPage } from "../pages/crm/QuotesPages";
import {
  HeldHistoricalPage,
  IdentityReviewPage,
  ProductReviewPage,
  TestRecordsPage,
  UatCleanupPage,
} from "../pages/crm/ReviewPages";
import { PaymentsPage, ReportsPage, SaleDetailPage, SalesPage } from "../pages/crm/SalesPages";
import { OrderCreatePage, OrderDetailPage, OrdersPage } from "../pages/crm/OrdersPages";
import {
  QuotationCreatePage,
  QuotationDetailPage,
  QuotationsPage,
} from "../pages/crm/QuotationsPages";
import {
  ReservationCreatePage,
  ReservationDetailPage,
  ReservationsPage,
} from "../pages/crm/ReservationsPages";
import { CaseCreatePage, CaseDetailPage, CasesPage } from "../pages/crm/CasesPages";
import { SalesWorkspacePage } from "../pages/crm/SalesWorkspace";
import { DataDeletionStatusPage } from "../pages/messaging/DataDeletionStatusPage";
import { InboxPage } from "../pages/messaging/InboxPage";
import { MarketingPage } from "../pages/messaging/MarketingPage";
import { MessagingAdminPage } from "../pages/messaging/MessagingAdminPage";
import { SocialDashboardPage } from "../pages/messaging/SocialDashboardPage";
import { INBOX_READERS, MESSAGING_PERM } from "../features/messaging/components";
import { SHOPIFY_PERM } from "../features/shopify/api";
import { AbandonedCheckoutsPage } from "../pages/shopify/AbandonedCheckoutsPage";
import { ShopifyReportRoute } from "../pages/shopify/ShopifyReportPage";
import { ShopifyHistoryOrderPage, ShopifyHistoryPage } from "../pages/shopify/ShopifyHistoryPage";
import { ChannelOverviewPage, ChannelPlatformPage } from "../pages/channels/ChannelPages";
import { ShopifyStoresPage } from "../pages/shopify/ShopifyStoresPage";
import { CASE_READERS, ORDER_PERM, SALES_DOCUMENT_READERS } from "../features/orders/components";
import { AppLayout } from "./AppLayout";
import { HomeRedirect, RequireAuth } from "./guards";
import { RootLayout } from "./RootLayout";

const MANAGE_USERS = "accounts.manage_users";
const VIEW_AUDIT = "audit.view_auditevent";
const AGENT_WORKSPACE = "accounts.access_agent_workspace";
const HANDLE_CALLS = "calls.handle_calls";
const VIEW_OPERATIONS = "calls.view_operations";
// Business CRM (B040): view permissions; the backend also filters data by role.
const CRM_CUSTOMERS = "business.view_customers";
const CRM_MANAGE_CUSTOMERS = "business.manage_customers";
const CRM_CATALOGUE = "business.view_catalogue";
const CRM_SALES = "business.view_sales";
const CRM_QUOTES = "business.view_quotes";
const CRM_REPORTS = "business.view_reports";
const CRM_REVIEW = "business.review_data";

// Digital Channels: the platform pages follow the channel status endpoint; the overview also opens
// for viewers of the online store history.
const CHANNEL_STATUS_READERS = [
  ...INBOX_READERS,
  MESSAGING_PERM.manageChannels,
  MESSAGING_PERM.viewMarketing,
];
const CHANNEL_READERS = [...CHANNEL_STATUS_READERS, SHOPIFY_PERM.viewReports];

const guarded = (path: string, permission: string, element: ReactNode): RouteObject => ({
  path,
  element: <RequireAuth permission={permission}>{element}</RequireAuth>,
});
const guardedAny = (
  path: string,
  permissions: readonly string[],
  element: ReactNode,
): RouteObject => ({
  path,
  element: <RequireAuth anyPermission={permissions}>{element}</RequireAuth>,
});

/**
 * React Router 8 in SPA (data/declarative) mode — not framework mode (T001).
 * Route guards are UX only; the backend enforces authorization (T005).
 */
export const routes: RouteObject[] = [
  { index: true, element: <HomeRedirect /> },
  {
    element: <RootLayout />,
    children: [
      { path: "login", element: <LoginPage /> },
      { path: "login/mfa", element: <MfaVerifyPage /> },
      { path: "login/mfa/setup", element: <MfaSetupPage /> },
      { path: "activate", element: <ActivatePage /> },
      { path: "reset-password", element: <ResetPasswordPage /> },
      // Public status of a data-deletion request (the address given to the platforms; no sign-in).
      { path: "data-deletion/:code", element: <DataDeletionStatusPage /> },
    ],
  },
  {
    element: <AppLayout />,
    children: [
      { path: "account", element: <AccountPage /> },
      // B044: personal operational home (contents follow the user's permissions).
      { path: "work", element: <MyWorkPage /> },
      guardedAny(
        "finance/verify",
        ["orders.verify_payments", "orders.manage_refunds", "orders.record_payments"],
        <PaymentsToVerifyPage />,
      ),
      // Unified inbox (omnichannel CRM): assigned conversations, or all of them for supervisors.
      // One route for the list and an open conversation, so the list stays mounted.
      guardedAny("inbox/:conversationId?", INBOX_READERS, <InboxPage />),
      guardedAny(
        "management/team",
        ["orders.supervise_work", VIEW_OPERATIONS],
        <TeamWorkloadPage />,
      ),
      {
        // Technical diagnostics: MFA-verified Super Admins only (enforced by the backend).
        path: "status",
        element: (
          <RequireAuth role="super_admin">
            <HomePage />
          </RequireAuth>
        ),
      },
      {
        path: "agent",
        element: (
          <RequireAuth permission={AGENT_WORKSPACE}>
            <AgentWorkspacePage />
          </RequireAuth>
        ),
      },
      guarded("agent/calls", HANDLE_CALLS, <OwnCallHistoryPage />),
      guarded("agent/calls/:callId", HANDLE_CALLS, <OwnCallDetailPage />),
      guarded("operations", VIEW_OPERATIONS, <OverviewPage />),
      // Follow-up supervision moved into Team workload (B044); the old address keeps working.
      guarded(
        "operations/follow-ups",
        VIEW_OPERATIONS,
        <Navigate to="/management/team?tab=follow-ups" replace />,
      ),
      // Messaging channels administration: its own permission, not the call operations view.
      guarded("operations/messaging", MESSAGING_PERM.manageChannels, <MessagingAdminPage />),
      // Shopify stores: administration and abandoned checkouts (store managers). The former store
      // report address opens Reports with the Shopify source (2027-01-01), or the stand-alone
      // report for a viewer without the business reports.
      guarded("commerce/stores", SHOPIFY_PERM.manageStores, <ShopifyStoresPage />),
      guarded("commerce/checkouts", SHOPIFY_PERM.manageStores, <AbandonedCheckoutsPage />),
      guardedAny(
        "commerce/report",
        [SHOPIFY_PERM.viewReports, CRM_REPORTS],
        <ShopifyReportRoute />,
      ),
      // Digital Channels (revision 2027-01-01): channel overview, one page per platform, and the
      // historical data of the former online store (independent of any live connection).
      guardedAny("channels", CHANNEL_READERS, <ChannelOverviewPage />),
      guarded("channels/shopify-history", SHOPIFY_PERM.viewReports, <ShopifyHistoryPage />),
      guarded(
        "channels/shopify-history/orders/:orderKey",
        SHOPIFY_PERM.viewReports,
        <ShopifyHistoryOrderPage />,
      ),
      guardedAny("channels/:platform", CHANNEL_STATUS_READERS, <ChannelPlatformPage />),
      guarded("operations/performance", VIEW_OPERATIONS, <PerformancePage />),
      guarded("operations/quality", VIEW_OPERATIONS, <QualityPage />),
      guarded("operations/recordings", VIEW_OPERATIONS, <RecordingsPage />),
      guarded("operations/calls", VIEW_OPERATIONS, <AllCallHistoryPage />),
      guarded("operations/calls/:callId", VIEW_OPERATIONS, <AnyCallDetailPage />),
      {
        path: "crm",
        element: <CrmLayout />,
        children: [
          {
            index: true,
            element: (
              <RequireAuth permission={CRM_REPORTS}>
                <DashboardPage />
              </RequireAuth>
            ),
          },
          // Unified sales workspace (B043): view customers, and capture leads or sales documents.
          guarded(
            "workspace",
            CRM_CUSTOMERS,
            <RequireAuth anyPermission={[HANDLE_CALLS, ORDER_PERM.manage]}>
              <SalesWorkspacePage />
            </RequireAuth>,
          ),
          guarded("customers", CRM_CUSTOMERS, <CustomersPage />),
          guarded("marketing", MESSAGING_PERM.viewMarketing, <MarketingPage />),
          guarded("social-dashboard", MESSAGING_PERM.viewAll, <SocialDashboardPage />),
          guarded("customers/new", CRM_MANAGE_CUSTOMERS, <CustomerCreatePage />),
          guarded("customers/:customerId", CRM_CUSTOMERS, <CustomerDetailPage />),
          guarded("products", CRM_CATALOGUE, <ProductsPage />),
          guarded("products/:productKey", CRM_CATALOGUE, <ProductDetailPage />),
          guarded("catalogue", CRM_CATALOGUE, <CataloguePage />),
          guarded("sales", CRM_SALES, <SalesPage />),
          guarded("sales/:saleKey", CRM_SALES, <SaleDetailPage />),
          guarded("payments", CRM_SALES, <PaymentsPage />),
          guarded("reports", CRM_REPORTS, <ReportsPage />),
          guarded("quotes", CRM_QUOTES, <QuotesPage />),
          guarded("quotes/:quoteKey", CRM_QUOTES, <QuoteDetailPage />),
          guarded("opportunities", CRM_QUOTES, <OpportunitiesPage />),
          // Sales desk: documents created by employees (read: any sales desk permission).
          guardedAny("orders", SALES_DOCUMENT_READERS, <OrdersPage />),
          guarded("orders/new", ORDER_PERM.manage, <OrderCreatePage />),
          guardedAny("orders/:orderId", SALES_DOCUMENT_READERS, <OrderDetailPage />),
          guardedAny("quotations", SALES_DOCUMENT_READERS, <QuotationsPage />),
          guarded("quotations/new", ORDER_PERM.manage, <QuotationCreatePage />),
          guardedAny("quotations/:quotationId", SALES_DOCUMENT_READERS, <QuotationDetailPage />),
          guardedAny("reservations", SALES_DOCUMENT_READERS, <ReservationsPage />),
          guarded("reservations/new", ORDER_PERM.manage, <ReservationCreatePage />),
          guardedAny(
            "reservations/:reservationId",
            SALES_DOCUMENT_READERS,
            <ReservationDetailPage />,
          ),
          guardedAny("cases", CASE_READERS, <CasesPage />),
          guarded("cases/new", ORDER_PERM.manageCases, <CaseCreatePage />),
          guardedAny("cases/:caseId", CASE_READERS, <CaseDetailPage />),
          guarded("review/identities", CRM_REVIEW, <IdentityReviewPage />),
          guarded("review/products", CRM_REVIEW, <ProductReviewPage />),
          guarded("review/test-records", CRM_REVIEW, <TestRecordsPage />),
          guarded("review/historical", CRM_REVIEW, <HeldHistoricalPage />),
          guarded("review/cleanup", "business.uat_cleanup", <UatCleanupPage />),
        ],
      },
      {
        path: "admin/users",
        element: (
          <RequireAuth permission={MANAGE_USERS}>
            <UsersPage />
          </RequireAuth>
        ),
      },
      {
        path: "admin/users/new",
        element: (
          <RequireAuth permission={MANAGE_USERS}>
            <UserCreatePage />
          </RequireAuth>
        ),
      },
      {
        path: "admin/users/:userId",
        element: (
          <RequireAuth permission={MANAGE_USERS}>
            <UserDetailPage />
          </RequireAuth>
        ),
      },
      {
        path: "admin/audit",
        element: (
          <RequireAuth permission={VIEW_AUDIT}>
            <AuditPage />
          </RequireAuth>
        ),
      },
    ],
  },
  { element: <RootLayout />, children: [{ path: "*", element: <NotFoundPage /> }] },
];
