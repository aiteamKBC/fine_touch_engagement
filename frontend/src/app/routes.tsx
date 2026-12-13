import type { ReactNode } from "react";
import type { RouteObject } from "react-router";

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
import { OverviewPage } from "../pages/operations/OverviewPage";
import { AppLayout } from "./AppLayout";
import { HomeRedirect, RequireAuth } from "./guards";
import { RootLayout } from "./RootLayout";

const MANAGE_USERS = "accounts.manage_users";
const VIEW_AUDIT = "audit.view_auditevent";
const AGENT_WORKSPACE = "accounts.access_agent_workspace";
const HANDLE_CALLS = "calls.handle_calls";
const VIEW_OPERATIONS = "calls.view_operations";

const guarded = (path: string, permission: string, element: ReactNode): RouteObject => ({
  path,
  element: <RequireAuth permission={permission}>{element}</RequireAuth>,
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
    ],
  },
  {
    element: <AppLayout />,
    children: [
      { path: "account", element: <AccountPage /> },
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
      guarded("operations/calls", VIEW_OPERATIONS, <AllCallHistoryPage />),
      guarded("operations/calls/:callId", VIEW_OPERATIONS, <AnyCallDetailPage />),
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
