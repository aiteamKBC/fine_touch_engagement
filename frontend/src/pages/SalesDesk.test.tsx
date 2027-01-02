/**
 * Sales desk screens (orders, quotations, reservations, service cases): the order form's totals
 * preview and permission-based inputs, order actions from the server's allowed transitions,
 * payment verification hidden without permission, the "changed by someone else" message, the
 * quotation-to-order conversion, the resolution required to resolve a case, navigation by
 * permission and the audit labels. All data is fictitious; the server is mocked.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import { emptyCustomLine, linesToInput, previewTotals } from "../features/orders/components";
import i18n from "../i18n";
import ar from "../i18n/locales/ar/common.json";
import en from "../i18n/locales/en/common.json";

const ORDER_ID = "11111111-1111-4111-8111-111111111111";
const QUOTE_ID = "22222222-2222-4222-8222-222222222222";
const CASE_ID = "33333333-3333-4333-8333-333333333333";
const CUSTOMER_ID = "44444444-4444-4444-8444-444444444444";
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

const AGENT_PERMS = [
  "business.view_customers",
  "business.view_catalogue",
  "orders.manage_orders",
  "orders.record_payments",
  "orders.manage_cases",
];

function userWith(permissions: string[]) {
  return {
    id: "u-1",
    email: "agent@example.com",
    full_name: "Agent One",
    role: "agent",
    preferred_language: "en",
    permissions,
    mfa_enabled: false,
    last_login: null,
  };
}

function vocabulary(flags: Record<string, boolean> = {}) {
  return {
    sales_channels: ["phone", "whatsapp", "showroom", "other"],
    acquisition_channels: ["phone", "website", "referral"],
    payment_methods: ["cash", "card", "bank_transfer"],
    quotation_statuses: ["draft", "sent", "accepted", "rejected", "converted", "cancelled"],
    reservation_statuses: [
      "inquiry",
      "requested",
      "confirmed",
      "expired",
      "converted",
      "cancelled",
    ],
    order_statuses: ["confirmed", "preparing", "delivered", "completed", "cancelled"],
    refund_statuses: ["requested", "initiated", "completed", "cancelled"],
    case_categories: ["complaint", "damaged_product", "other"],
    case_priorities: ["low", "normal", "high", "urgent"],
    case_statuses: ["open", "in_progress", "waiting_customer", "resolved", "closed", "cancelled"],
    opportunity_stages: ["new", "contacted", "qualified", "proposal", "negotiation"],
    lost_reasons: ["price", "other"],
    currency: "EGP",
    permissions: {
      view_all: false,
      manage_orders: true,
      override_price: false,
      apply_discount: false,
      cancel_orders: false,
      record_payments: true,
      verify_payments: false,
      manage_refunds: false,
      manage_cases: true,
      supervise_work: false,
      ...flags,
    },
  };
}

const person = { id: "u-1", full_name: "Agent One" };
const customer = { id: CUSTOMER_ID, display_name: "Mona Adel", status: "active" };
const line = {
  id: "l-1",
  position: 1,
  product_key: "kent_fine_touch:p-1",
  variant_key: null,
  master_product_id: null,
  is_custom: false,
  title: "Walnut tray",
  title_en: "Walnut tray",
  sku: "WT-1",
  description: null,
  catalogue_unit_price: "1200.00",
  unit_price: "1000.00",
  quantity: 2,
  discount_amount: "0.00",
  line_total: "2000.00",
  price_overridden: true,
};

function order(extra: Record<string, unknown> = {}) {
  return {
    id: ORDER_ID,
    number: "SO-1001",
    status: "confirmed",
    customer,
    opportunity_id: null,
    sales_channel: "phone",
    responsible: person,
    created_by: person,
    currency: "EGP",
    notes: null,
    version: 3,
    created_at: "2026-12-20T10:00:00Z",
    updated_at: "2026-12-20T10:00:00Z",
    subtotal: "2000.00",
    discount_total: "0.00",
    delivery_charge: "0.00",
    total: "2000.00",
    sale_key: `engagement_center:${ORDER_ID}`,
    paid: "500.00",
    verified: "0.00",
    balance_due: "1500.00",
    scheduled_delivery_date: null,
    delivered_at: null,
    quotation: null,
    reservation: null,
    delivery_address: null,
    completed_at: null,
    cancelled_at: null,
    cancel_reason: null,
    lines: [line],
    financial: {
      total: "2000.00",
      paid: "500.00",
      verified: "0.00",
      unverified: "500.00",
      balance_due: "1500.00",
      refunds_completed: "0.00",
      refunds_pending: "0.00",
      refund_due: "0.00",
      refundable: "500.00",
    },
    payments: [
      {
        id: "p-1",
        amount: "500.00",
        currency: "EGP",
        method: "cash",
        received_at: "2026-12-20T11:00:00Z",
        reference: null,
        note: null,
        state: "recorded",
        recorded_by: person,
        recorded_at: "2026-12-20T11:00:00Z",
        verified_by: null,
        verified_at: null,
        verification_note: null,
        voided_by: null,
        voided_at: null,
        void_reason: null,
        replaces_id: null,
      },
    ],
    refunds: [],
    events: [
      {
        id: 1,
        kind: "created",
        from_status: null,
        to_status: "confirmed",
        reason: null,
        actor: person,
        occurred_at: "2026-12-20T10:00:00Z",
      },
    ],
    cases: [],
    allowed_transitions: ["preparing", "ready_for_dispatch", "delivered"],
    editable: true,
    actions: {
      record_payment: true,
      verify_payments: false,
      request_refund: true,
      manage_refunds: false,
      reassign: false,
    },
    ...extra,
  };
}

function quotation(extra: Record<string, unknown> = {}) {
  return {
    id: QUOTE_ID,
    number: "QT-2001",
    status: "accepted",
    customer,
    opportunity_id: null,
    sales_channel: "showroom",
    responsible: person,
    created_by: person,
    currency: "EGP",
    notes: null,
    version: 2,
    created_at: "2026-12-18T10:00:00Z",
    updated_at: "2026-12-19T10:00:00Z",
    subtotal: "2000.00",
    discount_total: "0.00",
    delivery_charge: "0.00",
    total: "2000.00",
    revision: 1,
    valid_until: "2027-01-05",
    sent_at: "2026-12-18T12:00:00Z",
    decided_at: "2026-12-19T10:00:00Z",
    decision_reason: null,
    revises: null,
    revised_by: null,
    order: null,
    lines: [line],
    allowed_transitions: ["converted", "superseded", "cancelled"],
    ...extra,
  };
}

function serviceCase(extra: Record<string, unknown> = {}) {
  return {
    id: CASE_ID,
    number: "CS-3001",
    customer,
    order_id: ORDER_ID,
    sale_key: null,
    category: "damaged_product",
    priority: "high",
    status: "in_progress",
    subject: "Tray arrived scratched",
    owner: person,
    created_by: person,
    due_at: null,
    resolved_at: null,
    closed_at: null,
    version: 4,
    created_at: "2026-12-21T10:00:00Z",
    updated_at: "2026-12-21T10:00:00Z",
    description: "Customer sent photos.",
    resolution: null,
    allowed_transitions: ["waiting_customer", "resolved", "cancelled"],
    activities: [],
    ...extra,
  };
}

type Reply = { status: number; body: unknown };
type Call = { path: string; search: URLSearchParams; method: string; body: unknown };

function mockApi(permissions: string[], extra: (call: Call) => Reply | undefined) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(typeof input === "string" ? input : input.toString(), "http://test");
      const call: Call = {
        path: decodeURIComponent(url.pathname),
        search: url.searchParams,
        method: (init?.method ?? "GET").toUpperCase(),
        body: typeof init?.body === "string" ? JSON.parse(init.body) : null,
      };
      calls.push(call);
      const reply: Reply =
        call.path === "/api/v1/auth/session/"
          ? { status: 200, body: { state: "authenticated", user: userWith(permissions) } }
          : call.path === "/api/v1/crm/channels/"
            ? { status: 200, body: { channels: [] } }
            : (extra(call) ?? { status: 404, body: { error: { code: "not_found", message: "" } } });
      return Promise.resolve(new Response(JSON.stringify(reply.body), { status: reply.status }));
    }),
  );
  return calls;
}

function renderApp(path: string) {
  const client = createQueryClient();
  client.setQueryDefaults([], { retry: false });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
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

describe("totals preview", () => {
  it("estimates subtotal, discounts, delivery and total from the lines", () => {
    const lines = [
      { ...emptyCustomLine(), title: "A", unit_price: "100", quantity: "3", discount: "20" },
      {
        ...emptyCustomLine(),
        kind: "product" as const,
        product_key: "p",
        catalogue_price: 250,
        quantity: "2",
      },
    ];
    expect(previewTotals(lines, "30", "50")).toEqual({
      subtotal: 800,
      discount: 50,
      delivery: 50,
      total: 800,
    });
  });

  it("sends the catalogue price only when it was changed", () => {
    const product = {
      ...emptyCustomLine(),
      kind: "product" as const,
      product_key: "p",
      catalogue_price: 250,
      quantity: "1",
    };
    expect(linesToInput([product])[0]).toMatchObject({ product_key: "p", unit_price: null });
    expect(linesToInput([{ ...product, unit_price: "200" }])[0]).toMatchObject({
      unit_price: "200",
    });
  });
});

describe("new order", () => {
  const productsPage = {
    results: [
      {
        product_key: "kent_fine_touch:p-1",
        channel_code: "kent_fine_touch",
        name_ar: "صينية",
        name_en: "Walnut tray",
        is_set: false,
        piece_count: null,
        status: "active",
        price_currency: "EGP",
        price_min: "1200.00",
        price_max: "1200.00",
        price_on_request: false,
        availability_state: "in_stock",
        available_qty: 4,
        variants: 0,
      },
    ],
    count: 1,
    page: 1,
    page_size: 8,
    facets: [],
  };
  const customersPage = {
    results: [
      {
        customer_id: CUSTOMER_ID,
        customer_type: "individual",
        display_name: "Mona Adel",
        status: "active",
        lifecycle_stage: "customer",
        source_system: "engagement_center",
        primary_phone: "01000000000",
        channel_codes: [],
        created_at: "2026-12-01T10:00:00Z",
      },
    ],
    count: 1,
    page: 1,
    page_size: 8,
  };

  function api(flags: Record<string, boolean> = {}) {
    return (call: Call): Reply | undefined => {
      if (call.path === "/api/v1/crm/sales-desk/vocabulary/")
        return { status: 200, body: vocabulary(flags) };
      if (call.path === "/api/v1/crm/sales-desk/staff/")
        return { status: 200, body: { sales: [person], cases: [person] } };
      if (call.path === "/api/v1/crm/products/") return { status: 200, body: productsPage };
      if (call.path === "/api/v1/crm/customers/" && call.method === "GET")
        return { status: 200, body: customersPage };
      if (call.path === "/api/v1/crm/orders/" && call.method === "POST")
        return { status: 201, body: order() };
      if (call.path === `/api/v1/crm/orders/${ORDER_ID}/`) return { status: 200, body: order() };
      return undefined;
    };
  }

  it("previews the totals, keeps catalogue prices read-only and sends one request key", async () => {
    const user = userEvent.setup();
    const calls = mockApi(AGENT_PERMS, api());
    const router = renderApp("/crm/orders/new");
    await user.type(await screen.findByTestId("customer-search"), "Mona");
    await user.click(await screen.findByTestId("customer-option"));
    expect(screen.getByTestId("picked-customer")).toHaveTextContent("Mona Adel");

    await user.type(screen.getByTestId("product-search"), "tray");
    await user.click(await screen.findByTestId("product-option"));
    const row = screen.getByTestId("line-row");
    expect(within(row).getByTestId("line-stock")).toHaveTextContent("not reserved");
    // Without override_price the price cannot be changed; without apply_discount no discount.
    expect(within(row).getByTestId("line-price")).toHaveAttribute("readonly");
    expect(within(row).queryByTestId("line-discount")).toBeNull();
    expect(screen.queryByTestId("document-discount")).toBeNull();
    expect(screen.queryByTestId("add-custom-line")).toBeNull();

    const quantity = within(row).getByTestId("line-quantity");
    await user.clear(quantity);
    await user.type(quantity, "2");
    await user.type(screen.getByTestId("delivery-charge"), "100");
    expect(screen.getByTestId("totals-subtotal")).toHaveTextContent("2,400");
    expect(screen.getByTestId("totals-total")).toHaveTextContent("2,500");

    await user.dblClick(screen.getByTestId("document-save"));
    await waitFor(() => expect(router.state.location.pathname).toBe(`/crm/orders/${ORDER_ID}`));
    const posts = calls.filter((c) => c.method === "POST" && c.path === "/api/v1/crm/orders/");
    expect(posts.length).toBeGreaterThanOrEqual(1);
    const keys = new Set(posts.map((c) => (c.body as { request_key: string }).request_key));
    expect(keys.size).toBe(1);
    expect([...keys][0]).toMatch(UUID);
    expect(posts[0]?.body).toMatchObject({
      customer_id: CUSTOMER_ID,
      sales_channel: "phone",
      delivery_charge: "100",
      lines: [{ product_key: "kent_fine_touch:p-1", quantity: 2, unit_price: null }],
    });
  });

  it("offers custom lines and discounts only with the matching permissions", async () => {
    mockApi(AGENT_PERMS, api({ override_price: true, apply_discount: true }));
    renderApp("/crm/orders/new");
    expect(await screen.findByTestId("add-custom-line")).toBeInTheDocument();
    expect(screen.getByTestId("document-discount")).toBeInTheDocument();
  });
});

describe("order page", () => {
  function api(current: () => unknown, onPost?: (call: Call) => Reply) {
    return (call: Call): Reply | undefined => {
      if (call.path === "/api/v1/crm/sales-desk/vocabulary/")
        return { status: 200, body: vocabulary() };
      if (call.path === "/api/v1/crm/sales-desk/staff/")
        return { status: 200, body: { sales: [person], cases: [person] } };
      if (call.method === "POST" && onPost) return onPost(call);
      if (call.path === `/api/v1/crm/orders/${ORDER_ID}/`) return { status: 200, body: current() };
      return undefined;
    };
  }

  it("shows the server's transitions, flags changed prices and hides verification", async () => {
    mockApi(
      AGENT_PERMS,
      api(() => order()),
    );
    renderApp(`/crm/orders/${ORDER_ID}`);
    const transitions = await screen.findByTestId("order-transitions");
    expect(
      within(transitions)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Start preparing", "Mark ready for dispatch", "Mark as delivered"]);
    expect(screen.queryByTestId("order-status-cancelled")).toBeNull();
    expect(screen.getByTestId("price-overridden")).toHaveTextContent("Catalogue price");
    expect(screen.getByTestId("order-financial")).toHaveTextContent("Balance due");
    expect(screen.getAllByTestId("payment-row")).toHaveLength(1);
    expect(screen.queryByTestId("payment-verify")).toBeNull();
    expect(screen.queryByTestId("payment-void")).toBeNull();
    expect(screen.getByTestId("payment-record-open")).toBeInTheDocument();
    expect(screen.getByTestId("order-new-case")).toHaveAttribute(
      "href",
      `/crm/cases/new?customer=${CUSTOMER_ID}&order=${ORDER_ID}`,
    );
  });

  it("asks a reason to cancel and sends the loaded version", async () => {
    const user = userEvent.setup();
    const calls = mockApi(
      AGENT_PERMS,
      api(
        () => order({ allowed_transitions: ["preparing", "cancelled"] }),
        () => ({ status: 200, body: order({ status: "cancelled", allowed_transitions: [] }) }),
      ),
    );
    renderApp(`/crm/orders/${ORDER_ID}`);
    await user.click(await screen.findByTestId("order-status-cancelled"));
    const dialog = await screen.findByTestId("confirm-dialog");
    const accept = within(dialog).getByTestId("confirm-accept");
    expect(accept).toBeDisabled();
    await user.type(within(dialog).getByTestId("confirm-reason"), "Customer changed plans");
    await user.click(accept);
    await waitFor(() =>
      expect(calls.find((c) => c.path === `/api/v1/crm/orders/${ORDER_ID}/status/`)?.body).toEqual({
        status: "cancelled",
        reason: "Customer changed plans",
        expected_version: 3,
      }),
    );
  });

  it("shows verification to employees who may verify payments", async () => {
    mockApi(
      AGENT_PERMS,
      api(() =>
        order({
          actions: { ...order().actions, verify_payments: true },
          payments: [{ ...order().payments[0], can_verify: true, can_void: true }],
        }),
      ),
    );
    renderApp(`/crm/orders/${ORDER_ID}`);
    expect(await screen.findByTestId("payment-verify")).toBeInTheDocument();
    expect(screen.getByTestId("payment-void")).toBeInTheDocument();
  });

  it("reports a record changed by someone else", async () => {
    const user = userEvent.setup();
    mockApi(
      AGENT_PERMS,
      api(
        () => order(),
        () => ({
          status: 409,
          body: { error: { code: "record_changed", message: "changed", fields: {} } },
        }),
      ),
    );
    renderApp(`/crm/orders/${ORDER_ID}`);
    await user.click(await screen.findByTestId("order-status-preparing"));
    await user.click(
      within(await screen.findByTestId("confirm-dialog")).getByTestId("confirm-accept"),
    );
    expect(await screen.findByTestId("action-error")).toHaveTextContent("changed by someone else");
  });
});

describe("order side panel", () => {
  it("opens an order from the filtered list, acts in the panel and returns to the same list", async () => {
    const user = userEvent.setup();
    let current = order({ allowed_transitions: ["preparing", "cancelled"] });
    const calls = mockApi(AGENT_PERMS, (call) => {
      if (call.path === "/api/v1/crm/sales-desk/vocabulary/")
        return { status: 200, body: vocabulary() };
      if (call.path === "/api/v1/crm/sales-desk/staff/")
        return { status: 200, body: { sales: [person], cases: [person] } };
      if (call.path === "/api/v1/crm/orders/" && call.method === "GET")
        return { status: 200, body: { count: 1, page: 1, page_size: 25, items: [current] } };
      if (call.path === `/api/v1/crm/orders/${ORDER_ID}/status/`) {
        current = order({ status: "preparing", allowed_transitions: [] });
        return { status: 200, body: current };
      }
      if (call.path === `/api/v1/crm/orders/${ORDER_ID}/`) return { status: 200, body: current };
      return undefined;
    });
    const router = renderApp("/crm/orders?q=SO-1001");
    const link = await screen.findByTestId("order-open");
    // A real link for a new tab; a plain click opens the side panel on the same page.
    expect(link).toHaveAttribute("href", `/crm/orders/${ORDER_ID}`);
    const listReads = () =>
      calls.filter((c) => c.path === "/api/v1/crm/orders/" && c.method === "GET").length;
    const before = listReads();
    await user.click(link);
    const drawer = await screen.findByTestId("drill-drawer");
    expect(router.state.location.pathname).toBe("/crm/orders");
    expect(router.state.location.search).toBe("?q=SO-1001");
    await within(drawer).findByTestId("order-detail");
    // Opening the record changes nothing.
    expect(calls.filter((c) => c.method !== "GET")).toEqual([]);
    await user.click(within(drawer).getByTestId("order-status-preparing"));
    await user.click(
      within(await screen.findByTestId("confirm-dialog")).getByTestId("confirm-accept"),
    );
    await waitFor(() =>
      expect(calls.some((c) => c.path === `/api/v1/crm/orders/${ORDER_ID}/status/`)).toBe(true),
    );
    // The list behind the panel is refreshed without leaving the page.
    await waitFor(() => expect(listReads()).toBeGreaterThan(before));
    await user.click(within(screen.getByTestId("drill-drawer")).getByTestId("drill-drawer-close"));
    await waitFor(() => expect(screen.queryByTestId("drill-drawer")).toBeNull());
    expect(router.state.location.pathname).toBe("/crm/orders");
    expect(router.state.location.search).toBe("?q=SO-1001");
    expect(screen.getByTestId("order-open")).toBeInTheDocument();
  });
});

describe("quotation conversion", () => {
  it("converts an accepted quotation and opens the new order", async () => {
    const user = userEvent.setup();
    const calls = mockApi(AGENT_PERMS, (call) => {
      if (call.path === "/api/v1/crm/sales-desk/vocabulary/")
        return { status: 200, body: vocabulary() };
      if (call.path === `/api/v1/crm/quotations/${QUOTE_ID}/convert/`)
        return { status: 201, body: order({ quotation: { id: QUOTE_ID, number: "QT-2001" } }) };
      if (call.path === `/api/v1/crm/quotations/${QUOTE_ID}/`)
        return { status: 200, body: quotation() };
      if (call.path === `/api/v1/crm/orders/${ORDER_ID}/`)
        return { status: 200, body: order({ quotation: { id: QUOTE_ID, number: "QT-2001" } }) };
      return undefined;
    });
    const router = renderApp(`/crm/quotations/${QUOTE_ID}`);
    const actions = await screen.findByTestId("quotation-actions");
    // Accepted: cancel and convert are offered; "superseded" is reached through a revision.
    expect(within(actions).getByTestId("quotation-cancelled")).toBeInTheDocument();
    expect(within(actions).queryByTestId("quotation-superseded")).toBeNull();
    expect(screen.queryByTestId("quotation-edit")).toBeNull();
    await user.click(within(actions).getByTestId("quotation-convert"));
    await user.click(await screen.findByTestId("convert-save"));
    await waitFor(() => expect(router.state.location.pathname).toBe(`/crm/orders/${ORDER_ID}`));
    const convert = calls.find((c) => c.path.endsWith("/convert/"));
    expect(convert?.body).toMatchObject({ expected_version: 2 });
    expect((convert?.body as { request_key: string }).request_key).toMatch(UUID);
  });
});

describe("service case", () => {
  it("requires a resolution to resolve a case", async () => {
    const user = userEvent.setup();
    const calls = mockApi(AGENT_PERMS, (call) => {
      if (call.path === "/api/v1/crm/sales-desk/vocabulary/")
        return { status: 200, body: vocabulary() };
      if (call.path === "/api/v1/crm/sales-desk/staff/")
        return { status: 200, body: { sales: [person], cases: [person] } };
      if (call.path === `/api/v1/crm/cases/${CASE_ID}/status/`)
        return {
          status: 200,
          body: serviceCase({ status: "resolved", resolution: "Replaced", version: 5 }),
        };
      if (call.path === `/api/v1/crm/cases/${CASE_ID}/`)
        return { status: 200, body: serviceCase() };
      return undefined;
    });
    renderApp(`/crm/cases/${CASE_ID}`);
    await user.click(await screen.findByTestId("case-status-resolved"));
    const save = screen.getByTestId("case-status-save");
    expect(save).toBeDisabled();
    await user.type(screen.getByTestId("case-status-text"), "Replaced the tray");
    expect(save).toBeEnabled();
    await user.click(save);
    await waitFor(() =>
      expect(calls.find((c) => c.path.endsWith("/status/"))?.body).toEqual({
        status: "resolved",
        expected_version: 4,
        resolution: "Replaced the tray",
      }),
    );
  });
});

describe("navigation", () => {
  it("shows sales desk destinations only to employees with sales desk permissions", async () => {
    mockApi(AGENT_PERMS, () => undefined);
    renderApp("/account");
    const nav = await screen.findByTestId("app-navigation");
    expect(within(nav).getByRole("link", { name: "Direct orders" })).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Service cases" })).toBeInTheDocument();
  });

  it("hides them from employees without those permissions", async () => {
    mockApi(["business.view_customers"], () => undefined);
    renderApp("/account");
    const nav = await screen.findByTestId("app-navigation");
    expect(within(nav).queryByRole("link", { name: "Direct orders" })).toBeNull();
    expect(within(nav).queryByRole("link", { name: "Quotations" })).toBeNull();
    expect(within(nav).queryByRole("link", { name: "Service cases" })).toBeNull();
  });
});

describe("audit labels", () => {
  const ACTIONS = [
    "orders.quotation_created",
    "orders.quotation_updated",
    "orders.quotation_sent",
    "orders.quotation_accepted",
    "orders.quotation_rejected",
    "orders.quotation_cancelled",
    "orders.quotation_revised",
    "orders.quotation_converted",
    "orders.quotation_expired",
    "orders.quotation_reassigned",
    "orders.reservation_created",
    "orders.reservation_requested",
    "orders.reservation_confirmed",
    "orders.reservation_expired",
    "orders.reservation_cancelled",
    "orders.reservation_converted",
    "orders.reservation_reassigned",
    "orders.order_created",
    "orders.order_updated",
    "orders.order_status_changed",
    "orders.order_cancelled",
    "orders.order_reassigned",
    "orders.payment_recorded",
    "orders.payment_verified",
    "orders.payment_voided",
    "orders.refund_requested",
    "orders.refund_initiated",
    "orders.refund_completed",
    "orders.refund_cancelled",
    "orders.case_created",
    "orders.case_updated",
    "orders.case_open",
    "orders.case_in_progress",
    "orders.case_waiting_customer",
    "orders.case_resolved",
    "orders.case_closed",
    "orders.case_cancelled",
    "orders.case_note_added",
    "orders.work_transferred",
    "leads.opportunity_pipeline_updated",
    "leads.opportunity_lost",
    "leads.opportunity_won",
    "leads.opportunities_transferred",
    "business.customer_acquisition_updated",
  ];

  it.each([
    ["en", en],
    ["ar", ar],
  ] as const)("labels every sales desk audit action in %s", (_lang, locale) => {
    const actions = (locale.audit as unknown as { actions: Record<string, Record<string, string>> })
      .actions;
    for (const action of ACTIONS) {
      const [group = "", key = ""] = action.split(".");
      expect(actions[group]?.[key], action).toBeTruthy();
    }
  });
});

describe("responsible employee filter", () => {
  it("offers Everyone, Mine and each employee in one filter and keeps the mine=1 links", async () => {
    const user = userEvent.setup();
    const calls = mockApi(AGENT_PERMS, (call) => {
      if (call.path === "/api/v1/crm/sales-desk/vocabulary/")
        return { status: 200, body: vocabulary({ view_all: true, supervise_work: true }) };
      if (call.path === "/api/v1/crm/sales-desk/staff/")
        return { status: 200, body: { sales: [person], cases: [person] } };
      if (call.path === "/api/v1/crm/quotations/" && call.method === "GET")
        return { status: 200, body: { count: 0, page: 1, page_size: 25, items: [] } };
      return undefined;
    });
    // A My work link: the combined filter shows "Mine".
    const router = renderApp("/crm/quotations?mine=1");
    const filter = await screen.findByRole("combobox", { name: "Responsible employee" });
    await waitFor(() => expect(filter).toHaveDisplayValue("Mine"));
    // Only one employee filter on the page.
    expect(screen.getAllByRole("combobox", { name: /Responsible/ })).toHaveLength(1);
    expect(
      within(filter)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["Everyone", "Mine", "Agent One"]);
    await user.selectOptions(filter, "u-1");
    await waitFor(() => expect(router.state.location.search).toContain("responsible_id=u-1"));
    expect(router.state.location.search).not.toContain("mine=1");
    const lastList = calls.filter((c) => c.path === "/api/v1/crm/quotations/").at(-1);
    expect(lastList?.search.get("responsible_id")).toBe("u-1");
  });
});
