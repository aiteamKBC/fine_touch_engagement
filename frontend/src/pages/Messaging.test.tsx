/**
 * Unified inbox (omnichannel CRM): navigation by permission, the conversation list and an open
 * conversation, the composer (plain-language reasons when a reply is not possible, approved
 * templates with values, the Instagram byte counter), creating a customer whose phone number
 * already has an owner (offered as a link instead), channel health with reprocessing, the lead
 * ads queue and campaign table, the Customer 360 conversations section, My work and Team
 * workload. All data is fictitious; the server is mocked.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import { CustomerConversations } from "../features/messaging/components";
import ar from "../i18n/locales/ar/common.json";
import en from "../i18n/locales/en/common.json";
import i18n from "../i18n";

const CONV = "c0000000-0000-4000-8000-000000000001";
const CONV_2 = "c0000000-0000-4000-8000-000000000002";
const CUSTOMER = "44444444-4444-4444-8444-444444444444";
const OWNER = "99999999-9999-4999-8999-999999999999";
const API = "/api/v1/messaging";

type Call = { path: string; search: URLSearchParams; method: string; body: unknown };
type Reply = { status: number; body: unknown };

function sessionUser(permissions: string[], role = "agent") {
  return {
    id: "u-1",
    email: "person@example.com",
    full_name: "Agent One",
    role,
    preferred_language: "en",
    permissions,
    mfa_enabled: role === "super_admin",
    last_login: null,
  };
}

function mockApi(permissions: string[], extra: (call: Call) => Reply | undefined, role?: string) {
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
          ? { status: 200, body: { state: "authenticated", user: sessionUser(permissions, role) } }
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

const AGENT = ["messaging.handle_conversations", "business.view_customers"];
const SUPER = [
  "messaging.handle_conversations",
  "messaging.view_all_conversations",
  "messaging.assign_conversations",
  "messaging.manage_channels",
  "messaging.view_marketing",
  "calls.view_operations",
  "business.view_customers",
];

function vocabulary(overrides: Record<string, unknown> = {}) {
  return {
    channels: [
      { code: "messenger", platform: "facebook" },
      { code: "instagram_dm", platform: "instagram" },
      { code: "whatsapp", platform: "whatsapp" },
    ],
    statuses: ["open", "pending", "closed"],
    modes: ["reply", "human_agent", "template", "comment_reply", "private_reply"],
    consent_purposes: ["service_messages", "order_updates", "marketing"],
    link_kinds: ["opportunity", "quotation", "reservation", "order", "case"],
    lead_states: [],
    limits: {
      messenger: { max: 2000, unit: "chars" },
      instagram_dm: { max: 1000, unit: "bytes" },
      whatsapp: { max: 4096, unit: "chars" },
    },
    first_response_target_minutes: 15,
    sending_available: true,
    ai_available: false,
    can_view_all: false,
    can_assign: false,
    can_manage_channels: false,
    can_view_marketing: false,
    ...overrides,
  };
}

function row(overrides: Record<string, unknown> = {}) {
  return {
    id: CONV,
    channel: "whatsapp",
    account: { id: "a-1", display_name: "Fine Touch WhatsApp", platform: "whatsapp" },
    contact: { display_name: "Mona Adel", username: "", phone_masked: "+20 10•• ••• 123" },
    customer: null,
    identity_state: "unlinked",
    status: "open",
    thread_owner: "crm",
    assigned_to: { id: "u-1", name: "Agent One" },
    last_message_at: "2026-12-29T08:00:00Z",
    last_message_preview: "Is the dining set available?",
    awaiting_reply: true,
    waiting_since: "2026-12-29T08:00:00Z",
    over_target: false,
    window_ends_at: "2099-12-30T08:00:00Z",
    version: 3,
    ...overrides,
  };
}

function detail(overrides: Record<string, unknown> = {}, policy: Record<string, unknown> = {}) {
  return {
    ...row(),
    post_permalink: null,
    cycle: 1,
    cycle_opened_at: "2026-12-29T08:00:00Z",
    first_response_at: null,
    referral: null,
    policy: {
      can_reply: true,
      modes: ["reply"],
      window_ends_at: "2099-12-30T08:00:00Z",
      reason: null,
      max_length: 4096,
      length_unit: "chars",
      private_reply_available: false,
      private_reply_deadline: null,
      needs_template: false,
      ...policy,
    },
    links: [],
    consent: [],
    candidates: [],
    templates: [],
    ...overrides,
  };
}

const TIMELINE = {
  items: [
    {
      type: "message",
      id: "m-1",
      at: "2026-12-29T08:00:00Z",
      direction: "inbound",
      kind: "text",
      body: "Is the dining set available?",
      sender: null,
      automation: false,
      mode: "",
      delivery_status: "",
      error_code: "",
      media_state: "none",
      media_mime: "",
      media_caption: "",
      reply_to_id: null,
      private_reply: false,
      observed_in_standby: false,
    },
    {
      type: "message",
      id: "m-2",
      at: "2026-12-29T08:01:00Z",
      direction: "inbound",
      kind: "image",
      body: "",
      sender: null,
      automation: false,
      mode: "",
      delivery_status: "",
      error_code: "",
      media_state: "not_stored",
      media_mime: "image/jpeg",
      media_caption: "",
      reply_to_id: null,
      private_reply: false,
      observed_in_standby: false,
    },
    {
      type: "note",
      id: "n-1",
      at: "2026-12-29T08:02:00Z",
      author: { id: "u-1", name: "Agent One" },
      body: "Customer prefers evening delivery.",
    },
  ],
  has_more: false,
};

/** The messaging endpoints of one open conversation (the detail can be replaced per test). */
function inboxApi(conversation: Record<string, unknown>, more?: (call: Call) => Reply | undefined) {
  return (call: Call): Reply | undefined => {
    const custom = more?.(call);
    if (custom) return custom;
    if (call.path === `${API}/vocabulary/`) return { status: 200, body: vocabulary() };
    if (call.path === `${API}/conversations/`)
      return {
        status: 200,
        body: {
          results: [row(), row({ id: CONV_2, channel: "messenger", awaiting_reply: false })],
          count: 2,
          page: 1,
          page_size: 25,
        },
      };
    if (call.path === `${API}/conversations/${String(conversation.id)}/`)
      return { status: 200, body: conversation };
    if (call.path === `${API}/conversations/${String(conversation.id)}/timeline/`)
      return { status: 200, body: TIMELINE };
    return undefined;
  };
}

describe("Navigation", () => {
  it("offers the inbox to employees who handle conversations, and nothing they cannot use", async () => {
    mockApi(AGENT, (call) =>
      call.path === "/api/v1/crm/my-work/"
        ? {
            status: 200,
            body: {
              generated_at: "2026-12-29T08:00:00Z",
              telephony: null,
              follow_ups: null,
              callbacks: null,
              sales: null,
              payments: null,
              cases: null,
              finance: null,
              review: null,
              team: null,
              conversations: { open: 4, awaiting_reply: 2, over_target: 1 },
            },
          }
        : undefined,
    );
    renderApp("/work");
    expect(await screen.findByTestId("nav-inbox")).toHaveAttribute("href", "/inbox");
    expect(screen.queryByTestId("nav-marketing")).not.toBeInTheDocument();
    expect(screen.queryByTestId("nav-social-dashboard")).not.toBeInTheDocument();
    expect(screen.queryByTestId("nav-messaging-admin")).not.toBeInTheDocument();
    // My work: the conversations card opens the inbox filtered to conversations awaiting a reply.
    const awaiting = await screen.findByTestId("work-conversations-awaiting");
    expect(awaiting).toHaveTextContent("2");
    expect(awaiting).toHaveAttribute("href", "/inbox?awaiting=1");
    expect(screen.getByTestId("work-conversations-over-target")).toHaveTextContent("1");
  });

  it("shows marketing, the dashboard and channel administration to permitted employees", async () => {
    mockApi(SUPER, () => undefined, "super_admin");
    renderApp("/account");
    expect(await screen.findByTestId("nav-inbox")).toBeInTheDocument();
    expect(screen.getByTestId("nav-marketing")).toHaveAttribute("href", "/crm/marketing");
    // Digital Channels: the overview (which opens the response performance dashboard) and one
    // page per platform; channel administration stays in Administration.
    expect(screen.getByTestId("nav-channel-overview")).toHaveAttribute("href", "/channels");
    expect(screen.getByTestId("nav-channel-whatsapp")).toHaveAttribute(
      "href",
      "/channels/whatsapp",
    );
    expect(screen.getByTestId("nav-group-digital")).toContainElement(
      screen.getByTestId("nav-inbox"),
    );
    expect(screen.getByTestId("nav-group-administration")).toContainElement(
      screen.getByTestId("nav-messaging-admin"),
    );
    expect(screen.getByTestId("nav-messaging-admin")).toHaveAttribute(
      "href",
      "/operations/messaging",
    );
  });

  it("keeps employees without inbox access out of the inbox", async () => {
    mockApi(["business.view_customers"], () => undefined);
    const router = renderApp("/inbox");
    await waitFor(() => expect(router.state.location.pathname).not.toBe("/inbox"));
  });
});

describe("Inbox list and conversation", () => {
  it("lists conversations with tabs by permission and keeps filters in the address", async () => {
    const calls = mockApi(AGENT, inboxApi(detail()));
    const router = renderApp("/inbox");
    const list = await screen.findByTestId("inbox-list");
    expect(within(list).getAllByRole("link")).toHaveLength(2);
    expect(within(list).getByTestId(`inbox-row-${CONV}`)).toHaveTextContent("Mona Adel");
    expect(within(list).getByTestId(`inbox-row-${CONV}`)).toHaveTextContent("Awaiting reply");
    // Agents: their own and closed conversations only.
    expect(screen.getByTestId("inbox-tab-mine")).toHaveAttribute("aria-selected", "true");
    expect(screen.getByTestId("inbox-tab-closed")).toBeInTheDocument();
    expect(screen.queryByTestId("inbox-tab-unassigned")).not.toBeInTheDocument();
    expect(screen.queryByTestId("inbox-tab-all")).not.toBeInTheDocument();
    expect(
      calls.some((c) => c.path === `${API}/conversations/` && c.search.get("view") === "mine"),
    ).toBe(true);

    const user = userEvent.setup();
    await user.click(screen.getByTestId("inbox-chip-whatsapp"));
    await waitFor(() => expect(router.state.location.search).toContain("channel=whatsapp"));
    await waitFor(() =>
      expect(
        calls.some(
          (c) => c.path === `${API}/conversations/` && c.search.get("channel") === "whatsapp",
        ),
      ).toBe(true),
    );
    await user.click(screen.getByTestId("inbox-awaiting"));
    await waitFor(() => expect(router.state.location.search).toContain("awaiting=1"));
  });

  it("opens a conversation with its header, timeline, notes and attachment placeholders", async () => {
    mockApi(AGENT, inboxApi(detail()));
    const router = renderApp("/inbox");
    const user = userEvent.setup();
    await user.click(await screen.findByTestId(`inbox-row-${CONV}`));
    await waitFor(() => expect(router.state.location.pathname).toBe(`/inbox/${CONV}`));
    expect(await screen.findByTestId("conversation-name")).toHaveTextContent("Mona Adel");
    expect(screen.getByTestId("conversation-assignee")).toHaveTextContent("Agent One");
    expect(await screen.findByTestId("timeline-message-m-1")).toHaveTextContent(
      "Is the dining set available?",
    );
    expect(screen.getByTestId("media-placeholder")).toHaveTextContent("Attachment not stored");
    expect(screen.getByTestId("timeline-note-n-1")).toHaveTextContent("evening delivery");
    // The Sales Workspace handoff carries the customer channel and the conversation.
    await user.click(screen.getByTestId("panel-tab-actions"));
    expect(screen.queryByTestId("open-workspace")).not.toBeInTheDocument(); // no workspace access
  });

  it("shows names and business terms only, each fact once (browser validation fixes)", async () => {
    const timeline = {
      items: [
        {
          type: "event",
          id: "e-1",
          at: "2026-12-29T08:00:00Z",
          kind: "assigned",
          actor: { id: "u-9", name: "Samir Admin" },
          from_value: "",
          to_value: "01a2c241-9f4b-7580-9ce2-72251e252b26",
          from_name: "",
          to_name: "Amal Agent",
          reason: "automatic",
          seconds: null,
        },
        {
          type: "message",
          id: "m-9",
          at: "2026-12-29T08:03:00Z",
          direction: "outbound",
          kind: "template",
          body: "Your order is ready",
          sender: { id: "u-1", name: "Agent One" },
          automation: false,
          mode: "template",
          delivery_status: "sent",
          error_code: "",
          media_state: "none",
          media_mime: "",
          media_caption: "",
          reply_to_id: null,
          private_reply: false,
          observed_in_standby: false,
        },
      ],
      has_more: false,
    };
    mockApi(
      AGENT,
      inboxApi(detail(), (call) => {
        if (call.path === `${API}/conversations/`)
          return {
            status: 200,
            body: {
              results: [row({ last_message_preview: "[story_mention]" })],
              count: 1,
              page: 1,
              page_size: 25,
            },
          };
        if (call.path === `${API}/conversations/${CONV}/timeline/`)
          return { status: 200, body: timeline };
        return undefined;
      }),
    );
    renderApp(`/inbox/${CONV}`);
    // D1: the employee's name and a translated reason, never the stored id or code.
    const event = await screen.findByTestId("timeline-event-e-1");
    expect(event).toHaveTextContent("Amal Agent");
    expect(event).toHaveTextContent(en.messaging.eventReasons.automatic);
    expect(event).not.toHaveTextContent("01a2c241");
    // D12: "Approved template" is not followed by "Template message".
    const sent = screen.getByTestId("timeline-message-m-9");
    expect(sent).toHaveTextContent(en.messaging.modes.template);
    expect(sent).not.toHaveTextContent(en.messaging.kinds.template);
    // D3: the list preview names the kind in words.
    expect(screen.getByTestId(`inbox-row-${CONV}`)).toHaveTextContent(
      en.messaging.kinds.story_mention,
    );
    expect(screen.getByTestId(`inbox-row-${CONV}`)).not.toHaveTextContent("[story_mention]");
    // D4: WhatsApp has no hand-back to the automated assistant.
    const user = userEvent.setup();
    await user.click(screen.getByTestId("panel-tab-actions"));
    expect(screen.queryByTestId("action-release")).not.toBeInTheDocument();
  });

  it("links the enquiry only for those who may open it", async () => {
    const links = [
      { kind: "opportunity", object_id: "o-1", label: "Wardrobe enquiry", created_at: null },
    ];
    mockApi(AGENT, inboxApi(detail({ links })));
    renderApp(`/inbox/${CONV}`);
    const user = userEvent.setup();
    await user.click(await screen.findByTestId("panel-tab-links"));
    const panel = screen.getByTestId("panel-links");
    expect(panel).toHaveTextContent("Wardrobe enquiry");
    expect(within(panel).queryByRole("button")).not.toBeInTheDocument();
    expect(within(panel).queryByRole("link")).not.toBeInTheDocument();
  });

  it("hands over to the Sales Workspace with customer, channel and conversation", async () => {
    mockApi(
      [...AGENT, "orders.manage_orders"],
      inboxApi(detail({ customer: { id: CUSTOMER, full_name: "Mona Adel" } })),
    );
    renderApp(`/inbox/${CONV}`);
    const user = userEvent.setup();
    await user.click(await screen.findByTestId("panel-tab-actions"));
    const link = screen.getByTestId("open-workspace");
    const url = new URL(link.getAttribute("href") ?? "", "http://test");
    expect(url.pathname).toBe("/crm/workspace");
    expect(url.searchParams.get("customer")).toBe(CUSTOMER);
    expect(url.searchParams.get("channel")).toBe("whatsapp");
    expect(url.searchParams.get("conversation")).toBe(CONV);
  });
});

describe("Composer", () => {
  it("explains in plain language why a reply is not possible", async () => {
    mockApi(AGENT, inboxApi(detail({}, { can_reply: false, modes: [], reason: "window_expired" })));
    renderApp(`/inbox/${CONV}`);
    expect(await screen.findByTestId("composer-disabled-reason")).toHaveTextContent(
      en.messaging.reasons.window_expired,
    );
    expect(screen.queryByTestId("composer-send")).not.toBeInTheDocument();
  });

  it("has a business-language reason for every reply rule, in both languages", () => {
    const codes = [
      "sending_unavailable",
      "thread_owned_by_other_app",
      "conversation_closed",
      "window_expired",
      "human_agent_tag_not_approved",
      "template_required",
      "consent_required",
      "private_reply_used",
      "private_reply_expired",
      "text_too_long",
      "no_inbound_yet",
    ];
    const enReasons = en.messaging.reasons as Record<string, string>;
    const arReasons = ar.messaging.reasons as Record<string, string>;
    for (const code of codes) {
      expect(enReasons[code]).toBeTruthy();
      expect(arReasons[code]).toBeTruthy();
      expect(enReasons[code]).not.toMatch(/_/);
    }
  });

  it("offers no take-over on WhatsApp, where the platform has no handover", async () => {
    mockApi(
      AGENT,
      inboxApi(
        detail(
          { thread_owner: "other_app" },
          { can_reply: false, modes: [], reason: "thread_owned_by_other_app" },
        ),
      ),
    );
    renderApp(`/inbox/${CONV}`);
    expect(await screen.findByTestId("thread-owner-no-takeover")).toHaveTextContent(
      en.messaging.conversation.automatedNoTakeover,
    );
    expect(screen.queryByTestId("take-over")).not.toBeInTheDocument();
  });

  it("shows the automated-assistant banner and offers to take over", async () => {
    const calls = mockApi(
      AGENT,
      inboxApi(
        detail(
          { thread_owner: "other_app", channel: "messenger" },
          { can_reply: false, modes: [], reason: "thread_owned_by_other_app" },
        ),
        (call) =>
          call.method === "POST" && call.path === `${API}/conversations/${CONV}/take-over/`
            ? { status: 200, body: {} }
            : undefined,
      ),
    );
    renderApp(`/inbox/${CONV}`);
    expect(await screen.findByTestId("thread-owner-banner")).toBeInTheDocument();
    expect(screen.getByTestId("composer-disabled-reason")).toHaveTextContent(
      en.messaging.reasons.thread_owned_by_other_app,
    );
    await userEvent.setup().click(screen.getByTestId("take-over"));
    await waitFor(() =>
      expect(calls.some((c) => c.method === "POST" && c.path.endsWith("/take-over/"))).toBe(true),
    );
  });

  it("sends an approved template with its values when only a template is allowed", async () => {
    const calls = mockApi(
      AGENT,
      inboxApi(
        detail(
          {
            templates: [
              {
                id: "t-1",
                name: "order_ready",
                language: "en",
                category: "utility",
                parameter_count: 2,
                body_preview: "Hello {{1}}, your order {{2}} is ready.",
              },
            ],
          },
          {
            can_reply: true,
            modes: ["template"],
            needs_template: true,
            reason: "template_required",
          },
        ),
        (call) =>
          call.method === "POST" && call.path === `${API}/conversations/${CONV}/messages/`
            ? { status: 201, body: { id: "m-9" } }
            : undefined,
      ),
    );
    renderApp(`/inbox/${CONV}`);
    expect(await screen.findByTestId("composer-policy-note")).toHaveTextContent(
      en.messaging.reasons.template_required,
    );
    expect(screen.getByTestId("composer-single-mode")).toHaveTextContent("Approved template");
    const user = userEvent.setup();
    await user.selectOptions(screen.getByTestId("template-select"), "t-1");
    expect(screen.getByTestId("composer-send")).toBeDisabled();
    await user.type(screen.getByTestId("template-param-1"), "Mona");
    await user.type(screen.getByTestId("template-param-2"), "SO-1042");
    expect(screen.getByTestId("template-preview")).toHaveTextContent(
      "Hello Mona, your order SO-1042 is ready.",
    );
    await user.click(screen.getByTestId("composer-send"));
    await waitFor(() => {
      const sent = calls.find((c) => c.method === "POST" && c.path.endsWith("/messages/"));
      expect(sent?.body).toMatchObject({
        mode: "template",
        template_id: "t-1",
        template_params: ["Mona", "SO-1042"],
      });
      expect(typeof (sent?.body as { request_key?: unknown }).request_key).toBe("string");
    });
  });

  it("counts Instagram messages in bytes and refuses text over the limit", async () => {
    const calls = mockApi(
      AGENT,
      inboxApi(
        detail(
          {
            channel: "instagram_dm",
            account: { id: "a-2", display_name: "IG", platform: "instagram" },
          },
          { modes: ["reply"], max_length: 1000, length_unit: "bytes" },
        ),
      ),
    );
    renderApp(`/inbox/${CONV}`);
    const body = await screen.findByTestId("composer-body");
    fireEvent.change(body, { target: { value: "مرحبا" } });
    // Five Arabic letters are ten bytes.
    expect(screen.getByTestId("composer-counter")).toHaveTextContent("10 / 1,000 bytes");
    expect(screen.getByTestId("composer-send")).toBeEnabled();
    fireEvent.change(body, { target: { value: "م".repeat(501) } });
    expect(screen.getByTestId("composer-counter")).toHaveTextContent("1,002 / 1,000 bytes");
    expect(screen.getByTestId("composer-too-long")).toHaveTextContent(
      en.messaging.reasons.text_too_long,
    );
    expect(screen.getByTestId("composer-send")).toBeDisabled();
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("shows the server's refusal reason in business language", async () => {
    mockApi(
      AGENT,
      inboxApi(detail(), (call) =>
        call.method === "POST" && call.path.endsWith("/messages/")
          ? {
              status: 409,
              body: { error: { code: "consent_required", message: "consent_required" } },
            }
          : undefined,
      ),
    );
    renderApp(`/inbox/${CONV}`);
    const body = await screen.findByTestId("composer-body");
    fireEvent.change(body, { target: { value: "New offers this week" } });
    await userEvent.setup().click(screen.getByTestId("composer-send"));
    expect(await screen.findByTestId("composer-refusal")).toHaveTextContent(
      en.messaging.reasons.consent_required,
    );
  });
});

describe("Customer link", () => {
  it("offers to link the existing customer when the phone number already has an owner", async () => {
    const calls = mockApi(
      AGENT,
      inboxApi(detail(), (call) => {
        if (call.method === "POST" && call.path.endsWith("/create-customer/"))
          return {
            status: 409,
            body: {
              error: {
                code: "phone_has_owner",
                message: "phone_has_owner",
                fields: { phone: ["has_owner"] },
                existing_customer_id: OWNER,
              },
            },
          };
        if (call.method === "POST" && call.path.endsWith("/link-customer/"))
          return { status: 200, body: row({ customer: { id: OWNER, full_name: "Mona" } }) };
        return undefined;
      }),
    );
    renderApp(`/inbox/${CONV}`);
    const user = userEvent.setup();
    await user.click(await screen.findByTestId("create-customer-open"));
    const name = screen.getByTestId("create-customer-name");
    expect(name).toHaveValue("Mona Adel");
    await user.type(screen.getByTestId("create-customer-phone"), "01001234567");
    await user.click(screen.getByTestId("create-customer-submit"));
    const conflict = await screen.findByTestId("phone-has-owner");
    expect(conflict).toHaveTextContent(en.messaging.panel.phoneHasOwner);
    const created = calls.find((c) => c.path.endsWith("/create-customer/"));
    expect(created?.body).toMatchObject({ full_name: "Mona Adel", phone: "01001234567" });
    await user.click(screen.getByTestId("link-phone-owner"));
    await waitFor(() => {
      const linked = calls.find((c) => c.path.endsWith("/link-customer/"));
      expect(linked?.body).toEqual({ customer_id: OWNER, version: 3 });
    });
  });

  it("links a suggested customer with the conversation's version", async () => {
    const calls = mockApi(
      AGENT,
      inboxApi(
        detail({
          candidates: [{ customer_id: CUSTOMER, full_name: "Mona Adel", reason: "phone_match" }],
        }),
        (call) =>
          call.method === "POST" && call.path.endsWith("/link-customer/")
            ? { status: 200, body: {} }
            : undefined,
      ),
    );
    renderApp(`/inbox/${CONV}`);
    const candidates = await screen.findByTestId("panel-candidates");
    expect(candidates).toHaveTextContent("Same phone number");
    await userEvent.setup().click(screen.getByTestId(`link-candidate-${CUSTOMER}`));
    await waitFor(() =>
      expect(calls.find((c) => c.path.endsWith("/link-customer/"))?.body).toEqual({
        customer_id: CUSTOMER,
        version: 3,
      }),
    );
  });
});

describe("Messaging administration", () => {
  it("shows connection health and processes a failed item again", async () => {
    const calls = mockApi(
      SUPER,
      (call) => {
        if (call.path === `${API}/health/`)
          return {
            status: 200,
            body: {
              global: {
                provider: "disabled",
                webhooks_enabled: false,
                secrets_configured: false,
                live_sending: false,
                ai_engine: "disabled",
                automation_configured: false,
              },
              events: { events_24h: 12, failed: 2, pending_retries: 1, ignored_24h: 0 },
              accounts: [
                {
                  id: "a-1",
                  display_name: "Fine Touch Page",
                  platform: "facebook",
                  status: "active",
                  receive_enabled: true,
                  sending_enabled: false,
                  token_configured: false,
                  last_event_at: null,
                  health_state: "failing",
                  outbound_failed_24h: 0,
                  leads_waiting: 0,
                },
              ],
            },
          };
        if (call.path === `${API}/webhook-events/`)
          return {
            status: 200,
            body: {
              results: [
                {
                  id: "e-1",
                  source: "meta",
                  object_type: "page",
                  received_at: "2026-12-29T07:00:00Z",
                  status: "failed",
                  attempts: 6,
                  last_error: "unknown_account",
                  next_attempt_at: null,
                  processed_at: null,
                  item_count: 1,
                },
              ],
              count: 1,
              page: 1,
              page_size: 25,
            },
          };
        if (call.method === "POST" && call.path === `${API}/webhook-events/e-1/reprocess/`)
          return { status: 200, body: { id: "e-1", status: "received" } };
        return undefined;
      },
      "super_admin",
    );
    renderApp("/operations/messaging?tab=health");
    expect(await screen.findByTestId("health-service")).toHaveTextContent("Not connected");
    expect(screen.getByTestId("health-sending")).toHaveTextContent("Off");
    expect(await screen.findByTestId("health-accounts")).toHaveTextContent("Problems");
    expect(screen.getByTestId("health-events-24h")).toHaveTextContent("12");
    expect(screen.getByTestId("health-events-failed")).toHaveTextContent("2");
    // The call operations tabs do not belong on this page.
    expect(screen.queryByTestId("operations-tabs")).not.toBeInTheDocument();
    expect(
      calls.some((c) => c.path === `${API}/webhook-events/` && c.search.get("status") === "failed"),
    ).toBe(true);
    await userEvent.setup().click(await screen.findByTestId("reprocess-e-1"));
    await waitFor(() =>
      expect(
        calls.some((c) => c.method === "POST" && c.path === `${API}/webhook-events/e-1/reprocess/`),
      ).toBe(true),
    );
    expect(await screen.findByText(en.messaging.admin.health.reprocessed)).toBeInTheDocument();
  });

  it("lists channel accounts without ever showing access keys", async () => {
    mockApi(
      SUPER,
      (call) =>
        call.path === `${API}/channel-accounts/`
          ? {
              status: 200,
              body: [
                {
                  id: "a-1",
                  platform: "whatsapp",
                  external_id: "1029384756",
                  business_account_id: "",
                  display_name: "Showroom WhatsApp",
                  status: "disabled",
                  receive_enabled: false,
                  sending_enabled: true,
                  effective_sending: false,
                  credential_ref: "SHOWROOM",
                  token_configured: true,
                  last_event_at: null,
                  last_error_at: null,
                  last_error_code: "",
                  health_state: "unknown",
                  version: 1,
                },
              ],
            }
          : undefined,
      "super_admin",
    );
    renderApp("/operations/messaging");
    const line = await screen.findByTestId("account-a-1");
    expect(line).toHaveTextContent("Showroom WhatsApp");
    expect(line).toHaveTextContent(en.messaging.admin.accounts.sendingHeld);
    expect(line).toHaveTextContent("Not yet used");
  });
});

describe("Social dashboard", () => {
  it("reads the figures in the documented response shape and asks for whole days", async () => {
    const channelRow = {
      channel: "whatsapp",
      inbound: 30,
      outbound: 20,
      opened: 6,
      closed: 2,
      first_response_avg_seconds: 600,
      first_response_median_seconds: 300,
      within_target_pct: 80,
      awaiting_reply_now: 10,
      unassigned_now: 1,
    };
    const calls = mockApi(
      SUPER,
      (call) => {
        if (call.path === `${API}/vocabulary/`) return { status: 200, body: vocabulary() };
        if (call.path === `${API}/analytics/overview/`)
          return {
            status: 200,
            body: {
              from: "2026-12-01T00:00:00Z",
              to: "2026-12-30T00:00:00Z",
              first_response_target_minutes: 15,
              channels: [channelRow],
              totals: { ...channelRow, channel: undefined },
            },
          };
        if (call.path === `${API}/analytics/employees/`)
          return {
            status: 200,
            body: {
              employees: [
                {
                  employee: { id: "u-7", name: "Sara Nabil" },
                  assigned: 4,
                  replied_conversations: 3,
                  messages_sent: 9,
                  first_response_avg_seconds: 120,
                  within_target_pct: 100,
                  closed: 1,
                  leads: 1,
                  orders_linked: 0,
                },
              ],
            },
          };
        return undefined;
      },
      "super_admin",
    );
    renderApp("/crm/social-dashboard?from=2026-12-01&to=2026-12-29");
    expect(await screen.findByTestId("dashboard-awaiting")).toHaveTextContent("10");
    expect(screen.getByTestId("dashboard-unassigned")).toHaveTextContent("1");
    const dashboard = screen.getByTestId("social-dashboard");
    expect(await within(dashboard).findByText("Sara Nabil")).toBeInTheDocument();
    expect(dashboard).toHaveTextContent(en.messaging.duration.minutes.replace("{{value}}", "10"));
    expect(dashboard).toHaveTextContent(en.messaging.duration.minutes.replace("{{value}}", "2"));
    const overview = calls.find((c) => c.path === `${API}/analytics/overview/`);
    expect(overview?.search.get("to")).toBe("2026-12-29");
  });
});

describe("Marketing", () => {
  it("assigns a lead waiting for a responsible employee and shows campaign results", async () => {
    const calls = mockApi(
      SUPER,
      (call) => {
        if (call.path === `${API}/lead-ads/`)
          return {
            status: 200,
            body: {
              results: [
                {
                  id: "l-1",
                  status: "awaiting_assignment",
                  created_time: "2026-12-28T10:00:00Z",
                  full_name: "Karim Samir",
                  phone_masked: "+20 11•• ••• 456",
                  campaign_name: "Winter bedroom sets",
                  customer: null,
                  opportunity_id: null,
                },
              ],
              count: 1,
              page: 1,
              page_size: 25,
            },
          };
        if (call.path === "/api/v1/messaging/staff/")
          return { status: 200, body: [{ id: "u-7", name: "Sara Nabil" }] };
        if (call.method === "POST" && call.path === `${API}/lead-ads/l-1/assign/`)
          return { status: 200, body: { opportunity_id: "o-1" } };
        if (call.path === `${API}/analytics/marketing/`)
          return {
            status: 200,
            body: {
              campaigns: [
                {
                  campaign_id: "cmp-1",
                  campaign_name: "Winter bedroom sets",
                  spend: "1500.00",
                  currency: "EGP",
                  leads: 30,
                  conversations: 12,
                  opportunities: 9,
                  won: 2,
                  quotations: 4,
                  orders: 2,
                  revenue: "48000.00",
                  cost_per_lead: "50.00",
                  return_on_spend: 32,
                },
              ],
              totals: null,
              revenue_basis: "native_delivered_completed",
            },
          };
        return undefined;
      },
      "super_admin",
    );
    renderApp("/crm/marketing");
    const lead = await screen.findByTestId("lead-l-1");
    expect(lead).toHaveTextContent("Karim Samir");
    expect(lead).toHaveTextContent("Awaiting assignment");
    const user = userEvent.setup();
    await user.click(screen.getByTestId("lead-assign-l-1"));
    const drawer = await screen.findByTestId("lead-assign-form");
    await waitFor(() =>
      expect(within(drawer).getByRole("option", { name: "Sara Nabil" })).toBeInTheDocument(),
    );
    await user.selectOptions(within(drawer).getByTestId("lead-assign-employee"), "u-7");
    await user.click(within(drawer).getByTestId("lead-assign-submit"));
    await waitFor(() =>
      expect(calls.find((c) => c.path === `${API}/lead-ads/l-1/assign/`)?.body).toEqual({
        user_id: "u-7",
      }),
    );
    expect(await screen.findByText(en.messaging.marketing.leads.assigned)).toBeInTheDocument();
    await user.click(within(drawer).getByRole("button", { name: en.messaging.close }));
    await waitFor(() => expect(screen.queryByTestId("lead-assign-form")).not.toBeInTheDocument());

    await user.click(screen.getByTestId("marketing-tab-campaigns"));
    const table = await screen.findByTestId("campaigns-table");
    expect(table).toHaveTextContent("Winter bedroom sets");
    expect(table).toHaveTextContent("30");
    expect(table).toHaveTextContent("32.00×");
    expect(screen.getByTestId("revenue-basis")).toHaveTextContent(
      "Website sales are not attributed",
    );
    const report = calls.find((c) => c.path === `${API}/analytics/marketing/`);
    expect(report?.search.get("from")).toMatch(/^\d{4}-\d{2}-\d{2}$/);
  });
});

describe("Customer 360 and team views", () => {
  it("lists the customer's conversations with links to the inbox", async () => {
    mockApi(AGENT, (call) =>
      call.path === `${API}/customers/${CUSTOMER}/conversations/`
        ? {
            status: 200,
            body: {
              results: [
                {
                  id: CONV,
                  channel: "instagram_comment",
                  status: "open",
                  last_message_at: "2026-12-29T08:00:00Z",
                  last_message_preview: "Price please",
                  assigned_to: { id: "u-1", name: "Agent One" },
                },
              ],
              count_hidden: 2,
            },
          }
        : undefined,
    );
    const client = createQueryClient();
    client.setQueryDefaults([], { retry: false });
    const router = createMemoryRouter(
      [{ path: "*", element: <CustomerConversations customerId={CUSTOMER} /> }],
      { initialEntries: ["/crm/customers/x"] },
    );
    render(
      <Providers client={client}>
        <RouterProvider router={router} />
      </Providers>,
    );
    const link = await screen.findByTestId(`customer-conversation-${CONV}`);
    expect(link).toHaveAttribute("href", `/inbox/${CONV}`);
    expect(screen.getByTestId("customer-conversations-table")).toHaveTextContent(
      "Instagram comment",
    );
    expect(screen.getByTestId("customer-conversations-hidden")).toHaveTextContent(
      "2 more conversations",
    );
  });

  it("shows conversations per employee and the unassigned count in Team workload", async () => {
    mockApi(["orders.supervise_work"], (call) =>
      call.path === "/api/v1/crm/work/team/"
        ? {
            status: 200,
            body: {
              generated_at: "2026-12-29T08:00:00Z",
              conversations_unassigned: 3,
              employees: [
                {
                  employee: { id: "u-7", full_name: "Sara Nabil" },
                  opportunities: 1,
                  follow_ups: 0,
                  follow_ups_overdue: 0,
                  follow_ups_today: 0,
                  quotations: 0,
                  quotations_past: 0,
                  reservations: 0,
                  orders: 0,
                  delivery_overdue: 0,
                  cases: 0,
                  cases_overdue: 0,
                  payments_awaiting_verification: 0,
                  open_items: 1,
                  conversations_open: 5,
                },
              ],
            },
          }
        : undefined,
    );
    renderApp("/management/team");
    expect(await screen.findByTestId("workload-conversations-u-7")).toHaveTextContent("5");
    const unassigned = screen.getByTestId("workload-conversations-unassigned");
    expect(within(unassigned).getByRole("link")).toHaveAttribute("href", "/inbox?view=unassigned");
  });

  it("labels every messaging audit action in both languages", () => {
    const actions = [
      "account_created",
      "account_updated",
      "assigned",
      "transferred",
      "status_changed",
      "customer_linked",
      "customer_created",
      "message_sent",
      "message_retried",
      "thread_taken",
      "thread_released",
      "consent_recorded",
      "template_saved",
      "event_reprocessed",
      "lead_assigned",
      "ai_requested",
      "deletion_request_received",
    ];
    const enLabels = en.audit.actions.messaging as Record<string, string>;
    const arLabels = ar.audit.actions.messaging as Record<string, string>;
    for (const action of actions) {
      expect(enLabels[action]).toBeTruthy();
      expect(arLabels[action]).toBeTruthy();
    }
  });

  it("keeps the messaging translations complete in both languages", () => {
    const keys = (value: unknown, prefix = ""): string[] =>
      value && typeof value === "object"
        ? Object.entries(value).flatMap(([key, child]) => keys(child, `${prefix}${key}.`))
        : [prefix.slice(0, -1)];
    // Arabic adds plural forms (zero, two, few, many) that English does not need.
    const base = (key: string) => key.replace(/_(zero|one|two|few|many|other)$/, "");
    const enKeys = new Set(keys(en.messaging).map(base));
    const arKeys = new Set(keys(ar.messaging).map(base));
    expect([...arKeys].sort()).toEqual([...enKeys].sort());
  });
});
