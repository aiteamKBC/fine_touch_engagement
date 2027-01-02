/**
 * Business CRM screens (B040 / T028): role-based navigation and screens (D13), the global sales
 * channel selector, and how API data is shown. The backend enforces every permission and filter;
 * these tests check that the UI sends the selected channel, hides what a role cannot use, and
 * shows the figures it receives. All data here is fictitious.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n from "../i18n";

const AGENT_PERMS = [
  "accounts.access_agent_workspace",
  "calls.handle_calls",
  "business.view_customers",
  "business.manage_customers",
  "business.view_catalogue",
];
const agent = {
  id: "u-agent",
  email: "agent@example.com",
  full_name: "Agent One",
  role: "agent",
  preferred_language: "en",
  permissions: AGENT_PERMS,
  mfa_enabled: false,
  last_login: null,
};
const admin = {
  ...agent,
  id: "u-admin",
  email: "admin@example.com",
  full_name: "Owner Admin",
  role: "super_admin",
  permissions: [
    "accounts.manage_users",
    "calls.view_operations",
    "business.view_customers",
    "business.manage_customers",
    "business.view_catalogue",
    "business.view_sales",
    "business.view_quotes",
    "business.view_reports",
    "business.review_data",
  ],
  mfa_enabled: true,
};

const CHANNELS = {
  channels: [
    { code: "kent_wnl", name_ar: "كنت دبليو إن إل", name_en: "Kent WNL" },
    { code: "kent_fine_touch", name_ar: "كنت فاين تاتش", name_en: "Kent Fine Touch" },
  ],
};

const FIGURES = {
  orders: 3,
  order_value: "1500.00",
  confirmed_sales: 2,
  confirmed_sales_value: "1234.50",
  unclassified: 0,
  unclassified_value: "0",
  returns: 0,
  returns_value: "0",
  cancelled: 1,
  cancelled_value: "265.50",
  open_orders: 0,
  open_value: "0",
};

function dashboard() {
  return {
    totals: {
      ...FIGURES,
      receivables_value: "334.50",
      gross_collections_value: "900.00",
      gross_collections: 1,
      confirmed_refunds_value: "0",
      confirmed_refunds: 0,
      refunds_without_amount: 0,
      net_collections_value: "900.00",
      currency: "EGP",
      collections_currency: "EGP",
      incomplete: {},
    },
    by_source: [{ ...FIGURES, source: "kent_wnl" }],
    monthly: [
      {
        month: "2026-11",
        source: "kent_wnl",
        order_value: "1500.00",
        confirmed_sales_value: "1234.50",
        orders: 3,
      },
    ],
    top_products: [],
    customers: { contacts: 12, buyers: 5, repeat_buyers: 2 },
    work: { quote_requests: 1, identity_reviews: 2, product_suggestions: 3 },
    data_sources: [],
  };
}

function customerRow(overrides: Record<string, unknown> = {}) {
  return {
    customer_id: "0190c0de-0000-7000-8000-0000000000c1",
    customer_type: "individual",
    display_name: "Sample Customer",
    status: "active",
    lifecycle_stage: "customer",
    source_system: "kent_wnl",
    primary_phone: "+201000000000",
    channel_codes: ["kent_wnl"],
    created_at: "2026-12-01T10:00:00Z",
    last_sale_date: null,
    ...overrides,
  };
}

function profile(withSales: boolean) {
  const summary: Record<string, unknown> = {
    orders: 2,
    confirmed_sales: 1,
    returns: 0,
    cancelled: 0,
    first_sale_date: "2026-11-01",
    last_sale_date: "2026-11-20",
  };
  if (withSales) Object.assign(summary, { order_value: "800.00", confirmed_sales_value: "777.25" });
  return {
    customer: {
      id: "0190c0de-0000-7000-8000-0000000000c1",
      customer_type: "individual",
      full_name: "Sample Customer",
      organization_name: "",
      preferred_language: "en",
      status: "active",
      lifecycle_stage: "customer",
      source_system: "kent_wnl",
      version: 1,
      created_at: "2026-12-01T10:00:00Z",
    },
    contacts: [],
    addresses: [],
    channel_identities: [],
    channel_activity: [
      {
        channel_code: "kent_wnl",
        first_activity_at: null,
        last_activity_at: null,
        orders: 2,
        quote_requests: 0,
        ...(withSales ? { confirmed_sales_value: "777.25" } : {}),
      },
    ],
    summary,
  };
}

const emptyPage = { results: [], count: 0, page: 1, page_size: 25 };

type Reply = { status: number; body: unknown };

/** Mocks fetch with the session plus CRM endpoints; records every request URL. */
function mockApi(
  user: unknown,
  extra: (url: URL) => Reply | Promise<Reply> | undefined = () => undefined,
) {
  const urls: URL[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const url = new URL(typeof input === "string" ? input : input.toString(), "http://test");
      urls.push(url);
      const path = url.pathname;
      const reply: Reply | Promise<Reply> = path.startsWith("/api/v1/auth/session/")
        ? { status: 200, body: { state: "authenticated", user } }
        : path === "/api/v1/crm/channels/"
          ? { status: 200, body: CHANNELS }
          : (extra(url) ?? {
              status: 404,
              body: { error: { code: "not_found", message: "" } },
            });
      return Promise.resolve(reply).then(
        (value) => new Response(JSON.stringify(value.body), { status: value.status }),
      );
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

const customersApi = (url: URL): Reply | undefined =>
  url.pathname === "/api/v1/crm/customers/"
    ? { status: 200, body: { ...emptyPage, results: [customerRow()], count: 1 } }
    : undefined;

function requestsTo(urls: URL[], path: string) {
  return urls.filter((url) => url.pathname === path);
}

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});

describe("role-based business navigation", () => {
  it("shows agents customers and products only", async () => {
    mockApi(agent, customersApi);
    renderApp("/crm/customers");
    const nav = await screen.findByRole("navigation", { name: "Main navigation" });
    await within(nav).findByRole("link", { name: "Customers" });
    expect(within(nav).getByRole("link", { name: "Products" })).toBeInTheDocument();
    for (const hidden of [
      "Business dashboard",
      "Sales records",
      "Payments",
      "Website quote requests",
      "Reports",
      "Data review",
    ]) {
      expect(within(nav).queryByRole("link", { name: hidden })).not.toBeInTheDocument();
    }
  });

  it("shows Super Admins every business screen", async () => {
    mockApi(admin, (url) =>
      url.pathname === "/api/v1/crm/dashboard/" ? { status: 200, body: dashboard() } : undefined,
    );
    renderApp("/crm");
    const nav = await screen.findByRole("navigation", { name: "Main navigation" });
    for (const name of [
      "Business dashboard",
      "Customers",
      "Sales records",
      "Website quote requests",
      "Reports",
      "Data review",
    ]) {
      expect(await within(nav).findByRole("link", { name })).toBeInTheDocument();
    }
    // Approved naming (2027-01-01): one operational group, Sales records under Finance; the
    // routes are unchanged.
    expect(within(nav).getByText("Sales operations")).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Sales records" })).toHaveAttribute(
      "href",
      "/crm/sales",
    );
    expect(within(nav).queryByRole("link", { name: "Sales" })).toBeNull();
  });

  it("sends agents away from Super Admin screens without requesting their data", async () => {
    const urls = mockApi(agent);
    const router = renderApp("/crm/sales");
    await waitFor(() => expect(router.state.location.pathname).toBe("/work"));
    expect(requestsTo(urls, "/api/v1/crm/sales/")).toHaveLength(0);
  });

  it("keeps Data review highlighted on every review tab", async () => {
    mockApi(admin, (url) =>
      url.pathname === "/api/v1/crm/review/products/"
        ? { status: 200, body: emptyPage }
        : undefined,
    );
    renderApp("/crm/review/products");
    const nav = await screen.findByRole("navigation", { name: "Main navigation" });
    const review = await within(nav).findByRole("link", { name: "Data review" });
    expect(review).toHaveAttribute("aria-current", "page");
  });
});

/** The data source dropdown's button and a choice made through it. */
async function sourceButton() {
  return screen.findByRole("button", { name: /^Data source:/ });
}
async function chooseSource(user: ReturnType<typeof userEvent.setup>, name: string) {
  await user.click(await sourceButton());
  const list = await screen.findByRole("listbox", { name: "Data source" });
  await user.click(await within(list).findByRole("option", { name }));
}

describe("global sales channel selector", () => {
  it("starts with all channels and sends the chosen channel with every request", async () => {
    const user = userEvent.setup();
    const urls = mockApi(agent, customersApi);
    renderApp("/crm/customers");
    expect(await sourceButton()).toHaveTextContent("All sources");
    await screen.findByText("Sample Customer");
    expect(requestsTo(urls, "/api/v1/crm/customers/")[0]?.searchParams.has("channel")).toBe(false);

    await chooseSource(user, "Kent WNL");
    await waitFor(() =>
      expect(
        requestsTo(urls, "/api/v1/crm/customers/").some(
          (url) => url.searchParams.get("channel") === "kent_wnl",
        ),
      ).toBe(true),
    );
    expect(await sourceButton()).toHaveTextContent("Kent WNL");
    expect(window.localStorage.getItem("ftec.crm.channel")).toBe("kent_wnl");

    await chooseSource(user, "Kent Fine Touch");
    await waitFor(() =>
      expect(requestsTo(urls, "/api/v1/crm/customers/").at(-1)?.searchParams.get("channel")).toBe(
        "kent_fine_touch",
      ),
    );
  });

  it("offers the six source scopes and sends a scope as the channel value", async () => {
    const user = userEvent.setup();
    const urls = mockApi(agent, customersApi);
    renderApp("/crm/customers");
    await user.click(await sourceButton());
    const list = await screen.findByRole("listbox", { name: "Data source" });
    await within(list).findByRole("option", { name: "Kent Fine Touch" });
    expect(
      within(list)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual([
      "All sources",
      "All online stores",
      "Kent WNL",
      "Kent Fine Touch",
      "Direct sales",
      "Historical sales",
    ]);
    await user.click(within(list).getByRole("option", { name: "All online stores" }));
    await waitFor(() =>
      expect(requestsTo(urls, "/api/v1/crm/customers/").at(-1)?.searchParams.get("channel")).toBe(
        "websites",
      ),
    );
    // Keyboard: Arrow Down opens the list at the current choice, Arrow Down moves, Enter chooses.
    await user.keyboard("{ArrowDown}");
    await screen.findByRole("listbox");
    await user.keyboard("{ArrowDown}{Enter}");
    expect(await sourceButton()).toHaveTextContent("Kent WNL");
  });

  it("remembers the choice across visits and applies it to the dashboard", async () => {
    window.localStorage.setItem("ftec.crm.channel", "kent_fine_touch");
    const urls = mockApi(admin, (url) =>
      url.pathname === "/api/v1/crm/dashboard/" ? { status: 200, body: dashboard() } : undefined,
    );
    renderApp("/crm");
    await waitFor(async () => expect(await sourceButton()).toHaveTextContent("Kent Fine Touch"));
    expect(requestsTo(urls, "/api/v1/crm/dashboard/")[0]?.searchParams.get("channel")).toBe(
      "kent_fine_touch",
    );
  });

  it("falls back to all channels when the remembered channel no longer exists", async () => {
    window.localStorage.setItem("ftec.crm.channel", "closed_shop");
    const urls = mockApi(agent, customersApi);
    renderApp("/crm/customers");
    await waitFor(async () => expect(await sourceButton()).toHaveTextContent("All sources"));
    await screen.findByText("Sample Customer");
    expect(requestsTo(urls, "/api/v1/crm/customers/").at(-1)?.searchParams.has("channel")).toBe(
      false,
    );
  });
});

describe("channel switching feedback", () => {
  it("marks the previous figures as updating until the new channel's figures arrive", async () => {
    const user = userEvent.setup();
    let release!: (reply: Reply) => void;
    const slow = new Promise<Reply>((resolve) => {
      release = resolve;
    });
    mockApi(admin, (url) => {
      if (url.pathname !== "/api/v1/crm/dashboard/") return undefined;
      if (url.searchParams.get("channel") === "kent_wnl") return slow;
      return { status: 200, body: dashboard() };
    });
    renderApp("/crm");
    await screen.findByTestId("figure-confirmed");
    expect(screen.queryByTestId("crm-updating")).not.toBeInTheDocument();

    await chooseSource(user, "Kent WNL");
    expect(await screen.findByTestId("crm-updating")).toHaveTextContent("Updating");
    expect(screen.getByTestId("figure-confirmed").closest("[aria-busy]")).toHaveAttribute(
      "aria-busy",
      "true",
    );

    const wnl = dashboard();
    wnl.totals.confirmed_sales_value = "8520.00";
    release({ status: 200, body: wnl });
    await waitFor(() => expect(screen.getByTestId("figure-confirmed")).toHaveTextContent("8,520"));
    await waitFor(() => expect(screen.queryByTestId("crm-updating")).not.toBeInTheDocument());
  });
});

describe("business data display", () => {
  it("shows the dashboard figures returned by the API", async () => {
    mockApi(admin, (url) =>
      url.pathname === "/api/v1/crm/dashboard/" ? { status: 200, body: dashboard() } : undefined,
    );
    renderApp("/crm");
    const confirmed = await screen.findByTestId("figure-confirmed");
    expect(confirmed).toHaveTextContent("1,234.5");
    expect(screen.getByTestId("figure-gross-collections")).toHaveTextContent("900");
    expect(screen.getByTestId("figure-receivables")).toHaveTextContent("334.5");
    // Customer figures are in their own dashboard view.
    await userEvent.click(screen.getByTestId("dashboard-view-customers"));
    expect(await screen.findByTestId("figure-contacts")).toHaveTextContent("12");
    expect(screen.getByTestId("figure-buyers")).toHaveTextContent("5");
  });

  it("lists customers without sales columns for agents", async () => {
    mockApi(agent, customersApi);
    renderApp("/crm/customers");
    const table = await screen.findByTestId("customers-table");
    expect(within(table).getByText("Sample Customer")).toBeInTheDocument();
    expect(within(table).queryByText("Confirmed sales")).not.toBeInTheDocument();
    expect(within(table).queryByText("Orders")).not.toBeInTheDocument();
  });

  it("lists customers with sales columns for Super Admins", async () => {
    mockApi(admin, (url) =>
      url.pathname === "/api/v1/crm/customers/"
        ? {
            status: 200,
            body: {
              ...emptyPage,
              count: 1,
              results: [
                customerRow({ sales: 2, historical_sales: 1, confirmed_sales_value: "640.00" }),
              ],
            },
          }
        : undefined,
    );
    renderApp("/crm/customers");
    const table = await screen.findByTestId("customers-table");
    expect(within(table).getByText("Confirmed sales")).toBeInTheDocument();
    expect(table).toHaveTextContent("640");
  });

  it("shows agents a customer's orders but no sales amounts", async () => {
    const id = "0190c0de-0000-7000-8000-0000000000c1";
    mockApi(agent, (url) =>
      url.pathname === `/api/v1/crm/customers/${id}/`
        ? { status: 200, body: profile(false) }
        : url.pathname === `/api/v1/crm/customers/${id}/timeline/`
          ? { status: 200, body: emptyPage }
          : undefined,
    );
    renderApp(`/crm/customers/${id}`);
    await screen.findByRole("heading", { name: "Sample Customer" });
    expect(screen.queryByText("Confirmed sales")).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("777.25");
  });

  it("shows Super Admins the customer's confirmed sales", async () => {
    const id = "0190c0de-0000-7000-8000-0000000000c1";
    mockApi(admin, (url) =>
      url.pathname === `/api/v1/crm/customers/${id}/`
        ? { status: 200, body: profile(true) }
        : url.pathname === `/api/v1/crm/customers/${id}/timeline/`
          ? { status: 200, body: emptyPage }
          : undefined,
    );
    renderApp(`/crm/customers/${id}`);
    await screen.findByRole("heading", { name: "Sample Customer" });
    expect(screen.getAllByText("Confirmed sales").length).toBeGreaterThan(0);
    expect(document.body).toHaveTextContent("777.25");
  });
});

describe("list state in the address", () => {
  it("restores search and page from the URL and resets the page on a new search", async () => {
    const user = userEvent.setup();
    const urls = mockApi(agent, customersApi);
    renderApp("/crm/customers?q=Sample&page=2");
    await waitFor(() => {
      const last = requestsTo(urls, "/api/v1/crm/customers/").at(-1);
      expect(last?.searchParams.get("q")).toBe("Sample");
      expect(last?.searchParams.get("page")).toBe("2");
    });
    const search = await screen.findByRole("searchbox");
    await user.clear(search);
    await user.type(search, "Other{Enter}");
    await waitFor(() => {
      const last = requestsTo(urls, "/api/v1/crm/customers/").at(-1);
      expect(last?.searchParams.get("q")).toBe("Other");
      expect(last?.searchParams.get("page")).toBe("1");
    });
  });
});

describe("customer retention filters (2026-12-18)", () => {
  it("combines the lifecycle and website account filters with the selected channel", async () => {
    const user = userEvent.setup();
    const urls = mockApi(agent, customersApi);
    renderApp("/crm/customers?stage=customer");
    await screen.findByTestId("customers-table");
    await user.selectOptions(screen.getByRole("combobox", { name: "Website account" }), "deleted");
    await waitFor(() => {
      const last = requestsTo(urls, "/api/v1/crm/customers/").at(-1);
      expect(last?.searchParams.get("account_status")).toBe("deleted");
      expect(last?.searchParams.get("stage")).toBe("customer");
      expect(last?.searchParams.get("page")).toBe("1");
    });
    const options = within(screen.getByRole("combobox", { name: "Website account" }))
      .getAllByRole("option")
      .map((option) => option.textContent);
    expect(options).toEqual([
      "All statuses",
      "Active",
      "Disabled",
      "Deleted from website",
      "No website account",
      "Unknown",
    ]);
  });

  it("shows every website account separately, never one collapsed status", async () => {
    mockApi(agent, (url) =>
      url.pathname === "/api/v1/crm/customers/"
        ? {
            status: 200,
            body: {
              ...emptyPage,
              count: 1,
              results: [
                customerRow({
                  website_accounts: [
                    { channel: "kent_fine_touch", status: "active" },
                    { channel: "kent_fine_touch", status: "deleted" },
                  ],
                }),
              ],
            },
          }
        : undefined,
    );
    renderApp("/crm/customers");
    const table = await screen.findByTestId("customers-table");
    expect(within(table).getByText("Active")).toBeInTheDocument();
    expect(within(table).getByText("Deleted from website")).toBeInTheDocument();
  });

  it("labels a customer without a website account", async () => {
    mockApi(agent, customersApi);
    renderApp("/crm/customers");
    const table = await screen.findByTestId("customers-table");
    expect(within(table).getByText("No website account")).toBeInTheDocument();
  });
});
