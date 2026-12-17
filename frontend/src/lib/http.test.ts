import { afterEach, describe, expect, it, vi } from "vitest";
import { z } from "zod";

import {
  ApiError,
  CSRF_BOOTSTRAP_PATH,
  CSRF_COOKIE_NAME,
  requestJson,
  UnexpectedResponseError,
} from "./http";

const schema = z.object({ ok: z.boolean() });

function stubFetch(status: number, body: unknown) {
  const fetchMock = vi.fn().mockResolvedValue(
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  vi.unstubAllGlobals();
  document.cookie = `${CSRF_COOKIE_NAME}=; expires=Thu, 01 Jan 1970 00:00:00 GMT`;
});

describe("requestJson", () => {
  it("validates successful responses with Zod", async () => {
    stubFetch(200, { ok: true });
    await expect(requestJson("/api/v1/x/", schema)).resolves.toEqual({ ok: true });
  });

  it("rejects payloads that do not match the contract", async () => {
    stubFetch(200, { ok: "yes" });
    const failure = requestJson("/api/v1/x/", schema);
    // A contract mismatch is its own error type, never reported as a network failure.
    await expect(failure).rejects.toBeInstanceOf(UnexpectedResponseError);
    await expect(failure).rejects.not.toBeInstanceOf(ApiError);
  });

  it("throws ApiError for unexpected statuses", async () => {
    stubFetch(403, { detail: "nope" });
    await expect(requestJson("/api/v1/x/", schema)).rejects.toBeInstanceOf(ApiError);
  });

  it("accepts explicitly allowed non-2xx statuses", async () => {
    stubFetch(503, { ok: false });
    await expect(requestJson("/api/v1/x/", schema, { acceptStatuses: [503] })).resolves.toEqual({
      ok: false,
    });
  });

  it("sends same-origin credentials and the CSRF header on unsafe methods only", async () => {
    document.cookie = `${CSRF_COOKIE_NAME}=token123`;
    const fetchMock = stubFetch(200, { ok: true });

    await requestJson("/api/v1/x/", schema, { method: "POST" });
    const [, postInit] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(postInit.credentials).toBe("same-origin");
    expect(new Headers(postInit.headers).get("X-CSRFToken")).toBe("token123");

    fetchMock.mockResolvedValueOnce(new Response(JSON.stringify({ ok: true })));
    await requestJson("/api/v1/x/", schema);
    const [, getInit] = fetchMock.mock.calls[1] as [string, RequestInit];
    expect(new Headers(getInit.headers).has("X-CSRFToken")).toBe(false);
  });
});

describe("CSRF bootstrap (activation-link regression, 2026-12-12)", () => {
  // A fresh browser opening an activation link POSTs before any GET has set the CSRF cookie.
  function stubBackendSettingCookie() {
    const fetchMock = vi.fn((url: string) => {
      if (url === CSRF_BOOTSTRAP_PATH) document.cookie = `${CSRF_COOKIE_NAME}=fresh-token`;
      return Promise.resolve(new Response(JSON.stringify({ ok: true })));
    });
    vi.stubGlobal("fetch", fetchMock);
    return fetchMock;
  }

  it("fetches the CSRF cookie before an unsafe request when none exists", async () => {
    const fetchMock = stubBackendSettingCookie();
    await requestJson("/api/v1/auth/invitations/inspect/", schema, { json: { token: "t" } });
    const urls = fetchMock.mock.calls.map(([url]) => url);
    expect(urls).toEqual([CSRF_BOOTSTRAP_PATH, "/api/v1/auth/invitations/inspect/"]);
    const [, postInit] = fetchMock.mock.calls[1] as unknown as [string, RequestInit];
    expect(new Headers(postInit.headers).get("X-CSRFToken")).toBe("fresh-token");
  });

  it("shares one bootstrap between concurrent requests and skips it when the cookie exists", async () => {
    const fetchMock = stubBackendSettingCookie();
    await Promise.all([
      requestJson("/api/v1/a/", schema, { method: "POST" }),
      requestJson("/api/v1/b/", schema, { method: "POST" }),
    ]);
    await requestJson("/api/v1/c/", schema, { method: "POST" });
    const bootstraps = fetchMock.mock.calls.filter(([url]) => url === CSRF_BOOTSTRAP_PATH);
    expect(bootstraps).toHaveLength(1);
  });
});

describe("error envelope", () => {
  it("exposes the T008 error code and field messages", async () => {
    stubFetch(400, {
      error: { code: "weak_password", message: "Too weak", fields: { password: ["Too short"] } },
    });
    const error = await requestJson("/api/v1/x/", schema, { json: {} }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).code).toBe("weak_password");
    expect((error as ApiError).fields.password).toEqual(["Too short"]);
  });

  it("sends JSON bodies as POST with a content type", async () => {
    document.cookie = `${CSRF_COOKIE_NAME}=token123`; // no CSRF bootstrap request in this test
    const fetchMock = stubFetch(200, { ok: true });
    await requestJson("/api/v1/x/", schema, { json: { a: 1 } });
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("Content-Type")).toBe("application/json");
    expect(init.body).toBe('{"a":1}');
  });
});
