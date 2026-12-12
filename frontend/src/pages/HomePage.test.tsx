/**
 * System status page (owner decision 2026-12-12, "Restrict System Status Access"): detailed
 * diagnostics for Super Admins only. The backend enforces access (MFA-verified Super Admin);
 * these tests check the UX guard, that other users never request the diagnostics, and rendering.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n, { LANGUAGE_STORAGE_KEY } from "../i18n";

const STATUS_URL = "/api/v1/system/status/";

const healthy = {
  status: "ok",
  checks: { database: "ok", redis: "ok" },
  version: "0.1.0",
  time: "2026-07-01T12:00:00Z",
};

const admin = {
  id: "u-admin",
  email: "admin@example.com",
  full_name: "Owner Admin",
  role: "super_admin",
  preferred_language: "ar",
  permissions: ["accounts.manage_users", "audit.view_auditevent"],
  mfa_enabled: true,
  last_login: null,
};
const agent = {
  ...admin,
  id: "u-agent",
  email: "agent@example.com",
  full_name: "Agent One",
  role: "agent",
  permissions: ["accounts.access_agent_workspace"],
  mfa_enabled: false,
};

type Reply = { status: number; body: unknown } | "network-error";

/** Mocks the session, the account language save and the system status endpoint. */
function mockApi(session: unknown, status: Reply = { status: 200, body: healthy }) {
  const urls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init: RequestInit = {}) => {
      const [url = ""] = (typeof input === "string" ? input : input.toString()).split("?");
      urls.push(url);
      let reply: Reply = { status: 404, body: { error: { code: "not_found" } } };
      if (url === "/api/v1/auth/session/") reply = { status: 200, body: session };
      else if (url === STATUS_URL) reply = status;
      else if (url === "/api/v1/auth/me/" && init.method === "PATCH") {
        const { preferred_language } = JSON.parse(String(init.body)) as {
          preferred_language: string;
        };
        reply = { status: 200, body: { ...admin, preferred_language } };
      }
      if (reply === "network-error") return Promise.reject(new TypeError("Failed to fetch"));
      return Promise.resolve(new Response(JSON.stringify(reply.body), { status: reply.status }));
    }),
  );
  return urls;
}

const signedIn = (user: unknown) => ({ state: "authenticated", user });

function renderApp(path = "/status") {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <Providers client={createQueryClient()}>
      <RouterProvider router={router} />
    </Providers>,
  );
  return router;
}

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("ar");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("System status access", () => {
  it("sends anonymous visitors to sign-in without requesting diagnostics", async () => {
    const urls = mockApi({ state: "anonymous", user: null });
    const router = renderApp();
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(urls).not.toContain(STATUS_URL);
    expect(urls).not.toContain("/api/v1/health/");
  });

  it("sends Agents to their workspace without requesting diagnostics", async () => {
    const urls = mockApi(signedIn(agent));
    const router = renderApp();
    await waitFor(() => expect(router.state.location.pathname).toBe("/agent"));
    expect(urls).not.toContain(STATUS_URL);
  });

  it("sends a Super Admin who has not completed MFA to the MFA step", async () => {
    const urls = mockApi({ state: "mfa_required", user: null });
    const router = renderApp();
    await waitFor(() => expect(router.state.location.pathname).toBe("/login/mfa"));
    expect(urls).not.toContain(STATUS_URL);
  });

  it("is not part of the public sign-in screens", async () => {
    mockApi({ state: "anonymous", user: null });
    renderApp("/login");
    expect(await screen.findByRole("heading", { name: "تسجيل الدخول" })).toBeInTheDocument();
    expect(screen.queryByText("حالة النظام")).not.toBeInTheDocument();
  });
});

describe("System status for a Super Admin", () => {
  it("renders Arabic, right-to-left, by default (B009)", async () => {
    mockApi(signedIn(admin));
    renderApp();
    expect(
      await screen.findByRole("heading", { level: 1, name: "حالة النظام" }),
    ).toBeInTheDocument();
    expect(document.documentElement.dir).toBe("rtl");
    expect(document.documentElement.lang).toBe("ar");
    expect(await screen.findAllByText("يعمل")).toHaveLength(3);
  });

  it("shows server time in Cairo with Western digits (B009, B010)", async () => {
    mockApi(signedIn(admin));
    renderApp();
    const time = await screen.findByTestId("server-time");
    expect(time).toHaveTextContent("15:00");
    expect(time.textContent).not.toMatch(/[٠-٩]/);
  });

  it("switches to English, left-to-right, and persists the choice", async () => {
    mockApi(signedIn(admin));
    renderApp();
    await userEvent.click(await screen.findByRole("radio", { name: "English" }));
    await waitFor(() => expect(document.documentElement.dir).toBe("ltr"));
    expect(
      await screen.findByRole("heading", { level: 1, name: "System status" }),
    ).toBeInTheDocument();
    expect(window.localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBe("en");
  });

  it("reports a degraded backend from a 503 status response", async () => {
    mockApi(signedIn(admin), {
      status: 503,
      body: { ...healthy, status: "degraded", checks: { database: "ok", redis: "unavailable" } },
    });
    renderApp();
    expect(await screen.findByText("يعمل جزئيًا")).toBeInTheDocument();
    expect(screen.getByText("غير متاح")).toBeInTheDocument();
  });

  it("shows a cloud dependency that is not provisioned yet", async () => {
    mockApi(signedIn(admin), {
      status: 503,
      body: { ...healthy, status: "degraded", checks: { database: "ok", redis: "not_configured" } },
    });
    renderApp();
    expect(await screen.findByText("غير مُهيّأ")).toBeInTheDocument();
  });

  it("reports an unreachable backend", async () => {
    mockApi(signedIn(admin), "network-error");
    renderApp();
    expect(await screen.findByRole("alert")).toHaveTextContent("تعذّر الاتصال بالخادم");
  });

  it("shows no diagnostics when the backend refuses access", async () => {
    mockApi(signedIn(admin), {
      status: 403,
      body: { error: { code: "permission_denied", message: "", fields: {} } },
    });
    renderApp();
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.queryByText("يعمل")).not.toBeInTheDocument();
    expect(screen.queryByText("0.1.0")).not.toBeInTheDocument();
  });
});

describe("Not found", () => {
  it("renders the not-found page for unknown routes", () => {
    mockApi({ state: "anonymous", user: null });
    renderApp("/does-not-exist");
    expect(screen.getByRole("heading", { name: "الصفحة غير موجودة" })).toBeInTheDocument();
  });
});
