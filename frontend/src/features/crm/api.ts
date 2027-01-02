/**
 * Business CRM API client (B040 / T028). Contracts: Engineering/API_CONTRACTS.md §6.
 * The backend enforces permissions, channel filtering and every business rule; these functions
 * only call it and validate the shape of the responses.
 */
import { z } from "zod";

import { requestJson } from "../../lib/http";

const API = "/api/v1/crm";

/** Amounts arrive as decimal strings (exact); the UI only formats them. */
const amount = z
  .union([z.string(), z.number()])
  .nullable()
  .optional()
  .transform((value) => (value === null || value === undefined ? null : Number(value)));
const int = z.number().int();
const text = z.string().nullable().optional();
const nullableUuid = z.string().nullable().optional();
/** Counts added with the financial rules (API_CONTRACTS §6.1); absent means none. */
const count = z.number().int().optional().default(0);
/** Metric → reasons it is incomplete (missing amount, unknown payment status, …). */
const incomplete = z.record(z.string(), z.array(z.string())).optional().default({});

export type Query = Record<string, string | number | boolean | null | undefined>;

function qs(params: Query): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "" || value === "all") continue;
    search.set(key, String(value));
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

const page = <T extends z.ZodType>(row: T) =>
  z.object({ results: z.array(row), count: int, page: int, page_size: int });

// --- reference -------------------------------------------------------------------------------
export const channelSchema = z.object({
  code: z.string(),
  name_ar: z.string(),
  name_en: z.string(),
});
export type Channel = z.infer<typeof channelSchema>;

export function fetchChannels() {
  return requestJson(`${API}/channels/`, z.object({ channels: z.array(channelSchema) }));
}

// --- figures ---------------------------------------------------------------------------------
export const figuresSchema = z.looseObject({
  orders: int,
  order_value: amount,
  orders_without_amount: count,
  register_records: count,
  confirmed_sales: int,
  confirmed_sales_value: amount,
  confirmed_without_amount: count,
  confirmed_shipping_value: amount,
  receivables: count,
  receivables_value: amount,
  receivables_unverified: count,
  /** Outstanding drill-down records: amount due verified (`receivables`) or not verifiable. */
  receivable_records: count,
  /** Records without a sale date in the scope (never given an invented date). */
  undated_records: count,
  /** Money recorded as collected for completed (confirmed) sales, with its evidence basis. */
  completed_collected: count,
  completed_collected_value: amount,
  completed_collected_verified: count,
  completed_collected_verified_value: amount,
  /** Completed sales whose recorded money is covered with a staff cash verification (D-A). */
  completed_collected_staff_verified: count,
  completed_collected_staff_verified_value: amount,
  completed_collected_partially_verified: count,
  completed_collected_ledger: count,
  completed_collected_ledger_value: amount,
  completed_collected_settlement: count,
  completed_collected_settlement_value: amount,
  completed_collected_acceptance: count.optional().default(0),
  completed_collected_acceptance_value: amount.optional().default(null),
  completed_collected_unverified: count,
  completed_collected_unverified_value: amount,
  completed_collected_unknown: count,
  collected_records: count,
  collected_value: amount,
  /** Orders with cash collection verified by staff, and verified cash the website has not recorded. */
  staff_verified_orders: count,
  staff_verified_orders_value: amount,
  verified_not_recorded: count,
  verified_not_recorded_value: amount,
  unclassified: int,
  unclassified_value: amount,
  payment_unknown: count,
  payment_unknown_value: amount,
  not_paid: count,
  not_paid_value: amount,
  /** Website returns only; historical return entries are reported apart (never added together). */
  returns: int,
  returns_value: amount,
  returns_without_amount: count,
  historical_return_entries: count,
  historical_return_entries_value: amount,
  historical_return_entries_without_amount: count,
  cancelled: int,
  cancelled_value: amount,
  open_orders: int,
  open_value: amount,
  without_currency: count,
  currency: text,
  suspected_test_orders: count,
  suspected_test_order_value: amount,
  suspected_test_confirmed_sales: count,
  suspected_test_confirmed_value: amount,
  suspected_test_receivables_value: amount,
  qualifying_purchases: count,
  qualifying_purchases_value: amount,
  confirmed_unidentified: count,
  confirmed_unidentified_value: amount,
  website_orders: count,
  website_order_value: amount,
  historical_sales: count,
  historical_sales_value: amount,
  /** Orders created by employees in the Engagement Center (direct sales). */
  direct_orders: count,
  direct_order_value: amount,
  direct_confirmed_sales: count,
  direct_confirmed_sales_value: amount,
  incomplete,
});
export const paymentFiguresSchema = z.looseObject({
  gross_collections_value: amount,
  gross_collections: count,
  confirmed_refunds_value: amount,
  confirmed_refunds: count,
  refunds_without_amount: count,
  net_collections_value: amount,
  historical_returns: count,
  historical_returns_value: amount,
  collections_currency: text,
  collections_without_currency: count,
  paid_without_verified_amount: count,
  returned_without_refund_record: count,
  returned_without_refund_value: amount,
  gross_verified: count,
  gross_verified_value: amount,
  gross_staff_verified: count,
  gross_staff_verified_value: amount,
  gross_ledger: count,
  gross_ledger_value: amount,
  gross_settlement: count,
  gross_settlement_value: amount,
  gross_acceptance: count.optional().default(0),
  gross_acceptance_value: amount.optional().default(null),
  gross_unverified: count,
  gross_unverified_value: amount,
  /** Website money recorded as received without verification evidence. */
  payments_to_verify: count,
  payments_to_verify_value: amount,
  payments_to_verify_without_amount: count,
  incomplete,
});
export type Figures = z.infer<typeof figuresSchema>;
export type PaymentFigures = z.infer<typeof paymentFiguresSchema>;
export type AllFigures = Figures & PaymentFigures;
const totalsSchema = figuresSchema.extend(paymentFiguresSchema.shape).extend({
  /** Percentage (one decimal) of completed-sales value recorded as collected; null = no sales. */
  collection_rate: text,
  average_completed_value: amount,
});

const dataSourceSchema = z.object({
  code: z.string(),
  name_ar: z.string(),
  name_en: z.string(),
  copied_at: text,
  updated_at: text,
  live_updates: z.boolean().nullable(),
  automatic_updates_enabled: z.boolean().optional().default(false),
  last_update_failed: z.boolean().optional().default(false),
  open_conflicts: count,
  /** Changes waiting at the source: not known outside an update cycle (null), never zero. */
  pending_changes: z.number().int().nullable().optional().default(null),
});
export type DataSource = z.infer<typeof dataSourceSchema>;

const statusRowSchema = z.object({
  scope: z.string(),
  status: z.string(),
  financial_class: z.string(),
  source_statuses: z.array(z.string()),
  orders: int,
  value: amount,
  without_amount: count,
  suspected_test_orders: count,
  currency: text,
  orders_share: text,
  value_share: text,
});
export type StatusRow = z.infer<typeof statusRowSchema>;
const statusScopeSchema = z.object({
  orders: int,
  value: amount,
  without_amount: count,
  currency: text,
  rows: z.array(statusRowSchema),
});
export type StatusScope = z.infer<typeof statusScopeSchema>;

/** Records without a sale date (F-06): excluded from any date range, listed with `undated`. */
const undatedSchema = z
  .object({
    records: count,
    orders: count,
    register_records: count,
    historical_return_entries: count,
    confirmed_sales: count,
    historical_records: count,
    excluded_by_date_range: z.boolean(),
  })
  .optional()
  .default({
    records: 0,
    orders: 0,
    register_records: 0,
    historical_return_entries: 0,
    confirmed_sales: 0,
    historical_records: 0,
    excluded_by_date_range: false,
  });
export type Undated = z.infer<typeof undatedSchema>;

export const dashboardSchema = z.object({
  totals: totalsSchema,
  by_source: z.array(figuresSchema.extend({ source: z.string() })),
  status_breakdown: z
    .object({ website: statusScopeSchema.optional(), historical: statusScopeSchema.optional() })
    .optional()
    .default({}),
  monthly: z.array(
    z.object({
      month: z.string(),
      source: z.string(),
      order_value: amount,
      confirmed_sales_value: amount,
      confirmed_sales: count,
      receivables_value: amount,
      orders: int,
    }),
  ),
  monthly_undated: z
    .object({ confirmed_sales: count, confirmed_sales_value: amount })
    .optional()
    .default({ confirmed_sales: 0, confirmed_sales_value: 0 }),
  undated: undatedSchema,
  top_products: z.array(
    z.object({
      product_ref: z.string(),
      product_key: text,
      master_product_id: nullableUuid,
      title_ar: text,
      title_en: text,
      channel_code: text,
      units: int,
      value: amount,
      orders: count,
      suspected_test_orders: count,
    }),
  ),
  product_coverage: z
    .object({
      confirmed_sales: count,
      with_product_lines: count,
      with_product_lines_value: amount,
      shipping_value: amount,
      historical_without_lines: count,
    })
    .optional(),
  customers: z.object({
    contacts: int,
    leads: count,
    prospects: count,
    customers: count,
    repeat_customers: count,
    buyers: int,
    repeat_buyers: int,
    qualifying_purchases: count,
  }),
  work: z.object({
    quote_requests: int,
    quote_requests_suspected_test: count,
    quote_requests_open: count,
    identity_reviews: int,
    identity_reviews_quote_contacts: count,
    identity_reviews_suspected_test: count,
    product_suggestions: int,
    product_suggestion_links: count,
  }),
  suspected_related_customers: count,
  data_sources: z.array(dataSourceSchema),
});
export type Dashboard = z.infer<typeof dashboardSchema>;

export function fetchDashboard(params: Query) {
  return requestJson(`${API}/dashboard/${qs(params)}`, dashboardSchema);
}

export const buyerRowSchema = z.object({
  customer_id: z.string(),
  display_name: text,
  lifecycle_stage: z.string(),
  status: z.string(),
  purchases: int,
  value: amount,
  first_purchase_date: text,
  last_purchase_date: text,
  sources: z.array(z.string()).nullable(),
});
export type BuyerRow = z.infer<typeof buyerRowSchema>;
export const buyersPageSchema = page(buyerRowSchema).extend({
  summary: z.object({
    customers: int,
    purchases: int,
    value: amount,
    buyers: int,
    repeat_buyers: int,
  }),
});
export function fetchBuyers(params: Query) {
  return requestJson(`${API}/dashboard/buyers/${qs(params)}`, buyersPageSchema);
}

export const productSaleRowSchema = z.object({
  line_key: z.string(),
  product_key: text,
  title_ar: text,
  title_en: text,
  quantity: z.number().nullable().optional(),
  unit_price: amount,
  line_total: amount,
  sale_key: z.string(),
  source_reference: text,
  channel_code: text,
  sale_date: text,
  currency: text,
  order_status: z.string(),
  payment_status: z.string(),
  is_suspected_test: z.boolean().nullable(),
});
export const productSalesPageSchema = page(productSaleRowSchema).extend({
  summary: z.object({
    lines: int,
    orders: int,
    units: int,
    value: amount,
    suspected_test_orders: count,
    currency: text,
  }),
});
export function fetchProductSales(params: Query) {
  return requestJson(`${API}/dashboard/product-sales/${qs(params)}`, productSalesPageSchema);
}

export const salesReportSchema = z.object({
  totals: totalsSchema,
  series: z.array(figuresSchema.extend({ period: z.string() })),
  by_status: z.array(
    z.object({
      financial_class: z.string(),
      order_status: z.string(),
      payment_status: z.string(),
      orders: int,
      order_value: amount,
      without_amount: count,
    }),
  ),
  by_source: z.array(figuresSchema.extend({ source: z.string() })),
  by_payment_method: z.array(
    z.object({ payment_method: z.string(), orders: int, order_value: amount }),
  ),
  excluded_test_records: int,
  undated: undatedSchema,
});
export type SalesReport = z.infer<typeof salesReportSchema>;

export function fetchSalesReport(params: Query) {
  return requestJson(`${API}/reports/sales/${qs(params)}`, salesReportSchema);
}

// --- sales and payments ----------------------------------------------------------------------
export const saleRowSchema = z.object({
  sale_key: z.string(),
  channel_code: text,
  source_system: z.string(),
  source_reference: text,
  customer_id: nullableUuid,
  customer_name: text,
  sale_at: text,
  sale_date: text,
  currency: text,
  net_amount: amount,
  order_status: z.string(),
  source_order_status: text,
  payment_status: z.string(),
  source_payment_status: text,
  is_confirmed_sale: z.boolean().nullable(),
  confirmation_decided: z.boolean().nullable(),
  financial_class: z.string(),
  collected_amount: amount,
  receivable_amount: amount,
  is_register_record: z.boolean().optional().default(false),
  /** A historical ledger return entry: shown, never counted as a purchase order (C-02). */
  is_historical_return_entry: z.boolean().optional().default(false),
  /** A former Shopify store's fulfilled order counted on the owner-approved historical basis. */
  is_historical_recognition: z.boolean().optional().default(false),
  is_suspected_test: z.boolean().optional().default(false),
  is_qualifying_purchase: z.boolean().optional().default(false),
  payment_method: text,
  is_test: z.boolean(),
  shipping_amount: amount,
  /** Removed from the website: still counted with its last recorded details. */
  removed_at_source: text.optional().default(null),
  /** Website order still on the website whose removed records need review (payment_removed, lines_mismatch). */
  source_review: text.optional().default(null),
  verified_collected_amount: amount,
  collection_basis: text.default(null),
  has_refund_record: z.boolean().optional().default(false),
  staff_verified_amount: amount.optional().default(null),
  verification_status: text.default(null),
  unverified_amount: amount.optional().default(null),
  verified_not_recorded_amount: amount.optional().default(null),
});
export type SaleRow = z.infer<typeof saleRowSchema>;
export const salesPageSchema = page(saleRowSchema).extend({ summary: figuresSchema });
export type SalesPage = z.infer<typeof salesPageSchema>;

export function fetchSales(params: Query) {
  return requestJson(`${API}/sales/${qs(params)}`, salesPageSchema);
}
export function fetchCustomerSales(customerId: string, params: Query) {
  return requestJson(`${API}/customers/${customerId}/sales/${qs(params)}`, salesPageSchema);
}

const saleLineSchema = z.looseObject({
  line_key: z.string(),
  product_key: text,
  variant_key: text,
  master_product_id: nullableUuid,
  title_ar: text,
  title_en: text,
  sku: text,
  quantity: z.number().nullable().optional(),
  unit_price: amount,
  line_total: amount,
  image_url: text,
  removed_at_source: text.optional().default(null),
  /** False for a line removed at the website while its order still exists (kept as history). */
  counts_in_product_sales: z.boolean().optional().default(true),
});
const paymentRowSchema = z.object({
  payment_key: z.string(),
  sale_key: z.string(),
  channel_code: text,
  source_system: z.string(),
  kind: z.string(),
  source_status: text,
  payment_status: z.string(),
  is_collected: z.boolean().nullable(),
  amount_basis: z.enum(["payment_record", "order_total_due"]),
  amount: amount,
  currency: text,
  method: text,
  occurred_at: text,
  occurred_date: text,
  sale_reference: text.default(null),
  collected: z.boolean().nullable().optional(),
  refund_confirmed: z.boolean().nullable().optional(),
  /** Evidence basis of a collection: gateway_verified, staff_verified, historical_ledger,
   * historical_settlement (owner-approved historical baseline), historical_acceptance
   * (accepted from a closed store's own records, owner-approved), recorded_unverified. */
  verification: text.default(null),
  needs_verification: z.boolean().nullable().optional().default(false),
});
export type PaymentRow = z.infer<typeof paymentRowSchema>;

export const saleDetailSchema = z.object({
  sale: saleRowSchema.extend({
    gross_amount: amount,
    discount_amount: amount,
    shipping_amount: amount,
    cancellation_fee: amount,
    fulfilment_stage: text,
    linked_sale_key: text,
    removed_at_source: text,
  }),
  lines: z.array(saleLineSchema),
  payments: z.array(paymentRowSchema.omit({ sale_reference: true }).loose()),
  events: z.array(
    z.object({
      event_kind: z.string(),
      value_before: text,
      value_after: text,
      actor_role: text,
      occurred_at: text,
    }),
  ),
  contact: z
    .object({
      contact_name: text,
      contact_phone: text,
      contact_email: text,
      region: text,
      city: text,
      address_line1: text,
      address_line2: text,
      country: text,
      customer_notes: text,
    })
    .loose()
    .nullable(),
  identity_review: z
    .object({
      id: z.string(),
      reason: z.string(),
      status: z.string(),
      reference_type: z.string(),
      customer_id: nullableUuid,
      created_at: text,
      resolved_at: text,
    })
    .nullable()
    .optional()
    .default(null),
  financial: z
    .lazy(() => financialSummarySchema)
    .nullable()
    .optional()
    .default(null),
  /** Historical sales only: correctable values, values as imported and the correction history. */
  history: z
    .lazy(() => historicalRecordSchema)
    .nullable()
    .optional()
    .default(null),
});
export type SaleDetail = z.infer<typeof saleDetailSchema>;

// --- historical sale corrections (API_CONTRACTS §6.4) ----------------------------------------
export const CORRECTABLE_FIELDS = [
  "invoice_number",
  "sale_date",
  "currency",
  "total_amount",
  "deduction_amount",
  "net_amount",
  "payment_status",
  "payment_method_code",
  "collection_details",
  "items_description",
] as const;
export type CorrectableField = (typeof CORRECTABLE_FIELDS)[number];

const storedValue = z.string().nullable();
const historicalRecordSchema = z.object({
  /** False until the correction log is installed: then nothing can be corrected. */
  corrections_available: z.boolean().optional().default(false),
  /** Set by the backend for users allowed to correct historical records. */
  can_correct: z.boolean().optional().default(false),
  values: z.record(z.string(), storedValue),
  date_as_recorded: text,
  date_interpretation: text,
  source_page_reference: text,
  original_values: z.record(z.string(), storedValue),
  corrections: z.array(
    z.object({
      id: z.string(),
      correction_group: z.string(),
      field: z.string(),
      previous_value: storedValue,
      new_value: storedValue,
      reason: z.string(),
      evidence_reference: z.string(),
      actor_name: z.string(),
      created_at: text,
    }),
  ),
  options: z.object({
    payment_status: z.array(z.string()),
    payment_method_code: z.array(z.string()),
  }),
});
export type HistoricalRecord = z.infer<typeof historicalRecordSchema>;

export interface HistoricalCorrectionInput {
  /** Field → new value; null records the value as unknown. */
  changes: Partial<Record<CorrectableField, string | null>>;
  /** Field → the value the employee saw: a different stored value is a conflict. */
  expected: Partial<Record<CorrectableField, string | null>>;
  reason: string;
  evidence_reference: string;
}

export function submitHistoricalCorrection(saleKey: string, input: HistoricalCorrectionInput) {
  return requestJson(
    `${API}/sales/${encodeURIComponent(saleKey)}/corrections/`,
    z.object({ correction_group: z.string(), changed: z.array(z.string()) }).loose(),
    { method: "POST", json: input },
  );
}

// --- order financial summary and staff financial actions (API_CONTRACTS §6.3) ----------------
export const FINANCIAL_ACTIONS = [
  "confirm_delivery_and_collection",
  "confirm_collection",
  "confirm_manual_refund",
] as const;
export type FinancialActionName = (typeof FINANCIAL_ACTIONS)[number];

const actionStateSchema = z.object({
  eligible: z.boolean(),
  reason: text,
  max_amount: amount,
  /** True only when the website's financial API is connected and the order is eligible. */
  available: z.boolean(),
  unavailable_reason: text,
});
export type ActionState = z.infer<typeof actionStateSchema>;

const personSchema = z.object({ id: z.string(), full_name: z.string() });

/** One staff cash-collection verification (D-A): permanent, voided rather than deleted. */
export const collectionVerificationSchema = z.object({
  id: z.string(),
  amount: amount,
  currency: text,
  collected_at: z.string(),
  collected_by: personSchema.nullable(),
  collector_name: text,
  reference: z.string(),
  note: text,
  recorded_by: personSchema.nullable(),
  recorded_at: z.string(),
  replaces_id: text,
  voided: z.boolean(),
  voided_at: text,
  voided_by: personSchema.nullable(),
  void_reason: text,
});
export type CollectionVerification = z.infer<typeof collectionVerificationSchema>;

const collectionVerificationStateSchema = z.object({
  available: z.boolean(),
  /** Staff verification applies: cash on delivery, or a manual payment of a closed store. */
  applies: z.boolean(),
  /** `cash_on_delivery` or `closed_store_manual_payment` (SH-16); null when it does not apply. */
  basis: text.optional().default(null),
  eligible: z.boolean(),
  reason: text,
  max_amount: amount,
  expected_verified_amount: amount,
  records: z.array(collectionVerificationSchema),
  /** Set by the server for staff allowed to verify. */
  can_verify: z.boolean(),
});
export type CollectionVerificationState = z.infer<typeof collectionVerificationStateSchema>;

const financialSummarySchema = z.object({
  order_amount: amount,
  currency: text,
  financial_class: text,
  order_status: text,
  source_order_status: text,
  payment_method: text,
  payment_status: text,
  source_payment_status: text,
  recorded_paid_amount: amount,
  paid_without_verified_amount: z.boolean().optional().default(false),
  verified_collected_amount: amount,
  gateway_verified_amount: amount.optional().default(null),
  staff_verified_amount: amount.optional().default(null),
  /** Recorded money accepted from a closed store's own records (never verified). */
  accepted_amount: amount.optional().default(null),
  verification_status: text.default(null),
  unverified_amount: amount.optional().default(null),
  verified_not_recorded_amount: amount.optional().default(null),
  collection_basis: text.default(null),
  outstanding_amount: amount,
  refunded_amount: amount,
  refund_status: z.string(),
  manual_refundable_amount: amount,
  payments_to_verify: count,
  is_suspected_test: z.boolean().optional().default(false),
  integration_available: z.boolean(),
  collection_methods: z.array(z.string()),
  refund_methods: z.array(z.string()),
  /** Absent (null) for users without the confirmation permission. */
  actions: z.record(z.string(), actionStateSchema).nullable().optional().default(null),
  collection_verification: collectionVerificationStateSchema.nullable().optional().default(null),
});
export type FinancialSummary = z.infer<typeof financialSummarySchema>;

export interface CollectionVerificationInput {
  request_key: string;
  amount: string;
  /** UTC instant (entered in Cairo time). */
  collected_at: string;
  collected_by_id: string | null;
  collector_name: string;
  reference: string;
  note: string;
}

export function submitCollectionVerification(
  saleKey: string,
  input: CollectionVerificationInput & { expected_verified_amount: string | null },
) {
  return requestJson(
    `${API}/sales/${encodeURIComponent(saleKey)}/collection-verifications/`,
    z.object({ verification: collectionVerificationSchema, created: z.boolean() }).loose(),
    { method: "POST", json: input },
  );
}

export function correctCollectionVerification(
  saleKey: string,
  verificationId: string,
  input: { reason: string; replacement: CollectionVerificationInput | null },
) {
  return requestJson(
    `${API}/sales/${encodeURIComponent(saleKey)}/collection-verifications/${verificationId}/correct/`,
    z.object({ voided: collectionVerificationSchema }).loose(),
    { method: "POST", json: input },
  );
}

export function fetchCollectionStaff() {
  return requestJson(`${API}/collection-staff/`, z.object({ employees: z.array(personSchema) }));
}

export interface FinancialActionInput {
  idempotency_key: string;
  amount: string;
  occurred_on: string;
  method: string;
  reference: string;
  note: string;
}

export function submitFinancialAction(
  saleKey: string,
  action: FinancialActionName,
  input: FinancialActionInput,
) {
  return requestJson(
    `${API}/sales/${encodeURIComponent(saleKey)}/financial-actions/${action}/`,
    z.object({ status: z.literal("accepted_by_website"), website_reference: z.string() }).loose(),
    { method: "POST", json: input },
  );
}

export function fetchSale(saleKey: string) {
  return requestJson(`${API}/sales/${encodeURIComponent(saleKey)}/`, saleDetailSchema);
}

export const paymentsPageSchema = page(paymentRowSchema).extend({
  summary: paymentFiguresSchema,
  /** Every record matching the filter (refunds negative), not only the page. */
  list_totals: z.object({ records: int, amount: amount, without_amount: count }).optional(),
});
export type PaymentsPage = z.infer<typeof paymentsPageSchema>;
export function fetchPayments(params: Query) {
  return requestJson(`${API}/payments/${qs(params)}`, paymentsPageSchema);
}

/** One payment record with its order and the order's other payment records (record drawer). */
export const paymentDetailSchema = z.object({
  payment: paymentRowSchema.omit({ sale_reference: true }).extend({
    reference: text,
    is_test: z.boolean().nullable().optional(),
    removed_at_source: text,
  }),
  sale: z
    .object({
      sale_key: z.string(),
      source_reference: text,
      channel_code: text,
      source_system: z.string(),
      customer_id: nullableUuid,
      customer_name: text,
      sale_date: text,
      currency: text,
      net_amount: amount,
      order_status: text,
      payment_status: text,
      payment_method: text,
      financial_class: text,
      collected_amount: amount,
      verified_collected_amount: amount,
      receivable_amount: amount,
      collection_basis: text,
      has_refund_record: z.boolean().nullable().optional(),
      is_suspected_test: z.boolean().nullable().optional(),
      is_test: z.boolean().nullable().optional(),
    })
    .nullable(),
  related_payments: z.array(paymentRowSchema.omit({ sale_reference: true })),
});
export type PaymentDetail = z.infer<typeof paymentDetailSchema>;
export function fetchPayment(paymentKey: string) {
  return requestJson(`${API}/payments/${encodeURIComponent(paymentKey)}/`, paymentDetailSchema);
}

// --- customers -------------------------------------------------------------------------------
export const customerRowSchema = z.object({
  customer_id: z.string(),
  customer_type: z.string(),
  display_name: text,
  status: z.string(),
  lifecycle_stage: z.string(),
  source_system: z.string(),
  primary_phone: text,
  channel_codes: z.array(z.string()).nullable(),
  /** Each linked website account separately, with its status as the website records it. */
  website_accounts: z
    .array(z.object({ channel: z.string(), status: z.string() }))
    .nullable()
    .optional()
    .default([]),
  sales: z.number().optional(),
  historical_sales: z.number().optional(),
  register_records: z.number().optional(),
  confirmed_sales_value: amount,
  last_sale_date: text,
  created_at: z.string(),
});
export type CustomerRow = z.infer<typeof customerRowSchema>;

export function fetchCustomers(params: Query) {
  return requestJson(`${API}/customers/${qs(params)}`, page(customerRowSchema));
}

export const customerProfileSchema = z.object({
  customer: z.object({
    id: z.string(),
    customer_type: z.string(),
    full_name: z.string(),
    organization_name: z.string(),
    preferred_language: z.string(),
    status: z.string(),
    lifecycle_stage: z.string(),
    source_system: z.string(),
    version: int,
    created_at: z.string(),
    /** Set when this customer was merged into another one (status `merged`). */
    merged_into_id: nullableUuid,
    merged_into_name: text,
  }),
  /** Merges involving this customer (as merged or surviving customer), newest first. */
  merges: z
    .array(z.lazy(() => mergeRecordSchema))
    .optional()
    .default([]),
  /** Conversations and messages with this customer (communication platforms; none recorded yet). */
  interactions: z
    .array(z.lazy(() => interactionSchema))
    .optional()
    .default([]),
  contacts: z.array(
    z.object({
      id: z.string(),
      kind: z.string(),
      value: z.string(),
      label: z.string(),
      is_primary: z.boolean(),
      verified: z.boolean(),
      source_system: z.string(),
    }),
  ),
  addresses: z.array(
    z.looseObject({
      id: z.string(),
      recipient_name: z.string(),
      country_code: z.string(),
      region: z.string(),
      city: z.string(),
      district: z.string(),
      street_line1: z.string(),
      street_line2: z.string(),
      is_default: z.boolean(),
    }),
  ),
  channel_identities: z.array(
    z.object({
      channel_code: z.string(),
      reference_type: z.string(),
      external_id: z.string(),
      linked_at: z.string(),
    }),
  ),
  channel_activity: z.array(
    z.object({
      channel_code: z.string(),
      first_activity_at: text,
      last_activity_at: text,
      orders: int,
      quote_requests: int,
      confirmed_sales_value: amount,
    }),
  ),
  summary: z.looseObject({
    orders: int,
    confirmed_sales: int,
    returns: int,
    cancelled: int,
    order_value: amount,
    confirmed_sales_value: amount,
    receivables_value: amount,
    register_records: count,
    payment_unknown: count,
    not_paid: count,
    currency: text,
    first_sale_date: text,
    last_sale_date: text,
    /** Channel the figures cover (null: every channel and historical sales). */
    channel: text,
    /** With sales access only: the dashboard figures of this customer (API_CONTRACTS §6.4). */
    completed_collected_value: amount,
    completed_collected_verified_value: amount,
    completed_collected_ledger_value: amount,
    completed_collected_settlement_value: amount,
    completed_collected_acceptance_value: amount.optional().default(null),
    completed_collected_unverified_value: amount,
    returns_value: amount,
    cancelled_value: amount,
    collection_rate: text,
    gross_collections: count,
    gross_collections_value: amount,
    confirmed_refunds: count,
    confirmed_refunds_value: amount,
    net_collections_value: amount,
    payments_to_verify: count,
    returned_without_refund_record: count,
    incomplete,
  }),
  lifecycle_check: z
    .object({
      qualifying_purchases: int,
      website_qualifying_purchases: int,
      supported_stage: text,
      consistent: z.boolean(),
      pending_stage: text,
      automatic_updates_active: z.boolean(),
    })
    .partial()
    .optional(),
  test_review_evidence: z.array(z.string()).optional(),
});
export type CustomerProfile = z.infer<typeof customerProfileSchema>;

export function fetchCustomer(customerId: string, params: Query = {}) {
  return requestJson(`${API}/customers/${customerId}/${qs(params)}`, customerProfileSchema);
}

export const timelineRowSchema = z.object({
  occurred_at: text,
  entry_type: z.string(),
  channel_code: text,
  source_system: text,
  entry_key: z.string(),
  status: text,
  amount: amount,
  financial_class: text,
  is_test: z.boolean().nullable(),
});
export function fetchTimeline(customerId: string, params: Query) {
  return requestJson(
    `${API}/customers/${customerId}/timeline/${qs(params)}`,
    page(timelineRowSchema),
  );
}

export interface NewCustomer {
  idempotency_key: string;
  customer_type: "individual" | "business";
  full_name: string;
  organization_name: string;
  preferred_language: "" | "ar" | "en";
  phone: string;
  email: string;
}
export function createCustomer(input: NewCustomer) {
  return requestJson(
    `${API}/customers/`,
    z.object({ customer_id: z.string(), created: z.boolean() }),
    { method: "POST", json: input },
  );
}
export function updateCustomer(customerId: string, input: Record<string, unknown>) {
  return requestJson(`${API}/customers/${customerId}/`, z.object({ version: int }), {
    method: "PATCH",
    json: input,
  });
}
export function addContact(
  customerId: string,
  input: { kind: "phone" | "email"; value: string; make_primary: boolean },
) {
  return requestJson(
    `${API}/customers/${customerId}/contacts/`,
    z.object({ contact_id: z.string() }),
    {
      method: "POST",
      json: input,
    },
  );
}

// --- website accounts (CRM → website requests, B040 D2; API_CONTRACTS §6.6) -------------------
const websiteRequestSchema = z.object({
  id: z.string(),
  channel: z.string(),
  operation: z.string(),
  status: z.string(),
  fields: z.array(z.string()),
  attempts: int,
  last_error_code: z.string(),
  created_at: z.string(),
  sent_at: z.string().nullable(),
  confirmed_at: z.string().nullable(),
});
export type WebsiteRequest = z.infer<typeof websiteRequestSchema>;
const websiteAccountsSchema = z.object({
  channels: z.array(
    z.object({
      channel: z.string(),
      accounts_supported: z.boolean(),
      accounts: z
        .array(z.object({ status: z.string(), linked_at: text, removed_at: text }))
        .optional()
        .default([]),
      linked: z.boolean().optional().default(false),
      can_invite: z.boolean().optional().default(false),
      can_send_update: z.boolean().optional().default(false),
      delivery_available: z.boolean().optional().default(false),
      requests: z.array(websiteRequestSchema).optional().default([]),
    }),
  ),
});
export function fetchWebsiteAccounts(customerId: string) {
  return requestJson(`${API}/customers/${customerId}/website-accounts/`, websiteAccountsSchema);
}
export function requestWebsiteAccount(
  customerId: string,
  input: { channel: string; action: "invite" | "update" },
) {
  return requestJson(
    `${API}/customers/${customerId}/website-accounts/`,
    z.object({ request: websiteRequestSchema, created: z.boolean() }),
    { method: "POST", json: input },
  );
}
export function cancelWebsiteRequest(customerId: string, requestId: string) {
  return requestJson(
    `${API}/customers/${customerId}/website-accounts/${requestId}/cancel/`,
    z.object({ request: websiteRequestSchema }),
    { method: "POST", json: {} },
  );
}

// --- catalogue -------------------------------------------------------------------------------
export const productRowSchema = z.object({
  product_key: z.string(),
  channel_code: z.string(),
  name_ar: text,
  name_en: text,
  category: text,
  product_type: text,
  collection: text,
  is_set: z.boolean().nullable(),
  piece_count: z.number().nullable(),
  product_code: text,
  status: z.string(),
  price_currency: text,
  price_min: amount,
  price_max: amount,
  price_on_request: z.boolean().nullable(),
  availability_state: z.string(),
  available_qty: z.number().nullable(),
  variants: z.number().nullable(),
  master_product_id: nullableUuid,
  image_url: text,
});
export type ProductRow = z.infer<typeof productRowSchema>;

export function fetchProducts(params: Query) {
  return requestJson(
    `${API}/products/${qs(params)}`,
    page(productRowSchema).extend({ facets: z.array(z.object({ value: z.string(), n: int })) }),
  );
}

const mediaSchema = z.object({
  media_key: z.string(),
  variant_key: text,
  media_kind: z.string(),
  media_role: text,
  url: text,
  storage_provider: z.string(),
  position: z.number().nullable(),
  alt: text,
  material_preset: text,
});
export type Media = z.infer<typeof mediaSchema>;

const listingSchema = z.object({
  product_key: z.string(),
  channel_code: z.string().optional(),
  name_ar: text,
  name_en: text,
  price_min: amount,
  price_max: amount,
  status: text,
  image_url: text,
});

export const productDetailSchema = z.object({
  product: productRowSchema.extend({
    source_pk: z.string(),
    handle: text,
    specifications: z.unknown().nullable(),
    source_status: text,
    is_purchasable: z.boolean().nullable(),
    is_personalizable: z.boolean().nullable(),
    source_updated_at: text,
    synced_at: text,
  }),
  detail: z
    .looseObject({
      subtitle_ar: text,
      subtitle_en: text,
      short_description_ar: text,
      short_description_en: text,
      description_ar: text,
      description_en: text,
      materials_ar: text,
      materials_en: text,
      dimensions_ar: text,
      dimensions_en: text,
      care_ar: text,
      care_en: text,
      length_cm: amount,
      width_cm: amount,
      height_cm: amount,
      diameter_cm: amount,
      shape: text,
      tags: z.array(z.unknown()).nullable(),
    })
    .nullable(),
  variants: z.array(
    z.looseObject({
      variant_key: z.string(),
      options: z.unknown().nullable(),
      sku: text,
      price: amount,
      availability_state: text,
      available_qty: z.number().nullable(),
      name_ar: text,
      name_en: text,
      swatch_hex: text,
    }),
  ),
  media: z.array(mediaSchema),
  components: z.array(
    listingSchema.extend({
      variant_key: text,
      quantity: z.number().nullable(),
      sort_order: z.number().nullable(),
    }),
  ),
  part_of_sets: z.array(
    z.object({
      product_key: z.string(),
      name_ar: text,
      name_en: text,
      quantity: z.number().nullable(),
    }),
  ),
  master: z
    .object({
      id: z.string(),
      kind: z.string(),
      name_ar: z.string(),
      name_en: z.string(),
      product_code: text,
      status: z.string(),
      listings: z.array(listingSchema),
    })
    .nullable(),
  suggestions: z.array(
    z.object({
      link_id: z.string(),
      master_product_id: z.string(),
      match_score: amount,
      name_ar: z.string(),
      name_en: z.string(),
    }),
  ),
  /** Product 360 figures (sales access only): confirmed sales, test records excluded. */
  sales: z
    .object({
      units: int,
      value: amount,
      orders: int,
      buyers: count,
      unidentified_orders: count,
      suspected_test_orders: count,
      lines_without_quantity: count,
      lines_without_value: count,
      currency: text,
      mixed_currency: z.boolean().nullable().optional(),
      first_sale_date: text,
      last_sale_date: text,
      all_orders: count,
    })
    .optional(),
  quote_requests: int.optional(),
});
export type ProductDetail = z.infer<typeof productDetailSchema>;

export function fetchProduct(productKey: string) {
  return requestJson(`${API}/products/${encodeURIComponent(productKey)}/`, productDetailSchema);
}

export function linkProductToNewMaster(
  productKey: string,
  input: { kind: string; name_ar: string; name_en: string; product_code?: string },
) {
  return requestJson(
    `${API}/products/${encodeURIComponent(productKey)}/link/`,
    z.object({ master_product_id: z.string() }),
    { method: "POST", json: input },
  );
}

export const catalogueRowSchema = z.object({
  catalogue_key: z.string(),
  master_product_id: nullableUuid,
  is_master: z.boolean(),
  kind: z.string(),
  name_ar: text,
  name_en: text,
  product_code: text,
  channel_codes: z.array(z.string()).nullable(),
  listings: int,
  price_min: amount,
  price_max: amount,
});
export type CatalogueRow = z.infer<typeof catalogueRowSchema>;

export function fetchCatalogue(params: Query) {
  return requestJson(`${API}/catalogue/${qs(params)}`, page(catalogueRowSchema));
}

// --- quotation requests, opportunities -------------------------------------------------------
export const quoteRowSchema = z.object({
  quote_key: z.string(),
  channel_code: z.string(),
  source_reference: text,
  source_status: text,
  request_kind: text,
  customer_id: nullableUuid,
  customer_name: text,
  opportunity_id: nullableUuid,
  product_key: text,
  product_name_ar: text,
  product_name_en: text,
  quantity: z.number().nullable(),
  confidential: z.boolean().nullable(),
  requested_at: text,
  is_test: z.boolean(),
  awaiting_assignment: z.boolean(),
  /** The employee following up the request (D-C); null while awaiting assignment. */
  assignment: z
    .object({
      opportunity_id: z.string(),
      owner: personSchema,
      status: z.string(),
      follow_up_due_at: text,
      follow_up_done_at: text,
    })
    .nullable()
    .optional()
    .default(null),
});
export type QuoteRow = z.infer<typeof quoteRowSchema>;
export type QuoteAssignmentState = NonNullable<QuoteRow["assignment"]>;

export function fetchQuotes(params: Query) {
  return requestJson(
    `${API}/quotes/${qs(params)}`,
    page(quoteRowSchema).extend({ can_assign: z.boolean().optional().default(false) }),
  );
}

export interface QuoteAssignmentInput {
  owner_id: string;
  /** UTC instant (entered in Cairo time). */
  due_at: string;
  /** The owner the screen showed (null: awaiting assignment). */
  expected_owner_id: string | null;
  reason: string;
}

export function assignQuote(quoteKey: string, input: QuoteAssignmentInput) {
  return requestJson(
    `${API}/quotes/${encodeURIComponent(quoteKey)}/assign/`,
    z.object({ assignment: quoteRowSchema.shape.assignment }),
    { method: "POST", json: input },
  );
}

export const quoteDetailSchema = quoteRowSchema.omit({ awaiting_assignment: true }).extend({
  detail: z
    .looseObject({
      contact_name: text,
      contact_phone: text,
      contact_email: text,
      organization: text,
      country: text,
      message: text,
      request_details: z.unknown().nullable(),
      personalization: z.unknown().nullable(),
      finish_name_ar: text,
      finish_name_en: text,
      language: text,
    })
    .nullable(),
  identity_review: z.object({ id: z.string(), reason: z.string(), status: z.string() }).nullable(),
  can_assign: z.boolean().optional().default(false),
});
export type QuoteDetail = z.infer<typeof quoteDetailSchema>;

export function fetchQuote(quoteKey: string) {
  return requestJson(`${API}/quotes/${encodeURIComponent(quoteKey)}/`, quoteDetailSchema);
}

export const opportunityRowSchema = z.object({
  id: z.string(),
  kind: z.string(),
  status: z.string(),
  source_channel: z.string(),
  channel_code: text,
  customer_id: nullableUuid,
  customer_name: text,
  interest_summary: z.string(),
  follow_up_due_at: text,
  follow_up_done_at: text.default(null),
  created_at: z.string(),
});
export type OpportunityRow = z.infer<typeof opportunityRowSchema>;
export function fetchOpportunities(params: Query) {
  return requestJson(`${API}/opportunities/${qs(params)}`, page(opportunityRowSchema));
}

/** One opportunity with its quotation requests and the call it was captured in. */
export const opportunityDetailSchema = opportunityRowSchema.extend({
  registration: text,
  contact_name: text,
  closed_at: text,
  updated_at: text,
  is_test: z.boolean(),
  owner_name: text,
  created_by_name: text,
  origin_call_id: nullableUuid,
  /** Pipeline fields (sales desk); absent from older responses. */
  stage: text,
  estimated_value: amount,
  lost_reason: text,
  close_note: text,
  quote_requests: z.array(
    z.object({
      quote_key: z.string(),
      channel_code: z.string(),
      source_reference: text,
      source_status: text,
      requested_at: text,
      product_key: text,
      product_name_ar: text,
      product_name_en: text,
      quantity: z.number().nullable(),
      is_test: z.boolean(),
    }),
  ),
  origin_call: z
    .object({
      id: z.string(),
      direction: z.string(),
      status: z.string(),
      started_at: text,
      agent_name: text,
      outcome: text,
      note: text,
      recorded_at: text,
    })
    .nullable(),
});
export type OpportunityDetail = z.infer<typeof opportunityDetailSchema>;
export function fetchOpportunity(opportunityId: string) {
  return requestJson(`${API}/opportunities/${opportunityId}/`, opportunityDetailSchema);
}

// --- reviews ---------------------------------------------------------------------------------
export const identityReviewSchema = z.object({
  id: z.string(),
  /** The record is already captured and linked (a suspected-test flag): confirm or clear it. */
  linked_customer_id: nullableUuid,
  linked_customer_name: text,
  channel_code: z.string(),
  reference_type: z.string(),
  external_id: z.string(),
  reason: z.string(),
  status: z.string(),
  customer_id: nullableUuid,
  created_at: z.string(),
  evidence: z.looseObject({ signals: z.array(z.string()).optional() }).nullable(),
  record: z
    .looseObject({
      name: text,
      phone: text,
      email: text,
      occurred_at: text,
      sale_key: text,
      quote_key: text,
      net_amount: amount,
      order_status: text,
    })
    .nullable(),
  candidate_customers: z.array(
    z.object({
      customer_id: z.string(),
      display_name: text,
      primary_phone: text,
      lifecycle_stage: z.string(),
    }),
  ),
  /** Existing customers sharing this record's phone or e-mail (reviewed together, never linked). */
  related_customers: z
    .array(
      z.object({
        customer_id: z.string(),
        display_name: text,
        primary_phone: text,
        lifecycle_stage: z.string(),
        shared: z.array(z.string()),
      }),
    )
    .optional()
    .default([]),
});
export type IdentityReview = z.infer<typeof identityReviewSchema>;

export function fetchIdentityReviews(params: Query) {
  return requestJson(`${API}/review/identities/${qs(params)}`, page(identityReviewSchema));
}
const reviewResult = z.object({ id: z.string(), status: z.string(), customer_id: nullableUuid });
export function linkReview(id: string, customerId: string) {
  return requestJson(`${API}/review/identities/${id}/link/`, reviewResult, {
    method: "POST",
    json: { customer_id: customerId },
  });
}
export function createFromReview(id: string) {
  return requestJson(`${API}/review/identities/${id}/create/`, reviewResult, {
    method: "POST",
    json: {},
  });
}
/** Dismiss an identity review; a reason is required and kept in the audit trail. */
export function dismissReview(id: string, markTest: boolean, reason: string) {
  return requestJson(`${API}/review/identities/${id}/dismiss/`, reviewResult, {
    method: "POST",
    json: { mark_test: markTest, reason },
  });
}

export const productSuggestionSchema = z.object({
  master_product_id: z.string(),
  kind: z.string(),
  name_ar: z.string(),
  name_en: z.string(),
  status: z.string(),
  links: z.array(
    z.object({
      link_id: z.string(),
      channel_code: z.string(),
      source_product_pk: z.string(),
      link_status: z.string(),
      match_score: amount,
      match_evidence: z.looseObject({ signals: z.array(z.string()).optional() }).nullable(),
      product_key: text,
      name_ar: text,
      name_en: text,
      price_min: amount,
      price_max: amount,
      status: text,
      is_set: z.boolean().nullable(),
      piece_count: z.number().nullable(),
      image_url: text,
    }),
  ),
});
export type ProductSuggestion = z.infer<typeof productSuggestionSchema>;

export function fetchProductSuggestions(params: Query) {
  return requestJson(`${API}/review/products/${qs(params)}`, page(productSuggestionSchema));
}
export function decideSuggestion(masterId: string, confirm: boolean) {
  return requestJson(
    `${API}/review/products/${masterId}/decide/`,
    z.object({ decided_links: int }),
    {
      method: "POST",
      json: { confirm },
    },
  );
}

export const testRecordSchema = z.object({
  id: z.string(),
  channel_code: z.string(),
  entity: z.string(),
  source_pk: z.string(),
  status: z.string(),
  reason: z.string(),
  created_at: z.string(),
  withdrawn_at: text,
});
export function fetchTestRecords(params: Query) {
  return requestJson(`${API}/review/test-records/${qs(params)}`, page(testRecordSchema));
}
export function markTestRecord(input: {
  channel: string;
  entity: string;
  source_pk: string;
  reason: string;
}) {
  return requestJson(
    `${API}/review/test-records/`,
    z.object({ id: z.string(), status: z.string() }),
    {
      method: "POST",
      json: input,
    },
  );
}
export function withdrawTestRecord(id: string) {
  return requestJson(
    `${API}/review/test-records/${id}/withdraw/`,
    z.object({ id: z.string(), status: z.string() }),
    {
      method: "POST",
      json: {},
    },
  );
}

export const heldRowSchema = z.object({
  id: int,
  file_name: z.string(),
  sheet_name: z.string(),
  row_number: int,
  row_kind: z.string(),
  resolution_reason: z.string(),
  issues: z.array(z.unknown()).nullable(),
  sale_date: text,
  invoice_number: text,
  customer_name: text,
  phone_original: text,
  net_amount: text,
  payment_status: text,
});
export function fetchHeldRows(params: Query) {
  return requestJson(
    `${API}/review/historical/${qs(params)}`,
    page(heldRowSchema).extend({ reasons: z.array(z.object({ reason: z.string(), n: int })) }),
  );
}

// --- customer management (2026-12-18) -----------------------------------------------------------
export function removeContact(customerId: string, contactId: string) {
  return requestJson(
    `${API}/customers/${customerId}/contacts/${contactId}/remove/`,
    z.object({ removed: z.boolean(), primary_contact_id: z.string().nullable() }),
    { method: "POST", json: {} },
  );
}

export function setPrimaryContact(customerId: string, contactId: string) {
  return requestJson(
    `${API}/customers/${customerId}/contacts/${contactId}/primary/`,
    z.object({ primary_contact_id: z.string() }),
    { method: "POST", json: {} },
  );
}

/** Archive or restore with the version the screen showed and a required reason. */
export function changeCustomerStatus(
  customerId: string,
  action: "archive" | "restore",
  input: { expected_version: number; reason: string },
) {
  return requestJson(`${API}/customers/${customerId}/${action}/`, z.object({ version: int }), {
    method: "POST",
    json: input,
  });
}

export const customerNoteSchema = z.object({
  id: z.string(),
  body: z.string(),
  author: z.object({ id: z.string(), full_name: z.string() }),
  created_at: z.string(),
  can_withdraw: z.boolean(),
});
export type CustomerNote = z.infer<typeof customerNoteSchema>;

export function fetchCustomerNotes(customerId: string, page: number) {
  return requestJson(
    `${API}/customers/${customerId}/notes/?page=${page}&page_size=10`,
    z.object({
      available: z.boolean(),
      count: int,
      page: int,
      page_size: int,
      results: z.array(customerNoteSchema),
    }),
  );
}

export function addCustomerNote(customerId: string, body: string, requestKey: string) {
  return requestJson(`${API}/customers/${customerId}/notes/`, customerNoteSchema, {
    method: "POST",
    json: { body, request_key: requestKey },
  });
}

export function withdrawCustomerNote(customerId: string, noteId: string, reason: string) {
  return requestJson(
    `${API}/customers/${customerId}/notes/${noteId}/withdraw/`,
    z.object({ id: z.string(), withdrawn: z.boolean() }),
    { method: "POST", json: { reason } },
  );
}

export const historyEntrySchema = z.object({
  kind: z.enum(["change", "lifecycle", "staff"]),
  entry_id: z.string(),
  occurred_at: z.string(),
  entity: z.string(),
  action: z.string(),
  operation: z.string(),
  changed_fields: z.array(z.string()).catch([]),
  source_system: z.string().nullable(),
  actor_reference: z.string().nullable(),
  actor_name: z.string().nullable(),
  from_stage: z.string().nullable(),
  to_stage: z.string().nullable(),
  reason: z.string().nullable(),
});
export type HistoryEntry = z.infer<typeof historyEntrySchema>;

export function fetchCustomerHistory(customerId: string, pageNumber: number) {
  return requestJson(
    `${API}/customers/${customerId}/history/?page=${pageNumber}&page_size=15`,
    page(historyEntrySchema),
  );
}

// --- customer merge (Super Admin) and interactions -----------------------------------------------
export const mergeRecordSchema = z.object({
  id: z.string(),
  source_customer_id: z.string(),
  target_customer_id: z.string(),
  source_name: text,
  target_name: text,
  reason: z.string(),
  actor_reference: text,
  merged_at: z.string(),
  reversed_at: z.string().nullish(),
  reversal_reason: text.optional(),
});
export type MergeRecord = z.infer<typeof mergeRecordSchema>;

const reversalSideSchema = z.object({
  id: z.string(),
  display_name: text,
  status: z.string(),
  lifecycle_stage: z.string(),
  version: int,
});
export const mergeReversalPreviewSchema = z.object({
  source: reversalSideSchema,
  target: reversalSideSchema,
  restores: z.record(z.string(), int),
  not_restored: z.record(z.string(), int),
  links_added_after_merge: int,
  stage_reverts: z.boolean(),
  blockers: z.array(z.string()),
  warnings: z.array(z.string()),
});
export type MergeReversalPreview = z.infer<typeof mergeReversalPreviewSchema>;

/** Preview reversing an earlier merge (what returns to the restored customer). */
export function fetchMergeReversalPreview(mergeId: string) {
  return requestJson(`${API}/merges/${mergeId}/reversal/preview/`, mergeReversalPreviewSchema);
}

export function reverseMerge(
  mergeId: string,
  input: { source_version: number; target_version: number; reason: string },
) {
  return requestJson(
    `${API}/merges/${mergeId}/reversal/`,
    z.object({ reversal_id: z.string(), restored_customer_id: z.string() }).passthrough(),
    { method: "POST", json: input },
  );
}

export const interactionSchema = z.object({
  id: z.string(),
  channel: z.string(),
  direction: z.string(),
  platform_system: text,
  occurred_at: z.string(),
  summary: text,
});
export type Interaction = z.infer<typeof interactionSchema>;

const mergeSideSchema = z.object({
  id: z.string(),
  display_name: text,
  customer_type: z.string(),
  status: z.string(),
  lifecycle_stage: z.string(),
  version: int,
  source_system: z.string(),
  created_at: z.string(),
  primary_phone: text,
  primary_email: text,
  relationships: z.record(z.string(), int),
});
export const mergePreviewSchema = z.object({
  source: mergeSideSchema,
  target: mergeSideSchema,
  shared_contacts: z.record(z.string(), int),
  website_account_overlap: z.array(z.string()),
  resulting_stage: z.string(),
  blockers: z.array(z.string()),
  warnings: z.array(z.string()),
});
export type MergePreview = z.infer<typeof mergePreviewSchema>;

/** Preview merging `mergeId` into `keepId` (the customer kept). */
export function fetchMergePreview(keepId: string, mergeId: string) {
  return requestJson(
    `${API}/customers/${keepId}/merge/preview/${qs({ merge: mergeId })}`,
    mergePreviewSchema,
  );
}

export function mergeCustomers(
  keepId: string,
  input: { merge: string; merge_version: number; keep_version: number; reason: string },
) {
  return requestJson(
    `${API}/customers/${keepId}/merge/`,
    z.object({
      merge_id: z.string(),
      surviving_customer_id: z.string(),
      merged_customer_id: z.string(),
    }),
    { method: "POST", json: input },
  );
}

// --- acceptance-test cleanup (B042 final decision; B044 screen) ---------------------------------
/** Reason limits of a cleanup or restore (backend UAT_REASON_MIN / UAT_REASON_MAX). */
export const UAT_REASON_MIN = 10;
export const UAT_REASON_MAX = 500;

export type UatRecordKind = "sale" | "quote_request" | "customer";
export interface UatRecordRef {
  kind: UatRecordKind;
  key: string;
}

const uatIssueSchema = z.object({ kind: z.string(), key: z.string(), code: z.string() });
export type UatIssue = z.infer<typeof uatIssueSchema>;

export const uatPreviewSchema = z.object({
  records: z.array(
    z.looseObject({
      kind: z.string(),
      key: z.string(),
      source_system: text,
      financial_class: text,
      net_amount: amount,
      collected_amount: amount,
      currency: text,
      customer_id: nullableUuid,
      has_opportunity: z.boolean().optional(),
      status: text,
      lifecycle_stage: text,
      unselected_sales: z.number().optional(),
      unselected_quote_requests: z.number().optional(),
      engagement_history: z.record(z.string(), z.number()).optional(),
    }),
  ),
  blockers: z.array(uatIssueSchema),
  warnings: z.array(uatIssueSchema),
  impact: z.object({
    sales: int,
    order_value: amount,
    confirmed_sales: int,
    confirmed_sales_value: amount,
    collected_value: amount,
    receivables_value: amount,
    purchases: int,
    quote_requests: int,
    customers: int,
  }),
  confirmation_token: z.string(),
});
export type UatPreview = z.infer<typeof uatPreviewSchema>;

export const uatBatchSchema = z.object({
  batch_id: z.string(),
  cleaned_at: z.string(),
  reason: z.string(),
  sales: int,
  quote_requests: int,
  customers: int,
  restored: z.boolean(),
});
export type UatBatch = z.infer<typeof uatBatchSchema>;

/** Cleanup batches, newest first (empty until the cleanup is installed). */
export function fetchUatBatches() {
  return requestJson(`${API}/uat-cleanup/`, z.object({ results: z.array(uatBatchSchema) }));
}

/** Read-only check of an explicit selection: blockers, warnings, impact and confirmation token. */
export function previewUatCleanup(records: UatRecordRef[]) {
  return requestJson(`${API}/uat-cleanup/preview/`, uatPreviewSchema, {
    method: "POST",
    json: { records },
  });
}

/** Remove the previewed selection from the business figures (nothing is deleted). */
export function applyUatCleanup(input: {
  records: UatRecordRef[];
  reason: string;
  confirmation_token: string;
}) {
  return requestJson(`${API}/uat-cleanup/`, z.looseObject({ batch_id: z.string(), records: int }), {
    method: "POST",
    json: input,
  });
}

/** Bring one cleanup batch back into the business figures (reason required). */
export function restoreUatBatch(batchId: string, reason: string) {
  return requestJson(
    `${API}/uat-cleanup/${batchId}/restore/`,
    z.looseObject({ batch_id: z.string(), records: int }),
    { method: "POST", json: { reason } },
  );
}
