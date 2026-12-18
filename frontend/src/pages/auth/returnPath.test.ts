/** Deep links after sign-in: only same-application paths are followed (never another site). */
import { describe, expect, it } from "vitest";

import { nextPathFor, safeReturnPath } from "./LoginPage";

describe("safeReturnPath", () => {
  it("keeps an internal path with its query", () => {
    expect(safeReturnPath("/crm/sales?status=open")).toBe("/crm/sales?status=open");
  });

  it.each([
    undefined,
    null,
    42,
    "",
    "crm/sales",
    "https://example.com/",
    "//example.com/",
    "/\\example.com",
    "/\t/example.com",
    "/\n/example.com",
    "/login",
    "/login/mfa",
    "/activate?token=x",
    "/reset-password#x",
    `/${"a".repeat(2001)}`,
  ])("refuses %j", (value) => {
    expect(safeReturnPath(value)).toBeNull();
  });
});

describe("nextPathFor", () => {
  const user = { role: "agent" } as never;

  it("sends a pending sign-in to the verification step", () => {
    expect(nextPathFor({ state: "mfa_required" } as never, "/crm")).toBe("/login/mfa");
    expect(nextPathFor({ state: "mfa_enrollment_required" } as never, "/crm")).toBe(
      "/login/mfa/setup",
    );
  });

  it("returns to the requested page once signed in", () => {
    expect(nextPathFor({ state: "authenticated", user } as never, "/crm/customers")).toBe(
      "/crm/customers",
    );
  });
});
