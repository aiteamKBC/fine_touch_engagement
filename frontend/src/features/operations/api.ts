/**
 * Operations API client: agent performance, telephony diagnostics (MFA-verified Super Admin),
 * call recordings and quality evaluations. Contracts: Engineering/API_CONTRACTS.md §4.
 */
import { z } from "zod";

import { requestJson } from "../../lib/http";
import {
  callbackSchema,
  deviceStatusSchema,
  followUpSchema,
  outcomeSchema,
  presenceStateSchema,
} from "../calls/api";

const OPS = "/api/v1/operations";
const person = z.object({ id: z.string(), full_name: z.string() });

/** Agent performance ---------------------------------------------------------------------- */
export const agentPerformanceSchema = z.object({
  agent: person,
  offered: z.number(),
  missed_offers: z.number(),
  /** Offers ended by the caller hanging up while ringing for the agent. */
  offers_abandoned: z.number().optional().default(0),
  handled: z.number(),
  /** Handled calls not ended yet: not part of the averages. */
  handled_in_progress: z.number().optional().default(0),
  outbound_placed: z.number(),
  outbound_connected: z.number(),
  talk_seconds: z.number(),
  wrap_up_seconds: z.number(),
  outcomes: z.record(z.string(), z.number()),
  leads_saved: z.number(),
  quality_average: z.number().nullable(),
  quality_evaluations: z.number(),
  average_talk_seconds: z.number().nullable(),
  average_handle_seconds: z.number().nullable(),
});
export type AgentPerformance = z.infer<typeof agentPerformanceSchema>;

export const analyticsSchema = z.object({
  date_from: z.string(),
  date_to: z.string(),
  include_test: z.boolean(),
  agents: z.array(agentPerformanceSchema),
  queue: z.object({
    arrived: z.number(),
    answered: z.number(),
    abandoned: z.number(),
    queue_timeout: z.number(),
    capacity_exceeded: z.number(),
    average_wait_seconds: z.number().nullable(),
    longest_wait_seconds: z.number().nullable(),
    service_level_percent: z.number().nullable(),
    service_level_seconds: z.number(),
    /** Transferred callers who hung up before the colleague answered (not in the queue figures). */
    transfers_abandoned: z.number().optional().default(0),
  }),
  callbacks: z.object({ created: z.number(), completed: z.number(), open_now: z.number() }),
});
export type Analytics = z.infer<typeof analyticsSchema>;

export function fetchAnalytics(dateFrom: string, dateTo: string, includeTest: boolean) {
  const params = new URLSearchParams({
    date_from: dateFrom,
    date_to: dateTo,
    include_test: String(includeTest),
  });
  return requestJson(`${OPS}/analytics/?${params.toString()}`, analyticsSchema);
}

/** Telephony diagnostics (states and counts only; never credentials or customer data) ------- */
const count = z.number();
export const diagnosticsSchema = z.object({
  generated_at: z.string(),
  telephony: z.object({
    adapter: z.string(),
    is_test_adapter: z.boolean(),
    state: z.string(),
    detail: z.string(),
    checked_at: z.string().nullable(),
    provider_events: z.object({
      endpoint_enabled: z.boolean(),
      adapter_supports_events: z.boolean(),
      secret_configured: z.boolean(),
      counts: z.record(z.string(), count),
      last_accepted_at: z.string().nullable(),
      last_rejection: z.object({ reason: z.string(), at: z.string() }).nullable(),
    }),
    provider_errors: z.record(z.string(), z.unknown()),
  }),
  events_last_24h: z.object({
    total: count,
    from_provider: count,
    not_applied: count,
    provider_errors: count,
    last_provider_event_at: z.string().nullable(),
  }),
  queue: z.object({
    queued: count,
    ringing: count,
    connected: count,
    oldest_wait_seconds: z.number().nullable(),
    lines_in_use: count,
    open_callbacks: count,
  }),
  agents: z.object({
    by_state: z.record(z.string(), count),
    devices: z.record(z.string(), count),
    rows: z.array(
      z.object({
        id: z.string(),
        full_name: z.string(),
        state: presenceStateSchema,
        device_status: deviceStatusSchema,
        device_checked_at: z.string().nullable(),
        last_heartbeat_at: z.string().nullable(),
      }),
    ),
  }),
  realtime: z.object({
    channel_layer: z.string(),
    websocket_path: z.string(),
    fallback: z.string(),
  }),
  worker: z.object({
    broker_configured: z.boolean(),
    last_worker_run: z.unknown(),
    last_run: z.unknown(),
    interval_seconds: z.number(),
  }),
  infrastructure: z.record(z.string(), z.unknown()),
  customer_directory: z.object({ adapter: z.string() }),
  recordings: z.object({
    capture_policy: z.string(),
    storage: z.string(),
    transcription_engine: z.string(),
    summary_engine: z.string(),
    pending: count,
    failed: count,
  }),
  configuration: z.record(z.string(), z.union([z.number(), z.boolean(), z.string()])),
});
export type Diagnostics = z.infer<typeof diagnosticsSchema>;

export function fetchDiagnostics() {
  return requestJson(`${OPS}/diagnostics/`, diagnosticsSchema);
}

/** Outcome of any call (operations call detail) ------------------------------------------ */
export const callDetailOutcomeSchema = z.object({ outcome: outcomeSchema.nullable() });

/** Recordings ------------------------------------------------------------------------------ */
/** A transcript segment as stored after server-side validation (engines.normalise_segments). */
export const segmentSchema = z.object({
  start: z.number(),
  end: z.number(),
  speaker: z.enum(["agent", "customer", ""]),
  text: z.string(),
});
export type Segment = z.infer<typeof segmentSchema>;

/** Conversation summary and analysis (engines.normalise_summary). */
export const summarySchema = z.object({
  summary: z.string(),
  key_points: z.array(z.string()),
  customer_intent: z.string(),
  sentiment: z.enum(["positive", "neutral", "negative", "mixed", ""]),
  follow_up_actions: z.array(z.string()),
  topics: z.array(z.string()),
});
export type ConversationSummary = z.infer<typeof summarySchema>;

const jobSchema = z.object({
  id: z.string(),
  kind: z.enum(["transcription", "summary"]),
  language: z.string(),
  status: z.string(),
  error_code: z.string(),
  created_at: z.string(),
  finished_at: z.string().nullable(),
  /** Present only for users allowed to play recordings, and only when the job succeeded. */
  result: z.record(z.string(), z.unknown()).nullable().default(null),
});
export type ProcessingJob = z.infer<typeof jobSchema>;

/** The transcript segments of a succeeded transcription job, or null if absent or malformed. */
export function transcriptOf(job: ProcessingJob): Segment[] | null {
  const parsed = z.object({ segments: z.array(segmentSchema) }).safeParse(job.result);
  return parsed.success ? parsed.data.segments : null;
}

export function summaryOf(job: ProcessingJob): ConversationSummary | null {
  const parsed = summarySchema.safeParse(job.result);
  return parsed.success ? parsed.data : null;
}
export const recordingSchema = z.object({
  id: z.string(),
  status: z.enum(["pending", "available", "failed"]),
  simulated: z.boolean(),
  content_type: z.string(),
  size_bytes: z.number().nullable(),
  duration_seconds: z.number().nullable(),
  error_code: z.string(),
  announced_at: z.string(),
  stored_at: z.string().nullable(),
  jobs: z.array(jobSchema),
});
export type Recording = z.infer<typeof recordingSchema>;
const captureSchema = z.object({
  policy: z.string(),
  storage: z.string(),
  transcription: z.boolean(),
  summary: z.boolean(),
});
export const callRecordingsSchema = z.object({
  capture: captureSchema,
  recordings: z.array(recordingSchema),
});
export type CallRecordings = z.infer<typeof callRecordingsSchema>;

export function listCallRecordings(callId: string) {
  return requestJson(`${OPS}/calls/${callId}/recordings/`, callRecordingsSchema);
}

/** Audio URL for the browser's player; the server checks the permission and audits each play. */
export function recordingAudioUrl(recordingId: string) {
  return `${OPS}/recordings/${recordingId}/audio/`;
}

/** File download (attachment); permission-checked and audited separately from playback. */
export function recordingDownloadUrl(recordingId: string) {
  return `${OPS}/recordings/${recordingId}/download/`;
}

const callSummarySchema = z.object({
  id: z.string(),
  direction: z.enum(["inbound", "outbound"]),
  status: z.string(),
  started_at: z.string(),
  agent: z.string().nullable(),
});
/** Page information added to operational lists (2026-12-18). */
export const pageInfo = {
  count: z.number().optional().default(0),
  page: z.number().optional().default(1),
  page_size: z.number().optional().default(25),
};
export const LIST_PAGE_SIZE = 25;

export const recordingListSchema = z.object({
  capture: captureSchema,
  recordings: z.array(recordingSchema.extend({ call: callSummarySchema })),
  ...pageInfo,
});
export type RecordingList = z.infer<typeof recordingListSchema>;

export interface RecordingFilters {
  date_from?: string;
  date_to?: string;
  status?: "" | "pending" | "available" | "failed";
  include_test?: boolean;
  page?: number;
  page_size?: number;
}

export function listRecordings(filters: RecordingFilters) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) if (value) params.set(key, String(value));
  const query = params.toString();
  return requestJson(`${OPS}/recordings/${query ? `?${query}` : ""}`, recordingListSchema);
}

export function requestProcessing(
  recordingId: string,
  kind: "transcription" | "summary",
  language: "ar-EG" | "en" | "auto",
) {
  return requestJson(`${OPS}/recordings/${recordingId}/processing/`, jobSchema, {
    json: { kind, language },
  });
}

/** Quality evaluations --------------------------------------------------------------------- */
export const scorecardSchema = z.object({
  version: z.string(),
  /** False while the owner has not approved this version: evaluations stay drafts. */
  approved: z.boolean(),
  criteria: z.array(z.object({ key: z.string(), max_score: z.number(), weight: z.number() })),
  comment_max_length: z.number(),
});
export type Scorecard = z.infer<typeof scorecardSchema>;

export const evaluationSchema = z.object({
  id: z.string(),
  call_id: z.string(),
  agent_id: z.string(),
  evaluator: person.nullable(),
  scorecard_version: z.string(),
  scores: z.record(z.string(), z.number()),
  score_percent: z.number().nullable(),
  comment: z.string(),
  status: z.enum(["draft", "submitted"]),
  simulated: z.boolean(),
  created_at: z.string(),
  submitted_at: z.string().nullable(),
});
export type Evaluation = z.infer<typeof evaluationSchema>;

export function fetchScorecard() {
  return requestJson("/api/v1/quality/scorecard/", scorecardSchema);
}

export function listEvaluations(callId: string) {
  return requestJson(
    `${OPS}/calls/${callId}/evaluations/`,
    z.object({ evaluations: z.array(evaluationSchema) }),
  );
}

export function saveEvaluation(
  callId: string,
  input: { scores: Record<string, number>; comment: string; submit: boolean },
) {
  return requestJson(`${OPS}/calls/${callId}/evaluations/`, evaluationSchema, {
    method: "PUT",
    json: input,
  });
}

const qaCallSchema = z.object({
  id: z.string(),
  direction: z.enum(["inbound", "outbound"]),
  started_at: z.string(),
  answered_at: z.string().nullable(),
  ended_at: z.string().nullable(),
  simulated: z.boolean(),
  agent: person.nullable(),
});
export type QaCall = z.infer<typeof qaCallSchema>;

export function fetchEvaluationQueue(includeTest: boolean, page = 1) {
  const params = new URLSearchParams({ page: String(page), page_size: String(LIST_PAGE_SIZE) });
  if (includeTest) params.set("include_test", "true");
  return requestJson(
    `${OPS}/quality/queue/?${params.toString()}`,
    z.object({ calls: z.array(qaCallSchema.extend({ my_draft: z.boolean() })), ...pageInfo }),
  );
}

export function fetchEvaluationList(filters: {
  status?: "" | "draft" | "submitted";
  include_test?: boolean;
  page?: number;
}) {
  const params = new URLSearchParams({
    page: String(filters.page ?? 1),
    page_size: String(LIST_PAGE_SIZE),
  });
  if (filters.status) params.set("status", filters.status);
  if (filters.include_test) params.set("include_test", "true");
  return requestJson(
    `${OPS}/quality/evaluations/?${params.toString()}`,
    z.object({
      evaluations: z.array(evaluationSchema.extend({ call: qaCallSchema })),
      ...pageInfo,
    }),
  );
}

export function listOwnEvaluations() {
  return requestJson(
    "/api/v1/agent/evaluations/",
    z.object({ evaluations: z.array(evaluationSchema) }),
  );
}

/** Supervision of follow-ups and callbacks (Super Admin, G-2) ------------------------------ */
export const FOLLOW_UP_STATES = ["all", "overdue", "today", "upcoming"] as const;
export type FollowUpState = (typeof FOLLOW_UP_STATES)[number];

export const teamFollowUpSchema = followUpSchema.extend({ owner: person.nullable() });
export type TeamFollowUp = z.infer<typeof teamFollowUpSchema>;
export const teamFollowUpsSchema = z.object({
  count: z.number(),
  page: z.number(),
  page_size: z.number(),
  results: z.array(teamFollowUpSchema),
  counts: z.object({ overdue: count, today: count, upcoming: count, all: count }),
});
export type TeamFollowUps = z.infer<typeof teamFollowUpsSchema>;

export const teamCallbackSchema = callbackSchema.extend({ reserved_by: person.nullable() });
export type TeamCallback = z.infer<typeof teamCallbackSchema>;
export const teamCallbacksSchema = z.object({
  count: z.number(),
  page: z.number(),
  page_size: z.number(),
  results: z.array(teamCallbackSchema),
  counts: z.object({ open: count, reserved: count }),
});

export const SUPERVISION_QUERY_KEY = ["operations", "supervision"] as const;

function query(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export function listOperationsAgents() {
  return requestJson(`${OPS}/agents/`, z.object({ agents: z.array(person) }));
}

export function listTeamFollowUps(filters: {
  owner?: string;
  state: FollowUpState;
  page: number;
  page_size?: number;
}) {
  return requestJson(`${OPS}/follow-ups/${query(filters)}`, teamFollowUpsSchema);
}

/** Move a follow-up to another employee; `expectedOwnerId` is the owner the screen showed. */
export function reassignFollowUp(
  id: string,
  input: { owner_id: string; expected_owner_id: string; reason: string },
) {
  return requestJson(`${OPS}/follow-ups/${id}/reassign/`, teamFollowUpSchema, {
    method: "POST",
    json: input,
  });
}

/** `dueAt` is an instant (UTC ISO string). */
export function rescheduleTeamFollowUp(id: string, dueAt: string) {
  return requestJson(`${OPS}/follow-ups/${id}/schedule/`, teamFollowUpSchema, {
    method: "POST",
    json: { due_at: dueAt },
  });
}

export function cancelTeamFollowUp(id: string, reason: string) {
  return requestJson(`${OPS}/follow-ups/${id}/cancel/`, teamFollowUpSchema, {
    method: "POST",
    json: { reason },
  });
}

export function listTeamCallbacks(filters: { state: string; page: number; page_size?: number }) {
  return requestJson(`${OPS}/callbacks/${query(filters)}`, teamCallbacksSchema);
}

export function releaseTeamCallback(id: string) {
  return requestJson(`${OPS}/callbacks/${id}/release/`, teamCallbackSchema, {
    method: "POST",
    json: {},
  });
}

export function cancelTeamCallback(id: string, reason: string) {
  return requestJson(`${OPS}/callbacks/${id}/cancel/`, teamCallbackSchema, {
    method: "POST",
    json: { reason },
  });
}
