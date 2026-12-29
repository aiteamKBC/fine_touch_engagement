/**
 * Data review (B044): every decision that changes customer or product records states its
 * consequence in a confirmation first (cancel sends nothing), the retired test-confirmation wording
 * is gone, earlier test marks are described in business terms and the held historical rows stay
 * read-only. All data is fictitious.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../../app/Providers";
import type { IdentityReview, ProductSuggestion } from "../../features/crm/api";
import { ChannelProvider } from "../../features/crm/channel";
import i18n from "../../i18n";
import {
  HeldHistoricalPage,
  IdentityReviewItem,
  IdentityReviewPage,
  SuggestionItem,
  TestRecordsPage,
} from "./ReviewPages";

type Reply = { status: number; body: unknown };
type Call = { path: string; method: string; body: unknown };

const page = (results: unknown[]) => ({ results, count: results.length, page: 1, page_size: 20 });

function mockApi(permissions: string[], reply: (call: Call) => Reply | undefined) {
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
      const value: Reply = call.path.startsWith("/api/v1/auth/session/")
        ? {
            status: 200,
            body: {
              state: "authenticated",
              user: {
                id: "u-1",
                email: "admin@example.com",
                full_name: "Owner Admin",
                role: "super_admin",
                preferred_language: "en",
                permissions,
                mfa_enabled: true,
                last_login: null,
              },
            },
          }
        : call.path === "/api/v1/crm/channels/"
          ? { status: 200, body: { channels: [] } }
          : (reply(call) ?? { status: 404, body: { error: { code: "not_found", message: "" } } });
      return Promise.resolve(new Response(JSON.stringify(value.body), { status: value.status }));
    }),
  );
  return calls;
}

function renderPage(element: ReactNode, path = "/") {
  const router = createMemoryRouter([{ path: "*", element }], { initialEntries: [path] });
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

const posts = (calls: Call[]) => calls.filter((c) => c.method === "POST");

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});
afterEach(() => {
  vi.unstubAllGlobals();
});

const CUSTOMER = "0190c0de-0000-7000-8000-0000000000b1";
const review = (overrides: Partial<IdentityReview> = {}): IdentityReview => ({
  id: "r-1",
  linked_customer_id: null,
  linked_customer_name: null,
  channel_code: "kent_wnl",
  reference_type: "order_contact",
  external_id: "14",
  reason: "name_conflict_for_phone",
  status: "open",
  customer_id: null,
  created_at: "2026-12-28T10:00:00Z",
  evidence: null,
  record: { name: "Sample Person", phone: "+201000000041", net_amount: null },
  candidate_customers: [
    {
      customer_id: CUSTOMER,
      display_name: "Existing Customer",
      primary_phone: "+201000000041",
      lifecycle_stage: "lead",
    },
  ],
  related_customers: [],
  ...overrides,
});

const reviewResult = { status: 200, body: { id: "r-1", status: "linked", customer_id: CUSTOMER } };

describe("Duplicate check", () => {
  it("linking asks first and states the consequence; cancel sends nothing", async () => {
    const user = userEvent.setup();
    const calls = mockApi([], (call) =>
      call.path === "/api/v1/crm/review/identities/r-1/link/" ? reviewResult : undefined,
    );
    renderPage(<IdentityReviewItem review={review()} />);
    await user.click(screen.getByRole("button", { name: "Same customer" }));
    const dialog = await screen.findByTestId("confirm-dialog");
    expect(dialog).toHaveTextContent(
      "Link this website record to Existing Customer? Its orders and contact details will appear in that customer's history.",
    );
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByTestId("confirm-dialog")).toBeNull());
    expect(posts(calls)).toHaveLength(0);

    await user.click(screen.getByRole("button", { name: "Same customer" }));
    await user.click(await screen.findByTestId("confirm-accept"));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0]).toMatchObject({
      path: "/api/v1/crm/review/identities/r-1/link/",
      body: { customer_id: CUSTOMER },
    });
  });

  it("creating a customer asks first; cancel sends nothing", async () => {
    const user = userEvent.setup();
    const calls = mockApi([], (call) =>
      call.path === "/api/v1/crm/review/identities/r-1/create/" ? reviewResult : undefined,
    );
    renderPage(<IdentityReviewItem review={review()} />);
    await user.click(screen.getByRole("button", { name: "Create new customer" }));
    expect(await screen.findByTestId("confirm-dialog")).toHaveTextContent(
      "Use this only when no existing customer is the same person.",
    );
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByTestId("confirm-dialog")).toBeNull());
    expect(posts(calls)).toHaveLength(0);

    await user.click(screen.getByRole("button", { name: "Create new customer" }));
    await user.click(await screen.findByTestId("confirm-accept"));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0]?.path).toBe("/api/v1/crm/review/identities/r-1/create/");
  });

  it("uses the duplicate-check wording and no longer offers test confirmation", async () => {
    mockApi([], (call) =>
      call.path === "/api/v1/crm/review/identities/" ? { status: 200, body: page([]) } : undefined,
    );
    renderPage(<IdentityReviewPage />, "/crm/review/identities");
    expect((await screen.findAllByText("Duplicate check")).length).toBeGreaterThan(0);
    const hint = screen.getByText(/could not be matched with certainty/);
    expect(hint.textContent).not.toMatch(/test/i);
    expect(document.body.textContent).not.toMatch(/test record/i);
  });
});

describe("Product matching", () => {
  const suggestion: ProductSuggestion = {
    master_product_id: "m-1",
    kind: "item",
    name_ar: "كنبة",
    name_en: "Sofa",
    status: "suggested",
    links: [],
  };

  it("same product explains the catalogue effect before deciding", async () => {
    const user = userEvent.setup();
    const calls = mockApi([], (call) =>
      call.path === "/api/v1/crm/review/products/m-1/decide/"
        ? { status: 200, body: { decided_links: 2 } }
        : undefined,
    );
    renderPage(<SuggestionItem suggestion={suggestion} />);
    await user.click(screen.getByRole("button", { name: "Same product" }));
    expect(await screen.findByTestId("confirm-dialog")).toHaveTextContent(
      "treated as one product in the master catalogue and in reports",
    );
    await user.click(screen.getByTestId("confirm-accept"));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0]?.body).toEqual({ confirm: true });
  });

  it("different products explains that they stay separate; cancel sends nothing", async () => {
    const user = userEvent.setup();
    const calls = mockApi([], () => undefined);
    renderPage(<SuggestionItem suggestion={suggestion} />);
    await user.click(screen.getByRole("button", { name: "Different products" }));
    expect(await screen.findByTestId("confirm-dialog")).toHaveTextContent(
      "The suggestion will be closed and the listings stay separate",
    );
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByTestId("confirm-dialog")).toBeNull());
    expect(posts(calls)).toHaveLength(0);
  });
});

describe("Earlier test marks", () => {
  const rows = [
    {
      id: "t-1",
      channel_code: "kent_wnl",
      entity: "customer_account",
      source_pk: "88421",
      status: "active",
      reason: "Staff training account",
      created_at: "2026-12-01T10:00:00Z",
      withdrawn_at: null,
    },
  ];

  it("describes the record in business terms and confirms a withdrawal", async () => {
    const user = userEvent.setup();
    const calls = mockApi([], (call) => {
      if (call.path === "/api/v1/crm/review/test-records/")
        return { status: 200, body: page(rows) };
      if (call.path === "/api/v1/crm/review/test-records/t-1/withdraw/")
        return { status: 200, body: { id: "t-1", status: "withdrawn" } };
      return undefined;
    });
    renderPage(<TestRecordsPage />, "/crm/review/test-records");
    const row = await screen.findByTestId("test-record");
    expect(row).toHaveTextContent("Website customer account");
    expect(row).toHaveTextContent("Staff training account");
    expect(row).not.toHaveTextContent("88421");
    expect(
      screen.getByText(
        "Records confirmed as tests before the current rules. They no longer change any figures. Withdraw an entry to remove the old mark.",
      ),
    ).toBeInTheDocument();

    await user.click(screen.getByTestId("test-record-withdraw"));
    expect(await screen.findByTestId("confirm-dialog")).toHaveTextContent("No figure changes");
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByTestId("confirm-dialog")).toBeNull());
    expect(posts(calls)).toHaveLength(0);

    await user.click(screen.getByTestId("test-record-withdraw"));
    await user.click(await screen.findByTestId("confirm-accept"));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0]?.path).toBe("/api/v1/crm/review/test-records/t-1/withdraw/");
  });
});

describe("Held historical rows", () => {
  it("is read-only and explains that the rows are protected", async () => {
    mockApi([], (call) =>
      call.path === "/api/v1/crm/review/historical/"
        ? {
            status: 200,
            body: {
              ...page([
                {
                  id: 1,
                  file_name: "sales.xlsx",
                  sheet_name: "2024",
                  row_number: 17,
                  row_kind: "sale",
                  resolution_reason: "phone_missing",
                  issues: [],
                  sale_date: "2024-03-01",
                  invoice_number: "INV-1",
                  customer_name: "Sample Person",
                  phone_original: null,
                  net_amount: "1500",
                  payment_status: null,
                },
              ]),
              reasons: [{ reason: "phone_missing", n: 1 }],
            },
          }
        : undefined,
    );
    renderPage(<HeldHistoricalPage />, "/crm/review/historical");
    expect(await screen.findByTestId("held-protected")).toHaveTextContent(
      "Nothing can be changed here.",
    );
    const table = await screen.findByTestId("held-rows");
    expect(within(table).getByText("Source file sheet")).toBeInTheDocument();
    expect(within(table).getByText("Row in file")).toBeInTheDocument();
    expect(within(table).queryByRole("button")).toBeNull();
  });
});

describe("Review tabs", () => {
  it("offers the cleanup tab only with the cleanup permission", async () => {
    mockApi(["business.uat_cleanup"], (call) =>
      call.path === "/api/v1/crm/review/identities/" ? { status: 200, body: page([]) } : undefined,
    );
    renderPage(<IdentityReviewPage />, "/crm/review/identities");
    expect(await screen.findByRole("link", { name: "Acceptance test cleanup" })).toHaveAttribute(
      "href",
      "/crm/review/cleanup",
    );
  });

  it("hides the cleanup tab without the permission", async () => {
    mockApi([], (call) =>
      call.path === "/api/v1/crm/review/identities/" ? { status: 200, body: page([]) } : undefined,
    );
    renderPage(<IdentityReviewPage />, "/crm/review/identities");
    await screen.findByRole("link", { name: "Duplicate check" });
    expect(screen.queryByRole("link", { name: "Acceptance test cleanup" })).toBeNull();
  });
});
