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

export function formatNumber(value: number, language: AppLanguage): string {
  return new Intl.NumberFormat(LOCALES[language]).format(value);
}
