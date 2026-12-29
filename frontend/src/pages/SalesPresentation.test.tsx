/**
 * Presentation of sales, payments and the dashboard's "Needs attention" section: a direct sale
 * shows its own order and payment statuses (Delivered, Partly paid) rather than the unified ones
 * used by the figures; a recorded payment is never shown as paid; the unified "unpaid" filter says
 * it includes partly paid orders; each open-work count links to the matching list; the products
 * pages share one tab strip. Mocked API only; all data here is fictitious.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n from "../i18n";

const BUSINESS = [
  "accounts.manage_users",
  "business.view_reports",
  "business.view_customers",
  "business.view_catalogue",
  "business.view_sales",
  "business.view_quotes",
  "business.review_data",
];
const DESK = [
  "orders.view_orders",
  "orders.manage_orders",
  "orders.record_payments",
  "orders.verify_payments",
  "orders.manage_refunds",
  "orders.manage_cases",
  "orders.supervise_work",
];

function userWith(permissions: string[]) {
  return {
    id: "u-admin",
    email: "admin@example.com",
    full_name: "Owner Admin",
    role: "super_admin",
    preferred_language: "en",
    permissions,
    mfa_enabled: true,
    last_login: null,
  };
}

const CHANNELS = {
  channels: [
    { code: "kent_wnl", name_ar: "كنت دبليو إن إل", name_en: "Kent WNL" },
    { code: "kent_fine_touch", name_ar: "كنت فاين تاتش", name_en: "Kent Fine Touch" },
  ],
};
const ORDER_ID = "11111111-2222-4333-8444-555555555555";
const SALE_KEY = `engagement_center:${ORDER_ID}`;

/** A direct sale: delivered (unified "completed") and partly paid (unified "unpaid"). */
function nativeSale(extra: Record<string, unknown> = {}) {
  return {
    sale_key: SALE_KEY,
    channel_code: null,
    source_system: "engagement_center",
    source_reference: "SO-1001",
    customer_id: null,
    customer_name: "Sample Customer",
    sale_at: "2026-12-20T10:00:00Z",
    sale_date: "2026-12-20",
    currency: "EGP",
    net_amount: 10000,
    order_status: "completed",
    source_order_status: "delivered",
    payment_status: "unpaid",
    source_payment_status: "partially_paid",
    is_confirmed_sale: true,
    confirmation_decided: true,
    financial_class: "confirmed",
    collected_amount: 4000,
    receivable_amount: 6000,
    verified_collected_amount: 0,
    collection_basis: "recorded_unverified",
    verification_status: "unverified",
    payment_method: "cash",
    is_test: false,
    shipping_amount: 0,
    ...extra,
  };
}

const salesPage = (rows: unknown[]) => ({
  results: rows,
  count: rows.length,
  page: 1,
  page_size: 25,
  summary: {
    orders: rows.length,
    confirmed_sales: rows.length,
    unclassified: 0,
    returns: 0,
    cancelled: 0,
    open_orders: 0,
    currency: "EGP",
  },
});

function nativePayment(status: string) {
  return {
    payment_key: `engagement_center:payment:${status}`,
    sale_key: SALE_KEY,
    channel_code: null,
    source_system: "engagement_center",
    kind: "payment",
    source_status: status,
    payment_status: "paid",
    is_collected: true,
    amount_basis: "payment_record",
    amount: 4000,
    currency: "EGP",
    method: "cash",
    occurred_at: "2026-12-20T12:00:00Z",
    occurred_date: "2026-12-20",
    sale_reference: "SO-1001",
    collected: true,
    refund_confirmed: null,
    verification: status === "verified" ? "staff_verified" : "recorded_unverified",
    needs_verification: false,
  };
}

function websitePayment() {
  return {
    ...nativePayment("succeeded"),
    payment_key: "kent_fine_touch:payment:9",
    sale_key: "kent_fine_touch:1007",
    channel_code: "kent_fine_touch",
    source_system: "kent_fine_touch",
    verification: "historical_settlement",
  };
}

type Reply = { status: number; body: unknown };

function mockApi(user: unknown, extra: (url: URL) => Reply | undefined) {
  const urls: URL[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const url = new URL(typeof input === "string" ? input : input.toString(), "http://test");
      urls.push(url);
      const path = url.pathname;
      const reply: Reply = path.startsWith("/api/v1/auth/session/")
        ? { status: 200, body: { state: "authenticated", user } }
        : path === "/api/v1/crm/channels/"
          ? { status: 200, body: CHANNELS }
          : (extra(url) ?? { status: 404, body: { error: { code: "not_found", message: "" } } });
      return Promise.resolve(new Response(JSON.stringify(reply.body), { status: reply.status }));
    }),
  );
  return urls;
}

function renderApp(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const client = createQueryClient();
  client.setQueryDefaults([], { retry: false });
  render(
    <Providers client={client}>
      <RouterProvider router={router} />
    </Providers>,
  );
  return router;
}

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});

describe("direct sale statuses", () => {
  it("shows Delivered and Partly paid on the sales list, never Completed or Unpaid", async () => {
    mockApi(userWith(BUSINESS), (url) =>
      url.pathname === "/api/v1/crm/sales/"
        ? { status: 200, body: salesPage([nativeSale()]) }
        : undefined,
    );
    renderApp("/crm/sales");
    const table = await screen.findByTestId("sales-table");
    const row = within(table).getAllByRole("row")[1]!;
    expect(within(row).getByTestId("sale-order-status")).toHaveTextContent("Delivered");
    expect(within(row).getByTestId("sale-payment-status")).toHaveTextContent("Partly paid");
    expect(within(row).getByTestId("verification-status")).toHaveTextContent("Not verified");
    expect(row).not.toHaveTextContent("Completed");
    expect(row).not.toHaveTextContent("Unpaid");
  });

  it("labels the unified unpaid filter as including partly paid orders, with a hint", async () => {
    const user = userEvent.setup();
    const urls = mockApi(userWith(BUSINESS), (url) =>
      url.pathname === "/api/v1/crm/sales/" ? { status: 200, body: salesPage([]) } : undefined,
    );
    renderApp("/crm/sales");
    const filter = await screen.findByLabelText("Payment");
    const option = within(filter).getByRole("option", { name: "Unpaid or partly paid" });
    expect(option).toHaveValue("unpaid");
    expect(screen.getByTestId("payment-status-hint")).toHaveTextContent(
      "verified is shown separately",
    );
    await user.selectOptions(filter, "unpaid");
    await waitFor(() =>
      expect(
        urls
          .filter((u) => u.pathname === "/api/v1/crm/sales/")
          .at(-1)!
          .searchParams.get("payment_status"),
      ).toBe("unpaid"),
    );
  });

  it("shows the direct sale's own statuses on its detail page", async () => {
    mockApi(userWith(BUSINESS), (url) =>
      url.pathname.startsWith("/api/v1/crm/sales/engagement_center")
        ? {
            status: 200,
            body: {
              sale: {
                ...nativeSale(),
                gross_amount: 10000,
                discount_amount: 0,
                cancellation_fee: null,
                fulfilment_stage: null,
                linked_sale_key: null,
                removed_at_source: null,
              },
              lines: [],
              payments: [nativePayment("recorded")],
              events: [],
              contact: null,
              identity_review: null,
              financial: null,
            },
          }
        : undefined,
    );
    renderApp(`/crm/sales/${SALE_KEY}`);
    expect(await screen.findByTestId("sale-order-status")).toHaveTextContent("Delivered");
    expect(screen.getByTestId("sale-payment-status")).toHaveTextContent("Partly paid");
    // The recorded payment awaits verification: it is never presented as paid.
    const payment = screen.getByTestId("payment-record-status");
    expect(payment).toHaveTextContent("Recorded – awaiting verification");
    expect(payment).not.toHaveTextContent("Paid");
    // No raw status codes of a direct sale.
    expect(screen.queryByText(/partially_paid|delivered/)).toBeNull();
  });
});

describe("payments list", () => {
  it("never shows a recorded direct payment as paid and explains historical settlements", async () => {
    mockApi(userWith(BUSINESS), (url) =>
      url.pathname === "/api/v1/crm/payments/"
        ? {
            status: 200,
            body: {
              results: [nativePayment("recorded"), nativePayment("verified"), websitePayment()],
              count: 3,
              page: 1,
              page_size: 25,
              summary: { collections_currency: "EGP" },
            },
          }
        : undefined,
    );
    renderApp("/crm/payments");
    const table = await screen.findByTestId("payments-table");
    const [recorded, verified, website] = within(table).getAllByRole("row").slice(1);
    expect(recorded).toHaveTextContent("Recorded – awaiting verification");
    expect(recorded).not.toHaveTextContent("Paid");
    expect(verified).toHaveTextContent("Verified");
    expect(verified).not.toHaveTextContent("Paid");
    expect(website).toHaveTextContent("Paid");
    expect(website).toHaveTextContent("Historical balance settled (owner-approved)");
  });
});

function dashboard() {
  return {
    totals: {
      orders: 1,
      order_value: 10000,
      confirmed_sales: 1,
      confirmed_sales_value: 10000,
      unclassified: 0,
      returns: 0,
      cancelled: 0,
      open_orders: 0,
      currency: "EGP",
      payments_to_verify: 2,
      payments_to_verify_value: 3000,
      collections_currency: "EGP",
      incomplete: {},
    },
    by_source: [],
    status_breakdown: {},
    monthly: [],
    top_products: [],
    customers: {
      contacts: 1,
      buyers: 1,
      repeat_buyers: 0,
    },
    work: {
      quote_requests: 3,
      quote_requests_open: 2,
      identity_reviews: 4,
      product_suggestions: 5,
    },
    data_sources: [],
  };
}

const OPERATIONS = {
  operations: {
    open_opportunities: 1,
    overdue_follow_ups: 2,
    open_quotations: 3,
    quotations_past_validity: 4,
    active_reservations: 5,
    orders_awaiting_fulfilment: 6,
    delivery_exceptions: 7,
    payments_to_verify: 8,
    refunds_pending: 9,
    unresolved_cases: 10,
    urgent_cases: 11,
    overdue_cases: 12,
  },
  direct_sales: {},
  by_employee: [],
  by_channel: [],
  pipeline: { open_by_stage: [], closed: {}, lost_reasons: [], quotations_by_status: [] },
  acquisition: [],
};

function dashboardApi(url: URL): Reply | undefined {
  if (url.pathname === "/api/v1/crm/dashboard/") return { status: 200, body: dashboard() };
  if (url.pathname === "/api/v1/crm/reports/sales-operations/")
    return { status: 200, body: OPERATIONS };
  return undefined;
}

describe("dashboard: needs attention", () => {
  it("comes first and links every open-work count to the matching company-wide list", async () => {
    mockApi(userWith([...BUSINESS, ...DESK]), dashboardApi);
    renderApp("/crm");
    const section = await screen.findByTestId("section-actions");
    await within(section).findByTestId("ops-payments_to_verify");
    const href = (testId: string) =>
      within(within(section).getByTestId(testId)).getByRole("link").getAttribute("href");
    expect(href("ops-payments_to_verify")).toBe("/finance/verify?tab=payments");
    expect(href("action-to-verify")).toBe("/finance/verify?tab=website");
    expect(href("ops-refunds_pending")).toBe("/finance/verify?tab=refunds");
    expect(href("ops-overdue_follow_ups")).toBe("/management/team?tab=follow-ups");
    expect(href("ops-quotations_past_validity")).toBe("/crm/quotations?validity=past");
    expect(href("ops-orders_awaiting_fulfilment")).toBe("/crm/orders?awaiting=1");
    expect(href("ops-delivery_exceptions")).toBe("/crm/orders?delivery=exceptions");
    expect(href("ops-unresolved_cases")).toBe(
      "/crm/cases?status=open,in_progress,waiting_customer",
    );
    expect(href("ops-overdue_cases")).toBe("/crm/cases?overdue=1");
    expect(href("ops-open_quotations")).toBe("/crm/quotations?status=draft,sent,accepted");
    expect(href("ops-active_reservations")).toBe(
      "/crm/reservations?status=inquiry,requested,confirmed",
    );
    expect(href("action-identity-reviews")).toBe("/crm/review/identities");
    expect(href("action-product-suggestions")).toBe("/crm/review/products");
    // Company-wide counts never link to a personal list.
    for (const link of within(section).getAllByRole("link")) {
      expect(link.getAttribute("href")).not.toContain("mine=1");
    }
    // The section comes before the views.
    const views = screen.getByTestId("dashboard-views");
    expect(section.compareDocumentPosition(views) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("keeps counts as plain figures for users who cannot open the lists", async () => {
    mockApi(userWith(BUSINESS), dashboardApi);
    renderApp("/crm");
    const tile = await screen.findByTestId("ops-orders_awaiting_fulfilment");
    expect(tile).toHaveTextContent("6");
    expect(within(tile).queryByRole("link")).toBeNull();
    // Without the payment desk, the website figure keeps its drill-down.
    expect(within(screen.getByTestId("action-to-verify")).getByRole("button")).toBeInTheDocument();
  });

  it("keeps the selected view in the address", async () => {
    const user = userEvent.setup();
    mockApi(userWith(BUSINESS), dashboardApi);
    const router = renderApp("/crm");
    expect(await screen.findByTestId("section-sales")).toBeInTheDocument();
    await user.click(screen.getByTestId("dashboard-view-operations"));
    expect(await screen.findByTestId("sales-operations")).toBeInTheDocument();
    expect(router.state.location.search).toBe("?view=operations");
    expect(screen.queryByTestId("section-sales")).toBeNull();
  });
});

describe("products destination", () => {
  it("shows the listings and master catalogue tabs on both pages", async () => {
    const user = userEvent.setup();
    mockApi(userWith(BUSINESS), (url) => {
      if (url.pathname === "/api/v1/crm/products/")
        return {
          status: 200,
          body: {
            results: [],
            count: 0,
            page: 1,
            page_size: 24,
            facets: [
              { value: "living_room", n: 3 },
              { value: "garden-chairs", n: 2 },
            ],
          },
        };
      if (url.pathname === "/api/v1/crm/catalogue/")
        return {
          status: 200,
          body: {
            results: [
              {
                catalogue_key: "master:m-1",
                master_product_id: "m-1",
                is_master: true,
                kind: "item",
                name_ar: "كرسي",
                name_en: "Chair",
                product_code: "CH-1",
                channel_codes: ["kent_wnl", "kent_fine_touch"],
                listings: 2,
                price_min: 100,
                price_max: 120,
              },
            ],
            count: 1,
            page: 1,
            page_size: 25,
          },
        };
      return undefined;
    });
    const router = renderApp("/crm/products");
    const tabs = await screen.findByTestId("product-tabs");
    expect(within(tabs).getByTestId("product-tab-listings")).toHaveAttribute(
      "aria-current",
      "page",
    );
    // Category codes are shown as words, never as raw slugs.
    const category = screen.getByLabelText("Category");
    expect(
      await within(category).findByRole("option", { name: "Living room (3)" }),
    ).toBeInTheDocument();
    expect(within(category).getByRole("option", { name: "Garden Chairs (2)" })).toBeInTheDocument();
    expect(category).not.toHaveTextContent("living_room");

    await user.click(within(tabs).getByTestId("product-tab-catalogue"));
    await waitFor(() => expect(router.state.location.pathname).toBe("/crm/catalogue"));
    expect(await screen.findByTestId("product-tab-catalogue")).toHaveAttribute(
      "aria-current",
      "page",
    );
    // A matched product opens its channel listings.
    const link = await screen.findByTestId("catalogue-master-link");
    expect(link.getAttribute("href")).toBe("/crm/products?master=m-1&status=all");
  });
});
