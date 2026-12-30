/**
 * Work views API client (B044 / T032; contracts: Engineering/API_CONTRACTS.md §12): "My work"
 * counts, the team workload, the payments-to-verify and refund queues and the telephone service
 * state. Read-only: every action still goes through the existing endpoints (verify, refunds,
 * transfers), and the backend enforces every permission and rule.
 */
import { useQuery } from "@tanstack/react-query";
import { z } from "zod";

import { requestJson } from "../../lib/http";
import {
  customerRefSchema as customerRefSchemaForWork,
  paymentSchema,
  personSchema,
  refundSchema,
  type Query,
} from "../orders/api";

const amount = z
  .union([z.string(), z.number()])
  .nullable()
  .optional()
  .transform((value) => (value === null || value === undefined ? null : Number(value)));
const count = z.number().int().optional().default(0);

const telephonySchema = z.object({
  configured: z.boolean(),
  test_mode: z.boolean().optional().default(false),
  state: z.string().nullable().optional().default(null),
  available: z.boolean().optional().default(false),
});
export type TelephonyState = z.infer<typeof telephonySchema>;

export const myWorkSchema = z.object({
  generated_at: z.string(),
  telephony: telephonySchema.nullable(),
  follow_ups: z.object({ overdue: count, today: count, upcoming: count }).nullable(),
  callbacks: z.object({ open: count }).nullable(),
  sales: z
    .object({
      opportunities_open: count,
      quotations: z.object({ open: count, accepted: count, expiring: count, past: count }),
      reservations: z.object({ active: count, expiring: count, past: count }),
      orders: z.object({
        awaiting_fulfilment: count,
        delivery_overdue: count,
        delivery_today: count,
        delivery_exceptions: count,
      }),
    })
    .nullable(),
  payments: z.object({ recorded_awaiting_verification: count }).nullable(),
  cases: z.object({ unresolved: count, overdue: count, urgent: count }).nullable(),
  /** Social and messaging conversations of the employee (absent before the inbox is set up). */
  conversations: z
    .object({ open: count, awaiting_reply: count, over_target: count })
    .nullable()
    .optional()
    .default(null),
  finance: z
    .object({
      native_payments: count,
      native_payments_own: count,
      refunds: count,
      website_payments: count,
    })
    .partial()
    .nullable(),
  review: z
    .object({ identity_reviews: count, product_suggestions: count, quote_requests_open: count })
    .partial()
    .nullable(),
  team: z
    .object({
      open_opportunities: count,
      overdue_follow_ups: count,
      follow_ups_overdue: count,
      open_quotations: count,
      quotations_past_validity: count,
      active_reservations: count,
      orders_awaiting_fulfilment: count,
      delivery_exceptions: count,
      payments_to_verify: count,
      refunds_pending: count,
      unresolved_cases: count,
      urgent_cases: count,
      overdue_cases: count,
    })
    .partial()
    .nullable(),
});
export type MyWork = z.infer<typeof myWorkSchema>;

export function fetchMyWork() {
  return requestJson("/api/v1/crm/my-work/", myWorkSchema);
}

export function useMyWork() {
  return useQuery({ queryKey: ["work", "mine"], queryFn: fetchMyWork, refetchInterval: 120_000 });
}

export function fetchTelephonyState() {
  return requestJson("/api/v1/agent/telephony/", telephonySchema);
}

/** Whether calls can be placed (B044 D6): drives the call screens and menu. */
export function useTelephonyState(enabled: boolean) {
  return useQuery({
    queryKey: ["work", "telephony"],
    queryFn: fetchTelephonyState,
    enabled,
    staleTime: 5 * 60_000,
  });
}

// --- team workload ---------------------------------------------------------------------------
export const workloadRowSchema = z.object({
  employee: personSchema,
  opportunities: count,
  follow_ups: count,
  follow_ups_overdue: count,
  follow_ups_today: count,
  quotations: count,
  quotations_past: count,
  reservations: count,
  orders: count,
  delivery_overdue: count,
  cases: count,
  cases_overdue: count,
  payments_awaiting_verification: count,
  open_items: count,
  /** Open and waiting conversations of the employee (absent before the inbox is set up). */
  conversations_open: z.number().int().nullable().optional().default(null),
});
export type WorkloadRow = z.infer<typeof workloadRowSchema>;

export function fetchTeamWorkload() {
  return requestJson(
    "/api/v1/crm/work/team/",
    z.object({
      generated_at: z.string(),
      employees: z.array(workloadRowSchema),
      /** Conversations nobody is responsible for yet (absent before the inbox is set up). */
      conversations_unassigned: z.number().int().nullable().optional().default(null),
    }),
  );
}

// --- financial queues --------------------------------------------------------------------------
const orderRefSchema = z.object({
  id: z.string(),
  number: z.string(),
  status: z.string(),
  total: amount,
  currency: z.string(),
});

export const queuePaymentSchema = paymentSchema.extend({
  order: orderRefSchema,
  customer: customerRefSchemaForWork,
});
export type QueuePayment = z.infer<typeof queuePaymentSchema>;

export const queueRefundSchema = refundSchema.extend({
  order: orderRefSchema.omit({ total: true }),
  customer: customerRefSchemaForWork,
});
export type QueueRefund = z.infer<typeof queueRefundSchema>;

const currencyTotal = z.object({
  currency: z.string(),
  amount: amount,
  payments: z.number().int().optional(),
  refunds: z.number().int().optional(),
});

function queuePage<T extends z.ZodTypeAny>(item: T) {
  return z.object({
    count: z.number().int(),
    page: z.number().int(),
    page_size: z.number().int(),
    items: z.array(item),
    totals_by_currency: z.array(currencyTotal),
  });
}

function qs(params: Query): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "" || value === false) continue;
    search.set(key, String(value));
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

export function fetchPaymentQueue(params: Query) {
  return requestJson(`/api/v1/crm/order-payments/${qs(params)}`, queuePage(queuePaymentSchema));
}

export function fetchRefundQueue(params: Query) {
  return requestJson(`/api/v1/crm/order-refunds/${qs(params)}`, queuePage(queueRefundSchema));
}
