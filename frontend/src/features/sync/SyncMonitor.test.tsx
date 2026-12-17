/**
 * Synchronisation monitoring (hardening 2026-12-16): a channel is shown healthy only when the
 * backend proved it; issues, unavailable measures and the historical rule difference are shown.
 */
import { render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { createQueryClient, Providers } from "../../app/Providers";
import i18n from "../../i18n";
import { SyncMonitor } from "./SyncMonitor";

function channel(overrides: Record<string, unknown> = {}) {
  return {
    code: "kent_wnl",
    name_en: "Kent WNL",
    name_ar: "كنت دبليو إن إل",
    status: "healthy",
    issues: [],
    state: "live",
    enabled: true,
    capture_status: "verified",
    capture_verified_at: "2026-12-16T10:00:00Z",
    capture_detail: {},
    cursor_present: true,
    snapshot_completed_at: "2026-12-15T13:21:01Z",
    last_success_at: "2026-12-16T10:00:00Z",
    freshness_seconds: 5,
    last_event_at: null,
    last_reconciled_at: "2026-12-16T09:30:00Z",
    consecutive_failures: 0,
    last_failure_at: null,
    last_error_code: "",
    paused_reason: "",
    paused_at: null,
    latency: { events: 4, p50_ms: 1200, p95_ms: 3400, max_ms: 5100 },
    events: { applied: 4 },
    tables: [
      {
        table: "order",
        rows_source: 1,
        rows_mirror: 1,
        status: "matched",
        last_reconciled_at: null,
      },
    ],
    discrepancies: { summary: [], recent: [] },
    conflicts: { open: 0, by_rule: [] },
    identity_reviews_open: 0,
    outbound: [],
    value_history_changes_30d: 0,
    runs: [],
    financial: {
      orders: 1,
      unmapped_status: 0,
      missing_amount: 0,
      missing_currency: 0,
      confirmed_not_paid: 1,
      confirmed_not_paid_value: "8520.00",
      without_customer: 1,
      suspected_test_orders: 1,
      suspected_test_value: "8520.00",
      payments_derived_from_order_total: 1,
      refund_amount_unknown: 0,
    },
    quotes: { quote_requests: 2, with_opportunity: 0, without_opportunity: 2 },
    ...overrides,
  };
}

function report(overrides: Record<string, unknown> = {}) {
  return {
    generated_at: "2026-12-16T10:00:05Z",
    schema_ready: true,
    fresh_limit_seconds: 60,
    reconcile_limit_seconds: 7200,
    channels: [channel()],
    historical: {
      sales: 555,
      without_amount: 161,
      confirmed_without_amount: 160,
      missing_currency: 555,
      negative_amount: 10,
      payment_status_unknown: 200,
      confirmed_in_reports: 540,
      confirmed_in_reports_value: "3572958.52",
      confirmed_by_import_rule: 337,
      confirmed_by_import_rule_value: "3219893.52",
    },
    audit: [],
    ...overrides,
  };
}

function show(body: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(new Response(JSON.stringify(body), { status: 200 }))),
  );
  render(
    <Providers client={createQueryClient()}>
      <SyncMonitor />
    </Providers>,
  );
}

describe("SyncMonitor", () => {
  beforeEach(async () => {
    vi.unstubAllGlobals();
    await i18n.changeLanguage("en");
  });

  it("shows a proven healthy channel as healthy", async () => {
    show(report());
    const card = await screen.findByTestId("sync-channel-kent_wnl");
    expect(within(card).getByTestId("sync-status")).toHaveTextContent("Healthy");
    expect(within(card).getByText("Verified")).toBeInTheDocument();
  });

  it("never shows a channel that is not live as healthy and lists every issue", async () => {
    show(
      report({
        schema_ready: false,
        channels: [
          channel({
            status: "not_synchronising",
            issues: ["not_synchronising", "integrity_failure", "stale"],
            state: "not_installed",
            capture_status: undefined,
            consecutive_failures: undefined,
            discrepancies: null,
            value_history_changes_30d: null,
            latency: { events: 0, p50_ms: null, p95_ms: null, max_ms: null },
          }),
        ],
      }),
    );
    const card = await screen.findByTestId("sync-channel-kent_wnl");
    expect(within(card).getByTestId("sync-status")).toHaveTextContent("Not synchronising");
    expect(within(card).queryByText("Healthy")).not.toBeInTheDocument();
    expect(within(card).getByText(/Capture or schema not verified/)).toBeInTheDocument();
    expect(within(card).getAllByText("Unavailable").length).toBeGreaterThan(0);
    expect(screen.getByTestId("sync-schema-pending")).toBeInTheDocument();
  });

  it("exposes financial classifications that need a decision", async () => {
    show(report());
    const card = await screen.findByTestId("sync-channel-kent_wnl");
    expect(within(card).getByText("Orders of suspected test customers")).toBeInTheDocument();
    expect(within(card).getByText("Payments taken from the order total")).toBeInTheDocument();
    expect(await screen.findByText(/count confirmed sales differently/)).toBeInTheDocument();
  });
});
