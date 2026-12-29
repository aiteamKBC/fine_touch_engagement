/**
 * Engagement Center operations: agent workspace, availability, simulated calls, the Super Admin
 * overview and call history. The backend enforces every rule; these tests check that the UI calls
 * the right endpoints, shows only the controls that are valid for the state the API reports, keeps
 * each role on its own screens and APIs, and labels simulated activity.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import { homePathFor } from "../features/auth/api";
import {
  allowedActions,
  allowedRemoteEvents,
  type Call,
  callSchema,
  elapsedSeconds,
  formatDuration,
} from "../features/calls/api";
import i18n from "../i18n";

const NOW = "2026-12-12T10:00:00Z";

const agent = {
  id: "u-agent",
  email: "agent@example.com",
  full_name: "Agent One",
  role: "agent",
  preferred_language: "ar",
  permissions: ["accounts.access_agent_workspace", "calls.handle_calls"],
  mfa_enabled: false,
  last_login: null,
};
const admin = {
  ...agent,
  id: "u-admin",
  email: "admin@example.com",
  full_name: "Owner Admin",
  role: "super_admin",
  permissions: [
    "accounts.manage_users",
    "audit.view_auditevent",
    "calls.view_operations",
    "calls.run_simulation",
  ],
  mfa_enabled: true,
};

/**
 * A call as the backend serialises it. Like the backend (apps/calls/lifecycle.durations),
 * `talk_seconds` is null unless the call was answered.
 */
function makeCall(overrides: Partial<Call> = {}): Call {
  const call: Call = {
    id: "c-1",
    direction: "outbound",
    status: "completed",
    remote_number: "+201001234567",
    agent: null,
    started_at: "2026-12-12T09:00:00Z",
    answered_at: "2026-12-12T09:00:05Z",
    ended_at: "2026-12-12T09:01:05Z",
    end_reason: "agent_hangup",
    on_hold: false,
    muted: false,
    simulated: true,
    total_seconds: 65,
    talk_seconds: 60,
    leg: "customer",
    parent_call_id: null,
    transfer_mode: "",
    queued_at: null,
    offered_at: null,
    callback_id: null,
    follow_up_id: null,
    ...overrides,
  };
  if (call.answered_at === null && !("talk_seconds" in overrides)) call.talk_seconds = null;
  return call;
}

const PRESENCE_DEFAULTS = {
  state: "available",
  since: NOW,
  wrap_up_until: null,
  wrap_up_call_id: null,
  device_status: "ready",
  device_checked_at: NOW,
};

/** The workspace payload; presence and the active call get the fields the API always sends. */
function workspace(overrides: Record<string, unknown> = {}) {
  const { presence, active_call, ...rest } = overrides as {
    presence?: Record<string, unknown>;
    active_call?: Record<string, unknown> | null;
  };
  return {
    server_time: NOW,
    simulation: true,
    telephony: { configured: true, test_mode: true, state: "simulated", available: true },
    settings: { wrap_up_seconds: 60, offer_timeout_seconds: 20, dialing_mode: "preview" },
    presence: { ...PRESENCE_DEFAULTS, ...presence },
    active_call: active_call ? { transfer: null, transferred_from: null, ...active_call } : null,
    recent_calls: [],
    ...rest,
  };
}

const emptyOverview = {
  server_time: NOW,
  day_start: "2026-12-11T22:00:00Z",
  simulation: true,
  telephony: { configured: true, test_mode: true, state: "simulated", available: true },
  settings: { max_concurrent_calls: 3, queue_max_length: 10, wrap_up_seconds: 60 },
  agents: { total: 0, available: 0, busy: 0, on_call: 0, on_break: 0, wrap_up: 0, offline: 0 },
  calls: {
    incoming: 0,
    outgoing: 0,
    active: 0,
    queued: 0,
    completed: 0,
    missed: 0,
    test_calls_today: 0,
    open_callbacks: 0,
    average_talk_seconds: null,
  },
  agent_rows: [],
  live_calls: [],
  queued_calls: [],
  recent_calls: [],
};

interface Captured {
  method: string;
  url: string;
  body: unknown;
  signal?: AbortSignal | null;
}
type Reply = { status: number; body: unknown };
/** A handler may answer later (a pending promise) to model a slow server. */
type Handler = (request: Captured) => Reply | Promise<Reply> | undefined;

/** Mocks fetch: the session, plus per-test handlers; records every request. */
function mockApi(user: unknown, handler: Handler = () => undefined) {
  const requests: Captured[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init: RequestInit = {}) => {
      const url = typeof input === "string" ? input : input.toString();
      const request: Captured = {
        method: (init.method ?? "GET").toUpperCase(),
        url,
        body: init.body ? JSON.parse(String(init.body)) : undefined,
        signal: init.signal,
      };
      requests.push(request);
      const notFound: Reply = { status: 404, body: { error: { code: "not_found", message: "" } } };
      const reply = url.startsWith("/api/v1/auth/session/")
        ? { status: 200, body: { state: "authenticated", user } }
        : (handler(request) ?? notFound);
      return new Promise<Response>((resolve, reject) => {
        // Like the browser: an aborted request rejects, even if the server answers later.
        init.signal?.addEventListener("abort", () =>
          reject(new DOMException("The operation was aborted.", "AbortError")),
        );
        void Promise.resolve(reply).then((value) =>
          resolve(new Response(JSON.stringify(value.body), { status: value.status })),
        );
      });
    }),
  );
  return requests;
}

/** A reply the test releases when it chooses. */
function deferred() {
  let release!: (reply: Reply) => void;
  const promise = new Promise<Reply>((resolve) => {
    release = resolve;
  });
  return { promise, release };
}

function renderApp(path: string, { retry = true }: { retry?: boolean } = {}) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const client = createQueryClient();
  // Error-path tests skip the default query retries (several seconds of backoff).
  if (!retry) client.setQueryDefaults([], { retry: false });
  render(
    <Providers client={client}>
      <RouterProvider router={router} />
    </Providers>,
  );
  return router;
}

const paths = (requests: Captured[]) => requests.map((r) => r.url.split("?")[0] ?? "");

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("ar");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Call helpers", () => {
  it("formats durations as m:ss and h:mm:ss", () => {
    expect(formatDuration(0)).toBe("0:00");
    expect(formatDuration(65)).toBe("1:05");
    expect(formatDuration(3725)).toBe("1:02:05");
    expect(formatDuration(-3)).toBe("0:00");
  });

  it("computes elapsed time against the server clock", () => {
    const start = "2026-12-12T10:00:00Z";
    const browserNow = new Date("2026-12-12T09:59:00Z").getTime(); // browser 60 s behind
    expect(elapsedSeconds(start, browserNow, 90_000)).toBe(30);
    expect(elapsedSeconds(start, browserNow, 0)).toBe(0); // never negative
  });

  it("offers only the actions valid for the call state", () => {
    expect(allowedActions(makeCall({ direction: "inbound", status: "ringing" }))).toEqual([
      "answer",
      "decline",
    ]);
    expect(allowedActions(makeCall({ status: "ringing" }))).toEqual(["hangup"]);
    expect(allowedActions(makeCall({ status: "in_progress" }))).toEqual(["hold", "mute", "hangup"]);
    expect(allowedActions(makeCall({ status: "in_progress", on_hold: true, muted: true }))).toEqual(
      ["resume", "unmute", "hangup"],
    );
    expect(allowedActions(makeCall({ status: "completed" }))).toEqual([]);
  });

  it("offers only simulated customer events that fit the call state", () => {
    expect(allowedRemoteEvents(makeCall({ status: "ringing" }))).toEqual([
      "answered",
      "no_answer",
      "busy",
      "failed",
    ]);
    expect(allowedRemoteEvents(makeCall({ direction: "inbound", status: "queued" }))).toEqual([
      "abandoned",
    ]);
    expect(allowedRemoteEvents(makeCall({ status: "in_progress", leg: "consult" }))).toEqual([]);
    expect(allowedRemoteEvents(makeCall({ direction: "inbound", status: "ringing" }))).toEqual([
      "abandoned",
    ]);
    expect(allowedRemoteEvents(makeCall({ status: "in_progress" }))).toEqual(["hangup"]);
    expect(allowedRemoteEvents(makeCall({ status: "missed" }))).toEqual([]);
  });

  it("sends staff to their work list first (B044)", () => {
    expect(homePathFor(admin as never)).toBe("/work");
    expect(homePathFor(agent as never)).toBe("/work");
  });
});

describe("Agent workspace", () => {
  it("shows availability, the simulation notice and an empty current call", async () => {
    const requests = mockApi(agent, ({ url }) =>
      url === "/api/v1/agent/workspace/" ? { status: 200, body: workspace() } : undefined,
    );
    renderApp("/agent");
    expect(await screen.findByTestId("simulation-notice")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "متاح" })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("لا توجد مكالمة جارية")).toBeInTheDocument();
    expect(screen.getByText("لا توجد مكالمات بعد.")).toBeInTheDocument();
    expect(paths(requests)).not.toContain("/api/v1/operations/overview/");
  });

  it("changes availability through the API", async () => {
    let state = "available";
    const requests = mockApi(agent, ({ url, method, body }) => {
      if (url === "/api/v1/agent/presence/" && method === "PUT") {
        state = (body as { state: string }).state;
        return { status: 200, body: { state, since: NOW } };
      }
      if (url === "/api/v1/agent/workspace/") {
        return { status: 200, body: workspace({ presence: { state, since: NOW } }) };
      }
      return undefined;
    });
    renderApp("/agent");
    await userEvent.click(await screen.findByRole("radio", { name: "في استراحة" }));
    await waitFor(() =>
      expect(screen.getByRole("radio", { name: "في استراحة" })).toHaveAttribute(
        "aria-checked",
        "true",
      ),
    );
    expect(requests.find((r) => r.method === "PUT")?.body).toEqual({ state: "break" });
  });

  it("disables dialling while the agent is on break or offline", async () => {
    mockApi(agent, ({ url }) =>
      url === "/api/v1/agent/workspace/"
        ? { status: 200, body: workspace({ presence: { state: "break", since: NOW } }) }
        : undefined,
    );
    renderApp("/agent");
    expect(await screen.findByLabelText("رقم الهاتف")).toBeDisabled();
    expect(screen.getByRole("button", { name: "اتصال" })).toBeDisabled();
    expect(screen.getByText("اجعل حالتك «متاح» أو «مشغول» لإجراء مكالمة.")).toBeInTheDocument();
  });

  it("places a call with the dial pad and an idempotency key", async () => {
    let active: Call | null = null;
    const requests = mockApi(agent, ({ url, method, body }) => {
      if (url === "/api/v1/agent/calls/" && method === "POST") {
        active = makeCall({
          status: "ringing",
          remote_number: (body as { number: string }).number,
          answered_at: null,
          ended_at: null,
          end_reason: "",
        });
        return { status: 201, body: active };
      }
      if (url === "/api/v1/agent/workspace/") {
        return {
          status: 200,
          body: workspace({
            presence: { state: active ? "on_call" : "available", since: NOW },
            active_call: active,
          }),
        };
      }
      return undefined;
    });
    renderApp("/agent");
    await userEvent.type(await screen.findByLabelText("رقم الهاتف"), "+2010012345");
    await userEvent.click(screen.getByRole("button", { name: "6" }));
    await userEvent.click(screen.getByRole("button", { name: "7" }));
    await userEvent.click(screen.getByRole("button", { name: "اتصال" }));

    const post = await waitFor(() => {
      const found = requests.find((r) => r.method === "POST" && r.url === "/api/v1/agent/calls/");
      expect(found).toBeDefined();
      return found!;
    });
    expect(post.body).toMatchObject({ number: "+201001234567" });
    expect((post.body as { request_key: string }).request_key).toMatch(/^[0-9a-f-]{36}$/);

    const current = await screen.findByTestId("current-call");
    expect(within(current).getByText("جارٍ الاتصال…")).toBeInTheDocument();
    expect(within(current).getByRole("button", { name: "إنهاء المكالمة" })).toBeEnabled();
    // Ringing outbound: no answer, hold or mute controls.
    expect(within(current).queryByRole("button", { name: "تعليق" })).not.toBeInTheDocument();
    // Simulation controls for the customer side.
    expect(screen.getByRole("button", { name: "العميل يرد" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "العميل لا يرد" })).toBeInTheDocument();
    // Availability is locked during the call.
    expect(screen.getByRole("radio", { name: "متاح" })).toBeDisabled();
  });

  it("presents an incoming call with answer and decline", async () => {
    const ringing = makeCall({
      direction: "inbound",
      status: "ringing",
      answered_at: null,
      ended_at: null,
      end_reason: "",
    });
    const requests = mockApi(agent, ({ url, method }) => {
      if (url === `/api/v1/agent/calls/${ringing.id}/answer/` && method === "POST") {
        return { status: 200, body: { ...ringing, status: "in_progress", answered_at: NOW } };
      }
      if (url === "/api/v1/agent/workspace/") {
        return {
          status: 200,
          body: workspace({ presence: { state: "on_call", since: NOW }, active_call: ringing }),
        };
      }
      return undefined;
    });
    renderApp("/agent");
    const current = await screen.findByTestId("current-call");
    expect(within(current).getByText("مكالمة واردة")).toBeInTheDocument();
    expect(within(current).getByRole("button", { name: "رفض" })).toBeInTheDocument();
    expect(within(current).queryByRole("button", { name: "كتم" })).not.toBeInTheDocument();
    await userEvent.click(within(current).getByRole("button", { name: "رد" }));
    await waitFor(() =>
      expect(paths(requests)).toContain(`/api/v1/agent/calls/${ringing.id}/answer/`),
    );
  });

  it("shows connected-call controls and the call timer", async () => {
    const connected = makeCall({
      status: "in_progress",
      on_hold: true,
      ended_at: null,
      end_reason: "",
    });
    mockApi(agent, ({ url }) =>
      url === "/api/v1/agent/workspace/"
        ? {
            status: 200,
            body: workspace({ presence: { state: "on_call", since: NOW }, active_call: connected }),
          }
        : undefined,
    );
    renderApp("/agent");
    const current = await screen.findByTestId("current-call");
    expect(within(current).getByRole("button", { name: "استئناف" })).toBeInTheDocument();
    expect(within(current).getByRole("button", { name: "كتم" })).toBeInTheDocument();
    expect(within(current).getByRole("button", { name: "إنهاء المكالمة" })).toBeInTheDocument();
    expect(within(current).queryByRole("button", { name: "رد" })).not.toBeInTheDocument();
    expect(within(current).getByText(/قيد التعليق/)).toBeInTheDocument();
    expect(within(current).getByTestId("call-timer").textContent).toMatch(/^\d+:\d{2}(:\d{2})?$/);
  });

  it("explains a rejected number in the user's language", async () => {
    mockApi(agent, ({ url, method }) => {
      if (url === "/api/v1/agent/calls/" && method === "POST") {
        return {
          status: 400,
          body: {
            error: {
              code: "invalid_phone_number",
              message: "x",
              fields: { number: ["x"] },
            },
          },
        };
      }
      if (url === "/api/v1/agent/workspace/") return { status: 200, body: workspace() };
      return undefined;
    });
    renderApp("/agent");
    await userEvent.type(await screen.findByLabelText("رقم الهاتف"), "123");
    await userEvent.click(screen.getByRole("button", { name: "اتصال" }));
    expect(
      await screen.findByText("أدخل رقم هاتف صحيحًا بالصيغة الدولية، مثل +201001234567."),
    ).toBeInTheDocument();
  });

  it("keeps agents away from the overview without calling its API", async () => {
    const requests = mockApi(agent, ({ url }) =>
      url === "/api/v1/agent/workspace/" ? { status: 200, body: workspace() } : undefined,
    );
    const router = renderApp("/operations");
    await waitFor(() => expect(router.state.location.pathname).toBe("/work"));
    expect(paths(requests)).not.toContain("/api/v1/operations/overview/");
    expect(screen.queryByRole("link", { name: "نظرة عامة" })).not.toBeInTheDocument();
  });

  it("lists only the agent's own call history", async () => {
    const requests = mockApi(agent, ({ url }) =>
      url.startsWith("/api/v1/agent/calls/")
        ? {
            status: 200,
            body: { next: null, previous: null, results: [makeCall()] },
          }
        : undefined,
    );
    renderApp("/agent/calls");
    expect(await screen.findByText("+201001234567")).toBeInTheDocument();
    expect(screen.getByText("مكالمة اختبار")).toBeInTheDocument();
    expect(paths(requests).some((p) => p.startsWith("/api/v1/operations/"))).toBe(false);

    await userEvent.selectOptions(screen.getByLabelText("الاتجاه"), "inbound");
    await waitFor(() =>
      expect(requests.some((r) => r.url === "/api/v1/agent/calls/?direction=inbound")).toBe(true),
    );
  });
});

describe("Operations overview", () => {
  it("shows a clear empty state without placeholder figures", async () => {
    mockApi(admin, ({ url }) =>
      url === "/api/v1/operations/overview/" ? { status: 200, body: emptyOverview } : undefined,
    );
    const router = renderApp("/operations");
    await waitFor(() => expect(router.state.location.pathname).toBe("/operations"));
    expect(await screen.findByTestId("agents-total")).toHaveTextContent("0");
    expect(screen.getByTestId("calls-average")).toHaveTextContent("—");
    expect(screen.getByText(/لا يوجد موظفو خدمة نشطون بعد/)).toBeInTheDocument();
    expect(screen.getByText("لا توجد مكالمات جارية.")).toBeInTheDocument();
    expect(screen.getByText("لا يوجد متصلون في الانتظار.")).toBeInTheDocument();
    expect(screen.getByTestId("simulation-notice")).toBeInTheDocument();
  });

  it("renders the figures and monitoring rows from the API", async () => {
    const live = makeCall({
      id: "c-live",
      direction: "inbound",
      status: "in_progress",
      agent: { id: "u-2", full_name: "Mona Agent" },
      ended_at: null,
      end_reason: "",
    });
    const overview = {
      ...emptyOverview,
      agents: { total: 3, available: 1, busy: 0, on_call: 1, on_break: 0, wrap_up: 0, offline: 1 },
      calls: {
        incoming: 4,
        outgoing: 2,
        active: 1,
        queued: 0,
        completed: 3,
        missed: 1,
        test_calls_today: 0,
        open_callbacks: 0,
        average_talk_seconds: 95,
      },
      agent_rows: [
        {
          id: "u-1",
          full_name: "Sara Agent",
          state: "available",
          state_since: NOW,
          connection_lost: false,
          current_call: null,
          calls_today: 2,
          last_call_at: NOW,
          wrap_up_until: null,
          device_status: "ready",
        },
        {
          id: "u-2",
          full_name: "Mona Agent",
          state: "on_call",
          state_since: NOW,
          connection_lost: false,
          current_call: live,
          calls_today: 3,
          last_call_at: NOW,
          wrap_up_until: null,
          device_status: "ready",
        },
        {
          id: "u-3",
          full_name: "Omar Agent",
          state: "offline",
          state_since: null,
          connection_lost: true,
          current_call: null,
          calls_today: 0,
          last_call_at: null,
          wrap_up_until: null,
          device_status: "ready",
        },
      ],
      live_calls: [live],
      recent_calls: [live],
    };
    const requests = mockApi(admin, ({ url, method }) => {
      if (url === "/api/v1/operations/overview/") return { status: 200, body: overview };
      if (url === `/api/v1/operations/simulation/calls/c-live/hangup/` && method === "POST") {
        return { status: 200, body: { ...live, status: "completed" } };
      }
      return undefined;
    });
    renderApp("/operations");
    expect(await screen.findByTestId("agents-total")).toHaveTextContent("3");
    expect(screen.getByTestId("calls-incoming")).toHaveTextContent("4");
    expect(screen.getByTestId("calls-missed")).toHaveTextContent("1");
    expect(screen.getByTestId("calls-average")).toHaveTextContent("1:35");
    expect(screen.getByRole("cell", { name: "Sara Agent" })).toBeInTheDocument();
    expect(screen.getByText("انقطع الاتصال")).toBeInTheDocument();
    // Monitoring is read-only: no listen-in, whisper or barge controls.
    expect(screen.queryByRole("button", { name: /استماع|Listen|Whisper|Barge/ })).toBeNull();

    await userEvent.click(screen.getByRole("button", { name: "المتصل ينهي المكالمة" }));
    await waitFor(() =>
      expect(paths(requests)).toContain("/api/v1/operations/simulation/calls/c-live/hangup/"),
    );
  });

  it("sends a test incoming call into the queue and reports the agent it rings", async () => {
    const overview = {
      ...emptyOverview,
      agents: { ...emptyOverview.agents, total: 1, available: 1 },
      agent_rows: [
        {
          id: "u-1",
          full_name: "Sara Agent",
          state: "available",
          state_since: NOW,
          connection_lost: false,
          current_call: null,
          calls_today: 0,
          last_call_at: null,
          wrap_up_until: null,
          device_status: "ready",
        },
      ],
    };
    const requests = mockApi(admin, ({ url, method, body }) => {
      if (url === "/api/v1/operations/overview/") return { status: 200, body: overview };
      if (url === "/api/v1/operations/simulation/incoming-calls/" && method === "POST") {
        const { number } = body as { number: string };
        return {
          status: 201,
          body: makeCall({
            direction: "inbound",
            status: "ringing",
            remote_number: number,
            agent: { id: "u-1", full_name: "Sara Agent" },
            answered_at: null,
            ended_at: null,
            end_reason: "",
          }),
        };
      }
      return undefined;
    });
    renderApp("/operations");
    await userEvent.type(await screen.findByLabelText("رقم المتصل"), "+201112223334");
    await userEvent.click(screen.getByRole("button", { name: "بدء مكالمة اختبار" }));
    expect(await screen.findByText("مكالمة الاختبار ترن الآن لدى Sara Agent.")).toBeInTheDocument();
    const post = requests.find((r) => r.method === "POST");
    expect(post?.body).toMatchObject({ number: "+201112223334" });
    expect(post?.body).not.toHaveProperty("agent_id");
    expect((post?.body as { request_key: string }).request_key).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("shows organisation-wide call history with the agent column and details", async () => {
    const call = makeCall({ agent: { id: "u-1", full_name: "Sara Agent" } });
    const requests = mockApi(admin, ({ url }) => {
      if (url.startsWith("/api/v1/operations/calls/c-1/")) {
        return {
          status: 200,
          body: {
            ...call,
            outcome: null,
            initiated_by: { id: "u-1", full_name: "Sara Agent" },
            events: [
              {
                id: "e-1",
                event_type: "initiated",
                source: "agent",
                occurred_at: NOW,
                actor: { id: "u-1", full_name: "Sara Agent" },
                applied: true,
              },
              {
                id: "e-2",
                event_type: "hangup",
                source: "provider",
                occurred_at: NOW,
                actor: null,
                applied: false,
              },
            ],
          },
        };
      }
      if (url.startsWith("/api/v1/operations/calls/")) {
        return { status: 200, body: { next: null, previous: null, results: [call] } };
      }
      return undefined;
    });
    renderApp("/operations/calls");
    expect(await screen.findByText("Sara Agent")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("link", { name: "عرض التفاصيل" }));
    expect(await screen.findByText("مراحل المكالمة")).toBeInTheDocument();
    expect(screen.getByText("بدء المكالمة")).toBeInTheDocument();
    expect(screen.getByText("دون تغيير")).toBeInTheDocument();
    expect(screen.getByText("أنهاها الموظف")).toBeInTheDocument();
    expect(paths(requests).some((p) => p.startsWith("/api/v1/agent/"))).toBe(false);
  });

  it("shows an empty history state", async () => {
    mockApi(admin, ({ url }) =>
      url.startsWith("/api/v1/operations/calls/")
        ? { status: 200, body: { next: null, previous: null, results: [] } }
        : undefined,
    );
    renderApp("/operations/calls");
    expect(await screen.findByText("لا توجد مكالمات بعد.")).toBeInTheDocument();
  });

  it("is available in English with left-to-right numbers", async () => {
    await i18n.changeLanguage("en");
    mockApi({ ...admin, preferred_language: "en" }, ({ url }) =>
      url === "/api/v1/operations/overview/" ? { status: 200, body: emptyOverview } : undefined,
    );
    renderApp("/operations");
    expect(await screen.findByRole("heading", { name: "Overview" })).toBeInTheDocument();
    expect(screen.getByText("Agent monitoring")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Call history" })).toBeInTheDocument();
  });
});

describe("Calls that have no talk time yet", () => {
  // Real backend shapes: `talk_seconds` is null while ringing and for calls never answered.
  const ringingOut = makeCall({
    id: "c-ring",
    status: "ringing",
    remote_number: "+201000000001",
    answered_at: null,
    ended_at: null,
    end_reason: "",
    total_seconds: 12,
  });
  const unanswered = makeCall({
    id: "c-none",
    status: "no_answer",
    remote_number: "+201000000002",
    answered_at: null,
    ended_at: "2026-12-12T09:00:30Z",
    end_reason: "no_answer",
    total_seconds: 30,
  });
  const answered = makeCall({ id: "c-done", remote_number: "+201000000003" });
  const connected = makeCall({
    id: "c-live",
    status: "in_progress",
    remote_number: "+201000000004",
    ended_at: null,
    end_reason: "",
  });
  const rowOf = (number: string) => screen.getByText(number).closest("tr") as HTMLElement;
  const unexpected = () => i18n.t("errors.unexpected_response");

  it("validates ringing, answered and unanswered calls as the backend sends them", () => {
    expect(ringingOut.talk_seconds).toBeNull();
    expect(unanswered.talk_seconds).toBeNull();
    for (const call of [ringingOut, unanswered, answered, connected]) {
      expect(callSchema.parse(call)).toEqual(call);
    }
    expect(callSchema.safeParse({ ...answered, talk_seconds: "60" }).success).toBe(false);
  });

  it("accepts the response to a new outgoing call and shows it without an error", async () => {
    let active: Call | null = null;
    mockApi(agent, ({ url, method }) => {
      if (url === "/api/v1/agent/calls/" && method === "POST") {
        active = ringingOut;
        return { status: 201, body: ringingOut };
      }
      if (url === "/api/v1/agent/workspace/") {
        return {
          status: 200,
          body: workspace({
            presence: { state: active ? "on_call" : "available", since: NOW },
            active_call: active,
            recent_calls: active ? [unanswered, answered] : [],
          }),
        };
      }
      return undefined;
    });
    renderApp("/agent");
    await userEvent.type(await screen.findByLabelText("رقم الهاتف"), "+201000000001");
    await userEvent.click(screen.getByRole("button", { name: "اتصال" }));

    const current = await screen.findByTestId("current-call");
    expect(within(current).getByText("جارٍ الاتصال…")).toBeInTheDocument();
    expect(await screen.findByText("+201000000002")).toBeInTheDocument();
    expect(within(rowOf("+201000000002")).getByText("—")).toBeInTheDocument();
    expect(within(rowOf("+201000000003")).getByText("1:00")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByText(i18n.t("errors.network"))).toBeNull();
    expect(screen.queryByText(i18n.t("workspace.connectionProblem"))).toBeNull();
  });

  it("shows the overview with ringing and unanswered calls", async () => {
    const live = { ...ringingOut, agent: { id: "u-2", full_name: "Mona Agent" } };
    const overview = {
      ...emptyOverview,
      agents: { ...emptyOverview.agents, total: 1, on_call: 1 },
      calls: { ...emptyOverview.calls, outgoing: 3, active: 1, completed: 1 },
      agent_rows: [
        {
          id: "u-2",
          full_name: "Mona Agent",
          state: "on_call",
          state_since: NOW,
          connection_lost: false,
          current_call: ringingOut,
          calls_today: 3,
          last_call_at: NOW,
          wrap_up_until: null,
          device_status: "ready",
        },
      ],
      live_calls: [live],
      recent_calls: [
        live,
        { ...unanswered, agent: live.agent },
        { ...answered, agent: live.agent },
      ],
    };
    mockApi(admin, ({ url }) =>
      url === "/api/v1/operations/overview/" ? { status: 200, body: overview } : undefined,
    );
    renderApp("/operations");
    expect(await screen.findByTestId("calls-active")).toHaveTextContent("1");
    expect(screen.getAllByRole("cell", { name: "Mona Agent" }).length).toBeGreaterThan(0);
    expect(within(rowOf("+201000000002")).getByText("—")).toBeInTheDocument();
    expect(within(rowOf("+201000000003")).getByText("1:00")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("shows unanswered calls in the history and their details", async () => {
    mockApi(agent, ({ url }) => {
      if (url.startsWith("/api/v1/agent/calls/c-none/")) {
        return { status: 200, body: { ...unanswered, initiated_by: null, events: [] } };
      }
      if (url.startsWith("/api/v1/agent/calls/")) {
        return {
          status: 200,
          body: { next: null, previous: null, results: [ringingOut, unanswered, answered] },
        };
      }
      return undefined;
    });
    renderApp("/agent/calls");
    expect(await screen.findByText("+201000000002")).toBeInTheDocument();
    expect(within(rowOf("+201000000001")).getByText("—")).toBeInTheDocument();
    expect(within(rowOf("+201000000002")).getByText("—")).toBeInTheDocument();
    expect(within(rowOf("+201000000003")).getByText("1:00")).toBeInTheDocument();

    await userEvent.click(within(rowOf("+201000000002")).getByRole("link"));
    expect(await screen.findByText("مراحل المكالمة")).toBeInTheDocument();
    expect(screen.getByText("0:30")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("reports a response it cannot read as such, not as a connection problem", async () => {
    mockApi(agent, ({ url }) =>
      url === "/api/v1/agent/workspace/"
        ? {
            status: 200,
            body: workspace({ active_call: { ...ringingOut, talk_seconds: "unknown" } }),
          }
        : undefined,
    );
    renderApp("/agent", { retry: false });
    expect(await screen.findByText(unexpected())).toBeInTheDocument();
    expect(screen.queryByText(i18n.t("errors.network"))).toBeNull();
    expect(screen.queryByText(i18n.t("workspace.connectionProblem"))).toBeNull();
  });

  it("still reports a real network failure as a connection problem", async () => {
    mockApi(admin);
    const sessionFetch = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((input, init) =>
      String(input).startsWith("/api/v1/operations/")
        ? Promise.reject(new TypeError("Failed to fetch"))
        : sessionFetch(input, init),
    );
    renderApp("/operations", { retry: false });
    expect(await screen.findByText(i18n.t("errors.network"))).toBeInTheDocument();
    expect(screen.queryByText(unexpected())).toBeNull();
  });
});

describe("Immediate call updates", () => {
  const WORKSPACE = "/api/v1/agent/workspace/";
  const ringingOut = makeCall({
    id: "c-new",
    status: "ringing",
    remote_number: "+201000000001",
    answered_at: null,
    ended_at: null,
    end_reason: "",
    total_seconds: 0,
  });
  const connected = makeCall({
    id: "c-live",
    status: "in_progress",
    remote_number: "+201000000004",
    ended_at: null,
    end_reason: "",
  });
  const gets = (requests: Captured[]) =>
    requests.filter((r) => r.method === "GET" && r.url === WORKSPACE);
  const posts = (requests: Captured[], url: string) =>
    requests.filter((r) => r.method === "POST" && r.url === url);
  /** A refresh that never answers: anything shown must come from the action's response. */
  const never = () => deferred().promise;

  async function dial(number: string) {
    await userEvent.type(await screen.findByLabelText("رقم الهاتف"), number);
    return screen.getByRole("button", { name: "اتصال" });
  }

  it("shows a placed call from the call response, without waiting for a refresh", async () => {
    let placed = false;
    const requests = mockApi(agent, ({ url, method }) => {
      if (url === "/api/v1/agent/calls/" && method === "POST") {
        placed = true;
        return { status: 201, body: ringingOut };
      }
      if (url === WORKSPACE) return placed ? never() : { status: 200, body: workspace() };
      return undefined;
    });
    renderApp("/agent");
    await userEvent.click(await dial("+201000000001"));

    const current = await screen.findByTestId("current-call");
    expect(within(current).getByText("جارٍ الاتصال…")).toBeInTheDocument();
    expect(within(current).getByRole("button", { name: "إنهاء المكالمة" })).toBeEnabled();
    // The agent is shown as on a call (availability locked) straight away.
    expect(screen.getByRole("radio", { name: "متاح" })).toBeDisabled();
    // A background refresh was requested, and is still unanswered.
    await waitFor(() => expect(gets(requests).length).toBeGreaterThanOrEqual(2));
  });

  it("shows progress at once, a waiting message when slow, and ignores repeat submissions", async () => {
    const reply = deferred();
    let placed = false;
    const requests = mockApi(agent, ({ url, method }) => {
      if (url === "/api/v1/agent/calls/" && method === "POST") {
        placed = true;
        return reply.promise;
      }
      if (url === WORKSPACE) return placed ? never() : { status: 200, body: workspace() };
      return undefined;
    });
    renderApp("/agent");
    const button = await dial("+201000000001");
    const form = button.closest("form")!;
    // Two submissions in the same instant (a double click, or Enter pressed twice).
    fireEvent.submit(form);
    fireEvent.submit(form);

    const busy = await screen.findByRole("button", { name: "جارٍ إجراء المكالمة…" });
    expect(busy).toBeDisabled();
    expect(busy).toHaveAttribute("aria-busy", "true");
    // The number cannot be edited while the call is being placed.
    expect(screen.getByLabelText("رقم الهاتف")).toBeDisabled();
    expect(screen.getByRole("button", { name: "1" })).toBeDisabled();
    fireEvent.submit(form);
    expect(posts(requests, "/api/v1/agent/calls/")).toHaveLength(1);

    expect(screen.queryByTestId("slow-request")).toBeNull();
    expect(await screen.findByTestId("slow-request", {}, { timeout: 6000 })).toHaveTextContent(
      i18n.t("common.slow"),
    );

    reply.release({ status: 201, body: ringingOut });
    expect(await screen.findByTestId("current-call")).toBeInTheDocument();
    expect(screen.queryByTestId("slow-request")).toBeNull();
    expect(posts(requests, "/api/v1/agent/calls/")).toHaveLength(1);
  }, 15_000);

  it("does not let a refresh that started before the call replace it", async () => {
    const post = deferred();
    const stale = deferred();
    let getCount = 0;
    const requests = mockApi(agent, ({ url, method }) => {
      if (url === "/api/v1/agent/calls/" && method === "POST") return post.promise;
      if (url === WORKSPACE) {
        getCount += 1;
        if (getCount === 1) return { status: 200, body: workspace() };
        // The regular poll, sent while the call was being placed: it answers last, with the
        // state from before the call.
        if (getCount === 2) return stale.promise;
        return never();
      }
      return undefined;
    });
    renderApp("/agent");
    await userEvent.click(await dial("+201000000001"));
    await waitFor(() => expect(getCount).toBe(2), { timeout: 6000 });

    post.release({ status: 201, body: ringingOut });
    expect(await screen.findByTestId("current-call")).toBeInTheDocument();
    // The outdated poll was cancelled in the browser...
    expect(gets(requests)[1]?.signal?.aborted).toBe(true);
    // ...so its late answer is ignored.
    stale.release({ status: 200, body: workspace() });
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.getByTestId("current-call")).toBeInTheDocument();
    expect(screen.queryByText("لا توجد مكالمة جارية")).toBeNull();
  }, 15_000);

  it("applies a call action's response at once and ignores a second click", async () => {
    const reply = deferred();
    let loaded = false;
    const hangupUrl = `/api/v1/agent/calls/${connected.id}/hangup/`;
    const requests = mockApi(agent, ({ url, method }) => {
      if (url === hangupUrl && method === "POST") return reply.promise;
      if (url === WORKSPACE) {
        if (loaded) return never();
        loaded = true;
        return {
          status: 200,
          body: workspace({ presence: { state: "on_call", since: NOW }, active_call: connected }),
        };
      }
      return undefined;
    });
    renderApp("/agent");
    const current = await screen.findByTestId("current-call");
    const hangup = within(current).getByRole("button", { name: "إنهاء المكالمة" });
    fireEvent.click(hangup);
    fireEvent.click(hangup);
    await waitFor(() => expect(hangup).toHaveAttribute("aria-busy", "true"));
    expect(within(current).getByRole("button", { name: "تعليق" })).toBeDisabled();
    expect(posts(requests, hangupUrl)).toHaveLength(1);

    reply.release({
      status: 200,
      body: { ...connected, status: "completed", ended_at: NOW, end_reason: "agent_hangup" },
    });
    expect(await screen.findByText("انتهت المكالمة: مكتملة.")).toBeInTheDocument();
    expect(screen.queryByTestId("current-call")).toBeNull();
    expect(screen.getByText("+201000000004")).toBeInTheDocument(); // now in recent calls
  });

  it("applies a simulated customer answer at once", async () => {
    let loaded = false;
    mockApi(agent, ({ url, method }) => {
      if (url === `/api/v1/agent/calls/${ringingOut.id}/simulate/answered/` && method === "POST") {
        return {
          status: 200,
          body: { ...ringingOut, status: "in_progress", answered_at: NOW, talk_seconds: 0 },
        };
      }
      if (url === WORKSPACE) {
        if (loaded) return never();
        loaded = true;
        return {
          status: 200,
          body: workspace({ presence: { state: "on_call", since: NOW }, active_call: ringingOut }),
        };
      }
      return undefined;
    });
    renderApp("/agent");
    await userEvent.click(await screen.findByRole("button", { name: "العميل يرد" }));
    const current = await screen.findByTestId("current-call");
    expect(await within(current).findByText("متصلة")).toBeInTheDocument();
    expect(within(current).getByRole("button", { name: "تعليق" })).toBeEnabled();
  });

  it("removes a call the customer ended from the live calls at once", async () => {
    const live = { ...connected, agent: { id: "u-2", full_name: "Mona Agent" } };
    const overview = {
      ...emptyOverview,
      agents: { ...emptyOverview.agents, total: 1, on_call: 1 },
      agent_rows: [
        {
          id: "u-2",
          full_name: "Mona Agent",
          state: "on_call",
          state_since: NOW,
          connection_lost: false,
          current_call: live,
          calls_today: 1,
          last_call_at: NOW,
          wrap_up_until: null,
          device_status: "ready",
        },
      ],
      live_calls: [live],
    };
    const hangupUrl = `/api/v1/operations/simulation/calls/${live.id}/hangup/`;
    let loaded = false;
    const requests = mockApi(admin, ({ url, method }) => {
      if (url === hangupUrl && method === "POST") {
        return {
          status: 200,
          body: { ...live, status: "completed", ended_at: NOW, end_reason: "remote_hangup" },
        };
      }
      if (url === "/api/v1/operations/overview/") {
        if (loaded) return never();
        loaded = true;
        return { status: 200, body: overview };
      }
      return undefined;
    });
    renderApp("/operations");
    const button = await screen.findByRole("button", { name: "العميل ينهي المكالمة" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(await screen.findByText("لا توجد مكالمات جارية.")).toBeInTheDocument();
    expect(posts(requests, hangupUrl)).toHaveLength(1);
  });
});

describe("Telephone service unavailable", () => {
  it("tells the agent and blocks dialling instead of pretending calls work", async () => {
    mockApi(agent, ({ url }) =>
      url === "/api/v1/agent/workspace/"
        ? {
            status: 200,
            body: workspace({
              simulation: false,
              telephony: {
                configured: true,
                test_mode: false,
                state: "unreachable",
                available: false,
              },
            }),
          }
        : undefined,
    );
    renderApp("/agent");
    expect(await screen.findByTestId("telephony-unavailable")).toBeInTheDocument();
    expect(screen.getByLabelText("رقم الهاتف")).toBeDisabled();
    expect(screen.getByTestId("connection-indicators")).toHaveTextContent(
      "تعذر الوصول إلى خدمة الهاتف",
    );
  });
});
