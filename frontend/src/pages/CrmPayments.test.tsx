/**
 * Payment and collection workflow (API_CONTRACTS §6.2–§6.3): the dashboard's sales and
 * collections, order overview, financial summary and action-required sections with their
 * drill-downs, and the order's payment and collection section with its staff actions. Figures,
 * eligibility and availability all come from the backend; the screen never computes or assumes
 * them. All data here is fictitious (the acceptance example's shape, not real records).
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n from "../i18n";

const ALL_PERMS = [
  "accounts.manage_users",
  "business.view_reports",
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

/** The acceptance example's shape: 8 orders, 2 completed (one paid, one due), 1 returned. */
function dashboard(extra: Record<string, unknown> = {}) {
  return {
    totals: {
      orders: 8,
      order_value: 101044,
      confirmed_sales: 2,
      confirmed_sales_value: 18500,
      unclassified: 0,
      unclassified_value: 0,
      payment_unknown: 0,
      payment_unknown_value: 0,
      not_paid: 0,
      not_paid_value: 0,
      returns: 1,
      returns_value: 16500,
      cancelled: 5,
      cancelled_value: 66044,
      open_orders: 0,
      open_value: 0,
      receivables: 1,
      receivables_value: 16000,
      completed_collected: 1,
      completed_collected_value: 2500,
      completed_collected_unverified: 1,
      completed_collected_unverified_value: 2500,
      collected_records: 2,
      collected_value: 19000,
      currency: "EGP",
      suspected_test_orders: 0,
      qualifying_purchases: 2,
      website_orders: 8,
      website_order_value: 101044,
      gross_collections_value: 19000,
      gross_collections: 2,
      gross_unverified: 2,
      gross_unverified_value: 19000,
      confirmed_refunds_value: 0,
      confirmed_refunds: 0,
      net_collections_value: 19000,
      collections_currency: "EGP",
      returned_without_refund_record: 1,
      returned_without_refund_value: 16500,
      payments_to_verify: 2,
      payments_to_verify_value: 19000,
      collection_rate: "13.5",
      average_completed_value: 9250,
      incomplete: {
        completed_collected_value: ["includes_unverified_records"],
        collection_rate: ["includes_unverified_records"],
        gross_collections_value: ["includes_unverified_records"],
        net_collections_value: ["includes_unverified_records", "returned_without_refund_record"],
      },
      ...extra,
    },
    by_source: [],
    status_breakdown: {},
    monthly: [],
    monthly_undated: { confirmed_sales: 0, confirmed_sales_value: 0 },
    top_products: [],
    product_coverage: {
      confirmed_sales: 2,
      with_product_lines: 2,
      with_product_lines_value: 18500,
      shipping_value: 0,
      historical_without_lines: 0,
    },
    customers: {
      contacts: 10,
      leads: 4,
      prospects: 0,
      customers: 6,
      repeat_customers: 0,
      buyers: 2,
      repeat_buyers: 0,
      qualifying_purchases: 2,
    },
    work: {
      quote_requests: 4,
      quote_requests_open: 2,
      quote_requests_suspected_test: 0,
      identity_reviews: 0,
      identity_reviews_quote_contacts: 0,
      identity_reviews_suspected_test: 0,
      product_suggestions: 0,
      product_suggestion_links: 0,
    },
    suspected_related_customers: 0,
    data_sources: [],
  };
}

const emptySales = {
  results: [],
  count: 1,
  page: 1,
  page_size: 25,
  summary: {
    orders: 1,
    confirmed_sales: 1,
    unclassified: 0,
    returns: 0,
    cancelled: 0,
    open_orders: 0,
    collected_value: 2500,
    currency: "EGP",
  },
};
const emptyPayments = {
  results: [],
  count: 0,
  page: 1,
  page_size: 25,
  summary: { payments_to_verify_without_amount: 1, collections_currency: "EGP" },
  list_totals: { records: 2, amount: 19000, without_amount: 1 },
};
const emptyQuotes = { results: [], count: 0, page: 1, page_size: 25 };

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
      const path = url.pathname;
      const reply: Reply = path.startsWith("/api/v1/auth/session/")
        ? { status: 200, body: { state: "authenticated", user } }
        : path === "/api/v1/crm/channels/"
          ? { status: 200, body: CHANNELS }
          : (extra(call) ?? { status: 404, body: { error: { code: "not_found", message: "" } } });
      return Promise.resolve(new Response(JSON.stringify(reply.body), { status: reply.status }));
    }),
  );
  return calls;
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

const last = (calls: Call[], path: string) => calls.filter((c) => c.url.pathname === path).at(-1);

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});

describe("dashboard sales and collections", () => {
  it("shows completed sales, collections, outstanding, rate and average from the backend", async () => {
    mockApi(userWith(ALL_PERMS), ({ url }) =>
      url.pathname === "/api/v1/crm/dashboard/" ? { status: 200, body: dashboard() } : undefined,
    );
    renderApp("/crm");
    const section = await screen.findByTestId("section-sales");
    expect(within(section).getByTestId("figure-confirmed")).toHaveTextContent("18,500");
    const collected = within(section).getByTestId("figure-completed-collected");
    expect(collected).toHaveTextContent("2,500");
    // The 2,500 is recorded by the website, never presented as verified.
    expect(within(collected).getByTestId("basis-unverified")).toHaveTextContent("Not verified");
    expect(within(collected).queryByTestId("basis-verified")).toBeNull();
    expect(collected).toHaveTextContent("includes payments recorded without verification");
    expect(within(section).getByTestId("figure-receivables")).toHaveTextContent("16,000");
    expect(within(section).getByTestId("figure-collection-rate")).toHaveTextContent("13.5%");
    expect(within(section).getByTestId("figure-average-order")).toHaveTextContent("9,250");

    const financial = screen.getByTestId("section-financial");
    expect(within(financial).getByTestId("figure-gross-collections")).toHaveTextContent("19,000");
    expect(within(financial).getByTestId("figure-refunds")).toHaveTextContent("0");
    expect(within(financial).getByTestId("figure-net-collections")).toHaveTextContent("19,000");
    expect(financial).toHaveTextContent("returned");
  });

  it("keeps the production baseline's evidence apart (B044 financial verification)", async () => {
    // Figures validated in production on 2026-12-28 (owner prompt), used as fixture values only:
    // 3,575,458.52 recorded for confirmed sales = 3,219,893.52 historical ledger
    // + 353,065.00 owner-approved settlement + 2,500.00 recorded but not verified.
    // The currency of the historical records was not recorded: no currency may be implied.
    mockApi(userWith(ALL_PERMS), ({ url }) =>
      url.pathname === "/api/v1/crm/dashboard/"
        ? {
            status: 200,
            body: dashboard({
              confirmed_sales: 383,
              confirmed_sales_value: 3599978.52,
              completed_collected: 381,
              completed_collected_value: 3575458.52,
              completed_collected_ledger: 337,
              completed_collected_ledger_value: 3219893.52,
              completed_collected_settlement: 43,
              completed_collected_settlement_value: 353065,
              completed_collected_unverified: 1,
              completed_collected_unverified_value: 2500,
              receivables: 1,
              receivables_value: 24520,
              payments_to_verify: 3,
              payments_to_verify_value: 19000,
              currency: null,
            }),
          }
        : undefined,
    );
    renderApp("/crm");
    const section = await screen.findByTestId("section-sales");
    const collected = within(section).getByTestId("figure-completed-collected");
    expect(collected).toHaveTextContent("3,575,458.52");
    // Historical money is grouped as historical, never as verified collections.
    const historical = within(collected).getByTestId("basis-group-historicalCollections");
    expect(within(historical).getByTestId("basis-ledger")).toHaveTextContent("3,219,893.52");
    const settlement = within(historical).getByTestId("basis-settlement");
    expect(settlement).toHaveTextContent("353,065");
    expect(settlement).toHaveTextContent("owner-approved");
    expect(within(collected).queryByTestId("basis-group-verifiedCollections")).toBeNull();
    // The 2,500 recorded but not verified is shown as awaiting verification.
    const awaiting = within(collected).getByTestId("basis-group-awaitingVerification");
    expect(within(awaiting).getByTestId("basis-unverified")).toHaveTextContent("2,500");
    expect(within(section).getByTestId("figure-receivables")).toHaveTextContent("24,520");
    // No currency was recorded for these totals: none is shown.
    expect(collected).not.toHaveTextContent("EGP");
  });

  it("lists every order class so that the rows add up to the total", async () => {
    mockApi(userWith(ALL_PERMS), ({ url }) =>
      url.pathname === "/api/v1/crm/dashboard/" ? { status: 200, body: dashboard() } : undefined,
    );
    renderApp("/crm");
    const table = await screen.findByTestId("order-overview");
    expect(within(table).getByTestId("overview-total")).toHaveTextContent("101,044");
    expect(within(table).getByTestId("overview-completed")).toHaveTextContent("18,500");
    expect(within(table).getByTestId("overview-cancelled")).toHaveTextContent("66,044");
    expect(within(table).getByTestId("overview-returned")).toHaveTextContent("16,500");
    // No orders without a decided status: no "other" row.
    expect(within(table).queryByTestId("overview-other")).toBeNull();
  });

  it("shows an 'other' row when some orders have no determined status", async () => {
    mockApi(userWith(ALL_PERMS), ({ url }) =>
      url.pathname === "/api/v1/crm/dashboard/"
        ? {
            status: 200,
            body: dashboard({
              payment_unknown: 2,
              payment_unknown_value: 100,
              not_paid: 1,
              not_paid_value: 50,
            }),
          }
        : undefined,
    );
    renderApp("/crm");
    const other = await screen.findByTestId("overview-other");
    expect(other).toHaveTextContent("3");
    expect(other).toHaveTextContent("150");
  });

  it("lists the items that need action with their counts and amounts", async () => {
    mockApi(userWith(ALL_PERMS), ({ url }) =>
      url.pathname === "/api/v1/crm/dashboard/" ? { status: 200, body: dashboard() } : undefined,
    );
    renderApp("/crm");
    const section = await screen.findByTestId("section-actions");
    expect(within(section).getByTestId("action-awaiting-collection")).toHaveTextContent("16,000");
    expect(within(section).getByTestId("action-to-verify")).toHaveTextContent("19,000");
    expect(within(section).getByTestId("action-refund-review")).toHaveTextContent("16,500");
    expect(within(section).getByTestId("action-open-quotes")).toHaveTextContent("2");
  });

  it("opens exactly the records behind each collection figure", async () => {
    const user = userEvent.setup();
    window.localStorage.setItem("ftec.crm.channel", "kent_fine_touch");
    const calls = mockApi(userWith(ALL_PERMS), ({ url }) => {
      if (url.pathname === "/api/v1/crm/dashboard/") return { status: 200, body: dashboard() };
      if (url.pathname === "/api/v1/crm/sales/") return { status: 200, body: emptySales };
      if (url.pathname === "/api/v1/crm/payments/") return { status: 200, body: emptyPayments };
      if (url.pathname === "/api/v1/crm/quotes/") return { status: 200, body: emptyQuotes };
      return undefined;
    });
    renderApp("/crm");
    const close = async () => {
      await user.click(screen.getByTestId("drill-drawer-close"));
      await waitFor(() => expect(screen.queryByTestId("drill-drawer")).not.toBeInTheDocument());
    };

    await user.click(await screen.findByTestId("figure-completed-collected"));
    let drawer = await screen.findByTestId("drill-drawer");
    // The drawer total is the backend's collected total for the same selection.
    expect(await within(drawer).findByTestId("drill-summary")).toHaveTextContent("2,500");
    let params = last(calls, "/api/v1/crm/sales/")!.url.searchParams;
    expect(params.get("collection")).toBe("completed_collected");
    expect(params.get("channel")).toBe("kent_fine_touch");
    await close();

    await user.click(within(screen.getByTestId("action-refund-review")).getByRole("button"));
    await screen.findByTestId("drill-drawer");
    await waitFor(() =>
      expect(last(calls, "/api/v1/crm/sales/")!.url.searchParams.get("collection")).toBe(
        "refund_review",
      ),
    );
    await close();

    await user.click(within(screen.getByTestId("action-to-verify")).getByRole("button"));
    drawer = await screen.findByTestId("drill-drawer");
    expect(await within(drawer).findByTestId("to-verify-without-amount")).toBeInTheDocument();
    params = last(calls, "/api/v1/crm/payments/")!.url.searchParams;
    expect(params.get("basis")).toBe("to_verify");
    await close();

    await user.click(within(screen.getByTestId("overview-returned")).getByRole("button"));
    await screen.findByTestId("drill-drawer");
    await waitFor(() => {
      const sent = last(calls, "/api/v1/crm/sales/")!.url.searchParams;
      expect(sent.get("financial_classes")).toBe("returned");
      expect(sent.get("orders_only")).toBe("true");
    });
    await close();

    // The open requests count leads to the list with the same open-only rule (B044).
    await user.click(within(screen.getByTestId("action-open-quotes")).getByRole("button"));
    await waitFor(() =>
      expect(last(calls, "/api/v1/crm/quotes/")!.url.searchParams.get("open_only")).toBe("true"),
    );
    expect(await screen.findByLabelText("Status")).toHaveValue("true");
  });

  it("shows the sections in Arabic", async () => {
    await i18n.changeLanguage("ar");
    mockApi(userWith(ALL_PERMS, "ar"), ({ url }) =>
      url.pathname === "/api/v1/crm/dashboard/" ? { status: 200, body: dashboard() } : undefined,
    );
    renderApp("/crm");
    expect(await screen.findByTestId("section-sales")).toHaveTextContent("المبيعات والتحصيل");
    expect(screen.getByTestId("section-actions")).toHaveTextContent("يحتاج إلى متابعة");
    expect(screen.getByTestId("figure-completed-collected")).toHaveTextContent("غير مُتحقَّق منه");
  });
});

// --- order payment and collection section ---------------------------------------------------
function action(eligible: boolean, available: boolean, max: number | null = null) {
  return {
    eligible,
    reason: eligible ? null : "not_cash_on_delivery",
    max_amount: max,
    available,
    unavailable_reason: available ? null : "website_integration_unavailable",
  };
}

function saleDetail(financial: Record<string, unknown> | null) {
  return {
    sale: {
      sale_key: "kent_fine_touch:1007",
      channel_code: "kent_fine_touch",
      source_system: "kent_fine_touch",
      source_reference: "1007",
      customer_id: null,
      customer_name: null,
      sale_at: "2026-12-10T10:00:00Z",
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
    financial,
  };
}

function financial(actions: Record<string, unknown> | null, extra: Record<string, unknown> = {}) {
  return {
    order_amount: 16000,
    currency: "EGP",
    financial_class: "confirmed",
    order_status: "completed",
    source_order_status: "DELIVERED",
    payment_method: "cod",
    payment_status: "unpaid",
    source_payment_status: "UNPAID",
    recorded_paid_amount: 0,
    paid_without_verified_amount: false,
    verified_collected_amount: 0,
    collection_basis: null,
    outstanding_amount: 16000,
    refunded_amount: 0,
    refund_status: "none",
    manual_refundable_amount: 0,
    payments_to_verify: 0,
    is_suspected_test: false,
    integration_available: false,
    collection_methods: ["cash", "bank_transfer"],
    refund_methods: ["cash"],
    actions,
    ...extra,
  };
}

const SALE_PATH = "/api/v1/crm/sales/kent_fine_touch%3A1007/";

describe("order payment and collection section", () => {
  it("shows the amounts and marks eligible actions unavailable without the website connection", async () => {
    const calls = mockApi(userWith(ALL_PERMS), ({ url }) =>
      url.pathname === SALE_PATH || url.pathname === "/api/v1/crm/sales/kent_fine_touch:1007/"
        ? {
            status: 200,
            body: saleDetail(
              financial({
                confirm_delivery_and_collection: action(false, false),
                confirm_collection: action(true, false, 16000),
                confirm_manual_refund: action(false, false),
              }),
            ),
          }
        : undefined,
    );
    renderApp("/crm/sales/kent_fine_touch:1007");
    const section = await screen.findByTestId("order-financial");
    expect(within(section).getByTestId("outstanding")).toHaveTextContent("16,000");
    // Nothing refunded: no refund row.
    expect(within(section).queryByTestId("refund-status")).not.toBeInTheDocument();
    const collect = within(section).getByTestId("action-confirm_collection");
    expect(collect).toHaveTextContent("Confirm collection");
    expect(within(collect).getByTestId("action-unavailable")).toHaveTextContent(
      "Not available in the CRM: the website records this confirmation",
    );
    // Not available: no button, no form, nothing sent.
    expect(within(collect).queryByRole("button")).toBeNull();
    expect(within(section).queryByTestId("action-confirm_manual_refund")).toBeNull();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("shows no actions to users without the confirmation permission", async () => {
    mockApi(userWith(ALL_PERMS), ({ url }) =>
      url.pathname.startsWith("/api/v1/crm/sales/kent_fine_touch")
        ? { status: 200, body: saleDetail(financial(null)) }
        : undefined,
    );
    renderApp("/crm/sales/kent_fine_touch:1007");
    const section = await screen.findByTestId("order-financial");
    expect(within(section).queryByTestId("financial-actions")).toBeNull();
  });

  it("marks website-recorded payments as not verified", async () => {
    mockApi(userWith(ALL_PERMS), ({ url }) =>
      url.pathname.startsWith("/api/v1/crm/sales/kent_fine_touch")
        ? {
            status: 200,
            body: saleDetail(
              financial(null, {
                recorded_paid_amount: 2500,
                collection_basis: "recorded_unverified",
                payments_to_verify: 1,
                outstanding_amount: 0,
              }),
            ),
          }
        : undefined,
    );
    renderApp("/crm/sales/kent_fine_touch:1007");
    const section = await screen.findByTestId("order-financial");
    expect(within(section).getByTestId("recorded-paid")).toHaveTextContent("2,500");
    expect(within(section).getByTestId("collection-basis")).toHaveTextContent("Not verified");
    expect(within(section).getByTestId("needs-verification")).toBeInTheDocument();
  });

  it("sends a confirmed collection to the website and reports only its acceptance", async () => {
    const user = userEvent.setup();
    let reply: Reply = {
      status: 503,
      body: { error: { code: "website_integration_unavailable", message: "" } },
    };
    const calls = mockApi(userWith(ALL_PERMS), (call) => {
      if (call.method === "POST") return reply;
      if (call.url.pathname.startsWith("/api/v1/crm/sales/kent_fine_touch"))
        return {
          status: 200,
          body: saleDetail(
            financial({
              confirm_delivery_and_collection: action(false, true),
              confirm_collection: action(true, true, 16000),
              confirm_manual_refund: action(false, true),
            }),
          ),
        };
      return undefined;
    });
    renderApp("/crm/sales/kent_fine_touch:1007");
    const row = await screen.findByTestId("action-confirm_collection");
    await user.click(within(row).getByRole("button", { name: "Confirm collection" }));
    const form = screen.getByTestId("financial-action-form");
    await user.type(within(form).getByLabelText("Reference"), "RCPT-1");
    await user.click(within(form).getByRole("button", { name: "Review" }));
    expect(within(form).getByTestId("action-confirmation")).toHaveTextContent("16,000");
    await user.click(within(form).getByRole("button", { name: "Confirm" }));
    // The website refused: an error, never a success message.
    expect(await within(form).findByRole("alert")).toHaveTextContent(
      "website connection is not available",
    );
    expect(screen.queryByTestId("action-accepted")).toBeNull();
    const first = calls.filter((c) => c.method === "POST")[0]!;
    expect(first.url.pathname).toBe(
      "/api/v1/crm/sales/kent_fine_touch%3A1007/financial-actions/confirm_collection/",
    );
    expect(first.body).toMatchObject({ amount: "16000.00", method: "cash", reference: "RCPT-1" });

    reply = { status: 202, body: { status: "accepted_by_website", website_reference: "W-1" } };
    await user.click(within(form).getByRole("button", { name: "Confirm" }));
    expect(await screen.findByTestId("action-accepted")).toBeInTheDocument();
    const posts = calls.filter((c) => c.method === "POST");
    // A retry of the same confirmation keeps its idempotency key.
    expect((posts[1]!.body as { idempotency_key: string }).idempotency_key).toBe(
      (first.body as { idempotency_key: string }).idempotency_key,
    );
  });
});

describe("order lines and payments removed at the website (2026-12-18)", () => {
  function editedOrder(sourceReview: string | null) {
    const body = saleDetail(financial(null));
    return {
      ...body,
      sale: { ...body.sale, source_review: sourceReview },
      lines: [
        {
          line_key: "kent_fine_touch:item:1",
          product_key: "kent_fine_touch:p1",
          variant_key: null,
          master_product_id: null,
          title_ar: "طاولة",
          title_en: "Table",
          sku: null,
          quantity: 1,
          unit_price: 16000,
          line_total: 16000,
          image_url: null,
          removed_at_source: null,
          counts_in_product_sales: true,
        },
        {
          line_key: "kent_fine_touch:item:2",
          product_key: "kent_fine_touch:p2",
          variant_key: null,
          master_product_id: null,
          title_ar: "كرسي",
          title_en: "Chair",
          sku: null,
          quantity: 2,
          unit_price: 1500,
          line_total: 3000,
          image_url: null,
          removed_at_source: "2026-12-12T10:00:00Z",
          counts_in_product_sales: false,
        },
      ],
    };
  }

  it("keeps an item removed from a current order as history, labelled and not hidden", async () => {
    mockApi(userWith(ALL_PERMS), ({ url }) =>
      url.pathname.startsWith("/api/v1/crm/sales/kent_fine_touch")
        ? { status: 200, body: editedOrder(null) }
        : undefined,
    );
    renderApp("/crm/sales/kent_fine_touch:1007");
    const lines = await screen.findByTestId("sale-lines");
    const rows = within(lines).getAllByRole("row");
    expect(rows).toHaveLength(3);
    expect(rows[1]).not.toHaveTextContent("Removed from the order");
    expect(rows[2]).toHaveTextContent("Chair");
    expect(rows[2]).toHaveTextContent("Removed from the order");
    expect(screen.queryByText(/Please review/)).toBeNull();
  });

  it("flags inconsistent website changes for review in English and Arabic", async () => {
    mockApi(userWith(ALL_PERMS), ({ url }) =>
      url.pathname.startsWith("/api/v1/crm/sales/kent_fine_touch")
        ? { status: 200, body: editedOrder("lines_mismatch") }
        : undefined,
    );
    renderApp("/crm/sales/kent_fine_touch:1007");
    expect(
      await screen.findByText(/remaining items no longer match the order amount/),
    ).toBeInTheDocument();
    await i18n.changeLanguage("ar");
    expect(await screen.findByText(/لم تعد الأصناف المتبقية مطابقة/)).toBeInTheDocument();
    expect(screen.getByText("حُذف من الطلب")).toBeInTheDocument();
  });

  it("lists the orders that need review with the website changes filter", async () => {
    const user = userEvent.setup();
    const row = { ...saleDetail(null).sale, source_review: "payment_removed" };
    const calls = mockApi(userWith(ALL_PERMS), ({ url }) =>
      url.pathname === "/api/v1/crm/sales/"
        ? { status: 200, body: { ...emptySales, results: [row] } }
        : undefined,
    );
    renderApp("/crm/sales");
    expect(await screen.findByText("Needs review", { selector: "span" })).toBeInTheDocument();
    await user.selectOptions(screen.getByRole("combobox", { name: "Website changes" }), "true");
    await waitFor(() =>
      expect(last(calls, "/api/v1/crm/sales/")?.url.searchParams.get("source_review")).toBe("true"),
    );
  });
});
