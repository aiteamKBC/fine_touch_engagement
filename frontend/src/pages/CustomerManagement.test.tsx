/**
 * Customer management and usability improvements (2026-12-18): archive/restore with a reason,
 * contact removal and primary choice, internal notes, record history, exports, the customer form's
 * own validation, filters kept in the address, the small-screen menu and the translated
 * confirmation dialog. All data here is fictitious; the API is mocked.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import { exportUrl } from "../features/crm/ExportButtons";
import i18n from "../i18n";

const ID = "0190c0de-0000-7000-8000-0000000000c1";
const PHONE_1 = "0190c0de-0000-7000-8000-0000000000d1";
const PHONE_2 = "0190c0de-0000-7000-8000-0000000000d2";
const NOTE = "0190c0de-0000-7000-8000-0000000000e9";
const ADMIN_PERMS = [
  "business.view_customers",
  "business.manage_customers",
  "business.view_catalogue",
  "business.view_sales",
  "business.view_quotes",
  "business.view_reports",
  "business.review_data",
];
const AGENT_PERMS = [
  "accounts.access_agent_workspace",
  "calls.handle_calls",
  "business.view_customers",
  "business.manage_customers",
  "business.view_catalogue",
];

function user(permissions: string[], language: "ar" | "en" = "en") {
  return {
    id: "u-1",
    email: "staff@example.com",
    full_name: "Staff Member",
    role: permissions.includes("business.view_sales") ? "super_admin" : "agent",
    preferred_language: language,
    permissions,
    mfa_enabled: true,
    last_login: null,
  };
}

function contact(id: string, value: string, primary: boolean) {
  return {
    id,
    kind: "phone",
    value,
    label: "",
    is_primary: primary,
    verified: false,
    source_system: "engagement_center",
  };
}

function profile(
  status = "active",
  contacts = [contact(PHONE_1, "+201000000001", true), contact(PHONE_2, "+201000000002", false)],
) {
  return {
    customer: {
      id: ID,
      customer_type: "individual",
      full_name: "Sample Buyer",
      organization_name: "",
      preferred_language: "ar",
      status,
      lifecycle_stage: "lead",
      source_system: "engagement_center",
      version: 4,
      created_at: "2026-11-01T10:00:00Z",
    },
    contacts,
    addresses: [],
    channel_identities: [],
    channel_activity: [],
    summary: {
      orders: 0,
      confirmed_sales: 0,
      returns: 0,
      cancelled: 0,
      register_records: 0,
      payment_unknown: 0,
      not_paid: 0,
      currency: null,
      first_sale_date: null,
      last_sale_date: null,
      channel: null,
      incomplete: {},
    },
  };
}

const emptyPage = { results: [], count: 0, page: 1, page_size: 10 };
interface Sent {
  method: string;
  path: string;
  params: URLSearchParams;
  body: unknown;
}
type Reply = { status: number; body: unknown; headers?: Record<string, string>; raw?: string };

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
      else if (path === "/api/v1/crm/channels/") reply = { status: 200, body: { channels: [] } };
      else if (path === `/api/v1/crm/customers/${ID}/`) reply = { status: 200, body: profile() };
      else if (path === `/api/v1/crm/customers/${ID}/notes/`)
        reply =
          method === "POST"
            ? {
                status: 201,
                body: {
                  id: NOTE,
                  body: "Called back",
                  author: { id: "u-1", full_name: "Staff Member" },
                  created_at: "2026-12-18T10:00:00Z",
                  can_withdraw: true,
                },
              }
            : {
                status: 200,
                body: {
                  available: true,
                  count: 1,
                  page: 1,
                  page_size: 10,
                  results: [
                    {
                      id: NOTE,
                      body: "Prefers evening calls",
                      author: { id: "u-1", full_name: "Staff Member" },
                      created_at: "2026-12-18T10:00:00Z",
                      can_withdraw: true,
                    },
                  ],
                },
              };
      else if (path === `/api/v1/crm/customers/${ID}/history/`)
        reply = {
          status: 200,
          body: {
            count: 2,
            page: 1,
            page_size: 15,
            results: [
              {
                kind: "staff",
                entry_id: "a1",
                occurred_at: "2026-12-18T11:00:00Z",
                entity: "customer",
                action: "business.customer_restored",
                operation: "",
                changed_fields: [],
                source_system: "engagement_center",
                actor_reference: "employee:u-1",
                actor_name: "Staff Member",
                from_stage: null,
                to_stage: null,
                reason: "Archived by mistake",
              },
              {
                kind: "change",
                entry_id: "e1",
                occurred_at: "2026-12-17T11:00:00Z",
                entity: "customer",
                action: "updated",
                operation: "update_customer",
                changed_fields: ["full_name", "preferred_language"],
                source_system: "engagement_center",
                actor_reference: "employee:u-1",
                actor_name: "Staff Member",
                from_stage: null,
                to_stage: null,
                reason: null,
              },
            ],
          },
        };
      else if (path.startsWith(`/api/v1/crm/customers/${ID}/`))
        reply = {
          status: 200,
          body: {
            ...emptyPage,
            removed: true,
            primary_contact_id: null,
            version: 5,
            id: NOTE,
            withdrawn: true,
          },
        };
      else if (path === "/api/v1/crm/customers/")
        reply = { status: 200, body: { results: [], count: 0, page: 1, page_size: 25 } };
      else if (path === "/api/v1/crm/opportunities/" || path === "/api/v1/crm/quotes/")
        reply = { status: 200, body: emptyPage };
      else if (path.endsWith("/export/"))
        reply = {
          status: 200,
          body: null,
          raw: "PK",
          headers: { "Content-Disposition": 'attachment; filename="sales-20261218-1000.xlsx"' },
        };
      else if (path === "/api/v1/crm/sales/")
        reply = { status: 200, body: { ...emptyPage, page_size: 25, summary: { orders: 0 } } };
      return Promise.resolve(
        new Response(reply.raw ?? JSON.stringify(reply.body), {
          status: reply.status,
          headers: reply.headers,
        }),
      );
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

const posts = (sent: Sent[], path: string) =>
  sent.filter((s) => s.method === "POST" && s.path === path);

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});
afterEach(() => vi.unstubAllGlobals());

describe("archive and restore", () => {
  it("asks for a reason and sends it with the version shown", async () => {
    const sent = mockApi(user(ADMIN_PERMS));
    renderApp(`/crm/customers/${ID}`);
    await userEvent.click(await screen.findByTestId("customer-archive"));
    const dialog = await screen.findByTestId("confirm-dialog");
    const confirm = within(dialog).getByTestId("confirm-accept");
    expect(confirm).toBeDisabled(); // a reason is required
    await userEvent.type(within(dialog).getByTestId("confirm-reason"), " Duplicate record ");
    await userEvent.click(confirm);
    await waitFor(() =>
      expect(posts(sent, `/api/v1/crm/customers/${ID}/archive/`)).toHaveLength(1),
    );
    expect(posts(sent, `/api/v1/crm/customers/${ID}/archive/`)[0]?.body).toEqual({
      expected_version: 4,
      reason: "Duplicate record",
    });
  });

  it("cancelling changes nothing", async () => {
    const sent = mockApi(user(ADMIN_PERMS));
    renderApp(`/crm/customers/${ID}`);
    await userEvent.click(await screen.findByTestId("customer-archive"));
    const dialog = await screen.findByTestId("confirm-dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByTestId("confirm-dialog")).not.toBeInTheDocument());
    expect(posts(sent, `/api/v1/crm/customers/${ID}/archive/`)).toHaveLength(0);
  });

  it("an archived customer shows the notice, offers restore and no editing", async () => {
    mockApi(user(ADMIN_PERMS), {
      [`GET /api/v1/crm/customers/${ID}/`]: { status: 200, body: profile("archived") },
    });
    renderApp(`/crm/customers/${ID}`);
    expect(await screen.findByTestId("customer-archived")).toBeInTheDocument();
    expect(screen.getByTestId("customer-restore")).toBeInTheDocument();
    expect(screen.queryByTestId("customer-edit")).not.toBeInTheDocument();
  });

  it("is not offered to agents (no review access)", async () => {
    mockApi(user(AGENT_PERMS));
    renderApp(`/crm/customers/${ID}`);
    await screen.findByTestId("customer-overview");
    expect(screen.queryByTestId("customer-archive")).not.toBeInTheDocument();
  });
});

describe("contacts", () => {
  it("removes a phone after confirmation and makes another primary", async () => {
    const sent = mockApi(user(AGENT_PERMS));
    renderApp(`/crm/customers/${ID}`);
    await userEvent.click(await screen.findByTestId("customer-tab-contacts"));
    await userEvent.click(await screen.findByTestId(`contact-remove-${PHONE_2}`));
    const dialog = await screen.findByTestId("confirm-dialog");
    expect(dialog).toHaveTextContent("+201000000002");
    await userEvent.click(within(dialog).getByTestId("confirm-accept"));
    await waitFor(() =>
      expect(posts(sent, `/api/v1/crm/customers/${ID}/contacts/${PHONE_2}/remove/`)).toHaveLength(
        1,
      ),
    );
    await userEvent.click(
      screen.getByRole("button", { name: "Make +201000000002 the primary contact" }),
    );
    await waitFor(() =>
      expect(posts(sent, `/api/v1/crm/customers/${ID}/contacts/${PHONE_2}/primary/`)).toHaveLength(
        1,
      ),
    );
  });

  it("never offers to remove the last contact", async () => {
    mockApi(user(AGENT_PERMS), {
      [`GET /api/v1/crm/customers/${ID}/`]: {
        status: 200,
        body: profile("active", [contact(PHONE_1, "+201000000001", true)]),
      },
    });
    renderApp(`/crm/customers/${ID}`);
    await userEvent.click(await screen.findByTestId("customer-tab-contacts"));
    await screen.findByTestId("customer-contacts");
    expect(screen.queryByTestId(`contact-remove-${PHONE_1}`)).not.toBeInTheDocument();
  });

  it("shows the server's refusal", async () => {
    mockApi(user(AGENT_PERMS), {
      [`POST /api/v1/crm/customers/${ID}/contacts/${PHONE_2}/remove/`]: {
        status: 400,
        body: { error: { code: "last_contact", message: "", fields: {} } },
      },
    });
    renderApp(`/crm/customers/${ID}`);
    await userEvent.click(await screen.findByTestId("customer-tab-contacts"));
    await userEvent.click(await screen.findByTestId(`contact-remove-${PHONE_2}`));
    await userEvent.click(
      within(await screen.findByTestId("confirm-dialog")).getByTestId("confirm-accept"),
    );
    expect(
      await screen.findByText("A customer must keep at least one phone number or e-mail address."),
    ).toBeInTheDocument();
  });
});

describe("notes and history", () => {
  it("lists, adds (once per request key) and withdraws notes", async () => {
    const sent = mockApi(user(AGENT_PERMS));
    renderApp(`/crm/customers/${ID}`);
    await userEvent.click(await screen.findByTestId("customer-tab-notes"));
    const notes = await screen.findByTestId("customer-notes");
    expect(await within(notes).findByText("Prefers evening calls")).toBeInTheDocument();
    await userEvent.type(within(notes).getByTestId("note-draft"), "  Called back  ");
    await userEvent.click(within(notes).getByRole("button", { name: "Add note" }));
    await waitFor(() => expect(posts(sent, `/api/v1/crm/customers/${ID}/notes/`)).toHaveLength(1));
    const body = posts(sent, `/api/v1/crm/customers/${ID}/notes/`)[0]?.body as {
      body: string;
      request_key: string;
    };
    expect(body.body).toBe("Called back");
    expect(body.request_key).toMatch(/^[0-9a-f-]{36}$/);
    await userEvent.click(within(notes).getByRole("button", { name: "Withdraw" }));
    const dialog = await screen.findByTestId("confirm-dialog");
    await userEvent.type(within(dialog).getByTestId("confirm-reason"), "Wrong customer");
    await userEvent.click(within(dialog).getByTestId("confirm-accept"));
    await waitFor(() =>
      expect(posts(sent, `/api/v1/crm/customers/${ID}/notes/${NOTE}/withdraw/`)[0]?.body).toEqual({
        reason: "Wrong customer",
      }),
    );
  });

  it("explains when notes are not available yet", async () => {
    mockApi(user(AGENT_PERMS), {
      [`GET /api/v1/crm/customers/${ID}/notes/`]: {
        status: 200,
        body: { available: false, count: 0, page: 1, page_size: 10, results: [] },
      },
    });
    renderApp(`/crm/customers/${ID}`);
    await userEvent.click(await screen.findByTestId("customer-tab-notes"));
    expect(await screen.findByTestId("notes-unavailable")).toBeInTheDocument();
  });

  it("shows the record history in words, never values", async () => {
    mockApi(user(AGENT_PERMS));
    renderApp(`/crm/customers/${ID}`);
    await userEvent.click(await screen.findByTestId("customer-tab-activity"));
    const history = await screen.findByTestId("customer-history");
    const entries = await within(history).findAllByTestId("history-entry");
    expect(entries[0]).toHaveTextContent("Customer restored");
    expect(entries[0]).toHaveTextContent("Reason: Archived by mistake");
    expect(entries[1]).toHaveTextContent("Customer details changed");
    expect(entries[1]).toHaveTextContent("Changed: Name, Language");
    expect(entries[1]).toHaveTextContent("By Staff Member");
  });
});

describe("exports", () => {
  it("builds the export address from the screen's filters", () => {
    expect(
      exportUrl(
        "/api/v1/crm/sales/export/",
        { channel: "kent_wnl", q: "", page: 3, orders_only: true },
        "csv",
        "ar",
      ),
    ).toBe("/api/v1/crm/sales/export/?channel=kent_wnl&orders_only=true&export_format=csv&lang=ar");
  });

  it("downloads the file with the current filters and language", async () => {
    const created = vi.fn(() => "blob:x");
    vi.stubGlobal(
      "URL",
      Object.assign(URL, { createObjectURL: created, revokeObjectURL: vi.fn() }),
    );
    const sent = mockApi(user(ADMIN_PERMS));
    renderApp("/crm/sales?financial_class=confirmed");
    await userEvent.click(await screen.findByTestId("sales-export-xlsx"));
    await waitFor(() => expect(created).toHaveBeenCalled());
    const request = sent.find((s) => s.path === "/api/v1/crm/sales/export/");
    expect(request?.params.get("financial_class")).toBe("confirmed");
    expect(request?.params.get("export_format")).toBe("xlsx");
    expect(request?.params.get("lang")).toBe("en");
  });

  it("shows a refusal instead of downloading an error", async () => {
    mockApi(user(ADMIN_PERMS), {
      "GET /api/v1/crm/sales/export/": {
        status: 400,
        body: { error: { code: "export_too_large", message: "", fields: {} } },
      },
    });
    renderApp("/crm/sales");
    await userEvent.click(await screen.findByTestId("sales-export-csv"));
    expect(await screen.findByText(/Too many records for one file/)).toBeInTheDocument();
  });

  it("customer export needs report access", async () => {
    mockApi(user(AGENT_PERMS));
    renderApp("/crm/customers");
    await screen.findByRole("heading", { name: "Customers" });
    expect(screen.queryByTestId("customers-export")).not.toBeInTheDocument();
  });
});

describe("new customer form", () => {
  it("checks the form before sending and explains each problem", async () => {
    const sent = mockApi(user(AGENT_PERMS));
    renderApp("/crm/customers/new");
    const save = await screen.findByRole("button", { name: "Save customer" });
    await userEvent.click(save);
    expect(await screen.findByText("Enter the customer's name.")).toBeInTheDocument();
    expect(screen.getByText("Enter a phone number or an e-mail address.")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Full name"), "New Person");
    await userEvent.type(screen.getByLabelText("Phone"), "12345");
    await userEvent.click(save);
    expect(await screen.findByText(/Enter an Egyptian mobile number/)).toBeInTheDocument();
    expect(sent.filter((s) => s.method === "POST")).toHaveLength(0);
  });
});

describe("filters kept in the address", () => {
  it("the customer list's archived filter is in the address and sent", async () => {
    const sent = mockApi(user(ADMIN_PERMS));
    const router = renderApp("/crm/customers");
    await userEvent.selectOptions(await screen.findByLabelText("Record status"), "archived");
    await waitFor(() => expect(router.state.location.search).toContain("status=archived"));
    await waitFor(() =>
      expect(
        sent.some(
          (s) => s.path === "/api/v1/crm/customers/" && s.params.get("status") === "archived",
        ),
      ).toBe(true),
    );
  });
});

describe("small-screen menu", () => {
  it("opens and closes, and closes on navigation", async () => {
    mockApi(user(ADMIN_PERMS));
    const router = renderApp("/crm/customers");
    const toggle = await screen.findByTestId("mobile-menu-toggle");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByTestId("app-navigation").className).toContain("hidden");
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByTestId("app-navigation").className).not.toMatch(/(^| )hidden( |$)/);
    fireEvent.keyDown(screen.getByTestId("app-navigation"), { key: "Escape" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(toggle);
    await act(() => router.navigate("/crm/sales"));
    await waitFor(() =>
      expect(screen.getByTestId("mobile-menu-toggle")).toHaveAttribute("aria-expanded", "false"),
    );
  });
});
