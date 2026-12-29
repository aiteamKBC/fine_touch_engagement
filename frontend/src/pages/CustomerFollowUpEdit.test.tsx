/**
 * Customer profile: editing the customer's details (expected version, only changed fields,
 * conflict handling) and scheduling a follow-up without a call (Cairo time, one open follow-up
 * per agent and customer, permissions). Also the follow-up list's reschedule in Cairo time.
 * All data here is fictitious; the API is mocked.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, MemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n from "../i18n";
import { FollowUpsPanel } from "./agent/WorkQueues";

const ID = "0190c0de-0000-7000-8000-0000000000c1";
const FOLLOW_UP_ID = "0190c0de-0000-7000-8000-0000000000f1";
const ADMIN_PERMS = [
  "business.view_customers",
  "business.manage_customers",
  "business.view_catalogue",
  "business.view_sales",
  "business.view_quotes",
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

function profile(options: { phone?: boolean; status?: string; version?: number } = {}) {
  const { phone = true, status = "active", version = 1 } = options;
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
      version,
      created_at: "2026-11-01T10:00:00Z",
    },
    contacts: phone
      ? [
          {
            id: "c-1",
            kind: "phone",
            value: "+201000000001",
            label: "",
            is_primary: true,
            verified: false,
            source_system: "engagement_center",
          },
        ]
      : [],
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

function followUp(extra: Record<string, unknown> = {}) {
  return {
    id: FOLLOW_UP_ID,
    customer_id: ID,
    kind: "order_request",
    status: "open",
    contact_name: "Sample Buyer",
    contact_number: "+201000000001",
    interest_summary: "Dining set",
    registration: "registered",
    simulated: false,
    origin_call_id: null,
    follow_up_due_at: "2027-01-05T08:30:00Z",
    follow_up_done_at: null,
    overdue: false,
    created_at: "2026-12-18T10:00:00Z",
    ...extra,
  };
}

const emptyPage = { results: [], count: 0, page: 1, page_size: 10 };
const error = (status: number, code: string, fields: Record<string, string[]> = {}) => ({
  status,
  body: { error: { code, message: "", fields } },
});

interface Sent {
  method: string;
  path: string;
  search: string;
  body: unknown;
}
type Reply = { status: number; body: unknown };

interface ApiOptions {
  profile?: ReturnType<typeof profile>;
  /** Follow-ups returned for the customer, before and after a successful create. */
  followUps?: unknown[];
  create?: Reply;
  update?: Reply;
}

function mockApi(sessionUser: ReturnType<typeof user>, options: ApiOptions = {}) {
  const sent: Sent[] = [];
  let followUps = options.followUps ?? [];
  let currentProfile = options.profile ?? profile();
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(typeof input === "string" ? input : input.toString(), "http://test");
      const method = (init?.method ?? "GET").toUpperCase();
      const body = typeof init?.body === "string" ? (JSON.parse(init.body) as unknown) : null;
      sent.push({ method, path: url.pathname, search: url.search, body });
      const path = url.pathname;
      let reply: Reply = error(404, "not_found");
      if (path.startsWith("/api/v1/auth/session/")) {
        reply = { status: 200, body: { state: "authenticated", user: sessionUser } };
      } else if (path === "/api/v1/crm/channels/") {
        reply = { status: 200, body: { channels: [] } };
      } else if (path === `/api/v1/crm/customers/${ID}/`) {
        if (method === "PATCH") {
          reply = options.update ?? { status: 200, body: { version: 2 } };
          if (reply.status === 200) {
            currentProfile = {
              ...currentProfile,
              customer: { ...currentProfile.customer, ...(body as object), version: 2 },
            };
          }
        } else {
          reply = { status: 200, body: currentProfile };
        }
      } else if (path.startsWith(`/api/v1/crm/customers/${ID}/`)) {
        reply = { status: 200, body: emptyPage };
      } else if (path === "/api/v1/crm/opportunities/" || path === "/api/v1/crm/quotes/") {
        reply = { status: 200, body: emptyPage };
      } else if (path === "/api/v1/agent/follow-ups/") {
        if (method === "POST") {
          reply = options.create ?? { status: 201, body: followUp() };
          if (reply.status === 201) followUps = [reply.body];
        } else {
          reply = { status: 200, body: { follow_ups: followUps } };
        }
      } else if (path === `/api/v1/agent/follow-ups/${FOLLOW_UP_ID}/schedule/`) {
        reply = { status: 200, body: followUp({ follow_up_due_at: "2027-07-01T09:00:00Z" }) };
      }
      return Promise.resolve(new Response(JSON.stringify(reply.body), { status: reply.status }));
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

const writes = (sent: Sent[], method: string, path: string) =>
  sent.filter((s) => s.method === method && s.path === path);

async function openCallsTab() {
  await screen.findByRole("heading", { name: "Sample Buyer" });
  await userEvent.click(await screen.findByTestId("customer-tab-calls"));
}

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});

describe("schedule a follow-up from the customer profile", () => {
  it("sends the time as Cairo time with the chosen reason, then shows the follow-up", async () => {
    const sent = mockApi(user(AGENT_PERMS));
    renderApp(`/crm/customers/${ID}`);
    await openCallsTab();
    const section = await screen.findByTestId("customer-follow-up");
    const due = await within(section).findByTestId("customer-follow-up-due");
    expect(due).toHaveAttribute("min");
    fireEvent.change(due, { target: { value: "2027-01-05T10:30" } });
    await userEvent.selectOptions(
      within(section).getByTestId("customer-follow-up-kind"),
      "order_request",
    );
    await userEvent.type(within(section).getByTestId("customer-follow-up-note"), " Dining set ");
    await userEvent.click(within(section).getByRole("button", { name: "Schedule follow-up" }));

    await within(section).findByTestId("customer-follow-up-existing");
    const posts = writes(sent, "POST", "/api/v1/agent/follow-ups/");
    expect(posts).toHaveLength(1);
    // 10:30 in Cairo (winter, UTC+2) is 08:30 UTC, whatever this computer's time zone.
    expect(posts[0]?.body).toEqual({
      customer_id: ID,
      due_at: "2027-01-05T08:30:00.000Z",
      kind: "order_request",
      interest_summary: "Dining set",
    });
    // Only the agent's own follow-ups of this customer are listed.
    expect(
      sent.some((s) => s.method === "GET" && new URLSearchParams(s.search).get("customer") === ID),
    ).toBe(true);
    expect(section).toHaveTextContent("Dining set");
    expect(within(section).getByRole("link", { name: "Open my follow-ups" })).toHaveAttribute(
      "href",
      "/agent",
    );
  });

  it("does not submit without a time", async () => {
    const sent = mockApi(user(AGENT_PERMS));
    renderApp(`/crm/customers/${ID}`);
    await openCallsTab();
    const section = await screen.findByTestId("customer-follow-up");
    const button = await within(section).findByRole("button", { name: "Schedule follow-up" });
    expect(button).toBeDisabled();
    expect(writes(sent, "POST", "/api/v1/agent/follow-ups/")).toHaveLength(0);
  });

  it("shows the server's refusal of a time in the past on the field", async () => {
    mockApi(user(AGENT_PERMS), {
      create: error(400, "follow_up_in_past", { due_at: ["follow_up_in_past"] }),
    });
    renderApp(`/crm/customers/${ID}`);
    await openCallsTab();
    const section = await screen.findByTestId("customer-follow-up");
    fireEvent.change(await within(section).findByTestId("customer-follow-up-due"), {
      target: { value: "2027-01-05T10:30" },
    });
    await userEvent.click(within(section).getByRole("button", { name: "Schedule follow-up" }));
    expect(
      await within(section).findByText("Choose a date and time in the future."),
    ).toBeInTheDocument();
  });

  it("shows an existing open follow-up instead of offering a second one", async () => {
    const sent = mockApi(user(AGENT_PERMS), { followUps: [followUp({ overdue: true })] });
    renderApp(`/crm/customers/${ID}`);
    await openCallsTab();
    const existing = await screen.findByTestId("customer-follow-up-existing");
    expect(existing).toHaveTextContent("Overdue");
    expect(existing).toHaveTextContent("Order request");
    expect(screen.queryByTestId("customer-follow-up-due")).not.toBeInTheDocument();
    expect(writes(sent, "POST", "/api/v1/agent/follow-ups/")).toHaveLength(0);
  });

  it("warns when the customer has no phone number", async () => {
    mockApi(user(AGENT_PERMS), { profile: profile({ phone: false }) });
    renderApp(`/crm/customers/${ID}`);
    await openCallsTab();
    const section = await screen.findByTestId("customer-follow-up");
    expect(
      await within(section).findByText(
        "This customer has no phone number, so the follow-up will have no number to call.",
      ),
    ).toBeInTheDocument();
  });

  it("is not offered for an archived customer", async () => {
    mockApi(user(AGENT_PERMS), { profile: profile({ status: "archived" }) });
    renderApp(`/crm/customers/${ID}`);
    await openCallsTab();
    const section = await screen.findByTestId("customer-follow-up");
    expect(
      await within(section).findByText("Follow-ups cannot be scheduled for an archived customer."),
    ).toBeInTheDocument();
    expect(within(section).queryByTestId("customer-follow-up-due")).not.toBeInTheDocument();
  });

  it("is not offered to employees who do not handle calls", async () => {
    const sent = mockApi(user(ADMIN_PERMS));
    renderApp(`/crm/customers/${ID}`);
    await openCallsTab();
    await screen.findByTestId("customer-calls");
    expect(screen.queryByTestId("customer-follow-up")).not.toBeInTheDocument();
    expect(sent.some((s) => s.path === "/api/v1/agent/follow-ups/")).toBe(false);
  });

  it("is in Arabic for Arabic users", async () => {
    await i18n.changeLanguage("ar");
    mockApi(user(AGENT_PERMS, "ar"));
    renderApp(`/crm/customers/${ID}`);
    await screen.findByRole("heading", { name: "Sample Buyer" });
    await userEvent.click(await screen.findByTestId("customer-tab-calls"));
    const section = await screen.findByTestId("customer-follow-up");
    expect(await within(section).findByRole("button", { name: "جدولة المتابعة" })).toBeDisabled();
    expect(section).toHaveTextContent("بتوقيت القاهرة");
  });
});

describe("edit the customer's details", () => {
  it("sends only the changed fields with the version the form was opened on", async () => {
    const sent = mockApi(user(AGENT_PERMS));
    renderApp(`/crm/customers/${ID}`);
    await screen.findByRole("heading", { name: "Sample Buyer" });
    await userEvent.click(await screen.findByTestId("customer-edit"));
    const form = screen.getByTestId("customer-edit-form");
    const save = within(form).getByRole("button", { name: "Save changes" });
    expect(save).toBeDisabled(); // nothing changed yet
    const name = within(form).getByLabelText("Full name");
    await userEvent.clear(name);
    await userEvent.type(name, "Sample Buyer Two ");
    await userEvent.click(save);
    expect(await screen.findByText("The customer details were updated.")).toBeInTheDocument();
    const patches = writes(sent, "PATCH", `/api/v1/crm/customers/${ID}/`);
    expect(patches).toHaveLength(1);
    expect(patches[0]?.body).toEqual({ expected_version: 1, full_name: "Sample Buyer Two" });
    expect(screen.queryByTestId("customer-edit-form")).not.toBeInTheDocument();
    await screen.findByRole("heading", { name: "Sample Buyer Two" });
  });

  it("shows the latest details when someone else changed the customer", async () => {
    mockApi(user(ADMIN_PERMS), { update: error(409, "version_conflict") });
    renderApp(`/crm/customers/${ID}`);
    await screen.findByRole("heading", { name: "Sample Buyer" });
    await userEvent.click(await screen.findByTestId("customer-edit"));
    const form = screen.getByTestId("customer-edit-form");
    await userEvent.selectOptions(within(form).getAllByRole("combobox")[1] as HTMLElement, "en");
    await userEvent.click(within(form).getByRole("button", { name: "Save changes" }));
    expect(
      await screen.findByText(/Someone else changed this customer while you were editing/),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("customer-edit-form")).not.toBeInTheDocument();
  });

  it("shows the server's validation on the field", async () => {
    mockApi(user(ADMIN_PERMS), {
      update: error(400, "required", { organization_name: ["required"] }),
    });
    renderApp(`/crm/customers/${ID}`);
    await screen.findByRole("heading", { name: "Sample Buyer" });
    await userEvent.click(await screen.findByTestId("customer-edit"));
    const form = screen.getByTestId("customer-edit-form");
    await userEvent.selectOptions(
      within(form).getAllByRole("combobox")[0] as HTMLElement,
      "business",
    );
    await userEvent.click(within(form).getByRole("button", { name: "Save changes" }));
    expect(await within(form).findByText("This field is required.")).toBeInTheDocument();
    expect(screen.getByTestId("customer-edit-form")).toBeInTheDocument();
  });

  it("is not offered without the permission to manage customers, or for archived customers", async () => {
    mockApi(user(["business.view_customers"]));
    renderApp(`/crm/customers/${ID}`);
    await screen.findByRole("heading", { name: "Sample Buyer" });
    await screen.findByTestId("customer-overview");
    expect(screen.queryByTestId("customer-edit")).not.toBeInTheDocument();
  });

  it("is not offered for an archived customer", async () => {
    mockApi(user(ADMIN_PERMS), { profile: profile({ status: "archived" }) });
    renderApp(`/crm/customers/${ID}`);
    await screen.findByRole("heading", { name: "Sample Buyer" });
    await screen.findByTestId("customer-overview");
    expect(screen.queryByTestId("customer-edit")).not.toBeInTheDocument();
  });
});

describe("follow-up list: reschedule", () => {
  it("prefills the current time and sends the new time as Cairo time", async () => {
    const sent = mockApi(user(AGENT_PERMS), { followUps: [followUp()] });
    const client = createQueryClient();
    client.setQueryDefaults([], { retry: false });
    render(
      <Providers client={client}>
        <MemoryRouter>
          <FollowUpsPanel canDial={false} onPlaced={() => undefined} />
        </MemoryRouter>
      </Providers>,
    );
    const list = await screen.findByTestId("follow-ups");
    await userEvent.click(within(list).getByRole("button", { name: "Reschedule" }));
    const input = within(list).getByLabelText("New date");
    // 08:30 UTC on 5 January is 10:30 in Cairo.
    expect(input).toHaveValue("2027-01-05T10:30");
    fireEvent.change(input, { target: { value: "2027-07-01T12:00" } });
    await userEvent.click(within(list).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(
        writes(sent, "POST", `/api/v1/agent/follow-ups/${FOLLOW_UP_ID}/schedule/`),
      ).toHaveLength(1),
    );
    // 12:00 in Cairo summer time (UTC+3) is 09:00 UTC.
    expect(
      writes(sent, "POST", `/api/v1/agent/follow-ups/${FOLLOW_UP_ID}/schedule/`)[0]?.body,
    ).toEqual({ due_at: "2027-07-01T09:00:00.000Z" });
  });
});
