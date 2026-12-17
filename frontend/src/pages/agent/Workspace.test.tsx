/**
 * Agent workspace building blocks: outcome shortcuts (never stealing keys from the dial pad,
 * keypad or text fields), single submission of an outcome, the after-call-work countdown, the
 * in-call keypad and the browser device-check helpers. The backend stays authoritative; these
 * tests check that the UI sends the right requests and only offers valid controls.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../../app/Providers";
import type { ActiveCall, Workspace } from "../../features/calls/api";
import {
  classifyMicrophoneError,
  looksLikeHeadset,
  releaseStream,
  unsupportedReason,
} from "../../features/media/devices";
import { providerMediaSession, unconnectedSession } from "../../features/media/session";
import i18n from "../../i18n";
import { Keypad } from "./CallPanels";
import { isTypingTarget, OutcomePanel, shortcutOutcome, WrapUpBar } from "./OutcomePanel";

const NOW = "2026-12-14T10:00:00Z";

interface Captured {
  method: string;
  url: string;
  body: unknown;
}
type Handler = (
  request: Captured,
) => { status: number; body: unknown } | Promise<{ status: number; body: unknown }> | undefined;

function mockFetch(handler: Handler) {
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
      const reply = (await handler(request)) ?? { status: 404, body: { detail: "not found" } };
      return new Response(JSON.stringify(reply.body), {
        status: reply.status,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
  return requests;
}

function renderWithProviders(ui: ReactNode) {
  const client = createQueryClient();
  client.setQueryDefaults([], { retry: false });
  return render(<Providers client={client}>{ui}</Providers>);
}

function activeCall(overrides: Partial<ActiveCall> = {}): ActiveCall {
  return {
    id: "c-1",
    direction: "inbound",
    status: "in_progress",
    remote_number: "+201001234567",
    agent: { id: "u-agent", full_name: "Agent One" },
    started_at: NOW,
    answered_at: NOW,
    ended_at: null,
    end_reason: "",
    on_hold: false,
    muted: false,
    simulated: true,
    total_seconds: 0,
    talk_seconds: 0,
    leg: "customer",
    parent_call_id: null,
    transfer_mode: "",
    queued_at: NOW,
    offered_at: NOW,
    callback_id: null,
    follow_up_id: null,
    transfer: null,
    transferred_from: null,
    ...overrides,
  };
}

const recordedOutcome = {
  id: "o-1",
  call_id: "c-1",
  outcome: "closed_without_saving",
  customer_reference: "",
  registration: "",
  customer_created: false,
  opportunity_id: null,
  note: "",
  recorded_at: NOW,
};

beforeEach(async () => {
  await i18n.changeLanguage("en");
  document.cookie = "ftec_csrftoken=test-token";
});

afterEach(async () => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  await i18n.changeLanguage("ar");
});

describe("Outcome shortcuts", () => {
  const key = (code: string, altKey = false) => ({
    key: code.replace(/^(Digit|Numpad)/, ""),
    code,
    altKey,
    ctrlKey: false,
    metaKey: false,
    shiftKey: false,
  });

  it("maps 6 to Save as lead and 4 to Close without saving after the call", () => {
    expect(shortcutOutcome(key("Digit6"), false)).toBe("interested");
    expect(shortcutOutcome(key("Numpad4"), false)).toBe("closed_without_saving");
    expect(shortcutOutcome(key("Digit5"), false)).toBeNull();
  });

  it("requires Alt during a call so plain digits stay free for the keypad", () => {
    expect(shortcutOutcome(key("Digit6"), true)).toBeNull();
    expect(shortcutOutcome(key("Digit6", true), true)).toBe("interested");
    expect(shortcutOutcome(key("Digit4", true), false)).toBeNull();
    expect(shortcutOutcome({ ...key("Digit6"), ctrlKey: true }, false)).toBeNull();
  });

  it("never treats typing in fields, the dial pad or the keypad as a shortcut", () => {
    document.body.innerHTML = `
      <input id="text" type="text" /><input id="check" type="checkbox" />
      <textarea id="area"></textarea><select id="sel"></select>
      <div data-dialpad><button id="dial">6</button></div>
      <div data-keypad><button id="pad">4</button></div>
      <button id="plain">x</button>`;
    const el = (id: string) => document.getElementById(id);
    expect(isTypingTarget(el("text"))).toBe(true);
    expect(isTypingTarget(el("area"))).toBe(true);
    expect(isTypingTarget(el("sel"))).toBe(true);
    expect(isTypingTarget(el("dial"))).toBe(true);
    expect(isTypingTarget(el("pad"))).toBe(true);
    expect(isTypingTarget(el("check"))).toBe(false);
    expect(isTypingTarget(el("plain"))).toBe(false);
    document.body.innerHTML = "";
  });
});

describe("Outcome panel", () => {
  it("selects with the shortcut and submits Close without saving exactly once", async () => {
    let release: (() => void) | undefined;
    const requests = mockFetch(({ method }) => {
      if (method === "GET") return { status: 200, body: { outcome: null } };
      return new Promise((resolve) => {
        release = () => resolve({ status: 201, body: { outcome: recordedOutcome } });
      });
    });
    renderWithProviders(<OutcomePanel callId="c-1" duringCall={false} />);
    await screen.findByTestId("outcome-form");

    fireEvent.keyDown(window, { key: "4", code: "Digit4" });
    const option = screen.getByRole("radio", { name: /Close without saving/ });
    expect(option).toBeChecked();

    const save = screen.getByRole("button", { name: "Save outcome" });
    fireEvent.click(save);
    fireEvent.click(save);
    fireEvent.submit(screen.getByTestId("outcome-form"));
    await waitFor(() => expect(requests.filter((r) => r.method === "POST")).toHaveLength(1));
    release?.();

    expect(await screen.findByTestId("outcome-recorded")).toHaveTextContent(
      "Outcome saved: Close without saving",
    );
    const post = requests.find((r) => r.method === "POST");
    expect(post?.url).toBe("/api/v1/agent/calls/c-1/outcome/");
    expect(post?.body).toEqual({ outcome: "closed_without_saving", note: "" });
  });

  it("ignores the plain shortcut while the agent types a note", async () => {
    mockFetch(() => ({ status: 200, body: { outcome: null } }));
    renderWithProviders(<OutcomePanel callId="c-1" duringCall={false} />);
    await screen.findByTestId("outcome-form");
    const note = screen.getByLabelText("Note");
    await userEvent.type(note, "6");
    expect(note).toHaveValue("6");
    expect(screen.getByRole("radio", { name: /Save as lead/ })).not.toBeChecked();
  });
});

describe("After-call work", () => {
  const workspace = (presence: Partial<Workspace["presence"]>): Workspace => ({
    server_time: NOW,
    simulation: true,
    telephony: { configured: true, test_mode: true, state: "simulated", available: true },
    settings: { wrap_up_seconds: 60, offer_timeout_seconds: 20, dialing_mode: "preview" },
    presence: {
      state: "wrap_up",
      since: NOW,
      wrap_up_until: null,
      wrap_up_call_id: "c-1",
      device_status: "ready",
      device_checked_at: NOW,
      ...presence,
    },
    active_call: null,
    recent_calls: [],
    clock_offset_ms: 0,
  });

  it("counts down on the server clock and ends early with Ready", async () => {
    const until = new Date(Date.now() + 45_000).toISOString();
    const requests = mockFetch(({ url }) =>
      url === "/api/v1/agent/presence/ready/"
        ? {
            status: 200,
            body: {
              state: "available",
              since: NOW,
              wrap_up_until: null,
              wrap_up_call_id: null,
              device_status: "ready",
              device_checked_at: NOW,
            },
          }
        : undefined,
    );
    renderWithProviders(<WrapUpBar data={workspace({ wrap_up_until: until })} />);
    expect(screen.getByTestId("wrap-up")).toHaveTextContent(/0:4[45] remaining/);
    await userEvent.click(screen.getByRole("button", { name: "Ready" }));
    await waitFor(() =>
      expect(requests.map((r) => `${r.method} ${r.url}`)).toContain(
        "POST /api/v1/agent/presence/ready/",
      ),
    );
  });

  it("renders nothing outside after-call work", () => {
    mockFetch(() => undefined);
    const { container } = renderWithProviders(
      <WrapUpBar data={workspace({ state: "available", wrap_up_until: null })} />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});

describe("In-call keypad", () => {
  it("sends tones in order on a connected call", async () => {
    const requests = mockFetch(({ method }) =>
      method === "POST" ? { status: 200, body: activeCall() } : undefined,
    );
    renderWithProviders(<Keypad call={activeCall()} />);
    await userEvent.click(screen.getByRole("button", { name: "Send tone 1" }));
    await userEvent.click(screen.getByRole("button", { name: "Send tone #" }));
    await waitFor(() => expect(requests).toHaveLength(2));
    expect(requests.map((r) => r.body)).toEqual([{ digits: "1" }, { digits: "#" }]);
    expect(requests[0]?.url).toBe("/api/v1/agent/calls/c-1/dtmf/");
  });

  it("is disabled while the call is on hold", () => {
    mockFetch(() => undefined);
    renderWithProviders(<Keypad call={activeCall({ on_hold: true })} />);
    expect(screen.getByRole("button", { name: "Send tone 5" })).toBeDisabled();
    expect(
      screen.getByText("Keypad tones are available on a connected call that is not on hold."),
    ).toBeInTheDocument();
  });
});

describe("Browser audio helpers", () => {
  it("classifies microphone failures without exposing raw errors", () => {
    expect(classifyMicrophoneError(new DOMException("x", "NotAllowedError"))).toBe("no_permission");
    expect(classifyMicrophoneError(new DOMException("x", "NotFoundError"))).toBe("no_microphone");
    expect(classifyMicrophoneError(new Error("boom"))).toBe("error");
  });

  it("refuses to check devices without a secure context or microphone API", () => {
    const base = {
      secureContext: true,
      microphone: true,
      deviceList: true,
      outputSelection: false,
      audioProcessing: true,
    };
    expect(unsupportedReason(base)).toBeNull();
    expect(unsupportedReason({ ...base, secureContext: false })).toBe("unsupported");
    expect(unsupportedReason({ ...base, microphone: false })).toBe("unsupported");
  });

  it("recognises headset labels and releases every track", () => {
    expect(looksLikeHeadset("Jabra Evolve2 Headset")).toBe(true);
    expect(looksLikeHeadset("Built-in Microphone")).toBe(false);
    const stop = vi.fn();
    releaseStream({ getTracks: () => [{ stop }, { stop }] } as unknown as MediaStream);
    expect(stop).toHaveBeenCalledTimes(2);
    expect(() => releaseStream(null)).not.toThrow();
  });

  it("reports call audio as not connected until a telephone provider supplies it", () => {
    expect(providerMediaSession()).toBe(unconnectedSession);
    expect(providerMediaSession().available).toBe(false);
  });
});
