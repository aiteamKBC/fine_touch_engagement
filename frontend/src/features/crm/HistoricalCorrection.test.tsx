/**
 * Historical corrections (backend rules: apps/sales_history/corrections.py): only changed values
 * are sent, each with the value the employee saw; blank amounts are unknown (null), never zero.
 */
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";

import { createQueryClient, Providers } from "../../app/Providers";
import { Field } from "../../components/ui";
import i18n from "../../i18n";
import type { CorrectableField, HistoricalRecord } from "./api";
import { buildCorrection, HistoricalRecordCard } from "./HistoricalCorrection";

const values: HistoricalRecord["values"] = {
  invoice_number: "15",
  sale_date: "2025-03-02",
  currency: "EGP",
  total_amount: null,
  deduction_amount: "0.00",
  net_amount: "1500.00",
  payment_status: "unknown",
  payment_method_code: "",
  collection_details: "",
  items_description: "",
};
const draft = Object.fromEntries(
  Object.entries(values).map(([field, value]) => [field, value ?? ""]),
) as Record<CorrectableField, string>;

describe("buildCorrection", () => {
  it("sends nothing when no value changed (formatting differences included)", () => {
    expect(buildCorrection(values, { ...draft, net_amount: "1500" }, "x", "")).toBeNull();
  });

  it("sends only changed fields with the values seen", () => {
    const request = buildCorrection(
      values,
      { ...draft, total_amount: "1500", payment_status: "paid" },
      "  Invoice copy found ",
      " INV-15 ",
    );
    expect(request).toEqual({
      changes: { total_amount: "1500", payment_status: "paid" },
      expected: { total_amount: null, payment_status: "unknown" },
      reason: "Invoice copy found",
      evidence_reference: "INV-15",
    });
  });

  it("keeps unknown distinct from a confirmed zero", () => {
    expect(buildCorrection(values, { ...draft, deduction_amount: "" }, "x", "")?.changes).toEqual({
      deduction_amount: null,
    });
    expect(buildCorrection(values, { ...draft, total_amount: "0" }, "x", "")?.changes).toEqual({
      total_amount: "0",
    });
  });
});

const history = (overrides: Partial<HistoricalRecord> = {}): HistoricalRecord => ({
  corrections_available: true,
  can_correct: false,
  values,
  date_as_recorded: null,
  date_interpretation: null,
  source_page_reference: null,
  original_values: {},
  corrections: [],
  options: { payment_status: ["paid", "unknown"], payment_method_code: ["", "cash"] },
  ...overrides,
});

function renderCard(record: HistoricalRecord) {
  return render(
    <Providers client={createQueryClient()}>
      <HistoricalRecordCard saleKey="historical_import:1" history={record} currency="EGP" />
    </Providers>,
  );
}

describe("HistoricalRecordCard", () => {
  beforeEach(async () => {
    await i18n.changeLanguage("en");
  });

  it("offers the correction form only when the backend allows it", () => {
    renderCard(history());
    expect(screen.queryByTestId("correction-open")).toBeNull();
  });

  it("shows the values as imported and the correction history", () => {
    renderCard(
      history({
        can_correct: true,
        original_values: { total_amount: null },
        corrections: [
          {
            id: "c1",
            correction_group: "g1",
            field: "total_amount",
            previous_value: null,
            new_value: "1500.00",
            reason: "Invoice copy found",
            evidence_reference: "INV-15",
            actor_name: "Sara",
            created_at: "2026-12-18T10:00:00Z",
          },
        ],
      }),
    );
    expect(screen.getByTestId("original-values")).toHaveTextContent("Unknown");
    expect(screen.getByTestId("correction-history")).toHaveTextContent("Invoice copy found");
    fireEvent.click(screen.getByTestId("correction-open"));
    // A reason is required before the change can be reviewed.
    expect(screen.getByTestId("correction-submit")).toBeDisabled();
  });
});

describe("password visibility", () => {
  beforeEach(async () => {
    await i18n.changeLanguage("en");
  });

  it("toggles between hidden and shown without changing the value", () => {
    render(
      <Providers client={createQueryClient()}>
        <Field label="Password" name="password" type="password" defaultValue="s3cret" />
      </Providers>,
    );
    const input = screen.getByLabelText("Password") as HTMLInputElement;
    expect(input.type).toBe("password");
    fireEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(input.type).toBe("text");
    expect(input.value).toBe("s3cret");
    fireEvent.click(screen.getByRole("button", { name: "Hide password" }));
    expect(input.type).toBe("password");
  });
});
