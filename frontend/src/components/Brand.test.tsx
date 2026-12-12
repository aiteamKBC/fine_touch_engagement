/**
 * Brand identity presentation tests: official logo variants and proportions, brand shell in the
 * public and signed-in layouts, and WCAG contrast of the design tokens (read from index.css).
 */
import { readFileSync } from "node:fs";

import { render, screen } from "@testing-library/react";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import i18n from "../i18n";
import { BrandLogo } from "./BrandLogo";
import { initials } from "./ui";

// Read the design system as text (Vitest stubs CSS imports, including `?raw`).
// Path is relative to the frontend package root, where Vitest runs.
const designSystem = readFileSync("src/index.css", "utf8");

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("ar");
});
afterEach(() => vi.unstubAllGlobals());

function renderAt(path: string, session: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      const body = url.startsWith("/api/v1/auth/session/")
        ? session
        : { next: null, previous: null, results: [] };
      return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
    }),
  );
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <Providers client={createQueryClient()}>
      <RouterProvider router={router} />
    </Providers>,
  );
}

describe("BrandLogo", () => {
  it("uses the official variant for the background and keeps the 291:200 proportions", () => {
    render(
      <>
        <BrandLogo background="light" height={40} />
        <BrandLogo background="dark" height={96} />
      </>,
    );
    const [onLight, onDark] = screen.getAllByRole("img", { name: "كنت فاين تاتش" });
    expect(onLight).toHaveAttribute("data-variant", "light");
    expect(onLight?.getAttribute("src")).toContain("kent-logo-on-light");
    expect(onDark?.getAttribute("src")).toContain("kent-logo-on-dark");
    expect(onLight).toHaveAttribute("width", "58"); // round(40 × 291/200)
    expect(onDark).toHaveAttribute("width", "140"); // round(96 × 291/200)
  });

  it("has an English alternative text", async () => {
    await i18n.changeLanguage("en");
    render(<BrandLogo background="light" />);
    expect(screen.getByRole("img", { name: "Kent Fine Touch" })).toBeInTheDocument();
  });
});

describe("Brand shell", () => {
  it("shows the official logo on the sign-in page", async () => {
    renderAt("/login", { state: "anonymous", user: null });
    expect(await screen.findByRole("heading", { name: "تسجيل الدخول" })).toBeInTheDocument();
    const logos = screen.getAllByRole("img", { name: "كنت فاين تاتش" });
    expect(logos.map((logo) => logo.dataset.variant).sort()).toEqual(["dark", "light"]);
  });

  it("shows the logo on the dark sidebar and a skip link in the signed-in shell", async () => {
    renderAt("/admin/users", {
      state: "authenticated",
      user: {
        id: "u-admin",
        email: "admin@example.com",
        full_name: "Owner Admin",
        role: "super_admin",
        preferred_language: "ar",
        permissions: ["accounts.manage_users", "audit.view_auditevent"],
        mfa_enabled: true,
        last_login: null,
      },
    });
    expect(await screen.findByRole("heading", { name: "الموظفون" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "كنت فاين تاتش" })).toHaveAttribute(
      "data-variant",
      "dark",
    );
    expect(screen.getByRole("link", { name: "انتقل إلى المحتوى الرئيسي" })).toHaveAttribute(
      "href",
      "#main",
    );
  });
});

describe("Avatar initials (presentational)", () => {
  it("uses the first and last names, in any script", () => {
    expect(initials("Engagement Admin")).toBe("EA");
    expect(initials("  Sample  Agent One ")).toBe("SO");
    expect(initials("مريم")).toBe("م");
    expect(initials("أحمد علي")).toBe("أع");
    expect(initials("")).toBe("");
  });
});

describe("Centralised design system", () => {
  it("components use brand tokens, not raw palette colours", () => {
    const sources = import.meta.glob(["../**/*.tsx", "!../**/*.test.tsx"], {
      query: "?raw",
      import: "default",
      eager: true,
    }) as Record<string, string>;
    const raw =
      /\b(?:bg|text|border|ring|outline|fill|stroke|decoration)-(?:stone|emerald|red|amber|sky|gray|slate|zinc|neutral|green|blue|yellow|orange)-\d{2,3}\b|\b(?:bg|text)-(?:white|black)\b|#[0-9a-fA-F]{3,8}\b/;
    const offenders = Object.entries(sources)
      .filter(([, code]) => raw.test(code))
      .map(([file]) => file);
    expect(Object.keys(sources).length).toBeGreaterThan(10);
    expect(offenders).toEqual([]);
  });
});

// ---- Contrast of the design tokens (WCAG 2.2: 4.5:1 text, 3:1 large text / UI boundaries) ----
function token(name: string): string {
  const match = new RegExp(`--color-${name}:\\s*(#[0-9a-fA-F]{6})\\b`).exec(designSystem);
  if (!match?.[1]) throw new Error(`token --color-${name} not found as a hex value`);
  return match[1];
}
function luminance(hex: string): number {
  const channels = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const [r, g, b] = channels.map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * (r ?? 0) + 0.7152 * (g ?? 0) + 0.0722 * (b ?? 0);
}
function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return ((hi ?? 0) + 0.05) / ((lo ?? 0) + 0.05);
}

describe("Design-token contrast", () => {
  it.each([
    ["fg", "bg", 4.5],
    ["fg", "surface", 4.5],
    ["fg-muted", "bg", 4.5],
    ["fg-muted", "surface", 4.5],
    ["fg-muted", "surface-2", 4.5],
    ["walnut", "surface", 4.5], // links, primary button
    ["on-primary", "walnut", 4.5], // primary button text
    ["danger", "surface", 4.5],
    ["olive", "olive-bg", 4.5], // success badge
    ["sidebar-fg", "walnut-deep", 4.5],
    ["sidebar-muted", "walnut-deep", 4.5],
    ["gold", "walnut-deep", 3], // active marker and icons on the sidebar
    ["walnut", "bg", 3], // focus ring
  ])("%s on %s ≥ %s:1", (fg, bg, minimum) => {
    expect(contrast(token(fg), token(bg))).toBeGreaterThanOrEqual(minimum);
  });

  it("does not use the champagne gold as a focus colour on light surfaces (2.3:1)", () => {
    expect(contrast(token("gold"), token("bg"))).toBeLessThan(3);
    expect(designSystem).toMatch(/--color-focus:\s*var\(--color-walnut\)/);
  });
});
