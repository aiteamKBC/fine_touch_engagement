/**
 * Unified sales workspace API client (B043 / T031; contracts: Engineering/API_CONTRACTS.md §10).
 * The server runs the existing customer, opportunity, follow-up, quotation, reservation and order
 * rules and is authoritative; these functions only call it and validate the shape of its answers.
 */
import { z } from "zod";

import { requestJson } from "../../lib/http";
import { customerDocumentsSchema, type LineInput, personSchema } from "./api";

const API = "/api/v1/crm/sales-workspace";

const text = z.string().nullable().optional().default(null);
const amount = z
  .union([z.string(), z.number()])
  .nullable()
  .optional()
  .transform((value) => (value === null || value === undefined ? null : Number(value)));
const ref = z.object({ id: z.string(), number: z.string() }).nullable();

export const WORKSPACE_OUTCOMES = [
  "lead",
  "follow_up",
  "quotation",
  "reservation",
  "order",
  "no_sale",
] as const;
export type WorkspaceOutcome = (typeof WORKSPACE_OUTCOMES)[number];

export const customerBriefSchema = z.object({
  id: z.string(),
  display_name: z.string(),
  customer_type: z.string(),
  lifecycle_stage: z.string(),
  status: z.string(),
});
export type CustomerBrief = z.infer<typeof customerBriefSchema>;

export const identifySchema = z.object({
  phone: text,
  valid: z.boolean(),
  customer: customerBriefSchema.nullable(),
});
export type IdentifyResult = z.infer<typeof identifySchema>;

/** Who owns this phone number today (never creates a customer). */
export function identifyPhone(phone: string) {
  return requestJson(`${API}/identify/?phone=${encodeURIComponent(phone)}`, identifySchema);
}

export const interestLineSchema = z.object({
  position: z.number().int(),
  product_key: z.string(),
  variant_key: z.string(),
  is_custom: z.boolean(),
  title: z.string(),
  title_en: z.string(),
  sku: z.string(),
  description: z.string(),
  catalogue_unit_price: amount,
  quantity: z.number().int(),
  /** Catalogue thumbnail (existing product media); only for employees who may browse products. */
  image_url: text.optional().default(null),
});
export type InterestLine = z.infer<typeof interestLineSchema>;

export const workspaceOutcomeSchema = z.object({
  id: z.string(),
  outcome: z.enum(WORKSPACE_OUTCOMES),
  customer_id: z.string(),
  sales_channel: z.string(),
  direction: z.string(),
  notes: z.string(),
  opportunity_id: text,
  quotation: ref,
  reservation: ref,
  order: ref,
  converted: z.boolean(),
  follow_up_due_at: text,
  lost_reason: z.string(),
  created_at: z.string(),
  created_by: personSchema.nullable(),
  lines: z.array(interestLineSchema),
});
export type WorkspaceOutcomeResult = z.infer<typeof workspaceOutcomeSchema>;

export const workspaceOpportunitySchema = z.object({
  id: z.string(),
  kind: z.string(),
  stage: z.string(),
  source_channel: z.string(),
  interest_summary: z.string(),
  owner: personSchema.nullable(),
  follow_up_due_at: text,
  created_at: z.string(),
  can_continue: z.boolean(),
  products: z.array(interestLineSchema),
});
export type WorkspaceOpportunity = z.infer<typeof workspaceOpportunitySchema>;

export const workspaceContextSchema = z.object({
  customer: customerBriefSchema.extend({
    requested_id: z.string(),
    phones: z.array(z.string()),
    emails: z.array(z.string()),
  }),
  acquisition_channel: z.string(),
  opportunities: z.array(workspaceOpportunitySchema),
  documents: customerDocumentsSchema.nullable(),
  interactions: z.array(
    z.object({
      id: z.string(),
      channel: z.string(),
      direction: z.string(),
      occurred_at: z.string(),
      summary: z.string(),
    }),
  ),
  outcomes: z.array(workspaceOutcomeSchema),
  allowed_outcomes: z.array(z.enum(WORKSPACE_OUTCOMES)),
});
export type WorkspaceContext = z.infer<typeof workspaceContextSchema>;

export function fetchWorkspaceContext(customerId: string) {
  return requestJson(`${API}/customers/${customerId}/`, workspaceContextSchema);
}

export interface WorkspaceConvertInput {
  kind: "quotation" | "reservation";
  id: string;
  expected_version: number;
  record_acceptance?: boolean;
}

export interface WorkspaceOutcomeInput {
  request_key: string;
  customer_id: string;
  outcome: WorkspaceOutcome;
  sales_channel: string;
  direction: "inbound" | "outbound";
  notes: string;
  acquisition_channel?: string;
  opportunity_id?: string | null;
  responsible_id?: string | null;
  lines?: LineInput[];
  discount_amount?: string | null;
  delivery_charge?: string | null;
  follow_up_due_at?: string | null;
  lost_reason?: string;
  lost_note?: string;
  valid_until?: string | null;
  reservation_status?: string;
  reserved_until?: string | null;
  delivery_address?: string;
  scheduled_delivery_date?: string | null;
  convert?: WorkspaceConvertInput | null;
  /** Inbox conversation the outcome comes from (sent only when the workspace was opened from one). */
  conversation_id?: string;
}

/** Save one outcome (one request key per conversation: a repeated submit returns the first). */
export function saveWorkspaceOutcome(input: WorkspaceOutcomeInput) {
  return requestJson(`${API}/outcomes/`, workspaceOutcomeSchema, { method: "POST", json: input });
}
