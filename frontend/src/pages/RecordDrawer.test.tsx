/**
 * Application-wide record drawer (Engineering/integration/record-drawer.md): records open in the
 * side drawer from any page without leaving it, related records stack inside the drawer with
 * "back", the page keeps its filters, and every link and figure follows the viewer's
 * permissions. Figures come from the backend; the screen never computes them. All data here is
 * fictitious.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n from "../i18n";
import { periodBounds } from "./crm/SalesPages";

const ADMIN_PERMS = [
  "business.view_customers",
  "business.manage_customers",
  "business.view_catalogue",
  "business.view_sales",
  "business.view_quotes",
  "business.view_reports",
  "business.review_data",
  "calls.view_operations",
  "accounts.manage_users",
  "audit.view_auditevent",
];
const AGENT_PERMS = [
  "accounts.access_agent_workspace",
  "calls.handle_calls",
  "business.view_customers",
  "business.manage_customers",
  "business.view_catalogue",
];

function user(permissions: string[], language: "ar" | "en" = "en") {
  return {
    id: "u-1",
    email: "staff@example.com",
    full_name: "Staff Member",
    role: permissions.includes("business.view_sales") ? "super_admin" : "agent",
    preferred_language: language,
    permissions,
    mfa_enabled: true,
    last_login: null,
  };
}

const CUSTOMER = "0190c0de-0000-7000-8000-0000000000c1";
const OPPORTUNITY = "0190c0de-0000-7000-8000-0000000000f1";
const CALL = "0190c0de-0000-7000-8000-0000000000a1";
const PRODUCT = "kent_fine_touch:product:42";
const SALE = "kent_wnl:55";

const page = (results: unknown[], extra: Record<string, unknown> = {}) => ({
  results,
  count: results.length,
  page: 1,
  page_size: 25,
  ...extra,
});

const paymentRow = {
  payment_key: "kent_wnl:payment:9",
  sale_key: SALE,
  channel_code: "kent_wnl",
  source_system: "kent_wnl",
  kind: "payment",
  source_status: "PAID",
  payment_status: "paid",
  is_collected: true,
  amount_basis: "payment_record",
  amount: 1500,
  currency: "EGP",
  method: "cod",
  occurred_at: null,
  occurred_date: "2026-12-05",
  verification: "recorded_unverified",
  needs_verification: true,
  collected: true,
  refund_confirmed: false,
};

const paymentFigures = {
  gross_collections_value: 1500,
  gross_collections: 1,
  confirmed_refunds_value: 0,
  confirmed_refunds: 0,
  net_collections_value: 1500,
  collections_currency: "EGP",
  payments_to_verify: 1,
  incomplete: {},
};

const saleRow = {
  sale_key: SALE,
  channel_code: "kent_wnl",
  source_system: "kent_wnl",
  source_reference: "WNL-55",
  customer_id: CUSTOMER,
  customer_name: "Sample Buyer",
  sale_at: "2026-12-05T10:00:00Z",
  sale_date: "2026-12-05",
  currency: "EGP",
  net_amount: 1500,
  order_status: "completed",
  source_order_status: "DELIVERED",
  payment_status: "paid",
  source_payment_status: "PAID",
  is_confirmed_sale: true,
  confirmation_decided: true,
  financial_class: "confirmed",
  collected_amount: 1500,
  receivable_amount: 0,
  is_register_record: false,
  verified_collected_amount: 0,
  collection_basis: "recorded_unverified",
  has_refund_record: false,
  is_suspected_test: false,
  is_qualifying_purchase: true,
  payment_method: "cod",
  is_test: false,
  shipping_amount: 0,
};

const saleDetail = {
  sale: {
    ...saleRow,
    gross_amount: 1500,
    discount_amount: 0,
    cancellation_fee: null,
    fulfilment_stage: null,
    linked_sale_key: null,
    removed_at_source: null,
  },
  lines: [],
  payments: [paymentRow],
  events: [],
  contact: null,
  identity_review: null,
  financial: null,
};

const figures = {
  orders: 1,
  order_value: 1500,
  confirmed_sales: 1,
  confirmed_sales_value: 1500,
  receivables: 0,
  receivables_value: 0,
  unclassified: 0,
  returns: 0,
  cancelled: 0,
  open_orders: 0,
  currency: "EGP",
  incomplete: {},
};

const product = {
  product: {
    product_key: PRODUCT,
    channel_code: "kent_fine_touch",
    source_pk: "42",
    name_ar: "طاولة",
    name_en: "Side table",
    status: "active",
    product_type: "item",
    is_set: false,
    piece_count: null,
    price_min: 1500,
    price_max: 1500,
    price_currency: "EGP",
    price_on_request: false,
    availability_state: "in_stock",
    available_qty: 3,
    variants: null,
    master_product_id: null,
    image_url: null,
    handle: null,
    specifications: null,
    source_status: null,
    is_purchasable: true,
    is_personalizable: false,
    source_updated_at: null,
    synced_at: null,
  },
  detail: null,
  variants: [],
  media: [],
  components: [],
  part_of_sets: [],
  master: null,
  suggestions: [],
  sales: {
    units: 4,
    value: 6000,
    orders: 3,
    buyers: 2,
    unidentified_orders: 1,
    suspected_test_orders: 0,
    lines_without_quantity: 0,
    lines_without_value: 0,
    currency: "EGP",
    mixed_currency: false,
    first_sale_date: "2026-10-01",
    last_sale_date: "2026-12-05",
    all_orders: 5,
  },
  quote_requests: 1,
};

const opportunity = {
  id: OPPORTUNITY,
  kind: "quote_request",
  status: "open",
  source_channel: "website",
  channel_code: "kent_wnl",
  customer_id: CUSTOMER,
  customer_name: "Sample Buyer",
  interest_summary: "Dining set",
  follow_up_due_at: "2026-12-20T09:00:00Z",
  follow_up_done_at: null,
  created_at: "2026-12-10T09:00:00Z",
  registration: "registered",
  contact_name: "",
  closed_at: null,
  updated_at: "2026-12-10T09:00:00Z",
  is_test: false,
  owner_name: "Agent One",
  created_by_name: "Agent One",
  origin_call_id: CALL,
  quote_requests: [
    {
      quote_key: "kent_wnl:quote:3",
      channel_code: "kent_wnl",
      source_reference: "Q-3",
      source_status: "NEW",
      requested_at: "2026-12-10T08:00:00Z",
      product_key: PRODUCT,
      product_name_ar: "طاولة",
      product_name_en: "Side table",
      quantity: 2,
      is_test: false,
    },
  ],
  origin_call: {
    id: CALL,
    direction: "inbound",
    status: "completed",
    started_at: "2026-12-10T08:50:00Z",
    agent_name: "Agent One",
    outcome: "interested",
    note: "Wants a quotation",
    recorded_at: "2026-12-10T09:00:00Z",
  },
};

const call = {
  id: CALL,
  direction: "inbound",
  status: "completed",
  remote_number: "+201000000009",
  agent: { id: "a-1", full_name: "Agent One" },
  started_at: "2026-12-10T08:50:00Z",
  answered_at: "2026-12-10T08:50:10Z",
  ended_at: "2026-12-10T08:55:00Z",
  end_reason: "remote_hangup",
  on_hold: false,
  muted: false,
  simulated: false,
  leg: "customer",
  parent_call_id: null,
  transfer_mode: "",
  queued_at: null,
  offered_at: null,
  callback_id: null,
  follow_up_id: null,
  total_seconds: 300,
  talk_seconds: 290,
};

const auditEvent = {
  id: "ev-1",
  occurred_at: "2026-12-10T09:00:00Z",
  actor: { id: "u-1", email: "staff@example.com" },
  actor_type: "user",
  action: "accounts.user_suspended",
  outcome: "success",
  target_type: "accounts.user",
  target_id: "u-2",
  ip_address: "10.0.0.1",
  metadata: { reason: "Left the company", agent_id: "internal-ref" },
};

type Reply = { status: number; body: unknown };

function mockApi(sessionUser: ReturnType<typeof user>) {
  const urls: URL[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const url = new URL(typeof input === "string" ? input : input.toString(), "http://test");
      urls.push(url);
      const path = decodeURIComponent(url.pathname);
      const allowed = (permission: string) => sessionUser.permissions.includes(permission);
      const routes: [string | RegExp, string, () => unknown][] = [
        ["/api/v1/crm/channels/", "", () => ({ channels: [] })],
        [
          "/api/v1/crm/payments/",
          "business.view_sales",
          () =>
            page([{ ...paymentRow, sale_reference: "WNL-55" }], {
              summary: paymentFigures,
              list_totals: { records: 1, amount: 1500, without_amount: 0 },
            }),
        ],
        [
          `/api/v1/crm/payments/${paymentRow.payment_key}/`,
          "business.view_sales",
          () => ({
            payment: { ...paymentRow, reference: "TX-77", is_test: false, removed_at_source: null },
            sale: { ...saleRow },
            related_payments: [],
          }),
        ],
        [`/api/v1/crm/sales/${SALE}/`, "business.view_sales", () => saleDetail],
        ["/api/v1/crm/sales/", "business.view_sales", () => page([saleRow], { summary: figures })],
        [
          `/api/v1/crm/products/${PRODUCT}/`,
          "business.view_catalogue",
          () =>
            allowed("business.view_sales")
              ? product
              : { ...product, sales: undefined, quote_requests: 1 },
        ],
        [
          "/api/v1/crm/dashboard/buyers/",
          "business.view_reports",
          () =>
            page(
              [
                {
                  customer_id: CUSTOMER,
                  display_name: "Sample Buyer",
                  lifecycle_stage: "customer",
                  status: "active",
                  purchases: 2,
                  value: 3000,
                  without_amount: 0,
                  first_purchase_date: "2026-10-01",
                  last_purchase_date: "2026-12-05",
                  sources: ["kent_fine_touch"],
                },
              ],
              { summary: { customers: 1, purchases: 2, value: 3000, buyers: 1, repeat_buyers: 1 } },
            ),
        ],
        [
          "/api/v1/crm/reports/sales/",
          "business.view_reports",
          () => ({
            totals: { ...figures, ...paymentFigures },
            series: [
              {
                period: "2026-11",
                ...figures,
                payment_unknown_value: 0,
                returns_value: 0,
                cancelled_value: 0,
              },
            ],
            by_status: [],
            by_source: [],
            by_payment_method: [],
            excluded_test_records: 0,
          }),
        ],
        [
          "/api/v1/crm/opportunities/",
          "business.view_quotes",
          () =>
            page([
              {
                ...opportunity,
                quote_requests: undefined,
                origin_call: undefined,
              },
            ]),
        ],
        [`/api/v1/crm/opportunities/${OPPORTUNITY}/`, "business.view_quotes", () => opportunity],
        [
          "/api/v1/operations/calls/",
          "calls.view_operations",
          () => ({
            next: null,
            previous: null,
            results: [call],
          }),
        ],
        [
          `/api/v1/operations/calls/${CALL}/`,
          "calls.view_operations",
          () => ({
            ...call,
            initiated_by: null,
            events: [],
            outcome: {
              id: "out-1",
              call_id: CALL,
              outcome: "interested",
              customer_reference: `crm:${CUSTOMER}`,
              customer_id: CUSTOMER,
              registration: "registered",
              customer_created: false,
              opportunity_id: OPPORTUNITY,
              note: "Wants a quotation",
              recorded_at: "2026-12-10T09:00:00Z",
            },
          }),
        ],
        [
          /^\/api\/v1\/operations\/calls\/[^/]+\/recordings\/$/,
          "calls.view_operations",
          () => ({
            capture: { policy: "off", transcription: false },
            recordings: [],
          }),
        ],
        [
          "/api/v1/audit-events/",
          "audit.view_auditevent",
          () => ({
            next: null,
            previous: null,
            results: [auditEvent],
          }),
        ],
      ];
      let reply: Reply = { status: 404, body: { error: { code: "not_found", message: "" } } };
      if (path.startsWith("/api/v1/auth/session/")) {
        reply = { status: 200, body: { state: "authenticated", user: sessionUser } };
      } else {
        const found = routes.find(([pattern]) =>
          typeof pattern === "string" ? pattern === path : pattern.test(path),
        );
        if (found) {
          const [, permission, body] = found;
          reply =
            permission && !allowed(permission)
              ? { status: 403, body: { error: { code: "permission_denied", message: "" } } }
              : { status: 200, body: body() };
        }
      }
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

function requests(urls: URL[], path: string) {
  return urls.filter((url) => decodeURIComponent(url.pathname) === path);
}

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});

describe("record drawer across the application", () => {
  it("opens a payment from the Payments page, then its order, and goes back", async () => {
    mockApi(user(ADMIN_PERMS));
    const router = renderApp("/crm/payments");
    const open = await screen.findByTestId("payment-open");
    await userEvent.click(open);
    const drawer = await screen.findByTestId("drill-drawer");
    const detail = await within(drawer).findByTestId("payment-detail");
    // Recorded, not verified: the evidence and the warning say so.
    expect(detail).toHaveTextContent("Recorded on the website; not verified.");
    expect(detail).toHaveTextContent("without verification evidence");
    expect(detail).toHaveTextContent("TX-77");
    expect(within(detail).getByTestId("payment-order")).toHaveTextContent("Sample Buyer");
    expect(router.state.location.pathname).toBe("/crm/payments");

    await userEvent.click(within(detail).getByTestId("payment-order-link"));
    await within(drawer).findByText("Order WNL-55");
    await userEvent.click(within(drawer).getByTestId("drill-drawer-back"));
    expect(within(drawer).getByTestId("payment-detail")).toBeVisible();
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByTestId("drill-drawer")).not.toBeInTheDocument());
    expect(screen.getByTestId("payments-table")).toBeInTheDocument();
  });

  it("keeps a real link on list pages and opens the record in the drawer", async () => {
    mockApi(user(ADMIN_PERMS));
    const router = renderApp("/crm/sales");
    const link = await screen.findByTestId("sale-open");
    expect(link).toHaveAttribute("href", `/crm/sales/${encodeURIComponent(SALE)}`);
    await userEvent.click(link);
    const drawer = await screen.findByTestId("drill-drawer");
    await within(drawer).findByText("Order WNL-55");
    expect(router.state.location.pathname).toBe("/crm/sales");
  });

  it("shows Product 360 figures that open the records they count", async () => {
    const urls = mockApi(user(ADMIN_PERMS));
    renderApp(`/crm/products/${encodeURIComponent(PRODUCT)}`);
    const panel = await screen.findByTestId("product-360");
    expect(within(panel).getByTestId("product-buyers")).toHaveTextContent("2");
    expect(within(panel).getByTestId("product-orders")).toHaveTextContent("3");
    expect(within(panel).getByTestId("product-units")).toHaveTextContent("4");
    expect(within(panel).getByTestId("product-value")).toHaveTextContent("6,000");
    expect(within(panel).getByTestId("product-unidentified")).toHaveTextContent("1");
    expect(panel).toHaveTextContent("not linked to catalogue products");

    await userEvent.click(within(panel).getByTestId("product-buyers"));
    const drawer = await screen.findByTestId("drill-drawer");
    await within(drawer).findByTestId("drill-buyers");
    expect(
      requests(urls, "/api/v1/crm/dashboard/buyers/").at(-1)?.searchParams.get("product"),
    ).toBe(PRODUCT);
    await userEvent.click(within(drawer).getByTestId("drill-drawer-close"));
    await waitFor(() => expect(screen.queryByTestId("drill-drawer")).not.toBeInTheDocument());

    await userEvent.click(within(panel).getByTestId("product-unidentified"));
    await screen.findByTestId("drill-drawer");
    const sales = requests(urls, "/api/v1/crm/sales/").at(-1);
    expect(sales?.searchParams.get("product")).toBe(PRODUCT);
    expect(sales?.searchParams.get("identified")).toBe("false");
    expect(sales?.searchParams.get("financial_classes")).toBe("confirmed");
  });

  it("gives agents no product sales figures", async () => {
    mockApi(user(AGENT_PERMS));
    renderApp(`/crm/products/${encodeURIComponent(PRODUCT)}`);
    await screen.findByRole("heading", { name: "Side table" });
    expect(screen.queryByTestId("product-360")).not.toBeInTheDocument();
  });

  it("opens report figures with the period's dates and the report filters", async () => {
    const urls = mockApi(user(ADMIN_PERMS));
    renderApp("/crm/reports");
    const table = await screen.findByTestId("report-series");
    await userEvent.click(
      within(table).getByRole("button", { name: "View records: Confirmed sales · 2026-11" }),
    );
    await screen.findByTestId("drill-drawer");
    const sales = requests(urls, "/api/v1/crm/sales/").at(-1);
    expect(sales?.searchParams.get("date_from")).toBe("2026-11-01");
    expect(sales?.searchParams.get("date_to")).toBe("2026-11-30");
    expect(sales?.searchParams.get("financial_classes")).toBe("confirmed");
  });

  it("opens an opportunity with its quotation and originating call, without estimates", async () => {
    mockApi(user(ADMIN_PERMS));
    renderApp("/crm/opportunities");
    await userEvent.click(await screen.findByTestId("opportunity-open"));
    const drawer = await screen.findByTestId("drill-drawer");
    const detail = await within(drawer).findByTestId("opportunity-detail");
    expect(within(detail).getByTestId("opportunity-quotes")).toHaveTextContent("Q-3");
    expect(within(detail).getByTestId("opportunity-call")).toHaveTextContent("Wants a quotation");
    expect(detail).toHaveTextContent("Agent One");
    expect(detail).toHaveTextContent("no probability or expected revenue is estimated");
    expect(within(detail).getByTestId("opportunity-history")).toHaveTextContent(
      "Opportunity recorded",
    );
  });

  it("opens a call from the call history with links to its customer and opportunity", async () => {
    mockApi(user(ADMIN_PERMS));
    const router = renderApp("/operations/calls");
    await userEvent.click(await screen.findByTestId("call-open"));
    const drawer = await screen.findByTestId("drill-drawer");
    await within(drawer).findByTestId("call-detail");
    expect(await within(drawer).findByTestId("call-customer")).toBeInTheDocument();
    await userEvent.click(within(drawer).getByTestId("call-opportunity"));
    await within(drawer).findByTestId("opportunity-detail");
    expect(router.state.location.pathname).toBe("/operations/calls");
  });

  it("opens an audit record without showing internal references", async () => {
    mockApi(user(ADMIN_PERMS));
    renderApp("/admin/audit");
    await userEvent.click(await screen.findByTestId("audit-open"));
    const drawer = await screen.findByTestId("drill-drawer");
    const detail = await within(drawer).findByTestId("audit-detail");
    expect(within(detail).getByTestId("audit-details")).toHaveTextContent("Left the company");
    expect(detail).not.toHaveTextContent("internal-ref");
    expect(within(detail).getByTestId("audit-target")).toBeInTheDocument();
    expect(detail).toHaveTextContent("cannot be changed");
  });

  it("closes the drawer when a link leaves the page", async () => {
    mockApi(user(ADMIN_PERMS));
    const router = renderApp("/crm/payments");
    await userEvent.click(await screen.findByTestId("payment-open"));
    await screen.findByTestId("payment-detail");
    await router.navigate("/crm/sales");
    await waitFor(() => expect(screen.queryByTestId("drill-drawer")).not.toBeInTheDocument());
    await router.navigate("/crm/payments");
    await screen.findByTestId("payments-table");
    expect(screen.queryByTestId("drill-drawer")).not.toBeInTheDocument();
  });

  it("opens from the left in Arabic", async () => {
    await i18n.changeLanguage("ar");
    mockApi(user(ADMIN_PERMS, "ar"));
    renderApp("/crm/payments");
    await userEvent.click(await screen.findByTestId("payment-open"));
    const drawer = await screen.findByTestId("drill-drawer");
    expect(drawer).toHaveAttribute("dir", "rtl");
    expect(drawer.className).toContain("left-0");
    expect(await within(drawer).findByTestId("payment-detail")).toHaveTextContent(
      "مسجلة على الموقع وغير متحقق منها.",
    );
  });
});

describe("report periods", () => {
  it("turns each report period into its first and last day", () => {
    expect(periodBounds("2026-02", "month")).toEqual({ from: "2026-02-01", to: "2026-02-28" });
    expect(periodBounds("2024-02", "month")).toEqual({ from: "2024-02-01", to: "2024-02-29" });
    expect(periodBounds("2026", "year")).toEqual({ from: "2026-01-01", to: "2026-12-31" });
    expect(periodBounds("2026-12-17", "day")).toEqual({ from: "2026-12-17", to: "2026-12-17" });
    // ISO weeks: week 1 of 2026 starts on Monday 29 December 2025.
    expect(periodBounds("2026-W01", "week")).toEqual({ from: "2025-12-29", to: "2026-01-04" });
    expect(periodBounds("2026-W51", "week")).toEqual({ from: "2026-12-14", to: "2026-12-20" });
    expect(periodBounds("bad", "month")).toBeNull();
  });
});
