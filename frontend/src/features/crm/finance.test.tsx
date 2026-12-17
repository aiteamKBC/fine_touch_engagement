/**
 * Financial figures (rules: backend apps/business/finance.py, API_CONTRACTS §6.1): confirmed
 * sales, collections and receivables stay separate, incomplete figures are labelled, suspected
 * test records and unverifiable records are listed, and no currency is ever assumed.
 */
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { createQueryClient, Providers } from "../../app/Providers";
import i18n from "../../i18n";
import { formatMoney } from "../../lib/format";
import { dashboardSchema, paymentFiguresSchema } from "./api";
import { CollectionFigures, FinancialFigures, FinancialNotes } from "./finance";

/** The all-channels totals of the 2026-12-16 reconciliation (counts and sums only). */
function totals(overrides: Record<string, unknown> = {}) {
  return {
    orders: 404,
    order_value: "3680945.18",
    orders_without_amount: 1,
    register_records: 160,
    confirmed_sales: 340,
    confirmed_sales_value: "3246913.52",
    confirmed_without_amount: 0,
    confirmed_shipping_value: "120.00",
    receivables: 2,
    receivables_value: "24520.00",
    receivables_unverified: 0,
    unclassified: 0,
    unclassified_value: "0",
    payment_unknown: 40,
    payment_unknown_value: "349765.00",
    not_paid: 3,
    not_paid_value: "3300.00",
    returns: 16,
    returns_value: "14922.66",
    cancelled: 5,
    cancelled_value: "66044.00",
    open_orders: 0,
    open_value: "0",
    without_currency: 395,
    currency: null,
    suspected_test_orders: 9,
    suspected_test_order_value: "109564.00",
    suspected_test_confirmed_sales: 3,
    suspected_test_confirmed_value: "27020.00",
    suspected_test_receivables_value: "24520.00",
    gross_collections_value: "3238893.52",
    gross_collections: 339,
    confirmed_refunds_value: "0",
    confirmed_refunds: 0,
    refunds_without_amount: 0,
    net_collections_value: "3238893.52",
    historical_returns: 15,
    historical_returns_value: "-1577.34",
    collections_currency: null,
    collections_without_currency: 337,
    paid_without_verified_amount: 0,
    returned_without_refund_record: 1,
    returned_without_refund_value: "16500.00",
    incomplete: {
      confirmed_sales_value: ["payment_status_unknown", "currency_missing"],
      net_collections_value: ["returned_without_refund_record"],
    },
    ...overrides,
  };
}

function parse(raw: Record<string, unknown>) {
  return dashboardSchema.shape.totals.parse(raw);
}

function show(node: React.ReactNode) {
  render(<Providers client={createQueryClient()}>{node}</Providers>);
}

describe("financial figures", () => {
  beforeEach(async () => {
    await i18n.changeLanguage("en");
  });

  it("shows confirmed sales, collections and receivables as separate figures", () => {
    show(<FinancialFigures figures={parse(totals())} />);
    expect(screen.getByTestId("figure-confirmed")).toHaveTextContent("3,246,913.52");
    expect(screen.getByTestId("figure-gross-collections")).toHaveTextContent("3,238,893.52");
    expect(screen.getByTestId("figure-net-collections")).toHaveTextContent("3,238,893.52");
    expect(screen.getByTestId("figure-receivables")).toHaveTextContent("24,520");
  });

  it("labels incomplete figures with their reasons", () => {
    show(<FinancialFigures figures={parse(totals())} />);
    const confirmed = screen.getByTestId("figure-confirmed");
    expect(confirmed).toHaveTextContent("Incomplete");
    expect(confirmed).toHaveTextContent("some sales have an unknown payment status");
    expect(screen.getByTestId("figure-net-collections")).toHaveTextContent(
      "returned orders without a refund record",
    );
    expect(screen.getByTestId("figure-receivables")).not.toHaveTextContent("Incomplete");
  });

  it("never assumes a currency the source did not record", () => {
    show(<FinancialFigures figures={parse(totals())} />);
    expect(screen.getByTestId("financial-figures")).not.toHaveTextContent(/EGP|ج\.م/);
    expect(formatMoney(100, "en")).toBe("100");
    expect(formatMoney(100, "en", "EGP")).toContain("EGP");
  });

  it("shows the currency when every record carries the same one", () => {
    show(
      <FinancialFigures
        figures={parse(totals({ currency: "EGP", collections_currency: "EGP" }))}
      />,
    );
    expect(screen.getByTestId("figure-receivables")).toHaveTextContent("EGP");
  });

  it("lists excluded, unverifiable and suspected test records with their effect", () => {
    show(<FinancialNotes figures={parse(totals())} />);
    const notes = screen.getByTestId("finance-notes");
    expect(notes).toHaveTextContent("unknown payment status, not counted as sales: 40");
    expect(notes).toHaveTextContent("349,765");
    expect(notes).toHaveTextContent("Customer-register records");
    expect(notes).toHaveTextContent("possible test records, still included: 9");
    expect(notes).toHaveTextContent("Confirmed sales among them: 3");
    expect(notes).toHaveTextContent("27,020");
    expect(notes).toHaveTextContent("no refund record: 1");
  });

  it("shows nothing when every figure is complete", () => {
    const clean = parse({
      orders: 1,
      confirmed_sales: 1,
      unclassified: 0,
      returns: 0,
      cancelled: 0,
      open_orders: 0,
    });
    show(<FinancialNotes figures={clean} />);
    expect(screen.queryByTestId("finance-notes")).not.toBeInTheDocument();
  });

  it("shows the payments summary with refunds apart", () => {
    const summary = paymentFiguresSchema.parse({
      gross_collections_value: "19000.00",
      confirmed_refunds_value: "500.00",
      net_collections_value: "18500.00",
      collections_currency: "EGP",
      incomplete: {},
    });
    show(<CollectionFigures figures={summary} />);
    const strip = screen.getByTestId("collection-figures");
    expect(strip).toHaveTextContent("19,000");
    expect(strip).toHaveTextContent("500");
    expect(strip).toHaveTextContent("18,500");
  });
});
