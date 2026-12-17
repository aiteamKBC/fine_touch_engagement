/**
 * Channel synchronisation monitoring: API contract (Engineering/API_CONTRACTS.md §7 —
 * GET /api/v1/system/sync/). Technical diagnostics for MFA-verified Super Admins only.
 * Amounts arrive as exact decimal strings; unavailable measures arrive as null and are shown as
 * unavailable, never as zero.
 */
import { useQuery } from "@tanstack/react-query";
import { z } from "zod";

import { requestJson } from "../../lib/http";

const count = z.number().int().nonnegative();
const amount = z.union([z.string(), z.number()]).transform((value) => Number(value));
const when = z.string().nullable();
const counts = z.record(z.string(), count);

export const channelStatusValues = [
  "healthy",
  "not_synchronising",
  "paused",
  "integrity_failure",
  "failing",
  "stale",
  "drift",
  "reconciliation_overdue",
  "attention",
] as const;

const tableSchema = z.object({
  table: z.string(),
  rows_source: count.nullable(),
  rows_mirror: count.nullable(),
  status: z.string(),
  last_reconciled_at: when,
});

const runSchema = z.object({
  kind: z.string(),
  status: z.string(),
  started_at: z.string(),
  finished_at: when,
  events_read: count,
  rows_inserted: count,
  rows_updated: count,
  rows_tombstoned: count,
  error_code: z.string(),
  discrepancies: count.optional(),
  latency_p95_ms: z.number().nullable().optional(),
});

const discrepancySummary = z.object({
  table: z.string(),
  kind: z.string(),
  cause: z.string(),
  n: count,
  unrepaired: count,
});

const discrepancyItem = z.object({
  table: z.string(),
  kind: z.string(),
  cause: z.string(),
  field_names: z.array(z.string()),
  detected_at: z.string(),
  repaired_at: when,
});

const financialSchema = z
  .object({
    orders: count,
    unmapped_status: count,
    missing_amount: count,
    missing_currency: count,
    confirmed_not_paid: count,
    confirmed_not_paid_value: amount,
    without_customer: count,
    suspected_test_orders: count,
    suspected_test_value: amount,
    payments_derived_from_order_total: count,
    returned_without_refund_record: count.optional(),
    refund_amount_unknown: count.optional(),
  })
  .loose();

export const channelSchema = z.object({
  code: z.string(),
  name_en: z.string(),
  name_ar: z.string(),
  status: z.enum(channelStatusValues),
  issues: z.array(z.string()),
  state: z.string(),
  enabled: z.boolean(),
  capture_status: z.string().nullable().optional(),
  capture_verified_at: when.optional(),
  capture_detail: z.record(z.string(), z.unknown()).nullable().optional(),
  cursor_present: z.boolean(),
  snapshot_completed_at: when,
  last_success_at: when,
  freshness_seconds: z.number().nullable(),
  last_event_at: when,
  last_reconciled_at: when,
  consecutive_failures: count.nullable().optional(),
  last_failure_at: when.optional(),
  last_error_code: z.string().nullable().optional(),
  paused_reason: z.string(),
  paused_at: when.optional(),
  latency: z.object({
    events: count,
    p50_ms: z.number().nullable(),
    p95_ms: z.number().nullable(),
    max_ms: z.number().nullable(),
  }),
  events: counts,
  tables: z.array(tableSchema),
  discrepancies: z
    .object({ summary: z.array(discrepancySummary), recent: z.array(discrepancyItem) })
    .nullable(),
  conflicts: z.object({
    open: count,
    by_rule: z.array(z.object({ rule: z.string(), n: count })),
  }),
  identity_reviews_open: count,
  outbound: z.array(z.object({ status: z.string(), n: count, oldest: when })),
  value_history_changes_30d: count.nullable(),
  runs: z.array(runSchema),
  financial: financialSchema,
  quotes: z
    .object({ quote_requests: count, with_opportunity: count, without_opportunity: count })
    .optional(),
});

export const syncReportSchema = z.object({
  generated_at: z.string(),
  schema_ready: z.boolean(),
  fresh_limit_seconds: count,
  reconcile_limit_seconds: count,
  channels: z.array(channelSchema),
  historical: z
    .object({
      sales: count,
      without_amount: count,
      confirmed_without_amount: count,
      missing_currency: count,
      negative_amount: count,
      payment_status_unknown: count,
      confirmed_in_reports: count,
      confirmed_in_reports_value: amount,
      confirmed_by_import_rule: count,
      confirmed_by_import_rule_value: amount,
    })
    .loose(),
  audit: z.array(
    z.object({
      occurred_at: z.string(),
      action: z.string(),
      outcome: z.string(),
      channel: z.string(),
      actor_type: z.string(),
    }),
  ),
});

export type SyncReport = z.infer<typeof syncReportSchema>;
export type SyncChannel = z.infer<typeof channelSchema>;

export function fetchSyncReport(): Promise<SyncReport> {
  return requestJson("/api/v1/system/sync/", syncReportSchema);
}

export function useSyncReport() {
  return useQuery({
    queryKey: ["system-sync"],
    queryFn: fetchSyncReport,
    refetchInterval: 30_000,
    retry: false,
  });
}
