/**
 * Omnichannel privacy: content removed from the timeline, erasure of a person's conversation
 * data (disabled while the organisation's policy does not allow it; the success and refusal
 * paths), the data deletion requests in messaging administration with the privacy and retention
 * facts, and the public status page of a request (found, unknown, Arabic and language switch).
 * All data is fictitious; the server is mocked.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import ar from "../i18n/locales/ar/common.json";
import en from "../i18n/locales/en/common.json";
import i18n from "../i18n";

const CONV = "c0000000-0000-4000-8000-000000000001";
const REQ_1 = "d0000000-0000-4000-8000-000000000001";
const REQ_2 = "d0000000-0000-4000-8000-000000000002";
const API = "/api/v1/messaging";

type Call = { path: string; search: URLSearchParams; method: string; body: unknown };
type Reply = { status: number; body: unknown };

const AGENT = ["messaging.handle_conversations", "business.view_customers"];
const SUPER = [
  "messaging.handle_conversations",
  "messaging.view_all_conversations",
  "messaging.assign_conversations",
  "messaging.manage_channels",
  "messaging.view_marketing",
  "business.view_customers",
];

function mockApi(permissions: string[], extra: (call: Call) => Reply | undefined) {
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
          ? {
              status: 200,
              body: {
                state: "authenticated",
                user: {
                  id: "u-1",
                  email: "person@example.com",
                  full_name: "Agent One",
                  role: permissions === SUPER ? "super_admin" : "agent",
                  preferred_language: "en",
                  permissions,
                  mfa_enabled: permissions === SUPER,
                  last_login: null,
                },
              },
            }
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

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});

function vocabulary(privacy: boolean) {
  return {
    channels: [{ code: "messenger", platform: "facebook" }],
    statuses: ["open", "pending", "closed"],
    sending_available: true,
    ai_available: false,
    can_view_all: privacy,
    can_assign: privacy,
    can_manage_channels: privacy,
    can_view_marketing: false,
  };
}

const DETAIL = {
  id: CONV,
  channel: "messenger",
  account: { id: "a-1", display_name: "Fine Touch Page", platform: "facebook" },
  contact: { display_name: "Mona Adel", username: "", phone_masked: "" },
  customer: null,
  identity_state: "unlinked",
  status: "open",
  thread_owner: "crm",
  assigned_to: { id: "u-1", name: "Agent One" },
  last_message_at: "2026-12-29T08:00:00Z",
  last_message_preview: "",
  awaiting_reply: false,
  waiting_since: null,
  over_target: false,
  window_ends_at: "2099-12-30T08:00:00Z",
  version: 2,
  policy: { can_reply: true, modes: ["reply"], reason: null },
  links: [],
  consent: [],
  candidates: [],
  templates: [],
};

const TIMELINE = {
  items: [
    {
      type: "message",
      id: "m-1",
      at: "2026-12-29T08:00:00Z",
      direction: "inbound",
      kind: "text",
      body: "Is the dining set available?",
      redacted: false,
    },
    {
      type: "message",
      id: "m-2",
      at: "2026-12-29T08:01:00Z",
      direction: "inbound",
      kind: "image",
      body: "",
      media_state: "not_stored",
      redacted: true,
    },
    {
      type: "note",
      id: "n-1",
      at: "2026-12-29T08:02:00Z",
      author: { id: "u-1", name: "Agent One" },
      body: "",
      redacted: true,
    },
  ],
  has_more: false,
};

function request(id: string, status: string, overrides: Record<string, unknown> = {}) {
  return {
    id,
    confirmation_code: id === REQ_1 ? "a1b2c3d4e5f60718293a" : "ffeeddccbbaa99887766",
    status,
    received_at: "2026-12-28T10:00:00Z",
    note: "",
    completed_at: null,
    contacts_erased: 0,
    handled_by: null,
    ...overrides,
  };
}

/** One open conversation; the privacy list answers with `erasure` and the given requests. */
function conversationApi(
  privacy: boolean,
  erasure: boolean,
  more?: (call: Call) => Reply | undefined,
) {
  return (call: Call): Reply | undefined => {
    const custom = more?.(call);
    if (custom) return custom;
    if (call.path === `${API}/vocabulary/`) return { status: 200, body: vocabulary(privacy) };
    if (call.path === `${API}/conversations/`)
      return { status: 200, body: { results: [], count: 0, page: 1, page_size: 25 } };
    if (call.path === `${API}/conversations/${CONV}/`) return { status: 200, body: DETAIL };
    if (call.path === `${API}/conversations/${CONV}/timeline/`)
      return { status: 200, body: TIMELINE };
    if (call.path === `${API}/privacy/deletion-requests/`) {
      const status = call.search.get("status") ?? "";
      const rows = [request(REQ_1, "received"), request(REQ_2, "in_review")].filter(
        (row) => !status || row.status === status,
      );
      return { status: 200, body: { results: rows, count: rows.length, erasure_enabled: erasure } };
    }
    return undefined;
  };
}

describe("Removed content in the timeline", () => {
  it("shows a neutral placeholder instead of removed messages and notes", async () => {
    mockApi(AGENT, conversationApi(false, false));
    renderApp(`/inbox/${CONV}`);
    const timeline = await screen.findByTestId("conversation-timeline");
    expect(await within(timeline).findByTestId("redacted-m-2")).toHaveTextContent(
      en.messaging.timeline.redacted,
    );
    expect(within(timeline).getByTestId("redacted-n-1")).toHaveTextContent(
      en.messaging.timeline.redacted,
    );
    // The removed attachment is not announced, and ordinary messages are unchanged.
    expect(within(timeline).queryByTestId("media-placeholder")).not.toBeInTheDocument();
    expect(within(timeline).getByText("Is the dining set available?")).toBeInTheDocument();
    expect(within(timeline).queryByTestId("redacted-m-1")).not.toBeInTheDocument();
    // Employees without the privacy permissions never see the erasure action.
    expect(screen.queryByTestId("erase-contact-open")).not.toBeInTheDocument();
  });
});

describe("Erasing a person's conversation data", () => {
  it("is shown disabled, with an explanation, while the privacy policy does not allow it", async () => {
    mockApi(SUPER, conversationApi(true, false));
    renderApp(`/inbox/${CONV}`);
    expect(await screen.findByTestId("erase-contact-open")).toBeDisabled();
    expect(screen.getByTestId("erase-contact-disabled")).toHaveTextContent(
      en.messaging.privacy.erase.notEnabled,
    );
  });

  it("erases with a reason and a linked request, after an explicit acknowledgement", async () => {
    const calls = mockApi(
      SUPER,
      conversationApi(true, true, (call) =>
        call.method === "POST" && call.path === `${API}/conversations/${CONV}/erase-contact/`
          ? {
              status: 200,
              body: {
                erased: true,
                counts: {
                  conversations: 2,
                  messages: 14,
                  notes: 1,
                  suggestions: 0,
                  webhook_payloads: 3,
                  automation_payloads: 0,
                },
              },
            }
          : undefined,
      ),
    );
    renderApp(`/inbox/${CONV}`);
    const user = userEvent.setup();
    await user.click(await screen.findByTestId("erase-contact-open"));
    const dialog = await screen.findByTestId("erase-contact-dialog");
    expect(dialog).toHaveTextContent(en.messaging.privacy.erase.permanent);
    expect(dialog).toHaveTextContent(en.messaging.privacy.erase.explanation);
    const submit = within(dialog).getByTestId("erase-contact-dialog-submit");
    expect(submit).toBeDisabled();
    // Only open requests are offered, by received date and confirmation code.
    const select = within(dialog).getByTestId("erase-contact-request");
    expect(within(select).getAllByRole("option")).toHaveLength(3);
    expect(select).toHaveTextContent("a1b2c3d4e5f60718293a");
    await user.type(within(dialog).getByTestId("erase-contact-reason"), "Customer asked by phone");
    await user.selectOptions(select, REQ_1);
    expect(submit).toBeDisabled();
    await user.click(within(dialog).getByTestId("erase-contact-understood"));
    expect(submit).toBeEnabled();
    const timelineLoads = calls.filter((c) => c.path.endsWith("/timeline/")).length;
    await user.click(submit);
    await waitFor(() =>
      expect(
        calls.find((c) => c.method === "POST" && c.path.endsWith("/erase-contact/"))?.body,
      ).toEqual({ reason: "Customer asked by phone", deletion_request_id: REQ_1 }),
    );
    expect(await screen.findByTestId("erase-contact-done")).toHaveTextContent("14");
    expect(screen.queryByTestId("erase-contact-dialog")).not.toBeInTheDocument();
    // The conversation and its timeline are reloaded.
    await waitFor(() =>
      expect(calls.filter((c) => c.path.endsWith("/timeline/")).length).toBeGreaterThan(
        timelineLoads,
      ),
    );
  });

  it("explains a refusal in business language", async () => {
    mockApi(
      SUPER,
      conversationApi(true, true, (call) =>
        call.method === "POST" && call.path.endsWith("/erase-contact/")
          ? { status: 409, body: { error: { code: "already_erased", message: "x" } } }
          : undefined,
      ),
    );
    renderApp(`/inbox/${CONV}`);
    const user = userEvent.setup();
    await user.click(await screen.findByTestId("erase-contact-open"));
    const dialog = await screen.findByTestId("erase-contact-dialog");
    await user.type(within(dialog).getByTestId("erase-contact-reason"), "Duplicate request");
    await user.click(within(dialog).getByTestId("erase-contact-understood"));
    await user.click(within(dialog).getByTestId("erase-contact-dialog-submit"));
    expect(
      await within(dialog).findByText(en.messaging.privacy.errors.already_erased),
    ).toBeInTheDocument();
  });
});

describe("Data deletion requests in messaging administration", () => {
  it("marks a request in review and completes another with a required note", async () => {
    const calls = mockApi(
      SUPER,
      conversationApi(true, false, (call) =>
        call.method === "POST" && call.path.startsWith(`${API}/privacy/deletion-requests/`)
          ? { status: 200, body: request(REQ_1, "in_review") }
          : undefined,
      ),
    );
    renderApp("/operations/messaging?tab=privacy");
    const table = await screen.findByTestId("deletion-table");
    expect(screen.getByTestId("deletion-erasure-state")).toHaveTextContent(
      en.messaging.privacy.requests.erasureOff,
    );
    expect(within(table).getByTestId(`deletion-${REQ_1}`)).toHaveTextContent("Received");
    expect(within(table).getByTestId(`deletion-${REQ_2}`)).toHaveTextContent("In review");
    // Only a received request can be put in review.
    expect(screen.queryByTestId(`deletion-review-${REQ_2}`)).not.toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByTestId(`deletion-review-${REQ_1}`));
    await waitFor(() =>
      expect(
        calls.find(
          (c) =>
            c.method === "POST" && c.path === `${API}/privacy/deletion-requests/${REQ_1}/status/`,
        )?.body,
      ).toEqual({ status: "in_review" }),
    );

    await user.click(screen.getByTestId(`deletion-complete-${REQ_2}`));
    const dialog = await screen.findByTestId("deletion-complete-dialog");
    const submit = within(dialog).getByTestId("deletion-complete-dialog-submit");
    expect(submit).toBeDisabled();
    await user.type(
      within(dialog).getByTestId("deletion-complete-note"),
      "No data held for this person",
    );
    await user.click(submit);
    await waitFor(() =>
      expect(
        calls.find(
          (c) =>
            c.method === "POST" && c.path === `${API}/privacy/deletion-requests/${REQ_2}/status/`,
        )?.body,
      ).toEqual({ status: "completed", note: "No data held for this person" }),
    );
    expect(
      await screen.findByText(en.messaging.privacy.requests.completedDone),
    ).toBeInTheDocument();

    // The status filter is sent to the server.
    await user.selectOptions(screen.getByTestId("deletion-filter"), "completed");
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.path === `${API}/privacy/deletion-requests/` &&
            c.search.get("status") === "completed",
        ),
      ).toBe(true),
    );
  });

  it("hides the requests from channel managers who do not see every conversation", async () => {
    mockApi(SUPER, conversationApi(false, false));
    renderApp("/operations/messaging?tab=privacy");
    expect(await screen.findByTestId("admin-tab-accounts")).toHaveAttribute(
      "aria-selected",
      "true",
    );
    expect(screen.queryByTestId("admin-tab-privacy")).not.toBeInTheDocument();
    expect(screen.queryByTestId("deletion-requests")).not.toBeInTheDocument();
  });

  it("shows activation, erasure and retention facts in the connection health", async () => {
    mockApi(SUPER, (call) =>
      call.path === `${API}/health/`
        ? {
            status: 200,
            body: {
              global: {
                provider: "disabled",
                webhooks_enabled: false,
                app_secret_configured: true,
                verify_token_configured: true,
                live_sending: false,
                ai_engine: "disabled",
                automation_inbound_configured: false,
                automation_outbox_configured: false,
                activation_approved: false,
                erasure_enabled: false,
                message_retention_days: 0,
                raw_payload_retention_days: 30,
              },
              events: { events_24h: 0, failed: 0, pending_retries: 0, ignored_24h: 0 },
              accounts: [],
            },
          }
        : call.path === `${API}/webhook-events/`
          ? { status: 200, body: { results: [], count: 0, page: 1, page_size: 25 } }
          : call.path === `${API}/vocabulary/`
            ? { status: 200, body: vocabulary(true) }
            : undefined,
    );
    renderApp("/operations/messaging?tab=health");
    expect(await screen.findByTestId("health-activation")).toHaveTextContent(en.common.no);
    expect(screen.getByTestId("health-erasure")).toHaveTextContent(en.common.no);
    expect(screen.getByTestId("health-message-retention")).toHaveTextContent(
      en.messaging.admin.health.retentionUndecided,
    );
    expect(screen.getByTestId("health-payload-retention")).toHaveTextContent("30 days");
  });
});

describe("Public status of a data deletion request", () => {
  it("shows the request's status and dates without signing in", async () => {
    const calls = mockApi([], (call) =>
      call.path === `${API}/data-deletion/a1b2c3d4e5f60718293a/`
        ? {
            status: 200,
            body: {
              confirmation_code: "a1b2c3d4e5f60718293a",
              status: "completed",
              received_at: "2026-12-28T10:00:00Z",
              completed_at: "2026-12-29T09:00:00Z",
            },
          }
        : undefined,
    );
    const router = renderApp("/data-deletion/a1b2c3d4e5f60718293a");
    expect(await screen.findByTestId("data-deletion-status")).toHaveTextContent("Completed");
    expect(screen.getByTestId("data-deletion-code")).toHaveTextContent("a1b2c3d4e5f60718293a");
    expect(screen.getByTestId("data-deletion-message")).toHaveTextContent(
      en.messaging.privacy.public.message.completed,
    );
    expect(screen.getByText(en.messaging.privacy.public.completed)).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/data-deletion/a1b2c3d4e5f60718293a");
    // No sign-in is needed: the session is never asked for.
    expect(calls.some((c) => c.path === "/api/v1/auth/session/")).toBe(false);

    // The language can be switched as on the sign-in page.
    await userEvent.setup().click(screen.getByRole("radio", { name: "العربية" }));
    expect(await screen.findByText(ar.messaging.privacy.public.title)).toBeInTheDocument();
    expect(screen.getByTestId("data-deletion-status")).toHaveTextContent(
      ar.messaging.privacy.state.completed,
    );
  });

  it("explains when the confirmation code is unknown", async () => {
    mockApi([], () => undefined);
    renderApp("/data-deletion/0000000000");
    expect(await screen.findByTestId("data-deletion-unknown")).toHaveTextContent(
      en.messaging.privacy.public.unknown,
    );
  });

  it("renders in Arabic", async () => {
    await i18n.changeLanguage("ar");
    mockApi([], (call) =>
      call.path.startsWith(`${API}/data-deletion/`)
        ? {
            status: 200,
            body: {
              confirmation_code: "ffeeddccbbaa99887766",
              status: "in_review",
              received_at: "2026-12-28T10:00:00Z",
              completed_at: null,
            },
          }
        : undefined,
    );
    renderApp("/data-deletion/ffeeddccbbaa99887766");
    expect(await screen.findByText(ar.messaging.privacy.public.title)).toBeInTheDocument();
    expect(await screen.findByTestId("data-deletion-status")).toHaveTextContent(
      ar.messaging.privacy.state.in_review,
    );
    expect(screen.getByTestId("data-deletion-message")).toHaveTextContent(
      ar.messaging.privacy.public.message.in_review,
    );
  });
});
