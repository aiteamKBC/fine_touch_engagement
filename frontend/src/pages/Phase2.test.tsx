/**
 * Phase 2 UI flows with a mocked API (no backend). The backend remains authoritative; these tests
 * check routing, guards, forms and that tokens/links are handled safely in the browser.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n from "../i18n";

type Handler = (init: RequestInit) => { status: number; body?: unknown };

const agent = {
  id: "u-agent",
  email: "agent@example.com",
  full_name: "Agent One",
  role: "agent",
  preferred_language: "ar",
  permissions: ["accounts.access_agent_workspace"],
  mfa_enabled: false,
  last_login: null,
};
const admin = {
  ...agent,
  id: "u-admin",
  email: "admin@example.com",
  full_name: "Owner Admin",
  role: "super_admin",
  permissions: ["accounts.manage_users", "audit.view_auditevent"],
  mfa_enabled: true,
};
const anonymous = { state: "anonymous", user: null };

function mockApi(routesTable: Record<string, Handler>) {
  const calls: { url: string; init: RequestInit }[] = [];
  const fetchMock = vi.fn((input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = typeof input === "string" ? input : input.toString();
    const method = (init.method ?? "GET").toUpperCase();
    calls.push({ url, init });
    const handler = routesTable[`${method} ${url.split("?")[0]}`];
    const result = handler
      ? handler(init)
      : { status: 404, body: { error: { code: "not_found", message: "", fields: {} } } };
    return Promise.resolve(
      new Response(result.body === undefined ? null : JSON.stringify(result.body), {
        status: result.status,
      }),
    );
  });
  vi.stubGlobal("fetch", fetchMock);
  return calls;
}

function renderAt(path: string) {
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

describe("Sign-in", () => {
  it("sends anonymous visitors to the Arabic sign-in page", async () => {
    mockApi({ "GET /api/v1/auth/session/": () => ({ status: 200, body: anonymous }) });
    const router = renderAt("/");
    expect(await screen.findByRole("heading", { name: "تسجيل الدخول" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
    expect(document.documentElement.dir).toBe("rtl");
  });

  it("signs an agent in and opens the agent workspace", async () => {
    let state: unknown = anonymous;
    const calls = mockApi({
      "GET /api/v1/auth/session/": () => ({ status: 200, body: state }),
      "POST /api/v1/auth/login/": () => {
        state = { state: "authenticated", user: agent };
        return { status: 200, body: state };
      },
    });
    const router = renderAt("/login");
    await userEvent.type(await screen.findByLabelText("البريد الإلكتروني"), "agent@example.com");
    await userEvent.type(screen.getByLabelText("كلمة المرور"), "Correct-Horse-9");
    await userEvent.click(screen.getByRole("button", { name: "دخول" }));
    expect(await screen.findByRole("heading", { name: "مرحبًا Agent One" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/agent");
    expect(screen.queryByRole("link", { name: "الموظفون" })).not.toBeInTheDocument();
    const login = calls.find((c) => c.url === "/api/v1/auth/login/");
    expect(JSON.parse(String(login?.init.body))).toEqual({
      email: "agent@example.com",
      password: "Correct-Horse-9",
    });
  });

  it("shows a generic Arabic error for wrong credentials", async () => {
    mockApi({
      "GET /api/v1/auth/session/": () => ({ status: 200, body: anonymous }),
      "POST /api/v1/auth/login/": () => ({
        status: 401,
        body: { error: { code: "authentication_failed", message: "x", fields: {} } },
      }),
    });
    renderAt("/login");
    await userEvent.type(await screen.findByLabelText("البريد الإلكتروني"), "a@example.com");
    await userEvent.type(screen.getByLabelText("كلمة المرور"), "wrong-password");
    await userEvent.click(screen.getByRole("button", { name: "دخول" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "البريد الإلكتروني أو كلمة المرور غير صحيحة",
    );
  });

  it("requires the MFA step for Super Admins", async () => {
    let state: unknown = anonymous;
    mockApi({
      "GET /api/v1/auth/session/": () => ({ status: 200, body: state }),
      "POST /api/v1/auth/login/": () => {
        state = { state: "mfa_required", user: null };
        return { status: 200, body: state };
      },
    });
    const router = renderAt("/login");
    await userEvent.type(await screen.findByLabelText("البريد الإلكتروني"), "admin@example.com");
    await userEvent.type(screen.getByLabelText("كلمة المرور"), "Correct-Horse-9");
    await userEvent.click(screen.getByRole("button", { name: "دخول" }));
    expect(await screen.findByRole("heading", { name: "التحقق بخطوتين" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login/mfa");
  });
});

describe("Guards", () => {
  it("keeps agents out of the Super Admin workspace (UX guard)", async () => {
    mockApi({
      "GET /api/v1/auth/session/": () => ({
        status: 200,
        body: { state: "authenticated", user: agent },
      }),
    });
    const router = renderAt("/admin/users");
    await waitFor(() => expect(router.state.location.pathname).toBe("/agent"));
  });

  it("forces Super Admins without MFA to the setup page", async () => {
    mockApi({
      "GET /api/v1/auth/session/": () => ({
        status: 200,
        body: { state: "mfa_enrollment_required", user: null },
      }),
    });
    const router = renderAt("/admin/users");
    await waitFor(() => expect(router.state.location.pathname).toBe("/login/mfa/setup"));
    expect(
      await screen.findByRole("heading", { name: "إعداد التحقق بخطوتين" }),
    ).toBeInTheDocument();
  });

  it("shows a server-generated QR code and keeps the manual setup key", async () => {
    const svg = '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0,0H1V1H0z"/></svg>';
    mockApi({
      "GET /api/v1/auth/session/": () => ({
        status: 200,
        body: { state: "mfa_enrollment_required", user: null },
      }),
      "POST /api/v1/auth/mfa/enrollment/": () => ({
        status: 200,
        body: {
          secret: "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
          provisioning_uri: "otpauth://totp/x?secret=JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
          qr_svg: svg,
        },
      }),
    });
    renderAt("/login/mfa/setup");
    await userEvent.click(
      await screen.findByRole("button", { name: "إظهار رمز QR ومفتاح الإعداد" }),
    );
    const qr = await screen.findByRole("img", { name: "رمز QR لتطبيق المصادقة" });
    // Rendered as an <img> data URL: no external QR service, and the SVG cannot run script.
    expect(qr.getAttribute("src")).toBe(`data:image/svg+xml;base64,${window.btoa(svg)}`);
    expect(screen.getByTestId("mfa-secret")).toHaveTextContent("JBSW Y3DP");
  });
});

describe("Single-use links", () => {
  it("activation reads the token from the fragment, hides it and sends it only in the body", async () => {
    window.history.replaceState(null, "", "/activate#token=secret-token-123");
    const calls = mockApi({
      "GET /api/v1/auth/session/": () => ({ status: 200, body: anonymous }),
      "POST /api/v1/auth/invitations/inspect/": () => ({
        status: 200,
        body: { email: "new@example.com", full_name: "New Agent" },
      }),
      "POST /api/v1/auth/invitations/accept/": () => ({
        status: 200,
        body: { email: "new@example.com" },
      }),
    });
    renderAt("/activate");
    expect(await screen.findByText("new@example.com")).toBeInTheDocument();
    expect(window.location.hash).toBe("");
    await userEvent.type(screen.getByLabelText("كلمة المرور الجديدة"), "A-Strong-Password-42");
    await userEvent.type(screen.getByLabelText("تأكيد كلمة المرور"), "A-Strong-Password-42");
    await userEvent.click(screen.getByRole("button", { name: "تفعيل الحساب" }));
    expect(await screen.findByText("تم تفعيل حسابك. يمكنك الآن تسجيل الدخول.")).toBeInTheDocument();
    const accept = calls.find((c) => c.url === "/api/v1/auth/invitations/accept/");
    expect(JSON.parse(String(accept?.init.body))).toEqual({
      token: "secret-token-123",
      password: "A-Strong-Password-42",
    });
    expect(calls.every((c) => !c.url.includes("secret-token-123"))).toBe(true);
  });

  it("activation link opened in a fresh browser (no CSRF cookie yet) shows the password form", async () => {
    // Regression 2026-12-12: the inspect POST raced the first GET that sets the CSRF cookie,
    // got 403 "CSRF cookie not set" and the page reported a valid link as invalid.
    document.cookie = "ftec_csrftoken=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
    window.history.replaceState(null, "", "/activate#token=valid-token-456");
    const calls = mockApi({
      "GET /api/v1/auth/session/": () => {
        document.cookie = "ftec_csrftoken=server-issued";
        return { status: 200, body: anonymous };
      },
      "POST /api/v1/auth/invitations/inspect/": (init) =>
        new Headers(init.headers).get("X-CSRFToken") === "server-issued"
          ? { status: 200, body: { email: "owner@example.com", full_name: "Owner" } }
          : {
              status: 403,
              body: {
                error: {
                  code: "permission_denied",
                  message: "CSRF Failed: CSRF cookie not set.",
                  fields: {},
                },
              },
            },
    });
    renderAt("/activate");
    expect(await screen.findByText("owner@example.com")).toBeInTheDocument();
    expect(screen.getByLabelText("كلمة المرور الجديدة")).toBeInTheDocument();
    expect(screen.queryByText(/الرابط غير صالح/)).not.toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith("/invitations/accept/"))).toBe(false);
    document.cookie = "ftec_csrftoken=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
  });

  it("does not call a link invalid when the check failed for another reason", async () => {
    window.history.replaceState(null, "", "/activate#token=t2");
    mockApi({
      "GET /api/v1/auth/session/": () => ({ status: 200, body: anonymous }),
      "POST /api/v1/auth/invitations/inspect/": () => ({
        status: 429,
        body: { error: { code: "throttled", message: "Too many requests.", fields: {} } },
      }),
    });
    renderAt("/activate");
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(screen.queryByText(/الرابط غير صالح/)).not.toBeInTheDocument();
  });

  it("rejects mismatched passwords before calling the server", async () => {
    window.history.replaceState(null, "", "/reset-password#token=t1");
    const calls = mockApi({
      "GET /api/v1/auth/session/": () => ({ status: 200, body: anonymous }),
      "POST /api/v1/auth/password-reset/inspect/": () => ({
        status: 200,
        body: { email: "a@example.com", full_name: "A" },
      }),
    });
    renderAt("/reset-password");
    await userEvent.type(
      await screen.findByLabelText("كلمة المرور الجديدة"),
      "A-Strong-Password-42",
    );
    await userEvent.type(screen.getByLabelText("تأكيد كلمة المرور"), "Different-Password-42");
    await userEvent.click(screen.getByRole("button", { name: "حفظ كلمة المرور الجديدة" }));
    expect(await screen.findByText("كلمتا المرور غير متطابقتين.")).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith("/complete/"))).toBe(false);
  });
});

describe("Super Admin user management", () => {
  const listed = {
    id: "u-1",
    email: "agent@example.com",
    full_name: "Agent One",
    role: "agent",
    status: "active",
    preferred_language: "ar",
    mfa_enabled: false,
    locked: false,
    has_active_session: false,
    last_login: null,
    date_joined: "2026-12-12T10:00:00Z",
  };
  const detail = {
    ...listed,
    suspended_at: null,
    locked_until: null,
    invitation: null,
    session: null,
  };

  it("lists employees with status badges", async () => {
    mockApi({
      "GET /api/v1/auth/session/": () => ({
        status: 200,
        body: { state: "authenticated", user: admin },
      }),
      "GET /api/v1/users/": () => ({
        status: 200,
        body: { next: null, previous: null, results: [listed] },
      }),
    });
    renderAt("/admin/users");
    expect(await screen.findByRole("link", { name: "Agent One" })).toBeInTheDocument();
    expect(
      within(screen.getByRole("row", { name: /Agent One/ })).getByText("نشط"),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "سجل التدقيق" })).toBeInTheDocument();
  });

  it("creates an employee and shows the activation link once", async () => {
    const calls = mockApi({
      "GET /api/v1/auth/session/": () => ({
        status: 200,
        body: { state: "authenticated", user: admin },
      }),
      "POST /api/v1/users/": () => ({
        status: 201,
        body: {
          user: { ...detail, status: "invited" },
          invitation: { path: "/activate#token=abc", expires_at: "2026-12-14T10:00:00Z" },
        },
      }),
    });
    renderAt("/admin/users/new");
    await userEvent.type(await screen.findByLabelText("الاسم الكامل"), "Agent One");
    await userEvent.type(screen.getByLabelText("البريد الإلكتروني"), "agent@example.com");
    await userEvent.click(screen.getByRole("button", { name: "إنشاء الحساب وإصدار رابط التفعيل" }));
    const link = await screen.findByRole("textbox", { name: "رابط التفعيل" });
    expect(link).toHaveValue(`${window.location.origin}/activate#token=abc`);
    const create = calls.find((c) => c.url === "/api/v1/users/" && c.init.method === "POST");
    expect(JSON.parse(String(create?.init.body))).toMatchObject({
      role: "agent",
      preferred_language: "ar",
    });
  });

  it("hides self-destructive actions on the admin's own account", async () => {
    mockApi({
      "GET /api/v1/auth/session/": () => ({
        status: 200,
        body: { state: "authenticated", user: admin },
      }),
      "GET /api/v1/users/u-admin/": () => ({
        status: 200,
        body: {
          ...detail,
          id: "u-admin",
          full_name: "Owner Admin",
          role: "super_admin",
          mfa_enabled: true,
        },
      }),
      "GET /api/v1/users/u-admin/audit/": () => ({ status: 200, body: { results: [] } }),
    });
    renderAt("/admin/users/u-admin");
    expect(await screen.findByRole("heading", { name: "Owner Admin" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "إيقاف الحساب" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "إعادة ضبط التحقق بخطوتين" }),
    ).not.toBeInTheDocument();
    expect(screen.getByText(/لا يمكنك تغيير دورك/)).toBeInTheDocument();
  });

  it("offers no in-app password or MFA recovery for another Super Admin", async () => {
    mockApi({
      "GET /api/v1/auth/session/": () => ({
        status: 200,
        body: { state: "authenticated", user: admin },
      }),
      "GET /api/v1/users/u-2/": () => ({
        status: 200,
        body: {
          ...detail,
          id: "u-2",
          full_name: "Second Admin",
          role: "super_admin",
          mfa_enabled: true,
          privileged: true,
        },
      }),
      "GET /api/v1/users/u-2/audit/": () => ({ status: 200, body: { results: [] } }),
    });
    renderAt("/admin/users/u-2");
    expect(await screen.findByRole("heading", { name: "Second Admin" })).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "إصدار رابط استعادة كلمة المرور" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "إعادة ضبط التحقق بخطوتين" }),
    ).not.toBeInTheDocument();
    expect(screen.getByText(/إجراء الطوارئ المُسجَّل/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "إيقاف الحساب" })).toBeInTheDocument();
  });
});
