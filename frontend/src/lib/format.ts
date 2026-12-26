/**
 * Locale-aware formatting (B009, B010).
 * - Always Western digits (0–9), including in Arabic (`-u-nu-latn`).
 * - Dates/times are shown in Africa/Cairo (DST-aware via IANA rules); the API sends UTC.
 */
import type { AppLanguage } from "../i18n";

export const BUSINESS_TIME_ZONE = "Africa/Cairo";

const LOCALES: Record<AppLanguage, string> = {
  ar: "ar-EG-u-nu-latn",
  en: "en-GB-u-nu-latn",
};

export function formatDateTime(value: Date | string, language: AppLanguage): string {
  const date = typeof value === "string" ? new Date(value) : value;
  return new Intl.DateTimeFormat(LOCALES[language], {
    timeZone: BUSINESS_TIME_ZONE,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(date);
}

// --- Date-and-time inputs in business time -----------------------------------------------------
// A `datetime-local` input holds a wall-clock time without a zone ("2026-12-19T10:00"). Business
// times are Cairo times whatever the computer's own time-zone setting is, so the conversions
// below never use the browser's zone: they read and write Africa/Cairo through the IANA rules
// (summer time included) and exchange instants with the API as UTC ISO strings.

const INPUT_PATTERN = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/;

const zoneParts = new Intl.DateTimeFormat("en-GB-u-nu-latn", {
  timeZone: BUSINESS_TIME_ZONE,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hourCycle: "h23",
});

interface WallClock {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
  second: number;
}

function wallClock(instant: number): WallClock {
  const clock: WallClock = { year: 0, month: 0, day: 0, hour: 0, minute: 0, second: 0 };
  for (const part of zoneParts.formatToParts(new Date(instant))) {
    if (part.type in clock) clock[part.type as keyof WallClock] = Number(part.value);
  }
  return clock;
}

/** The business zone's offset from UTC (milliseconds) at an instant. */
function businessOffset(instant: number): number {
  const p = wallClock(instant);
  const asUtc = Date.UTC(p.year, p.month - 1, p.day, p.hour, p.minute, p.second);
  return asUtc - Math.floor(instant / 1000) * 1000;
}

const pad = (value: number) => String(value).padStart(2, "0");

/** The `datetime-local` value ("YYYY-MM-DDTHH:mm") showing an instant in Cairo time. */
export function toBusinessInput(value: Date | string): string {
  const instant = (typeof value === "string" ? new Date(value) : value).getTime();
  if (Number.isNaN(instant)) return "";
  const p = wallClock(instant);
  return `${p.year}-${pad(p.month)}-${pad(p.day)}T${pad(p.hour)}:${pad(p.minute)}`;
}

/**
 * The instant (UTC ISO string) of a `datetime-local` value read as Cairo time, or null when the
 * value is empty or malformed. At the summer-time changes: a clock time that occurs twice (the
 * repeated hour in October) is the first occurrence, as the server reads it; a clock time that
 * does not exist (the skipped hour in April) moves forward by the skipped hour.
 */
export function fromBusinessInput(local: string): string | null {
  const match = INPUT_PATTERN.exec(local.trim());
  if (!match) return null;
  const [year, month, day, hour, minute, second = 0] = match
    .slice(1)
    .map((value) => Number(value ?? 0));
  if (year === undefined || month === undefined || day === undefined) return null;
  if (hour === undefined || minute === undefined) return null;
  const wall = Date.UTC(year, month - 1, day, hour, minute, second);
  if (Number.isNaN(wall)) return null;
  const DAY = 86_400_000;
  // Offsets a day either side bracket any change: each gives one candidate instant.
  const before = wall - businessOffset(wall - DAY);
  const after = wall - businessOffset(wall + DAY);
  const valid = [before, after].filter((instant) => instant + businessOffset(instant) === wall);
  const instant = valid.length > 0 ? Math.min(...valid) : before;
  return new Date(instant).toISOString();
}

/** The current Cairo time as a `datetime-local` value (for the input's `min`). */
export function businessNowInput(now: Date = new Date()): string {
  return toBusinessInput(now);
}

export function formatNumber(value: number, language: AppLanguage): string {
  return new Intl.NumberFormat(LOCALES[language]).format(value);
}

/** An amount in Egyptian pounds (or the given currency), Western digits, no fractional noise. */
/**
 * An amount. The currency symbol appears only when the source recorded the currency: an
 * unrecorded currency is never assumed (financial rules, API_CONTRACTS §6.1).
 */
export function formatMoney(
  value: number | null | undefined,
  language: AppLanguage,
  currency: string | null = null,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return new Intl.NumberFormat(LOCALES[language], {
    ...(currency ? { style: "currency" as const, currency } : {}),
    maximumFractionDigits: 2,
    minimumFractionDigits: 0,
  }).format(value);
}

/** A calendar date (YYYY-MM-DD from the API, or a timestamp shown in Cairo time). */
export function formatDate(value: Date | string, language: AppLanguage): string {
  const date =
    typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)
      ? new Date(`${value}T12:00:00Z`)
      : new Date(value);
  return new Intl.DateTimeFormat(LOCALES[language], {
    timeZone: BUSINESS_TIME_ZONE,
    year: "numeric",
    month: "short",
    day: "numeric",
  }).format(date);
}

/**
 * Text from a channel field that may contain HTML (product descriptions). Tags become plain text
 * with line breaks; the result is always rendered as text, never as HTML. DOMParser builds an
 * inert document: scripts do not run and nothing is fetched.
 */
export function plainText(value: string | null | undefined): string {
  if (!value) return "";
  if (!/[<&]/.test(value)) return value.trim();
  const marked = value
    .replace(/<br\s*\/?>/gi, "\n")
    .replace(/<\/?(p|div|h[1-6]|tr)(\s[^>]*)?>/gi, "\n")
    .replace(/<\/li\s*>/gi, "\n")
    .replace(/<li[^>]*>/gi, "• ");
  const text = new DOMParser().parseFromString(marked, "text/html").body.textContent ?? "";
  return text
    .split("\n")
    .map((line) => line.replace(/[^\S\n]+/g, " ").trim())
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

/** A short figure for chart axes and labels (e.g. 3.2M), Western digits. */
export function formatCompact(value: number, language: AppLanguage): string {
  return new Intl.NumberFormat(LOCALES[language], {
    notation: "compact",
    maximumFractionDigits: 1,
  }).format(value);
}

/** Every calendar month from `first` to `last` inclusive ("YYYY-MM"), at most `limit` months. */
export function monthRange(first: string, last: string, limit = 60): string[] {
  const [fy, fm] = first.split("-").map(Number);
  const [ly, lm] = last.split("-").map(Number);
  if (!fy || !fm || !ly || !lm) return [];
  const months: string[] = [];
  let year = fy;
  let month = fm;
  while ((year < ly || (year === ly && month <= lm)) && months.length < limit) {
    months.push(`${year}-${String(month).padStart(2, "0")}`);
    month += 1;
    if (month > 12) {
      month = 1;
      year += 1;
    }
  }
  return months;
}
