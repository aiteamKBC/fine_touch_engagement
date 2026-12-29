/**
 * Sales desk workflow refinements (B044): order actions as verbs with explained confirmations,
 * segregation of duties on payment verification, the payment state kept apart from the order
 * status, quotation validity and revision confirmation, reservations prepared from a quotation,
 * quotations prepared from a website quote request, service case defaults and order selection,
 * and the documents of an opportunity. All data is fictitious; the server is mocked.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n from "../i18n";
import { OpportunityDetailView } from "./crm/QuotesPages";

const ORDER_ID = "11111111-1111-4111-8111-111111111111";
const QUOTE_ID = "22222222-2222-4222-8222-222222222222";
const CUSTOMER_ID = "44444444-4444-4444-8444-444444444444";
const OPPORTUNITY_ID = "55555555-5555-4555-8555-555555555555";
const RESERVATION_ID = "66666666-6666-4666-8666-666666666666";
const QUOTE_KEY = "kent_wnl:quote:7";

const AGENT_PERMS = [
  "business.view_customers",
  "business.view_catalogue",
  "business.view_quotes",
  "orders.manage_orders",
  "orders.record_payments",
  "orders.manage_cases",
];

function sessionUser(permissions: string[]) {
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
    sales_channels: ["phone", "showroom"],
    acquisition_channels: ["phone"],
    payment_methods: ["cash"],
    quotation_statuses: ["draft", "sent", "accepted", "cancelled"],
    reservation_statuses: ["inquiry", "requested", "confirmed", "cancelled"],
    order_statuses: ["confirmed", "preparing", "delivered", "completed", "cancelled"],
    refund_statuses: ["requested"],
    case_categories: ["complaint", "other"],
    case_priorities: ["low", "normal", "high"],
    case_statuses: ["open", "in_progress", "waiting_customer", "resolved", "closed"],
    opportunity_stages: ["new", "proposal"],
    lost_reasons: ["price"],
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
  unit_price: "1200.00",
  quantity: 2,
  discount_amount: "0.00",
  line_total: "2400.00",
  price_overridden: false,
};

const payment = {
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
  recorded_by_me: false,
  can_verify: false,
  can_void: false,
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
    subtotal: "2400.00",
    discount_total: "0.00",
    delivery_charge: "0.00",
    total: "2400.00",
    sale_key: null,
    paid: "500.00",
    verified: "0.00",
    balance_due: "1900.00",
    payment_state: "partly_paid",
    awaiting_verification: "500.00",
    scheduled_delivery_date: "2026-12-30",
    delivery_address: "12 Nile Street, Cairo",
    delivered_at: null,
    quotation: null,
    reservation: null,
    completed_at: null,
    cancelled_at: null,
    cancel_reason: null,
    lines: [line],
    financial: { total: "2400.00", paid: "500.00", balance_due: "1900.00" },
    payments: [payment],
    refunds: [],
    events: [],
    cases: [],
    allowed_transitions: ["preparing", "delivered", "cancelled"],
    editable: false,
    actions: {
      record_payment: true,
      verify_payments: false,
      request_refund: false,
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
    status: "sent",
    customer,
    opportunity_id: OPPORTUNITY_ID,
    sales_channel: "showroom",
    responsible: person,
    created_by: person,
    currency: "EGP",
    notes: "Customer prefers walnut",
    version: 2,
    created_at: "2026-12-18T10:00:00Z",
    updated_at: "2026-12-19T10:00:00Z",
    subtotal: "2400.00",
    discount_total: "0.00",
    delivery_charge: "0.00",
    total: "2400.00",
    revision: 1,
    valid_until: "2026-12-20",
    validity: "past",
    sent_at: "2026-12-18T12:00:00Z",
    decided_at: null,
    decision_reason: null,
    revises: null,
    revised_by: null,
    order: null,
    lines: [line],
    allowed_transitions: ["accepted", "cancelled"],
    ...extra,
  };
}

function reservation() {
  return {
    id: RESERVATION_ID,
    number: "RS-3001",
    status: "inquiry",
    customer,
    opportunity_id: OPPORTUNITY_ID,
    sales_channel: "showroom",
    responsible: person,
    created_by: person,
    currency: "EGP",
    notes: null,
    version: 1,
    created_at: "2026-12-21T10:00:00Z",
    updated_at: "2026-12-21T10:00:00Z",
    reserved_until: null,
    closed_at: null,
    quotation_id: QUOTE_ID,
    close_reason: null,
    order: null,
    lines: [line],
    estimated_total: "2400.00",
    allowed_transitions: ["requested", "cancelled"],
    stock_reserved: false,
  };
}

const page = <T,>(items: T[]) => ({ count: items.length, page: 1, page_size: 25, items });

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
          ? { status: 200, body: { state: "authenticated", user: sessionUser(permissions) } }
          : call.path === "/api/v1/crm/channels/"
            ? { status: 200, body: { channels: [] } }
            : call.path === "/api/v1/crm/sales-desk/staff/"
              ? { status: 200, body: { sales: [person], cases: [person] } }
              : (extra(call) ?? {
                  status: 404,
                  body: { error: { code: "not_found", message: "" } },
                });
      return Promise.resolve(new Response(JSON.stringify(reply.body), { status: reply.status }));
    }),
  );
  return calls;
}

function withVocabulary(flags: Record<string, boolean>, rest: (call: Call) => Reply | undefined) {
  return (call: Call): Reply | undefined =>
    call.path === "/api/v1/crm/sales-desk/vocabulary/"
      ? { status: 200, body: vocabulary(flags) }
      : rest(call);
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

describe("order actions", () => {
  it("names each transition as an action and explains a delivery before confirming it", async () => {
    const user = userEvent.setup();
    const calls = mockApi(
      AGENT_PERMS,
      withVocabulary({}, (call) =>
        call.path === `/api/v1/crm/orders/${ORDER_ID}/`
          ? { status: 200, body: order() }
          : undefined,
      ),
    );
    renderApp(`/crm/orders/${ORDER_ID}`);
    const transitions = await screen.findByTestId("order-transitions");
    expect(
      within(transitions)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Start preparing", "Mark as delivered", "Cancel order"]);
    await user.click(screen.getByTestId("order-status-delivered"));
    const dialog = await screen.findByTestId("confirm-dialog");
    expect(dialog).toHaveTextContent("does not record or verify any payment");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(calls.some((c) => c.path.endsWith("/status/"))).toBe(false);
  });

  it("requires a reason and warns before cancelling", async () => {
    const user = userEvent.setup();
    mockApi(
      AGENT_PERMS,
      withVocabulary({}, (call) =>
        call.path === `/api/v1/crm/orders/${ORDER_ID}/`
          ? { status: 200, body: order() }
          : undefined,
      ),
    );
    renderApp(`/crm/orders/${ORDER_ID}`);
    await user.click(await screen.findByTestId("order-status-cancelled"));
    const dialog = await screen.findByTestId("confirm-dialog");
    expect(dialog).toHaveTextContent("cannot be reopened");
    expect(within(dialog).getByTestId("confirm-accept")).toBeDisabled();
  });
});

describe("order payments", () => {
  it("keeps the payment state apart from the status and never shows recorded money as verified", async () => {
    mockApi(
      AGENT_PERMS,
      withVocabulary({}, (call) =>
        call.path === `/api/v1/crm/orders/${ORDER_ID}/`
          ? { status: 200, body: order() }
          : undefined,
      ),
    );
    renderApp(`/crm/orders/${ORDER_ID}`);
    const summary = await screen.findByTestId("order-payment-summary");
    expect(summary).toHaveTextContent("Partly paid");
    expect(screen.getByTestId("order-awaiting-verification")).toHaveTextContent(
      "Awaiting verification",
    );
    expect(screen.getByTestId("payment-row")).toHaveTextContent("Recorded – awaiting verification");
  });

  it("hides verification of a payment the employee recorded and explains why", async () => {
    mockApi(
      AGENT_PERMS,
      withVocabulary({ verify_payments: true }, (call) =>
        call.path === `/api/v1/crm/orders/${ORDER_ID}/`
          ? {
              status: 200,
              body: order({
                actions: { ...order().actions, verify_payments: true },
                payments: [{ ...payment, recorded_by_me: true, can_verify: false, can_void: true }],
              }),
            }
          : undefined,
      ),
    );
    renderApp(`/crm/orders/${ORDER_ID}`);
    expect(await screen.findByTestId("payment-own-note")).toHaveTextContent(
      "Another employee must verify this payment.",
    );
    expect(screen.queryByTestId("payment-verify")).toBeNull();
    expect(screen.getByTestId("payment-void")).toBeInTheDocument();
  });
});

describe("orders list", () => {
  it("sends the payment filter and shows payment state and delivery columns", async () => {
    const calls = mockApi(
      AGENT_PERMS,
      withVocabulary({}, (call) =>
        call.path === "/api/v1/crm/orders/" ? { status: 200, body: page([order()]) } : undefined,
      ),
    );
    renderApp("/crm/orders?payment=awaiting_verification&delivery=overdue");
    expect(await screen.findByTestId("order-payment-state")).toHaveTextContent("Partly paid");
    expect(screen.getByTestId("orders-table")).toHaveTextContent("12 Nile Street, Cairo");
    const list = calls.find((c) => c.path === "/api/v1/crm/orders/");
    expect(list?.search.get("payment_state")).toBe("awaiting_verification");
    expect(list?.search.get("delivery")).toBe("overdue");
    // A secondary filter in use keeps the folded filters open.
    expect(screen.getByLabelText("Delivery")).toHaveValue("overdue");
  });
});

describe("quotations", () => {
  it("shows the validity and confirms before creating a revision", async () => {
    const user = userEvent.setup();
    const calls = mockApi(
      AGENT_PERMS,
      withVocabulary({}, (call) =>
        call.path === `/api/v1/crm/quotations/${QUOTE_ID}/`
          ? { status: 200, body: quotation() }
          : undefined,
      ),
    );
    renderApp(`/crm/quotations/${QUOTE_ID}`);
    expect(await screen.findByTestId("validity-badge")).toHaveTextContent("Validity passed");
    await user.click(await screen.findByTestId("quotation-revise"));
    const dialog = await screen.findByTestId("confirm-dialog");
    expect(dialog).toHaveTextContent("replaced by the revision");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(calls.some((c) => c.path.endsWith("/revise/"))).toBe(false);
  });

  it("offers a reservation for an accepted quotation", async () => {
    mockApi(
      AGENT_PERMS,
      withVocabulary({}, (call) =>
        call.path === `/api/v1/crm/quotations/${QUOTE_ID}/`
          ? {
              status: 200,
              body: quotation({ status: "accepted", validity: null, allowed_transitions: [] }),
            }
          : undefined,
      ),
    );
    renderApp(`/crm/quotations/${QUOTE_ID}`);
    expect(await screen.findByTestId("quotation-reserve")).toHaveAttribute(
      "href",
      `/crm/reservations/new?quotation=${QUOTE_ID}&customer=${CUSTOMER_ID}`,
    );
  });
});

describe("reservation from a quotation", () => {
  it("starts with the quotation's customer, items and notes and sends its id", async () => {
    const user = userEvent.setup();
    const calls = mockApi(
      AGENT_PERMS,
      withVocabulary({}, (call) => {
        if (call.path === `/api/v1/crm/quotations/${QUOTE_ID}/`)
          return { status: 200, body: quotation({ status: "accepted" }) };
        if (call.path === "/api/v1/crm/reservations/" && call.method === "POST")
          return { status: 201, body: reservation() };
        if (call.path === `/api/v1/crm/reservations/${RESERVATION_ID}/`)
          return { status: 200, body: reservation() };
        return undefined;
      }),
    );
    const router = renderApp(`/crm/reservations/new?quotation=${QUOTE_ID}&customer=${CUSTOMER_ID}`);
    expect(await screen.findByTestId("document-source")).toHaveTextContent("QT-2001");
    expect(screen.getByTestId("picked-customer")).toHaveTextContent("Mona Adel");
    expect(screen.getAllByTestId("line-row")).toHaveLength(1);
    expect(screen.getByTestId("linked-opportunity")).toBeInTheDocument();
    await user.click(screen.getByTestId("document-save"));
    await waitFor(() =>
      expect(router.state.location.pathname).toBe(`/crm/reservations/${RESERVATION_ID}`),
    );
    const post = calls.find((c) => c.path === "/api/v1/crm/reservations/" && c.method === "POST");
    expect(post?.body).toMatchObject({
      quotation_id: QUOTE_ID,
      customer_id: CUSTOMER_ID,
      opportunity_id: OPPORTUNITY_ID,
      notes: "Customer prefers walnut",
      sales_channel: "showroom",
      lines: [{ product_key: "kent_fine_touch:p-1", quantity: 2 }],
    });
  });
});

describe("website quote request", () => {
  it("offers a quotation and the sales workspace for a linked customer", async () => {
    mockApi(
      AGENT_PERMS,
      withVocabulary({}, (call) =>
        call.path === `/api/v1/crm/quotes/${QUOTE_KEY}/`
          ? {
              status: 200,
              body: {
                quote_key: QUOTE_KEY,
                channel_code: "kent_wnl",
                source_reference: "Q-7",
                source_status: "NEW",
                request_kind: null,
                customer_id: CUSTOMER_ID,
                customer_name: "Mona Adel",
                opportunity_id: null,
                product_key: null,
                product_name_ar: null,
                product_name_en: null,
                quantity: 1,
                confidential: false,
                requested_at: "2026-12-20T10:00:00Z",
                is_test: false,
                assignment: null,
                detail: null,
                identity_review: null,
                can_assign: false,
              },
            }
          : undefined,
      ),
    );
    renderApp(`/crm/quotes/${encodeURIComponent(QUOTE_KEY)}`);
    expect(await screen.findByTestId("quote-create-quotation")).toHaveAttribute(
      "href",
      `/crm/quotations/new?quote=${encodeURIComponent(QUOTE_KEY)}&customer=${CUSTOMER_ID}`,
    );
    expect(screen.getByTestId("quote-continue-workspace")).toHaveAttribute(
      "href",
      `/crm/workspace?customer=${CUSTOMER_ID}`,
    );
  });
});

describe("service cases", () => {
  it("lists unresolved cases by default", async () => {
    const calls = mockApi(
      AGENT_PERMS,
      withVocabulary({}, (call) =>
        call.path === "/api/v1/crm/cases/" ? { status: 200, body: page([]) } : undefined,
      ),
    );
    renderApp("/crm/cases");
    await waitFor(() =>
      expect(calls.find((c) => c.path === "/api/v1/crm/cases/")?.search.get("status")).toBe(
        "open,in_progress,waiting_customer",
      ),
    );
    expect(screen.getByLabelText("Status")).toHaveValue("open,in_progress,waiting_customer");
  });

  it("offers the chosen customer's orders and clears the choice when the customer changes", async () => {
    const user = userEvent.setup();
    const calls = mockApi(
      AGENT_PERMS,
      withVocabulary({}, (call) => {
        if (call.path === "/api/v1/crm/customers/")
          return {
            status: 200,
            body: {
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
            },
          };
        if (call.path === "/api/v1/crm/orders/") return { status: 200, body: page([order()]) };
        return undefined;
      }),
    );
    renderApp("/crm/cases/new");
    expect(screen.queryByTestId("case-order-select")).toBeNull();
    await user.type(await screen.findByTestId("customer-search"), "Mona");
    await user.click(await screen.findByTestId("customer-option"));
    const select = await screen.findByTestId("case-order-select");
    await waitFor(() => expect(within(select).getAllByRole("option")).toHaveLength(2));
    expect(calls.find((c) => c.path === "/api/v1/crm/orders/")?.search.get("customer_id")).toBe(
      CUSTOMER_ID,
    );
    await user.selectOptions(select, ORDER_ID);
    expect(select).toHaveValue(ORDER_ID);
    await user.click(screen.getByRole("button", { name: "Change customer" }));
    expect(screen.queryByTestId("case-order-select")).toBeNull();
    await user.type(screen.getByTestId("customer-search"), "Mona");
    await user.click(await screen.findByTestId("customer-option"));
    expect(await screen.findByTestId("case-order-select")).toHaveValue("");
    // Without supervision rights the case is assigned to the employee who creates it.
    expect(screen.getByTestId("case-owner-self")).toBeInTheDocument();
  });
});

describe("opportunity documents", () => {
  it("lists the documents prepared for the opportunity and links to the sales workspace", async () => {
    mockApi(
      AGENT_PERMS,
      withVocabulary({}, (call) => {
        if (call.path === `/api/v1/crm/opportunities/${OPPORTUNITY_ID}/`)
          return {
            status: 200,
            body: {
              id: OPPORTUNITY_ID,
              kind: "quote_request",
              status: "open",
              source_channel: "website",
              channel_code: null,
              customer_id: CUSTOMER_ID,
              customer_name: "Mona Adel",
              interest_summary: "Trays",
              follow_up_due_at: "2026-12-29T09:00:00Z",
              follow_up_done_at: null,
              created_at: "2026-12-18T09:00:00Z",
              registration: null,
              contact_name: null,
              closed_at: null,
              updated_at: null,
              is_test: false,
              owner_name: "Agent One",
              created_by_name: "Agent One",
              origin_call_id: null,
              stage: "proposal",
              estimated_value: null,
              lost_reason: null,
              close_note: null,
              quote_requests: [],
              origin_call: null,
            },
          };
        if (call.path === `/api/v1/crm/opportunities/${OPPORTUNITY_ID}/documents/`)
          return {
            status: 200,
            body: { quotations: [quotation()], reservations: [], orders: [order()] },
          };
        return undefined;
      }),
    );
    const client = createQueryClient();
    client.setQueryDefaults([], { retry: false });
    const router = createMemoryRouter(
      [{ path: "*", element: <OpportunityDetailView opportunityId={OPPORTUNITY_ID} /> }],
      { initialEntries: ["/"] },
    );
    render(
      <Providers client={client}>
        <RouterProvider router={router} />
      </Providers>,
    );
    const list = await screen.findByTestId("opportunity-documents");
    expect(within(list).getByRole("link", { name: "QT-2001" })).toHaveAttribute(
      "href",
      `/crm/quotations/${QUOTE_ID}`,
    );
    expect(within(list).getByRole("link", { name: "SO-1001" })).toHaveAttribute(
      "href",
      `/crm/orders/${ORDER_ID}`,
    );
    expect(screen.getByTestId("opportunity-continue-workspace")).toHaveAttribute(
      "href",
      `/crm/workspace?customer=${CUSTOMER_ID}&opportunity=${OPPORTUNITY_ID}`,
    );
    expect(screen.getByText("Next follow-up")).toBeInTheDocument();
  });
});
