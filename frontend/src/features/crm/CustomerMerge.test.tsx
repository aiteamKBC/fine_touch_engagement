/**
 * Customer merge and linked identity reviews (backend rules: apps/business/merge.py,
 * apps/crm/review_services.py). Super Admin only, preview first, reason required, blockers stop
 * the merge; a merge can be reversed (preview, reason, both versions); a captured record is
 * cleared, never linked again, and is no longer confirmed as a test (final B042 decision).
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../../app/Providers";
import i18n from "../../i18n";
import { IdentityReviewItem } from "../../pages/crm/ReviewPages";
import type { CustomerProfile, IdentityReview, MergePreview } from "./api";
import { ChannelProvider } from "./channel";
import { CustomerMergeAction, MergeComparison, MergedNotice, MergeHistory } from "./CustomerMerge";

const KEEP = "0190c0de-0000-7000-8000-0000000000a2";
const DUPLICATE = "0190c0de-0000-7000-8000-0000000000a1";

const customer = (overrides: Partial<CustomerProfile["customer"]> = {}) =>
  ({
    id: KEEP,
    customer_type: "individual",
    full_name: "Kept Customer",
    organization_name: "",
    preferred_language: "en",
    status: "active",
    lifecycle_stage: "lead",
    source_system: "kent_wnl",
    version: 4,
    created_at: "2026-12-01T10:00:00Z",
    ...overrides,
  }) as CustomerProfile["customer"];

const side = (id: string, name: string, version: number, stage: string) => ({
  id,
  display_name: name,
  customer_type: "individual",
  status: "active",
  lifecycle_stage: stage,
  version,
  source_system: "historical_import",
  created_at: "2026-12-01T10:00:00Z",
  primary_phone: "+201000000021",
  primary_email: null,
  relationships: { historical_sales: 2, native_orders: 0, notes: 1 },
});

const preview = (overrides: Partial<MergePreview> = {}): MergePreview => ({
  source: side(DUPLICATE, "Duplicate Customer", 2, "customer"),
  target: side(KEEP, "Kept Customer", 4, "lead"),
  shared_contacts: {},
  website_account_overlap: [],
  resulting_stage: "customer",
  blockers: [],
  warnings: [],
  ...overrides,
});

type Reply = { status: number; body: unknown };

function mockApi(reply: (url: URL, init?: RequestInit) => Reply | undefined) {
  const calls: { url: URL; init?: RequestInit }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(typeof input === "string" ? input : input.toString(), "http://test");
      calls.push({ url, init });
      const value = reply(url, init) ?? { status: 404, body: { error: { code: "not_found" } } };
      return Promise.resolve(new Response(JSON.stringify(value.body), { status: value.status }));
    }),
  );
  return calls;
}

function renderWithRouter(element: ReactNode) {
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

describe("CustomerMergeAction", () => {
  it("is not offered without the merge permission or on an inactive customer", () => {
    const { container } = renderWithRouter(
      <>
        <CustomerMergeAction customer={customer()} canMerge={false} />
        <CustomerMergeAction customer={customer({ status: "merged" })} canMerge />
        <CustomerMergeAction customer={customer({ status: "archived" })} canMerge />
      </>,
    );
    expect(container.querySelector("[data-testid='customer-merge-open']")).toBeNull();
  });

  it("previews, requires a reason and sends both versions", async () => {
    const user = userEvent.setup();
    const calls = mockApi((url, init) => {
      if (url.pathname === "/api/v1/crm/customers/" && url.searchParams.get("q")) {
        return {
          status: 200,
          body: {
            results: [
              {
                customer_id: DUPLICATE,
                customer_type: "individual",
                display_name: "Duplicate Customer",
                status: "active",
                lifecycle_stage: "customer",
                source_system: "historical_import",
                primary_phone: "+201000000021",
                channel_codes: [],
                created_at: "2026-12-01T10:00:00Z",
                last_sale_date: null,
              },
            ],
            count: 1,
            page: 1,
            page_size: 8,
          },
        };
      }
      if (url.pathname === `/api/v1/crm/customers/${KEEP}/merge/preview/`) {
        return { status: 200, body: preview() };
      }
      if (url.pathname === `/api/v1/crm/customers/${KEEP}/merge/` && init?.method === "POST") {
        return {
          status: 200,
          body: { merge_id: "m-1", surviving_customer_id: KEEP, merged_customer_id: DUPLICATE },
        };
      }
      return undefined;
    });
    renderWithRouter(<CustomerMergeAction customer={customer()} canMerge />);
    await user.click(screen.getByTestId("customer-merge-open"));
    await user.type(screen.getByTestId("merge-search"), "Duplicate");
    await user.click(await screen.findByTestId("merge-candidate"));
    const comparison = await screen.findByTestId("merge-preview");
    expect(within(comparison).getByText("Historical sales")).toBeInTheDocument();
    expect(
      screen.getByText(/Orders, payments, quotations and history are never deleted/),
    ).toBeInTheDocument();

    const confirm = screen.getByTestId("merge-confirm");
    expect(confirm).toBeDisabled();
    await user.type(screen.getByTestId("merge-reason"), "short");
    expect(confirm).toBeDisabled();
    await user.type(screen.getByTestId("merge-reason"), " reason, same person");
    expect(confirm).toBeEnabled();
    await user.click(confirm);
    await user.click(await screen.findByTestId("confirm-accept"));
    await screen.findByTestId("customer-merge-done");

    const post = calls.find((c) => c.init?.method === "POST");
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      merge: DUPLICATE,
      merge_version: 2,
      keep_version: 4,
      reason: "short reason, same person",
    });
  });
});

describe("MergeComparison", () => {
  it("shows blockers and warnings in plain language", () => {
    renderWithRouter(
      <MergeComparison
        preview={preview({
          blockers: ["source_already_merged", "unexpected_code"],
          warnings: ["both_have_website_accounts"],
        })}
      />,
    );
    expect(screen.getByTestId("merge-blocker-source_already_merged")).toHaveTextContent(
      "The duplicate record was already combined into another customer.",
    );
    expect(screen.getByTestId("merge-blocker-unexpected_code")).toHaveTextContent(
      "These records cannot be combined.",
    );
    expect(screen.getByTestId("merge-warning-both_have_website_accounts")).toBeInTheDocument();
  });

  it("is translated into Arabic", async () => {
    await i18n.changeLanguage("ar");
    renderWithRouter(<MergeComparison preview={preview({ blockers: ["same_customer"] })} />);
    expect(screen.getByTestId("merge-blocker-same_customer")).toHaveTextContent(
      "اختر سجل عميل مختلفًا.",
    );
    expect(screen.getByText("المبيعات السابقة")).toBeInTheDocument();
  });
});

describe("merged customer", () => {
  it("points to the kept customer and lists the merge", () => {
    renderWithRouter(
      <>
        <MergedNotice
          customer={customer({
            id: DUPLICATE,
            status: "merged",
            merged_into_id: KEEP,
            merged_into_name: "Kept Customer",
          })}
        />
        <MergeHistory
          customerId={KEEP}
          merges={[
            {
              id: "m-1",
              source_customer_id: DUPLICATE,
              target_customer_id: KEEP,
              source_name: "Duplicate Customer",
              target_name: "Kept Customer",
              reason: "Same person registered twice",
              actor_reference: "user:1",
              merged_at: "2026-12-28T10:00:00Z",
            },
          ]}
        />
      </>,
    );
    expect(screen.getByTestId("customer-merged")).toHaveTextContent("Kept Customer");
    const history = screen.getByTestId("merge-history");
    expect(history).toHaveTextContent("Combined from");
    expect(history).toHaveTextContent("Duplicate Customer");
    expect(history).toHaveTextContent("Same person registered twice");
  });
});

const MERGE_RECORD = {
  id: "0190c0de-0000-7000-8000-0000000000b1",
  source_customer_id: DUPLICATE,
  target_customer_id: KEEP,
  source_name: "Duplicate Customer",
  target_name: "Kept Customer",
  reason: "Same person registered twice",
  actor_reference: "user:1",
  merged_at: "2026-12-28T10:00:00Z",
};

const reversalPreview = (blockers: string[] = [], warnings: string[] = []) => ({
  merge: { id: MERGE_RECORD.id },
  source: {
    id: DUPLICATE,
    display_name: "Duplicate Customer",
    status: "merged",
    lifecycle_stage: "lead",
    version: 3,
  },
  target: {
    id: KEEP,
    display_name: "Kept Customer",
    status: "active",
    lifecycle_stage: "customer",
    version: 6,
  },
  restores: { contact_points: 2, addresses: 1, website_links: 1 },
  not_restored: { contact_points: 0, addresses: 0, website_links: 0 },
  links_added_after_merge: 0,
  stage_reverts: true,
  blockers,
  warnings,
});

describe("merge reversal", () => {
  it("is not offered without the merge permission or once reversed", () => {
    const { unmount } = renderWithRouter(
      <MergeHistory customerId={KEEP} merges={[MERGE_RECORD]} />,
    );
    expect(screen.queryByTestId("merge-reverse-open")).toBeNull();
    unmount();
    renderWithRouter(
      <MergeHistory
        customerId={KEEP}
        canReverse
        merges={[
          {
            ...MERGE_RECORD,
            reversed_at: "2026-12-28T12:00:00Z",
            reversal_reason: "Different people",
          },
        ]}
      />,
    );
    expect(screen.queryByTestId("merge-reverse-open")).toBeNull();
    expect(screen.getByTestId("merge-reversed")).toHaveTextContent("Different people");
  });

  it("previews what returns, requires a reason and sends both versions", async () => {
    const user = userEvent.setup();
    const base = `/api/v1/crm/merges/${MERGE_RECORD.id}/reversal/`;
    const calls = mockApi((url, init) => {
      if (url.pathname === `${base}preview/`) return { status: 200, body: reversalPreview() };
      if (url.pathname === base && init?.method === "POST") {
        return {
          status: 200,
          body: {
            reversal_id: "r-1",
            merge_id: MERGE_RECORD.id,
            restored_customer_id: DUPLICATE,
            surviving_customer_id: KEEP,
          },
        };
      }
      return undefined;
    });
    renderWithRouter(<MergeHistory customerId={KEEP} canReverse merges={[MERGE_RECORD]} />);
    await user.click(screen.getByTestId("merge-reverse-open"));
    const row = await screen.findByTestId("merge-reversal-row-contact_points");
    expect(row).toHaveTextContent("Contact details");
    expect(row).toHaveTextContent("2");
    const confirm = screen.getByTestId("merge-reversal-confirm");
    expect(confirm).toBeDisabled();
    await user.type(screen.getByTestId("merge-reversal-reason"), "Two different people");
    expect(confirm).toBeEnabled();
    await user.click(confirm);
    await user.click(await screen.findByTestId("confirm-accept"));
    await screen.findByTestId("merge-reverse-done");
    const post = calls.find((c) => c.init?.method === "POST");
    expect(JSON.parse(String(post?.init?.body))).toEqual({
      source_version: 3,
      target_version: 6,
      reason: "Two different people",
    });
  });

  it("a blocker stops the reversal", async () => {
    const user = userEvent.setup();
    mockApi((url) =>
      url.pathname.endsWith("/reversal/preview/")
        ? { status: 200, body: reversalPreview(["contact_in_use"], ["stage_kept"]) }
        : undefined,
    );
    renderWithRouter(<MergeHistory customerId={KEEP} canReverse merges={[MERGE_RECORD]} />);
    await user.click(screen.getByTestId("merge-reverse-open"));
    expect(await screen.findByTestId("merge-reversal-blocker-contact_in_use")).toHaveTextContent(
      "now belongs to another customer",
    );
    expect(screen.getByTestId("merge-reversal-warning-stage_kept")).toBeInTheDocument();
    expect(screen.queryByTestId("merge-reversal-reason")).toBeNull();
    expect(screen.getByTestId("merge-reversal-confirm")).toBeDisabled();
  });
});

describe("IdentityReviewItem", () => {
  const review = (overrides: Partial<IdentityReview> = {}): IdentityReview => ({
    id: "r-1",
    linked_customer_id: null,
    linked_customer_name: null,
    channel_code: "kent_wnl",
    reference_type: "order_contact",
    external_id: "14",
    reason: "suspected_test_record",
    status: "open",
    customer_id: null,
    created_at: "2026-12-28T10:00:00Z",
    evidence: { signals: ["test_signs"] },
    record: { name: "Sample Person", phone: "+201000000041", net_amount: null },
    candidate_customers: [
      {
        customer_id: KEEP,
        display_name: "Kept Customer",
        primary_phone: "+201000000041",
        lifecycle_stage: "lead",
      },
    ],
    related_customers: [],
    ...overrides,
  });

  it("offers linking and creation for a record not yet captured", () => {
    mockApi(() => undefined);
    renderWithRouter(
      <ChannelProvider>
        <IdentityReviewItem review={review()} />
      </ChannelProvider>,
    );
    expect(screen.getByRole("button", { name: "Create new customer" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Same customer" })).toBeInTheDocument();
    expect(screen.getByTestId("review-dismiss")).toHaveTextContent("Dismiss");
    expect(screen.queryByTestId("review-linked")).toBeNull();
  });

  it("a captured record is cleared, never linked again or confirmed as a test", async () => {
    mockApi(() => undefined);
    renderWithRouter(
      <ChannelProvider>
        <IdentityReviewItem
          review={review({ linked_customer_id: KEEP, linked_customer_name: "Kept Customer" })}
        />
      </ChannelProvider>,
    );
    expect(screen.getByTestId("review-linked")).toHaveTextContent("Kept Customer");
    expect(screen.queryByRole("button", { name: "Create new customer" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Same customer" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Confirm as test record" })).toBeNull();
    expect(screen.getByTestId("review-dismiss")).toHaveTextContent("Not a test record");
    await userEvent.setup().click(screen.getByTestId("review-dismiss"));
    await waitFor(() =>
      expect(screen.getByText("Why is this not a test record?")).toBeInTheDocument(),
    );
  });
});
