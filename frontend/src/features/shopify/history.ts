/**
 * Historical data of closed Shopify stores (contract: /api/v1/shopify/history/). Read-only
 * business dashboard of the former store: overview, orders, customers, products, payments,
 * abandoned checkouts and discounts. Independent of the live integration (no connection,
 * credential or activation state is read). Figures are the server's; nothing is calculated here.
 */
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { z } from "zod";

import { requestJson } from "../../lib/http";
import { type Query, qs, SHOPIFY_KEY } from "./api";

const API = "/api/v1/shopify/history";

const text = z.string().nullable().optional().default(null);
const str = z
  .string()
  .nullable()
  .optional()
  .transform((value) => value ?? "");
const int = z
  .number()
  .int()
  .nullable()
  .optional()
  .transform((value) => value ?? 0);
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

const HISTORY_KEY = [...SHOPIFY_KEY, "history"] as const;

// --- stores -------------------------------------------------------------------------------------
const historyStoreSchema = z.object({
  ref: z.string(),
  name_ar: str,
  name_en: str,
  currency: str,
  status: z.string(),
  batches: int,
  imported_at: text,
  held_orders: int,
  linked_orders: int,
});
export type HistoryStore = z.infer<typeof historyStoreSchema>;

export function useHistoryStores(enabled = true) {
  return useQuery({
    enabled,
    queryKey: [...HISTORY_KEY, "stores"],
    queryFn: () => requestJson(`${API}/stores/`, z.object({ stores: z.array(historyStoreSchema) })),
  });
}

// --- overview -----------------------------------------------------------------------------------
const countValue = z.object({ orders: int, value: figure });
const overviewSchema = z.object({
  totals: z.object({
    orders: int,
    order_value: figure,
    recognised_sales: int,
    recognised_value: figure,
    cancelled_orders: int,
    cancelled_value: figure,
    open_orders: int,
    outstanding_value: figure,
    outstanding_orders: int,
    collected_value: figure,
    discount_value: figure,
    discounted_orders: int,
    shipping_value: figure,
    crm_customers: int,
    store_customers: int,
    buyers: int,
    first_order_at: text,
    last_order_at: text,
    currency: str,
    currencies: int,
    average_recognised_value: amount,
    average_order_value: amount,
  }),
  trend: z.array(
    z.object({
      month: z.string(),
      orders: int,
      order_value: figure,
      recognised_sales: int,
      recognised_value: figure,
    }),
  ),
  by_class: z.array(countValue.extend({ financial_class: z.string() })),
  by_payment_status: z.array(countValue.extend({ status: z.string() })),
  by_fulfilment_status: z.array(countValue.extend({ status: z.string() })),
  top_products: z.array(z.object({ title: str, quantity: int, value: figure, orders: int })),
  discount_codes: z.array(z.object({ code: str, orders: int, value: figure })),
  campaigns: z.array(
    z.object({
      utm_source: text,
      utm_medium: text,
      utm_campaign: text,
      orders: int,
      recognised_sales: int,
      recognised_value: figure,
    }),
  ),
  checkouts: z
    .object({ checkouts: int, value: figure, recovered: int })
    .nullable()
    .optional()
    .default(null),
});
export type HistoryOverview = z.infer<typeof overviewSchema>;

export function useHistoryOverview(params: Query, enabled = true) {
  return useQuery({
    queryKey: [...HISTORY_KEY, "overview", params],
    queryFn: () => requestJson(`${API}/overview/${qs(params)}`, overviewSchema),
    placeholderData: keepPreviousData,
    enabled,
  });
}

// --- orders -------------------------------------------------------------------------------------
const orderRowSchema = z.object({
  key: z.string(),
  name: str,
  contact_name: str,
  currency: str,
  total: amount,
  total_discounts: amount,
  financial_status: str,
  fulfilment_status: str,
  cancelled_at: text,
  placed_at: text,
  sale_key: text,
  customer_id: text,
  customer_name: text,
  financial_class: text,
  is_historical_recognition: z.boolean().optional().default(false),
  receivable_amount: amount,
  collected_amount: amount,
  lines: int,
});
export type HistoryOrder = z.infer<typeof orderRowSchema>;

export function useHistoryOrders(params: Query, enabled = true) {
  return useQuery({
    queryKey: [...HISTORY_KEY, "orders", params],
    queryFn: () => requestJson(`${API}/orders/${qs(params)}`, pageOf(orderRowSchema)),
    placeholderData: keepPreviousData,
    enabled,
  });
}

const orderDetailSchema = orderRowSchema
  .omit({ total: true, fulfilment_status: true, lines: true })
  .extend({
    current_total: amount,
    total_price: amount,
    subtotal_price: amount,
    total_shipping: amount,
    total_tax: amount,
    fulfillment_status: str,
    payment_method: str,
    net_amount: amount,
    store_ref: str,
    store_name_ar: str,
    store_name_en: str,
    shipping_city: str,
    shipping_province: str,
    shipping_method: str,
    cancel_reason: str,
    discount_codes: z
      .array(z.string())
      .nullable()
      .optional()
      .transform((value) => value ?? []),
    utm_source: str,
    utm_medium: str,
    utm_campaign: str,
    lines: z.array(
      z.object({
        key: z.string(),
        title: str,
        variant_title: str,
        sku: str,
        quantity: int,
        price: amount,
        total_discount: amount,
        value: amount,
      }),
    ),
    transactions: z.array(
      z.object({
        key: z.string(),
        kind: str,
        status: str,
        gateway: str,
        payment_method: str,
        amount: amount,
        currency: str,
        processed_at: text,
        /** Accepted from the closed store's own records (owner-approved). */
        accepted: z
          .boolean()
          .nullable()
          .optional()
          .transform((value) => value === true),
      }),
    ),
    recognition: z
      .object({ basis: str, net_amount: amount, approval_reference: str, recognised_at: text })
      .nullable()
      .optional()
      .default(null),
  });
export type HistoryOrderDetail = z.infer<typeof orderDetailSchema>;

export function useHistoryOrder(orderKey: string | null) {
  return useQuery({
    queryKey: [...HISTORY_KEY, "order", orderKey],
    queryFn: () =>
      requestJson(`${API}/orders/${encodeURIComponent(orderKey ?? "")}/`, orderDetailSchema),
    enabled: Boolean(orderKey),
  });
}

// --- customers ----------------------------------------------------------------------------------
const customerRowSchema = z.object({
  key: z.string(),
  name: str,
  email: str,
  phone: str,
  created_at: text,
  customer_id: text,
  crm_name: text,
  lifecycle_stage: text,
  orders: int,
  order_value: figure,
  recognised_sales: int,
  recognised_value: figure,
  last_order_at: text,
});
export type HistoryCustomer = z.infer<typeof customerRowSchema>;

export function useHistoryCustomers(params: Query, enabled = true) {
  return useQuery({
    queryKey: [...HISTORY_KEY, "customers", params],
    queryFn: () => requestJson(`${API}/customers/${qs(params)}`, pageOf(customerRowSchema)),
    placeholderData: keepPreviousData,
    enabled,
  });
}

// --- products -----------------------------------------------------------------------------------
const productRowSchema = z.object({
  key: z.string(),
  title: str,
  handle: str,
  status: str,
  product_type: str,
  vendor: str,
  variants: int,
  price_min: amount,
  price_max: amount,
  inventory: z.number().int().nullable().optional().default(null),
  image: text,
  images: int,
  sold_quantity: int,
  sold_value: figure,
  orders: int,
  master_product_id: text,
  link_status: text,
});
export type HistoryProduct = z.infer<typeof productRowSchema>;

export function useHistoryProducts(params: Query, enabled = true) {
  return useQuery({
    queryKey: [...HISTORY_KEY, "products", params],
    queryFn: () => requestJson(`${API}/products/${qs(params)}`, pageOf(productRowSchema)),
    placeholderData: keepPreviousData,
    enabled,
  });
}

// --- payments and transactions -------------------------------------------------------------------
const transactionRowSchema = z.object({
  key: z.string(),
  order_key: str,
  order_name: str,
  contact_name: str,
  kind: str,
  status: str,
  gateway: str,
  payment_method: str,
  amount: amount,
  currency: str,
  processed_at: text,
  accepted: z
    .boolean()
    .nullable()
    .optional()
    .transform((value) => value === true),
  sale_key: text,
});
export type HistoryTransaction = z.infer<typeof transactionRowSchema>;

export function useHistoryTransactions(params: Query, enabled = true) {
  return useQuery({
    queryKey: [...HISTORY_KEY, "transactions", params],
    queryFn: () =>
      requestJson(
        `${API}/transactions/${qs(params)}`,
        pageOf(transactionRowSchema).extend({
          summary: z.array(z.object({ kind: str, status: str, records: int, amount: figure })),
        }),
      ),
    placeholderData: keepPreviousData,
    enabled,
  });
}

// --- abandoned checkouts -------------------------------------------------------------------------
const checkoutRowSchema = z.object({
  key: z.string(),
  contact_name: str,
  currency: str,
  total_price: amount,
  lines: z
    .array(
      z.object({
        title: str,
        quantity: z.number().nullable().optional().default(null),
        price: amount,
      }),
    )
    .nullable()
    .optional()
    .transform((value) => value ?? []),
  created_at: text,
  completed_at: text,
  state: z.string(),
  customer_id: text,
  customer_name: text,
});
export type HistoryCheckout = z.infer<typeof checkoutRowSchema>;

export function useHistoryCheckouts(params: Query, enabled = true) {
  return useQuery({
    queryKey: [...HISTORY_KEY, "checkouts", params],
    queryFn: () => requestJson(`${API}/checkouts/${qs(params)}`, pageOf(checkoutRowSchema)),
    placeholderData: keepPreviousData,
    enabled,
  });
}

// --- discounts ----------------------------------------------------------------------------------
const discountRowSchema = z.object({
  key: z.string(),
  code: str,
  value: amount,
  value_type: str,
  discount_type: str,
  status: str,
  times_used: int,
  usage_limit: z.number().int().nullable().optional().default(null),
  starts_at: text,
  ends_at: text,
  orders: int,
  order_discount_value: figure,
});
export type HistoryDiscount = z.infer<typeof discountRowSchema>;

export function useHistoryDiscounts(params: Query, enabled = true) {
  return useQuery({
    queryKey: [...HISTORY_KEY, "discounts", params],
    queryFn: () =>
      requestJson(
        `${API}/discounts/${qs(params)}`,
        pageOf(discountRowSchema).extend({
          codes_not_exported: z.array(
            z.object({ code: str, orders: int, order_discount_value: figure }),
          ),
        }),
      ),
    placeholderData: keepPreviousData,
    enabled,
  });
}
