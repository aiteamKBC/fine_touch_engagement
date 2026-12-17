import { describe, expect, it } from "vitest";

import { formatDateTime, formatNumber, plainText } from "./format";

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

describe("plainText (channel descriptions that contain HTML)", () => {
  it("turns tags into plain text with line breaks", () => {
    expect(plainText("<strong>Title</strong><br />Line two<p>Para</p>")).toBe(
      "Title\nLine two\nPara",
    );
  });
  it("decodes entities and never keeps markup or runs scripts", () => {
    const text = plainText('A &amp; B<script>window.hacked = 1</script><img src=x onerror="x">');
    expect(text).toBe("A & Bwindow.hacked = 1");
    expect((window as unknown as { hacked?: number }).hacked).toBeUndefined();
  });
  it("leaves plain text alone", () => {
    expect(plainText("  Plain  ")).toBe("Plain");
    expect(plainText(null)).toBe("");
  });
});
