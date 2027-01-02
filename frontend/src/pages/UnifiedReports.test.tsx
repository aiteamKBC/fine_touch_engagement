/**
 * Global data source selector (compact searchable dropdown) and the unified Reports page with the
 * Shopify figures (owner prompt "Unified Reports and Global Data Source Selector", 2027-01-01):
 * every source option, search, keyboard use, persistence, Arabic labels; the Reports page without
 * the redundant source filter, old `source` links, the Shopify section only for the Shopify
 * source and report viewers, without duplicated figures, the scope notes of the financial
 * figures, and the former Shopify report address. All data is fictitious; the server is mocked.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import en from "../i18n/locales/en/common.json";
import i18n from "../i18n";

const REPORTS = ["business.view_reports", "business.view_sales", "business.view_customers"];
const WITH_SHOPIFY = [...REPORTS, "shopify.view_reports"];

const CHANNELS = [
  { code: "kent_wnl", name_ar: "Kent WNL", name_en: "Kent WNL" },
  { code: "kent_fine_touch", name_ar: "Kent Fine Touch", name_en: "Kent Fine Touch" },
  { code: "shopify", name_ar: "Shopify – السجل التاريخي", name_en: "Shopify – Historical" },
];

const totals = {
  orders: 155,
  order_value: "1012946.68",
  confirmed_sales: 108,
  confirmed_sales_value: "719097.00",
  receivables: 8,
  receivables_value: "62398.00",
  completed_collected: 100,
  completed_collected_value: "656699.00",
  unclassified: 0,
  returns: 0,
  cancelled: 19,
  open_orders: 28,
  currency: "EGP",
  gross_collections_value: "699699.00",
  gross_collections: 120,
  confirmed_refunds_value: 0,
  confirmed_refunds: 0,
  net_collections_value: "699699.00",
  collections_currency: "EGP",
  payments_to_verify: 108,
  incomplete: {},
};

const shopifyReport = {
  stores: [
    {
      store_ref: "kent_legacy",
      name_ar: "متجر Kent السابق",
      name_en: "Former Kent store",
      currency: "EGP",
      orders: 155,
      order_value: 1012946.68,
      confirmed_sales: 108,
      confirmed_sales_value: 719097,
      open_orders: 28,
      cancelled_orders: 19,
      returned_orders: 0,
      collected_value: 699699,
      gateway_verified_value: 0,
      staff_verified_value: 0,
      orders_with_refunds: 0,
      customers: 133,
      refunds: 0,
      refund_value: 0,
      payments_to_verify: 108,
      abandoned_checkouts: 14,
      abandoned_value: 52000,
      recovered_checkouts: 0,
      followed_up_checkouts: 0,
    },
  ],
  campaigns: [],
};

type Reply = { status: number; body: unknown };

function mockApi(permissions: string[], language: "en" | "ar" = "en") {
  const urls: URL[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const url = new URL(typeof input === "string" ? input : input.toString(), "http://test");
      urls.push(url);
      const path = decodeURIComponent(url.pathname);
      let reply: Reply = { status: 404, body: { error: { code: "not_found", message: "" } } };
      if (path === "/api/v1/auth/session/")
        reply = {
          status: 200,
          body: {
            state: "authenticated",
            user: {
              id: "u-1",
              email: "owner@example.com",
              full_name: "Owner",
              role: "super_admin",
              preferred_language: language,
              permissions,
              mfa_enabled: true,
              last_login: null,
            },
          },
        };
      else if (path === "/api/v1/crm/channels/")
        reply = { status: 200, body: { channels: CHANNELS } };
      else if (path === "/api/v1/crm/reports/sales/")
        reply = {
          status: 200,
          body: {
            totals,
            series: [],
            by_status: [],
            by_source: [],
            by_payment_method: [],
            excluded_test_records: 0,
            undated: { records: 0, excluded_by_date_range: false },
          },
        };
      else if (path === "/api/v1/shopify/report/") {
        if (!permissions.includes("shopify.view_reports"))
          reply = { status: 403, body: { error: { code: "forbidden", message: "" } } };
        else reply = { status: 200, body: shopifyReport };
      } else if (path === "/api/v1/shopify/stores/options/")
        reply = { status: 200, body: { stores: [] } };
      return Promise.resolve(new Response(JSON.stringify(reply.body), { status: reply.status }));
    }),
  );
  return urls;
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

function reportRequests(urls: URL[]) {
  return urls.filter((url) => url.pathname === "/api/v1/crm/reports/sales/");
}

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});
afterEach(() => vi.unstubAllGlobals());

describe("global data source dropdown", () => {
  it("shows All sources, lists every source, searches, and applies the choice", async () => {
    const user = userEvent.setup();
    const urls = mockApi(REPORTS);
    renderApp("/crm/reports");
    const button = await screen.findByRole("button", { name: /^Data source: All sources$/ });
    expect(button).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("radiogroup", { name: "Data source" })).toBeNull();

    await user.click(button);
    const list = await screen.findByRole("listbox", { name: "Data source" });
    await waitFor(() =>
      expect(
        within(list)
          .getAllByRole("option")
          .map((option) => option.textContent),
      ).toEqual([
        "All sources",
        "All online stores",
        "Kent WNL",
        "Kent Fine Touch",
        "Shopify – Historical",
        "Direct sales",
        "Historical sales",
      ]),
    );
    expect(within(list).getByRole("option", { name: "All sources" })).toHaveAttribute(
      "aria-selected",
      "true",
    );

    const search = screen.getByRole("combobox", { name: "Search sources" });
    expect(search).toHaveFocus();
    await user.type(search, "shop");
    expect(
      within(list)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["Shopify – Historical"]);
    await user.keyboard("{Enter}");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(screen.getByRole("button", { name: /^Data source:/ })).toHaveTextContent(
      "Shopify – Historical",
    );
    expect(window.localStorage.getItem("ftec.crm.channel")).toBe("shopify");
    await waitFor(() =>
      expect(reportRequests(urls).at(-1)?.searchParams.get("channel")).toBe("shopify"),
    );
  });

  it("moves with the arrow keys, says when nothing matches and closes on Escape", async () => {
    const user = userEvent.setup();
    const urls = mockApi(REPORTS);
    renderApp("/crm/reports");
    const button = await screen.findByRole("button", { name: /^Data source:/ });
    await screen.findByTestId("financial-figures");
    button.focus();
    await user.keyboard("{ArrowDown}");
    await screen.findByRole("listbox");
    await user.keyboard("{ArrowDown}{Enter}");
    await waitFor(() =>
      expect(reportRequests(urls).at(-1)?.searchParams.get("channel")).toBe("websites"),
    );
    expect(button).toHaveFocus();

    await user.click(button);
    await user.type(screen.getByRole("combobox", { name: "Search sources" }), "zzz");
    expect(screen.getByRole("listbox")).toHaveTextContent("No matching source");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(button).toHaveFocus();
    expect(window.localStorage.getItem("ftec.crm.channel")).toBe("websites");
  });

  it("closes without choosing when the pointer goes elsewhere", async () => {
    const user = userEvent.setup();
    mockApi(REPORTS);
    renderApp("/crm/reports");
    await user.click(await screen.findByRole("button", { name: /^Data source:/ }));
    await screen.findByRole("listbox");
    await user.click(screen.getByRole("heading", { name: "Reports" }));
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(window.localStorage.getItem("ftec.crm.channel")).toBeNull();
  });

  it("uses the Arabic source names in Arabic", async () => {
    const user = userEvent.setup();
    mockApi(REPORTS, "ar");
    await i18n.changeLanguage("ar");
    renderApp("/crm/reports");
    const button = await screen.findByRole("button", { name: /^مصدر البيانات: جميع المصادر$/ });
    await user.click(button);
    const list = await screen.findByRole("listbox");
    await waitFor(() =>
      expect(within(list).getByRole("option", { name: "Shopify – السجل التاريخي" })).toBeVisible(),
    );
    expect(within(list).getByRole("option", { name: "جميع المتاجر الإلكترونية" })).toBeVisible();
  });
});

describe("unified reports", () => {
  it("has no separate source filter and sends no source with the report", async () => {
    const urls = mockApi(REPORTS);
    renderApp("/crm/reports");
    await screen.findByTestId("financial-figures");
    expect(screen.queryByRole("combobox", { name: en.crm.columns.source })).toBeNull();
    expect(screen.getByRole("combobox", { name: en.crm.reports.group })).toBeInTheDocument();
    expect(reportRequests(urls).at(-1)?.searchParams.has("source")).toBe(false);
    expect(screen.queryByTestId("shopify-report-section")).toBeNull();
    expect(screen.queryByTestId("shopify-scope-notes")).toBeNull();
  });

  it("applies an old link's source to the data source selector and cleans the address", async () => {
    const urls = mockApi(REPORTS);
    const router = renderApp("/crm/reports?source=historical&date_from=2026-01-01");
    await screen.findByTestId("financial-figures");
    await waitFor(() => expect(router.state.location.search).toBe("?date_from=2026-01-01"));
    expect(screen.getByRole("button", { name: /^Data source:/ })).toHaveTextContent(
      "Historical sales",
    );
    const requests = reportRequests(urls);
    expect(requests.every((url) => url.searchParams.get("channel") === "historical")).toBe(true);
    expect(requests.at(-1)?.searchParams.get("date_from")).toBe("2026-01-01");
  });

  it("shows the Shopify store details for the Shopify source without repeating the totals", async () => {
    window.localStorage.setItem("ftec.crm.channel", "shopify");
    const urls = mockApi(WITH_SHOPIFY);
    renderApp("/crm/reports?date_from=2026-01-01&date_to=2026-12-31");
    const section = await screen.findByTestId("report-store-kent_legacy");
    // Figures the unified report already shows are not repeated.
    expect(within(section).queryByTestId("report-kent_legacy-orders")).toBeNull();
    expect(within(section).queryByTestId("report-kent_legacy-confirmedSales")).toBeNull();
    expect(within(section).queryByTestId("report-kent_legacy-collected")).toBeNull();
    expect(within(section).getByTestId("report-kent_legacy-customers")).toHaveTextContent("133");
    expect(within(section).getByTestId("report-kent_legacy-paymentsToVerify")).toHaveTextContent(
      "108",
    );
    expect(within(section).getByTestId("report-kent_legacy-gatewayVerified")).toBeInTheDocument();
    expect(within(section).getByTestId("report-kent_legacy-staffVerified")).toBeInTheDocument();
    expect(within(section).getByTestId("report-kent_legacy-abandonedCheckouts")).toHaveTextContent(
      "14",
    );
    expect(screen.getByTestId("campaigns-empty")).toBeInTheDocument();
    const shopify = urls.filter((url) => url.pathname === "/api/v1/shopify/report/").at(-1);
    expect(shopify?.searchParams.get("date_from")).toBe("2026-01-01");
    expect(shopify?.searchParams.get("date_to")).toBe("2026-12-31");
    // One set of headline figures, with the scope of each explained.
    expect(screen.getAllByTestId("figure-confirmed")).toHaveLength(1);
    expect(screen.getByTestId("figure-gross-collections")).toHaveTextContent("699,699");
    const notes = screen.getByTestId("shopify-scope-notes");
    expect(notes).toHaveTextContent("656,699");
    expect(notes).toHaveTextContent("no delivery confirmation or payment verification was added");
    expect(notes).toHaveTextContent("not verified collections");
  });

  it("keeps the Shopify store details from viewers without the Shopify report", async () => {
    window.localStorage.setItem("ftec.crm.channel", "shopify");
    const urls = mockApi(REPORTS);
    renderApp("/crm/reports");
    await screen.findByTestId("shopify-scope-notes");
    expect(screen.queryByTestId("shopify-report-section")).toBeNull();
    expect(urls.some((url) => url.pathname === "/api/v1/shopify/report/")).toBe(false);
  });

  it("opens Reports with the Shopify source from the former Shopify report address", async () => {
    const urls = mockApi(WITH_SHOPIFY);
    const router = renderApp("/commerce/report?date_from=2026-02-01&store=kent_legacy");
    await screen.findByTestId("report-store-kent_legacy");
    expect(router.state.location.pathname).toBe("/crm/reports");
    expect(router.state.location.search).toBe("?date_from=2026-02-01");
    expect(window.localStorage.getItem("ftec.crm.channel")).toBe("shopify");
    await waitFor(() =>
      expect(reportRequests(urls).at(-1)?.searchParams.get("channel")).toBe("shopify"),
    );
    // One reporting entry in the navigation.
    const nav = screen.getByRole("navigation", { name: "Main navigation" });
    expect(within(nav).getByRole("link", { name: "Reports" })).toHaveAttribute(
      "aria-current",
      "page",
    );
    expect(screen.queryByTestId("nav-shopify-report")).toBeNull();
  });
});
