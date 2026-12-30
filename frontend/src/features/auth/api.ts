/**
 * Authentication API client (Phase 2). Contracts: Engineering/API_CONTRACTS.md §3.
 * The backend enforces every rule; these functions only call it and validate responses.
 */
import { useQuery } from "@tanstack/react-query";
import { z } from "zod";

import { requestJson, requestVoid } from "../../lib/http";

export const roleSchema = z.enum(["super_admin", "agent"]);
export type Role = z.infer<typeof roleSchema>;

export const currentUserSchema = z.object({
  id: z.string(),
  email: z.string(),
  full_name: z.string(),
  role: roleSchema.nullable(),
  preferred_language: z.enum(["ar", "en"]),
  permissions: z.array(z.string()),
  mfa_enabled: z.boolean(),
  last_login: z.string().nullable(),
});
export type CurrentUser = z.infer<typeof currentUserSchema>;

export const sessionStateSchema = z.object({
  state: z.enum(["anonymous", "authenticated", "mfa_required", "mfa_enrollment_required"]),
  user: currentUserSchema.nullable(),
});
export type SessionState = z.infer<typeof sessionStateSchema>;

const enrollmentSchema = z.object({
  secret: z.string(),
  provisioning_uri: z.string(),
  qr_svg: z.string().startsWith("<svg"), // generated server-side by the qrcode library
});
const confirmedSchema = sessionStateSchema.extend({ recovery_codes: z.array(z.string()) });
const codesSchema = z.object({ recovery_codes: z.array(z.string()) });
const linkHolderSchema = z.object({ email: z.string(), full_name: z.string() });
const emailSchema = z.object({ email: z.string() });

export const SESSION_QUERY_KEY = ["auth", "session"] as const;
const API = "/api/v1/auth";

export function fetchSession() {
  return requestJson(`${API}/session/`, sessionStateSchema);
}

export function useSession() {
  return useQuery({ queryKey: SESSION_QUERY_KEY, queryFn: fetchSession, staleTime: 30_000 });
}

export function login(email: string, password: string) {
  return requestJson(`${API}/login/`, sessionStateSchema, { json: { email, password } });
}

export function verifyMfa(input: { code?: string; recovery_code?: string }) {
  return requestJson(`${API}/mfa/verify/`, sessionStateSchema, { json: input });
}

export function startMfaEnrollment() {
  return requestJson(`${API}/mfa/enrollment/`, enrollmentSchema, { method: "POST", json: {} });
}

export function confirmMfaEnrollment(code: string) {
  return requestJson(`${API}/mfa/enrollment/confirm/`, confirmedSchema, { json: { code } });
}

export function regenerateRecoveryCodes(code: string) {
  return requestJson(`${API}/mfa/recovery-codes/`, codesSchema, { json: { code } });
}

export function logout() {
  return requestVoid(`${API}/logout/`, { method: "POST" });
}

export function changePassword(current_password: string, new_password: string) {
  return requestVoid(`${API}/password/change/`, { json: { current_password, new_password } });
}

export function setPreferredLanguage(preferred_language: "ar" | "en") {
  return requestJson(`${API}/me/`, currentUserSchema, {
    method: "PATCH",
    json: { preferred_language },
  });
}

export function inspectInvitation(token: string) {
  return requestJson(`${API}/invitations/inspect/`, linkHolderSchema, { json: { token } });
}

export function acceptInvitation(token: string, password: string) {
  return requestJson(`${API}/invitations/accept/`, emailSchema, { json: { token, password } });
}

export function inspectPasswordReset(token: string) {
  return requestJson(`${API}/password-reset/inspect/`, linkHolderSchema, { json: { token } });
}

export function completePasswordReset(token: string, password: string) {
  return requestJson(`${API}/password-reset/complete/`, emailSchema, {
    json: { token, password },
  });
}

/** Permissions that own day-to-day work: their holders start on "My work" (B044). */
const WORK_PERMISSIONS = [
  "business.view_customers",
  "calls.handle_calls",
  "orders.manage_orders",
  "orders.manage_cases",
  "orders.record_payments",
  "orders.verify_payments",
  "orders.supervise_work",
  "calls.view_operations",
  "messaging.handle_conversations",
  "messaging.view_all_conversations",
];

/** Where a signed-in user lands (UX only; the backend enforces access). B044: the personal "My
 * work" page instead of call screens or operational dashboards. */
export function homePathFor(user: CurrentUser): string {
  if (WORK_PERMISSIONS.some((p) => user.permissions.includes(p))) return "/work";
  if (user.permissions.includes("calls.view_operations")) return "/operations";
  if (user.permissions.includes("accounts.manage_users")) return "/admin/users";
  if (user.permissions.includes("accounts.access_agent_workspace")) return "/agent";
  return "/account";
}

/** Reads `token` from the URL fragment (`#token=…`); the fragment never reaches the server. */
export function tokenFromHash(hash: string): string {
  return new URLSearchParams(hash.replace(/^#/, "")).get("token") ?? "";
}
