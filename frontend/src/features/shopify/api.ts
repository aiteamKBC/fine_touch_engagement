/**
 * Shopify stores API client (contract: /api/v1/shopify/). Typed functions and TanStack Query
 * hooks for the store administration, the abandoned checkouts, the store report and the
 * abandoned checkouts of a customer profile. Responses are validated with Zod, leniently where a
 * detail may be added later (optional fields have defaults). The backend is authoritative for
 * every permission, activation rule and state change; the screens only show its decisions.
 */
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { z } from "zod";

import { requestJson } from "../../lib/http";

const API = "/api/v1/shopify";

/** Root of every Shopify query key (one invalidation refreshes every Shopify screen). */
export const SHOPIFY_KEY = ["shopify"] as const;

/** Permission codenames (the backend enforces each one). */
export const SHOPIFY_PERM = {
  manageStores: "shopify.manage_stores",
  viewReports: "shopify.view_reports",
  /** Needed with `manageStores` to turn an abandoned checkout into a follow-up. */
  superviseWork: "orders.supervise_work",
} as const;

// --- shared pieces ---------------------------------------------------------------------------
const text = z.string().nullable().optional().default(null);
const str = z
  .string()
  .nullable()
  .optional()
  .transform((value) => value ?? "");
const bool = z.boolean().optional().default(false);
const int = z.number().int().optional().default(0);
/** Amounts arrive as numbers or decimal strings. */
const amount = z
  .union([z.string(), z.number()])
  .nullable()
  .optional()
  .transform((value) => {
    if (value === null || value === undefined || value === "") return null;
    const number = Number(value);
    return Number.isFinite(number) ? number : null;
  });
const figure = amount.transform((value) => value ?? 0);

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
    search.set(key, String(value));
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

// --- vocabulary (mirrors apps/shopify/vocabulary.py) ------------------------------------------
export const STORE_REF_PATTERN = /^[a-z][a-z0-9_]{1,19}$/;
export const SHOP_DOMAIN_PATTERN = /^[a-z0-9][a-z0-9-]{0,98}\.myshopify\.com$/;
export const CREDENTIAL_REF_PATTERN = /^[A-Z][A-Z0-9_]{0,39}$/;
export const CURRENCY_PATTERN = /^[A-Z]{3}$/;

/** `closed`: a former store kept as history only (never switched on again). */
export const STORE_STATES = ["disabled", "active", "paused", "uninstalled", "closed"] as const;
export const EVENT_STATES = ["received", "processed", "ignored", "failed"] as const;
export const PRIVACY_STATES = ["open", "completed"] as const;
export const IDENTITY_CHANGE_STATES = ["open", "reviewed"] as const;
/** Run statuses while a synchronisation is waiting for, or running in, the background service. */
export const ACTIVE_RUN_STATES = ["queued", "running"] as const;
export const CHECKOUT_STATES = ["abandoned", "recovered"] as const;
export type RunKind = "initial_import" | "reconcile";
export type StoreStatus = "disabled" | "active" | "paused";
export type IdentityChangeOutcome = "crm_updated" | "no_change";

// --- stores ------------------------------------------------------------------------------------
export const storeSchema = z.object({
  id: z.string(),
  ref: z.string(),
  shop_domain: str,
  name_ar: str,
  name_en: str,
  currency: str,
  status: z.string(),
  credential_ref: str,
  credentials_configured: bool,
  webhooks_enabled: bool,
  sync_enabled: bool,
  health: z.string().optional().default("unknown"),
  health_reasons: z.array(z.string()).optional().default([]),
  last_event_at: text,
  last_import_at: text,
  last_reconcile_at: text,
  last_error: str,
  last_error_at: text,
  uninstalled_at: text,
  failed_events: int,
  open_privacy_requests: int,
  open_identity_changes: int,
  created_at: text,
});
export type Store = z.infer<typeof storeSchema>;

export const runSchema = z.object({
  id: z.string(),
  kind: z.string(),
  status: z.string(),
  started_at: text,
  finished_at: text,
  counts: z.record(z.string(), z.unknown()).nullable().optional().default(null),
  error_code: str,
  /** What the background run is reading now ("" before it starts and after it ends). */
  current_resource: str,
  progressed_at: text,
  /** Records processed so far. */
  records: int,
});
export type SyncRun = z.infer<typeof runSchema>;

/** The run waiting for, or running in, the background service, if any (runs come latest first). */
export function activeRun(runs: SyncRun[]): SyncRun | null {
  return runs.find((run) => (ACTIVE_RUN_STATES as readonly string[]).includes(run.status)) ?? null;
}

export const overviewSchema = z.object({
  integration: z
    .object({
      approved: bool,
      provider: str,
      provider_live: bool,
      webhooks_switch: bool,
      sync_switch: bool,
      api_version: str,
    })
    .optional()
    .default({
      approved: false,
      provider: "",
      provider_live: false,
      webhooks_switch: false,
      sync_switch: false,
      api_version: "",
    }),
  stores: z.array(storeSchema),
});
export type Overview = z.infer<typeof overviewSchema>;

export const storeDetailSchema = storeSchema.extend({
  runs: z.array(runSchema).optional().default([]),
});
export type StoreDetail = z.infer<typeof storeDetailSchema>;

export function fetchOverview() {
  return requestJson(`${API}/overview/`, overviewSchema);
}

export function useShopifyOverview(enabled = true) {
  return useQuery({
    queryKey: [...SHOPIFY_KEY, "overview"],
    queryFn: fetchOverview,
    refetchInterval: 60_000,
    enabled,
  });
}

export function fetchStore(id: string) {
  return requestJson(`${API}/stores/${id}/`, storeDetailSchema);
}

/** Refreshed every few seconds only while a synchronisation of the store is queued or running. */
export const RUN_POLL_INTERVAL = 3_000;

export function useShopifyStore(id: string | null) {
  return useQuery({
    queryKey: [...SHOPIFY_KEY, "store", id],
    queryFn: () => fetchStore(id ?? ""),
    enabled: Boolean(id),
    refetchInterval: (query) =>
      query.state.data && activeRun(query.state.data.runs) ? RUN_POLL_INTERVAL : false,
  });
}

export interface StoreCreateInput {
  ref: string;
  shop_domain: string;
  name_ar: string;
  name_en: string;
  currency: string;
  credential_ref: string;
}

export function createStore(input: StoreCreateInput) {
  return requestJson(`${API}/stores/`, storeSchema, { json: input });
}

export type StoreUpdateInput = Partial<
  Pick<StoreCreateInput, "name_ar" | "name_en" | "currency" | "credential_ref">
>;

export function updateStore(id: string, input: StoreUpdateInput) {
  return requestJson(`${API}/stores/${id}/`, storeSchema, { method: "PATCH", json: input });
}

export interface SwitchesInput {
  status?: StoreStatus;
  webhooks_enabled?: boolean;
  sync_enabled?: boolean;
}

export function setStoreSwitches(id: string, input: SwitchesInput) {
  return requestJson(`${API}/stores/${id}/switches/`, storeSchema, { json: input });
}

/** The run handed to the background service (HTTP 202); usually still waiting to start. */
const syncResultSchema = z.object({
  id: z.string(),
  status: z.string(),
  error_code: str,
  counts: z.record(z.string(), z.unknown()).nullable().optional().default(null),
});

export function startSync(id: string, kind: RunKind) {
  return requestJson(`${API}/stores/${id}/sync/`, syncResultSchema, { json: { kind } });
}

// --- webhook events ---------------------------------------------------------------------------
export const eventSchema = z.object({
  id: z.string(),
  store_ref: str,
  topic: str,
  status: z.string(),
  attempts: int,
  last_error: str,
  received_at: text,
  processed_at: text,
  next_attempt_at: text,
  can_reprocess: bool,
});
export type WebhookEvent = z.infer<typeof eventSchema>;
const eventsPageSchema = pageOf(eventSchema);

export function fetchEvents(params: Query) {
  return requestJson(`${API}/events/${qs(params)}`, eventsPageSchema);
}

export function useShopifyEvents(params: Query) {
  return useQuery({
    queryKey: [...SHOPIFY_KEY, "events", params],
    queryFn: () => fetchEvents(params),
    placeholderData: keepPreviousData,
  });
}

export function reprocessEvent(id: string) {
  return requestJson(`${API}/events/${id}/reprocess/`, z.object({ status: z.string() }), {
    method: "POST",
    json: {},
  });
}

// --- privacy requests -------------------------------------------------------------------------
export const privacyRequestSchema = z.object({
  id: z.string(),
  store_ref: str,
  kind: z.string(),
  status: z.string(),
  received_at: text,
  completed_at: text,
  redacted_records: int,
  orders_requested: int,
});
export type PrivacyRequest = z.infer<typeof privacyRequestSchema>;
const privacyPageSchema = pageOf(privacyRequestSchema);

export function fetchPrivacyRequests(params: Query) {
  return requestJson(`${API}/privacy-requests/${qs(params)}`, privacyPageSchema);
}

export function useShopifyPrivacyRequests(params: Query) {
  return useQuery({
    queryKey: [...SHOPIFY_KEY, "privacy", params],
    queryFn: () => fetchPrivacyRequests(params),
    placeholderData: keepPreviousData,
  });
}

export function completePrivacyRequest(id: string) {
  return requestJson(
    `${API}/privacy-requests/${id}/complete/`,
    z.object({ id: z.string(), status: z.string() }),
    { method: "POST", json: {} },
  );
}

// --- customer detail changes to review ---------------------------------------------------------
export const identityChangeSchema = z.object({
  id: z.string(),
  store_ref: str,
  store_name_ar: str,
  store_name_en: str,
  customer_id: text,
  customer_name: str,
  record: str,
  field: str,
  rule: z.string(),
  status: z.string(),
  outcome: str,
  detected_at: text,
  reviewed_at: text,
});
export type IdentityChange = z.infer<typeof identityChangeSchema>;
const identityChangesPageSchema = pageOf(identityChangeSchema);

export function fetchIdentityChanges(params: Query) {
  return requestJson(`${API}/identity-changes/${qs(params)}`, identityChangesPageSchema);
}

export function useShopifyIdentityChanges(params: Query) {
  return useQuery({
    queryKey: [...SHOPIFY_KEY, "identity-changes", params],
    queryFn: () => fetchIdentityChanges(params),
    placeholderData: keepPreviousData,
  });
}

/** Marks a change as reviewed: the staff corrected the customer in the CRM, or kept its details. */
export function reviewIdentityChange(id: string, outcome: IdentityChangeOutcome) {
  return requestJson(
    `${API}/identity-changes/${id}/review/`,
    z.object({ id: z.string(), status: z.string(), outcome: str }),
    { method: "POST", json: { outcome } },
  );
}

// --- abandoned checkouts ----------------------------------------------------------------------
const checkoutLineSchema = z
  .object({
    title: str,
    quantity: amount,
  })
  .passthrough();

export const checkoutSchema = z.object({
  key: z.string(),
  store_ref: str,
  store_name_ar: str,
  store_name_en: str,
  contact_name: str,
  currency: str,
  total_price: amount,
  lines: z
    .array(checkoutLineSchema)
    .nullable()
    .optional()
    .transform((value) => value ?? []),
  created_at: text,
  updated_at: text,
  completed_at: text,
  state: z.string(),
  opportunity_id: text,
  followed_up_at: text,
  customer_id: text,
  customer_name: text,
  /** The store's own checkout number (additive, 2027-01-01). */
  reference: text,
  follow_up_owner_name: text,
  follow_up_status: text,
  follow_up_due_at: text,
});
export type AbandonedCheckout = z.infer<typeof checkoutSchema>;
const checkoutsPageSchema = pageOf(checkoutSchema).extend({
  /** Sources that hold abandoned checkouts (today Shopify only), for the source selector. */
  sources: z.array(z.string()).optional().default([]),
});

export function fetchCheckouts(params: Query) {
  return requestJson(`${API}/checkouts/${qs(params)}`, checkoutsPageSchema);
}

export function useShopifyCheckouts(params: Query) {
  return useQuery({
    queryKey: [...SHOPIFY_KEY, "checkouts", params],
    queryFn: () => fetchCheckouts(params),
    placeholderData: keepPreviousData,
  });
}

export const checkoutFollowUpStateSchema = z.object({
  opportunity_id: z.string(),
  owner: z.object({ id: z.string(), full_name: str }),
  status: z.string(),
  follow_up_due_at: text,
  follow_up_done_at: text,
});
export type CheckoutFollowUpState = z.infer<typeof checkoutFollowUpStateSchema>;

export const checkoutDetailSchema = checkoutSchema.extend({
  contact_email: str,
  contact_phone: str,
  redacted_at: text,
  followed_up_by_name: text,
  store_status: str,
  lines: z
    .array(checkoutLineSchema.extend({ price: amount }))
    .nullable()
    .optional()
    .transform((value) => value ?? []),
  follow_up: checkoutFollowUpStateSchema.nullable().optional().default(null),
  can_follow_up: bool,
});
export type CheckoutDetail = z.infer<typeof checkoutDetailSchema>;

export function useCheckoutDetail(checkoutKey: string) {
  return useQuery({
    queryKey: [...SHOPIFY_KEY, "checkout", checkoutKey],
    queryFn: () =>
      requestJson(`${API}/checkouts/${encodeURIComponent(checkoutKey)}/`, checkoutDetailSchema),
  });
}

const followUpSchema = z.object({
  opportunity_id: z.string(),
  created: bool,
  follow_up: checkoutFollowUpStateSchema.nullable().optional().default(null),
});

export interface CheckoutFollowUpInput {
  owner_id: string;
  /** UTC instant (entered in Cairo time): schedules the follow-up for the employee. */
  due_at?: string;
  /** The responsible employee the screen showed (reassignment); null for a new follow-up. */
  expected_owner_id?: string | null;
  reason?: string;
}

/**
 * Manual follow-up of one abandoned checkout, with an explicitly chosen responsible employee and
 * (optionally) a follow-up time; with the owner the screen showed, it reassigns the follow-up.
 */
export function createCheckoutFollowUp(checkoutKey: string, input: CheckoutFollowUpInput) {
  return requestJson(
    `${API}/checkouts/${encodeURIComponent(checkoutKey)}/follow-up/`,
    followUpSchema,
    { json: input },
  );
}

const customerCheckoutsSchema = z.object({ results: z.array(checkoutSchema) });

export function fetchCustomerCheckouts(customerId: string) {
  return requestJson(`${API}/customers/${customerId}/checkouts/`, customerCheckoutsSchema);
}

export function useCustomerCheckouts(customerId: string, enabled = true) {
  return useQuery({
    queryKey: [...SHOPIFY_KEY, "customer", customerId, "checkouts"],
    queryFn: () => fetchCustomerCheckouts(customerId),
    enabled,
  });
}

// --- store report -----------------------------------------------------------------------------
export const reportStoreSchema = z.object({
  store_ref: z.string(),
  name_ar: str,
  name_en: str,
  currency: str,
  orders: figure,
  order_value: figure,
  confirmed_sales: figure,
  confirmed_sales_value: figure,
  open_orders: figure,
  cancelled_orders: figure,
  returned_orders: figure,
  collected_value: figure,
  gateway_verified_value: figure,
  staff_verified_value: figure,
  orders_with_refunds: figure,
  customers: figure,
  refunds: figure,
  refund_value: figure,
  payments_to_verify: figure,
  abandoned_checkouts: figure,
  abandoned_value: figure,
  recovered_checkouts: figure,
  followed_up_checkouts: figure,
});
export type ReportStore = z.infer<typeof reportStoreSchema>;

export const campaignSchema = z.object({
  store_ref: str,
  utm_source: text,
  utm_medium: text,
  utm_campaign: text,
  orders: figure,
  confirmed_sales: figure,
  confirmed_sales_value: figure,
});
export type CampaignRow = z.infer<typeof campaignSchema>;

export const reportSchema = z.object({
  stores: z.array(reportStoreSchema),
  campaigns: z.array(campaignSchema).optional().default([]),
});
export type StoreReport = z.infer<typeof reportSchema>;

export function fetchReport(params: Query) {
  return requestJson(`${API}/report/${qs(params)}`, reportSchema);
}

export function useShopifyReport(params: Query, enabled = true) {
  return useQuery({
    queryKey: [...SHOPIFY_KEY, "report", params],
    queryFn: () => fetchReport(params),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export const storeOptionSchema = z.object({
  ref: z.string(),
  name_ar: str,
  name_en: str,
  currency: str,
});
export type StoreOption = z.infer<typeof storeOptionSchema>;

export function fetchStoreOptions() {
  return requestJson(`${API}/stores/options/`, z.object({ stores: z.array(storeOptionSchema) }));
}

export function useShopifyStoreOptions(enabled = true) {
  return useQuery({
    queryKey: [...SHOPIFY_KEY, "store-options"],
    queryFn: fetchStoreOptions,
    staleTime: 300_000,
    enabled,
  });
}

/** Refreshes every Shopify screen after a change. */
export function useShopifyInvalidate() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: SHOPIFY_KEY });
}
