/**
 * Unified sales workspace (B043 / T031): the business journeys of the acceptance list, with the
 * server mocked. Each test checks what the screen sends (one outcome, one request key, the
 * existing document or conversion it asks for) and what it never sends (an order for a lead, a
 * payment for an order, a second record for a repeated click). All data is fictitious.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n from "../i18n";
import ar from "../i18n/locales/ar/common.json";
import en from "../i18n/locales/en/common.json";

const CUSTOMER_ID = "44444444-4444-4444-8444-444444444444";
const OWNER_ID = "55555555-5555-4555-8555-555555555555";
const OPP_ID = "66666666-6666-4666-8666-666666666666";
const RES_ID = "77777777-7777-4777-8777-777777777777";
const QUOTE_ID = "88888888-8888-4888-8888-888888888888";
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const WS = "/api/v1/crm/sales-workspace";

const FULL = [
  "business.view_customers",
  "business.manage_customers",
  "business.view_catalogue",
  "calls.handle_calls",
  "orders.manage_orders",
];
const CALLS_ONLY = ["business.view_customers", "business.view_catalogue", "calls.handle_calls"];

type Reply = { status: number; body: unknown };
type Call = { path: string; search: URLSearchParams; method: string; body: unknown };

function userWith(permissions: string[], language = "en") {
  return {
    id: "u-1",
    email: "agent@example.com",
    full_name: "Agent One",
    role: "agent",
    preferred_language: language,
    permissions,
    mfa_enabled: false,
    last_login: null,
  };
}

const person = { id: "u-1", full_name: "Agent One" };
const customerRef = { id: CUSTOMER_ID, display_name: "Mona Adel", status: "active" };
const base = {
  customer: customerRef,
  opportunity_id: null,
  sales_channel: "phone",
  responsible: person,
  created_by: person,
  currency: "EGP",
  notes: null,
  created_at: "2026-12-20T10:00:00Z",
  updated_at: "2026-12-20T10:00:00Z",
};
const interest = {
  position: 1,
  product_key: "kent_fine_touch:p-1",
  variant_key: "",
  is_custom: false,
  title: "Walnut tray",
  title_en: "Walnut tray",
  sku: "WT-1",
  description: "",
  catalogue_unit_price: "1200.00",
  quantity: 2,
};

function context(extra: Record<string, unknown> = {}, id = CUSTOMER_ID) {
  return {
    customer: {
      id,
      display_name: id === OWNER_ID ? "Mona A." : "Mona Adel",
      customer_type: "individual",
      lifecycle_stage: "customer",
      status: "active",
      requested_id: id,
      phones: ["+201000000001"],
      emails: [],
    },
    acquisition_channel: "phone",
    opportunities: [],
    documents: { quotations: [], reservations: [], orders: [], cases: [] },
    interactions: [],
    outcomes: [],
    allowed_outcomes: ["lead", "follow_up", "quotation", "reservation", "order", "no_sale"],
    ...extra,
  };
}

const ownOpportunity = {
  id: OPP_ID,
  kind: "product_interest",
  stage: "new",
  source_channel: "inbound_call",
  interest_summary: "2 × Walnut tray",
  owner: person,
  follow_up_due_at: null,
  created_at: "2026-12-20T10:00:00Z",
  can_continue: true,
  products: [interest],
};

function outcomeRow(body: Record<string, unknown>, extra: Record<string, unknown> = {}) {
  return {
    id: "row-1",
    outcome: body.outcome,
    customer_id: body.customer_id,
    sales_channel: body.sales_channel,
    direction: body.direction,
    notes: body.notes ?? "",
    opportunity_id: body.opportunity_id ?? null,
    quotation: null,
    reservation: null,
    order: null,
    converted: false,
    follow_up_due_at: body.follow_up_due_at ?? null,
    lost_reason: body.lost_reason ?? "",
    created_at: "2026-12-28T10:00:00Z",
    created_by: person,
    lines: [],
    ...extra,
  };
}

function mockApi(permissions: string[], extra: (call: Call) => Reply | undefined, language = "en") {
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
          ? { status: 200, body: { state: "authenticated", user: userWith(permissions, language) } }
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

const posts = (calls: Call[], path: string) =>
  calls.filter((c) => c.method === "POST" && c.path === path);
const saved = (calls: Call[]) => posts(calls, `${WS}/outcomes/`);

/** A server that answers the workspace endpoints; `ctx` is the customer context. */
function api(ctx: unknown = context(), more?: (call: Call) => Reply | undefined) {
  return (call: Call): Reply | undefined => {
    const custom = more?.(call);
    if (custom) return custom;
    if (call.path === `${WS}/customers/${CUSTOMER_ID}/`) return { status: 200, body: ctx };
    if (call.path === `${WS}/outcomes/` && call.method === "POST") {
      const body = call.body as Record<string, unknown>;
      return { status: 201, body: outcomeRow(body) };
    }
    return undefined;
  };
}

beforeEach(async () => {
  window.localStorage.clear();
  window.sessionStorage.clear();
  await i18n.changeLanguage("en");
});

describe("navigation and permissions", () => {
  it("is offered to employees who capture leads or sales, and only them", async () => {
    mockApi(CALLS_ONLY, api());
    renderApp("/crm/customers");
    expect(await screen.findByRole("link", { name: "Sales workspace" })).toHaveAttribute(
      "href",
      "/crm/workspace",
    );
  });

  it("is not offered without customer access", async () => {
    mockApi(["calls.handle_calls"], () => undefined);
    renderApp("/agent/calls");
    await screen.findByTestId("app-navigation");
    expect(screen.queryByRole("link", { name: "Sales workspace" })).toBeNull();
  });

  it("shows only the outcomes the server allows for the role (journey 12)", async () => {
    mockApi(
      CALLS_ONLY,
      api(context({ allowed_outcomes: ["lead", "follow_up", "no_sale"], documents: null })),
    );
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    expect(await screen.findByTestId("ws-outcome-lead")).toBeInTheDocument();
    expect(screen.queryByTestId("ws-outcome-order")).toBeNull();
    expect(screen.queryByTestId("ws-outcome-quotation")).toBeNull();
    // Without document access no quotations, reservations or orders are listed.
    expect(screen.queryByText("Open quotations and reservations")).toBeNull();
  });
});

describe("customer identification", () => {
  it("a new interested caller is registered and saved as interest, never as an order (journey 1)", async () => {
    const user = userEvent.setup();
    const calls = mockApi(
      FULL,
      api(context({ acquisition_channel: "" }), (call) => {
        if (call.path === `${WS}/identify/`)
          return { status: 200, body: { phone: "+201000000009", valid: true, customer: null } };
        if (call.path === "/api/v1/crm/customers/" && call.method === "POST")
          return { status: 201, body: { customer_id: CUSTOMER_ID, created: true } };
        return undefined;
      }),
    );
    renderApp("/crm/workspace");
    await user.click(await screen.findByTestId("ws-register-open"));
    const form = screen.getByTestId("ws-register");
    await user.type(within(form).getByLabelText("Full name"), "Mona Adel");
    await user.type(within(form).getByTestId("ws-register-phone"), "01000000009");
    await user.click(screen.getByTestId("ws-register-save"));
    expect(await screen.findByTestId("ws-customer-name")).toHaveTextContent("Mona Adel");
    expect(posts(calls, "/api/v1/crm/customers/")).toHaveLength(1);

    await user.selectOptions(screen.getByTestId("ws-acquisition"), "phone");
    await user.type(screen.getByLabelText(/Requirements/), "Looking for a dining set");
    await user.click(screen.getByTestId("ws-outcome-lead"));
    await user.click(screen.getByTestId("ws-save"));
    expect(await screen.findByTestId("ws-result-message")).toHaveTextContent(
      "The customer's interest was saved.",
    );
    const [sent] = saved(calls);
    expect(sent?.body).toMatchObject({
      outcome: "lead",
      customer_id: CUSTOMER_ID,
      acquisition_channel: "phone",
      notes: "Looking for a dining set",
      lines: [],
    });
    expect((sent?.body as { request_key: string }).request_key).toMatch(UUID);
    expect(posts(calls, "/api/v1/crm/orders/")).toHaveLength(0);
  });

  it("a known phone number continues the existing customer instead of creating a duplicate (journey 11)", async () => {
    const user = userEvent.setup();
    const calls = mockApi(
      FULL,
      api(context(), (call) => {
        if (call.path === `${WS}/identify/`)
          return {
            status: 200,
            body: {
              phone: "+201000000001",
              valid: true,
              customer: {
                id: OWNER_ID,
                display_name: "Mona A.",
                customer_type: "individual",
                lifecycle_stage: "customer",
                status: "active",
              },
            },
          };
        if (call.path === `${WS}/customers/${OWNER_ID}/`)
          return { status: 200, body: context({}, OWNER_ID) };
        return undefined;
      }),
    );
    renderApp("/crm/workspace");
    await user.click(await screen.findByTestId("ws-register-open"));
    const form = screen.getByTestId("ws-register");
    await user.type(within(form).getByLabelText("Full name"), "Mouna Adil");
    await user.type(within(form).getByTestId("ws-register-phone"), "01000000001");
    await user.click(screen.getByTestId("ws-register-save"));
    expect(await screen.findByTestId("ws-phone-owner")).toHaveTextContent("Mona A.");
    await user.click(screen.getByTestId("ws-use-owner"));
    expect(await screen.findByTestId("ws-customer-name")).toHaveTextContent("Mona A.");
    expect(posts(calls, "/api/v1/crm/customers/")).toHaveLength(0);
  });
});

describe("returning customers", () => {
  it("continues the open enquiry, reuses its products and schedules a follow-up (journeys 2 and 3)", async () => {
    const user = userEvent.setup();
    const calls = mockApi(FULL, api(context({ opportunities: [ownOpportunity] })));
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    expect(await screen.findByTestId("ws-continuing")).toBeInTheDocument();
    await user.click(screen.getByTestId("ws-load-products"));
    expect(screen.getAllByTestId("line-row")).toHaveLength(1);

    await user.click(screen.getByTestId("ws-outcome-follow_up"));
    await user.click(screen.getByTestId("ws-save"));
    expect(screen.getByText("Choose when to follow up.")).toBeInTheDocument();
    fireEvent.change(screen.getByTestId("ws-follow-up-at"), {
      target: { value: "2099-01-05T10:30" },
    });
    await user.click(screen.getByTestId("ws-save"));
    expect(screen.getByText("Write the reason for the follow-up.")).toBeInTheDocument();
    await user.type(screen.getByLabelText(/Reason for the follow-up/), "Call after salary day");
    await user.click(screen.getByTestId("ws-save"));
    await screen.findByTestId("ws-result");
    const body = saved(calls)[0]?.body as Record<string, unknown>;
    expect(body).toMatchObject({
      outcome: "follow_up",
      opportunity_id: OPP_ID,
      notes: "Call after salary day",
      lines: [{ product_key: "kent_fine_touch:p-1", quantity: 2 }],
    });
    expect(String(body.follow_up_due_at)).toMatch(/^2099-01-05T/);
  });

  it("can start a new enquiry instead of continuing the open one", async () => {
    const user = userEvent.setup();
    const calls = mockApi(FULL, api(context({ opportunities: [ownOpportunity] })));
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await user.click(await screen.findByTestId("ws-start-new"));
    await user.click(screen.getByTestId("ws-outcome-lead"));
    await user.click(screen.getByTestId("ws-save"));
    await screen.findByTestId("ws-result");
    expect(saved(calls)[0]?.body).toMatchObject({ outcome: "lead", opportunity_id: null });
  });
});

describe("documents from the same conversation", () => {
  it("a quotation needs products and is created with the products entered (journey 4)", async () => {
    const user = userEvent.setup();
    const calls = mockApi(
      FULL,
      api(context({ opportunities: [ownOpportunity] }), (call) => {
        if (call.path === `${WS}/outcomes/` && call.method === "POST") {
          const body = call.body as Record<string, unknown>;
          return {
            status: 201,
            body: outcomeRow(body, { quotation: { id: QUOTE_ID, number: "QT-2026-000010" } }),
          };
        }
        return undefined;
      }),
    );
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await user.click(await screen.findByTestId("ws-outcome-quotation"));
    await user.click(screen.getByTestId("ws-save"));
    expect(screen.getByText("Add at least one product.")).toBeInTheDocument();
    await user.click(screen.getByTestId("ws-load-products"));
    await user.click(screen.getByTestId("ws-save"));
    expect(await screen.findByTestId("ws-result-message")).toHaveTextContent(
      "Quotation QT-2026-000010 was created.",
    );
    expect(screen.getByTestId("ws-result-open")).toHaveAttribute(
      "href",
      `/crm/quotations/${QUOTE_ID}`,
    );
    expect(saved(calls)[0]?.body).toMatchObject({
      outcome: "quotation",
      opportunity_id: OPP_ID,
      lines: [{ product_key: "kent_fine_touch:p-1", quantity: 2 }],
    });
  });

  it("a reservation keeps the hold rules and never promises stock (journey 5)", async () => {
    const user = userEvent.setup();
    const calls = mockApi(FULL, api(context({ opportunities: [ownOpportunity] })));
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await user.click(await screen.findByTestId("ws-load-products"));
    await user.click(screen.getByTestId("ws-outcome-reservation"));
    expect(screen.getByText(/Website stock is not held or deducted/)).toBeInTheDocument();
    await user.selectOptions(screen.getByTestId("ws-reservation-status"), "confirmed");
    await user.click(screen.getByTestId("ws-save"));
    expect(
      screen.getByText("Enter the date until which the products are held."),
    ).toBeInTheDocument();
    fireEvent.change(screen.getByTestId("ws-reserved-until"), {
      target: { value: "2099-01-03T18:00" },
    });
    await user.click(screen.getByTestId("ws-save"));
    await screen.findByTestId("ws-result");
    const body = saved(calls)[0]?.body as Record<string, unknown>;
    expect(body).toMatchObject({ outcome: "reservation", reservation_status: "confirmed" });
    expect(body.discount_amount).toBeNull();
    expect(body.delivery_charge).toBeNull();
  });

  it("a direct purchase is confirmed first and never records a payment (journey 6)", async () => {
    const user = userEvent.setup();
    const calls = mockApi(
      FULL,
      api(context({ opportunities: [ownOpportunity] }), (call) => {
        if (call.path === `${WS}/outcomes/` && call.method === "POST") {
          const body = call.body as Record<string, unknown>;
          return {
            status: 201,
            body: outcomeRow(body, { order: { id: "o-1", number: "SO-2026-000020" } }),
          };
        }
        return undefined;
      }),
    );
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await user.click(await screen.findByTestId("ws-load-products"));
    await user.click(screen.getByTestId("ws-outcome-order"));
    await user.type(screen.getByLabelText("Delivery address"), "Nasr City, Cairo");
    expect(screen.getByTestId("totals-total")).toHaveTextContent("2,400");
    await user.click(screen.getByTestId("ws-save"));
    const dialog = await screen.findByTestId("confirm-dialog");
    expect(dialog).toHaveTextContent("does not record or confirm any payment");
    await user.click(within(dialog).getByTestId("confirm-accept"));
    expect(await screen.findByTestId("ws-result-message")).toHaveTextContent(
      "Order SO-2026-000020 was created.",
    );
    expect(saved(calls)[0]?.body).toMatchObject({
      outcome: "order",
      delivery_address: "Nasr City, Cairo",
      convert: null,
    });
    expect(calls.some((c) => c.method === "POST" && c.path.includes("/payments/"))).toBe(false);
  });

  it("a confirmed reservation becomes the order without entering anything again (journey 7)", async () => {
    const user = userEvent.setup();
    const reservation = {
      ...base,
      id: RES_ID,
      number: "RS-2026-000005",
      status: "confirmed",
      version: 2,
      reserved_until: "2027-01-02T10:00:00Z",
      closed_at: null,
      quotation_id: null,
    };
    const calls = mockApi(
      FULL,
      api(
        context({
          documents: { quotations: [], reservations: [reservation], orders: [], cases: [] },
        }),
      ),
    );
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await user.click(await screen.findByTestId("ws-convert"));
    expect(screen.getByTestId("ws-outcome-order")).toBeChecked();
    expect(screen.getByTestId("ws-converting")).toHaveTextContent("RS-2026-000005");
    expect(screen.queryByTestId("lines-editor")).toBeNull();
    await user.click(screen.getByTestId("ws-save"));
    await user.click(
      within(await screen.findByTestId("confirm-dialog")).getByTestId("confirm-accept"),
    );
    await screen.findByTestId("ws-result");
    expect(saved(calls)[0]?.body).toMatchObject({
      outcome: "order",
      lines: [],
      convert: { kind: "reservation", id: RES_ID, expected_version: 2, record_acceptance: false },
    });
  });

  it("a sent quotation records the acceptance and converts once (journey 8)", async () => {
    const user = userEvent.setup();
    const quotation = {
      ...base,
      id: QUOTE_ID,
      number: "QT-2026-000011",
      status: "sent",
      version: 3,
      subtotal: "2400.00",
      discount_total: "0.00",
      delivery_charge: "0.00",
      total: "2400.00",
      revision: 1,
      valid_until: "2027-01-10",
      sent_at: "2026-12-21T10:00:00Z",
      decided_at: null,
    };
    const calls = mockApi(
      FULL,
      api(
        context({
          documents: { quotations: [quotation], reservations: [], orders: [], cases: [] },
        }),
      ),
    );
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await user.click(await screen.findByTestId("ws-convert"));
    expect(screen.getByText(/acceptance of this quotation is recorded/)).toBeInTheDocument();
    await user.click(screen.getByTestId("ws-save"));
    await user.click(
      within(await screen.findByTestId("confirm-dialog")).getByTestId("confirm-accept"),
    );
    await screen.findByTestId("ws-result");
    expect(saved(calls)[0]?.body).toMatchObject({
      convert: { kind: "quotation", id: QUOTE_ID, expected_version: 3, record_acceptance: true },
    });
  });
});

describe("changing the outcome and ending without a sale", () => {
  it("keeps products and notes when the customer changes their mind (journey 9)", async () => {
    const user = userEvent.setup();
    const calls = mockApi(FULL, api(context({ opportunities: [ownOpportunity] })));
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await user.click(await screen.findByTestId("ws-load-products"));
    await user.type(screen.getByLabelText(/Requirements/), "Prefers dark wood");
    await user.click(screen.getByTestId("ws-outcome-order"));
    await user.click(screen.getByTestId("ws-outcome-quotation"));
    await user.click(screen.getByTestId("ws-outcome-lead"));
    expect(screen.getAllByTestId("line-row")).toHaveLength(1);
    expect(screen.getByLabelText(/Requirements/)).toHaveValue("Prefers dark wood");
    await user.click(screen.getByTestId("ws-save"));
    await screen.findByTestId("ws-result");
    expect(saved(calls)).toHaveLength(1);
    expect(saved(calls)[0]?.body).toMatchObject({
      outcome: "lead",
      notes: "Prefers dark wood",
      lines: [{ product_key: "kent_fine_touch:p-1" }],
    });
  });

  it("ending without a purchase needs a reason, and details for 'other' (journey 10)", async () => {
    const user = userEvent.setup();
    const calls = mockApi(FULL, api(context({ opportunities: [ownOpportunity] })));
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await user.click(await screen.findByTestId("ws-outcome-no_sale"));
    await user.click(screen.getByTestId("ws-save"));
    expect(screen.getByText("Choose the reason.")).toBeInTheDocument();
    await user.selectOptions(screen.getByTestId("ws-lost-reason"), "other");
    await user.click(screen.getByTestId("ws-save"));
    expect(screen.getByText("Describe the reason.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Details"), "Moving abroad");
    await user.click(screen.getByTestId("ws-save"));
    await screen.findByTestId("ws-result");
    expect(saved(calls)[0]?.body).toMatchObject({
      outcome: "no_sale",
      lost_reason: "other",
      lost_note: "Moving abroad",
      opportunity_id: OPP_ID,
    });
    expect(posts(calls, "/api/v1/crm/orders/")).toHaveLength(0);
  });
});

describe("conversations opened from the inbox", () => {
  const CONVERSATION_ID = "c0000000-0000-4000-8000-000000000001";

  it("links the saved outcome to the inbox conversation and keeps its channel", async () => {
    const user = userEvent.setup();
    const calls = mockApi(FULL, api(context({ opportunities: [ownOpportunity] })));
    renderApp(
      `/crm/workspace?customer=${CUSTOMER_ID}&channel=whatsapp&conversation=${CONVERSATION_ID}`,
    );
    await user.type(await screen.findByLabelText(/Requirements/), "Asked about a sofa");
    await user.click(screen.getByTestId("ws-outcome-lead"));
    await user.click(screen.getByTestId("ws-save"));
    await screen.findByTestId("ws-result");
    expect(saved(calls)[0]?.body).toMatchObject({
      outcome: "lead",
      sales_channel: "whatsapp",
      conversation_id: CONVERSATION_ID,
    });
  });

  it("sends no conversation when the workspace was not opened from one", async () => {
    const user = userEvent.setup();
    const calls = mockApi(FULL, api(context({ opportunities: [ownOpportunity] })));
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await user.type(await screen.findByLabelText(/Requirements/), "Asked about a sofa");
    await user.click(screen.getByTestId("ws-outcome-lead"));
    await user.click(screen.getByTestId("ws-save"));
    await screen.findByTestId("ws-result");
    expect(saved(calls)[0]?.body).not.toHaveProperty("conversation_id");
  });
});

describe("duplicate submissions and unsaved work", () => {
  it("a retry after a failure sends the same request key (journey 11)", async () => {
    const user = userEvent.setup();
    let attempts = 0;
    const calls = mockApi(
      FULL,
      api(context(), (call) => {
        if (call.path === `${WS}/outcomes/` && call.method === "POST") {
          attempts += 1;
          if (attempts === 1)
            return { status: 503, body: { error: { code: "unavailable", message: "" } } };
        }
        return undefined;
      }),
    );
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await user.click(await screen.findByTestId("ws-outcome-lead"));
    await user.click(screen.getByTestId("ws-save"));
    await waitFor(() => expect(saved(calls)).toHaveLength(1));
    await user.click(await screen.findByTestId("ws-save"));
    await screen.findByTestId("ws-result");
    const keys = saved(calls).map((c) => (c.body as { request_key: string }).request_key);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
  });

  it("asks before leaving with unsaved work", async () => {
    const user = userEvent.setup();
    mockApi(FULL, api(context()));
    const router = renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await screen.findByTestId("ws-customer-name");
    await user.click(screen.getByRole("link", { name: "Customers" }));
    const dialog = await screen.findByTestId("confirm-dialog");
    expect(dialog).toHaveTextContent("Leave the sales workspace?");
    await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(router.state.location.pathname).toBe("/crm/workspace");
  });

  it("history shows the open enquiry, recent orders and conversations (journey 13)", async () => {
    mockApi(
      FULL,
      api(
        context({
          opportunities: [ownOpportunity],
          documents: {
            quotations: [],
            reservations: [],
            orders: [
              {
                ...base,
                id: "o-9",
                number: "SO-2026-000009",
                status: "delivered",
                version: 4,
                subtotal: "900.00",
                discount_total: "0.00",
                delivery_charge: "0.00",
                total: "900.00",
                sale_key: "engagement_center:o-9",
                paid: "900.00",
                verified: "0.00",
                balance_due: "0.00",
                scheduled_delivery_date: null,
                delivered_at: "2026-12-22T10:00:00Z",
              },
            ],
            cases: [],
          },
          interactions: [
            {
              id: "i-1",
              channel: "whatsapp",
              direction: "inbound",
              occurred_at: "2026-12-21T09:00:00Z",
              summary: "Asked about delivery times",
            },
          ],
        }),
      ),
    );
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    const history = await screen.findByTestId("ws-history");
    expect(within(history).getByText("2 × Walnut tray")).toBeInTheDocument();
    expect(within(history).getByTestId("ws-orders")).toHaveTextContent("SO-2026-000009");
    expect(within(history).getByTestId("ws-conversations")).toHaveTextContent(
      "Asked about delivery times",
    );
  });
});

describe("languages (journey 14)", () => {
  it("every workspace text exists in Arabic and English", () => {
    const keys = (node: unknown, prefix = ""): string[] =>
      typeof node === "object" && node !== null
        ? Object.entries(node).flatMap(([k, v]) => keys(v, prefix ? `${prefix}.${k}` : k))
        : [prefix];
    expect(keys(ar.salesWorkspace).sort()).toEqual(keys(en.salesWorkspace).sort());
    expect(ar.audit.actions.orders.sales_interaction_recorded).toBeTruthy();
    expect(ar.errors.workspace_not_ready).toBeTruthy();
  });

  it("renders right to left in Arabic", async () => {
    await i18n.changeLanguage("ar");
    mockApi(FULL, api(context()), "ar");
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    expect(await screen.findByRole("heading", { name: "مساحة عمل المبيعات" })).toBeInTheDocument();
    expect(screen.getByTestId("ws-outcome-order").closest("label")).toHaveTextContent("إنشاء طلب");
    expect(document.documentElement.dir).toBe("rtl");
  });
});

const IMAGE = "https://media.example.com/walnut-tray.jpg";
const DRAFT_KEY = "ftec.salesWorkspace.draft.u-1";
const STORED_KEY = "11111111-1111-4111-8111-111111111111";

function seedDraft(userId: string, savedAt: number, draft: Record<string, unknown>) {
  window.sessionStorage.setItem(
    `ftec.salesWorkspace.draft.${userId}`,
    JSON.stringify({ v: 1, userId, savedAt, requestKey: STORED_KEY, draft }),
  );
}

const productsPage = {
  results: [
    {
      product_key: "kent_fine_touch:p-1",
      channel_code: "kent_fine_touch",
      name_ar: "صينية",
      name_en: "Walnut tray",
      is_set: false,
      piece_count: null,
      status: "active",
      price_currency: "EGP",
      price_min: "1200.00",
      price_max: "1200.00",
      price_on_request: false,
      availability_state: "in_stock",
      available_qty: 4,
      variants: 0,
      master_product_id: null,
      image_url: IMAGE,
    },
  ],
  count: 1,
  page: 1,
  page_size: 8,
  facets: [],
};

function vocabulary(supervise: boolean) {
  return {
    sales_channels: ["phone", "whatsapp", "showroom", "other"],
    acquisition_channels: ["phone", "website", "referral"],
    payment_methods: ["cash"],
    quotation_statuses: ["draft", "sent", "accepted", "rejected", "converted", "cancelled"],
    reservation_statuses: ["inquiry", "requested", "confirmed", "expired", "converted"],
    order_statuses: ["confirmed", "preparing", "delivered", "completed", "cancelled"],
    refund_statuses: ["requested", "initiated", "completed", "cancelled"],
    case_categories: ["complaint", "other"],
    case_priorities: ["low", "normal", "high", "urgent"],
    case_statuses: ["open", "resolved", "closed"],
    opportunity_stages: ["new", "contacted", "qualified", "proposal", "negotiation"],
    lost_reasons: ["price", "other"],
    currency: "EGP",
    permissions: {
      view_all: false,
      manage_orders: true,
      override_price: false,
      apply_discount: false,
      cancel_orders: false,
      record_payments: false,
      verify_payments: false,
      manage_refunds: false,
      manage_cases: false,
      supervise_work: supervise,
    },
  };
}

describe("product images", () => {
  it("shows catalogue thumbnails in the search results and the chosen products", async () => {
    const user = userEvent.setup();
    mockApi(
      FULL,
      api(context(), (call) =>
        call.path === "/api/v1/crm/products/" ? { status: 200, body: productsPage } : undefined,
      ),
    );
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await user.type(await screen.findByTestId("product-search"), "Walnut");
    const option = await screen.findByTestId("product-option");
    expect(within(option).getByRole("img", { name: "Walnut tray" })).toHaveAttribute("src", IMAGE);
    await user.click(option);
    const row = screen.getByTestId("line-row");
    expect(within(row).getByRole("img", { name: "Walnut tray" })).toHaveAttribute("src", IMAGE);
  });

  it("shows the thumbnail of products reused from an earlier conversation", async () => {
    const user = userEvent.setup();
    const withImage = { ...ownOpportunity, products: [{ ...interest, image_url: IMAGE }] };
    mockApi(FULL, api(context({ opportunities: [withImage] })));
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await user.click(await screen.findByTestId("ws-load-products"));
    expect(
      within(screen.getByTestId("line-image")).getByRole("img", { name: "Walnut tray" }),
    ).toHaveAttribute("src", IMAGE);
  });
});

describe("unfinished conversations", () => {
  it("recovers the conversation after a refresh and saves it with the same request key", async () => {
    const user = userEvent.setup();
    const calls = mockApi(FULL, api(context({ opportunities: [ownOpportunity] })));
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await user.click(await screen.findByTestId("ws-load-products"));
    await user.type(screen.getByLabelText(/Requirements/), "Prefers dark wood");
    await user.click(screen.getByTestId("ws-outcome-lead"));
    const stored = JSON.parse(window.sessionStorage.getItem(DRAFT_KEY) ?? "{}") as {
      requestKey: string;
      draft: { customer: { name: string } };
    };
    expect(stored.requestKey).toMatch(UUID);
    expect(stored.draft.customer.name).toBe("Mona Adel");
    expect(window.localStorage.getItem(DRAFT_KEY)).toBeNull();

    cleanup(); // the page is reloaded
    renderApp("/crm/workspace");
    const card = await screen.findByTestId("ws-draft");
    expect(within(card).getByTestId("ws-draft-customer")).toHaveTextContent("Mona Adel");
    await user.click(screen.getByTestId("ws-draft-recover"));
    expect(await screen.findByLabelText(/Requirements/)).toHaveValue("Prefers dark wood");
    expect(screen.getByTestId("ws-outcome-lead")).toBeChecked();
    expect(screen.getAllByTestId("line-row")).toHaveLength(1);
    await user.click(screen.getByTestId("ws-save"));
    await screen.findByTestId("ws-result");
    expect(saved(calls)).toHaveLength(1);
    expect(saved(calls)[0]?.body).toMatchObject({
      request_key: stored.requestKey,
      outcome: "lead",
      notes: "Prefers dark wood",
    });
    // A saved conversation is not offered again.
    expect(window.sessionStorage.getItem(DRAFT_KEY)).toBeNull();
  });

  it("discarding asks first and removes the draft", async () => {
    const user = userEvent.setup();
    seedDraft("u-1", Date.now() - 60_000, {
      customer: { id: CUSTOMER_ID, name: "Mona Adel" },
      notes: "Call back about the sofa",
      outcome: "lead",
    });
    mockApi(FULL, api(context()));
    renderApp("/crm/workspace");
    await user.click(await screen.findByTestId("ws-draft-discard"));
    await user.click(
      within(await screen.findByTestId("confirm-dialog")).getByTestId("confirm-accept"),
    );
    expect(await screen.findByTestId("ws-register-open")).toBeInTheDocument();
    expect(screen.queryByTestId("ws-draft")).toBeNull();
    expect(window.sessionStorage.getItem(DRAFT_KEY)).toBeNull();
  });

  it("never offers another employee's draft or a stale one", async () => {
    seedDraft("u-2", Date.now() - 60_000, {
      customer: { id: CUSTOMER_ID, name: "Mona Adel" },
      notes: "Notes of another employee",
    });
    mockApi(FULL, api(context()));
    renderApp("/crm/workspace");
    expect(await screen.findByTestId("ws-register-open")).toBeInTheDocument();
    expect(screen.queryByTestId("ws-draft")).toBeNull();
    expect(window.sessionStorage.getItem("ftec.salesWorkspace.draft.u-2")).toBeNull();

    cleanup();
    seedDraft("u-1", Date.now() - 13 * 60 * 60 * 1000, { notes: "Yesterday" });
    renderApp("/crm/workspace");
    expect(await screen.findByTestId("ws-register-open")).toBeInTheDocument();
    expect(screen.queryByTestId("ws-draft")).toBeNull();
    expect(window.sessionStorage.getItem(DRAFT_KEY)).toBeNull();
  });
});

describe("responsible employee", () => {
  it("is the signed-in employee by default and is not sent", async () => {
    const user = userEvent.setup();
    const calls = mockApi(
      FULL,
      api(context({ opportunities: [ownOpportunity] }), (call) =>
        call.path === "/api/v1/crm/sales-desk/vocabulary/"
          ? { status: 200, body: vocabulary(false) }
          : undefined,
      ),
    );
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await user.click(await screen.findByTestId("ws-load-products"));
    await user.click(screen.getByTestId("ws-outcome-quotation"));
    expect(screen.getByTestId("ws-responsible-view")).toHaveTextContent("Agent One");
    expect(screen.queryByTestId("ws-responsible")).toBeNull();
    await user.click(screen.getByTestId("ws-save"));
    await screen.findByTestId("ws-result");
    expect(saved(calls)[0]?.body).toMatchObject({ outcome: "quotation", responsible_id: null });
  });

  it("supervisors may name another employee for a new document, as on the document form", async () => {
    const user = userEvent.setup();
    const calls = mockApi(
      FULL,
      api(context({ opportunities: [ownOpportunity] }), (call) => {
        if (call.path === "/api/v1/crm/sales-desk/vocabulary/")
          return { status: 200, body: vocabulary(true) };
        if (call.path === "/api/v1/crm/sales-desk/staff/")
          return {
            status: 200,
            body: { sales: [person, { id: OWNER_ID, full_name: "Agent Two" }], cases: [] },
          };
        return undefined;
      }),
    );
    renderApp(`/crm/workspace?customer=${CUSTOMER_ID}`);
    await user.click(await screen.findByTestId("ws-load-products"));
    await user.click(screen.getByTestId("ws-outcome-lead"));
    expect(screen.queryByTestId("ws-responsible")).toBeNull();
    await user.click(screen.getByTestId("ws-outcome-quotation"));
    const select = await screen.findByTestId("ws-responsible");
    expect(select).toHaveValue("");
    await waitFor(() => expect(within(select).getByText("Agent Two")).toBeInTheDocument());
    await user.selectOptions(select, OWNER_ID);
    await user.click(screen.getByTestId("ws-save"));
    await screen.findByTestId("ws-result");
    expect(saved(calls)[0]?.body).toMatchObject({
      outcome: "quotation",
      responsible_id: OWNER_ID,
    });
  });
});
