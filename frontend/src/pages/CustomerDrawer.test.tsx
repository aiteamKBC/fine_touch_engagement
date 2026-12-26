/**
 * Customer 360 side drawer (API_CONTRACTS §6.4): the Customers page opens a customer in the side
 * drawer without leaving the list, the profile's sections follow the selected sales channel and
 * the user's permissions, and orders open on top of the customer with "back" returning to it as
 * it was left. Figures come from the backend; the screen never computes them. All data here is
 * fictitious.
 */
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n from "../i18n";

const ADMIN_PERMS = [
  "business.view_customers",
  "business.manage_customers",
  "business.view_catalogue",
  "business.view_sales",
  "business.view_quotes",
  "business.view_reports",
  "business.review_data",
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

const CHANNELS = {
  channels: [
    { code: "kent_wnl", name_ar: "كنت دبليو إن إل", name_en: "Kent WNL" },
    { code: "kent_fine_touch", name_ar: "كنت فاين تاتش", name_en: "Kent Fine Touch" },
  ],
};

const ID = "0190c0de-0000-7000-8000-0000000000c1";
const EMPTY_ID = "0190c0de-0000-7000-8000-0000000000c2";

const customersPage = {
  count: 2,
  page: 1,
  page_size: 25,
  results: [
    {
      customer_id: ID,
      customer_type: "individual",
      display_name: "Sample Buyer",
      status: "active",
      lifecycle_stage: "repeat_customer",
      source_system: "kent_fine_touch",
      primary_phone: "+201000000001",
      channel_codes: ["kent_fine_touch", "kent_wnl"],
      sales: 3,
      confirmed_sales_value: 18500,
      last_sale_date: "2026-12-10",
      created_at: "2026-11-01T10:00:00Z",
    },
    {
      customer_id: EMPTY_ID,
      customer_type: "individual",
      display_name: "New Contact",
      status: "active",
      lifecycle_stage: "lead",
      source_system: "engagement_center",
      primary_phone: null,
      channel_codes: [],
      sales: 0,
      confirmed_sales_value: 0,
      last_sale_date: null,
      created_at: "2026-12-01T10:00:00Z",
    },
  ],
};

function profile(id: string, withSales: boolean, channel: string | null) {
  const empty = id === EMPTY_ID;
  const summary: Record<string, unknown> = {
    orders: empty ? 0 : 3,
    confirmed_sales: empty ? 0 : 2,
    returns: empty ? 0 : 1,
    cancelled: 0,
    register_records: 0,
    payment_unknown: 0,
    not_paid: 0,
    currency: "EGP",
    first_sale_date: empty ? null : "2025-03-01",
    last_sale_date: empty ? null : "2026-12-10",
    channel,
    incomplete: {},
  };
  if (withSales && !empty) {
    Object.assign(summary, {
      order_value: 35000,
      confirmed_sales_value: 18500,
      receivables_value: 16000,
      completed_collected_value: 2500,
      completed_collected_verified_value: 0,
      completed_collected_ledger_value: 0,
      completed_collected_unverified_value: 2500,
      returns_value: 16500,
      gross_collections: 2,
      gross_collections_value: 19000,
      confirmed_refunds: 0,
      confirmed_refunds_value: 0,
      net_collections_value: 19000,
      returned_without_refund_record: 1,
      incomplete: { completed_collected_value: ["includes_unverified_records"] },
    });
  }
  return {
    customer: {
      id,
      customer_type: "individual",
      full_name: empty ? "New Contact" : "Sample Buyer",
      organization_name: "",
      preferred_language: "ar",
      status: "active",
      lifecycle_stage: empty ? "lead" : "repeat_customer",
      source_system: empty ? "engagement_center" : "kent_fine_touch",
      version: 1,
      created_at: "2026-11-01T10:00:00Z",
    },
    contacts: [
      {
        id: "c-1",
        kind: "phone",
        value: "+201000000001",
        label: "",
        is_primary: true,
        verified: false,
        source_system: "kent_fine_touch",
      },
    ],
    addresses: [],
    channel_identities: empty
      ? []
      : [
          {
            channel_code: "kent_fine_touch",
            reference_type: "customer_account",
            external_id: "acct-1",
            linked_at: "2026-11-01T10:00:00Z",
          },
        ],
    channel_activity: empty
      ? []
      : [
          {
            channel_code: "kent_fine_touch",
            first_activity_at: null,
            last_activity_at: null,
            orders: 2,
            quote_requests: 1,
          },
          {
            channel_code: "kent_wnl",
            first_activity_at: null,
            last_activity_at: null,
            orders: 1,
            quote_requests: 0,
          },
        ],
    summary,
  };
}

function saleRow(extra: Record<string, unknown>) {
  return {
    sale_key: "kent_fine_touch:1007",
    channel_code: "kent_fine_touch",
    source_system: "kent_fine_touch",
    source_reference: "1007",
    customer_id: ID,
    customer_name: "Sample Buyer",
    sale_at: null,
    sale_date: "2026-12-10",
    currency: "EGP",
    net_amount: 16000,
    order_status: "completed",
    source_order_status: "DELIVERED",
    payment_status: "unpaid",
    source_payment_status: "UNPAID",
    is_confirmed_sale: true,
    confirmation_decided: true,
    financial_class: "confirmed",
    collected_amount: 0,
    receivable_amount: 16000,
    payment_method: "cod",
    is_test: false,
    shipping_amount: 0,
    verified_collected_amount: 0,
    collection_basis: null,
    ...extra,
  };
}

const FIGURES = {
  orders: 3,
  order_value: 35000,
  confirmed_sales: 2,
  confirmed_sales_value: 18500,
  unclassified: 0,
  unclassified_value: 0,
  returns: 1,
  returns_value: 16500,
  cancelled: 0,
  cancelled_value: 0,
  open_orders: 0,
  open_value: 0,
};

function customerSales(id: string, withSales: boolean) {
  const rows =
    id === EMPTY_ID
      ? []
      : [
          saleRow({}),
          saleRow({
            sale_key: "kent_wnl:55",
            channel_code: "kent_wnl",
            source_system: "kent_wnl",
            source_reference: "WNL-55",
            net_amount: 16500,
            order_status: "returned",
            payment_status: "paid",
            financial_class: "returned",
            collected_amount: 16500,
            receivable_amount: null,
            collection_basis: "recorded_unverified",
          }),
          saleRow({
            sale_key: "historical_import:9",
            channel_code: null,
            source_system: "historical_import",
            source_reference: "H-9",
            sale_date: "2025-03-01",
            net_amount: 2500,
            payment_status: "paid",
            collected_amount: 2500,
            receivable_amount: 0,
            collection_basis: "historical_ledger",
          }),
        ];
  const masked = withSales
    ? rows
    : rows.map((row) => ({
        ...row,
        net_amount: null,
        collected_amount: null,
        verified_collected_amount: null,
        receivable_amount: null,
        shipping_amount: null,
      }));
  return {
    count: masked.length,
    page: 1,
    page_size: 10,
    results: masked,
    summary: withSales
      ? FIGURES
      : Object.fromEntries(
          Object.entries(FIGURES).map(([k, v]) => [k, k.endsWith("_value") ? null : v]),
        ),
  };
}

const saleDetail = {
  sale: {
    ...saleRow({}),
    gross_amount: 16000,
    discount_amount: 0,
    cancellation_fee: null,
    fulfilment_stage: null,
    linked_sale_key: null,
    removed_at_source: null,
  },
  lines: [],
  payments: [],
  events: [],
  contact: null,
  identity_review: null,
  financial: null,
};

function paymentsPage(id: string) {
  const empty = id === EMPTY_ID;
  return {
    count: empty ? 0 : 1,
    page: 1,
    page_size: 10,
    results: empty
      ? []
      : [
          {
            payment_key: "pay-1",
            sale_key: "kent_wnl:55",
            channel_code: "kent_wnl",
            source_system: "kent_wnl",
            kind: "payment",
            source_status: "PAID",
            payment_status: "paid",
            is_collected: true,
            amount_basis: "payment_record",
            amount: 16500,
            currency: "EGP",
            method: "cod",
            occurred_at: null,
            occurred_date: "2026-12-05",
            sale_reference: "WNL-55",
            verification: "recorded_unverified",
            needs_verification: true,
          },
        ],
    summary: {
      gross_collections_value: empty ? 0 : 19000,
      gross_collections: empty ? 0 : 2,
      confirmed_refunds_value: 0,
      confirmed_refunds: 0,
      net_collections_value: empty ? 0 : 19000,
      collections_currency: "EGP",
      payments_to_verify: empty ? 0 : 2,
      incomplete: {},
    },
    list_totals: { records: empty ? 0 : 1, amount: empty ? 0 : 16500, without_amount: 0 },
  };
}

const emptyPage = { results: [], count: 0, page: 1, page_size: 10 };

type Reply = { status: number; body: unknown };

function mockApi(sessionUser: ReturnType<typeof user>) {
  const urls: URL[] = [];
  const withSales = sessionUser.permissions.includes("business.view_sales");
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const url = new URL(typeof input === "string" ? input : input.toString(), "http://test");
      urls.push(url);
      const path = url.pathname;
      const customer = /^\/api\/v1\/crm\/customers\/([0-9a-f-]{36})\/(.*)$/.exec(path);
      let reply: Reply = { status: 404, body: { error: { code: "not_found", message: "" } } };
      if (path.startsWith("/api/v1/auth/session/")) {
        reply = { status: 200, body: { state: "authenticated", user: sessionUser } };
      } else if (path === "/api/v1/crm/channels/") {
        reply = { status: 200, body: CHANNELS };
      } else if (path === "/api/v1/crm/customers/") {
        reply = { status: 200, body: customersPage };
      } else if (customer) {
        const [, id, rest] = customer as unknown as [string, string, string];
        if (rest === "")
          reply = {
            status: 200,
            body: profile(id, withSales, url.searchParams.get("channel")),
          };
        else if (rest === "sales/") reply = { status: 200, body: customerSales(id, withSales) };
        else if (rest === "timeline/")
          reply = {
            status: 200,
            body:
              url.searchParams.get("entry_type") === "call_outcome"
                ? {
                    ...emptyPage,
                    count: 1,
                    results: [
                      {
                        occurred_at: "2026-12-12T09:00:00Z",
                        entry_type: "call_outcome",
                        channel_code: null,
                        source_system: "engagement_center",
                        entry_key: "call:1",
                        status: "follow_up_required",
                        amount: null,
                        financial_class: null,
                        is_test: false,
                      },
                    ],
                  }
                : emptyPage,
          };
      } else if (
        path === "/api/v1/crm/sales/kent_fine_touch%3A1007/" ||
        path === "/api/v1/crm/sales/kent_fine_touch:1007/"
      ) {
        reply = { status: 200, body: saleDetail };
      } else if (path === "/api/v1/crm/payments/") {
        reply = { status: 200, body: paymentsPage(url.searchParams.get("customer") ?? "") };
      } else if (path === "/api/v1/crm/quotes/") {
        reply = { status: 200, body: emptyPage };
      } else if (path === "/api/v1/crm/opportunities/") {
        reply = {
          status: 200,
          body: {
            ...emptyPage,
            count: 1,
            results: [
              {
                id: "o-1",
                kind: "product_interest",
                status: "open",
                source_channel: "phone",
                channel_code: null,
                customer_id: ID,
                customer_name: "Sample Buyer",
                interest_summary: "Dining set",
                follow_up_due_at: "2026-12-20T09:00:00Z",
                follow_up_done_at: null,
                created_at: "2026-12-12T09:00:00Z",
              },
            ],
          },
        };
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

async function openCustomer(name: string) {
  const table = await screen.findByTestId("customers-table");
  await userEvent.click(within(table).getByRole("link", { name }));
  const drawer = await screen.findByTestId("drill-drawer");
  await within(drawer).findByTestId("customer-name");
  return drawer;
}

function requests(urls: URL[], path: string) {
  return urls.filter((url) => url.pathname === path);
}

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});

describe("Customer 360 drawer on the Customers page", () => {
  it("opens over the list and closes back to the same list state", async () => {
    mockApi(user(ADMIN_PERMS));
    const router = renderApp("/crm/customers");
    const search = await screen.findByLabelText("Search by name, phone or email");
    await userEvent.type(search, "Sam");
    // The name stays a real link to the customer's page (new tab, shared URLs).
    expect(
      within(screen.getByTestId("customers-table")).getByRole("link", { name: "Sample Buyer" }),
    ).toHaveAttribute("href", `/crm/customers/${ID}`);
    const drawer = await openCustomer("Sample Buyer");
    expect(within(drawer).getByTestId("customer-name")).toHaveTextContent("Sample Buyer");
    expect(router.state.location.pathname).toBe("/crm/customers");
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByTestId("drill-drawer")).not.toBeInTheDocument());
    expect(screen.getByLabelText("Search by name, phone or email")).toHaveValue("Sam");
    expect(screen.getByTestId("customers-table")).toBeInTheDocument();

    await openCustomer("Sample Buyer");
    await userEvent.click(screen.getByTestId("drill-drawer-close"));
    await waitFor(() => expect(screen.queryByTestId("drill-drawer")).not.toBeInTheDocument());
    expect(router.state.location.pathname).toBe("/crm/customers");
  });

  it("shows the customer's figures for the selected sales channel", async () => {
    window.localStorage.setItem("ftec.crm.channel", "kent_fine_touch");
    const urls = mockApi(user(ADMIN_PERMS));
    renderApp("/crm/customers");
    const drawer = await openCustomer("Sample Buyer");
    await waitFor(() =>
      expect(
        requests(urls, `/api/v1/crm/customers/${ID}/`).at(-1)?.searchParams.get("channel"),
      ).toBe("kent_fine_touch"),
    );
    expect(within(drawer).getByTestId("customer-scope")).toHaveTextContent("Kent Fine Touch");
    const figures = within(drawer).getByTestId("customer-figures");
    expect(within(figures).getByTestId("customer-figure-orders")).toHaveTextContent("3");
    expect(within(figures).getByTestId("customer-figure-confirmed")).toHaveTextContent("18,500");
    expect(within(figures).getByTestId("customer-figure-collected")).toHaveTextContent("2,500");
    expect(within(figures).getByTestId("customer-basis-split")).toHaveTextContent("Not verified");
    expect(within(figures).getByTestId("customer-figure-verified")).toHaveTextContent("0");
    expect(within(figures).getByTestId("customer-figure-outstanding")).toHaveTextContent("16,000");
    expect(within(figures).getByTestId("customer-figure-returns")).toHaveTextContent("16,500");
    expect(within(figures).getByTestId("customer-figure-refunds")).toHaveTextContent("0");
    expect(within(figures).getByTestId("customer-figure-net")).toHaveTextContent("19,000");
    expect(figures).toHaveTextContent("no refund record");
    expect(within(drawer).getByTestId("customer-channels")).toHaveTextContent("Kent WNL");
  });

  it("lists historical and channel orders and returns from an order to the same tab", async () => {
    mockApi(user(ADMIN_PERMS));
    renderApp("/crm/customers");
    const drawer = await openCustomer("Sample Buyer");
    await userEvent.click(within(drawer).getByTestId("customer-tab-orders"));
    const table = await within(drawer).findByTestId("customer-orders-table");
    const rows = within(table).getAllByTestId("customer-order-row");
    expect(rows).toHaveLength(3);
    expect(table).toHaveTextContent("Historical sales");
    expect(table).toHaveTextContent("Kent WNL");
    expect(table).toHaveTextContent("Kent Fine Touch");
    expect(within(drawer).getByTestId("customer-orders-count")).toHaveTextContent("3");

    await userEvent.click(within(table).getByRole("link", { name: "1007" }));
    await within(drawer).findByTestId("drill-layer-1");
    await waitFor(() => expect(screen.getByTestId("drill-layer-0")).not.toBeVisible());
    expect(screen.getByTestId("drill-drawer-back")).toBeInTheDocument();

    await userEvent.click(screen.getByTestId("drill-drawer-back"));
    await waitFor(() => expect(screen.queryByTestId("drill-layer-1")).not.toBeInTheDocument());
    expect(screen.getByTestId("customer-tab-orders")).toHaveAttribute("aria-selected", "true");
    expect(screen.getByTestId("customer-orders-table")).toBeVisible();
  });

  it("lists payments and refunds of this customer only", async () => {
    const urls = mockApi(user(ADMIN_PERMS));
    renderApp("/crm/customers");
    const drawer = await openCustomer("Sample Buyer");
    await userEvent.click(within(drawer).getByTestId("customer-tab-payments"));
    const table = await within(drawer).findByTestId("customer-payments-table");
    expect(table).toHaveTextContent("WNL-55");
    expect(table).toHaveTextContent("Not verified");
    expect(within(drawer).getByTestId("customer-gross")).toHaveTextContent("19,000");
    expect(within(drawer).getByTestId("customer-net")).toHaveTextContent("19,000");
    expect(within(drawer).getByTestId("customer-to-verify")).toHaveTextContent("2");
    expect(requests(urls, "/api/v1/crm/payments/").at(-1)?.searchParams.get("customer")).toBe(ID);
  });

  it("shows calls with their outcome and pending follow-ups", async () => {
    const urls = mockApi(user(ADMIN_PERMS));
    renderApp("/crm/customers");
    const drawer = await openCustomer("Sample Buyer");
    await userEvent.click(within(drawer).getByTestId("customer-tab-calls"));
    const calls = await within(drawer).findByTestId("customer-calls-table");
    expect(calls).toHaveTextContent("Follow-up required");
    const followUps = await within(drawer).findByTestId("customer-follow-ups");
    expect(followUps).toHaveTextContent("Pending");
    const call = requests(urls, `/api/v1/crm/customers/${ID}/timeline/`).find(
      (url) => url.searchParams.get("entry_type") === "call_outcome",
    );
    expect(call?.searchParams.has("channel")).toBe(false);
  });

  it("shows clear empty states for a customer without orders", async () => {
    mockApi(user(ADMIN_PERMS));
    renderApp("/crm/customers");
    const drawer = await openCustomer("New Contact");
    expect(within(drawer).getByTestId("customer-figure-orders")).toHaveTextContent("0");
    expect(within(drawer).getByTestId("customer-figure-confirmed")).toHaveTextContent("0");
    await userEvent.click(within(drawer).getByTestId("customer-tab-orders"));
    expect(
      await within(drawer).findByText("No orders are linked to this customer."),
    ).toBeInTheDocument();
    await userEvent.click(within(drawer).getByTestId("customer-tab-payments"));
    expect(
      await within(drawer).findByText(
        "No payments or refunds are recorded for this customer's orders.",
      ),
    ).toBeInTheDocument();
  });

  it("keeps agents to orders and contacts without amounts", async () => {
    const urls = mockApi(user(AGENT_PERMS));
    renderApp("/crm/customers");
    const drawer = await openCustomer("Sample Buyer");
    expect(within(drawer).queryByTestId("customer-tab-payments")).not.toBeInTheDocument();
    expect(within(drawer).queryByTestId("customer-tab-quotes")).not.toBeInTheDocument();
    expect(within(drawer).queryByTestId("customer-figure-confirmed")).not.toBeInTheDocument();
    await userEvent.click(within(drawer).getByTestId("customer-tab-orders"));
    const table = await within(drawer).findByTestId("customer-orders-table");
    expect(within(table).getAllByTestId("customer-order-row")).toHaveLength(3);
    // Order details need the sales permission: no link to open them.
    expect(within(table).queryByRole("link", { name: "1007" })).not.toBeInTheDocument();
    expect(table).toHaveTextContent("1007");
    expect(drawer).not.toHaveTextContent("16,000");
    expect(drawer).not.toHaveTextContent("18,500");
    await userEvent.click(within(drawer).getByTestId("customer-tab-calls"));
    await within(drawer).findByTestId("customer-calls-table");
    expect(within(drawer).queryByTestId("customer-follow-ups")).not.toBeInTheDocument();
    expect(requests(urls, "/api/v1/crm/payments/")).toHaveLength(0);
    expect(requests(urls, "/api/v1/crm/opportunities/")).toHaveLength(0);
  });

  it("is right-to-left in Arabic", async () => {
    await i18n.changeLanguage("ar");
    mockApi(user(ADMIN_PERMS, "ar"));
    renderApp("/crm/customers");
    const table = await screen.findByTestId("customers-table");
    await userEvent.click(within(table).getByRole("link", { name: "Sample Buyer" }));
    const drawer = await screen.findByTestId("drill-drawer");
    expect(drawer).toHaveAttribute("dir", "rtl");
    expect(await within(drawer).findByTestId("customer-tab-overview")).toHaveTextContent(
      "نظرة عامة",
    );
    expect(within(drawer).getByTestId("customer-tab-payments")).toHaveTextContent(
      "المدفوعات والمبالغ المستردة",
    );
  });
});

describe("drawer and browser history", () => {
  it("moves between layers with the browser's Back and Forward", async () => {
    mockApi(user(ADMIN_PERMS));
    const router = renderApp("/crm/customers");
    const drawer = await openCustomer("Sample Buyer");
    // The record can be opened in a new tab (its own page).
    expect(screen.getByTestId("drill-drawer-new-tab")).toHaveAttribute(
      "href",
      `/crm/customers/${ID}`,
    );
    expect(screen.getByTestId("drill-drawer-new-tab")).toHaveAttribute("target", "_blank");
    await userEvent.click(within(drawer).getByTestId("customer-tab-orders"));
    const table = await within(drawer).findByTestId("customer-orders-table");
    // Inside the drawer a record is a real link (Ctrl/middle click opens a new tab).
    const order = within(table).getByRole("link", { name: "1007" });
    expect(order).toHaveAttribute("href", "/crm/sales/kent_fine_touch%3A1007");
    await userEvent.click(order);
    await screen.findByTestId("drill-layer-1");

    await act(() => router.navigate(-1));
    await waitFor(() => expect(screen.queryByTestId("drill-layer-1")).not.toBeInTheDocument());
    expect(screen.getByTestId("customer-orders-table")).toBeVisible();
    expect(router.state.location.pathname).toBe("/crm/customers");

    await act(() => router.navigate(1));
    expect(await screen.findByTestId("drill-layer-1")).toBeInTheDocument();

    await act(() => router.navigate(-2));
    await waitFor(() => expect(screen.queryByTestId("drill-drawer")).not.toBeInTheDocument());
    expect(router.state.location.pathname).toBe("/crm/customers");
  });

  it("closing the drawer unwinds its history entries", async () => {
    mockApi(user(ADMIN_PERMS));
    const router = renderApp("/crm/customers");
    await openCustomer("Sample Buyer");
    await userEvent.click(screen.getByTestId("drill-drawer-close"));
    await waitFor(() => expect(screen.queryByTestId("drill-drawer")).not.toBeInTheDocument());
    // Back now leaves for the previous page, not into the closed drawer.
    expect((router.state.location.state as { drill?: number } | null)?.drill ?? 0).toBe(0);
  });
});

describe("customer page URL", () => {
  it("still opens the full customer page with the same sections", async () => {
    mockApi(user(ADMIN_PERMS));
    renderApp(`/crm/customers/${ID}`);
    await screen.findByRole("heading", { name: "Sample Buyer" });
    expect(await screen.findByTestId("customer-tabs")).toBeInTheDocument();
    expect(screen.queryByTestId("drill-drawer")).not.toBeInTheDocument();
    await userEvent.click(screen.getByTestId("customer-tab-contacts"));
    expect(await screen.findByTestId("customer-identities")).toHaveTextContent("Customer account");
  });
});
