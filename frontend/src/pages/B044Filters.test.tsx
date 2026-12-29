/**
 * B044 approved filter decisions: exact master-product filtering of the channel listings, the
 * open-only, text and date filters of website quotation requests, and the same text and date
 * filters in the UAT cleanup search. All data is fictitious; the server is mocked.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n from "../i18n";

type Seen = { url: URL; method: string };

const EMPTY = { results: [], count: 0, page: 1, page_size: 25 };

function mockApi(permissions: string[], role = "super_admin") {
  const calls: Seen[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://test");
      calls.push({ url, method: (init?.method ?? "GET").toUpperCase() });
      const path = url.pathname;
      let body: unknown = EMPTY;
      if (path === "/api/v1/auth/session/")
        body = {
          state: "authenticated",
          user: {
            id: "u-1",
            email: "admin@example.com",
            full_name: "Admin One",
            role,
            preferred_language: "en",
            permissions,
            mfa_enabled: true,
            last_login: null,
          },
        };
      else if (path === "/api/v1/crm/channels/") body = { channels: [] };
      else if (path === "/api/v1/crm/products/") body = { ...EMPTY, facets: [] };
      else if (path === "/api/v1/crm/quotes/") body = { ...EMPTY, can_assign: false };
      else if (path === "/api/v1/crm/uat-cleanup/") body = { results: [] };
      return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
    }),
  );
  return calls;
}

function lastTo(calls: Seen[], path: string) {
  return [...calls].reverse().find((c) => c.url.pathname === path && c.method === "GET");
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

const ADMIN = [
  "business.view_customers",
  "business.view_catalogue",
  "business.view_sales",
  "business.view_quotes",
  "business.view_reports",
  "business.review_data",
  "business.uat_cleanup",
];

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});

describe("exact master-product filter", () => {
  it("asks for the listings of one master product and can be cleared", async () => {
    const calls = mockApi(ADMIN);
    const router = renderApp("/crm/products?master=m-1&status=all");
    expect(await screen.findByTestId("master-filter")).toBeInTheDocument();
    await waitFor(() =>
      expect(lastTo(calls, "/api/v1/crm/products/")!.url.searchParams.get("master")).toBe("m-1"),
    );
    await userEvent.setup().click(screen.getByTestId("master-filter-clear"));
    await waitFor(() => expect(router.state.location.search).not.toContain("master"));
    expect(screen.queryByTestId("master-filter")).not.toBeInTheDocument();
  });
});

describe("website quotation request filters", () => {
  it("sends the open-only, text and date filters kept in the address", async () => {
    const calls = mockApi(ADMIN);
    renderApp("/crm/quotes?open_only=true&q=KFT&date_from=2026-12-01&date_to=2026-12-15");
    await waitFor(() => {
      const sent = lastTo(calls, "/api/v1/crm/quotes/")!.url.searchParams;
      expect(sent.get("open_only")).toBe("true");
      expect(sent.get("q")).toBe("KFT");
      expect(sent.get("date_from")).toBe("2026-12-01");
      expect(sent.get("date_to")).toBe("2026-12-15");
    });
  });
});

describe("cleanup search of quotation requests", () => {
  it("offers text and date filters and sends them", async () => {
    const calls = mockApi(ADMIN);
    renderApp("/crm/review/cleanup");
    const user = userEvent.setup();
    await user.click(await screen.findByTestId("uat-source-quotes"));
    await user.type(screen.getByLabelText("Reference, customer or product"), "Sara");
    await waitFor(
      () => expect(lastTo(calls, "/api/v1/crm/quotes/")!.url.searchParams.get("q")).toBe("Sara"),
      { timeout: 3000 },
    );
    expect(screen.getAllByLabelText("From date").length).toBeGreaterThan(0);
  });
});
