/**
 * Unified inbox and social channels API client (omnichannel CRM; contract: /api/v1/messaging/).
 * Typed functions and TanStack Query hooks for every endpoint the screens use. Responses are
 * validated with Zod, leniently where the contract leaves a detail open (optional fields have
 * defaults), so a field added by the server never breaks a screen. The backend is authoritative
 * for every permission, reply rule and state change; the screens only show its decisions.
 */
import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { z } from "zod";

import { ApiError, requestJson } from "../../lib/http";

const API = "/api/v1/messaging";

/** Root of every messaging query key (one invalidation refreshes every messaging screen). */
export const MESSAGING_KEY = ["messaging"] as const;

// --- shared pieces ---------------------------------------------------------------------------
const text = z.string().nullable().optional().default(null);
const str = z.string().optional().default("");
const bool = z.boolean().optional().default(false);
const int = z.number().int().optional().default(0);
const nullableNumber = z
  .union([z.string(), z.number()])
  .nullable()
  .optional()
  .transform((value) => {
    if (value === null || value === undefined || value === "") return null;
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
  });

/** A person as the messaging API sends it (`name`; `full_name` accepted too). */
const personSchema = z
  .object({ id: z.string(), name: z.string().optional(), full_name: z.string().optional() })
  .transform((person) => ({ id: person.id, name: person.name ?? person.full_name ?? "" }));
export type MessagingPerson = z.infer<typeof personSchema>;

/** A list sent either as a bare array or as `{results: [...]}` / `{items: [...]}`. */
function listOf<T extends z.ZodType>(item: T) {
  return z
    .union([
      z.array(item),
      z.object({ results: z.array(item) }),
      z.object({ items: z.array(item) }),
    ])
    .transform(
      (value) =>
        (Array.isArray(value)
          ? value
          : "results" in value
            ? value.results
            : (value as { items: unknown[] }).items) as z.infer<T>[],
    );
}

function pageOf<T extends z.ZodType>(item: T) {
  return z.object({
    results: z.array(item),
    count: z.number().int(),
    page: z.number().int().optional().default(1),
    page_size: z.number().int().optional().default(25),
  });
}

export type Query = Record<string, string | number | boolean | null | undefined>;

export function qs(params: Query): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "" || value === false) continue;
    search.set(key, value === true ? "1" : String(value));
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

/** An object answer whose details the screen does not need (the queries are refreshed). */
const ack = z.object({}).passthrough();

// --- vocabulary --------------------------------------------------------------------------------
/** Channels whose platform supports handing a conversation between the CRM and another app
 * (Messenger handover protocol); elsewhere the take-over and return actions are not offered. */
export const THREAD_CONTROL_CHANNELS: readonly string[] = ["messenger", "instagram_dm"];

export const CHANNELS = [
  "messenger",
  "facebook_comment",
  "instagram_dm",
  "instagram_comment",
  "whatsapp",
] as const;
export type MessagingChannel = (typeof CHANNELS)[number];

export const PLATFORM_OF: Record<string, "facebook" | "instagram" | "whatsapp"> = {
  messenger: "facebook",
  facebook_comment: "facebook",
  instagram_dm: "instagram",
  instagram_comment: "instagram",
  whatsapp: "whatsapp",
};

export const COMMENT_CHANNELS: readonly string[] = ["facebook_comment", "instagram_comment"];

export interface TextLimit {
  max: number;
  unit: "chars" | "bytes";
}

/** Text limits of each channel (the server's vocabulary wins when it answers). */
export const DEFAULT_LIMITS: Record<string, TextLimit> = {
  messenger: { max: 2000, unit: "chars" },
  instagram_dm: { max: 1000, unit: "bytes" },
  whatsapp: { max: 4096, unit: "chars" },
  facebook_comment: { max: 8000, unit: "chars" },
  instagram_comment: { max: 2200, unit: "chars" },
};

const limitSchema = z.object({
  max: z.number().int(),
  unit: z.enum(["chars", "bytes"]).catch("chars"),
});

export const vocabularySchema = z.object({
  channels: z
    .array(z.object({ code: z.string(), platform: z.string() }))
    .optional()
    .default([]),
  statuses: z.array(z.string()).optional().default(["open", "pending", "closed"]),
  modes: z.array(z.string()).optional().default([]),
  consent_purposes: z
    .array(z.string())
    .optional()
    .default(["service_messages", "order_updates", "marketing"]),
  link_kinds: z.array(z.string()).optional().default([]),
  lead_states: z.array(z.string()).optional().default([]),
  limits: z.record(z.string(), limitSchema).optional().default({}),
  first_response_target_minutes: z.number().optional().default(15),
  sending_available: bool,
  ai_available: bool,
  can_view_all: bool,
  can_assign: bool,
  can_manage_channels: bool,
  can_view_marketing: bool,
});
export type MessagingVocabulary = z.infer<typeof vocabularySchema>;

export function fetchVocabulary() {
  return requestJson(`${API}/vocabulary/`, vocabularySchema);
}

export function useMessagingVocabulary(enabled = true) {
  return useQuery({
    queryKey: [...MESSAGING_KEY, "vocabulary"],
    queryFn: fetchVocabulary,
    staleTime: 300_000,
    enabled,
  });
}

/** The text limit of a channel, from the vocabulary or the documented defaults. */
export function limitFor(
  channel: string,
  vocabulary: MessagingVocabulary | undefined,
): TextLimit | null {
  return vocabulary?.limits[channel] ?? DEFAULT_LIMITS[channel] ?? null;
}

// --- conversations ---------------------------------------------------------------------------
export const conversationRowSchema = z.object({
  id: z.string(),
  channel: z.string(),
  account: z
    .object({ id: z.string(), display_name: str, platform: str })
    .nullable()
    .optional()
    .default(null),
  contact: z
    .object({ display_name: str, username: str, phone_masked: str })
    .nullable()
    .optional()
    .default(null),
  customer: z.object({ id: z.string(), full_name: str }).nullable().optional().default(null),
  identity_state: z.string().optional().default("unlinked"),
  status: z.string(),
  thread_owner: z.string().optional().default("crm"),
  assigned_to: personSchema.nullable().optional().default(null),
  last_message_at: text,
  last_message_preview: str,
  awaiting_reply: bool,
  waiting_since: text,
  over_target: bool,
  window_ends_at: text,
  version: z.number().int().optional().default(0),
});
export type ConversationRow = z.infer<typeof conversationRowSchema>;

export const POLICY_REASONS = [
  "sending_unavailable",
  "thread_owned_by_other_app",
  "conversation_closed",
  "window_expired",
  "human_agent_tag_not_approved",
  "template_required",
  "consent_required",
  "private_reply_used",
  "private_reply_expired",
  "text_too_long",
  "no_inbound_yet",
] as const;

export const policySchema = z.object({
  can_reply: bool,
  modes: z.array(z.string()).optional().default([]),
  window_ends_at: text,
  reason: text,
  max_length: z.number().int().nullable().optional().default(null),
  length_unit: z.enum(["chars", "bytes"]).nullable().optional().default(null).catch(null),
  private_reply_available: bool,
  private_reply_deadline: text,
  needs_template: bool,
});
export type ReplyPolicy = z.infer<typeof policySchema>;

export const templateOptionSchema = z.object({
  id: z.string(),
  name: z.string(),
  language: str,
  category: str,
  parameter_count: int,
  body_preview: str,
});
export type TemplateOption = z.infer<typeof templateOptionSchema>;

export const conversationDetailSchema = conversationRowSchema.extend({
  post_permalink: text,
  cycle: int,
  cycle_opened_at: text,
  first_response_at: text,
  referral: z
    .object({
      source: str,
      campaign_id: text,
      ad_id: text,
      headline: text,
    })
    .nullable()
    .optional()
    .default(null),
  policy: policySchema.optional().default({
    can_reply: false,
    modes: [],
    window_ends_at: null,
    reason: "sending_unavailable",
    max_length: null,
    length_unit: null,
    private_reply_available: false,
    private_reply_deadline: null,
    needs_template: false,
  }),
  links: z
    .array(
      z.object({
        kind: z.string(),
        object_id: z.string(),
        label: str,
        created_at: text,
      }),
    )
    .optional()
    .default([]),
  consent: z
    .array(z.object({ purpose: z.string(), state: z.string(), recorded_at: text }))
    .optional()
    .default([]),
  candidates: z
    .array(z.object({ customer_id: z.string(), full_name: str, reason: str }))
    .optional()
    .default([]),
  templates: z.array(templateOptionSchema).optional().default([]),
});
export type ConversationDetail = z.infer<typeof conversationDetailSchema>;

export const INBOX_VIEWS = ["mine", "unassigned", "all", "closed"] as const;
export type InboxView = (typeof INBOX_VIEWS)[number];

export interface ConversationFilters {
  view: InboxView;
  status?: string;
  channel?: string;
  account?: string;
  q?: string;
  awaiting?: boolean;
  page?: number;
  page_size?: number;
}

export function fetchConversations(filters: ConversationFilters) {
  return requestJson(`${API}/conversations/${qs({ ...filters })}`, pageOf(conversationRowSchema));
}

export function useConversations(filters: ConversationFilters, enabled = true) {
  return useQuery({
    queryKey: [...MESSAGING_KEY, "conversations", filters],
    queryFn: () => fetchConversations(filters),
    placeholderData: keepPreviousData,
    refetchInterval: 30_000,
    enabled,
  });
}

export function fetchConversation(id: string) {
  return requestJson(`${API}/conversations/${id}/`, conversationDetailSchema);
}

/** A conversation that is no longer visible (transferred away, or another employee's) answers
 * 403/404: show that at once instead of retrying for seconds (validation 2026-12-29). */
export function retryUnlessGone(failures: number, error: unknown) {
  if (error instanceof ApiError && (error.status === 403 || error.status === 404)) return false;
  return failures < 2;
}

export function useConversation(id: string | null) {
  return useQuery({
    queryKey: [...MESSAGING_KEY, "conversation", id],
    queryFn: () => fetchConversation(id ?? ""),
    enabled: Boolean(id),
    refetchInterval: 30_000,
    retry: retryUnlessGone,
  });
}

// --- timeline ----------------------------------------------------------------------------------
export const timelineItemSchema = z.object({
  type: z.enum(["message", "note", "event"]).catch("event"),
  id: z.string(),
  at: z.string(),
  // message
  direction: str,
  kind: str,
  body: str,
  sender: personSchema.nullable().optional().default(null),
  automation: bool,
  mode: str,
  delivery_status: str,
  error_code: str,
  media_state: str,
  media_mime: str,
  media_caption: str,
  reply_to_id: text,
  private_reply: bool,
  observed_in_standby: bool,
  // note
  author: z
    .union([personSchema, z.string()])
    .nullable()
    .optional()
    .default(null)
    .transform((value) => (typeof value === "string" ? { id: "", name: value } : value)),
  // event
  actor: z
    .union([personSchema, z.string()])
    .nullable()
    .optional()
    .default(null)
    .transform((value) => (typeof value === "string" ? { id: "", name: value } : value)),
  from_value: str,
  to_value: str,
  from_name: str,
  to_name: str,
  reason: str,
  seconds: z.number().nullable().optional().default(null),
  // message and note: content removed at the person's request or under the retention policy
  redacted: bool,
});
export type TimelineItem = z.infer<typeof timelineItemSchema>;

const timelinePageSchema = z.object({
  items: z.array(timelineItemSchema),
  has_more: bool,
});
export type TimelinePage = z.infer<typeof timelinePageSchema>;

export function fetchTimeline(id: string, before?: string | null, limit = 50) {
  return requestJson(
    `${API}/conversations/${id}/timeline/${qs({ before: before ?? undefined, limit })}`,
    timelinePageSchema,
  );
}

function byTime(a: TimelineItem, b: TimelineItem) {
  return a.at < b.at ? -1 : a.at > b.at ? 1 : 0;
}

/** The conversation's timeline, oldest first; earlier pages load on request. */
export function useTimeline(id: string | null) {
  const query = useInfiniteQuery({
    queryKey: [...MESSAGING_KEY, "timeline", id],
    queryFn: ({ pageParam }) => fetchTimeline(id ?? "", pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => {
      if (!last.has_more || last.items.length === 0) return undefined;
      return [...last.items].sort(byTime)[0]?.at ?? undefined;
    },
    enabled: Boolean(id),
    refetchInterval: 30_000,
    retry: retryUnlessGone,
  });
  const seen = new Set<string>();
  const items = (query.data?.pages ?? [])
    .flatMap((page) => page.items)
    .filter((item) => {
      const key = `${item.type}:${item.id}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    })
    .sort(byTime);
  return { ...query, items };
}

// --- conversation actions ----------------------------------------------------------------------
export interface SendMessageInput {
  request_key: string;
  mode: string;
  body?: string;
  template_id?: string;
  template_params?: string[];
  reply_to_id?: string | null;
}

export function sendMessage(conversationId: string, input: SendMessageInput) {
  return requestJson(`${API}/conversations/${conversationId}/messages/`, ack, {
    method: "POST",
    json: input,
  });
}

export function retryMessage(messageId: string) {
  return requestJson(`${API}/messages/${messageId}/retry/`, ack, { method: "POST", json: {} });
}

export function addNote(conversationId: string, body: string) {
  return requestJson(`${API}/conversations/${conversationId}/notes/`, ack, {
    method: "POST",
    json: { body },
  });
}

export function assignConversation(
  id: string,
  input: { user_id: string | null; reason?: string; version: number },
) {
  return requestJson(`${API}/conversations/${id}/assign/`, ack, { method: "POST", json: input });
}

export function transferConversation(
  id: string,
  input: { user_id: string; reason: string; version: number },
) {
  return requestJson(`${API}/conversations/${id}/transfer/`, ack, {
    method: "POST",
    json: input,
  });
}

export function changeStatus(id: string, input: { status: string; version: number }) {
  return requestJson(`${API}/conversations/${id}/status/`, ack, { method: "POST", json: input });
}

export function linkCustomer(
  id: string,
  input: { customer_id: string; reason?: string; version: number },
) {
  return requestJson(`${API}/conversations/${id}/link-customer/`, ack, {
    method: "POST",
    json: input,
  });
}

export interface CreateCustomerInput {
  request_key: string;
  full_name: string;
  phone?: string;
  email?: string;
}

export type CreateCustomerResult =
  | { kind: "created"; customer_id: string }
  | { kind: "phone_has_owner"; existing_customer_id: string | null };

const createCustomerAnswer = z.union([
  z.object({ customer_id: z.string() }),
  z
    .object({
      error: z
        .object({
          code: z.string(),
          message: z.string().optional().default(""),
          fields: z.record(z.string(), z.array(z.string())).optional().default({}),
          existing_customer_id: z.string().nullable().optional(),
          details: z
            .object({ existing_customer_id: z.string().nullable().optional() })
            .passthrough()
            .optional(),
        })
        .passthrough(),
      existing_customer_id: z.string().nullable().optional(),
    })
    .passthrough(),
]);

/**
 * Register the contact as a customer. A phone number that already belongs to a customer is not
 * an error for the screen: the answer names that customer so the employee can link instead
 * (never a duplicate, never an automatic merge).
 */
export async function createCustomerFromConversation(
  id: string,
  input: CreateCustomerInput,
): Promise<CreateCustomerResult> {
  const answer = await requestJson(
    `${API}/conversations/${id}/create-customer/`,
    createCustomerAnswer,
    { method: "POST", json: input, acceptStatuses: [409] },
  );
  if (!("error" in answer)) return { kind: "created", customer_id: answer.customer_id };
  const error = answer.error;
  if (error.code === "phone_has_owner") {
    return {
      kind: "phone_has_owner",
      existing_customer_id:
        error.existing_customer_id ??
        error.details?.existing_customer_id ??
        answer.existing_customer_id ??
        null,
    };
  }
  throw new ApiError(409, error.message, error.code, error.fields);
}

export function logLead(
  id: string,
  input: {
    request_key: string;
    kind: string;
    interest_summary: string;
    follow_up_due_at?: string | null;
  },
) {
  return requestJson(
    `${API}/conversations/${id}/lead/`,
    z.object({ opportunity_id: z.string() }).passthrough(),
    { method: "POST", json: input },
  );
}

export function createCaseFromConversation(
  id: string,
  input: {
    request_key: string;
    category: string;
    priority: string;
    subject: string;
    description: string;
    order_id?: string | null;
  },
) {
  return requestJson(
    `${API}/conversations/${id}/case/`,
    z.object({ case_id: z.string() }).passthrough(),
    { method: "POST", json: input },
  );
}

export function recordConsent(
  id: string,
  input: { purpose: string; state: string; evidence: string },
) {
  return requestJson(`${API}/conversations/${id}/consent/`, ack, { method: "POST", json: input });
}

export function takeOver(id: string) {
  return requestJson(`${API}/conversations/${id}/take-over/`, ack, { method: "POST", json: {} });
}

export function release(id: string) {
  return requestJson(`${API}/conversations/${id}/release/`, ack, { method: "POST", json: {} });
}

export const suggestionSchema = z.object({
  id: z.string(),
  kind: z.string(),
  content: z.unknown(),
  created_at: text,
});
export type Suggestion = z.infer<typeof suggestionSchema>;

export function requestAssist(id: string, kind: "summary" | "classification" | "suggested_reply") {
  return requestJson(`${API}/conversations/${id}/assist/`, suggestionSchema, {
    method: "POST",
    json: { kind },
  });
}

/** Readable text of a suggestion's content (plain text, `text`, `reply`, `summary` or per language). */
export function suggestionText(content: unknown, language: string): string {
  if (typeof content === "string") return content;
  if (!content || typeof content !== "object") return "";
  const record = content as Record<string, unknown>;
  for (const key of [`text_${language}`, language, "text", "reply", "summary", "body"]) {
    const value = record[key];
    if (typeof value === "string" && value.trim()) return value;
  }
  return "";
}

/** Refresh every messaging screen after a change (lists, the open conversation, counts). */
export function useMessagingInvalidate() {
  const queryClient = useQueryClient();
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: MESSAGING_KEY }),
      queryClient.invalidateQueries({ queryKey: ["work"] }),
    ]);
}

/** A conversation action that refreshes the messaging screens once it settles. */
export function useConversationAction<I, R>(action: (input: I) => Promise<R>) {
  const invalidate = useMessagingInvalidate();
  return useMutation({ mutationFn: action, onSettled: invalidate });
}

// --- customer 360 and personal figures ---------------------------------------------------------
export const customerConversationSchema = z.object({
  id: z.string(),
  channel: z.string(),
  status: z.string(),
  last_message_at: text,
  last_message_preview: str,
  assigned_to: personSchema.nullable().optional().default(null),
});
export type CustomerConversation = z.infer<typeof customerConversationSchema>;

const customerConversationsSchema = z
  .union([
    z.array(customerConversationSchema),
    z.object({
      results: z.array(customerConversationSchema),
      count_hidden: int,
    }),
  ])
  .transform((value) =>
    Array.isArray(value)
      ? { results: value, count_hidden: 0 }
      : { results: value.results, count_hidden: value.count_hidden },
  );

export function fetchCustomerConversations(customerId: string) {
  return requestJson(`${API}/customers/${customerId}/conversations/`, customerConversationsSchema);
}

export function useCustomerConversations(customerId: string, enabled = true) {
  return useQuery({
    queryKey: [...MESSAGING_KEY, "customer", customerId],
    queryFn: () => fetchCustomerConversations(customerId),
    enabled,
  });
}

// The server names follow API_CONTRACTS §12 (first_response_avg_seconds, awaiting_reply_now,
// unassigned_now); they are mapped to the names the screens use (validation 2026-12-29: the
// screens read other names and always showed "—" or 0).
export const employeeStatsSchema = z
  .object({
    employee: personSchema.nullable().optional().default(null),
    assigned: int,
    replied_conversations: int,
    messages_sent: int,
    first_response_avg_seconds: nullableNumber,
    within_target_pct: nullableNumber,
    closed: int,
    leads: int,
    orders_linked: int,
  })
  .transform(({ first_response_avg_seconds, ...row }) => ({
    ...row,
    avg_first_response_seconds: first_response_avg_seconds,
  }));
export type EmployeeStats = z.infer<typeof employeeStatsSchema>;

export function fetchMyStats(params: { from?: string; to?: string }) {
  return requestJson(`${API}/my-stats/${qs(params)}`, employeeStatsSchema);
}

export function useMyStats(params: { from?: string; to?: string }, enabled = true) {
  return useQuery({
    queryKey: [...MESSAGING_KEY, "my-stats", params],
    queryFn: () => fetchMyStats(params),
    enabled,
    retry: false,
  });
}

// --- administration (channel accounts, health, events, templates) -----------------------------
export const channelAccountSchema = z.object({
  id: z.string(),
  platform: z.string(),
  external_id: str,
  business_account_id: str,
  display_name: str,
  status: z.string().optional().default("disabled"),
  receive_enabled: bool,
  sending_enabled: bool,
  effective_sending: z.boolean().optional(),
  credential_ref: str,
  token_configured: bool,
  last_event_at: text,
  last_error_at: text,
  last_error_code: str,
  health_state: z.string().optional().default("unknown"),
  version: int,
});
export type ChannelAccount = z.infer<typeof channelAccountSchema>;

export function fetchChannelAccounts() {
  return requestJson(`${API}/channel-accounts/`, listOf(channelAccountSchema));
}

export function useChannelAccounts(enabled = true) {
  return useQuery({
    queryKey: [...MESSAGING_KEY, "accounts"],
    queryFn: fetchChannelAccounts,
    enabled,
  });
}

export interface ChannelAccountCreate {
  platform: string;
  external_id: string;
  business_account_id?: string;
  display_name: string;
  credential_ref?: string;
}

export function createChannelAccount(input: ChannelAccountCreate) {
  return requestJson(`${API}/channel-accounts/`, channelAccountSchema, {
    method: "POST",
    json: input,
  });
}

export interface ChannelAccountUpdate {
  display_name?: string;
  status?: string;
  receive_enabled?: boolean;
  sending_enabled?: boolean;
  credential_ref?: string;
  version: number;
}

export function updateChannelAccount(id: string, input: ChannelAccountUpdate) {
  return requestJson(`${API}/channel-accounts/${id}/`, channelAccountSchema, {
    method: "PATCH",
    json: input,
  });
}

const healthAccountSchema = z
  .object({
    id: z.string(),
    display_name: str,
    platform: str,
    status: str,
    receive_enabled: bool,
    sending_enabled: bool,
    token_configured: bool,
    last_event_at: text,
    health_state: z.string().optional().default("unknown"),
    outbound_failed_24h: int,
    // The server names it lead_submissions_waiting; leads_waiting is accepted too.
    leads_waiting: z.number().int().optional(),
    lead_submissions_waiting: int,
  })
  .transform(({ lead_submissions_waiting, ...account }) => ({
    ...account,
    leads_waiting: account.leads_waiting ?? lead_submissions_waiting,
  }));
export type HealthAccount = z.infer<typeof healthAccountSchema>;

const retentionDays = z.number().int().nullable().optional().default(null);

const healthGlobalSchema = z
  .object({
    provider: z.string().optional().default("disabled"),
    webhooks_enabled: bool,
    secrets_configured: z.boolean().optional(),
    app_secret_configured: bool,
    verify_token_configured: bool,
    live_sending: bool,
    ai_engine: z.string().optional().default("disabled"),
    automation_configured: z.boolean().optional(),
    automation_inbound_configured: bool,
    automation_outbox_configured: bool,
    // Added 2026-12-29: owner activation, the erasure switch and retention periods (0 = undecided).
    activation_approved: bool,
    erasure_enabled: bool,
    message_retention_days: retentionDays,
    raw_payload_retention_days: retentionDays,
  })
  .transform((value) => ({
    ...value,
    // Both platform keys are needed before messages can be received.
    secrets_configured:
      value.secrets_configured ?? (value.app_secret_configured && value.verify_token_configured),
    automation_configured:
      value.automation_configured ??
      (value.automation_inbound_configured || value.automation_outbox_configured),
  }));

// Webhook events carry no account column, so the server reports them for the service as a whole
// (validation 2026-12-29: the per-account event columns always showed 0).
const healthEventsSchema = z.object({
  events_24h: int,
  failed: int,
  pending_retries: int,
  ignored_24h: int,
});

export const healthSchema = z.object({
  events: healthEventsSchema
    .optional()
    .default({ events_24h: 0, failed: 0, pending_retries: 0, ignored_24h: 0 }),
  global: healthGlobalSchema.optional().default({
    provider: "disabled",
    webhooks_enabled: false,
    secrets_configured: false,
    app_secret_configured: false,
    verify_token_configured: false,
    live_sending: false,
    ai_engine: "disabled",
    automation_configured: false,
    automation_inbound_configured: false,
    automation_outbox_configured: false,
    activation_approved: false,
    erasure_enabled: false,
    message_retention_days: null,
    raw_payload_retention_days: null,
  }),
  accounts: z.array(healthAccountSchema).optional().default([]),
});
export type MessagingHealth = z.infer<typeof healthSchema>;

export function fetchHealth() {
  return requestJson(`${API}/health/`, healthSchema);
}

export const webhookEventSchema = z.object({
  id: z.string(),
  source: str,
  object_type: str,
  received_at: text,
  status: z.string(),
  attempts: int,
  last_error: str,
  next_attempt_at: text,
  processed_at: text,
  item_count: int,
});
export type WebhookEvent = z.infer<typeof webhookEventSchema>;

export function fetchWebhookEvents(params: { status?: string; page?: number }) {
  return requestJson(
    `${API}/webhook-events/${qs(params)}`,
    z
      .union([
        pageOf(webhookEventSchema),
        z.array(webhookEventSchema).transform((results) => ({
          results,
          count: results.length,
          page: 1,
          page_size: results.length,
        })),
      ])
      .transform((value) => value),
  );
}

export function reprocessEvent(id: string) {
  return requestJson(`${API}/webhook-events/${id}/reprocess/`, ack, { method: "POST", json: {} });
}

export const messageTemplateSchema = z.object({
  id: z.string(),
  channel_account: z
    .union([z.string(), z.object({ id: z.string(), display_name: str }).passthrough()])
    .nullable()
    .optional()
    .default(null)
    .transform((value) =>
      value === null ? null : typeof value === "string" ? { id: value, display_name: "" } : value,
    ),
  name: z.string(),
  language: str,
  category: str,
  status: str,
  body_preview: str,
  parameter_count: int,
  version: int,
  updated_at: text,
});
export type MessageTemplate = z.infer<typeof messageTemplateSchema>;

export function fetchTemplates() {
  return requestJson(`${API}/templates/`, listOf(messageTemplateSchema));
}

export interface TemplateInput {
  channel_account_id?: string;
  name?: string;
  language?: string;
  category?: string;
  status?: string;
  body_preview?: string;
  parameter_count?: number;
  version?: number;
}

export function createTemplate(input: TemplateInput) {
  return requestJson(`${API}/templates/`, messageTemplateSchema, { method: "POST", json: input });
}

export function updateTemplate(id: string, input: TemplateInput) {
  return requestJson(`${API}/templates/${id}/`, messageTemplateSchema, {
    method: "PATCH",
    json: input,
  });
}

// --- lead ads and marketing --------------------------------------------------------------------
export const leadSubmissionSchema = z.object({
  id: z.string(),
  status: z.string(),
  created_time: text,
  created_at: text,
  full_name: str,
  phone_masked: str,
  form_id: str,
  ad_id: str,
  campaign_id: str,
  campaign_name: str,
  account: z
    .object({ id: z.string(), display_name: str })
    .passthrough()
    .nullable()
    .optional()
    .default(null),
  customer: z.object({ id: z.string(), full_name: str }).nullable().optional().default(null),
  opportunity_id: text,
  error_code: str,
  attempts: int,
});
export type LeadSubmission = z.infer<typeof leadSubmissionSchema>;

export function fetchLeadAds(params: { status?: string; page?: number }) {
  return requestJson(`${API}/lead-ads/${qs(params)}`, pageOf(leadSubmissionSchema));
}

export function assignLead(id: string, userId: string) {
  return requestJson(
    `${API}/lead-ads/${id}/assign/`,
    z.object({ opportunity_id: z.string() }).passthrough(),
    { method: "POST", json: { user_id: userId } },
  );
}

export function retryLead(id: string) {
  return requestJson(`${API}/lead-ads/${id}/retry/`, ack, { method: "POST", json: {} });
}

export const campaignRowSchema = z.object({
  campaign_id: str,
  campaign_name: str,
  spend: nullableNumber,
  currency: str,
  leads: int,
  conversations: int,
  opportunities: int,
  won: int,
  quotations: int,
  orders: int,
  revenue: nullableNumber,
  cost_per_lead: nullableNumber,
  return_on_spend: nullableNumber,
});
export type CampaignRow = z.infer<typeof campaignRowSchema>;

export const marketingSchema = z.object({
  campaigns: z.array(campaignRowSchema),
  totals: campaignRowSchema.partial().nullable().optional().default(null),
  revenue_basis: str,
});
export type MarketingReport = z.infer<typeof marketingSchema>;

export function fetchMarketing(params: { from?: string; to?: string }) {
  return requestJson(`${API}/analytics/marketing/${qs(params)}`, marketingSchema);
}

// --- analytics -------------------------------------------------------------------------------
const channelStatsShape = {
  channel: z.string(),
  inbound: int,
  outbound: int,
  opened: int,
  closed: int,
  first_response_avg_seconds: nullableNumber,
  first_response_median_seconds: nullableNumber,
  within_target_pct: nullableNumber,
  awaiting_reply_now: int,
  unassigned_now: int,
};
type ChannelStatsWire = z.infer<z.ZodObject<typeof channelStatsShape>>;
const toChannelStats = ({
  first_response_avg_seconds,
  first_response_median_seconds,
  awaiting_reply_now,
  unassigned_now,
  ...row
}: ChannelStatsWire) => ({
  ...row,
  avg_first_response_seconds: first_response_avg_seconds,
  median_first_response_seconds: first_response_median_seconds,
  awaiting_reply: awaiting_reply_now,
  unassigned: unassigned_now,
});
export const channelStatsSchema = z.object(channelStatsShape).transform(toChannelStats);
export type ChannelStats = z.infer<typeof channelStatsSchema>;

export const overviewSchema = z
  .object({
    channels: z.array(channelStatsSchema).optional().default([]),
    totals: z
      .object({ ...channelStatsShape, channel: z.string().optional().default("") })
      .transform(toChannelStats)
      .nullable()
      .optional()
      .default(null),
    first_response_target_minutes: z.number().optional(),
  })
  .transform((value) => ({
    ...value,
    awaiting_reply_now: value.totals?.awaiting_reply,
    unassigned_now: value.totals?.unassigned,
  }));
export type MessagingOverview = z.infer<typeof overviewSchema>;

export function fetchOverview(params: { from?: string; to?: string; channel?: string }) {
  return requestJson(`${API}/analytics/overview/${qs(params)}`, overviewSchema);
}

export function fetchEmployeeStats(params: { from?: string; to?: string }) {
  return requestJson(
    `${API}/analytics/employees/${qs(params)}`,
    z
      .union([
        z.array(employeeStatsSchema),
        z.object({ employees: z.array(employeeStatsSchema) }),
        z.object({ results: z.array(employeeStatsSchema) }),
      ])
      .transform((value) =>
        Array.isArray(value) ? value : "employees" in value ? value.employees : value.results,
      ),
  );
}

// --- staff who can receive conversations ---------------------------------------------------------
const staffPerson = z.object({
  id: z.union([z.string(), z.number()]).transform(String),
  name: z.string(),
});
const staffList = z.union([
  z.array(staffPerson),
  z.object({ results: z.array(staffPerson) }).transform((v) => v.results),
]);

/** Active employees who can be given conversations (assignment, transfer, advertising leads). */
export async function fetchMessagingStaff(): Promise<{ id: string; name: string }[]> {
  return requestJson(`${API}/staff/`, staffList);
}

// --- privacy: data-deletion requests and erasure (contract §12.5) ------------------------------
export const DELETION_STATES = ["received", "in_review", "completed"] as const;
export type DeletionState = (typeof DELETION_STATES)[number];

export const deletionRequestSchema = z.object({
  id: z.string(),
  confirmation_code: str,
  status: z.string(),
  received_at: text,
  note: str,
  completed_at: text,
  contacts_erased: int,
  handled_by: personSchema.nullable().optional().default(null),
});
export type DeletionRequest = z.infer<typeof deletionRequestSchema>;

const deletionRequestPageSchema = z.object({
  results: z.array(deletionRequestSchema),
  count: int,
  erasure_enabled: bool,
});
export type DeletionRequestPage = z.infer<typeof deletionRequestPageSchema>;

export interface DeletionRequestFilters {
  status?: string;
  page?: number;
  page_size?: number;
}

export function fetchDeletionRequests(filters: DeletionRequestFilters = {}) {
  return requestJson(
    `${API}/privacy/deletion-requests/${qs({ ...filters })}`,
    deletionRequestPageSchema,
  );
}

/** Data-deletion requests (for channel managers who also see every conversation). */
export function useDeletionRequests(filters: DeletionRequestFilters, enabled = true) {
  return useQuery({
    queryKey: [...MESSAGING_KEY, "deletion-requests", filters],
    queryFn: () => fetchDeletionRequests(filters),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function setDeletionRequestStatus(
  id: string,
  input: { status: "in_review" | "completed"; note?: string },
) {
  return requestJson(`${API}/privacy/deletion-requests/${id}/status/`, deletionRequestSchema, {
    method: "POST",
    json: input,
  });
}

export const erasureResultSchema = z.object({
  erased: bool,
  counts: z
    .object({
      conversations: int,
      messages: int,
      notes: int,
      suggestions: int,
      webhook_payloads: int,
      automation_payloads: int,
    })
    .partial()
    .optional()
    .default({}),
});
export type ErasureResult = z.infer<typeof erasureResultSchema>;

/**
 * Remove the message content of the person behind a conversation from all of their
 * conversations (dates and records are kept). The server refuses while erasure is not enabled.
 */
export function eraseContact(
  conversationId: string,
  input: { reason: string; deletion_request_id?: string | null },
) {
  return requestJson(`${API}/conversations/${conversationId}/erase-contact/`, erasureResultSchema, {
    method: "POST",
    json: input,
  });
}

/** Public status of a data-deletion request, by its confirmation code (no sign-in). */
export const publicDeletionStatusSchema = z.object({
  confirmation_code: str,
  status: z.string(),
  received_at: text,
  completed_at: text,
});
export type PublicDeletionStatus = z.infer<typeof publicDeletionStatusSchema>;

export function fetchPublicDeletionStatus(code: string) {
  return requestJson(
    `${API}/data-deletion/${encodeURIComponent(code)}/`,
    publicDeletionStatusSchema,
  );
}

// --- business status of each platform (Digital Channels) ---------------------------------------
export const PLATFORMS = ["whatsapp", "facebook", "instagram"] as const;
export type Platform = (typeof PLATFORMS)[number];

const channelStatusSchema = z.object({
  platforms: z.array(
    z.object({
      platform: z.string(),
      channels: z.array(z.string()),
      state: z.string(),
      accounts: z.number().int().optional().default(0),
      sending_available: z.boolean().optional().default(false),
      conversations: z
        .object({
          total: z.number().int().optional().default(0),
          open: z.number().int().optional().default(0),
          awaiting_reply: z.number().int().optional().default(0),
          last_message_at: z.string().nullable().optional().default(null),
        })
        .nullable()
        .optional()
        .default(null),
    }),
  ),
  provider_connected: z.boolean().optional().default(false),
});
export type ChannelStatus = z.infer<typeof channelStatusSchema>["platforms"][number];

export function useChannelStatus(enabled = true) {
  return useQuery({
    queryKey: [...MESSAGING_KEY, "channel-status"],
    queryFn: () => requestJson(`${API}/channels/status/`, channelStatusSchema),
    enabled,
  });
}
