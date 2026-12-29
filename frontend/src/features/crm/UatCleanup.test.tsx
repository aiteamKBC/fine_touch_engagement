/**
 * Acceptance-test cleanup screen (B042 final decision, B044; backend apps/business/uat_cleanup.py).
 * Records are added by hand only (nothing pre-selected), the impact is checked before anything is
 * removed, a reason and a danger confirmation are required, the token of the latest preview is
 * sent, a changed selection needs a new check, and a restore needs a reason. All data is fictitious.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../../app/Providers";
import i18n from "../../i18n";
import { ChannelProvider } from "./channel";
import { UatCleanup } from "./UatCleanup";

type Reply = { status: number; body: unknown };
type Call = { path: string; method: string; body: unknown };

const saleRow = (overrides: Record<string, unknown>) => ({
  sale_key: "kent_wnl:501",
  channel_code: "kent_wnl",
  source_system: "kent_wnl",
  source_reference: "501",
  customer_id: null,
  customer_name: "Sample Buyer",
  sale_at: "2026-12-20T10:00:00Z",
  sale_date: "2026-12-20",
  currency: "EGP",
  net_amount: "1000.00",
  order_status: "open",
  source_order_status: null,
  payment_status: "unpaid",
  source_payment_status: null,
  is_confirmed_sale: false,
  confirmation_decided: false,
  financial_class: "open",
  collected_amount: null,
  receivable_amount: null,
  payment_method: null,
  is_test: false,
  shipping_amount: null,
  verified_collected_amount: null,
  staff_verified_amount: null,
  verification_status: null,
  unverified_amount: null,
  verified_not_recorded_amount: null,
  ...overrides,
});

const SALES = {
  results: [
    saleRow({}),
    saleRow({
      sale_key: "historical_import:9",
      channel_code: null,
      source_system: "historical_import",
      source_reference: "H-9",
    }),
  ],
  count: 2,
  page: 1,
  page_size: 10,
  summary: {
    orders: 2,
    confirmed_sales: 0,
    unclassified: 0,
    returns: 0,
    cancelled: 0,
    open_orders: 2,
  },
};

const impact = {
  sales: 1,
  order_value: "1000.00",
  confirmed_sales: 0,
  confirmed_sales_value: "0",
  collected_value: "0",
  receivables_value: "0",
  purchases: 0,
  quote_requests: 0,
  customers: 0,
};

const cleanPreview = {
  records: [
    {
      kind: "sale",
      key: "kent_wnl:501",
      source_system: "kent_wnl",
      financial_class: "open",
      net_amount: "1000.00",
      collected_amount: "0",
      currency: "EGP",
      customer_id: null,
    },
  ],
  blockers: [],
  warnings: [],
  impact,
  confirmation_token: "token-1",
};

function mockApi(reply: (call: Call) => Reply | undefined = () => undefined) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(typeof input === "string" ? input : input.toString(), "http://test");
      const call = {
        path: url.pathname,
        method: (init?.method ?? "GET").toUpperCase(),
        body: typeof init?.body === "string" ? JSON.parse(init.body) : null,
      };
      calls.push(call);
      const value: Reply =
        reply(call) ??
        (call.path === "/api/v1/crm/channels/"
          ? { status: 200, body: { channels: [] } }
          : call.path === "/api/v1/crm/sales/"
            ? { status: 200, body: SALES }
            : call.path === "/api/v1/crm/uat-cleanup/" && call.method === "GET"
              ? { status: 200, body: { results: [] } }
              : { status: 404, body: { error: { code: "not_found", message: "" } } });
      return Promise.resolve(new Response(JSON.stringify(value.body), { status: value.status }));
    }),
  );
  return calls;
}

function renderCleanup() {
  const router = createMemoryRouter([{ path: "*", element: <UatCleanup /> }], {
    initialEntries: ["/crm/review/cleanup"],
  });
  const client = createQueryClient();
  client.setQueryDefaults([], { retry: false });
  return render(
    <Providers client={client}>
      <ChannelProvider>
        <RouterProvider router={router} />
      </ChannelProvider>
    </Providers>,
  );
}

const posts = (calls: Call[], path: string) =>
  calls.filter((c) => c.method === "POST" && c.path === path);
const PREVIEW = "/api/v1/crm/uat-cleanup/preview/";
const APPLY = "/api/v1/crm/uat-cleanup/";

async function addFirstSale(user: ReturnType<typeof userEvent.setup>) {
  const results = await screen.findByTestId("uat-results");
  await user.click(within(results).getByTestId("uat-add"));
}

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("UatCleanup", () => {
  it("selects nothing by itself and refuses historical sales with the reason", async () => {
    const calls = mockApi();
    renderCleanup();
    const results = await screen.findByTestId("uat-results");
    expect(screen.getByTestId("uat-selection-empty")).toBeInTheDocument();
    expect(screen.queryByTestId("uat-selected")).toBeNull();
    expect(screen.getByTestId("uat-check")).toBeDisabled();
    // One eligible sale with its add button; the historical sale is explained, not offered.
    expect(within(results).getAllByTestId("uat-add")).toHaveLength(1);
    expect(within(results).getByTestId("uat-ineligible")).toHaveTextContent(
      "Historical sales are the approved starting figures",
    );
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(0);
  });

  it("checks the impact of exactly the records added and explains blockers", async () => {
    const user = userEvent.setup();
    const calls = mockApi((call) =>
      call.path === PREVIEW
        ? {
            status: 200,
            body: {
              ...cleanPreview,
              blockers: [{ kind: "sale", key: "kent_wnl:501", code: "already_cleaned" }],
              warnings: [{ kind: "sale", key: "kent_wnl:501", code: "has_collected_money" }],
            },
          }
        : undefined,
    );
    renderCleanup();
    await addFirstSale(user);
    expect(screen.getByTestId("uat-selected")).toHaveTextContent("Sale 501");
    await user.click(screen.getByTestId("uat-check"));
    expect(await screen.findByTestId("uat-blocker-already_cleaned")).toHaveTextContent(
      "already removed from the figures by an earlier cleanup",
    );
    expect(screen.getByTestId("uat-warning-has_collected_money")).toBeInTheDocument();
    expect(screen.getByTestId("uat-blocked")).toBeInTheDocument();
    expect(screen.getByTestId("uat-impact")).toHaveTextContent("Sales1");
    expect(screen.queryByTestId("uat-apply")).toBeNull();
    expect(posts(calls, PREVIEW)[0]?.body).toEqual({
      records: [{ kind: "sale", key: "kent_wnl:501" }],
    });
  });

  it("requires a reason and a confirmation, then sends the preview token", async () => {
    const user = userEvent.setup();
    const calls = mockApi((call) => {
      if (call.path === PREVIEW) return { status: 200, body: cleanPreview };
      if (call.path === APPLY && call.method === "POST")
        return { status: 200, body: { batch_id: "b-1", records: 1, impact } };
      return undefined;
    });
    renderCleanup();
    await addFirstSale(user);
    await user.click(screen.getByTestId("uat-check"));
    const apply = await screen.findByTestId("uat-apply");
    expect(screen.getByTestId("uat-amounts")).toHaveTextContent("EGP");
    expect(apply).toBeDisabled();
    await user.type(screen.getByTestId("uat-reason"), "short");
    expect(apply).toBeDisabled();
    await user.type(screen.getByTestId("uat-reason"), " test order");
    expect(apply).toBeEnabled();

    await user.click(apply);
    const dialog = await screen.findByTestId("confirm-dialog");
    expect(dialog).toHaveTextContent("1 sales, 0 website quote requests and 0 customers");
    expect(dialog).toHaveTextContent("Nothing is deleted");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByTestId("confirm-dialog")).toBeNull());
    expect(posts(calls, APPLY)).toHaveLength(0);

    await user.click(screen.getByTestId("uat-apply"));
    await user.click(await screen.findByTestId("confirm-accept"));
    await screen.findByTestId("uat-applied");
    expect(posts(calls, APPLY)[0]?.body).toEqual({
      records: [{ kind: "sale", key: "kent_wnl:501" }],
      reason: "short test order",
      confirmation_token: "token-1",
    });
  });

  it("a changed selection needs a new impact check", async () => {
    const user = userEvent.setup();
    const calls = mockApi((call) => {
      if (call.path === PREVIEW) return { status: 200, body: cleanPreview };
      if (call.path === "/api/v1/crm/customers/")
        return {
          status: 200,
          body: {
            results: [
              {
                customer_id: "0190c0de-0000-7000-8000-0000000000c1",
                customer_type: "individual",
                display_name: "Sample Buyer",
                status: "active",
                lifecycle_stage: "lead",
                source_system: "kent_wnl",
                primary_phone: "+201000000051",
                channel_codes: ["kent_wnl"],
                created_at: "2026-12-20T10:00:00Z",
              },
            ],
            count: 1,
            page: 1,
            page_size: 10,
          },
        };
      return undefined;
    });
    renderCleanup();
    await addFirstSale(user);
    await user.click(screen.getByTestId("uat-check"));
    await screen.findByTestId("uat-apply");
    // Adding another record after the check: the old preview no longer applies.
    await user.click(screen.getByTestId("uat-source-customers"));
    await waitFor(() =>
      expect(
        within(screen.getByTestId("uat-results")).getByText("Sample Buyer"),
      ).toBeInTheDocument(),
    );
    await addFirstSale(user);
    expect(screen.getAllByTestId("uat-selected")).toHaveLength(2);
    expect(screen.getByTestId("uat-preview-stale")).toBeInTheDocument();
    expect(screen.queryByTestId("uat-apply")).toBeNull();
    // Removing a record also requires a new check.
    await user.click(screen.getAllByTestId("uat-remove")[0] as HTMLElement);
    expect(screen.getByTestId("uat-preview-stale")).toBeInTheDocument();
    expect(posts(calls, PREVIEW)).toHaveLength(1);
  });

  it("explains that the cleanup is not installed yet", async () => {
    const user = userEvent.setup();
    mockApi((call) =>
      call.path === PREVIEW
        ? {
            status: 200,
            body: {
              ...cleanPreview,
              blockers: [{ kind: "", key: "", code: "cleanup_not_installed" }],
            },
          }
        : undefined,
    );
    renderCleanup();
    await addFirstSale(user);
    await user.click(screen.getByTestId("uat-check"));
    expect(await screen.findByTestId("uat-not-installed")).toHaveTextContent(
      "available after the current release is installed",
    );
    expect(screen.queryByTestId("uat-apply")).toBeNull();
  });

  it("restoring a cleanup requires a reason", async () => {
    const user = userEvent.setup();
    const RESTORE = "/api/v1/crm/uat-cleanup/b-1/restore/";
    const calls = mockApi((call) => {
      if (call.path === APPLY && call.method === "GET")
        return {
          status: 200,
          body: {
            results: [
              {
                batch_id: "b-1",
                cleaned_at: "2026-12-27T10:00:00Z",
                reason: "Acceptance test orders",
                sales: 2,
                quote_requests: 1,
                customers: 1,
                restored: false,
              },
            ],
          },
        };
      if (call.path === RESTORE)
        return { status: 200, body: { batch_id: "b-1", records: 4, customers_restored: 1 } };
      return undefined;
    });
    renderCleanup();
    const batch = await screen.findByTestId("uat-batch");
    expect(batch).toHaveTextContent("2 sales · 1 website quote requests · 1 customers");
    await user.click(within(batch).getByTestId("uat-restore"));
    const accept = await screen.findByTestId("confirm-accept");
    expect(accept).toBeDisabled();
    await user.type(screen.getByTestId("confirm-reason"), "Records belong to a real customer");
    expect(accept).toBeEnabled();
    await user.click(accept);
    await waitFor(() => expect(posts(calls, RESTORE)).toHaveLength(1));
    expect(posts(calls, RESTORE)[0]?.body).toEqual({
      reason: "Records belong to a real customer",
    });
  });
});
