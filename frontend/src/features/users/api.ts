/** User-management API client (Super Admin). Contracts: Engineering/API_CONTRACTS.md §3. */
import { z } from "zod";

import { requestJson } from "../../lib/http";
import { roleSchema, type Role } from "../auth/api";

export const statusSchema = z.enum(["active", "invited", "invitation_expired", "suspended"]);
export type AccountStatus = z.infer<typeof statusSchema>;

export const userSchema = z.object({
  id: z.string(),
  email: z.string(),
  full_name: z.string(),
  role: roleSchema.nullable(),
  status: statusSchema,
  preferred_language: z.enum(["ar", "en"]),
  mfa_enabled: z.boolean(),
  locked: z.boolean(),
  has_active_session: z.boolean(),
  last_login: z.string().nullable(),
  date_joined: z.string(),
});
export type ManagedUser = z.infer<typeof userSchema>;

export const userDetailSchema = userSchema.extend({
  suspended_at: z.string().nullable(),
  locked_until: z.string().nullable(),
  invitation: z.object({ created_at: z.string(), expires_at: z.string() }).nullable(),
  session: z
    .object({ created_at: z.string(), last_seen_at: z.string(), mfa_verified: z.boolean() })
    .nullable(),
  // Super Admin (current or former): password/MFA recovery is break-glass only (server-enforced).
  privileged: z.boolean().default(false),
});
export type ManagedUserDetail = z.infer<typeof userDetailSchema>;

const pageSchema = <T extends z.ZodType>(item: T) =>
  z.object({
    next: z.string().nullable(),
    previous: z.string().nullable(),
    results: z.array(item),
  });

export const linkSchema = z.object({ path: z.string(), expires_at: z.string() });
export type IssuedLink = z.infer<typeof linkSchema>;

const actionResultSchema = z.object({
  user: userDetailSchema,
  invitation: linkSchema.optional(),
  password_reset: linkSchema.optional(),
  revoked: z.number().optional(),
});
export type ActionResult = z.infer<typeof actionResultSchema>;

export const auditEventSchema = z.object({
  id: z.string(),
  occurred_at: z.string(),
  actor: z.object({ id: z.string(), email: z.string() }).nullable(),
  actor_type: z.string(),
  action: z.string(),
  outcome: z.string(),
  target_type: z.string(),
  target_id: z.string(),
  ip_address: z.string().nullable(),
  metadata: z.record(z.string(), z.unknown()),
});
export type AuditEvent = z.infer<typeof auditEventSchema>;

export interface UserFilters {
  search?: string;
  role?: Role | "";
  status?: AccountStatus | "";
}

export function listUsers(filters: UserFilters, cursorUrl?: string | null) {
  if (cursorUrl) return requestJson(cursorUrl, pageSchema(userSchema));
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value);
  const query = params.toString();
  return requestJson(`/api/v1/users/${query ? `?${query}` : ""}`, pageSchema(userSchema));
}

export function getUser(id: string) {
  return requestJson(`/api/v1/users/${id}/`, userDetailSchema);
}

export function createUser(input: {
  email: string;
  full_name: string;
  role: Role;
  preferred_language: "ar" | "en";
}) {
  return requestJson(
    "/api/v1/users/",
    z.object({ user: userDetailSchema, invitation: linkSchema }),
    { json: input },
  );
}

export function updateUser(id: string, input: { full_name?: string }) {
  return requestJson(`/api/v1/users/${id}/`, userDetailSchema, { method: "PATCH", json: input });
}

export type UserAction =
  | "invitation"
  | "suspend"
  | "reactivate"
  | "password-reset"
  | "mfa/reset"
  | "sessions/revoke"
  | "unlock";

export function runUserAction(id: string, action: UserAction) {
  return requestJson(`/api/v1/users/${id}/${action}/`, actionResultSchema, {
    method: "POST",
    json: {},
  });
}

export function revokeInvitation(id: string) {
  return requestJson(`/api/v1/users/${id}/invitation/`, z.object({ user: userDetailSchema }), {
    method: "DELETE",
  });
}

export function changeRole(id: string, role: Role) {
  return requestJson(`/api/v1/users/${id}/role/`, actionResultSchema, { json: { role } });
}

export function userAudit(id: string) {
  return requestJson(
    `/api/v1/users/${id}/audit/`,
    z.object({ results: z.array(auditEventSchema) }),
  );
}

export function listAuditEvents(
  filters: { action?: string; outcome?: string },
  cursorUrl?: string | null,
) {
  if (cursorUrl) return requestJson(cursorUrl, pageSchema(auditEventSchema));
  const params = new URLSearchParams();
  if (filters.action) params.set("action", filters.action);
  if (filters.outcome) params.set("outcome", filters.outcome);
  const query = params.toString();
  return requestJson(
    `/api/v1/audit-events/${query ? `?${query}` : ""}`,
    pageSchema(auditEventSchema),
  );
}

/** Full link for copying: same origin as the app; the token stays in the fragment. */
export function absoluteLink(path: string): string {
  return `${window.location.origin}${path}`;
}
