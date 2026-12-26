import { describe, expect, it } from "vitest";

import {
  businessNowInput,
  formatDateTime,
  formatNumber,
  fromBusinessInput,
  plainText,
  toBusinessInput,
} from "./format";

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

describe("date-and-time inputs in Cairo time (whatever the computer's time zone)", () => {
  it("reads an input as Cairo standard time (UTC+2) in winter", () => {
    expect(fromBusinessInput("2026-12-19T10:00")).toBe("2026-12-19T08:00:00.000Z");
  });

  it("reads an input as Cairo summer time (UTC+3) in summer", () => {
    expect(fromBusinessInput("2026-07-01T12:00")).toBe("2026-07-01T09:00:00.000Z");
  });

  it("rolls the date back across midnight UTC", () => {
    expect(fromBusinessInput("2026-12-19T01:30")).toBe("2026-12-18T23:30:00.000Z");
  });

  it("accepts seconds and rejects empty or malformed values", () => {
    expect(fromBusinessInput("2026-12-19T10:00:30")).toBe("2026-12-19T08:00:30.000Z");
    expect(fromBusinessInput("")).toBeNull();
    expect(fromBusinessInput("19/12/2026 10:00")).toBeNull();
    expect(fromBusinessInput("2026-12-19")).toBeNull();
  });

  it("shows an instant as a Cairo input value", () => {
    expect(toBusinessInput("2026-12-19T08:00:00Z")).toBe("2026-12-19T10:00");
    expect(toBusinessInput("2026-07-01T09:00:00Z")).toBe("2026-07-01T12:00");
    expect(toBusinessInput("not a date")).toBe("");
  });

  it("round-trips every hour of the year except the repeated October hour", () => {
    const start = Date.UTC(2026, 0, 1);
    const repeatedHour = Date.parse("2026-10-29T21:00:00Z"); // 23:00 again, standard time
    for (let hour = 0; hour < 366 * 24; hour += 1) {
      const instant = start + hour * 3_600_000;
      if (instant === repeatedHour) continue;
      const iso = new Date(instant).toISOString();
      expect(fromBusinessInput(toBusinessInput(iso))).toBe(iso);
    }
  });

  it("moves a clock time skipped by the start of summer time forward by the hour", () => {
    // Egypt moves from 00:00 to 01:00 on the last Friday of April (2026-04-24).
    expect(fromBusinessInput("2026-04-24T00:30")).toBe("2026-04-23T22:30:00.000Z");
    expect(toBusinessInput("2026-04-23T22:30:00.000Z")).toBe("2026-04-24T01:30");
  });

  it("reads a clock time repeated at the end of summer time as its first occurrence", () => {
    // 23:00-24:00 on 2026-10-29 occurs twice (UTC+3, then UTC+2): the first is 20:30 UTC.
    expect(fromBusinessInput("2026-10-29T23:30")).toBe("2026-10-29T20:30:00.000Z");
  });

  it("gives the current Cairo time for the input's minimum", () => {
    expect(businessNowInput(new Date("2026-12-18T22:15:00Z"))).toBe("2026-12-19T00:15");
  });
});
