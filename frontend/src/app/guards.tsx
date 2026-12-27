/**
 * Route guards — UX only. Every protected endpoint is enforced by the backend (T005); these
 * guards only avoid showing screens the user cannot use.
 */
import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";

import { Spinner } from "../components/ui";
import { homePathFor, useSession, type Role } from "../features/auth/api";

export function RequireAuth({
  permission,
  anyPermission,
  role,
  children,
}: {
  permission?: string;
  /** Any one of these permissions is enough (screens shared by several permissions). */
  anyPermission?: readonly string[];
  /** For rules about the role itself (system status: Super Admin only). */
  role?: Role;
  children: ReactNode;
}) {
  const session = useSession();
  const location = useLocation();
  if (session.isPending) return <Spinner />;
  if (session.isError) return <Navigate to="/login" replace />;
  const { state, user } = session.data;
  if (state === "mfa_required") return <Navigate to="/login/mfa" replace />;
  if (state === "mfa_enrollment_required") return <Navigate to="/login/mfa/setup" replace />;
  if (state !== "authenticated" || !user) {
    // The requested page (with its filters) is reopened after sign-in (U-02).
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  }
  if (
    (permission && !user.permissions.includes(permission)) ||
    (anyPermission && !anyPermission.some((p) => user.permissions.includes(p))) ||
    (role && user.role !== role)
  ) {
    return <Navigate to={homePathFor(user)} replace />;
  }
  return <>{children}</>;
}

/** "/" → the user's workspace, or the sign-in page. */
export function HomeRedirect() {
  const session = useSession();
  if (session.isPending) return <Spinner />;
  const data = session.data;
  if (data?.state === "authenticated" && data.user)
    return <Navigate to={homePathFor(data.user)} replace />;
  if (data?.state === "mfa_required") return <Navigate to="/login/mfa" replace />;
  if (data?.state === "mfa_enrollment_required") return <Navigate to="/login/mfa/setup" replace />;
  return <Navigate to="/login" replace />;
}
