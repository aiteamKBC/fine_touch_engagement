/**
 * Customer 360 completion (B044): one purchases view over website, historical and direct orders
 * (each sale once, statuses kept apart, a historical settlement shown as such, no amounts for
 * agents), secondary actions in "More actions", the merge history reachable from the header, and
 * the phone-owner check on the standalone new-customer form. All data is fictitious; the API is
 * mocked.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n from "../i18n";

const ID = "0190c0de-0000-7000-8000-0000000000c7";
const OWNER = "0190c0de-0000-7000-8000-0000000000c8";
const OTHER = "0190c0de-0000-7000-8000-0000000000c9";
const NATIVE_ORDER = "0190c0de-0000-7000-8000-0000000000f1";
const ADMIN_PERMS = [
  "business.view_customers",
  "business.manage_customers",
  "business.view_catalogue",
  "business.view_sales",
  "business.view_quotes",
  "business.view_reports",
  "business.review_data",
  "business.merge_customers",
];
const AGENT_PERMS = [
  "accounts.access_agent_workspace",
  "calls.handle_calls",
  "business.view_customers",
  "business.manage_customers",
  "business.view_catalogue",
];

function user(permissions: string[]) {
  return {
    id: "u-1",
    email: "staff@example.com",
    full_name: "Staff Member",
    role: permissions.includes("business.view_sales") ? "super_admin" : "agent",
    preferred_language: "en",
    permissions,
    mfa_enabled: true,
    last_login: null,
  };
}

function profile(overrides: { status?: string; merges?: unknown[] } = {}) {
  return {
    customer: {
      id: ID,
      customer_type: "individual",
      full_name: "Sample Buyer",
      organization_name: "",
      preferred_language: "en",
      status: overrides.status ?? "active",
      lifecycle_stage: "customer",
      source_system: "engagement_center",
      version: 4,
      created_at: "2026-11-01T10:00:00Z",
    },
    merges: overrides.merges ?? [],
    contacts: [
      {
        id: "p-1",
        kind: "phone",
        value: "+201000000001",
        label: "",
        is_primary: true,
        verified: false,
        source_system: "engagement_center",
      },
    ],
    addresses: [],
    channel_identities: [],
    channel_activity: [],
    summary: {
      orders: 3,
      confirmed_sales: 3,
      returns: 0,
      cancelled: 0,
      register_records: 0,
      payment_unknown: 0,
      not_paid: 0,
      currency: "EGP",
      first_sale_date: "2025-01-10",
      last_sale_date: "2026-12-20",
      channel: null,
      incomplete: {},
    },
  };
}

function sale(overrides: Record<string, unknown>) {
  return {
    sale_key: "kent_wnl:order:1",
    channel_code: "kent_wnl",
    source_system: "kent_wnl",
    source_reference: "WNL-1001",
    customer_id: ID,
    customer_name: "Sample Buyer",
    sale_at: "2026-12-01T10:00:00Z",
    sale_date: "2026-12-01",
    currency: "EGP",
    net_amount: 1000,
    order_status: "completed",
    source_order_status: "delivered",
    payment_status: "paid",
    source_payment_status: "paid",
    is_confirmed_sale: true,
    confirmation_decided: true,
    financial_class: "confirmed",
    collected_amount: 1000,
    receivable_amount: 0,
    payment_method: "cod",
    is_test: false,
    shipping_amount: 0,
    verified_collected_amount: 0,
    collection_basis: "recorded_unverified",
    verification_status: "unverified",
    ...overrides,
  };
}

const WEBSITE = sale({});
const NATIVE = sale({
  sale_key: `engagement_center:${NATIVE_ORDER}`,
  channel_code: null,
  source_system: "engagement_center",
  source_reference: "EC-0001",
  net_amount: 500,
  order_status: "completed",
  source_order_status: "delivered",
  payment_status: "unpaid",
  source_payment_status: "partially_paid",
  collected_amount: 200,
  receivable_amount: 300,
  payment_method: "cash",
  collection_basis: "recorded_unverified",
  verification_status: "unverified",
});
const HISTORICAL = sale({
  sale_key: "historical_import:77",
  channel_code: null,
  source_system: "historical_import",
  source_reference: "H-77",
  currency: null,
  net_amount: 750,
  order_status: "completed",
  source_order_status: null,
  payment_status: "unpaid",
  source_payment_status: "unpaid",
  collected_amount: 750,
  receivable_amount: 0,
  payment_method: null,
  collection_basis: "historical_settlement",
  verification_status: null,
});

function salesPage(rows: unknown[], hideAmounts = false) {
  const results = hideAmounts
    ? rows.map((row) => ({
        ...(row as Record<string, unknown>),
        net_amount: null,
        collected_amount: null,
        receivable_amount: null,
        verified_collected_amount: null,
        shipping_amount: null,
      }))
    : rows;
  return {
    results,
    count: 3,
    page: 1,
    page_size: 10,
    summary: {
      orders: 3,
      order_value: hideAmounts ? null : 2250,
      confirmed_sales: 3,
      confirmed_sales_value: hideAmounts ? null : 2250,
      returns: 0,
      cancelled: 0,
      open_orders: 0,
      unclassified: 0,
      website_orders: 1,
      direct_orders: 1,
      historical_sales: 1,
      incomplete: {},
    },
  };
}

interface Sent {
  method: string;
  path: string;
  params: URLSearchParams;
  body: unknown;
}
type Reply = { status: number; body: unknown };

function mockApi(sessionUser: ReturnType<typeof user>, overrides: Record<string, Reply> = {}) {
  const sent: Sent[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(typeof input === "string" ? input : input.toString(), "http://test");
      const method = (init?.method ?? "GET").toUpperCase();
      const body = typeof init?.body === "string" ? (JSON.parse(init.body) as unknown) : null;
      sent.push({ method, path: url.pathname, params: url.searchParams, body });
      const path = url.pathname;
      const key = `${method} ${path}`;
      let reply: Reply = { status: 404, body: { error: { code: "not_found", message: "" } } };
      if (overrides[key]) reply = overrides[key];
      else if (path.startsWith("/api/v1/auth/session/"))
        reply = { status: 200, body: { state: "authenticated", user: sessionUser } };
      else if (path === "/api/v1/crm/channels/")
        reply = {
          status: 200,
          body: { channels: [{ code: "kent_wnl", name_ar: "كنت", name_en: "Kent WNL" }] },
        };
      else if (path === `/api/v1/crm/customers/${ID}/`) reply = { status: 200, body: profile() };
      else if (path === `/api/v1/crm/customers/${ID}/sales/`)
        reply = { status: 200, body: salesPage([WEBSITE, NATIVE, HISTORICAL]) };
      else if (path.startsWith(`/api/v1/crm/customers/${ID}/`))
        reply = { status: 200, body: { results: [], count: 0, page: 1, page_size: 10 } };
      else if (path === "/api/v1/crm/opportunities/" || path === "/api/v1/crm/quotes/")
        reply = { status: 200, body: { results: [], count: 0, page: 1, page_size: 10 } };
      return Promise.resolve(new Response(JSON.stringify(reply.body), { status: reply.status }));
    }),
  );
  return sent;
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

async function openPurchases() {
  await userEvent.click(await screen.findByTestId("customer-tab-orders"));
  return screen.findByTestId("customer-orders-table");
}

function rowOf(table: HTMLElement, source: string) {
  const row = table.querySelector<HTMLElement>(
    `[data-testid='customer-order-row'][data-source='${source}']`,
  );
  if (!row) throw new Error(`no ${source} row`);
  return row;
}

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});
afterEach(() => vi.unstubAllGlobals());

describe("unified purchases view", () => {
  it("lists website, direct and historical sales once each, from the unified sales only", async () => {
    const sent = mockApi(user(ADMIN_PERMS), {
      // A repeated row (same sale key) is shown once.
      [`GET /api/v1/crm/customers/${ID}/sales/`]: {
        status: 200,
        body: salesPage([WEBSITE, NATIVE, NATIVE, HISTORICAL]),
      },
    });
    renderApp(`/crm/customers/${ID}`);
    const table = await openPurchases();
    const rows = within(table).getAllByTestId("customer-order-row");
    expect(rows).toHaveLength(3);
    expect(rows.map((row) => row.dataset.source)).toEqual([
      "kent_wnl",
      "engagement_center",
      "historical_import",
    ]);
    expect(screen.getByTestId("customer-orders-websiteOrders")).toHaveTextContent("1");
    expect(screen.getByTestId("customer-orders-directOrders")).toHaveTextContent("1");
    expect(screen.getByTestId("customer-orders-historicalSales")).toHaveTextContent("1");
    // Direct orders are not fetched a second time from the sales documents.
    expect(sent.some((s) => s.path.includes("/documents/"))).toBe(false);
  });

  it("keeps order, payment and verification statuses apart and never overstates payment", async () => {
    mockApi(user(ADMIN_PERMS));
    renderApp(`/crm/customers/${ID}`);
    const table = await openPurchases();

    const website = rowOf(table, "kent_wnl");
    // Recorded as paid, not verified: never "Paid".
    expect(within(website).getByTestId("purchase-recorded-unverified")).toBeInTheDocument();
    expect(within(website).getByTestId("purchase-payment")).not.toHaveTextContent(/^Paid/);
    expect(within(website).getByTestId("verification-status")).toHaveTextContent("Not verified");
    expect(within(website).getByTestId("source-status")).toBeInTheDocument();

    const native = rowOf(table, "engagement_center");
    // Delivered stays Delivered (not Completed); partly paid stays partly paid (not Unpaid).
    expect(within(native).getByTestId("sale-order-status")).toHaveTextContent("Delivered");
    expect(within(native).getByTestId("sale-payment-status")).toHaveTextContent("Partly paid");
    expect(within(native).getByTestId("verification-status")).toHaveTextContent("Not verified");
  });

  it("shows an owner-approved historical settlement as such, without inventing a currency", async () => {
    mockApi(user(ADMIN_PERMS));
    renderApp(`/crm/customers/${ID}`);
    const table = await openPurchases();
    const historical = rowOf(table, "historical_import");
    expect(within(historical).getByTestId("purchase-settlement")).toBeInTheDocument();
    expect(within(historical).getByTestId("collection-basis")).toHaveTextContent(
      "Historical balance settled (owner-approved)",
    );
    expect(within(historical).queryByTestId("verification-status")).toBeNull();
    expect(within(historical).getByTestId("purchase-no-currency")).toBeInTheDocument();
    expect(historical).not.toHaveTextContent("EGP");
  });

  it("shows agents the purchases and statuses without any amount", async () => {
    mockApi(user(AGENT_PERMS), {
      [`GET /api/v1/crm/customers/${ID}/sales/`]: {
        status: 200,
        body: salesPage(
          [
            {
              ...WEBSITE,
              payment_status: "unpaid",
              source_payment_status: "pending",
              collection_basis: null,
              verification_status: null,
            },
            NATIVE,
            HISTORICAL,
          ],
          true,
        ),
      },
    });
    renderApp(`/crm/customers/${ID}`);
    const table = await openPurchases();
    expect(within(table).getAllByTestId("customer-order-row")).toHaveLength(3);
    // Reference, date, order status, payment status: no amount columns.
    expect(within(table).queryAllByRole("columnheader")).toHaveLength(4);
    for (const amount of ["1,000", "500", "750", "200", "300", "EGP"]) {
      expect(table).not.toHaveTextContent(amount);
    }
    expect(table.querySelectorAll("a")).toHaveLength(0);
    // Partial payment cannot be judged without amounts: grouped label, never plain "Unpaid".
    expect(rowOf(table, "kent_wnl")).toHaveTextContent("Unpaid or partly paid");
    expect(screen.queryByTestId("customer-tab-payments")).toBeNull();
  });

  it("never adds amounts in different currencies into one total", async () => {
    const base = profile();
    mockApi(user(ADMIN_PERMS), {
      [`GET /api/v1/crm/customers/${ID}/`]: {
        status: 200,
        body: {
          ...base,
          summary: {
            ...base.summary,
            currency: null,
            without_currency: 0,
            confirmed_sales_value: 2250,
          },
        },
      },
    });
    renderApp(`/crm/customers/${ID}`);
    expect(await screen.findByTestId("customer-mixed-currency")).toBeInTheDocument();
    expect(screen.getByTestId("customer-figure-confirmed")).not.toHaveTextContent("2,250");
  });
});

describe("secondary actions", () => {
  it("keeps the main actions visible and puts archive and merge under More actions", async () => {
    mockApi(user([...ADMIN_PERMS, "orders.manage_orders", "orders.manage_cases"]));
    renderApp(`/crm/customers/${ID}`);
    await screen.findByTestId("customer-start-conversation");
    const actions = screen.getByTestId("customer-actions");
    expect(within(actions).getByTestId("customer-start-conversation")).toBeVisible();
    expect(within(actions).getByTestId("customer-new-case")).toBeVisible();
    const menu = within(actions).getByTestId("customer-more-menu");
    expect(menu).not.toBeVisible();
    expect(within(menu).getByTestId("customer-archive")).toBeInTheDocument();
    expect(within(menu).getByTestId("customer-merge-open")).toBeInTheDocument();
    await userEvent.click(within(actions).getByTestId("customer-more-toggle"));
    expect(menu).toBeVisible();
    expect(within(actions).getByTestId("customer-more-toggle")).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });

  it("archive from the menu still asks for a reason before sending", async () => {
    const sent = mockApi(user(ADMIN_PERMS));
    renderApp(`/crm/customers/${ID}`);
    await userEvent.click(await screen.findByTestId("customer-more-toggle"));
    await userEvent.click(
      within(screen.getByTestId("customer-more-menu")).getByTestId("customer-archive"),
    );
    const dialog = await screen.findByTestId("confirm-dialog");
    expect(within(dialog).getByTestId("confirm-accept")).toBeDisabled();
    await userEvent.type(within(dialog).getByTestId("confirm-reason"), "Duplicate record");
    await userEvent.click(within(dialog).getByTestId("confirm-accept"));
    await waitFor(() =>
      expect(
        sent.filter(
          (s) => s.method === "POST" && s.path === `/api/v1/crm/customers/${ID}/archive/`,
        ),
      ).toHaveLength(1),
    );
  });

  it("opens the merge panel from the menu", async () => {
    mockApi(user(ADMIN_PERMS));
    renderApp(`/crm/customers/${ID}`);
    await userEvent.click(await screen.findByTestId("customer-more-toggle"));
    await userEvent.click(screen.getByTestId("customer-merge-open"));
    expect(await screen.findByTestId("merge-search")).toBeInTheDocument();
    expect(screen.getByTestId("customer-more-menu")).not.toBeVisible();
  });

  it("offers neither archive nor merge to an agent", async () => {
    mockApi(user(AGENT_PERMS));
    renderApp(`/crm/customers/${ID}`);
    await screen.findByTestId("customer-overview");
    expect(screen.queryByTestId("customer-archive")).toBeNull();
    expect(screen.queryByTestId("customer-merge-open")).toBeNull();
    expect(screen.queryByTestId("customer-more-toggle")).toBeNull();
  });

  it("reaches the merge history from the header", async () => {
    mockApi(user(AGENT_PERMS), {
      [`GET /api/v1/crm/customers/${ID}/`]: {
        status: 200,
        body: profile({
          merges: [
            {
              id: "m-1",
              source_customer_id: OTHER,
              target_customer_id: ID,
              source_name: "Earlier Record",
              target_name: "Sample Buyer",
              reason: "Same person registered twice",
              actor_reference: "user:1",
              merged_at: "2026-12-28T10:00:00Z",
            },
          ],
        }),
      },
    });
    renderApp(`/crm/customers/${ID}`);
    await userEvent.click(await screen.findByTestId("customer-more-toggle"));
    await userEvent.click(screen.getByTestId("customer-merge-history-open"));
    const history = await screen.findByTestId("merge-history");
    expect(history).toBeVisible();
    expect(history).toHaveTextContent("Earlier Record");
    expect(screen.getByTestId("customer-tab-activity")).toHaveAttribute("aria-selected", "true");
    await waitFor(() => expect(history.parentElement).toHaveFocus());
  });
});

describe("new customer: phone owner check", () => {
  async function fillAndSave() {
    await userEvent.type(await screen.findByLabelText(/Full name/), "Mona Ahmed");
    await userEvent.type(screen.getByLabelText(/Phone/), "01012345678");
    await userEvent.click(screen.getByTestId("customer-create-save"));
  }

  it("shows the existing owner with a link and does not create a customer", async () => {
    const sent = mockApi(user(AGENT_PERMS), {
      "GET /api/v1/crm/sales-workspace/identify/": {
        status: 200,
        body: {
          phone: "+201012345678",
          valid: true,
          customer: {
            id: OWNER,
            display_name: "Mona A.",
            customer_type: "individual",
            lifecycle_stage: "lead",
            status: "active",
          },
        },
      },
    });
    renderApp("/crm/customers/new");
    await fillAndSave();
    const notice = await screen.findByTestId("customer-phone-owner");
    expect(notice).toHaveTextContent("Mona A.");
    expect(within(notice).getByTestId("customer-phone-owner-open")).toHaveAttribute(
      "href",
      `/crm/customers/${OWNER}`,
    );
    const identify = sent.find((s) => s.path === "/api/v1/crm/sales-workspace/identify/");
    expect(identify?.params.get("phone")).toBe("01012345678");
    expect(
      sent.filter((s) => s.method === "POST" && s.path === "/api/v1/crm/customers/"),
    ).toHaveLength(0);
  });

  it("creates the customer when the number has no owner", async () => {
    const sent = mockApi(user(AGENT_PERMS), {
      "GET /api/v1/crm/sales-workspace/identify/": {
        status: 200,
        body: { phone: "+201012345678", valid: true, customer: null },
      },
      "POST /api/v1/crm/customers/": {
        status: 201,
        body: { customer_id: OWNER, created: true },
      },
    });
    renderApp("/crm/customers/new");
    await fillAndSave();
    await waitFor(() =>
      expect(
        sent.filter((s) => s.method === "POST" && s.path === "/api/v1/crm/customers/"),
      ).toHaveLength(1),
    );
    expect(screen.queryByTestId("customer-phone-owner")).toBeNull();
  });
});
