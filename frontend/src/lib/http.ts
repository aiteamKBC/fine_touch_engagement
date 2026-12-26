/**
 * Typed HTTP client (Actions/API-client layer, T003).
 * Same-origin requests only (T018); responses are validated with Zod (T007) — the backend
 * remains the authority. Unsafe methods carry Django's CSRF token (T004).
 * Errors follow the T008 envelope: {"error": {"code", "message", "fields"}}.
 */
import { z } from "zod";

export const CSRF_COOKIE_NAME = "ftec_csrftoken";
const UNSAFE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

const errorEnvelope = z.object({
  error: z.object({
    code: z.string(),
    message: z.string(),
    fields: z.record(z.string(), z.array(z.string())).default({}),
  }),
});

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly fields: Record<string, string[]>;

  constructor(
    status: number,
    message: string,
    code = "error",
    fields: Record<string, string[]> = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.fields = fields;
  }
}

/**
 * The server answered, but its response does not match the expected contract. Kept distinct
 * from network failures so the interface does not report a connection problem.
 */
export class UnexpectedResponseError extends Error {
  readonly path: string;

  constructor(path: string, cause: z.ZodError) {
    super(`Unexpected response from ${path}`, { cause });
    this.name = "UnexpectedResponseError";
    this.path = path;
  }
}

export function readCookie(name: string): string | null {
  for (const part of document.cookie.split(";")) {
    const [key, ...rest] = part.trim().split("=");
    if (key === name) return decodeURIComponent(rest.join("="));
  }
  return null;
}

/** Endpoint that always sets the CSRF cookie (Django `ensure_csrf_cookie`). */
export const CSRF_BOOTSTRAP_PATH = "/api/v1/auth/session/";
let csrfBootstrap: Promise<void> | null = null;

/**
 * The CSRF token for an unsafe request. A page can POST before the app's first GET has set
 * the cookie: an activation or recovery link opened in a fresh browser checks its token on
 * load. Without a cookie, the request would go without a token and Django would answer 403.
 * So fetch the cookie first; concurrent callers share one request.
 */
async function csrfToken(): Promise<string | null> {
  const existing = readCookie(CSRF_COOKIE_NAME);
  if (existing) return existing;
  csrfBootstrap ??= fetch(CSRF_BOOTSTRAP_PATH, {
    method: "GET",
    headers: { Accept: "application/json" },
    credentials: "same-origin",
  })
    .then(
      () => undefined,
      () => undefined, // the real request below reports any network error
    )
    .finally(() => {
      csrfBootstrap = null;
    });
  await csrfBootstrap;
  return readCookie(CSRF_COOKIE_NAME);
}

export interface RequestOptions extends Omit<RequestInit, "body"> {
  /** Non-2xx statuses whose JSON body is still a valid, schema-conforming payload. */
  acceptStatuses?: number[];
  /** JSON-serialisable request body. */
  json?: unknown;
  body?: RequestInit["body"];
}

/**
 * Employee activity for the idle timeout (S-02): a request made while nobody has used the page
 * for IDLE_AFTER_MS (background refresh of an unattended screen) is marked, and the server does
 * not count it as activity. Only the time of the last interaction is kept, in memory.
 */
export const IDLE_AFTER_MS = 60_000;
let lastInteraction = Date.now();
if (typeof window !== "undefined") {
  const mark = () => {
    lastInteraction = Date.now();
  };
  for (const name of ["pointerdown", "keydown", "wheel", "touchstart"] as const) {
    window.addEventListener(name, mark, { capture: true, passive: true });
  }
}

export function isIdle(now = Date.now()): boolean {
  return now - lastInteraction >= IDLE_AFTER_MS;
}

async function send(path: string, { acceptStatuses = [], json, ...init }: RequestOptions) {
  const method = (init.method ?? (json === undefined ? "GET" : "POST")).toUpperCase();
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  headers.set("Accept-Language", document.documentElement.lang || "ar");
  if (method === "GET" && isIdle()) headers.set("X-FTEC-Activity", "idle");
  if (UNSAFE_METHODS.has(method)) {
    const token = await csrfToken();
    if (token) headers.set("X-CSRFToken", token);
  }
  let body = init.body;
  if (json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(json);
  }

  const response = await fetch(path, {
    ...init,
    body,
    method,
    headers,
    credentials: "same-origin",
  });
  if (!response.ok && !acceptStatuses.includes(response.status)) {
    let parsed: z.infer<typeof errorEnvelope> | null;
    try {
      parsed = errorEnvelope.parse(await response.json());
    } catch {
      parsed = null;
    }
    throw new ApiError(
      response.status,
      parsed?.error.message ?? `Request failed with status ${response.status}`,
      parsed?.error.code ?? "error",
      parsed?.error.fields ?? {},
    );
  }
  return response;
}

export async function requestJson<S extends z.ZodType>(
  path: string,
  schema: S,
  options: RequestOptions = {},
): Promise<z.infer<S>> {
  const response = await send(path, options);
  const body: unknown = await response.json();
  const result = schema.safeParse(body);
  if (!result.success) throw new UnexpectedResponseError(path, result.error);
  return result.data;
}

/** For endpoints that answer 204 No Content. */
export async function requestVoid(path: string, options: RequestOptions = {}): Promise<void> {
  await send(path, options);
}

/**
 * A file download (business exports, 2026-12-18): the body and the server's file name. Errors
 * are raised exactly as for `requestJson` (translated messages, never a downloaded error page).
 */
export async function requestFile(path: string): Promise<{ blob: Blob; filename: string }> {
  const response = await send(path, {});
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = /filename="([^"]+)"/.exec(disposition);
  return { blob: await response.blob(), filename: match?.[1] ?? "export" };
}
