/**
 * Shopify stores: permission gating of the screens and navigation, the store list with its
 * health and translated reasons, the confirmation before a switch changes, the message when the
 * connection is not approved for use, the manual follow-up of an abandoned checkout (hidden
 * without work supervision; posts the chosen employee), the store report figures and store
 * filter, the abandoned checkouts section of the customer profile, the background import with
 * its progress and outcome, and the customer detail changes to review. All data is fictitious;
 * the server is mocked.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../app/Providers";
import { routes } from "../app/routes";
import ar from "../i18n/locales/ar/common.json";
import en from "../i18n/locales/en/common.json";
import i18n from "../i18n";

const API = "/api/v1/shopify";
const STORE_ID = "5a000000-0000-4000-8000-000000000001";
const CUSTOMER = "0190c0de-0000-7000-8000-0000000000c7";
const EMPLOYEE = "0190c0de-0000-7000-8000-0000000000e1";

const MANAGER = ["shopify.manage_stores", "shopify.view_reports"];
const SUPERVISOR = [...MANAGER, "orders.supervise_work"];
const CUSTOMER_VIEWER = ["business.view_customers"];

type Call = { path: string; search: URLSearchParams; method: string; body: unknown };
type Reply = { status: number; body: unknown };

function mockApi(
  permissions: string[],
  extra: (call: Call) => Reply | undefined = () => undefined,
) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(typeof input === "string" ? input : input.toString(), "http://test");
      const call: Call = {
        path: decodeURIComponent(url.pathname),
        search: url.searchParams,
        method: (init?.method ?? "GET").toUpperCase(),
        body: typeof init?.body === "string" ? JSON.parse(init.body) : null,
      };
      calls.push(call);
      const reply: Reply =
        extra(call) ??
        (call.path === "/api/v1/auth/session/"
          ? {
              status: 200,
              body: {
                state: "authenticated",
                user: {
                  id: "u-1",
                  email: "person@example.com",
                  full_name: "Store Manager",
                  role: permissions.includes("shopify.manage_stores") ? "super_admin" : "agent",
                  preferred_language: "en",
                  permissions,
                  mfa_enabled: true,
                  last_login: null,
                },
              },
            }
          : call.path === "/api/v1/crm/channels/"
            ? { status: 200, body: { channels: [] } }
            : { status: 404, body: { error: { code: "not_found", message: "" } } });
      return Promise.resolve(new Response(JSON.stringify(reply.body), { status: reply.status }));
    }),
  );
  return calls;
}

function renderApp(path: string) {
  const client = createQueryClient();
  client.setQueryDefaults([], { retry: false });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <Providers client={client}>
      <RouterProvider router={router} />
    </Providers>,
  );
  return router;
}

beforeEach(async () => {
  window.localStorage.clear();
  await i18n.changeLanguage("en");
});
afterEach(() => vi.unstubAllGlobals());

function store(overrides: Record<string, unknown> = {}) {
  return {
    id: STORE_ID,
    ref: "main",
    shop_domain: "fine-touch.myshopify.com",
    name_ar: "المتجر الرئيسي",
    name_en: "Main store",
    currency: "EGP",
    status: "active",
    credential_ref: "MAIN",
    credentials_configured: true,
    webhooks_enabled: false,
    sync_enabled: true,
    health: "degraded",
    health_reasons: ["events_retrying", "reconciliation_late"],
    last_event_at: "2026-12-29T08:00:00Z",
    last_import_at: "2026-12-28T08:00:00Z",
    last_reconcile_at: null,
    last_error: "",
    last_error_at: null,
    uninstalled_at: null,
    failed_events: 2,
    open_privacy_requests: 1,
    created_at: "2026-12-20T08:00:00Z",
    ...overrides,
  };
}

function overview(approved = true, stores = [store()]) {
  return {
    integration: {
      approved,
      provider: "graphql",
      provider_live: true,
      webhooks_switch: true,
      sync_switch: true,
      api_version: "2026-10",
    },
    stores,
  };
}

function storesApi(approved = true, switches?: Reply) {
  return (call: Call): Reply | undefined => {
    if (call.path === `${API}/overview/`) return { status: 200, body: overview(approved) };
    if (call.path === `${API}/stores/${STORE_ID}/` && call.method === "GET")
      return { status: 200, body: { ...store(), runs: [] } };
    if (call.path === `${API}/stores/${STORE_ID}/switches/`)
      return switches ?? { status: 200, body: store({ webhooks_enabled: true }) };
    return undefined;
  };
}

describe("permission gating", () => {
  it("hides the Shopify screens and navigation without the store permissions", async () => {
    const calls = mockApi(CUSTOMER_VIEWER);
    renderApp("/commerce/stores");
    await waitFor(() => expect(screen.queryByTestId("shopify-admin")).toBeNull());
    await screen.findByTestId("nav-my-work");
    expect(screen.queryByTestId("nav-shopify-stores")).toBeNull();
    expect(screen.queryByTestId("nav-shopify-checkouts")).toBeNull();
    expect(screen.queryByTestId("nav-shopify-report")).toBeNull();
    expect(calls.some((call) => call.path.startsWith(`${API}/overview/`))).toBe(false);
  });

  it("offers the store administration, abandoned checkouts and report to store managers", async () => {
    mockApi(MANAGER, storesApi());
    renderApp("/commerce/stores");
    await screen.findByTestId("shopify-admin");
    expect(screen.getByTestId("nav-shopify-stores")).toBeInTheDocument();
    expect(screen.getByTestId("nav-shopify-checkouts")).toBeInTheDocument();
    expect(screen.getByTestId("nav-shopify-report")).toBeInTheDocument();
  });

  it("offers only the report to report viewers", async () => {
    mockApi(["shopify.view_reports"], (call) =>
      call.path === `${API}/stores/options/`
        ? { status: 200, body: { stores: [] } }
        : call.path === `${API}/report/`
          ? { status: 200, body: { stores: [], campaigns: [] } }
          : undefined,
    );
    renderApp("/commerce/report");
    await screen.findByTestId("shopify-report");
    expect(screen.getByTestId("nav-shopify-report")).toBeInTheDocument();
    expect(screen.queryByTestId("nav-shopify-stores")).toBeNull();
    expect(screen.queryByTestId("nav-shopify-checkouts")).toBeNull();
  });
});

describe("store administration", () => {
  it("lists the stores with their health, translated reasons and the credentials notice", async () => {
    mockApi(MANAGER, storesApi());
    renderApp("/commerce/stores");
    const row = await screen.findByTestId("store-main");
    expect(row).toHaveTextContent("Main store");
    expect(row).toHaveTextContent("fine-touch.myshopify.com");
    expect(row).toHaveTextContent("Active");
    expect(within(row).getByTestId("store-health")).toHaveTextContent("Needs attention");
    const reasons = within(row).getByTestId("store-health-reasons");
    expect(reasons).toHaveTextContent(en.shopify.healthReasons.events_retrying);
    expect(reasons).toHaveTextContent(en.shopify.healthReasons.reconciliation_late);
    expect(screen.getByTestId("shopify-credentials-hint")).toHaveTextContent(
      "never entered or shown",
    );
  });

  it("asks for confirmation before switching, and sends nothing when cancelled", async () => {
    const calls = mockApi(MANAGER, storesApi());
    renderApp("/commerce/stores");
    await userEvent.click(await screen.findByTestId("store-manage-main"));
    const panel = await screen.findByTestId("store-management");

    await userEvent.click(within(panel).getByTestId("store-webhooks-on"));
    let dialog = await screen.findByTestId("confirm-dialog");
    expect(dialog).toHaveTextContent(en.shopify.confirm.webhooksOn.title);
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByTestId("confirm-dialog")).toBeNull());
    expect(calls.some((call) => call.path.endsWith("/switches/"))).toBe(false);

    await userEvent.click(within(panel).getByTestId("store-webhooks-on"));
    dialog = await screen.findByTestId("confirm-dialog");
    await userEvent.click(within(dialog).getByTestId("confirm-accept"));
    await screen.findByTestId("store-action-done");
    const post = calls.find((call) => call.path === `${API}/stores/${STORE_ID}/switches/`);
    expect(post?.method).toBe("POST");
    expect(post?.body).toEqual({ webhooks_enabled: true });
  });

  it("explains that the connection is not approved when switching on is refused", async () => {
    mockApi(
      MANAGER,
      storesApi(false, {
        status: 409,
        body: { error: { code: "shopify_activation_not_approved", message: "", fields: {} } },
      }),
    );
    renderApp("/commerce/stores");
    expect(await screen.findByTestId("shopify-not-approved")).toBeInTheDocument();
    await userEvent.click(await screen.findByTestId("store-manage-main"));
    const panel = await screen.findByTestId("store-management");
    await userEvent.click(within(panel).getByTestId("store-webhooks-on"));
    await userEvent.click(
      within(await screen.findByTestId("confirm-dialog")).getByTestId("confirm-accept"),
    );
    expect(await screen.findByTestId("shopify-error")).toHaveTextContent(
      en.shopify.errors.shopify_activation_not_approved,
    );
  });

  it("shows a former store as history only, without activation, switches or synchronisation", async () => {
    const closed = store({
      status: "closed",
      sync_enabled: false,
      health: "disabled",
      health_reasons: ["store_closed"],
      failed_events: 0,
      open_privacy_requests: 0,
    });
    mockApi(MANAGER, (call) => {
      if (call.path === `${API}/overview/`) return { status: 200, body: overview(true, [closed]) };
      if (call.path === `${API}/stores/${STORE_ID}/` && call.method === "GET")
        return { status: 200, body: { ...closed, runs: [] } };
      return undefined;
    });
    renderApp("/commerce/stores");
    const row = await screen.findByTestId("store-main");
    expect(row).toHaveTextContent(en.shopify.storeStatus.closed);
    expect(within(row).getByTestId("store-health-reasons")).toHaveTextContent(
      en.shopify.healthReasons.store_closed,
    );
    await userEvent.click(screen.getByTestId("store-manage-main"));
    expect(await screen.findByTestId("store-closed-hint")).toHaveTextContent(
      en.shopify.manage.closedHint,
    );
    for (const id of ["store-activate", "store-webhooks-on", "store-sync-on", "store-import"])
      expect(screen.queryByTestId(id)).not.toBeInTheDocument();
  });

  it("explains why synchronisation is not available", async () => {
    mockApi(MANAGER, (call) =>
      call.path === `${API}/stores/${STORE_ID}/sync/`
        ? {
            status: 409,
            body: {
              error: {
                code: "shopify_sync_unavailable",
                message: "",
                fields: { store: ["store_sync_off"] },
              },
            },
          }
        : storesApi()(call),
    );
    renderApp("/commerce/stores");
    await userEvent.click(await screen.findByTestId("store-manage-main"));
    await userEvent.click(await screen.findByTestId("store-reconcile"));
    await userEvent.click(
      within(await screen.findByTestId("confirm-dialog")).getByTestId("confirm-accept"),
    );
    expect(await screen.findByTestId("shopify-error")).toHaveTextContent(
      en.shopify.errors.shopify_sync_unavailable,
    );
    expect(screen.getByTestId("shopify-error-reason")).toHaveTextContent(
      en.shopify.syncReasons.store_sync_off,
    );
  });

  it("validates a new store before sending it", async () => {
    const calls = mockApi(MANAGER, storesApi());
    renderApp("/commerce/stores");
    await userEvent.click(await screen.findByTestId("store-add"));
    await userEvent.type(await screen.findByTestId("store-ref"), "Main Store");
    await userEvent.type(screen.getByTestId("store-domain"), "fine-touch.example.com");
    await userEvent.click(screen.getByTestId("store-save"));
    expect(screen.getByTestId("store-ref-error")).toBeInTheDocument();
    expect(screen.getByTestId("store-domain-error")).toBeInTheDocument();
    expect(screen.getByTestId("store-credential-ref-error")).toBeInTheDocument();
    expect(calls.some((call) => call.path === `${API}/stores/` && call.method === "POST")).toBe(
      false,
    );
  });
});

const RUN_ID = "5a000000-0000-4000-8000-0000000000a1";

function run(overrides: Record<string, unknown> = {}) {
  return {
    id: RUN_ID,
    kind: "initial_import",
    status: "queued",
    started_at: null,
    finished_at: null,
    counts: null,
    error_code: "",
    current_resource: "",
    progressed_at: null,
    records: 0,
    ...overrides,
  };
}

/** Store detail whose runs change once the import was started (one entry per detail request). */
function syncApi(afterStart: Record<string, unknown>[][]) {
  let started = false;
  let detailCalls = 0;
  return (call: Call): Reply | undefined => {
    if (call.path === `${API}/stores/${STORE_ID}/sync/` && call.method === "POST") {
      started = true;
      return { status: 202, body: { id: RUN_ID, status: "queued", error_code: "", counts: null } };
    }
    if (call.path === `${API}/stores/${STORE_ID}/` && call.method === "GET") {
      if (!started) return { status: 200, body: { ...store(), runs: [] } };
      const runs = afterStart[Math.min(detailCalls, afterStart.length - 1)];
      detailCalls += 1;
      return { status: 200, body: { ...store(), runs } };
    }
    return storesApi()(call);
  };
}

async function startImport() {
  await userEvent.click(await screen.findByTestId("store-manage-main"));
  const panel = await screen.findByTestId("store-management");
  await userEvent.click(within(panel).getByTestId("store-import"));
  await userEvent.click(
    within(await screen.findByTestId("confirm-dialog")).getByTestId("confirm-accept"),
  );
  return panel;
}

describe("background synchronisation", () => {
  it("starts the import in the background, shows it waiting and disables the buttons", async () => {
    const calls = mockApi(MANAGER, syncApi([[run()]]));
    renderApp("/commerce/stores");
    const panel = await startImport();
    expect(await within(panel).findByTestId("store-action-done")).toHaveTextContent(
      en.shopify.manage.done.initial_import,
    );
    expect(await within(panel).findByTestId("store-sync-step")).toHaveTextContent(
      en.shopify.manage.progress.queued,
    );
    expect(within(panel).getByTestId("store-import")).toBeDisabled();
    expect(within(panel).getByTestId("store-reconcile")).toBeDisabled();
    expect(within(panel).getByTestId(`run-${RUN_ID}`)).toHaveTextContent(
      en.shopify.runStatus.queued,
    );
    const post = calls.find((call) => call.path === `${API}/stores/${STORE_ID}/sync/`);
    expect(post?.body).toEqual({ kind: "initial_import" });
  });

  it("shows the progress, then the outcome, and stops refreshing once the run ends", async () => {
    const calls = mockApi(
      MANAGER,
      syncApi([
        [run({ status: "running", current_resource: "orders", records: 240 })],
        [run({ status: "completed", records: 1250, finished_at: "2026-12-30T08:10:00Z" })],
      ]),
    );
    renderApp("/commerce/stores");
    const panel = await startImport();
    expect(await within(panel).findByTestId("store-sync-step")).toHaveTextContent(
      en.shopify.manage.progress.orders,
    );
    expect(within(panel).getByTestId("store-sync-records")).toHaveTextContent(
      "Records processed so far: 240",
    );
    expect(within(panel).getByTestId("store-import")).toBeDisabled();
    const outcome = await within(panel).findByTestId("store-sync-outcome", {}, { timeout: 6000 });
    expect(outcome).toHaveTextContent("The import has finished. Records processed: 1,250.");
    expect(within(panel).queryByTestId("store-sync-progress")).toBeNull();
    expect(within(panel).getByTestId("store-import")).toBeEnabled();
    const detailRequests = () =>
      calls.filter((call) => call.path === `${API}/stores/${STORE_ID}/` && call.method === "GET")
        .length;
    await waitFor(() => expect(within(panel).getByTestId("store-import")).toBeEnabled());
    const settled = detailRequests();
    await new Promise((resolve) => setTimeout(resolve, 3500));
    expect(detailRequests()).toBe(settled);
  }, 15_000);

  it("explains why a background run did not complete", async () => {
    mockApi(
      MANAGER,
      syncApi([
        [run({ status: "failed", error_code: "interrupted", finished_at: "2026-12-30T08:10:00Z" })],
      ]),
    );
    renderApp("/commerce/stores");
    const panel = await startImport();
    const outcome = await within(panel).findByTestId("store-sync-outcome");
    expect(outcome).toHaveTextContent(en.shopify.manage.outcome.failed.initial_import);
    expect(outcome).toHaveTextContent(en.shopify.problems.interrupted);
    expect(within(panel).getByTestId(`run-${RUN_ID}`)).toHaveTextContent(
      en.shopify.problems.interrupted,
    );
  });

  it("explains that a synchronisation is already running", async () => {
    mockApi(MANAGER, (call) =>
      call.path === `${API}/stores/${STORE_ID}/sync/`
        ? { status: 409, body: { error: { code: "shopify_sync_busy", message: "", fields: {} } } }
        : storesApi()(call),
    );
    renderApp("/commerce/stores");
    await startImport();
    expect(await screen.findByTestId("shopify-error")).toHaveTextContent(
      en.shopify.errors.shopify_sync_busy,
    );
  });
});

const CHANGE_OPEN = {
  id: "5a000000-0000-4000-8000-0000000000c1",
  store_ref: "main",
  store_name_ar: "المتجر الرئيسي",
  store_name_en: "Main store",
  customer_id: CUSTOMER,
  customer_name: "Sample Buyer",
  record: "customer",
  field: "phone",
  rule: "channel_phone_on_other_customer",
  status: "open",
  outcome: "",
  detected_at: "2026-12-29T10:00:00Z",
  reviewed_at: null,
};
const CHANGE_DELETED = {
  ...CHANGE_OPEN,
  id: "5a000000-0000-4000-8000-0000000000c2",
  field: "*",
  rule: "source_record_deleted",
};

function identityApi(call: Call): Reply | undefined {
  if (call.path === `${API}/identity-changes/`) {
    const reviewed = call.search.get("status") === "reviewed";
    return {
      status: 200,
      body: {
        results: reviewed
          ? [
              {
                ...CHANGE_OPEN,
                status: "reviewed",
                outcome: "no_change",
                reviewed_at: "2026-12-30T09:00:00Z",
              },
            ]
          : [CHANGE_OPEN, CHANGE_DELETED],
        count: reviewed ? 1 : 2,
        page: 1,
        page_size: 25,
      },
    };
  }
  if (call.path === `${API}/identity-changes/${CHANGE_OPEN.id}/review/`)
    return {
      status: 200,
      body: { id: CHANGE_OPEN.id, status: "reviewed", outcome: "crm_updated" },
    };
  return storesApi()(call);
}

describe("customer changes to review", () => {
  it("shows the number of changes to review on the store, linked to the list", async () => {
    mockApi(MANAGER, (call) =>
      call.path === `${API}/overview/`
        ? { status: 200, body: overview(true, [store({ open_identity_changes: 3 })]) }
        : storesApi()(call),
    );
    const router = renderApp("/commerce/stores");
    const cell = await screen.findByTestId("store-identity-changes-main");
    expect(cell).toHaveTextContent("3");
    await userEvent.click(within(cell).getByRole("link"));
    await waitFor(() => expect(router.state.location.search).toContain("tab=identity"));
    expect(router.state.location.search).toContain(`store=${STORE_ID}`);
  });

  it("lists the open changes with business labels and links to the customer profile", async () => {
    const calls = mockApi(MANAGER, identityApi);
    renderApp(`/commerce/stores?tab=identity&store=${STORE_ID}`);
    const row = await screen.findByTestId(`identity-change-${CHANGE_OPEN.id}`);
    expect(row).toHaveTextContent("Main store");
    expect(row).toHaveTextContent("New phone belongs to another customer");
    expect(row).toHaveTextContent(en.shopify.identityStatus.open);
    expect(within(row).getByTestId(`identity-customer-${CHANGE_OPEN.id}`)).toHaveAttribute(
      "href",
      `/crm/customers/${CUSTOMER}`,
    );
    expect(screen.getByTestId(`identity-change-${CHANGE_DELETED.id}`)).toHaveTextContent(
      "Customer deleted in Shopify",
    );
    expect(screen.getByTestId("identity-changes-hint")).toHaveTextContent(
      "never applied automatically",
    );
    const request = calls.find((call) => call.path === `${API}/identity-changes/`);
    expect(request?.search.get("status")).toBe("open");
    expect(request?.search.get("store")).toBe(STORE_ID);
  });

  it("asks for confirmation, posts the chosen outcome and refreshes the list", async () => {
    const calls = mockApi(MANAGER, identityApi);
    renderApp("/commerce/stores?tab=identity");
    const row = await screen.findByTestId(`identity-change-${CHANGE_OPEN.id}`);
    const listRequests = () =>
      calls.filter((call) => call.path === `${API}/identity-changes/`).length;
    const before = listRequests();
    await userEvent.click(within(row).getByTestId(`identity-updated-${CHANGE_OPEN.id}`));
    const dialog = await screen.findByTestId("confirm-dialog");
    expect(dialog).toHaveTextContent(en.shopify.identity.confirm.crm_updated.title);
    await userEvent.click(within(dialog).getByTestId("confirm-accept"));
    expect(await screen.findByTestId("identity-reviewed")).toBeInTheDocument();
    const post = calls.find(
      (call) => call.path === `${API}/identity-changes/${CHANGE_OPEN.id}/review/`,
    );
    expect(post?.method).toBe("POST");
    expect(post?.body).toEqual({ outcome: "crm_updated" });
    await waitFor(() => expect(listRequests()).toBeGreaterThan(before));
  });

  it("explains that a change was already reviewed", async () => {
    mockApi(MANAGER, (call) =>
      call.path === `${API}/identity-changes/${CHANGE_OPEN.id}/review/`
        ? {
            status: 409,
            body: { error: { code: "shopify_identity_change_reviewed", message: "", fields: {} } },
          }
        : identityApi(call),
    );
    renderApp("/commerce/stores?tab=identity");
    const row = await screen.findByTestId(`identity-change-${CHANGE_OPEN.id}`);
    await userEvent.click(within(row).getByTestId(`identity-keep-${CHANGE_OPEN.id}`));
    await userEvent.click(
      within(await screen.findByTestId("confirm-dialog")).getByTestId("confirm-accept"),
    );
    expect(await screen.findByTestId("shopify-error")).toHaveTextContent(
      en.shopify.errors.shopify_identity_change_reviewed,
    );
  });

  it("shows the reviewed changes with their outcome and no actions", async () => {
    mockApi(MANAGER, identityApi);
    renderApp("/commerce/stores?tab=identity&status=reviewed");
    const row = await screen.findByTestId(`identity-change-${CHANGE_OPEN.id}`);
    expect(row).toHaveTextContent(en.shopify.identityStatus.reviewed);
    expect(row).toHaveTextContent(en.shopify.identityOutcome.no_change);
    expect(within(row).queryByTestId(`identity-keep-${CHANGE_OPEN.id}`)).toBeNull();
  });

  it("renders the section in Arabic without raw codes", async () => {
    mockApi(MANAGER, (call) =>
      call.path === "/api/v1/auth/session/"
        ? {
            status: 200,
            body: {
              state: "authenticated",
              user: {
                id: "u-1",
                email: "person@example.com",
                full_name: "Store Manager",
                role: "super_admin",
                preferred_language: "ar",
                permissions: MANAGER,
                mfa_enabled: true,
                last_login: null,
              },
            },
          }
        : identityApi(call),
    );
    await i18n.changeLanguage("ar");
    renderApp("/commerce/stores?tab=identity");
    const section = await screen.findByTestId("shopify-identity-changes");
    const row = await within(section).findByTestId(`identity-change-${CHANGE_OPEN.id}`);
    expect(row).toHaveTextContent("المتجر الرئيسي");
    expect(row).toHaveTextContent(ar.shopify.identityRule.channel_phone_on_other_customer);
    expect(row).toHaveTextContent(ar.shopify.identity.markUpdated);
    expect(section).toHaveTextContent(ar.shopify.identity.hint);
    for (const code of [
      "channel_phone_on_other_customer",
      "source_record_deleted",
      "crm_updated",
      "no_change",
      "open",
      "identityRule",
      "shopify.",
    ]) {
      expect(section.textContent).not.toContain(code);
    }
  });
});

const CHECKOUT = {
  key: "main:9001",
  store_ref: "main",
  store_name_ar: "المتجر الرئيسي",
  store_name_en: "Main store",
  contact_name: "Sample Visitor",
  currency: "EGP",
  total_price: 12500,
  lines: [{ title: "Dining table", quantity: 1 }],
  created_at: "2026-12-28T10:00:00Z",
  updated_at: "2026-12-28T10:05:00Z",
  completed_at: null,
  state: "abandoned",
  opportunity_id: null,
  followed_up_at: null,
  customer_id: null,
  customer_name: null,
  reference: "9001",
  follow_up_owner_name: null,
  follow_up_status: null,
  follow_up_due_at: null,
};
const OPPORTUNITY = "0190c0de-0000-7000-8000-0000000000aa";
const OTHER_EMPLOYEE = "0190c0de-0000-7000-8000-0000000000e2";
const FOLLOWED = {
  ...CHECKOUT,
  key: "main:9002",
  reference: "9002",
  opportunity_id: OPPORTUNITY,
  followed_up_at: "2026-12-29T09:00:00Z",
  follow_up_owner_name: "Sales Employee",
  follow_up_status: "open",
  follow_up_due_at: "2027-01-05T09:00:00Z",
};

function detail(row: Record<string, unknown>, overrides: Record<string, unknown> = {}) {
  return {
    ...row,
    lines: [{ title: "Dining table", quantity: 1, price: "12500.00" }],
    contact_email: "visitor@example.com",
    contact_phone: "+201000000001",
    redacted_at: null,
    followed_up_by_name: null,
    store_status: "closed",
    follow_up: row.opportunity_id
      ? {
          opportunity_id: OPPORTUNITY,
          owner: { id: EMPLOYEE, full_name: "Sales Employee" },
          status: "open",
          follow_up_due_at: "2027-01-05T09:00:00Z",
          follow_up_done_at: null,
        }
      : null,
    can_follow_up: false,
    ...overrides,
  };
}

function checkoutsApi(canFollowUp = false, followUpReply?: Reply) {
  return (call: Call): Reply | undefined => {
    if (call.path === `${API}/overview/`) return { status: 200, body: overview() };
    if (call.path === `${API}/checkouts/`)
      return {
        status: 200,
        body: {
          results: [CHECKOUT, FOLLOWED],
          count: 2,
          page: 1,
          page_size: 25,
          sources: ["shopify"],
        },
      };
    if (call.path === `${API}/checkouts/main:9001/`)
      return { status: 200, body: detail(CHECKOUT, { can_follow_up: canFollowUp }) };
    if (call.path === `${API}/checkouts/main:9002/`)
      return { status: 200, body: detail(FOLLOWED, { can_follow_up: canFollowUp }) };
    if (call.path === "/api/v1/operations/agents/")
      return {
        status: 200,
        body: {
          agents: [
            { id: EMPLOYEE, full_name: "Sales Employee" },
            { id: OTHER_EMPLOYEE, full_name: "Second Employee" },
          ],
        },
      };
    if (call.path.endsWith("/follow-up/"))
      return (
        followUpReply ?? {
          status: 201,
          body: { opportunity_id: OPPORTUNITY, created: true, follow_up: null },
        }
      );
    return undefined;
  };
}

describe("abandoned checkouts", () => {
  it("lists the checkouts under Sales operations, with the follow-up state", async () => {
    mockApi(MANAGER, checkoutsApi());
    renderApp("/commerce/checkouts");
    const row = await screen.findByTestId("checkout-main:9001");
    expect(row).toHaveTextContent("Dining table ×1");
    expect(row).toHaveTextContent("9001");
    const followed = screen.getByTestId("checkout-main:9002");
    expect(within(followed).getByTestId("checkout-followed-up")).toHaveTextContent("Followed up");
    expect(followed).toHaveTextContent("Sales Employee");
    const sales = screen.getByTestId("nav-group-sales");
    expect(within(sales).getByTestId("nav-shopify-checkouts")).toHaveTextContent(
      "Abandoned checkouts",
    );
    expect(
      within(screen.getByTestId("nav-group-administration")).queryByTestId("nav-shopify-checkouts"),
    ).toBeNull();
  });

  it("keeps the filters in the address and sends them, with only the sources that have checkouts", async () => {
    const calls = mockApi(MANAGER, checkoutsApi());
    const router = renderApp("/commerce/checkouts?state=abandoned&date_from=2026-12-01");
    await screen.findByTestId("checkout-main:9001");
    const request = calls.find((call) => call.path === `${API}/checkouts/`);
    expect(request?.search.get("state")).toBe("abandoned");
    expect(request?.search.get("date_from")).toBe("2026-12-01");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Store" }), "main");
    await waitFor(() => expect(router.state.location.search).toContain("store=main"));
    // The source list: all sources and Shopify only (the websites keep no checkouts).
    await userEvent.click(screen.getByTestId("checkout-source-button"));
    const list = await screen.findByRole("listbox", { name: "Data source" });
    const options = within(list)
      .getAllByRole("option")
      .map((option) => option.textContent);
    expect(options).toEqual(["All sources", "Shopify"]);
    await userEvent.click(within(list).getByRole("option", { name: "Shopify" }));
    await waitFor(() => expect(router.state.location.search).toContain("source=shopify"));
    await waitFor(() =>
      expect(
        calls
          .filter((call) => call.path === `${API}/checkouts/`)
          .at(-1)
          ?.search.get("source"),
      ).toBe("shopify"),
    );
  });

  it("opens a checkout's details without creating or changing anything", async () => {
    const calls = mockApi(MANAGER, checkoutsApi());
    renderApp("/commerce/checkouts");
    await userEvent.click(await screen.findByTestId("checkout-open-main:9001"));
    const view = await screen.findByTestId("checkout-detail");
    await within(view).findByTestId("checkout-lines");
    expect(view).toHaveTextContent("+201000000001");
    expect(view).toHaveTextContent("visitor@example.com");
    expect(view).toHaveTextContent("Dining table");
    expect(within(view).getByTestId("checkout-total")).toHaveTextContent("12,500");
    expect(within(view).getByTestId("checkout-not-linked")).toBeInTheDocument();
    expect(within(view).getByTestId("checkout-no-follow-up")).toBeInTheDocument();
    expect(view).toHaveTextContent("is not a sale");
    // Without work supervision there is no follow-up action.
    expect(within(view).queryByTestId("checkout-follow-up-start")).toBeNull();
    expect(calls.filter((call) => call.method !== "GET")).toEqual([]);
  });

  it("creates a follow-up for the chosen employee and time when allowed", async () => {
    const calls = mockApi(SUPERVISOR, checkoutsApi(true));
    renderApp("/commerce/checkouts");
    await userEvent.click(await screen.findByTestId("checkout-details-main:9001"));
    const view = await screen.findByTestId("checkout-detail");
    await userEvent.click(await within(view).findByTestId("checkout-follow-up-start"));
    const save = await within(view).findByTestId("follow-up-save");
    expect(save).toBeDisabled();
    await waitFor(() =>
      expect(within(view).getByTestId("follow-up-owner")).toHaveTextContent("Sales Employee"),
    );
    await userEvent.selectOptions(within(view).getByTestId("follow-up-owner"), EMPLOYEE);
    await userEvent.click(save);
    await waitFor(() =>
      expect(calls.some((call) => call.path === `${API}/checkouts/main:9001/follow-up/`)).toBe(
        true,
      ),
    );
    const post = calls.find((call) => call.path === `${API}/checkouts/main:9001/follow-up/`);
    expect(post?.method).toBe("POST");
    const body = post?.body as Record<string, unknown>;
    expect(body.owner_id).toBe(EMPLOYEE);
    expect(body.expected_owner_id).toBeNull();
    expect(typeof body.due_at).toBe("string");
  });

  it("reassigns an existing follow-up with the employee the screen showed, and explains a refusal", async () => {
    const calls = mockApi(
      SUPERVISOR,
      checkoutsApi(true, {
        status: 409,
        body: { error: { code: "follow_up_exists", message: "", fields: {} } },
      }),
    );
    renderApp("/commerce/checkouts");
    await userEvent.click(await screen.findByTestId("checkout-open-main:9002"));
    const view = await screen.findByTestId("checkout-detail");
    expect(await within(view).findByTestId("checkout-follow-up-owner")).toHaveTextContent(
      "Sales Employee",
    );
    expect(within(view).getByTestId("checkout-opportunity-link")).toBeInTheDocument();
    await userEvent.click(within(view).getByTestId("checkout-follow-up-start"));
    await waitFor(() =>
      expect(within(view).getByTestId("follow-up-owner")).toHaveTextContent("Second Employee"),
    );
    // The current employee is not offered again.
    expect(within(view).getByTestId("follow-up-owner")).not.toHaveTextContent("Sales Employee");
    await userEvent.selectOptions(within(view).getByTestId("follow-up-owner"), OTHER_EMPLOYEE);
    await userEvent.click(within(view).getByTestId("follow-up-save"));
    expect(await within(view).findByTestId("follow-up-conflict")).toHaveTextContent(
      "already has an open follow-up",
    );
    const post = calls.find((call) => call.path === `${API}/checkouts/main:9002/follow-up/`);
    expect(post?.body).toMatchObject({ owner_id: OTHER_EMPLOYEE, expected_owner_id: EMPLOYEE });
  });
});

function reportStore(ref: string, name: string, overrides: Record<string, unknown> = {}) {
  return {
    store_ref: ref,
    name_ar: name,
    name_en: name,
    currency: "EGP",
    orders: 12,
    order_value: 50000,
    confirmed_sales: 7,
    confirmed_sales_value: "31000.00",
    open_orders: 3,
    cancelled_orders: 1,
    returned_orders: 1,
    collected_value: 20000,
    gateway_verified_value: 15000,
    staff_verified_value: 5000,
    orders_with_refunds: 1,
    customers: 9,
    refunds: 1,
    refund_value: 1200,
    payments_to_verify: 4,
    abandoned_checkouts: 6,
    abandoned_value: 18000,
    recovered_checkouts: 2,
    followed_up_checkouts: 1,
    ...overrides,
  };
}

describe("store report", () => {
  it("shows the figures per store and filters by the chosen store", async () => {
    const calls = mockApi(["shopify.view_reports"], (call) => {
      if (call.path === `${API}/stores/options/`)
        return {
          status: 200,
          body: {
            stores: [
              { ref: "main", name_ar: "Main store", name_en: "Main store", currency: "EGP" },
              { ref: "outlet", name_ar: "Outlet", name_en: "Outlet", currency: "EGP" },
            ],
          },
        };
      if (call.path === `${API}/report/`) {
        const only = call.search.get("store");
        const stores = [reportStore("main", "Main store"), reportStore("outlet", "Outlet")];
        return {
          status: 200,
          body: {
            stores: only ? stores.filter((s) => s.store_ref === only) : stores,
            campaigns: [
              {
                store_ref: "main",
                utm_source: "facebook",
                utm_medium: "cpc",
                utm_campaign: "winter",
                orders: 5,
                confirmed_sales: 3,
                confirmed_sales_value: 9000,
              },
            ],
          },
        };
      }
      return undefined;
    });
    const router = renderApp("/commerce/report");
    const main = await screen.findByTestId("report-store-main");
    expect(screen.getByTestId("report-store-outlet")).toBeInTheDocument();
    expect(within(main).getByTestId("report-main-orders")).toHaveTextContent("12");
    expect(within(main).getByTestId("report-main-confirmedSales")).toHaveTextContent(
      en.shopify.report.confirmedSales,
    );
    expect(within(main).getByTestId("report-main-confirmedSales")).toHaveTextContent("7");
    expect(within(main).getByTestId("report-main-confirmedSales")).toHaveTextContent("31,000");
    expect(within(main).getByTestId("report-main-gatewayVerified")).toHaveTextContent("15,000");
    expect(within(main).getByTestId("report-main-staffVerified")).toHaveTextContent("5,000");
    expect(within(main).getByTestId("report-main-paymentsToVerify")).toHaveTextContent("4");
    expect(within(main).getByTestId("report-main-abandonedCheckouts")).toHaveTextContent("6");
    expect(within(main).getByTestId("report-main-recoveredCheckouts")).toHaveTextContent("2");
    expect(screen.getByTestId("campaigns-table")).toHaveTextContent("winter");

    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Store" }), "outlet");
    await waitFor(() => expect(router.state.location.search).toContain("store=outlet"));
    await waitFor(() => expect(screen.queryByTestId("report-store-main")).toBeNull());
    expect(screen.getByTestId("report-store-outlet")).toBeInTheDocument();
    expect(
      calls.some((call) => call.path === `${API}/report/` && call.search.get("store") === "outlet"),
    ).toBe(true);
  });

  it("refuses an end date before the start date without asking the server", async () => {
    const calls = mockApi(["shopify.view_reports"], (call) =>
      call.path === `${API}/stores/options/` ? { status: 200, body: { stores: [] } } : undefined,
    );
    renderApp("/commerce/report?date_from=2026-12-10&date_to=2026-12-01");
    expect(await screen.findByTestId("report-range-error")).toBeInTheDocument();
    expect(calls.some((call) => call.path === `${API}/report/`)).toBe(false);
  });
});

function profile() {
  return {
    customer: {
      id: CUSTOMER,
      customer_type: "individual",
      full_name: "Sample Buyer",
      organization_name: "",
      preferred_language: "en",
      status: "active",
      lifecycle_stage: "customer",
      source_system: "shopify",
      version: 1,
      created_at: "2026-11-01T10:00:00Z",
    },
    merges: [],
    contacts: [],
    addresses: [],
    channel_identities: [],
    channel_activity: [],
    summary: {
      orders: 0,
      confirmed_sales: 0,
      returns: 0,
      cancelled: 0,
      register_records: 0,
      payment_unknown: 0,
      not_paid: 0,
      currency: "EGP",
      first_sale_date: null,
      last_sale_date: null,
      channel: null,
      incomplete: {},
    },
  };
}

describe("customer profile", () => {
  it("shows the customer's abandoned checkouts, without amounts for employees who cannot see sales", async () => {
    const calls = mockApi(CUSTOMER_VIEWER, (call) => {
      if (call.path === `/api/v1/crm/customers/${CUSTOMER}/`)
        return { status: 200, body: profile() };
      if (call.path === `${API}/customers/${CUSTOMER}/checkouts/`)
        return { status: 200, body: { results: [CHECKOUT] } };
      if (call.path.startsWith(`/api/v1/crm/customers/${CUSTOMER}/`))
        return {
          status: 200,
          body: {
            results: [],
            count: 0,
            page: 1,
            page_size: 10,
            summary: {
              orders: 0,
              order_value: null,
              confirmed_sales: 0,
              confirmed_sales_value: null,
              returns: 0,
              cancelled: 0,
              open_orders: 0,
              unclassified: 0,
              website_orders: 0,
              direct_orders: 0,
              historical_sales: 0,
              incomplete: {},
            },
          },
        };
      return undefined;
    });
    renderApp(`/crm/customers/${CUSTOMER}`);
    await userEvent.click(await screen.findByTestId("customer-tab-orders"));
    const section = await screen.findByTestId("customer-checkouts");
    expect(section).toHaveTextContent(en.shopify.customer360.title);
    const row = within(section).getByTestId("customer-checkout-row");
    expect(row).toHaveTextContent("Main store");
    expect(row).toHaveTextContent("Dining table ×1");
    expect(row).toHaveTextContent("Abandoned");
    expect(row).not.toHaveTextContent("12,500");
    expect(calls.some((call) => call.path === `${API}/customers/${CUSTOMER}/checkouts/`)).toBe(
      true,
    );
  });
});

describe("translations", () => {
  it("labels the Shopify source exactly as the exports do in both languages", () => {
    expect(en.crm.source.shopify).toBe("Shopify");
    expect(ar.crm.source.shopify).toBe("Shopify");
  });

  it("labels every Shopify audit action and the abandoned checkout activity", () => {
    const actions = [
      "store_created",
      "store_updated",
      "store_status_changed",
      "event_reprocessed",
      "sync_started",
      "privacy_request_completed",
      "checkout_follow_up",
      "checkout_follow_up_assigned",
      "checkout_follow_up_reassigned",
    ];
    for (const action of actions) {
      expect((en.audit.actions.shopify as Record<string, string>)[action]).toBeTruthy();
      expect((ar.audit.actions.shopify as Record<string, string>)[action]).toBeTruthy();
    }
    for (const locale of [en, ar]) {
      expect(locale.crm.activity.abandoned_checkout).toBeTruthy();
      expect(locale.crm.activityStatus.abandoned).toBeTruthy();
      expect(locale.crm.activityStatus.recovered).toBeTruthy();
      expect(locale.crm.saleEvent.fulfilled).toBeTruthy();
      expect(locale.crm.saleEvent.delivered).toBeTruthy();
      expect(locale.crm.sourceStatus.order.fulfilled).toBeTruthy();
      expect(locale.crm.sourceStatus.order.partially_fulfilled).toBeTruthy();
      expect(locale.crm.sourceStatus.order.unfulfilled).toBeTruthy();
    }
  });

  it("keeps the Shopify translations complete in both languages", () => {
    const keys = (value: unknown, prefix = ""): string[] =>
      value && typeof value === "object"
        ? Object.entries(value).flatMap(([key, child]) => keys(child, `${prefix}${key}.`))
        : [prefix.slice(0, -1)];
    expect(keys(ar.shopify).sort()).toEqual(keys(en.shopify).sort());
  });
});

describe("historical data of the former store (Digital Channels)", () => {
  const HISTORY = `${API}/history`;
  const totals = {
    orders: 12,
    order_value: "90000.00",
    recognised_sales: 7,
    recognised_value: "56000.00",
    cancelled_orders: 2,
    cancelled_value: "8000.00",
    open_orders: 3,
    outstanding_value: "4000.00",
    outstanding_orders: 1,
    collected_value: "52000.00",
    discount_value: "1500.00",
    discounted_orders: 2,
    shipping_value: "0.00",
    crm_customers: 9,
    store_customers: 10,
    buyers: 6,
    first_order_at: "2024-01-05T10:00:00Z",
    last_order_at: "2024-06-20T10:00:00Z",
    currency: "EGP",
    currencies: 1,
    average_recognised_value: "8000.00",
    average_order_value: "7500.00",
  };
  function historyApi(call: Call): Reply | undefined {
    if (call.path === `${HISTORY}/stores/`)
      return {
        status: 200,
        body: {
          stores: [
            {
              ref: "kent_legacy",
              name_ar: "Shopify – السجل التاريخي",
              name_en: "Shopify – Historical",
              currency: "EGP",
              status: "closed",
              batches: 1,
              imported_at: "2027-01-01T09:00:00Z",
              held_orders: 0,
              linked_orders: 0,
            },
          ],
        },
      };
    if (call.path === `${HISTORY}/overview/`)
      return {
        status: 200,
        body: {
          totals,
          trend: [
            {
              month: "2024-01",
              orders: 5,
              order_value: 30000,
              recognised_sales: 3,
              recognised_value: 24000,
            },
          ],
          by_class: [{ financial_class: "confirmed", orders: 7, value: 56000 }],
          by_payment_status: [{ status: "paid", orders: 8, value: 60000 }],
          by_fulfilment_status: [{ status: "fulfilled", orders: 9, value: 64000 }],
          top_products: [{ title: "Desk set", quantity: 4, value: 32000, orders: 4 }],
          discount_codes: [],
          campaigns: [],
          checkouts: { checkouts: 2, value: 3000, recovered: 0 },
        },
      };
    if (call.path === `${HISTORY}/orders/`)
      return {
        status: 200,
        body: {
          results: [
            {
              key: "kent_legacy:1",
              name: "#1001",
              contact_name: "Sample Buyer",
              currency: "EGP",
              total: "8000.00",
              total_discounts: "0.00",
              financial_status: "paid",
              fulfilment_status: "fulfilled",
              cancelled_at: null,
              placed_at: "2024-01-05T10:00:00Z",
              sale_key: "shopify:kent_legacy:1",
              customer_id: CUSTOMER,
              customer_name: "Sample Buyer",
              financial_class: "confirmed",
              is_historical_recognition: true,
              receivable_amount: null,
              collected_amount: "8000.00",
              lines: 1,
            },
          ],
          count: 1,
          page: 1,
          page_size: 25,
        },
      };
    return undefined;
  }

  it("shows the recognised historical sales without any store connection controls", async () => {
    const calls = mockApi(["shopify.view_reports"], historyApi);
    renderApp("/channels/shopify-history");
    expect(await screen.findByTestId("history-recognised")).toHaveTextContent("56,000");
    expect(screen.getByTestId("history-orders")).toHaveTextContent("12");
    expect(screen.getByTestId("nav-shopify-history")).toHaveAttribute(
      "href",
      "/channels/shopify-history",
    );
    // History is independent of the live integration: no store administration is called.
    expect(calls.some((call) => call.path === `${API}/overview/`)).toBe(false);
    expect(screen.queryByTestId("nav-shopify-stores")).toBeNull();
    await userEvent.click(screen.getByTestId("history-tab-orders"));
    const table = await screen.findByTestId("history-orders-table");
    expect(within(table).getByText("Sale (approved historical)")).toBeInTheDocument();
    expect(within(table).getByRole("link", { name: "Sample Buyer" })).toHaveAttribute(
      "href",
      `/crm/customers/${CUSTOMER}`,
    );
  });

  it("is not offered without the report permission", async () => {
    mockApi(CUSTOMER_VIEWER, historyApi);
    renderApp("/channels/shopify-history");
    await screen.findByTestId("nav-my-work");
    expect(screen.queryByTestId("shopify-history")).toBeNull();
    expect(screen.queryByTestId("nav-shopify-history")).toBeNull();
  });

  it("keeps the historical and channel translations complete in both languages", () => {
    const keys = (value: unknown, prefix = ""): string[] =>
      value && typeof value === "object"
        ? Object.entries(value).flatMap(([key, child]) => keys(child, `${prefix}${key}.`))
        : [prefix.slice(0, -1)];
    expect(keys(ar.shopifyHistory).sort()).toEqual(keys(en.shopifyHistory).sort());
    expect(keys(ar.channels).sort()).toEqual(keys(en.channels).sort());
  });
});
