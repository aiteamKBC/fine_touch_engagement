/**
 * Calls, availability and operations API client. Contracts: Engineering/API_CONTRACTS.md §4.
 * The backend enforces every rule (permissions, ownership, call lifecycle); these functions only
 * call it and validate the responses.
 */
import { z } from "zod";

import { requestJson } from "../../lib/http";

export const presenceStateSchema = z.enum([
  "offline",
  "available",
  "busy",
  "break",
  "on_call",
  "wrap_up",
]);
export type PresenceState = z.infer<typeof presenceStateSchema>;
/** States an agent can choose; "on call" and "after-call work" are set by the system only. */
export const MANUAL_STATES = ["available", "busy", "break", "offline"] as const;
export type ManualState = (typeof MANUAL_STATES)[number];

export const callStatusSchema = z.enum([
  "queued",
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
export const OPEN_STATUSES: readonly CallStatus[] = ["queued", "ringing", "in_progress"];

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
  /** Handled through the test adapter: never a real telephone conversation. */
  simulated: z.boolean(),
  leg: z.enum(["customer", "transfer", "consult"]),
  parent_call_id: z.string().nullable(),
  transfer_mode: z.string(),
  queued_at: z.string().nullable(),
  offered_at: z.string().nullable(),
  callback_id: z.string().nullable(),
  follow_up_id: z.string().nullable(),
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
  /** Safe details only (counts, modes, reasons): never numbers or keypad digits. */
  details: z.record(z.string(), z.unknown()).default({}),
});
export type CallEvent = z.infer<typeof callEventSchema>;

export const callDetailSchema = callSchema.extend({
  initiated_by: personSchema.nullable(),
  events: z.array(callEventSchema),
});
export type CallDetail = z.infer<typeof callDetailSchema>;

export const DEVICE_STATUSES = [
  "unknown",
  "ready",
  "no_permission",
  "no_microphone",
  "unsupported",
  "error",
] as const;
export const deviceStatusSchema = z.enum(DEVICE_STATUSES);
export type DeviceStatus = z.infer<typeof deviceStatusSchema>;
export type ReportableDeviceStatus = Exclude<DeviceStatus, "unknown">;

export const presenceSchema = z.object({
  state: presenceStateSchema,
  since: z.string().nullable(),
  wrap_up_until: z.string().nullable(),
  wrap_up_call_id: z.string().nullable(),
  device_status: deviceStatusSchema,
  device_checked_at: z.string().nullable(),
});
export type Presence = z.infer<typeof presenceSchema>;

/** What the application knows about the telephone connection (no provider is contacted). */
export const telephonySchema = z.object({
  configured: z.boolean(),
  test_mode: z.boolean(),
  /** Last known state: simulated, not_configured, configured, healthy or unreachable. */
  state: z.string(),
  /** Whether calls can be placed and answered now. */
  available: z.boolean(),
});
export type Telephony = z.infer<typeof telephonySchema>;

const transferInfoSchema = z.object({
  call_id: z.string(),
  leg: z.enum(["transfer", "consult"]),
  mode: z.string(),
  status: callStatusSchema,
  target: personSchema.nullable(),
});

export const activeCallSchema = callSchema.extend({
  transfer: transferInfoSchema.nullable(),
  transferred_from: personSchema.nullable(),
});
export type ActiveCall = z.infer<typeof activeCallSchema>;

export const workspaceSchema = z.object({
  server_time: z.string(),
  simulation: z.boolean(),
  telephony: telephonySchema,
  settings: z.object({
    wrap_up_seconds: z.number(),
    offer_timeout_seconds: z.number(),
    dialing_mode: z.string(),
  }),
  presence: presenceSchema,
  active_call: activeCallSchema.nullable(),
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
  wrap_up_until: z.string().nullable(),
  device_status: deviceStatusSchema,
});
export type AgentRow = z.infer<typeof agentRowSchema>;

export const overviewSchema = z.object({
  server_time: z.string(),
  day_start: z.string(),
  simulation: z.boolean(),
  telephony: telephonySchema,
  settings: z.object({
    max_concurrent_calls: z.number(),
    queue_max_length: z.number(),
    wrap_up_seconds: z.number(),
  }),
  agents: z.object({
    total: z.number(),
    available: z.number(),
    busy: z.number(),
    on_call: z.number(),
    on_break: z.number(),
    wrap_up: z.number(),
    offline: z.number(),
  }),
  calls: z.object({
    incoming: z.number(),
    outgoing: z.number(),
    active: z.number(),
    queued: z.number(),
    completed: z.number(),
    missed: z.number(),
    test_calls_today: z.number(),
    open_callbacks: z.number(),
    average_talk_seconds: z.number().nullable(),
  }),
  agent_rows: z.array(agentRowSchema),
  live_calls: z.array(callSchema),
  queued_calls: z.array(callSchema),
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
  /** Operations only: one employee's calls (performance drill-down). */
  agent?: string;
  /** Operations only: false leaves simulated test calls out (server default: included). */
  include_test?: boolean;
}

function historyUrl(base: string, filters: CallFilters) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters))
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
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

export function setDeviceStatus(status: ReportableDeviceStatus) {
  return requestJson(`${AGENT}/devices/`, presenceSchema, { method: "PUT", json: { status } });
}

/** End after-call work now ("Ready"). */
export function finishWrapUp() {
  return requestJson(`${AGENT}/presence/ready/`, presenceSchema, { method: "POST", json: {} });
}

/** Preview dialling: a typed number, or a callback / follow-up whose number the server reads. */
export type DialTarget = { number: string } | { callback_id: string } | { follow_up_id: string };

export function placeCall(target: string | DialTarget, requestKey: string) {
  const body = typeof target === "string" ? { number: target } : target;
  return requestJson(`${AGENT}/calls/`, callSchema, {
    json: { ...body, request_key: requestKey },
  });
}

export function sendDtmf(callId: string, digits: string) {
  return requestJson(`${AGENT}/calls/${callId}/dtmf/`, callSchema, { json: { digits } });
}

export const transferTargetSchema = z.object({
  id: z.string(),
  full_name: z.string(),
  state: presenceStateSchema,
  available: z.boolean(),
});
export type TransferTarget = z.infer<typeof transferTargetSchema>;
export type TransferMode = "blind" | "attended";

export function listTransferTargets() {
  return requestJson(
    `${AGENT}/transfer-targets/`,
    z.object({ targets: z.array(transferTargetSchema) }),
  );
}

const transferStateSchema = z.object({ call: activeCallSchema.nullable() });

export function startTransfer(callId: string, targetAgentId: string, mode: TransferMode) {
  return requestJson(`${AGENT}/calls/${callId}/transfer/`, transferStateSchema, {
    json: { target_agent_id: targetAgentId, mode },
  });
}

export function finishTransfer(callId: string, step: "complete" | "cancel") {
  return requestJson(`${AGENT}/calls/${callId}/transfer/${step}/`, transferStateSchema, {
    method: "POST",
    json: {},
  });
}

/** Caller identification through the customer directory (read-only). */
export const callerSchema = z.object({
  identified: z.boolean(),
  state: z.enum(["identified", "unidentified", "unavailable", "not_checked_test"]),
  customer: z
    .object({
      reference: z.string(),
      display_name: z.string(),
      customer_type: z.string(),
      lifecycle_stage: z.string(),
      status: z.string(),
      preferred_language: z.string(),
      // Set only when the number resolved to one active customer record (B044); else null.
      customer_id: z.string().nullish(),
    })
    .nullable(),
});
export type Caller = z.infer<typeof callerSchema>;

export function identifyCaller(callId: string) {
  return requestJson(`${AGENT}/calls/${callId}/customer/`, callerSchema);
}

export const OUTCOMES = [
  "interested",
  "follow_up_required",
  "wants_to_order",
  "general_enquiry",
  "not_interested",
  "closed_without_saving",
] as const;
export type Outcome = (typeof OUTCOMES)[number];
/** Outcomes that keep the caller as a lead (the others record the call result only). */
export const SAVES_CALLER: readonly Outcome[] = [
  "interested",
  "follow_up_required",
  "wants_to_order",
];

export const outcomeSchema = z.object({
  id: z.string(),
  call_id: z.string(),
  outcome: z.enum(OUTCOMES),
  customer_reference: z.string(),
  /** The linked CRM customer (opens the customer profile); null when none. */
  customer_id: z.string().nullable().optional().default(null),
  registration: z.string(),
  customer_created: z.boolean(),
  opportunity_id: z.string().nullable(),
  note: z.string(),
  recorded_at: z.string(),
});
export type RecordedOutcome = z.infer<typeof outcomeSchema>;
const outcomeEnvelope = z.object({ outcome: outcomeSchema.nullable() });

export function getOutcome(callId: string) {
  return requestJson(`${AGENT}/calls/${callId}/outcome/`, outcomeEnvelope);
}

export interface OutcomeInput {
  outcome: Outcome;
  full_name?: string;
  preferred_language?: "" | "ar" | "en";
  interest_summary?: string;
  follow_up_due_at?: string | null;
  note?: string;
}

export function recordOutcome(callId: string, input: OutcomeInput) {
  return requestJson(`${AGENT}/calls/${callId}/outcome/`, outcomeEnvelope, { json: input });
}

export const callbackSchema = z.object({
  id: z.string(),
  number: z.string(),
  status: z.enum(["open", "reserved", "completed", "cancelled"]),
  source: z.string(),
  source_call_id: z.string().nullable(),
  simulated: z.boolean(),
  missed_count: z.number(),
  attempt_count: z.number(),
  reserved: z.boolean(),
  reserved_by_me: z.boolean(),
  reserved_until: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
});
export type Callback = z.infer<typeof callbackSchema>;
export const CALLBACKS_QUERY_KEY = ["calls", "callbacks"] as const;

export const WORK_PAGE_SIZE = 10;
const workPage = {
  count: z.number().optional().default(0),
  page: z.number().optional().default(1),
  page_size: z.number().optional().default(WORK_PAGE_SIZE),
};

export function listCallbacks(page = 1) {
  return requestJson(
    `${AGENT}/callbacks/?page=${page}&page_size=${WORK_PAGE_SIZE}`,
    z.object({ callbacks: z.array(callbackSchema), ...workPage }),
  );
}

export function callbackAction(
  callbackId: string,
  action: "reserve" | "release" | "close",
  resolved?: boolean,
) {
  return requestJson(`${AGENT}/callbacks/${callbackId}/${action}/`, callbackSchema, {
    json: action === "close" ? { resolved: Boolean(resolved) } : {},
  });
}

export const followUpSchema = z.object({
  id: z.string(),
  customer_id: z.string().nullable().optional(),
  kind: z.string(),
  status: z.string(),
  contact_name: z.string(),
  contact_number: z.string(),
  interest_summary: z.string(),
  registration: z.string(),
  simulated: z.boolean(),
  origin_call_id: z.string().nullable(),
  follow_up_due_at: z.string().nullable(),
  follow_up_done_at: z.string().nullable(),
  overdue: z.boolean(),
  created_at: z.string(),
  /** A website quotation request assigned to the employee (D-C), which they may open. */
  quote_key: z.string().nullable().optional().default(null),
});
export type FollowUp = z.infer<typeof followUpSchema>;
export const FOLLOW_UPS_QUERY_KEY = ["calls", "follow-ups"] as const;

export function listFollowUps(customerId?: string, page = 1) {
  const params = new URLSearchParams({ page: String(page), page_size: String(WORK_PAGE_SIZE) });
  if (customerId) params.set("customer", customerId);
  return requestJson(
    `${AGENT}/follow-ups/?${params.toString()}`,
    z.object({ follow_ups: z.array(followUpSchema), ...workPage }),
  );
}

/** The agent's own open follow-ups of one customer (customer profile). */
export const customerFollowUpsKey = (customerId: string) =>
  [...FOLLOW_UPS_QUERY_KEY, "customer", customerId] as const;

export const PROFILE_FOLLOW_UP_KINDS = ["enquiry", "product_interest", "order_request"] as const;
export type ProfileFollowUpKind = (typeof PROFILE_FOLLOW_UP_KINDS)[number];

/**
 * Schedule a follow-up from the customer profile, without a call. The number to call is taken
 * from the customer record by the server; `dueAt` is an instant (UTC ISO string).
 */
export function createFollowUp(input: {
  customer_id: string;
  due_at: string;
  kind: ProfileFollowUpKind;
  interest_summary: string;
}) {
  return requestJson(`${AGENT}/follow-ups/`, followUpSchema, { method: "POST", json: input });
}

export function scheduleFollowUp(id: string, dueAt: string) {
  return requestJson(`${AGENT}/follow-ups/${id}/schedule/`, followUpSchema, {
    json: { due_at: dueAt },
  });
}

export function completeFollowUp(id: string) {
  return requestJson(`${AGENT}/follow-ups/${id}/done/`, followUpSchema, {
    method: "POST",
    json: {},
  });
}

/** Preview dialling: the next record to call, chosen by the server. It never places a call. */
export const previewHistorySchema = z.object({
  id: z.string(),
  direction: z.enum(["inbound", "outbound"]),
  status: callStatusSchema,
  end_reason: z.string(),
  started_at: z.string(),
  simulated: z.boolean(),
  agent: z.string().nullable(),
});
export const previewSchema = z.object({
  kind: z.enum(["callback", "follow_up"]).nullable(),
  callback: callbackSchema.nullable(),
  follow_up: followUpSchema.nullable(),
  history: z.array(previewHistorySchema),
});
export type Preview = z.infer<typeof previewSchema>;

export function previewNext(skip: { callbacks: string[]; follow_ups: string[] }) {
  return requestJson(`${AGENT}/preview/next/`, previewSchema, {
    json: { skip_callbacks: skip.callbacks, skip_follow_ups: skip.follow_ups },
  });
}

export type AgentAction = "answer" | "decline" | "hold" | "resume" | "mute" | "unmute" | "hangup";

export function runCallAction(callId: string, action: AgentAction) {
  return requestJson(`${AGENT}/calls/${callId}/${action}/`, callSchema, {
    method: "POST",
    json: {},
  });
}

/** Test caller behaviour on the agent's own test call (test adapter only). */
export type RemoteEvent = "answered" | "no_answer" | "busy" | "failed" | "hangup" | "abandoned";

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

/** Operations view of a call: its timeline and its recorded outcome. */
export const operationsCallDetailSchema = callDetailSchema.extend({
  outcome: outcomeSchema.nullable(),
});
export type OperationsCallDetail = z.infer<typeof operationsCallDetailSchema>;

export function getAnyCall(callId: string) {
  return requestJson(`${OPS}/calls/${callId}/`, operationsCallDetailSchema);
}

/** A test inbound call: it enters the queue and is routed like any call. */
export function simulateIncomingCall(number: string, requestKey: string) {
  return requestJson(`${OPS}/simulation/incoming-calls/`, callSchema, {
    json: { number, request_key: requestKey },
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
  const presented = call.direction === "inbound" || call.leg !== "customer";
  if (call.status === "ringing") {
    return presented ? ["answer", "decline"] : ["hangup"];
  }
  if (call.status === "in_progress") {
    return [call.on_hold ? "resume" : "hold", call.muted ? "unmute" : "mute", "hangup"];
  }
  return [];
}

/** Simulated remote events that are meaningful for the call's state (UX only). */
export function allowedRemoteEvents(call: Call): RemoteEvent[] {
  if (call.leg === "consult") return [];
  const presented = call.direction === "inbound" || call.leg === "transfer";
  if (call.status === "queued") return ["abandoned"];
  if (call.status === "ringing") {
    return presented ? ["abandoned"] : ["answered", "no_answer", "busy", "failed"];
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
