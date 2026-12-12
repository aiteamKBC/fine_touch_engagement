import { describe, expect, it } from "vitest";

import { formatDateTime, formatNumber } from "./format";

const ARABIC_INDIC_DIGITS = /[٠-٩۰-۹]/;

describe("formatDateTime (B010: UTC in, Africa/Cairo out, DST-aware)", () => {
  it("applies summer time (UTC+3) in July", () => {
    expect(formatDateTime("2026-07-01T12:00:00Z", "en")).toContain("15:00");
  });

  it("applies standard time (UTC+2) in January", () => {
    expect(formatDateTime("2026-01-15T12:00:00Z", "en")).toContain("14:00");
  });

  it("rolls the calendar date over in Cairo", () => {
    expect(formatDateTime("2026-01-15T23:30:00Z", "en")).toContain("16/01/2026");
  });

  it("uses Western digits in Arabic (B009)", () => {
    const text = formatDateTime("2026-07-01T12:00:00Z", "ar");
    expect(text).toContain("15:00");
    expect(text).toContain("2026");
    expect(text).not.toMatch(ARABIC_INDIC_DIGITS);
  });
});

describe("formatNumber (B009: Western digits)", () => {
  it("keeps Western digits in Arabic", () => {
    const text = formatNumber(1234567, "ar");
    expect(text).not.toMatch(ARABIC_INDIC_DIGITS);
    expect(text.replace(/\D/g, "")).toBe("1234567");
  });
});
