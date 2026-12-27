/**
 * Approved business actions (B040 §15c, owner decisions D-A, D-C and D-D; API_CONTRACTS §6.3a and
 * §6.5a): staff verification of cash-on-delivery collections with its review step and controlled
 * correction, the refund that waits for a verified collection, assignment of website quotation
 * requests, and the assigned employee opening their request from the follow-up list. Eligibility
 * and amounts come from the backend; the screen never computes them. All data is fictitious.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n from "../i18n";
import { FollowUpsPanel } from "./agent/WorkQueues";

const SUPER_ADMIN = [
  "business.view_sales",
  "business.view_quotes",
  "business.view_customers",
  "business.confirm_payments",
  "calls.view_operations",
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

type Reply = { status: number; body: unknown };
type Call = { url: URL; method: string; body: unknown };

function mockApi(user: unknown, extra: (call: Call) => Reply | undefined) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(typeof input === "string" ? input : input.toString(), "http://test");
      const call = {
        url,
        method: (init?.method ?? "GET").toUpperCase(),
        body: typeof init?.body === "string" ? JSON.parse(init.body) : null,
      };
      calls.push(call);
      const path = decodeURIComponent(url.pathname);
      const reply: Reply = path.startsWith("/api/v1/auth/session/")
        ? { status: 200, body: { state: "authenticated", user } }
        : path === "/api/v1/crm/channels/"
          ? { status: 200, body: { channels: [] } }
          : (extra({ ...call, url: new URL(path, "http://test") }) ?? {
              status: 404,
              body: { error: { code: "not_found", message: "" } },
            });
      return Promise.resolve(new Response(JSON.stringify(reply.body), { status: reply.status }));
    }),
  );
  return calls;
}

function client() {
  const queryClient = createQueryClient();
  queryClient.setQueryDefaults([], { retry: false });
  return queryClient;
}

function renderApp(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <Providers client={client()}>
      <RouterProvider router={router} />
    </Providers>,
  );
}

const posts = (calls: Call[]) => calls.filter((c) => c.method === "POST");

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});

// --- D-A / D-D: the order's payment section ----------------------------------------------------
const SALE_KEY = "kent_fine_touch:1009";
const SALE_PATH = `/api/v1/crm/sales/${SALE_KEY}/`;
const VERIFY_PATH = `${SALE_PATH}collection-verifications/`;

function sale(extra: Record<string, unknown> = {}) {
  return {
    sale_key: SALE_KEY,
    channel_code: "kent_fine_touch",
    source_system: "kent_fine_touch",
    source_reference: "1009",
    customer_id: null,
    customer_name: null,
    sale_at: "2026-12-10T10:00:00Z",
    sale_date: "2026-12-10",
    currency: "EGP",
    net_amount: 16500,
    order_status: "returned",
    source_order_status: "RETURNED",
    payment_status: "paid",
    source_payment_status: "SUCCEEDED",
    is_confirmed_sale: false,
    confirmation_decided: true,
    financial_class: "returned",
    collected_amount: 16500,
    receivable_amount: 0,
    payment_method: "cod",
    is_test: false,
    shipping_amount: 0,
    gross_amount: 16500,
    discount_amount: 0,
    cancellation_fee: null,
    fulfilment_stage: null,
    linked_sale_key: null,
    removed_at_source: null,
    ...extra,
  };
}

const person = (id: string, full_name: string) => ({ id, full_name });

function record(extra: Record<string, unknown> = {}) {
  return {
    id: "0190c0de-0000-7000-8000-0000000000a1",
    amount: 16500,
    currency: "EGP",
    collected_at: "2026-12-12T12:00:00Z",
    collected_by: null,
    collector_name: "Courier",
    reference: "Receipt 4471",
    note: null,
    recorded_by: person("u-admin", "Owner Admin"),
    recorded_at: "2026-12-20T09:00:00Z",
    replaces_id: null,
    voided: false,
    voided_at: null,
    voided_by: null,
    void_reason: null,
    ...extra,
  };
}

function verificationState(extra: Record<string, unknown> = {}) {
  return {
    available: true,
    applies: true,
    eligible: true,
    reason: null,
    max_amount: 16500,
    expected_verified_amount: 0,
    records: [],
    can_verify: true,
    ...extra,
  };
}

function refundAction(reason: string | null) {
  return {
    eligible: reason === null,
    reason,
    max_amount: null,
    available: false,
    unavailable_reason: "website_integration_unavailable",
  };
}

function financial(extra: Record<string, unknown> = {}) {
  return {
    order_amount: 16500,
    currency: "EGP",
    financial_class: "returned",
    order_status: "returned",
    source_order_status: "RETURNED",
    payment_method: "cod",
    payment_status: "paid",
    source_payment_status: "SUCCEEDED",
    recorded_paid_amount: 16500,
    paid_without_verified_amount: false,
    verified_collected_amount: 0,
    gateway_verified_amount: 0,
    staff_verified_amount: 0,
    verification_status: "unverified",
    unverified_amount: 16500,
    verified_not_recorded_amount: 0,
    collection_basis: "recorded_unverified",
    outstanding_amount: 0,
    refunded_amount: 0,
    refund_status: "review_needed",
    manual_refundable_amount: 0,
    payments_to_verify: 1,
    is_suspected_test: false,
    integration_available: false,
    collection_methods: ["cash"],
    refund_methods: ["cash"],
    actions: {
      confirm_delivery_and_collection: refundAction("order_not_eligible"),
      confirm_collection: refundAction("order_not_eligible"),
      confirm_manual_refund: refundAction("collection_not_verified"),
    },
    collection_verification: verificationState(),
    ...extra,
  };
}

function detail(fin: Record<string, unknown>, saleExtra: Record<string, unknown> = {}) {
  return {
    sale: sale(saleExtra),
    lines: [],
    payments: [],
    events: [],
    contact: null,
    identity_review: null,
    financial: fin,
  };
}

describe("cash collection verification", () => {
  it("reviews, then records a cash-on-delivery collection without changing the website", async () => {
    const user = userEvent.setup();
    let fin = financial();
    const calls = mockApi(userWith(SUPER_ADMIN), ({ url, method }) => {
      if (url.pathname === "/api/v1/crm/collection-staff/")
        return { status: 200, body: { employees: [person("u-7", "Mona Collector")] } };
      if (url.pathname === VERIFY_PATH && method === "POST") {
        fin = financial({
          verified_collected_amount: 16500,
          staff_verified_amount: 16500,
          verification_status: "verified",
          unverified_amount: 0,
          collection_basis: "staff_verified",
          collection_verification: verificationState({
            eligible: false,
            reason: "fully_verified",
            max_amount: 0,
            expected_verified_amount: 16500,
            records: [record()],
          }),
        });
        return { status: 201, body: { verification: record(), created: true, financial: fin } };
      }
      if (url.pathname === SALE_PATH) return { status: 200, body: detail(fin) };
      return undefined;
    });
    renderApp(`/crm/sales/${SALE_KEY}`);
    const section = await screen.findByTestId("collection-verification");
    expect(screen.getByTestId("verification-status")).toHaveTextContent("Not verified");

    await user.click(within(section).getByRole("button", { name: "Confirm cash collection" }));
    const form = within(section).getByTestId("verification-form");
    expect(within(form).getByLabelText("Amount collected")).toHaveValue("16500.00");
    await user.type(within(form).getByLabelText("Collection agent's name"), "Courier");
    await user.type(within(form).getByLabelText("Confirmation reference"), "Receipt 4471");
    await user.click(within(form).getByRole("button", { name: "Review" }));
    // The review step names the amount and says the website's records stay unchanged.
    expect(within(form).getByTestId("verification-confirmation")).toHaveTextContent("16,500");
    expect(form).toHaveTextContent("will not change");
    expect(posts(calls)).toHaveLength(0);

    await user.click(within(form).getByRole("button", { name: "Confirm" }));
    expect(await screen.findByTestId("verification-saved")).toBeInTheDocument();
    const sent = posts(calls)[0]!;
    expect(decodeURIComponent(sent.url.pathname)).toBe(VERIFY_PATH);
    expect(sent.body).toMatchObject({
      amount: "16500.00",
      collected_by_id: null,
      collector_name: "Courier",
      reference: "Receipt 4471",
      expected_verified_amount: "0.00",
    });
    expect((sent.body as { request_key: string }).request_key).toMatch(/[0-9a-f-]{36}/);
    // The order refreshes with the verified figures and the permanent history.
    expect(await screen.findByTestId("verification-history")).toHaveTextContent("Receipt 4471");
    await waitFor(() =>
      expect(screen.getByTestId("verification-status")).toHaveTextContent("Verified"),
    );
  });

  it("returns to the fields when the server rejects a value after the review step", async () => {
    const user = userEvent.setup();
    mockApi(userWith(SUPER_ADMIN), ({ url, method }) => {
      if (url.pathname === "/api/v1/crm/collection-staff/")
        return { status: 200, body: { employees: [] } };
      if (url.pathname === VERIFY_PATH && method === "POST")
        return {
          status: 400,
          body: {
            error: {
              code: "invalid_collection_verification",
              message: "",
              fields: { amount: ["exceeds_unverified_amount"] },
            },
          },
        };
      if (url.pathname === SALE_PATH) return { status: 200, body: detail(financial()) };
      return undefined;
    });
    renderApp(`/crm/sales/${SALE_KEY}`);
    const section = await screen.findByTestId("collection-verification");
    await user.click(within(section).getByRole("button", { name: "Confirm cash collection" }));
    const form = within(section).getByTestId("verification-form");
    await user.type(within(form).getByLabelText("Collection agent's name"), "Courier");
    await user.type(within(form).getByLabelText("Confirmation reference"), "R-1");
    await user.click(within(form).getByRole("button", { name: "Review" }));
    await user.click(within(form).getByRole("button", { name: "Confirm" }));
    expect(
      await within(form).findByText("The amount exceeds what is not yet verified for this order."),
    ).toBeInTheDocument();
    // Back on the fields (not the confirmation), so the value can be corrected.
    expect(within(form).queryByTestId("verification-confirmation")).toBeNull();
    expect(within(form).getByRole("button", { name: "Review" })).toBeInTheDocument();
  });

  it("never offers staff verification for an online payment", async () => {
    mockApi(userWith(SUPER_ADMIN), ({ url }) =>
      url.pathname === SALE_PATH
        ? {
            status: 200,
            body: detail(
              financial({
                payment_method: "card",
                collection_verification: verificationState({
                  applies: true,
                  eligible: false,
                  reason: "online_payment_verified_automatically",
                  max_amount: null,
                }),
              }),
            ),
          }
        : undefined,
    );
    renderApp(`/crm/sales/${SALE_KEY}`);
    const section = await screen.findByTestId("collection-verification");
    expect(within(section).queryByRole("button", { name: "Confirm cash collection" })).toBeNull();
    expect(within(section).getByTestId("verification-unavailable")).toHaveTextContent(
      "verified only by payment gateway evidence",
    );
  });

  it("corrects a wrong confirmation with a required reason", async () => {
    const user = userEvent.setup();
    const calls = mockApi(userWith(SUPER_ADMIN), ({ url, method }) => {
      if (url.pathname === "/api/v1/crm/collection-staff/")
        return { status: 200, body: { employees: [] } };
      if (url.pathname.endsWith("/correct/") && method === "POST")
        return {
          status: 200,
          body: { voided: record({ voided: true, void_reason: "Wrong order" }), replacement: null },
        };
      if (url.pathname === SALE_PATH)
        return {
          status: 200,
          body: detail(
            financial({
              collection_verification: verificationState({
                eligible: false,
                reason: "fully_verified",
                max_amount: 0,
                expected_verified_amount: 16500,
                records: [record()],
              }),
            }),
          ),
        };
      return undefined;
    });
    renderApp(`/crm/sales/${SALE_KEY}`);
    const entry = await screen.findByTestId("verification-record");
    await user.click(within(entry).getByRole("button", { name: "Correct" }));
    const form = screen.getByTestId("verification-correction-form");
    await user.click(within(form).getByLabelText("Record the corrected collection now"));
    await user.click(within(form).getByRole("button", { name: "Review" }));
    // The reason is required before anything is sent.
    expect(posts(calls)).toHaveLength(0);
    await user.type(within(form).getByLabelText("Reason for the correction"), "Wrong order");
    await user.click(within(form).getByRole("button", { name: "Review" }));
    expect(within(form).getByTestId("verification-correction-confirmation")).toHaveTextContent(
      "without a replacement",
    );
    await user.click(within(form).getByRole("button", { name: "Confirm" }));
    expect(await screen.findByTestId("verification-corrected")).toBeInTheDocument();
    expect(posts(calls)[0]!.body).toEqual({ reason: "Wrong order", replacement: null });
  });

  it("explains that a cash refund waits for a verified collection, in English and Arabic", async () => {
    mockApi(userWith(SUPER_ADMIN), ({ url }) =>
      url.pathname === SALE_PATH ? { status: 200, body: detail(financial()) } : undefined,
    );
    renderApp(`/crm/sales/${SALE_KEY}`);
    const waits = await screen.findByTestId("refund-needs-verification");
    expect(waits).toHaveTextContent("only after the cash collection of this order is verified");
    expect(screen.queryByTestId("action-confirm_manual_refund")).toBeNull();
    await i18n.changeLanguage("ar");
    await waitFor(() =>
      expect(screen.getByTestId("refund-needs-verification")).toHaveTextContent(
        "بعد التحقق من التحصيل النقدي",
      ),
    );
  });
});

// --- D-C: quotation assignment -----------------------------------------------------------------
const QUOTE_KEY = "kent_wnl:quote:42";
const QUOTE_PATH = `/api/v1/crm/quotes/${QUOTE_KEY}/`;

function quote(extra: Record<string, unknown> = {}) {
  return {
    quote_key: QUOTE_KEY,
    channel_code: "kent_wnl",
    source_reference: "42",
    source_status: "NEW",
    request_kind: "product",
    customer_id: null,
    customer_name: "Sample Buyer",
    opportunity_id: null,
    product_key: null,
    product_name_ar: null,
    product_name_en: null,
    quantity: 2,
    confidential: false,
    requested_at: "2026-12-20T10:00:00Z",
    is_test: false,
    assignment: null,
    detail: null,
    identity_review: null,
    can_assign: true,
    ...extra,
  };
}

describe("quotation request assignment", () => {
  it("assigns an awaiting request to an employee who handles calls", async () => {
    const user = userEvent.setup();
    const calls = mockApi(userWith(SUPER_ADMIN), ({ url, method }) => {
      if (url.pathname === "/api/v1/operations/agents/")
        return { status: 200, body: { agents: [person("u-9", "Sara Agent")] } };
      if (url.pathname === `${QUOTE_PATH}assign/` && method === "POST")
        return {
          status: 200,
          body: {
            assignment: {
              opportunity_id: "0190c0de-0000-7000-8000-0000000000b1",
              owner: person("u-9", "Sara Agent"),
              status: "open",
              follow_up_due_at: "2027-01-05T08:30:00Z",
              follow_up_done_at: null,
            },
          },
        };
      if (url.pathname === QUOTE_PATH) return { status: 200, body: quote() };
      return undefined;
    });
    renderApp(`/crm/quotes/${QUOTE_KEY}`);
    const card = await screen.findByTestId("quote-assignment");
    await user.click(within(card).getByRole("button", { name: "Assign" }));
    const form = within(card).getByTestId("quote-assign-form");
    await within(form).findByRole("option", { name: "Sara Agent" });
    await user.selectOptions(within(form).getByLabelText("Employee"), "u-9");
    await user.click(within(form).getByRole("button", { name: "Assign request" }));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0]!.body).toMatchObject({ owner_id: "u-9", expected_owner_id: null });
  });

  it("offers no assignment to users without supervision access", async () => {
    mockApi(userWith(["business.view_quotes"]), ({ url }) =>
      url.pathname === QUOTE_PATH ? { status: 200, body: quote({ can_assign: false }) } : undefined,
    );
    renderApp(`/crm/quotes/${QUOTE_KEY}`);
    const card = await screen.findByTestId("quote-assignment");
    expect(within(card).queryByRole("button")).toBeNull();
    expect(card).toHaveTextContent("Awaiting assignment");
  });

  it("lets the assigned employee open the request from the follow-up list", async () => {
    const user = userEvent.setup();
    mockApi(userWith(["calls.handle_calls"]), ({ url }) => {
      if (url.pathname === "/api/v1/agent/follow-ups/")
        return {
          status: 200,
          body: {
            follow_ups: [
              {
                id: "0190c0de-0000-7000-8000-0000000000c1",
                customer_id: null,
                kind: "quote_request",
                status: "open",
                contact_name: "Sample Buyer",
                contact_number: "+201000000001",
                interest_summary: "Website quotation request",
                registration: "registered",
                simulated: false,
                origin_call_id: null,
                follow_up_due_at: "2027-01-05T08:30:00Z",
                follow_up_done_at: null,
                overdue: false,
                created_at: "2026-12-20T10:00:00Z",
                quote_key: QUOTE_KEY,
              },
            ],
          },
        };
      if (url.pathname === QUOTE_PATH) return { status: 200, body: quote({ can_assign: false }) };
      return undefined;
    });
    render(
      <Providers client={client()}>
        <FollowUpsPanel canDial={false} onPlaced={() => undefined} />
      </Providers>,
    );
    const list = await screen.findByTestId("follow-ups");
    expect(within(list).getByText("Quotation request")).toBeInTheDocument();
    await user.click(within(list).getByRole("button", { name: "View request" }));
    const request = await within(list).findByTestId("assigned-quote");
    expect(await within(request).findByText(/42/)).toBeInTheDocument();
    await user.click(within(list).getByRole("button", { name: "Hide request" }));
    expect(within(list).queryByTestId("assigned-quote")).toBeNull();
  });
});
