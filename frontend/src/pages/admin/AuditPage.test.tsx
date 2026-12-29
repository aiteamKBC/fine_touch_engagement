/**
 * Audit log labels (B044): an untranslated action is shown as readable words, never as its raw
 * code; outcomes are translated and "denied" has its own amber tone; simple recorded details are
 * readable pairs and only nested data stays folded under "Technical details". Fictitious data.
 */
import { render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../../app/Providers";
import type { AuditEvent } from "../../features/users/api";
import i18n from "../../i18n";
import { AuditEventView } from "./AuditPage";
import { AuditTable } from "./UsersPages";

const event = (overrides: Partial<AuditEvent> = {}): AuditEvent => ({
  id: "e-1",
  occurred_at: "2026-12-28T10:00:00Z",
  actor: { id: "u-1", email: "admin@example.com" },
  actor_type: "user",
  action: "business.some_new_action",
  outcome: "denied",
  target_type: "",
  target_id: "",
  ip_address: null,
  metadata: {},
  ...overrides,
});

function renderWith(element: ReactNode) {
  vi.stubGlobal(
    "fetch",
    vi.fn(() =>
      Promise.resolve(
        new Response(JSON.stringify({ state: "anonymous", user: null }), { status: 200 }),
      ),
    ),
  );
  const router = createMemoryRouter([{ path: "*", element }], { initialEntries: ["/"] });
  const client = createQueryClient();
  client.setQueryDefaults([], { retry: false });
  return render(
    <Providers client={client}>
      <RouterProvider router={router} />
    </Providers>,
  );
}

beforeEach(async () => {
  await i18n.changeLanguage("en");
});
afterEach(() => {
  vi.unstubAllGlobals();
});

describe("AuditTable", () => {
  it("humanises an untranslated action and gives denied and failure distinct tones", () => {
    renderWith(
      <AuditTable
        events={[event(), event({ id: "e-2", outcome: "failure", action: "auth.other_thing" })]}
      />,
    );
    expect(screen.getByText("Business some new action")).toBeInTheDocument();
    expect(screen.queryByText("business.some_new_action")).toBeNull();
    const denied = screen.getByText("Denied");
    const failed = screen.getByText("Failed");
    expect(denied.closest("span")?.className ?? "").not.toEqual(
      failed.closest("span")?.className ?? "",
    );
    expect(failed.closest("[class*='text-danger']")).not.toBeNull();
    expect(denied.closest("[class*='text-danger']")).toBeNull();
  });
});

describe("AuditEventView", () => {
  it("shows simple details as readable pairs and folds nested data away", () => {
    renderWith(
      <AuditEventView
        event={event({
          metadata: {
            reason: "Duplicate entry",
            records: 3,
            impact: { sales: 2, order_value: "1500.00" },
            nested: { level: { deeper: true } },
          },
        })}
      />,
    );
    const details = screen.getByTestId("audit-details");
    expect(within(details).getByText("Duplicate entry")).toBeInTheDocument();
    const pairs = within(details).getByTestId("audit-detail-pairs");
    expect(pairs).toHaveTextContent("Order value:");
    expect(pairs).toHaveTextContent("1500.00");
    const technical = within(details).getByTestId("audit-technical");
    expect(technical).toHaveTextContent("Technical details");
    expect(technical.tagName).toBe("DETAILS");
  });
});
