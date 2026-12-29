/**
 * Business dashboard: figures with counts, the order-status breakdown, the monthly chart, the
 * buyer metrics, data currency, and the drill-down drawer (parameters sent, totals from the
 * backend summary, loading / empty / error / permission-denied states, state kept on close,
 * Arabic). The backend computes every figure and enforces every permission; all data here is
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

const BASE_PERMS = ["accounts.manage_users", "business.view_reports"];
const ALL_PERMS = [
  ...BASE_PERMS,
  "business.view_customers",
  "business.view_catalogue",
  "business.view_sales",
  "business.view_quotes",
  "business.review_data",
];

function userWith(permissions: string[], language: "ar" | "en" = "en") {
  return {
    id: "u-admin",
    email: "admin@example.com",
    full_name: "Owner Admin",
    role: "super_admin",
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

function statusRow(
  status: string,
  financialClass: string,
  orders: number,
  value: number,
  share: string,
) {
  return {
    scope: "website",
    status,
    financial_class: financialClass,
    source_statuses: [status.toUpperCase()],
    orders,
    value,
    without_amount: 0,
    suspected_test_orders: status === "cancelled" ? 1 : 0,
    currency: "EGP",
    orders_share: share,
    value_share: null,
  };
}

type Month = { month: string; value: number; count: number };

function dashboard(months: Month[] = [{ month: "2026-11", value: 18500, count: 2 }]) {
  return {
    totals: {
      orders: 8,
      order_value: 101044,
      confirmed_sales: 2,
      confirmed_sales_value: 18500,
      unclassified: 0,
      unclassified_value: 0,
      returns: 1,
      returns_value: 16500,
      cancelled: 5,
      cancelled_value: 66044,
      open_orders: 0,
      open_value: 0,
      receivables: 1,
      receivables_value: 9250,
      currency: "EGP",
      suspected_test_orders: 3,
      suspected_test_order_value: 30000,
      suspected_test_confirmed_sales: 1,
      suspected_test_confirmed_value: 9250,
      suspected_test_receivables_value: 9250,
      qualifying_purchases: 1,
      confirmed_unidentified: 0,
      website_orders: 8,
      website_order_value: 101044,
      historical_sales: 0,
      historical_sales_value: 0,
      gross_collections_value: 9250,
      gross_collections: 1,
      confirmed_refunds_value: 0,
      confirmed_refunds: 0,
      net_collections_value: 9250,
      collections_currency: "EGP",
      incomplete: {},
    },
    by_source: [],
    status_breakdown: {
      website: {
        orders: 8,
        value: 101044,
        without_amount: 0,
        currency: "EGP",
        rows: [
          statusRow("delivered", "confirmed", 2, 18500, "25.0"),
          statusRow("cancelled", "cancelled", 5, 66044, "62.5"),
          statusRow("returned", "returned", 1, 16500, "12.5"),
        ],
      },
    },
    monthly: months.map((m) => ({
      month: m.month,
      source: "kent_fine_touch",
      order_value: m.value,
      confirmed_sales_value: m.value,
      confirmed_sales: m.count,
      receivables_value: 0,
      orders: m.count,
    })),
    monthly_undated: { confirmed_sales: 0, confirmed_sales_value: 0 },
    top_products: [],
    product_coverage: {
      confirmed_sales: 2,
      with_product_lines: 2,
      with_product_lines_value: 18500,
      shipping_value: 120,
      historical_without_lines: 0,
    },
    customers: {
      contacts: 525,
      leads: 211,
      prospects: 0,
      customers: 296,
      repeat_customers: 18,
      buyers: 1,
      repeat_buyers: 0,
      qualifying_purchases: 1,
    },
    work: {
      quote_requests: 4,
      quote_requests_suspected_test: 1,
      identity_reviews: 6,
      identity_reviews_quote_contacts: 2,
      identity_reviews_suspected_test: 3,
      product_suggestions: 6,
      product_suggestion_links: 2,
    },
    suspected_related_customers: 1,
    data_sources: [
      {
        code: "kent_fine_touch",
        name_ar: "كنت فاين تاتش",
        name_en: "Kent Fine Touch",
        copied_at: "2026-12-15T10:00:00Z",
        updated_at: "2026-12-15T12:00:00Z",
        live_updates: false,
        automatic_updates_enabled: false,
        last_update_failed: false,
        open_conflicts: 0,
        pending_changes: null,
      },
    ],
  };
}

function saleRow(key: string, amount: number) {
  return {
    sale_key: key,
    channel_code: "kent_fine_touch",
    source_system: "kent_fine_touch",
    source_reference: `REF-${key}`,
    customer_id: null,
    customer_name: null,
    sale_at: "2026-11-02T10:00:00Z",
    sale_date: "2026-11-02",
    currency: "EGP",
    net_amount: amount,
    order_status: "delivered",
    source_order_status: "DELIVERED",
    payment_status: "unpaid",
    source_payment_status: null,
    is_confirmed_sale: true,
    confirmation_decided: true,
    financial_class: "confirmed",
    collected_amount: 0,
    receivable_amount: amount,
    payment_method: null,
    is_test: false,
    shipping_amount: 0,
  };
}

/** One page of a larger selection: the summary covers all records, not only this page. */
const salesPage = {
  results: [saleRow("s1", 9250)],
  count: 2,
  page: 1,
  page_size: 25,
  summary: {
    orders: 2,
    order_value: 18500,
    confirmed_sales: 2,
    confirmed_sales_value: 18500,
    unclassified: 0,
    unclassified_value: 0,
    returns: 0,
    returns_value: 0,
    cancelled: 0,
    cancelled_value: 0,
    open_orders: 0,
    open_value: 0,
    currency: "EGP",
    suspected_test_orders: 1,
  },
};

type Reply = { status: number; body: unknown };

function mockApi(user: unknown, extra: (url: URL) => Reply | Promise<Reply> | undefined) {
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
          : (extra(url) ?? { status: 404, body: { error: { code: "not_found", message: "" } } });
      return Promise.resolve(reply).then(
        (value) => new Response(JSON.stringify(value.body), { status: value.status }),
      );
    }),
  );
  return urls;
}

function dashboardApi(
  body = dashboard(),
  drill?: (url: URL) => Reply | Promise<Reply> | undefined,
) {
  return (url: URL): Reply | Promise<Reply> | undefined => {
    if (url.pathname === "/api/v1/crm/dashboard/") return { status: 200, body };
    return drill?.(url);
  };
}

function renderApp(path = "/crm") {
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

const lastRequest = (urls: URL[], path: string) =>
  urls.filter((url) => url.pathname === path).at(-1);

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});

describe("dashboard figures", () => {
  it("shows counts with values, the buyer metrics and the reconciliation", async () => {
    mockApi(userWith(ALL_PERMS), dashboardApi());
    renderApp();
    const confirmed = await screen.findByTestId("figure-confirmed");
    expect(confirmed).toHaveTextContent("18,500");
    expect(confirmed).toHaveTextContent("Sales: 2");
    expect(confirmed).toHaveTextContent("includes 1 suspected test");
    await userEvent.click(screen.getByTestId("dashboard-view-customers"));
    expect(await screen.findByTestId("figure-contacts")).toHaveTextContent("525");
    expect(screen.getByTestId("figure-buyers")).toHaveTextContent("1");
    expect(screen.getByTestId("figure-repeat-buyers")).toHaveTextContent("0");
    expect(screen.getByTestId("buyers-reconciliation")).toHaveTextContent(
      "Confirmed sales (2) = qualifying purchases (1) + suspected test sales (1) + sales without an identified customer (0)",
    );
  });

  it("warns prominently about suspected test records", async () => {
    mockApi(userWith(ALL_PERMS), dashboardApi());
    renderApp();
    const banner = await screen.findByTestId("suspected-banner");
    expect(banner).toHaveTextContent("Suspected test orders: 3");
    expect(banner).toHaveTextContent("Confirmed sales affected: 1");
    expect(
      within(banner).getByRole("button", { name: "View suspected orders" }),
    ).toBeInTheDocument();
  });

  it("shows the order-status breakdown with counts, values and shares", async () => {
    mockApi(userWith(ALL_PERMS), dashboardApi());
    renderApp("/crm?view=sources");
    const table = await screen.findByTestId("status-breakdown-website");
    const rows = within(table).getAllByTestId("status-row");
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent("25.0%");
    expect(rows[0]).toHaveTextContent("18,500");
    expect(rows[1]).toHaveTextContent("62.5%");
    expect(rows[1]).toHaveTextContent("66,044");
    expect(rows[2]).toHaveTextContent("12.5%");
    expect(table).toHaveTextContent("100%");
    expect(screen.queryByTestId("status-breakdown-historical")).not.toBeInTheDocument();
    // Website status codes are shown with their business label, never as bare codes.
    expect(rows[0]).toHaveTextContent("Delivered");
    expect(rows[0]).not.toHaveTextContent("DELIVERED");
  });

  it("shows data freshness without update diagnostics (System status only)", async () => {
    mockApi(userWith(ALL_PERMS), dashboardApi());
    renderApp("/crm?view=freshness");
    const source = await screen.findByTestId("data-source");
    expect(source).not.toHaveTextContent(/pending changes|automatic updates/i);
  });
});

describe("monthly chart", () => {
  it("draws a single month as one bounded bar", async () => {
    mockApi(userWith(ALL_PERMS), dashboardApi());
    renderApp();
    const chart = await screen.findByTestId("period-chart");
    const bars = within(chart).getAllByTestId("period-bar");
    expect(bars).toHaveLength(1);
    expect(bars[0]).toHaveAttribute("data-value", "18500");
  });

  it("shows months without sales as zero between months with sales", async () => {
    const body = dashboard([
      { month: "2026-08", value: 5000, count: 1 },
      { month: "2026-11", value: 18500, count: 2 },
    ]);
    mockApi(userWith(ALL_PERMS), dashboardApi(body));
    renderApp();
    const bars = within(await screen.findByTestId("period-chart")).getAllByTestId("period-bar");
    expect(bars.map((bar) => bar.getAttribute("data-value"))).toEqual(["5000", "0", "0", "18500"]);
  });

  it("opens a month's confirmed sales", async () => {
    const user = userEvent.setup();
    const urls = mockApi(
      userWith(ALL_PERMS),
      dashboardApi(dashboard(), (url) =>
        url.pathname === "/api/v1/crm/sales/" ? { status: 200, body: salesPage } : undefined,
      ),
    );
    renderApp();
    const chart = await screen.findByTestId("period-chart");
    await user.click(within(chart).getByRole("button"));
    await screen.findByTestId("drill-drawer");
    await waitFor(() => expect(lastRequest(urls, "/api/v1/crm/sales/")).toBeDefined());
    const params = lastRequest(urls, "/api/v1/crm/sales/")!.searchParams;
    expect(params.get("financial_classes")).toBe("confirmed");
    expect(params.get("date_from")).toBe("2026-11-01");
    expect(params.get("date_to")).toBe("2026-11-30");
  });
});

describe("drill-down drawer", () => {
  it("opens the records behind a figure with the backend count and total", async () => {
    const user = userEvent.setup();
    window.localStorage.setItem("ftec.crm.channel", "kent_fine_touch");
    const urls = mockApi(
      userWith(ALL_PERMS),
      dashboardApi(dashboard(), (url) =>
        url.pathname === "/api/v1/crm/sales/" ? { status: 200, body: salesPage } : undefined,
      ),
    );
    renderApp();
    await user.click(await screen.findByTestId("figure-confirmed"));
    const drawer = await screen.findByTestId("drill-drawer");
    const summary = await within(drawer).findByTestId("drill-summary");
    // Count and total come from the summary of every matching record, not the one row shown.
    expect(summary).toHaveTextContent("Records2");
    expect(summary).toHaveTextContent("18,500");
    expect(within(drawer).getAllByRole("row")).toHaveLength(2);
    const params = lastRequest(urls, "/api/v1/crm/sales/")!.searchParams;
    expect(params.get("channel")).toBe("kent_fine_touch");
    expect(params.get("financial_classes")).toBe("confirmed");
  });

  it("sends the status, the repeat-buyer threshold and the payment basis", async () => {
    const user = userEvent.setup();
    const urls = mockApi(
      userWith(ALL_PERMS),
      dashboardApi(dashboard(), (url) => {
        if (url.pathname === "/api/v1/crm/sales/") return { status: 200, body: salesPage };
        if (url.pathname === "/api/v1/crm/dashboard/buyers/")
          return {
            status: 200,
            body: {
              results: [],
              count: 0,
              page: 1,
              page_size: 25,
              summary: { customers: 0, purchases: 0, value: 0, buyers: 0, repeat_buyers: 0 },
            },
          };
        if (url.pathname === "/api/v1/crm/payments/")
          return { status: 403, body: { error: { code: "permission_denied", message: "" } } };
        return undefined;
      }),
    );
    renderApp("/crm?view=sources");
    const table = await screen.findByTestId("status-breakdown-website");
    await user.click(within(within(table).getAllByTestId("status-row")[1]!).getByRole("button"));
    await screen.findByTestId("drill-drawer");
    await waitFor(() => {
      const params = lastRequest(urls, "/api/v1/crm/sales/")!.searchParams;
      expect(params.get("order_status")).toBe("cancelled");
      expect(params.get("financial_classes")).toBe("cancelled");
      expect(params.get("source")).toBe("channels");
    });
    await user.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByTestId("drill-drawer")).not.toBeInTheDocument());

    await user.click(screen.getByTestId("dashboard-view-customers"));
    await user.click(await screen.findByTestId("figure-repeat-buyers"));
    // An empty selection says so rather than showing a blank panel.
    expect(await screen.findByText("No records match this figure.")).toBeInTheDocument();
    expect(
      lastRequest(urls, "/api/v1/crm/dashboard/buyers/")!.searchParams.get("min_purchases"),
    ).toBe("2");
    await user.click(screen.getByTestId("drill-drawer-close"));
    await waitFor(() => expect(screen.queryByTestId("drill-drawer")).not.toBeInTheDocument());

    await user.click(screen.getByTestId("dashboard-view-sales"));
    await user.click(await screen.findByTestId("figure-net-collections"));
    // The backend refused: the drawer shows the permission state, not an empty list.
    expect(await screen.findByTestId("permission-denied")).toHaveTextContent(
      "You do not have permission to view these records.",
    );
    expect(lastRequest(urls, "/api/v1/crm/payments/")!.searchParams.get("basis")).toBe("net");
  });

  it("shows a loading state and then an error without leaving the dashboard", async () => {
    const user = userEvent.setup();
    let release!: (reply: Reply) => void;
    const slow = new Promise<Reply>((resolve) => {
      release = resolve;
    });
    const router = renderAppWith(
      dashboardApi(dashboard(), (url) =>
        url.pathname === "/api/v1/crm/sales/" ? slow : undefined,
      ),
    );
    await user.type(await screen.findByLabelText("From"), "2026-01-01");
    await user.click(screen.getByTestId("figure-order-value"));
    const drawer = await screen.findByTestId("drill-drawer");
    expect(within(drawer).getByRole("status")).toBeInTheDocument();
    release({ status: 500, body: { error: { code: "server_error", message: "Failed" } } });
    expect(await within(drawer).findByRole("alert")).toBeInTheDocument();

    await user.click(screen.getByTestId("drill-drawer-overlay"));
    await waitFor(() => expect(screen.queryByTestId("drill-drawer")).not.toBeInTheDocument());
    expect(router.state.location.pathname).toBe("/crm");
    // The dashboard's own filter is kept after the drawer closes.
    expect(screen.getByLabelText("From")).toHaveValue("2026-01-01");
  });

  it("does not make figures clickable without the matching permission", async () => {
    mockApi(userWith(BASE_PERMS), dashboardApi());
    renderApp();
    const confirmed = await screen.findByTestId("figure-confirmed");
    expect(confirmed.tagName).toBe("DIV");
    expect(screen.queryByTestId("work-items")).not.toHaveTextContent(/quote requests/i);
    await userEvent.click(screen.getByTestId("dashboard-view-customers"));
    expect((await screen.findByTestId("figure-buyers")).tagName).toBe("DIV");
    await userEvent.click(screen.getByTestId("dashboard-view-sources"));
    expect(
      within(await screen.findByTestId("status-breakdown-website")).queryByRole("button"),
    ).toBeNull();
  });

  it("opens in Arabic from the left with Arabic labels", async () => {
    const user = userEvent.setup();
    await i18n.changeLanguage("ar");
    mockApi(
      userWith(ALL_PERMS, "ar"),
      dashboardApi(dashboard(), (url) =>
        url.pathname === "/api/v1/crm/sales/" ? { status: 200, body: salesPage } : undefined,
      ),
    );
    renderApp("/crm?view=customers");
    expect(await screen.findByTestId("figure-buyers")).toHaveTextContent("المشترون");
    await user.click(screen.getByTestId("dashboard-view-sales"));
    await user.click(await screen.findByTestId("figure-confirmed"));
    const drawer = await screen.findByTestId("drill-drawer");
    expect(drawer).toHaveAttribute("dir", "rtl");
    expect(drawer.className).toContain("left-0");
    expect(await within(drawer).findByTestId("drill-summary")).toHaveTextContent("السجلات");
  });
});

function renderAppWith(extra: (url: URL) => Reply | Promise<Reply> | undefined) {
  mockApi(userWith(ALL_PERMS), extra);
  return renderApp();
}

describe("final remediation (F-01, F-06)", () => {
  it("shows verified and unverifiable outstanding records, matching the drill-down", async () => {
    const user = userEvent.setup();
    const body = dashboard();
    Object.assign(body.totals, {
      receivables: 1,
      receivables_unverified: 2,
      receivable_records: 3,
    });
    const urls = mockApi(
      userWith(ALL_PERMS),
      dashboardApi(body, (url) =>
        url.pathname === "/api/v1/crm/sales/" ? { status: 200, body: salesPage } : undefined,
      ),
    );
    renderApp();
    const card = await screen.findByTestId("figure-receivables");
    expect(card).toHaveTextContent("Sales: 1");
    expect(card).toHaveTextContent("Amount due cannot be verified: 2");
    // The work item counts every record its drill-down lists.
    expect(screen.getByTestId("action-awaiting-collection")).toHaveTextContent("3");
    await user.click(card);
    await waitFor(() =>
      expect(lastRequest(urls, "/api/v1/crm/sales/")!.searchParams.get("receivable")).toBe(
        "due_or_unverified",
      ),
    );
  });

  it("lists records without a sale date without any date range", async () => {
    const user = userEvent.setup();
    const body = {
      ...dashboard(),
      undated: {
        records: 18,
        orders: 0,
        register_records: 18,
        historical_return_entries: 0,
        confirmed_sales: 0,
        historical_records: 18,
        excluded_by_date_range: true,
      },
    };
    const urls = mockApi(
      userWith(ALL_PERMS),
      dashboardApi(body, (url) =>
        url.pathname === "/api/v1/crm/sales/" ? { status: 200, body: salesPage } : undefined,
      ),
    );
    renderApp();
    const item = await screen.findByTestId("action-undated");
    expect(item).toHaveTextContent("Records without a sale date");
    expect(item).toHaveTextContent("18");
    expect(item).toHaveTextContent("Not included in the selected period");
    await user.click(within(item).getByRole("button"));
    await waitFor(() => {
      const params = lastRequest(urls, "/api/v1/crm/sales/")!.searchParams;
      expect(params.get("undated")).toBe("true");
      expect(params.get("date_from")).toBeNull();
      expect(params.get("date_to")).toBeNull();
    });
  });
});
