import type { RouteObject } from "react-router";

import { AccountPage, AgentWorkspacePage } from "../pages/AccountPages";
import { AuditPage } from "../pages/admin/AuditPage";
import { UserCreatePage, UserDetailPage, UsersPage } from "../pages/admin/UsersPages";
import { ActivatePage, ResetPasswordPage } from "../pages/auth/LinkPages";
import { LoginPage } from "../pages/auth/LoginPage";
import { MfaSetupPage, MfaVerifyPage } from "../pages/auth/MfaPages";
import { HomePage } from "../pages/HomePage";
import { NotFoundPage } from "../pages/NotFoundPage";
import { AppLayout } from "./AppLayout";
import { HomeRedirect, RequireAuth } from "./guards";
import { RootLayout } from "./RootLayout";

const MANAGE_USERS = "accounts.manage_users";
const VIEW_AUDIT = "audit.view_auditevent";
const AGENT_WORKSPACE = "accounts.access_agent_workspace";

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
