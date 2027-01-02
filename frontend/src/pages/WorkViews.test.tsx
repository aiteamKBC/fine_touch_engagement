/**
 * Work views (B044): "My work" sections by permission with links to filtered lists, the payments
 * to verify queue (individual verification only, never offered on the employee's own payment,
 * totals per currency), Team workload follow-up supervision, and the agent page when no
 * telephone service is connected (call controls hidden, follow-ups kept with workspace links).
 * All data is fictitious; the server is mocked.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n from "../i18n";

const CUSTOMER_ID = "44444444-4444-4444-8444-444444444444";
const ORDER_ID = "11111111-1111-4111-8111-111111111111";
const FOLLOW_UP_ID = "55555555-5555-4555-8555-555555555555";

type Call = { path: string; method: string; body: unknown };
type Reply = { status: number; body: unknown };

function sessionUser(permissions: string[], role = "agent") {
  return {
    id: "u-1",
    email: "person@example.com",
    full_name: "Agent One",
    role,
    preferred_language: "en",
    permissions,
    mfa_enabled: role === "super_admin",
    last_login: null,
  };
}

function mockApi(permissions: string[], extra: (call: Call) => Reply | undefined, role?: string) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(typeof input === "string" ? input : input.toString(), "http://test");
      const call: Call = {
        path: decodeURIComponent(url.pathname),
        method: (init?.method ?? "GET").toUpperCase(),
        body: typeof init?.body === "string" ? JSON.parse(init.body) : null,
      };
      calls.push(call);
      const reply: Reply =
        call.path === "/api/v1/auth/session/"
          ? {
              status: 200,
              body: { state: "authenticated", user: sessionUser(permissions, role) },
            }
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

const AGENT = [
  "accounts.access_agent_workspace",
  "calls.handle_calls",
  "business.view_customers",
  "orders.manage_orders",
  "orders.record_payments",
  "orders.manage_cases",
];

function myWork(overrides: Record<string, unknown> = {}) {
  return {
    generated_at: "2026-12-28T08:00:00Z",
    telephony: { configured: false, test_mode: false, state: "not_configured", available: false },
    follow_ups: { overdue: 2, today: 1, upcoming: 0 },
    callbacks: null,
    sales: {
      opportunities_open: 3,
      quotations: { open: 4, accepted: 1, expiring: 1, past: 2 },
      reservations: { active: 1, expiring: 0, past: 0 },
      orders: {
        awaiting_fulfilment: 5,
        delivery_overdue: 1,
        delivery_today: 0,
        delivery_exceptions: 0,
      },
    },
    payments: { recorded_awaiting_verification: 2 },
    cases: { unresolved: 3, overdue: 1, urgent: 1 },
    finance: null,
    review: null,
    team: null,
    ...overrides,
  };
}

describe("My work", () => {
  it("is the landing page and links every count to the matching filtered list", async () => {
    mockApi(AGENT, (call) =>
      call.path === "/api/v1/crm/my-work/" ? { status: 200, body: myWork() } : undefined,
    );
    const router = renderApp("/");
    await waitFor(() => expect(router.state.location.pathname).toBe("/work"));
    const overdue = await screen.findByTestId("work-follow-ups-overdue");
    expect(overdue).toHaveTextContent("2");
    expect(overdue).toHaveAttribute("href", "/agent#follow-ups");
    expect(screen.getByTestId("work-quotations-past")).toHaveAttribute(
      "href",
      "/crm/quotations?mine=1&validity=past",
    );
    expect(screen.getByTestId("work-orders-overdue")).toHaveAttribute(
      "href",
      "/crm/orders?mine=1&delivery=overdue",
    );
    expect(screen.getByTestId("work-cases-urgent")).toHaveAttribute(
      "href",
      "/crm/cases?mine=1&priority=high,urgent&status=open,in_progress,waiting_customer",
    );
    expect(screen.getByTestId("work-payments-recorded")).toHaveAttribute("href", "/finance/verify");
    // Callbacks are not offered while no telephone service is connected.
    expect(screen.queryByTestId("work-callbacks")).not.toBeInTheDocument();
    // Sections the employee cannot work on are not shown.
    expect(screen.queryByTestId("work-finance-native")).not.toBeInTheDocument();
    expect(screen.getByTestId("work-new-conversation")).toHaveAttribute("href", "/crm/workspace");
  });

  it("shows the finance and review sections to Super Admins", async () => {
    mockApi(
      [
        "orders.verify_payments",
        "orders.manage_refunds",
        "business.view_sales",
        "business.review_data",
        "orders.supervise_work",
      ],
      (call) =>
        call.path === "/api/v1/crm/my-work/"
          ? {
              status: 200,
              body: myWork({
                follow_ups: null,
                sales: null,
                payments: null,
                cases: null,
                finance: {
                  native_payments: 3,
                  native_payments_own: 1,
                  refunds: 1,
                  website_payments: 4,
                },
                review: { identity_reviews: 6, product_suggestions: 2, quote_requests_open: 1 },
              }),
            }
          : undefined,
      "super_admin",
    );
    renderApp("/work");
    expect(await screen.findByTestId("work-finance-website")).toHaveAttribute(
      "href",
      "/finance/verify?tab=website",
    );
    expect(screen.getByTestId("work-finance-native")).toHaveTextContent("3");
    expect(screen.getByText(/Payments you recorded are not counted here/)).toBeInTheDocument();
    expect(screen.getByTestId("work-review-identities")).toHaveAttribute(
      "href",
      "/crm/review/identities",
    );
  });
});

function queuePayment(extra: Record<string, unknown> = {}) {
  return {
    id: "p-1",
    amount: "500.00",
    currency: "EGP",
    method: "cash",
    received_at: "2026-12-20T11:00:00Z",
    reference: null,
    note: null,
    state: "recorded",
    recorded_by: { id: "u-2", full_name: "Agent Two" },
    recorded_at: "2026-12-20T11:00:00Z",
    verified_by: null,
    verified_at: null,
    verification_note: null,
    voided_by: null,
    voided_at: null,
    void_reason: null,
    replaces_id: null,
    recorded_by_me: false,
    can_verify: true,
    can_void: false,
    order: {
      id: ORDER_ID,
      number: "SO-000010",
      status: "confirmed",
      total: "900",
      currency: "EGP",
    },
    customer: { id: CUSTOMER_ID, display_name: "Mona Adel", status: "active" },
    ...extra,
  };
}

describe("Payments to verify", () => {
  const VERIFIER = ["orders.verify_payments", "orders.record_payments", "business.view_sales"];

  it("verifies one payment at a time after confirmation, never the verifier's own", async () => {
    const user = userEvent.setup();
    const calls = mockApi(
      VERIFIER,
      (call) => {
        if (call.path === "/api/v1/crm/order-payments/")
          return {
            status: 200,
            body: {
              items: [
                queuePayment(),
                queuePayment({
                  id: "p-2",
                  currency: "USD",
                  amount: "40.00",
                  recorded_by_me: true,
                  can_verify: false,
                  recorded_by: { id: "u-1", full_name: "Agent One" },
                }),
              ],
              count: 2,
              page: 1,
              page_size: 25,
              totals_by_currency: [
                { currency: "EGP", amount: "500.00", payments: 1 },
                { currency: "USD", amount: "40.00", payments: 1 },
              ],
            },
          };
        if (call.path === "/api/v1/crm/order-payments/p-1/verify/")
          return { status: 200, body: queuePayment({ state: "verified", can_verify: false }) };
        return undefined;
      },
      "super_admin",
    );
    renderApp("/finance/verify");
    const table = await screen.findByTestId("payment-queue");
    // Totals stay per currency: never added together.
    const totals = screen.getByTestId("queue-totals");
    expect(within(totals).getAllByRole("listitem")).toHaveLength(2);
    // The verifier's own payment offers no Verify button.
    const own = within(table).getByTestId("queue-payment-p-2");
    expect(within(own).queryByRole("button")).not.toBeInTheDocument();
    expect(own).toHaveTextContent("Recorded by you");
    // There is no bulk action: one button per payment.
    expect(within(table).getAllByRole("button", { name: /Verify payment/ })).toHaveLength(1);

    await user.click(within(table).getByTestId("verify-p-1"));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("SO-000010");
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await user.click(within(dialog).getByRole("button", { name: "Verify payment" }));
    await waitFor(() =>
      expect(
        calls.filter((c) => c.method === "POST" && c.path.endsWith("/p-1/verify/")),
      ).toHaveLength(1),
    );
  });

  it("explains how website payments are verified", async () => {
    mockApi(
      VERIFIER,
      (call) =>
        call.path === "/api/v1/crm/payments/"
          ? {
              status: 200,
              body: {
                count: 1,
                page: 1,
                page_size: 25,
                summary: {},
                results: [
                  {
                    payment_key: "kent_wnl:pay:1",
                    sale_key: "kent_wnl:order:1",
                    channel_code: "kent_wnl",
                    source_system: "kent_wnl",
                    kind: "payment",
                    source_status: "paid",
                    payment_status: "paid",
                    is_collected: true,
                    amount_basis: "payment_record",
                    amount: "300.00",
                    currency: "EGP",
                    method: "cod",
                    occurred_at: "2026-12-21T10:00:00Z",
                    occurred_date: "2026-12-21",
                    sale_reference: "WNL-1001",
                    verification: "recorded_unverified",
                    needs_verification: true,
                  },
                ],
              },
            }
          : undefined,
      "super_admin",
    );
    renderApp("/finance/verify?tab=website");
    const table = await screen.findByTestId("website-queue");
    expect(table).toHaveTextContent("Cash on delivery");
    expect(table).toHaveTextContent("Open the order and verify the cash collection");
    expect(within(table).queryByRole("button", { name: /Verify payment/ })).not.toBeInTheDocument();
  });
});

describe("agent page without a telephone service", () => {
  it("hides call controls and keeps follow-ups with a sales workspace link", async () => {
    mockApi(AGENT, (call) => {
      if (call.path === "/api/v1/agent/workspace/")
        return {
          status: 200,
          body: {
            server_time: "2026-12-28T08:00:00Z",
            simulation: false,
            telephony: {
              configured: false,
              test_mode: false,
              state: "not_configured",
              available: false,
            },
            settings: { wrap_up_seconds: 60, offer_timeout_seconds: 20, dialing_mode: "preview" },
            presence: {
              state: "offline",
              since: null,
              wrap_up_until: null,
              wrap_up_call_id: null,
              device_status: "unknown",
              device_checked_at: null,
            },
            active_call: null,
            recent_calls: [],
          },
        };
      if (call.path === "/api/v1/agent/follow-ups/")
        return {
          status: 200,
          body: {
            count: 1,
            page: 1,
            page_size: 10,
            follow_ups: [
              {
                id: FOLLOW_UP_ID,
                customer_id: CUSTOMER_ID,
                contact_name: "Mona Adel",
                contact_number: "+201000000000",
                interest_summary: "Walnut tray",
                follow_up_due_at: "2026-12-27T09:00:00Z",
                overdue: true,
                simulated: false,
                quote_key: null,
                kind: "lead",
                status: "open",
                registration: "registered",
                origin_call_id: null,
                follow_up_done_at: null,
                created_at: "2026-12-20T09:00:00Z",
              },
            ],
          },
        };
      return undefined;
    });
    renderApp("/agent");
    expect(await screen.findByTestId("telephony-not-configured")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Call" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Phone number")).not.toBeInTheDocument();
    expect(await screen.findByTestId(`follow-up-workspace-${FOLLOW_UP_ID}`)).toHaveAttribute(
      "href",
      `/crm/workspace?customer=${CUSTOMER_ID}&opportunity=${FOLLOW_UP_ID}`,
    );
    expect(screen.getByTestId(`follow-up-customer-${FOLLOW_UP_ID}`)).toHaveAttribute(
      "href",
      `/crm/customers/${CUSTOMER_ID}`,
    );
    expect(screen.getByTestId("agent-new-conversation")).toHaveAttribute("href", "/crm/workspace");
  });
});

describe("online store payments to verify", () => {
  const row = (extra: Record<string, unknown>) => ({
    payment_key: "shopify:payment:kent_legacy:1",
    sale_key: "shopify:kent_legacy:1",
    channel_code: "shopify",
    source_system: "shopify",
    kind: "payment",
    source_status: "success",
    payment_status: "paid",
    is_collected: true,
    amount_basis: "payment_record",
    amount: "3200.00",
    currency: "EGP",
    method: "manual",
    occurred_at: "2025-06-03T08:00:00Z",
    occurred_date: "2025-06-03",
    sale_reference: "#1074",
    verification: "recorded_unverified",
    needs_verification: true,
    ...extra,
  });

  it("filters by store and explains manual store payments", async () => {
    const user = userEvent.setup();
    const calls = mockApi(
      ["orders.verify_payments", "business.view_sales", "business.confirm_payments"],
      (call) =>
        call.path === "/api/v1/crm/channels/"
          ? undefined
          : call.path === "/api/v1/crm/payments/"
            ? {
                status: 200,
                body: { count: 1, page: 1, page_size: 25, summary: {}, results: [row({})] },
              }
            : undefined,
      "super_admin",
    );
    // The channel list of this test names the stores (the default mock has none).
    const fetchMock = vi.mocked(fetch);
    const base = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((input, init) => {
      const url = new URL(typeof input === "string" ? input : input.toString(), "http://test");
      if (url.pathname === "/api/v1/crm/channels/")
        return Promise.resolve(
          new Response(
            JSON.stringify({
              channels: [
                { code: "kent_wnl", name_en: "Kent WNL", name_ar: "كنت WNL" },
                {
                  code: "shopify",
                  name_en: "Shopify – Historical",
                  name_ar: "Shopify – السجل التاريخي",
                },
              ],
            }),
            { status: 200 },
          ),
        );
      return base(input, init);
    });
    const payments = () =>
      fetchMock.mock.calls
        .map(([input]) => new URL(String(input), "http://test"))
        .filter((url) => url.pathname === "/api/v1/crm/payments/");
    renderApp("/finance/verify?tab=website");
    const table = await screen.findByTestId("website-queue");
    expect(table).toHaveTextContent("Manual payment");
    expect(table).toHaveTextContent("Recorded by the store; no approved verification method");
    expect(table).not.toHaveTextContent("Verified by the payment provider only");
    expect(screen.getByRole("tab", { name: "Online store payments" })).toBeInTheDocument();
    expect(payments().at(-1)!.searchParams.get("channel")).toBe("websites");

    await user.click(screen.getByRole("button", { name: /^Data source:/ }));
    await user.click(await screen.findByRole("option", { name: "Shopify – Historical" }));
    await waitFor(() => expect(payments().at(-1)!.searchParams.get("channel")).toBe("shopify"));
    expect(payments().at(-1)!.searchParams.get("basis")).toBe("to_verify");
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("sends a closed store's manual payments to the order, and no other store's", async () => {
    mockApi(
      [
        "orders.verify_payments",
        "business.view_sales",
        "business.confirm_payments",
        "shopify.view_reports",
      ],
      (call) =>
        call.path === "/api/v1/shopify/history/stores/"
          ? {
              status: 200,
              body: {
                stores: [
                  {
                    ref: "kent_legacy",
                    name_ar: "المتجر السابق",
                    name_en: "Former store",
                    currency: "EGP",
                    status: "closed",
                    batches: 1,
                    imported_at: "2027-01-01T10:00:00Z",
                    held_orders: 0,
                    linked_orders: 0,
                  },
                ],
              },
            }
          : call.path === "/api/v1/crm/payments/"
            ? {
                status: 200,
                body: {
                  count: 2,
                  page: 1,
                  page_size: 25,
                  summary: {},
                  results: [
                    row({}),
                    row({
                      payment_key: "shopify:payment:live_store:2",
                      sale_key: "shopify:live_store:2",
                      sale_reference: "#2002",
                    }),
                  ],
                },
              }
            : undefined,
      "super_admin",
    );
    renderApp("/finance/verify?tab=website");
    const table = await screen.findByTestId("website-queue");
    const [closed, trading] = within(table).getAllByRole("row").slice(1);
    await waitFor(() =>
      expect(closed).toHaveTextContent("Open the order and verify the payment with its evidence"),
    );
    expect(closed).toHaveTextContent("Manual payment");
    expect(trading).toHaveTextContent("Recorded by the store; no approved verification method");
  });
});
