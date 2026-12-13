/**
 * Calls, availability and operations API client. Contracts: Engineering/API_CONTRACTS.md §4.
 * The backend enforces every rule (permissions, ownership, call lifecycle); these functions only
 * call it and validate the responses.
 */
import { z } from "zod";

import { requestJson } from "../../lib/http";

export const presenceStateSchema = z.enum(["offline", "available", "busy", "break", "on_call"]);
export type PresenceState = z.infer<typeof presenceStateSchema>;
/** States an agent can choose; "on call" is set by the system only. */
export const MANUAL_STATES = ["available", "busy", "break", "offline"] as const;
export type ManualState = (typeof MANUAL_STATES)[number];

export const callStatusSchema = z.enum([
  "ringing",
  "in_progress",
  "completed",
  "missed",
  "declined",
  "no_answer",
  "cancelled",
  "failed",
]);
export type CallStatus = z.infer<typeof callStatusSchema>;
export const OPEN_STATUSES: readonly CallStatus[] = ["ringing", "in_progress"];

const personSchema = z.object({ id: z.string(), full_name: z.string() });

export const callSchema = z.object({
  id: z.string(),
  direction: z.enum(["inbound", "outbound"]),
  status: callStatusSchema,
  remote_number: z.string(),
  agent: personSchema.nullable(),
  started_at: z.string(),
  answered_at: z.string().nullable(),
  ended_at: z.string().nullable(),
  end_reason: z.string(),
  on_hold: z.boolean(),
  muted: z.boolean(),
  simulated: z.boolean(),
  total_seconds: z.number(),
  /** Connected time; `null` until the call is answered (and for calls never answered). */
  talk_seconds: z.number().nullable(),
});
export type Call = z.infer<typeof callSchema>;

export const callEventSchema = z.object({
  id: z.string(),
  event_type: z.string(),
  source: z.enum(["provider", "agent", "system"]),
  occurred_at: z.string(),
  actor: personSchema.nullable(),
  applied: z.boolean(),
});
export type CallEvent = z.infer<typeof callEventSchema>;

export const callDetailSchema = callSchema.extend({
  initiated_by: personSchema.nullable(),
  events: z.array(callEventSchema),
});
export type CallDetail = z.infer<typeof callDetailSchema>;

export const presenceSchema = z.object({
  state: presenceStateSchema,
  since: z.string().nullable(),
});
export type Presence = z.infer<typeof presenceSchema>;

export const workspaceSchema = z.object({
  server_time: z.string(),
  simulation: z.boolean(),
  presence: presenceSchema,
  active_call: callSchema.nullable(),
  recent_calls: z.array(callSchema),
});
export type Workspace = z.infer<typeof workspaceSchema> & { clock_offset_ms?: number };

export const agentRowSchema = z.object({
  id: z.string(),
  full_name: z.string(),
  state: presenceStateSchema,
  state_since: z.string().nullable(),
  connection_lost: z.boolean(),
  current_call: callSchema.nullable(),
  calls_today: z.number(),
  last_call_at: z.string().nullable(),
});
export type AgentRow = z.infer<typeof agentRowSchema>;

export const overviewSchema = z.object({
  server_time: z.string(),
  day_start: z.string(),
  simulation: z.boolean(),
  agents: z.object({
    total: z.number(),
    available: z.number(),
    busy: z.number(),
    on_call: z.number(),
    on_break: z.number(),
    offline: z.number(),
  }),
  calls: z.object({
    incoming: z.number(),
    outgoing: z.number(),
    active: z.number(),
    completed: z.number(),
    missed: z.number(),
    average_talk_seconds: z.number().nullable(),
  }),
  agent_rows: z.array(agentRowSchema),
  live_calls: z.array(callSchema),
  recent_calls: z.array(callSchema),
});
export type Overview = z.infer<typeof overviewSchema> & { clock_offset_ms?: number };

const pageSchema = z.object({
  next: z.string().nullable(),
  previous: z.string().nullable(),
  results: z.array(callSchema),
});
export type CallPage = z.infer<typeof pageSchema>;

export interface CallFilters {
  direction?: "" | "inbound" | "outbound";
  status?: "" | "missed" | CallStatus;
  search?: string;
  date_from?: string;
  date_to?: string;
}

function historyUrl(base: string, filters: CallFilters) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) if (value) params.set(key, String(value));
  const query = params.toString();
  return `${base}${query ? `?${query}` : ""}`;
}

/** Server minus browser clock, measured on receipt: timers follow the server's time. */
function withClockOffset<T extends { server_time: string }>(data: T) {
  return { ...data, clock_offset_ms: new Date(data.server_time).getTime() - Date.now() };
}

/** Agent workspace ----------------------------------------------------------------------- */
export const WORKSPACE_QUERY_KEY = ["calls", "workspace"] as const;
const AGENT = "/api/v1/agent";

/** `signal` lets a superseded poll stop in the browser; the server may still finish it. */
export async function fetchWorkspace({ signal }: { signal?: AbortSignal } = {}) {
  return withClockOffset(await requestJson(`${AGENT}/workspace/`, workspaceSchema, { signal }));
}

export function setAvailability(state: ManualState) {
  return requestJson(`${AGENT}/presence/`, presenceSchema, { method: "PUT", json: { state } });
}

export function placeCall(number: string, requestKey: string) {
  return requestJson(`${AGENT}/calls/`, callSchema, {
    json: { number, request_key: requestKey },
  });
}

export type AgentAction = "answer" | "decline" | "hold" | "resume" | "mute" | "unmute" | "hangup";

export function runCallAction(callId: string, action: AgentAction) {
  return requestJson(`${AGENT}/calls/${callId}/${action}/`, callSchema, {
    method: "POST",
    json: {},
  });
}

/** Simulated customer behaviour on the agent's own call (simulation mode only). */
export type RemoteEvent = "answered" | "no_answer" | "hangup" | "abandoned";

export function simulateOwnCallEvent(callId: string, event: RemoteEvent) {
  return requestJson(`${AGENT}/calls/${callId}/simulate/${event}/`, callSchema, {
    method: "POST",
    json: {},
  });
}

export function listOwnCalls(filters: CallFilters, cursorUrl?: string | null) {
  if (cursorUrl) return requestJson(cursorUrl, pageSchema);
  return requestJson(historyUrl(`${AGENT}/calls/`, filters), pageSchema);
}

export function getOwnCall(callId: string) {
  return requestJson(`${AGENT}/calls/${callId}/`, callDetailSchema);
}

/** Operations (Super Admin) --------------------------------------------------------------- */
export const OVERVIEW_QUERY_KEY = ["calls", "overview"] as const;
const OPS = "/api/v1/operations";

export async function fetchOverview({ signal }: { signal?: AbortSignal } = {}) {
  return withClockOffset(await requestJson(`${OPS}/overview/`, overviewSchema, { signal }));
}

export function listAllCalls(filters: CallFilters, cursorUrl?: string | null) {
  if (cursorUrl) return requestJson(cursorUrl, pageSchema);
  return requestJson(historyUrl(`${OPS}/calls/`, filters), pageSchema);
}

export function getAnyCall(callId: string) {
  return requestJson(`${OPS}/calls/${callId}/`, callDetailSchema);
}

export function simulateIncomingCall(agentId: string, number: string, requestKey: string) {
  return requestJson(`${OPS}/simulation/incoming-calls/`, callSchema, {
    json: { agent_id: agentId, number, request_key: requestKey },
  });
}

export function simulateCallEvent(callId: string, event: RemoteEvent) {
  return requestJson(`${OPS}/simulation/calls/${callId}/${event}/`, callSchema, {
    method: "POST",
    json: {},
  });
}

/** Presentation helpers ------------------------------------------------------------------- */

/** Seconds as m:ss or h:mm:ss (Western digits; direction-neutral). */
export function formatDuration(totalSeconds: number): string {
  const seconds = Math.max(0, Math.floor(totalSeconds));
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

/** Live elapsed seconds since `from`, corrected by the server/client clock offset. */
export function elapsedSeconds(from: string, now: number, clockOffsetMs: number): number {
  return Math.max(0, Math.floor((now + clockOffsetMs - new Date(from).getTime()) / 1000));
}

/** Which agent actions the current call state allows (mirrors the backend; UX only). */
export function allowedActions(call: Call): AgentAction[] {
  if (call.status === "ringing") {
    return call.direction === "inbound" ? ["answer", "decline"] : ["hangup"];
  }
  if (call.status === "in_progress") {
    return [call.on_hold ? "resume" : "hold", call.muted ? "unmute" : "mute", "hangup"];
  }
  return [];
}

/** Simulated remote events that are meaningful for the call's state (UX only). */
export function allowedRemoteEvents(call: Call): RemoteEvent[] {
  if (call.status === "ringing") {
    return call.direction === "outbound" ? ["answered", "no_answer"] : ["abandoned"];
  }
  if (call.status === "in_progress") return ["hangup"];
  return [];
}

export function isOpen(call: Pick<Call, "status">): boolean {
  return OPEN_STATUSES.includes(call.status);
}

export function newRequestKey(): string {
  return crypto.randomUUID();
}
