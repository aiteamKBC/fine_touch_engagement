/**
 * Caller-to-customer navigation (B044 D4): the caller panel links to the customer only when the
 * server identified one active customer record (`customer_id`); otherwise nothing is linked and
 * the saved call outcome remains the handoff. All data is fictitious; the server is mocked.
 */
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../../app/Providers";
import i18n from "../../i18n";
import { CallerPanel } from "./CallPanels";

const CALL_ID = "77777777-7777-4777-8777-777777777777";
const CUSTOMER_ID = "44444444-4444-4444-8444-444444444444";

function mockApi(
  permissions: string[],
  customer: Record<string, unknown> | null,
  state = "identified",
) {
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL) => {
      const path = new URL(String(input), "http://test").pathname;
      const body =
        path === "/api/v1/auth/session/"
          ? {
              state: "authenticated",
              user: {
                id: "u-1",
                email: "agent@example.com",
                full_name: "Agent One",
                role: "agent",
                preferred_language: "en",
                permissions,
                mfa_enabled: false,
                last_login: null,
              },
            }
          : { identified: customer !== null, state, customer };
      return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
    }),
  );
}

function identified(extra: Record<string, unknown>) {
  return {
    reference: `crm:${CUSTOMER_ID}`,
    display_name: "Sample Customer",
    customer_type: "individual",
    lifecycle_stage: "customer",
    status: "active",
    preferred_language: "ar",
    ...extra,
  };
}

function renderPanel() {
  const client = createQueryClient();
  client.setQueryDefaults([], { retry: false });
  render(
    <Providers client={client}>
      <MemoryRouter>
        <CallerPanel callId={CALL_ID} />
      </MemoryRouter>
    </Providers>,
  );
}

const ALL = ["calls.handle_calls", "business.view_customers", "orders.manage_orders"];

beforeEach(async () => {
  await i18n.changeLanguage("en");
});

describe("caller panel", () => {
  it("links a reliably identified customer to the profile and the workspace", async () => {
    mockApi(ALL, identified({ customer_id: CUSTOMER_ID }));
    renderPanel();
    const profile = await screen.findByTestId("caller-open-customer");
    expect(profile).toHaveAttribute("href", `/crm/customers/${CUSTOMER_ID}`);
    const workspace = screen.getByTestId("caller-open-workspace");
    expect(workspace).toHaveAttribute(
      "href",
      `/crm/workspace?customer=${CUSTOMER_ID}&channel=phone&direction=inbound`,
    );
    // The live call stays on this page.
    expect(workspace).toHaveAttribute("target", "_blank");
  });

  it("links nothing when the server gives no customer record", async () => {
    mockApi(ALL, identified({ customer_id: null }));
    renderPanel();
    expect(await screen.findByText("Sample Customer")).toBeInTheDocument();
    expect(screen.queryByTestId("caller-open-customer")).not.toBeInTheDocument();
    expect(screen.queryByTestId("caller-open-workspace")).not.toBeInTheDocument();
  });

  it("offers only what the employee may open", async () => {
    mockApi(
      ["calls.handle_calls", "business.view_customers"],
      identified({ customer_id: CUSTOMER_ID }),
    );
    renderPanel();
    expect(await screen.findByTestId("caller-open-customer")).toBeInTheDocument();
    expect(screen.queryByTestId("caller-open-workspace")).not.toBeInTheDocument();
  });

  it("shows the state for an unidentified caller without links", async () => {
    mockApi(ALL, null, "unidentified");
    renderPanel();
    expect(await screen.findByTestId("caller-panel")).toBeInTheDocument();
    expect(screen.queryByTestId("caller-open-customer")).not.toBeInTheDocument();
  });
});
