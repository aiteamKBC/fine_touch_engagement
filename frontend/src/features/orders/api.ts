/**
 * Sales desk API client: quotations, reservations, orders, payments, refunds, service cases,
 * opportunity pipeline, work handover and the sales operations report (native Engagement Center
 * records; contracts: Engineering/API_CONTRACTS.md §11). The backend enforces every permission
 * and business rule and computes every total; these functions only call it and validate the
 * shape of its answers.
 */
import { useQuery } from "@tanstack/react-query";
import { z } from "zod";

import { requestJson } from "../../lib/http";

const API = "/api/v1/crm";

/** Amounts arrive as decimal strings (exact); the interface only formats them. */
const amount = z
  .union([z.string(), z.number()])
  .nullable()
  .optional()
  .transform((value) => (value === null || value === undefined ? null : Number(value)));
const int = z.number().int();
const text = z.string().nullable().optional().default(null);

export type Query = Record<string, string | number | boolean | null | undefined>;

function qs(params: Query): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "" || value === false) continue;
    search.set(key, String(value));
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

/** One key per form opening: a repeated submit (double click, retry) creates one record. */
export function newRequestKey(): string {
  return crypto.randomUUID();
}

export const personSchema = z.object({ id: z.string(), full_name: z.string() });
export type Person = z.infer<typeof personSchema>;
const ref = z.object({ id: z.string(), number: z.string() });

export const customerRefSchema = z.object({
  id: z.string(),
  display_name: z.string().nullable(),
  status: z.string(),
});

// --- vocabulary and staff --------------------------------------------------------------------
export const salesDeskPermissionsSchema = z.object({
  view_all: z.boolean(),
  manage_orders: z.boolean(),
  override_price: z.boolean(),
  apply_discount: z.boolean(),
  cancel_orders: z.boolean(),
  record_payments: z.boolean(),
  verify_payments: z.boolean(),
  manage_refunds: z.boolean(),
  manage_cases: z.boolean(),
  supervise_work: z.boolean(),
});
export type SalesDeskPermissions = z.infer<typeof salesDeskPermissionsSchema>;

export const vocabularySchema = z.object({
  sales_channels: z.array(z.string()),
  acquisition_channels: z.array(z.string()),
  payment_methods: z.array(z.string()),
  quotation_statuses: z.array(z.string()),
  reservation_statuses: z.array(z.string()),
  order_statuses: z.array(z.string()),
  refund_statuses: z.array(z.string()),
  case_categories: z.array(z.string()),
  case_priorities: z.array(z.string()),
  case_statuses: z.array(z.string()),
  opportunity_stages: z.array(z.string()),
  lost_reasons: z.array(z.string()),
  currency: z.string(),
  permissions: salesDeskPermissionsSchema,
});
export type Vocabulary = z.infer<typeof vocabularySchema>;

export function fetchVocabulary() {
  return requestJson(`${API}/sales-desk/vocabulary/`, vocabularySchema);
}

/** Code lists and the signed-in employee's sales desk permissions (cached for the session). */
export function useVocabulary(enabled = true) {
  return useQuery({
    queryKey: ["orders", "vocabulary"],
    queryFn: fetchVocabulary,
    staleTime: 300_000,
    enabled,
  });
}

export const staffSchema = z.object({
  sales: z.array(personSchema),
  cases: z.array(personSchema),
});
export function fetchStaff() {
  return requestJson(`${API}/sales-desk/staff/`, staffSchema);
}
export function useStaff(enabled = true) {
  return useQuery({
    queryKey: ["orders", "staff"],
    queryFn: fetchStaff,
    staleTime: 300_000,
    enabled,
  });
}

// --- shared document parts -------------------------------------------------------------------
export const lineSchema = z.object({
  id: z.string(),
  position: int,
  product_key: text,
  variant_key: text,
  master_product_id: text,
  is_custom: z.boolean(),
  title: z.string(),
  title_en: text,
  sku: text,
  description: text,
  catalogue_unit_price: amount,
  unit_price: amount,
  quantity: int,
  discount_amount: amount,
  line_total: amount,
  price_overridden: z.boolean(),
});
export type DocumentLine = z.infer<typeof lineSchema>;

const baseShape = {
  id: z.string(),
  number: z.string(),
  status: z.string(),
  customer: customerRefSchema,
  opportunity_id: text,
  sales_channel: z.string(),
  responsible: personSchema.nullable(),
  created_by: personSchema.nullable(),
  currency: z.string(),
  notes: text,
  version: int,
  created_at: z.string(),
  updated_at: z.string(),
};
const totalsShape = {
  subtotal: amount,
  discount_total: amount,
  delivery_charge: amount,
  total: amount,
};

const page = <T extends z.ZodType>(row: T) =>
  z.object({ count: int, page: int, page_size: int, items: z.array(row) });

/** Line as the forms send it: a catalogue product (with optional variant) or a custom line. */
export interface LineInput {
  product_key?: string;
  variant_key?: string;
  title?: string;
  description?: string;
  quantity: number;
  unit_price?: string | null;
  discount_amount?: string | null;
}

export interface PricedInput {
  lines: LineInput[];
  discount_amount?: string | null;
  delivery_charge?: string | null;
  notes?: string;
  sales_channel?: string;
}

export interface DocumentCreateInput extends PricedInput {
  request_key: string;
  customer_id: string;
  opportunity_id?: string | null;
  responsible_id?: string | null;
  sales_channel: string;
}

// --- quotations ------------------------------------------------------------------------------
export const quotationSummarySchema = z.object({
  ...baseShape,
  ...totalsShape,
  revision: int,
  valid_until: text,
  /** B044: `expiring` (within the validity window) or `past` (date passed, decision pending). */
  validity: z.enum(["expiring", "past"]).nullable().optional().default(null),
  sent_at: text,
  decided_at: text,
});
export type QuotationSummary = z.infer<typeof quotationSummarySchema>;

export const quotationDetailSchema = quotationSummarySchema.extend({
  decision_reason: text,
  revises: ref.nullable(),
  revised_by: ref.nullable(),
  order: ref.nullable(),
  lines: z.array(lineSchema),
  allowed_transitions: z.array(z.string()),
});
export type QuotationDetail = z.infer<typeof quotationDetailSchema>;

export function fetchQuotations(params: Query) {
  return requestJson(`${API}/quotations/${qs(params)}`, page(quotationSummarySchema));
}
export function fetchQuotation(id: string) {
  return requestJson(`${API}/quotations/${id}/`, quotationDetailSchema);
}
export function createQuotation(input: DocumentCreateInput & { valid_until?: string | null }) {
  return requestJson(`${API}/quotations/`, quotationDetailSchema, { method: "POST", json: input });
}
export function updateQuotation(
  id: string,
  input: PricedInput & { expected_version: number; valid_until?: string | null },
) {
  return requestJson(`${API}/quotations/${id}/`, quotationDetailSchema, {
    method: "PATCH",
    json: input,
  });
}
export function transitionQuotation(
  id: string,
  input: { status: string; expected_version: number; reason?: string },
) {
  return requestJson(`${API}/quotations/${id}/transition/`, quotationDetailSchema, {
    method: "POST",
    json: input,
  });
}
export function reviseQuotation(
  id: string,
  input: Partial<PricedInput> & { request_key: string; expected_version: number },
) {
  return requestJson(`${API}/quotations/${id}/revise/`, quotationDetailSchema, {
    method: "POST",
    json: input,
  });
}

export interface ConvertInput {
  request_key: string;
  expected_version: number;
  delivery_address?: string;
  scheduled_delivery_date?: string | null;
}

export function convertQuotation(id: string, input: ConvertInput) {
  return requestJson(`${API}/quotations/${id}/convert/`, orderDetailSchemaLazy(), {
    method: "POST",
    json: input,
  });
}

export type DocumentKind = "quotations" | "reservations" | "orders";

export function reassignDocument(
  kind: DocumentKind,
  id: string,
  input: { responsible_id: string; expected_version: number; reason?: string },
) {
  return requestJson(`${API}/${kind}/${id}/reassign/`, z.object({ reassigned: z.boolean() }), {
    method: "POST",
    json: input,
  });
}

// --- reservations ----------------------------------------------------------------------------
export const reservationSummarySchema = z.object({
  ...baseShape,
  reserved_until: text,
  closed_at: text,
  quotation_id: text,
});
export type ReservationSummary = z.infer<typeof reservationSummarySchema>;

export const reservationDetailSchema = reservationSummarySchema.extend({
  close_reason: text,
  order: ref.nullable(),
  lines: z.array(lineSchema),
  estimated_total: amount,
  allowed_transitions: z.array(z.string()),
  stock_reserved: z.boolean(),
});
export type ReservationDetail = z.infer<typeof reservationDetailSchema>;

export function fetchReservations(params: Query) {
  return requestJson(`${API}/reservations/${qs(params)}`, page(reservationSummarySchema));
}
export function fetchReservation(id: string) {
  return requestJson(`${API}/reservations/${id}/`, reservationDetailSchema);
}
export function createReservation(
  input: DocumentCreateInput & {
    status?: string;
    reserved_until?: string | null;
    quotation_id?: string | null;
  },
) {
  return requestJson(`${API}/reservations/`, reservationDetailSchema, {
    method: "POST",
    json: input,
  });
}
export function transitionReservation(
  id: string,
  input: {
    status: string;
    expected_version: number;
    reason?: string;
    reserved_until?: string | null;
  },
) {
  return requestJson(`${API}/reservations/${id}/transition/`, reservationDetailSchema, {
    method: "POST",
    json: input,
  });
}
export function convertReservation(id: string, input: ConvertInput) {
  return requestJson(`${API}/reservations/${id}/convert/`, orderDetailSchemaLazy(), {
    method: "POST",
    json: input,
  });
}

// --- orders ----------------------------------------------------------------------------------
export const orderSummarySchema = z.object({
  ...baseShape,
  ...totalsShape,
  sale_key: z.string().nullable().optional().default(null),
  paid: amount,
  verified: amount,
  balance_due: amount,
  /** B044 D2: payment state from the recorded money, kept apart from the order status. */
  payment_state: z.enum(["unpaid", "partly_paid", "paid"]).nullable().optional().default(null),
  /** Recorded money still awaiting verification by a second employee. */
  awaiting_verification: amount,
  scheduled_delivery_date: text,
  delivery_address: text,
  delivered_at: text,
});
export type OrderSummary = z.infer<typeof orderSummarySchema>;

export const paymentSchema = z.object({
  id: z.string(),
  amount: amount,
  currency: z.string(),
  method: z.string(),
  received_at: text,
  reference: text,
  note: text,
  state: z.string(),
  recorded_by: personSchema.nullable(),
  recorded_at: text,
  verified_by: personSchema.nullable(),
  verified_at: text,
  verification_note: text,
  voided_by: personSchema.nullable(),
  voided_at: text,
  void_reason: text,
  replaces_id: text,
  /** B044: the server's own answer to "may I verify / void this record?" (segregation of
   * duties: nobody verifies a payment they recorded). */
  recorded_by_me: z.boolean().optional().default(false),
  can_verify: z.boolean().optional().default(false),
  can_void: z.boolean().optional().default(false),
});
export type OrderPayment = z.infer<typeof paymentSchema>;

export const refundSchema = z.object({
  id: z.string(),
  amount: amount,
  currency: z.string(),
  method: z.string(),
  reason: z.string(),
  status: z.string(),
  reference: text,
  requested_by: personSchema.nullable(),
  requested_at: text,
  initiated_by: personSchema.nullable(),
  initiated_at: text,
  completed_by: personSchema.nullable(),
  completed_at: text,
  cancelled_by: personSchema.nullable(),
  cancelled_at: text,
  cancel_reason: text,
  allowed_transitions: z.array(z.string()),
});
export type OrderRefund = z.infer<typeof refundSchema>;

export const orderEventSchema = z.object({
  id: z.union([z.number(), z.string()]),
  kind: z.string(),
  from_status: text,
  to_status: text,
  reason: text,
  actor: personSchema.nullable(),
  occurred_at: z.string(),
});

/** Order money as the server computed it (every key optional: shown when present). */
export const orderFinancialSchema = z.record(z.string(), amount);

export const orderDetailSchema = orderSummarySchema.extend({
  quotation: ref.nullable(),
  reservation: ref.nullable(),
  delivery_address: text,
  completed_at: text,
  cancelled_at: text,
  cancel_reason: text,
  lines: z.array(lineSchema),
  financial: orderFinancialSchema,
  payments: z.array(paymentSchema),
  refunds: z.array(refundSchema),
  events: z.array(orderEventSchema),
  cases: z.array(
    z.object({ id: z.string(), number: z.string(), status: z.string(), subject: z.string() }),
  ),
  allowed_transitions: z.array(z.string()),
  editable: z.boolean(),
  actions: z.object({
    record_payment: z.boolean(),
    verify_payments: z.boolean(),
    request_refund: z.boolean(),
    manage_refunds: z.boolean(),
    reassign: z.boolean(),
  }),
});
export type OrderDetail = z.infer<typeof orderDetailSchema>;

function orderDetailSchemaLazy() {
  return orderDetailSchema;
}

export function fetchOrders(params: Query) {
  return requestJson(`${API}/orders/${qs(params)}`, page(orderSummarySchema));
}
export function fetchOrder(id: string) {
  return requestJson(`${API}/orders/${id}/`, orderDetailSchema);
}
export function createOrder(
  input: DocumentCreateInput & {
    delivery_address?: string;
    scheduled_delivery_date?: string | null;
  },
) {
  return requestJson(`${API}/orders/`, orderDetailSchema, { method: "POST", json: input });
}
export function updateOrder(
  id: string,
  input: PricedInput & {
    expected_version: number;
    delivery_address?: string;
    scheduled_delivery_date?: string | null;
  },
) {
  return requestJson(`${API}/orders/${id}/`, orderDetailSchema, { method: "PATCH", json: input });
}
export function changeOrderStatus(
  id: string,
  input: { status: string; expected_version: number; reason?: string },
) {
  return requestJson(`${API}/orders/${id}/status/`, orderDetailSchema, {
    method: "POST",
    json: input,
  });
}

export interface PaymentInput {
  request_key: string;
  amount: string;
  method: string;
  received_at?: string | null;
  reference?: string;
  note?: string;
}
export function recordPayment(orderId: string, input: PaymentInput) {
  return requestJson(`${API}/orders/${orderId}/payments/`, orderDetailSchema, {
    method: "POST",
    json: input,
  });
}
export function verifyPayment(paymentId: string, note: string) {
  return requestJson(`${API}/order-payments/${paymentId}/verify/`, orderDetailSchema, {
    method: "POST",
    json: { note },
  });
}
export function voidPayment(
  paymentId: string,
  input: { reason: string; replacement?: PaymentInput | null },
) {
  return requestJson(`${API}/order-payments/${paymentId}/void/`, orderDetailSchema, {
    method: "POST",
    json: input,
  });
}
export function requestRefund(
  orderId: string,
  input: { request_key: string; amount: string; method: string; reason: string },
) {
  return requestJson(`${API}/orders/${orderId}/refunds/`, orderDetailSchema, {
    method: "POST",
    json: input,
  });
}
export function transitionRefund(
  refundId: string,
  input: { status: string; reference?: string; reason?: string },
) {
  return requestJson(`${API}/order-refunds/${refundId}/transition/`, orderDetailSchema, {
    method: "POST",
    json: input,
  });
}

export const NATIVE_SALE_PREFIX = "engagement_center:";

/** The order id of a native sale key (`engagement_center:<uuid>`), or null for other sales. */
export function orderIdFromSaleKey(saleKey: string | null | undefined): string | null {
  if (!saleKey || !saleKey.startsWith(NATIVE_SALE_PREFIX)) return null;
  const id = saleKey.slice(NATIVE_SALE_PREFIX.length);
  return /^[0-9a-f-]{36}$/i.test(id) ? id : null;
}

export function fetchOrderBySale(saleKey: string) {
  return requestJson(
    `${API}/orders/by-sale/${saleKey}/`,
    z.object({ id: z.string(), number: z.string() }),
  );
}

// --- service cases ---------------------------------------------------------------------------
export const caseSummarySchema = z.object({
  id: z.string(),
  number: z.string(),
  customer: customerRefSchema,
  order_id: text,
  order_number: text,
  sale_key: text,
  category: z.string(),
  priority: z.string(),
  status: z.string(),
  subject: z.string(),
  owner: personSchema.nullable(),
  created_by: personSchema.nullable(),
  due_at: text,
  resolved_at: text,
  closed_at: text,
  version: int,
  created_at: z.string(),
  updated_at: z.string(),
});
export type CaseSummary = z.infer<typeof caseSummarySchema>;

export const caseDetailSchema = caseSummarySchema.extend({
  description: text,
  resolution: text,
  allowed_transitions: z.array(z.string()),
  activities: z.array(
    z.object({
      id: z.union([z.number(), z.string()]),
      kind: z.string(),
      body: text,
      from_value: text,
      to_value: text,
      actor: personSchema.nullable(),
      occurred_at: z.string(),
    }),
  ),
});
export type CaseDetail = z.infer<typeof caseDetailSchema>;

export function fetchCases(params: Query) {
  return requestJson(`${API}/cases/${qs(params)}`, page(caseSummarySchema));
}
export function fetchCase(id: string) {
  return requestJson(`${API}/cases/${id}/`, caseDetailSchema);
}
export interface CaseCreateInput {
  request_key: string;
  customer_id: string;
  order_id?: string | null;
  sale_key?: string;
  category: string;
  priority?: string;
  subject: string;
  description?: string;
  owner_id?: string | null;
  due_at?: string | null;
}
export function createCase(input: CaseCreateInput) {
  return requestJson(`${API}/cases/`, caseDetailSchema, { method: "POST", json: input });
}
export function updateCase(
  id: string,
  input: {
    expected_version: number;
    priority?: string;
    owner_id?: string | null;
    due_at?: string | null;
    subject?: string;
    description?: string;
  },
) {
  return requestJson(`${API}/cases/${id}/`, caseDetailSchema, { method: "PATCH", json: input });
}
export function changeCaseStatus(
  id: string,
  input: { status: string; expected_version: number; resolution?: string; note?: string },
) {
  return requestJson(`${API}/cases/${id}/status/`, caseDetailSchema, {
    method: "POST",
    json: input,
  });
}
export function addCaseNote(id: string, body: string) {
  return requestJson(`${API}/cases/${id}/notes/`, caseDetailSchema, {
    method: "POST",
    json: { body },
  });
}

// --- customer --------------------------------------------------------------------------------
export const customerDocumentsSchema = z.object({
  quotations: z.array(quotationSummarySchema),
  reservations: z.array(reservationSummarySchema),
  orders: z.array(orderSummarySchema),
  cases: z.array(caseSummarySchema),
});
export type CustomerDocuments = z.infer<typeof customerDocumentsSchema>;
export function fetchCustomerDocuments(customerId: string) {
  return requestJson(`${API}/customers/${customerId}/documents/`, customerDocumentsSchema);
}

export const acquisitionSchema = z.object({
  acquisition_channel: z.string(),
  acquisition_note: z.string(),
  updated_at: text,
});
export type Acquisition = z.infer<typeof acquisitionSchema>;
export function fetchAcquisition(customerId: string) {
  return requestJson(`${API}/customers/${customerId}/profile/`, acquisitionSchema);
}
export function saveAcquisition(
  customerId: string,
  input: { acquisition_channel: string; acquisition_note: string },
) {
  return requestJson(`${API}/customers/${customerId}/profile/`, acquisitionSchema, {
    method: "PUT",
    json: input,
  });
}

// --- opportunity pipeline --------------------------------------------------------------------
export function updatePipeline(
  opportunityId: string,
  input: {
    expected_stage: string;
    stage?: string;
    estimated_value?: string | null;
    clear_estimated_value?: boolean;
  },
) {
  return requestJson(
    `${API}/opportunities/${opportunityId}/pipeline/`,
    z.object({
      id: z.string(),
      stage: z.string(),
      estimated_value: amount,
      status: z.string(),
    }),
    { method: "POST", json: input },
  );
}
export function loseOpportunity(opportunityId: string, input: { reason: string; note: string }) {
  return requestJson(
    `${API}/opportunities/${opportunityId}/lose/`,
    z.object({
      id: z.string(),
      status: z.string(),
      lost_reason: z.string(),
      closed_at: text,
    }),
    { method: "POST", json: input },
  );
}

// --- work handover ---------------------------------------------------------------------------
export const WORK_KINDS = [
  "opportunities",
  "quotations",
  "reservations",
  "orders",
  "cases",
  "conversations",
] as const;
export type WorkKind = (typeof WORK_KINDS)[number];

export const openWorkSchema = z.object({
  opportunities: int,
  follow_ups: int,
  overdue_follow_ups: int,
  quotations: int,
  reservations: int,
  orders: int,
  cases: int,
  overdue_cases: int,
  // Open and waiting conversations (0 until the inbox is available on the server).
  conversations: int.optional().default(0),
});
export type OpenWork = z.infer<typeof openWorkSchema>;
export function fetchOpenWork(userId: string) {
  return requestJson(`${API}/work/${userId}/`, openWorkSchema);
}

const transferResultSchema = z.record(
  z.string(),
  z.object({ moved: int, skipped: z.array(z.unknown()) }),
);
export type TransferResult = z.infer<typeof transferResultSchema>;
export function transferWork(input: {
  from_user_id: string;
  to_user_id: string;
  kinds: WorkKind[];
  reason: string;
}) {
  return requestJson(
    `${API}/work/transfer/`,
    z.object({ result: transferResultSchema, open_work: openWorkSchema }),
    { method: "POST", json: input },
  );
}

// --- sales operations report -----------------------------------------------------------------
const directFiguresShape = {
  orders: int,
  order_value: amount,
  confirmed_sales: int,
  confirmed_sales_value: amount,
  completed_collected_value: amount,
  completed_verified_value: amount,
  receivables_value: amount,
  cancelled: int,
  open_orders: int,
  open_value: amount,
};
const directFiguresSchema = z.object(directFiguresShape);
export type DirectFigures = z.infer<typeof directFiguresSchema>;

export const salesOperationsSchema = z.object({
  operations: z.object({
    open_opportunities: int,
    overdue_follow_ups: int,
    open_quotations: int,
    quotations_past_validity: int,
    active_reservations: int,
    orders_awaiting_fulfilment: int,
    delivery_exceptions: int,
    payments_to_verify: int,
    refunds_pending: int,
    unresolved_cases: int,
    urgent_cases: int,
    overdue_cases: int,
  }),
  direct_sales: directFiguresSchema.partial(),
  by_employee: z.array(
    z.object({ employee_id: z.string(), employee_name: z.string(), ...directFiguresShape }),
  ),
  by_channel: z.array(z.object({ sales_channel: z.string(), ...directFiguresShape })),
  pipeline: z.object({
    open_by_stage: z.array(
      z.object({ stage: z.string(), opportunities: int, estimated_value: amount }),
    ),
    closed: z.object({ won: int, lost: int }).partial(),
    lost_reasons: z.array(z.object({ reason: z.string(), opportunities: int })),
    quotations_by_status: z.array(z.object({ status: z.string(), quotations: int, value: amount })),
  }),
  acquisition: z.array(z.object({ acquisition_channel: z.string(), customers: int })),
});
export type SalesOperations = z.infer<typeof salesOperationsSchema>;
export function fetchSalesOperations(params: { date_from?: string; date_to?: string }) {
  return requestJson(`${API}/reports/sales-operations/${qs(params)}`, salesOperationsSchema);
}
