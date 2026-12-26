/**
 * Follow-ups and callbacks for Super Admins (G-2): counts and filters kept in the address,
 * reassign / reschedule (Cairo time) / cancel with a reason, callback release and cancel, access
 * limited to operations staff; and the reason now required to dismiss an identity review (D-05).
 * All data here is fictitious; the API is mocked.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n from "../i18n";

const FOLLOW_UP_ID = "0190c0de-0000-7000-8000-0000000000f1";
const CALLBACK_ID = "0190c0de-0000-7000-8000-0000000000cb";
const CUSTOMER_ID = "0190c0de-0000-7000-8000-0000000000c1";
const REVIEW_ID = "0190c0de-0000-7000-8000-0000000000e1";
const AGENT_ONE = { id: "a-1", full_name: "Agent One" };
const AGENT_TWO = { id: "a-2", full_name: "Agent Two" };
const ADMIN_PERMS = [
  "calls.view_operations",
  "business.view_customers",
  "business.review_data",
  "business.view_sales",
];
const AGENT_PERMS = ["accounts.access_agent_workspace", "calls.handle_calls"];

function user(permissions: string[], language: "ar" | "en" = "en") {
  return {
    id: "u-1",
    email: "staff@example.com",
    full_name: "Staff Member",
    role: permissions.includes("calls.view_operations") ? "super_admin" : "agent",
    preferred_language: language,
    permissions,
    mfa_enabled: true,
    last_login: null,
  };
}

const followUp = {
  id: FOLLOW_UP_ID,
  customer_id: CUSTOMER_ID,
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
  overdue: true,
  created_at: "2026-12-18T10:00:00Z",
  owner: AGENT_ONE,
};
const callback = {
  id: CALLBACK_ID,
  number: "+201000000009",
  status: "reserved",
  source: "missed_call",
  source_call_id: null,
  simulated: false,
  missed_count: 2,
  attempt_count: 1,
  reserved: true,
  reserved_by_me: false,
  reserved_until: "2026-12-18T10:05:00Z",
  created_at: "2026-12-18T08:00:00Z",
  updated_at: "2026-12-18T09:00:00Z",
  reserved_by: AGENT_ONE,
};
const review = {
  id: REVIEW_ID,
  channel_code: "kent_fine_touch",
  reference_type: "customer_account",
  external_id: "acct-1",
  reason: "suspected_test_record",
  status: "open",
  customer_id: null,
  created_at: "2026-12-15T10:00:00Z",
  evidence: null,
  record: null,
  candidate_customers: [],
  related_customers: [],
};

interface Sent {
  method: string;
  path: string;
  params: URLSearchParams;
  body: unknown;
}
type Reply = { status: number; body: unknown };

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
      else if (path === "/api/v1/operations/agents/")
        reply = { status: 200, body: { agents: [AGENT_ONE, AGENT_TWO] } };
      else if (path === "/api/v1/operations/follow-ups/")
        reply = {
          status: 200,
          body: {
            count: 1,
            page: 1,
            page_size: 25,
            results: [followUp],
            counts: { overdue: 1, today: 0, upcoming: 2, all: 3 },
          },
        };
      else if (path.startsWith(`/api/v1/operations/follow-ups/${FOLLOW_UP_ID}/`))
        reply = { status: 200, body: { ...followUp, owner: AGENT_TWO } };
      else if (path === "/api/v1/operations/callbacks/")
        reply = {
          status: 200,
          body: {
            count: 1,
            page: 1,
            page_size: 25,
            results: [callback],
            counts: { open: 0, reserved: 1 },
          },
        };
      else if (path.startsWith(`/api/v1/operations/callbacks/${CALLBACK_ID}/`))
        reply = { status: 200, body: { ...callback, status: "open", reserved_by: null } };
      else if (path === "/api/v1/crm/review/identities/")
        reply = { status: 200, body: { count: 1, page: 1, page_size: 25, results: [review] } };
      else if (path === `/api/v1/crm/review/identities/${REVIEW_ID}/dismiss/`)
        reply = { status: 200, body: { id: REVIEW_ID, status: "dismissed", customer_id: null } };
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

const posts = (sent: Sent[], path: string) =>
  sent.filter((s) => s.method === "POST" && s.path === path);
const lastList = (sent: Sent[]) =>
  sent.filter((s) => s.path === "/api/v1/operations/follow-ups/").at(-1);

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});

describe("follow-ups and callbacks page (Super Admin)", () => {
  it("lists every employee's follow-ups with counts, and keeps filters in the address", async () => {
    const sent = mockApi(user(ADMIN_PERMS));
    const router = renderApp("/operations/follow-ups");
    const table = await screen.findByTestId("supervision-follow-ups");
    const row = within(table).getByTestId("supervision-follow-up-row");
    expect(row).toHaveTextContent("Sample Buyer");
    expect(row).toHaveTextContent("Agent One");
    expect(row).toHaveTextContent("Overdue");
    expect(within(row).getByRole("link", { name: "Sample Buyer" })).toHaveAttribute(
      "href",
      `/crm/customers/${CUSTOMER_ID}`,
    );
    expect(screen.getByTestId("supervision-state-upcoming")).toHaveTextContent("2");
    expect(screen.getByRole("link", { name: "Follow-ups and callbacks" })).toBeInTheDocument();

    await userEvent.click(screen.getByTestId("supervision-state-overdue"));
    await waitFor(() => expect(lastList(sent)?.params.get("state")).toBe("overdue"));
    await userEvent.selectOptions(screen.getByTestId("supervision-owner"), "a-2");
    await waitFor(() => expect(lastList(sent)?.params.get("owner")).toBe("a-2"));
    expect(router.state.location.search).toContain("state=overdue");
    expect(router.state.location.search).toContain("owner=a-2");
  });

  it("reassigns with the owner the screen showed and an optional reason", async () => {
    const sent = mockApi(user(ADMIN_PERMS));
    renderApp("/operations/follow-ups");
    const row = await screen.findByTestId("supervision-follow-up-row");
    await userEvent.click(within(row).getByRole("button", { name: "Reassign" }));
    const form = await screen.findByTestId("supervision-reassign-form");
    const select = within(form).getByRole("combobox");
    // The current owner is not offered.
    expect(within(select).queryByRole("option", { name: "Agent One" })).not.toBeInTheDocument();
    await userEvent.selectOptions(select, "a-2");
    await userEvent.type(within(form).getByRole("textbox"), " On leave ");
    await userEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(posts(sent, `/api/v1/operations/follow-ups/${FOLLOW_UP_ID}/reassign/`)).toHaveLength(
        1,
      ),
    );
    expect(posts(sent, `/api/v1/operations/follow-ups/${FOLLOW_UP_ID}/reassign/`)[0]?.body).toEqual(
      { owner_id: "a-2", expected_owner_id: "a-1", reason: "On leave" },
    );
    await waitFor(() =>
      expect(screen.queryByTestId("supervision-reassign-form")).not.toBeInTheDocument(),
    );
  });

  it("reschedules in Cairo time", async () => {
    const sent = mockApi(user(ADMIN_PERMS));
    renderApp("/operations/follow-ups");
    const row = await screen.findByTestId("supervision-follow-up-row");
    await userEvent.click(within(row).getByRole("button", { name: "Reschedule" }));
    const form = await screen.findByTestId("supervision-schedule-form");
    const input = within(form).getByLabelText("Date and time (Cairo time)");
    expect(input).toHaveValue("2027-01-05T10:30");
    fireEvent.change(input, { target: { value: "2027-07-01T12:00" } });
    await userEvent.click(within(form).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(posts(sent, `/api/v1/operations/follow-ups/${FOLLOW_UP_ID}/schedule/`)).toHaveLength(
        1,
      ),
    );
    expect(posts(sent, `/api/v1/operations/follow-ups/${FOLLOW_UP_ID}/schedule/`)[0]?.body).toEqual(
      { due_at: "2027-07-01T09:00:00.000Z" },
    );
  });

  it("cancels only with a reason", async () => {
    const sent = mockApi(user(ADMIN_PERMS));
    renderApp("/operations/follow-ups");
    const row = await screen.findByTestId("supervision-follow-up-row");
    await userEvent.click(within(row).getByRole("button", { name: "Cancel follow-up" }));
    const form = await screen.findByTestId("supervision-cancel-form");
    const confirm = within(form).getByRole("button", { name: "Confirm cancellation" });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(form).getByRole("textbox"), "Customer asked not to be called");
    await userEvent.click(confirm);
    await waitFor(() =>
      expect(posts(sent, `/api/v1/operations/follow-ups/${FOLLOW_UP_ID}/cancel/`)).toHaveLength(1),
    );
    expect(posts(sent, `/api/v1/operations/follow-ups/${FOLLOW_UP_ID}/cancel/`)[0]?.body).toEqual({
      reason: "Customer asked not to be called",
    });
  });

  it("explains a refusal because someone else changed the follow-up", async () => {
    mockApi(user(ADMIN_PERMS), {
      [`POST /api/v1/operations/follow-ups/${FOLLOW_UP_ID}/reassign/`]: {
        status: 409,
        body: { error: { code: "follow_up_changed", message: "" } },
      },
    });
    renderApp("/operations/follow-ups");
    const row = await screen.findByTestId("supervision-follow-up-row");
    await userEvent.click(within(row).getByRole("button", { name: "Reassign" }));
    const form = await screen.findByTestId("supervision-reassign-form");
    await userEvent.selectOptions(within(form).getByRole("combobox"), "a-2");
    await userEvent.click(within(form).getByRole("button", { name: "Save" }));
    expect(
      await within(form).findByText(/This follow-up was changed by someone else/),
    ).toBeInTheDocument();
  });

  it("returns a reserved callback to the list and cancels one with a reason", async () => {
    const sent = mockApi(user(ADMIN_PERMS));
    renderApp("/operations/follow-ups");
    const row = await screen.findByTestId("supervision-callback-row");
    expect(row).toHaveTextContent("Reserved by Agent One");
    await userEvent.click(within(row).getByRole("button", { name: "Return to list" }));
    await waitFor(() =>
      expect(posts(sent, `/api/v1/operations/callbacks/${CALLBACK_ID}/release/`)).toHaveLength(1),
    );
    await userEvent.click(
      within(await screen.findByTestId("supervision-callback-row")).getByRole("button", {
        name: "Cancel callback",
      }),
    );
    const form = await screen.findByTestId("supervision-callback-cancel-form");
    await userEvent.type(within(form).getByRole("textbox"), "Reached by e-mail");
    await userEvent.click(within(form).getByRole("button", { name: "Confirm cancellation" }));
    await waitFor(() =>
      expect(posts(sent, `/api/v1/operations/callbacks/${CALLBACK_ID}/cancel/`)).toHaveLength(1),
    );
    expect(posts(sent, `/api/v1/operations/callbacks/${CALLBACK_ID}/cancel/`)[0]?.body).toEqual({
      reason: "Reached by e-mail",
    });
  });

  it("is not available to agents", async () => {
    const sent = mockApi(user(AGENT_PERMS));
    renderApp("/operations/follow-ups");
    await waitFor(() =>
      expect(screen.queryByTestId("supervision-follow-ups")).not.toBeInTheDocument(),
    );
    expect(
      screen.queryByRole("link", { name: "Follow-ups and callbacks" }),
    ).not.toBeInTheDocument();
    expect(sent.some((s) => s.path.startsWith("/api/v1/operations/follow-ups"))).toBe(false);
  });

  it("is in Arabic for Arabic users", async () => {
    await i18n.changeLanguage("ar");
    mockApi(user(ADMIN_PERMS, "ar"));
    renderApp("/operations/follow-ups");
    expect(
      await screen.findByRole("heading", { name: "المتابعات ومعاودة الاتصال" }),
    ).toBeInTheDocument();
    const row = await screen.findByTestId("supervision-follow-up-row");
    expect(within(row).getByRole("button", { name: "نقل" })).toBeInTheDocument();
    expect(row).toHaveTextContent("متأخرة");
  });
});

describe("identity review dismissal (reason required)", () => {
  it("asks for the reason and sends it", async () => {
    const sent = mockApi(user(ADMIN_PERMS));
    renderApp("/crm/review/identities");
    await userEvent.click(await screen.findByRole("button", { name: "Dismiss" }));
    expect(posts(sent, `/api/v1/crm/review/identities/${REVIEW_ID}/dismiss/`)).toHaveLength(0);
    const form = await screen.findByTestId("review-dismiss-form");
    const confirm = within(form).getByRole("button", { name: "Confirm" });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(form).getByRole("textbox"), " Duplicate account ");
    await userEvent.click(confirm);
    await waitFor(() =>
      expect(posts(sent, `/api/v1/crm/review/identities/${REVIEW_ID}/dismiss/`)).toHaveLength(1),
    );
    expect(posts(sent, `/api/v1/crm/review/identities/${REVIEW_ID}/dismiss/`)[0]?.body).toEqual({
      mark_test: false,
      reason: "Duplicate account",
    });
  });

  it("asks for the reason when confirming a test record", async () => {
    const sent = mockApi(user(ADMIN_PERMS));
    renderApp("/crm/review/identities");
    await userEvent.click(await screen.findByRole("button", { name: "Confirm as test record" }));
    const form = await screen.findByTestId("review-dismiss-form");
    expect(form).toHaveTextContent("Why is this a test record?");
    await userEvent.type(within(form).getByRole("textbox"), "Staff test order");
    await userEvent.click(within(form).getByRole("button", { name: "Confirm" }));
    await waitFor(() =>
      expect(posts(sent, `/api/v1/crm/review/identities/${REVIEW_ID}/dismiss/`)[0]?.body).toEqual({
        mark_test: true,
        reason: "Staff test order",
      }),
    );
  });
});
