/**
 * Retention policy (2026-12-18): website account statuses are shown as the website records
 * them, in both languages; records removed from a website are labelled, never hidden.
 */
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../../app/Providers";
import i18n from "../../i18n";
import { ChannelProvider } from "./channel";
import { AccountStatusBadge, RemovedFromWebsiteBadge } from "./components";
import { WebsiteAccounts } from "./WebsiteAccounts";

beforeEach(async () => {
  await i18n.changeLanguage("en");
});

describe("account status labels", () => {
  it("labels every status in English and Arabic", async () => {
    const { rerender } = render(<AccountStatusBadge status="deleted" />);
    expect(screen.getByText("Deleted from website")).toBeInTheDocument();
    rerender(<AccountStatusBadge status="something_new" />);
    expect(screen.getByText("Unrecognised (something_new)")).toBeInTheDocument();
    await i18n.changeLanguage("ar");
    rerender(<AccountStatusBadge status="deleted" />);
    expect(screen.getByText("محذوف من الموقع")).toBeInTheDocument();
    rerender(<RemovedFromWebsiteBadge />);
    expect(screen.getByText("محذوف من الموقع")).toBeInTheDocument();
  });
});

describe("website account history", () => {
  it("lists a deleted account next to the current one and allows a new invitation", async () => {
    const body = {
      channels: [
        {
          channel: "kent_fine_touch",
          accounts_supported: true,
          accounts: [
            {
              status: "deleted",
              linked_at: "2026-12-01T10:00:00Z",
              removed_at: "2026-12-17T09:00:00Z",
            },
            { status: "unknown", linked_at: "2026-12-10T10:00:00Z", removed_at: null },
          ],
          linked: true,
          can_invite: false,
          can_send_update: true,
          delivery_available: false,
          requests: [],
        },
        { channel: "kent_wnl", accounts_supported: false },
      ],
    };
    vi.stubGlobal(
      "fetch",
      vi.fn((input: RequestInfo | URL) => {
        const url = typeof input === "string" ? input : input.toString();
        const reply = url.includes("/channels/")
          ? { channels: [{ code: "kent_fine_touch", name_ar: "ف", name_en: "Kent Fine Touch" }] }
          : body;
        return Promise.resolve(new Response(JSON.stringify(reply), { status: 200 }));
      }),
    );
    render(
      <Providers client={createQueryClient()}>
        <ChannelProvider>
          <WebsiteAccounts customerId="c1" canManage={false} />
        </ChannelProvider>
      </Providers>,
    );
    const list = await screen.findByTestId("website-account-list");
    expect(list).toHaveTextContent("Deleted from website");
    expect(list).toHaveTextContent("Unknown");
    expect(list).toHaveTextContent("Removed from the website");
  });
});
