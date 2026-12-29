/**
 * Preview dialling, recordings (playback, download, transcript, summary), the quality workflow
 * while the scorecard awaits approval, and the telephone-service-unavailable state. Mocked API
 * only: these tests show the UI sends the right requests and never presents a false state.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../../app/Providers";
import { RecordingItem } from "../../features/operations/CallReviewPanels";
import type { Recording } from "../../features/operations/api";
import i18n from "../../i18n";
import { PreviewDialer } from "../agent/PreviewPanels";
import { OverviewPage } from "./OverviewPage";
import { QualityPage } from "./QualityPage";
import { RecordingsPage } from "./RecordingsPage";

const NOW = "2026-12-14T10:00:00Z";
interface Captured {
  method: string;
  url: string;
  body: unknown;
}
type Handler = (request: Captured) => { status: number; body: unknown } | undefined;

function mockApi(permissions: string[], handler: Handler) {
  const requests: Captured[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      const url = typeof input === "string" ? input : input.toString();
      const request = {
        method: (init.method ?? "GET").toUpperCase(),
        url,
        body: init.body ? JSON.parse(String(init.body)) : undefined,
      };
      requests.push(request);
      const user = {
        id: "u-admin",
        email: "admin@example.com",
        full_name: "Owner Admin",
        role: "super_admin",
        preferred_language: "en",
        permissions,
        mfa_enabled: true,
        last_login: null,
      };
      const reply = url.startsWith("/api/v1/auth/session/")
        ? { status: 200, body: { state: "authenticated", user } }
        : (handler(request) ?? {
            status: 404,
            body: { error: { code: "not_found", message: "" } },
          });
      return new Response(JSON.stringify(reply.body), { status: reply.status });
    }),
  );
  return requests;
}

function renderUi(ui: ReactNode) {
  const client = createQueryClient();
  client.setQueryDefaults([], { retry: false });
  return render(
    <Providers client={client}>
      <MemoryRouter>{ui}</MemoryRouter>
    </Providers>,
  );
}

const callback = (id: string, number: string) => ({
  id,
  number,
  status: "reserved",
  source: "missed_call",
  source_call_id: null,
  simulated: true,
  missed_count: 2,
  attempt_count: 0,
  reserved: true,
  reserved_by_me: true,
  reserved_until: NOW,
  created_at: NOW,
  updated_at: NOW,
});

beforeEach(async () => {
  await i18n.changeLanguage("en");
  document.cookie = "ftec_csrftoken=test-token";
});

afterEach(async () => {
  vi.unstubAllGlobals();
  await i18n.changeLanguage("ar");
});

describe("Preview dialling", () => {
  it("shows the next record with its history and calls only when the agent confirms", async () => {
    const requests = mockApi(["calls.handle_calls"], ({ url, method }) => {
      if (url === "/api/v1/agent/preview/next/" && method === "POST") {
        return {
          status: 200,
          body: {
            kind: "callback",
            callback: callback("cb-1", "+201000000001"),
            follow_up: null,
            history: [
              {
                id: "c-0",
                direction: "inbound",
                status: "missed",
                end_reason: "caller_abandoned",
                started_at: NOW,
                simulated: true,
                agent: null,
              },
            ],
          },
        };
      }
      if (url === "/api/v1/agent/calls/" && method === "POST")
        return { status: 503, body: { error: { code: "telephony_unavailable", message: "" } } };
      return undefined;
    });
    const onPlaced = vi.fn();
    renderUi(<PreviewDialer canDial onPlaced={onPlaced} />);
    await userEvent.click(screen.getByRole("button", { name: "Show next call" }));
    const card = await screen.findByTestId("preview-card");
    expect(within(card).getByText("Missed-call callback")).toBeInTheDocument();
    expect(within(card).getByTestId("preview-history")).toHaveTextContent("Missed");
    expect(requests.some((r) => r.url === "/api/v1/agent/calls/")).toBe(false);

    await userEvent.click(within(card).getByRole("button", { name: "Call now" }));
    await waitFor(() =>
      expect(requests.find((r) => r.url === "/api/v1/agent/calls/")?.body).toMatchObject({
        callback_id: "cb-1",
      }),
    );
    // A refused call is reported, never shown as placed.
    expect(
      await screen.findByText(
        "The telephone service cannot be reached at the moment. Try again shortly.",
      ),
    ).toBeInTheDocument();
    expect(onPlaced).not.toHaveBeenCalled();
  });

  it("skipping releases the callback and asks for the next record without it", async () => {
    let calls = 0;
    const requests = mockApi(["calls.handle_calls"], ({ url, method }) => {
      if (url === "/api/v1/agent/preview/next/" && method === "POST") {
        calls += 1;
        return {
          status: 200,
          body:
            calls === 1
              ? {
                  kind: "callback",
                  callback: callback("cb-1", "+201000000001"),
                  follow_up: null,
                  history: [],
                }
              : { kind: null, callback: null, follow_up: null, history: [] },
        };
      }
      if (url === "/api/v1/agent/callbacks/cb-1/release/") {
        return {
          status: 200,
          body: {
            ...callback("cb-1", "+201000000001"),
            status: "open",
            reserved: false,
            reserved_by_me: false,
            reserved_until: null,
          },
        };
      }
      return undefined;
    });
    renderUi(<PreviewDialer canDial onPlaced={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: "Show next call" }));
    await userEvent.click(await screen.findByRole("button", { name: "Skip" }));
    expect(await screen.findByTestId("preview-empty")).toBeInTheDocument();
    const posts = requests.filter((r) => r.method === "POST").map((r) => r.url);
    expect(posts).toEqual([
      "/api/v1/agent/preview/next/",
      "/api/v1/agent/callbacks/cb-1/release/",
      "/api/v1/agent/preview/next/",
    ]);
    expect(requests.at(-1)?.body).toEqual({ skip_callbacks: ["cb-1"], skip_follow_ups: [] });
  });
});

const recording = (jobs: Recording["jobs"]): Recording => ({
  id: "r-1",
  status: "available",
  simulated: false,
  content_type: "audio/wav",
  size_bytes: 1000,
  duration_seconds: 75,
  error_code: "",
  announced_at: NOW,
  stored_at: NOW,
  jobs,
});

describe("Recordings", () => {
  it("offers audited playback and download, and shows the transcript and summary", async () => {
    mockApi(["calls.view_operations", "recordings.play_recording"], () => undefined);
    renderUi(
      <ul>
        <RecordingItem
          recording={recording([
            {
              id: "j-1",
              kind: "transcription",
              language: "ar-EG",
              status: "succeeded",
              error_code: "",
              created_at: NOW,
              finished_at: NOW,
              result: {
                segments: [
                  { start: 0, end: 2, speaker: "agent", text: "Good morning" },
                  { start: 3, end: 5, speaker: "customer", text: "أريد الاستفسار عن طلب" },
                ],
              },
            },
            {
              id: "j-2",
              kind: "summary",
              language: "ar-EG",
              status: "succeeded",
              error_code: "",
              created_at: NOW,
              finished_at: NOW,
              result: {
                summary: "Customer asked about an order.",
                key_points: ["Order status"],
                customer_intent: "Order enquiry",
                sentiment: "neutral",
                follow_up_actions: [],
                topics: [],
              },
            },
          ])}
          processing={{ transcription: false, summary: false }}
          invalidateKey={["x"]}
        />
      </ul>,
    );
    const download = await screen.findByRole("link", { name: "Download" });
    expect(download).toHaveAttribute("href", "/api/v1/operations/recordings/r-1/download/");
    expect(document.querySelector("audio")).toBeNull(); // audio is fetched only after Play
    await userEvent.click(screen.getByRole("button", { name: "Play recording" }));
    expect(document.querySelector("audio")).toHaveAttribute(
      "src",
      "/api/v1/operations/recordings/r-1/audio/",
    );
    expect(screen.getByTestId("transcript")).toHaveTextContent("أريد الاستفسار عن طلب");
    expect(screen.getByTestId("summary")).toHaveTextContent("Order enquiry");
    expect(screen.getByTestId("summary")).toHaveTextContent("Neutral");
  });

  it("hides playback and download without the playback permission", async () => {
    mockApi(["calls.view_operations"], () => undefined);
    renderUi(
      <ul>
        <RecordingItem
          recording={recording([])}
          processing={{ transcription: false, summary: false }}
          invalidateKey={["x"]}
        />
      </ul>,
    );
    await screen.findByTestId("recording");
    await waitFor(() => expect(screen.queryByRole("link", { name: "Download" })).toBeNull());
    expect(screen.queryByRole("button", { name: "Play recording" })).toBeNull();
  });
});

describe("Quality workflow", () => {
  it("lists calls awaiting evaluation and states that the scorecard awaits approval", async () => {
    mockApi(["calls.view_operations", "quality.evaluate_calls"], ({ url }) => {
      if (url === "/api/v1/quality/scorecard/") {
        return {
          status: 200,
          body: {
            version: "v1",
            approved: false,
            criteria: [{ key: "greeting", max_score: 5, weight: 1 }],
            comment_max_length: 2000,
          },
        };
      }
      if (url.startsWith("/api/v1/operations/quality/queue/")) {
        return {
          status: 200,
          body: {
            calls: [
              {
                id: "c-9",
                direction: "inbound",
                started_at: NOW,
                answered_at: NOW,
                ended_at: "2026-12-14T10:01:30Z",
                simulated: false,
                agent: { id: "u-1", full_name: "Sara Agent" },
                my_draft: true,
              },
            ],
          },
        };
      }
      if (url.startsWith("/api/v1/operations/quality/evaluations/")) {
        return { status: 200, body: { evaluations: [] } };
      }
      return undefined;
    });
    renderUi(<QualityPage />);
    expect(await screen.findByTestId("scorecard-pending")).toBeInTheDocument();
    const queue = await screen.findByTestId("qa-queue");
    expect(queue).toHaveTextContent("Sara Agent");
    expect(queue).toHaveTextContent("1:30");
    expect(within(queue).getByText("Draft")).toBeInTheDocument();
    expect(screen.getByText(/0–5, weight 1/)).toBeInTheDocument();
  });
});

describe("Switched-off and not-connected states", () => {
  const capture = { policy: "off", storage: "none", transcription: false, summary: false };

  it("shows one notice and no filters while recording is off and nothing was recorded", async () => {
    mockApi(["calls.view_operations"], ({ url }) =>
      url.startsWith("/api/v1/operations/recordings/")
        ? { status: 200, body: { capture, recordings: [], count: 0 } }
        : undefined,
    );
    renderUi(<RecordingsPage />);
    expect(await screen.findByTestId("recording-off")).toHaveTextContent(
      "Call recording is not enabled. Recordings will appear here once recording is switched on.",
    );
    expect(screen.queryByLabelText("Status")).toBeNull();
    expect(screen.queryByText("No recordings match these filters.")).toBeNull();
    expect(screen.queryByText(/No recordings/)).toBeNull();
  });

  it("keeps earlier recordings and their filters listed under the notice", async () => {
    mockApi(["calls.view_operations"], ({ url }) =>
      url.startsWith("/api/v1/operations/recordings/")
        ? {
            status: 200,
            body: {
              capture,
              recordings: [
                {
                  ...recording([]),
                  call: {
                    id: "c-1",
                    direction: "inbound",
                    status: "completed",
                    started_at: NOW,
                    agent: "Sara Agent",
                  },
                },
              ],
              count: 1,
            },
          }
        : undefined,
    );
    renderUi(<RecordingsPage />);
    expect(await screen.findByTestId("recording-off")).toBeInTheDocument();
    expect(await screen.findByTestId("recording")).toBeInTheDocument();
    expect(screen.getByLabelText("Status")).toBeInTheDocument();
  });

  it("shows one quality notice while the scorecard awaits approval and nothing exists yet", async () => {
    mockApi(["calls.view_operations", "quality.evaluate_calls"], ({ url }) => {
      if (url === "/api/v1/quality/scorecard/")
        return {
          status: 200,
          body: { version: "v1", approved: false, criteria: [], comment_max_length: 2000 },
        };
      if (url.startsWith("/api/v1/operations/quality/queue/"))
        return { status: 200, body: { calls: [] } };
      if (url.startsWith("/api/v1/operations/quality/evaluations/"))
        return { status: 200, body: { evaluations: [] } };
      return undefined;
    });
    renderUi(<QualityPage />);
    expect(await screen.findByTestId("quality-nothing-yet")).toBeInTheDocument();
    expect(screen.getByTestId("scorecard-pending")).toBeInTheDocument();
    expect(screen.queryByText("No answered calls are awaiting evaluation.")).toBeNull();
    expect(screen.queryByText("No evaluations yet.")).toBeNull();
  });

  it("collapses the live figures when no telephone service is connected, keeping call history", async () => {
    mockApi(["calls.view_operations"], ({ url }) =>
      url === "/api/v1/operations/overview/"
        ? {
            status: 200,
            body: {
              server_time: NOW,
              day_start: NOW,
              simulation: false,
              telephony: { configured: false, test_mode: false, state: "none", available: false },
              settings: { max_concurrent_calls: 3, queue_max_length: 10, wrap_up_seconds: 60 },
              agents: {
                total: 2,
                available: 0,
                busy: 0,
                on_call: 0,
                on_break: 0,
                wrap_up: 0,
                offline: 2,
              },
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
            },
          }
        : undefined,
    );
    renderUi(<OverviewPage />);
    expect(await screen.findByTestId("telephony-not-connected")).toHaveTextContent(
      "The telephone service is not connected. Live call figures will appear once it is connected.",
    );
    expect(screen.queryByTestId("agents-total")).toBeNull();
    expect(screen.queryByTestId("calls-incoming")).toBeNull();
    // Recent call history stays visible.
    expect(screen.getByText("Recent activity")).toBeInTheDocument();
  });
});
