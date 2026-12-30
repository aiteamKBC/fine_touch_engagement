/**
 * Final remediation (2026-12-18): historical return entries are labelled as such (C-02),
 * unknown codes are never shown as a known state (U-04), and CRM → website requests show their
 * real state (B040 D2): waiting while the website service is not connected, never "sent".
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../../app/Providers";
import i18n from "../../i18n";
import { unrecognised } from "../../lib/labels";
import { ChannelProvider } from "./channel";
import { FinancialClassBadge } from "./finance";
import { WebsiteAccounts } from "./WebsiteAccounts";

beforeEach(async () => {
  await i18n.changeLanguage("en");
});

describe("labels", () => {
  it("never shows an unknown code as a known state", () => {
    expect(unrecognised(i18n.t, "weird")).toBe("Unrecognised (weird)");
    expect(unrecognised(i18n.t, null)).toBe("—");
  });

  it("labels a historical return entry apart from a returned order", () => {
    render(
      <>
        <FinancialClassBadge value="returned" source="historical_import" />
        <FinancialClassBadge value="returned" source="kent_wnl" />
        <FinancialClassBadge value="something_new" />
      </>,
    );
    expect(screen.getByText("Historical return entry")).toBeInTheDocument();
    expect(screen.getByText("Returned")).toBeInTheDocument();
    expect(screen.getByText("Unrecognised (something_new)")).toBeInTheDocument();
  });

  it("labels an owner-approved historical sale of the former store apart (SH-14)", async () => {
    render(
      <>
        <FinancialClassBadge value="confirmed" source="shopify" recognised />
        <FinancialClassBadge value="confirmed" source="shopify" />
      </>,
    );
    expect(screen.getByText("Confirmed sale (approved historical)")).toBeInTheDocument();
    expect(screen.getByText("Confirmed sale")).toBeInTheDocument();
    await i18n.changeLanguage("ar");
    expect(i18n.t("crm.financialClass.historical_recognition")).toBe("بيع مؤكد (تاريخي معتمد)");
  });
});

const CHANNELS = {
  channels: [
    { code: "kent_wnl", name_ar: "كنت", name_en: "Kent WNL" },
    { code: "kent_fine_touch", name_ar: "كنت فاين تاتش", name_en: "Kent Fine Touch" },
  ],
};
const ACCOUNTS = {
  channels: [
    {
      channel: "kent_fine_touch",
      accounts_supported: true,
      linked: false,
      can_invite: true,
      can_send_update: false,
      delivery_available: false,
      requests: [
        {
          id: "r1",
          channel: "kent_fine_touch",
          operation: "customer.update",
          status: "pending",
          fields: ["email"],
          attempts: 0,
          last_error_code: "",
          created_at: "2026-12-18T10:00:00Z",
          sent_at: null,
          confirmed_at: null,
        },
      ],
    },
    { channel: "kent_wnl", accounts_supported: false },
  ],
};

function mockFetch() {
  const calls: { url: string; method: string }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      calls.push({ url, method: init?.method ?? "GET" });
      const body = url.includes("/channels/")
        ? CHANNELS
        : init?.method === "POST"
          ? { request: ACCOUNTS.channels[0]!.requests![0], created: true }
          : ACCOUNTS;
      return Promise.resolve(new Response(JSON.stringify(body), { status: 200 }));
    }),
  );
  return calls;
}

function renderAccounts(canManage: boolean) {
  render(
    <Providers client={createQueryClient()}>
      <ChannelProvider>
        <WebsiteAccounts customerId="c1" canManage={canManage} />
      </ChannelProvider>
    </Providers>,
  );
}

describe("website accounts", () => {
  it("shows waiting requests and that nothing has been sent", async () => {
    mockFetch();
    renderAccounts(false);
    expect(await screen.findByTestId("website-kent_fine_touch")).toHaveTextContent(
      "Waiting to be sent",
    );
    expect(screen.getByTestId("website-delivery-unavailable")).toHaveTextContent(
      "Nothing has been sent yet.",
    );
    expect(screen.getByTestId("website-kent_wnl")).toHaveTextContent(
      "This website has no customer accounts.",
    );
    // Without the manage permission no action is offered.
    expect(screen.queryByRole("button", { name: "Request an account invitation" })).toBeNull();
  });

  it("queues an invitation for an authorised employee", async () => {
    const calls = mockFetch();
    renderAccounts(true);
    fireEvent.click(await screen.findByRole("button", { name: "Request an account invitation" }));
    await waitFor(() =>
      expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/website-accounts/"))).toBe(
        true,
      ),
    );
  });
});
